"""Fail-closed identity checks for isolated integration-test runtimes.

Ports and environment labels are not proof of isolation. The caller must
validate both the declared connection identity and the live service markers
before creating schemas, logging in, or performing test writes.
"""

from __future__ import annotations

import json
import subprocess
from collections.abc import Mapping
from dataclasses import dataclass
from os import environ
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from uuid import UUID


class UnsafeTestEnvironment(RuntimeError):
    """Raised when a test process cannot prove it is isolated."""


def verify_active_port_binding(record: Mapping[str, object], service: str, port: str) -> None:
    """Require both the requested and live Docker port publication to be loopback-only."""
    host_config = record.get("HostConfig", {})
    network_settings = record.get("NetworkSettings", {})
    configured_ports = host_config.get("PortBindings", {}) if isinstance(host_config, Mapping) else {}
    active_ports = network_settings.get("Ports", {}) if isinstance(network_settings, Mapping) else {}
    configured = [item for values in configured_ports.values() for item in (values or [])]
    active = [item for values in active_ports.values() for item in (values or [])]

    def is_loopback_publication(item: Mapping[str, object]) -> bool:
        return item.get("HostIp") == "127.0.0.1" and item.get("HostPort") == port

    if not any(is_loopback_publication(item) for item in configured) or not any(
        is_loopback_publication(item) for item in active
    ):
        raise UnsafeTestEnvironment(f"Service lacks an active approved localhost port binding: {service}")


@dataclass(frozen=True)
class IsolatedTestTarget:
    instance_id: str
    database_url: str
    redis_url: str
    postgres_cluster_name: str


def validate_isolated_test_environment(
    values: Mapping[str, str] | None = None,
) -> IsolatedTestTarget:
    """Validate explicit test endpoints; never infer safety from a port alone."""
    env = values if values is not None else environ
    required = (
        "APP_ENV",
        "VIVIDGEN_TEST_INSTANCE_ID",
        "VIVIDGEN_EXPECTED_TEST_INSTANCE_ID",
        "TEST_DATABASE_URL",
        "DATABASE_URL",
        "TEST_REDIS_URL",
        "REDIS_URL",
        "VIVIDGEN_TEST_POSTGRES_CLUSTER_NAME",
    )
    missing = [name for name in required if not env.get(name)]
    if missing:
        raise UnsafeTestEnvironment("Missing isolated-test identity settings: " + ", ".join(missing))

    instance_id = env["VIVIDGEN_TEST_INSTANCE_ID"]
    try:
        if str(UUID(instance_id)) != instance_id:
            raise ValueError
    except ValueError as exc:
        raise UnsafeTestEnvironment("The test instance identity must be a canonical UUID") from exc
    if env["APP_ENV"] != "test" or env["VIVIDGEN_EXPECTED_TEST_INSTANCE_ID"] != instance_id:
        raise UnsafeTestEnvironment("The declared application test identity does not match the expected identity")
    if env.get("VIVIDGEN_TEST_EXTERNAL_EFFECTS_DISABLED") != "true":
        raise UnsafeTestEnvironment("External effects must be explicitly disabled for integration tests")

    database_url = env["TEST_DATABASE_URL"]
    if env["DATABASE_URL"] != database_url:
        raise UnsafeTestEnvironment("DATABASE_URL must exactly match TEST_DATABASE_URL")
    database = urlsplit(database_url)
    if database.scheme not in {"postgres", "postgresql", "postgresql+asyncpg"}:
        raise UnsafeTestEnvironment("The integration database must use PostgreSQL")
    if database.path.lstrip("/") != "vividgen_p0_test":
        raise UnsafeTestEnvironment("The integration database must be named vividgen_p0_test")
    if database.username != "vividgen_app" or not database.password:
        raise UnsafeTestEnvironment("The integration database must use the dedicated non-admin test role")
    database_target_is_valid = (
        database.hostname in {"localhost", "127.0.0.1"} and database.port == 55432
    ) or (database.hostname == "test-postgres" and database.port == 5432)
    if not database_target_is_valid:
        raise UnsafeTestEnvironment("The integration database endpoint is not an approved test endpoint")

    redis_url = env["TEST_REDIS_URL"]
    if env["REDIS_URL"] != redis_url:
        raise UnsafeTestEnvironment("REDIS_URL must exactly match TEST_REDIS_URL")
    redis = urlsplit(redis_url)
    if redis.scheme != "redis" or redis.path != "/15":
        raise UnsafeTestEnvironment("The integration Redis endpoint must use the dedicated database 15")
    redis_target_is_valid = (
        redis.hostname in {"localhost", "127.0.0.1"} and redis.port == 56479
    ) or (redis.hostname == "test-redis" and redis.port == 6379)
    if not redis_target_is_valid or not redis.password:
        raise UnsafeTestEnvironment("The integration Redis endpoint must use its dedicated authenticated service")

    cluster_name = env["VIVIDGEN_TEST_POSTGRES_CLUSTER_NAME"]
    if cluster_name != f"vividgen-test-{instance_id}":
        raise UnsafeTestEnvironment("The expected PostgreSQL cluster marker does not match the test instance")

    return IsolatedTestTarget(
        instance_id=instance_id,
        database_url=database_url,
        redis_url=redis_url,
        postgres_cluster_name=cluster_name,
    )


async def verify_live_isolated_test_services(target: IsolatedTestTarget) -> None:
    """Check actual PostgreSQL and Redis identities without modifying either."""
    import redis.asyncio as redis
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import create_async_engine
    from sqlalchemy.pool import NullPool

    engine = create_async_engine(target.database_url, poolclass=NullPool)
    client = redis.from_url(target.redis_url, decode_responses=True)
    try:
        async with engine.connect() as connection:
            identity = (
                await connection.execute(
                    text("""
                        SELECT current_database(), current_user, current_setting('cluster_name', true),
                               (SELECT rolsuper FROM pg_roles WHERE rolname = current_user)
                    """)
                )
            ).one()
        if identity != ("vividgen_p0_test", "vividgen_app", target.postgres_cluster_name, False):
            raise UnsafeTestEnvironment("Live PostgreSQL identity must be the isolated non-admin test role")
        if await client.get("vividgen:test-instance-id") != target.instance_id:
            raise UnsafeTestEnvironment("Live Redis identity did not match the isolated-test manifest")
    except UnsafeTestEnvironment:
        raise
    except Exception as exc:
        raise UnsafeTestEnvironment("The isolated PostgreSQL/Redis services could not be verified") from exc
    finally:
        await client.aclose()
        await engine.dispose()


def verify_isolated_test_docker(
    target: IsolatedTestTarget, *, require_frontend: bool = True
) -> None:
    """Verify Compose labels, mounts, network isolation, and bound ports."""
    backend_root = Path(__file__).resolve().parents[2]
    compose_file = backend_root / "docker-compose.test.yml"

    def run(*args: str) -> str:
        try:
            result = subprocess.run(
                args,
                cwd=backend_root,
                check=True,
                capture_output=True,
                text=True,
                timeout=15,
            )
        except Exception as exc:
            raise UnsafeTestEnvironment("Docker isolation could not be verified") from exc
        return result.stdout.strip()

    project = "vividgen-p0-test"
    expected = {
        "test-postgres": ("vividgen_p0_test_pgdata", "55432"),
        "test-redis": ("vividgen_p0_test_redisdata", "56479"),
        "test-api": (None, "58001"),
    }
    if require_frontend:
        expected["test-frontend"] = (None, "13001")
    container_ids: dict[str, str] = {}
    for service, (volume, port) in expected.items():
        output = run("docker", "compose", "-p", project, "-f", str(compose_file), "ps", "-q", service)
        ids = [value for value in output.splitlines() if value]
        if len(ids) != 1:
            raise UnsafeTestEnvironment(f"Expected one running isolated service: {service}")
        container_id = ids[0]
        container_ids[service] = container_id
        record = json.loads(run("docker", "inspect", container_id))[0]
        labels = record["Config"]["Labels"] or {}
        if labels.get("com.docker.compose.project") != project or labels.get("com.docker.compose.service") != service:
            raise UnsafeTestEnvironment(f"Docker labels did not identify isolated service: {service}")
        if volume and not any(
            mount.get("Type") == "volume" and mount.get("Name") == volume
            for mount in record.get("Mounts", [])
        ):
            raise UnsafeTestEnvironment(f"Service is not using its dedicated volume: {service}")
        if volume:
            volume_records = json.loads(run("docker", "volume", "inspect", volume))
            if len(volume_records) != 1 or (
                volume_records[0].get("Labels", {}).get("com.docker.compose.project") != project
            ):
                raise UnsafeTestEnvironment(f"Dedicated volume ownership could not be verified: {service}")
        verify_active_port_binding(record, service, port)

        environment = dict(
            item.split("=", 1) for item in record["Config"].get("Env", []) if "=" in item
        )
        if service == "test-postgres" and (
            environment.get("POSTGRES_DB") != "vividgen_p0_test"
            or environment.get("POSTGRES_USER") != "vividgen_test"
            or environment.get("VIVIDGEN_TEST_INSTANCE_ID") != target.instance_id
            or not environment.get("POSTGRES_PASSWORD")
            or environment.get("POSTGRES_PASSWORD") == "postgres"
        ):
            raise UnsafeTestEnvironment("PostgreSQL does not have the dedicated test database identity")
        if service == "test-redis" and (
                environment.get("VIVIDGEN_TEST_INSTANCE_ID") != target.instance_id
                or not environment.get("REDIS_TEST_PASSWORD")
        ):
            raise UnsafeTestEnvironment("Redis does not have its dedicated test identity and credentials")
        if service == "test-api":
            if environment.get("APP_ENV") != "test":
                raise UnsafeTestEnvironment("The test API does not declare APP_ENV=test")
            if environment.get("VIVIDGEN_TEST_INSTANCE_ID") != target.instance_id:
                raise UnsafeTestEnvironment("The test API instance identity did not match")
            if environment.get("VIVIDGEN_TEST_EXTERNAL_EFFECTS_DISABLED") != "true":
                raise UnsafeTestEnvironment("The test API does not disable external effects")
            if environment.get("GENERATION_PROVIDER") != "fake":
                raise UnsafeTestEnvironment("The test API is not using the fake generation provider")
            database = urlsplit(environment.get("DATABASE_URL", ""))
            queue = urlsplit(environment.get("REDIS_URL", ""))
            if (
                database.hostname != "test-postgres"
                or database.username != "vividgen_app"
                or database.path != "/vividgen_p0_test"
                or queue.hostname != "test-redis"
                or queue.path != "/15"
                or not queue.password
            ):
                raise UnsafeTestEnvironment("The test API is pointed at a non-isolated database or queue")
        if service == "test-frontend":
            if environment.get("NODE_ENV") != "test":
                raise UnsafeTestEnvironment("The test frontend does not declare NODE_ENV=test")
            if environment.get("VIVIDGEN_TEST_INSTANCE_ID") != target.instance_id:
                raise UnsafeTestEnvironment("The test frontend instance identity did not match")
            if environment.get("VIVIDGEN_TEST_EXTERNAL_EFFECTS_DISABLED") != "true":
                raise UnsafeTestEnvironment("The test frontend does not disable external effects")
            if environment.get("DATABASE_URL") != environment.get("TEST_DATABASE_URL"):
                raise UnsafeTestEnvironment("The test frontend database URL is not its dedicated test URL")
            database = urlsplit(environment.get("DATABASE_URL", ""))
            if (
                database.hostname != "test-postgres"
                or database.username != "vividgen_app"
                or database.path != "/vividgen_p0_test"
                or parse_qs(database.query).get("schema") != ["auth"]
                or environment.get("BACKEND_API_URL") != "http://test-api:8000"
            ):
                raise UnsafeTestEnvironment("The test frontend is pointed at an unexpected runtime or database")

        mounts = record.get("Mounts", [])
        if service == "test-postgres":
            volume_names = [mount.get("Name") for mount in mounts if mount.get("Type") == "volume"]
            init_scripts = [
                mount for mount in mounts
                if mount.get("Type") == "bind" and mount.get("Destination") ==
                "/docker-entrypoint-initdb.d/20-test-app-role.sh"
            ]
            if (
                volume_names != [volume] or len(init_scripts) != 1
                or not init_scripts[0].get("RW") is False
                or not init_scripts[0].get("Source", "").endswith("initialize_test_app_role.sh")
            ):
                raise UnsafeTestEnvironment("PostgreSQL must use its dedicated volume and read-only role initializer")
        if service in {"test-api", "test-frontend"} and mounts:
            raise UnsafeTestEnvironment(f"Application service has unexpected mounted files: {service}")
        if service == "test-redis":
            volume_names = [mount.get("Name") for mount in mounts if mount.get("Type") == "volume"]
            bind_sources = [mount.get("Source", "") for mount in mounts if mount.get("Type") == "bind"]
            if volume_names != [volume] or len(bind_sources) != 1 or not bind_sources[0].endswith(
                "start_isolated_test_redis.sh"
            ):
                raise UnsafeTestEnvironment("Redis has unexpected or non-dedicated mounts")

    network = json.loads(run("docker", "network", "inspect", "vividgen-p0-test-isolated"))[0]
    if (
        not network.get("Internal")
        or network.get("Labels", {}).get("com.docker.compose.project") != project
    ):
        raise UnsafeTestEnvironment("The isolated test network permits external routing")
    for record in (json.loads(run("docker", "inspect", cid))[0] for cid in container_ids.values()):
        attached = set(record.get("NetworkSettings", {}).get("Networks", {}))
        if attached != {"vividgen-p0-test-isolated"}:
            raise UnsafeTestEnvironment("An isolated test service is attached to an unexpected network")
