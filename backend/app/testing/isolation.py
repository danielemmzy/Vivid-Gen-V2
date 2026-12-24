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
from urllib.parse import parse_qs, urlsplit
from uuid import UUID

DATABASE_NAME = "vividgen_p0_test"
APP_ROLE = "vividgen_app"
MIGRATE_ROLE = "vividgen_migrate"
POSTGRES_TEST_USER = "vividgen_test"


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

    if (
        not configured or not active
        or not all(isinstance(item, Mapping) and is_loopback_publication(item) for item in configured)
        or not all(isinstance(item, Mapping) and is_loopback_publication(item) for item in active)
    ):
        raise UnsafeTestEnvironment(f"Service lacks an active approved localhost port binding: {service}")


def verify_no_published_ports(record: Mapping[str, object], service: str) -> None:
    """Require an internal-only service (for example the worker) to publish nothing."""
    host_config = record.get("HostConfig") or {}
    network_settings = record.get("NetworkSettings") or {}
    configured_ports = host_config.get("PortBindings") or {} if isinstance(host_config, Mapping) else {}
    active_ports = network_settings.get("Ports") or {} if isinstance(network_settings, Mapping) else {}
    configured_values = list(configured_ports.values()) if isinstance(configured_ports, Mapping) else []
    active_values = list(active_ports.values()) if isinstance(active_ports, Mapping) else []
    if any(configured_values) or any(active_values):
        raise UnsafeTestEnvironment(f"Internal service unexpectedly publishes ports: {service}")


@dataclass(frozen=True)
class IsolatedTestTarget:
    instance_id: str
    database_url: str
    redis_url: str
    postgres_cluster_name: str
    compose_project: str = ""


def expected_compose_project(instance_id: str) -> str:
    """The exclusive run-specific Compose project name for one test instance."""
    return f"vividgen-accept-{instance_id}"


def _canonical_uuid(value: object) -> bool:
    if not isinstance(value, str):
        return False
    try:
        return str(UUID(value)) == value
    except ValueError:
        return False


def _require_non_default_password(value: object, label: str) -> str:
    if (
        not isinstance(value, str)
        or not value.strip()
        or value.strip().lower() in {"postgres", "vividgen", "password"}
    ):
        raise UnsafeTestEnvironment(f"{label} must be a generated non-default credential")
    return value


def _require_postgres_url(
    raw: object,
    *,
    role: str,
    label: str,
    schema: str | None = None,
) -> str:
    if not isinstance(raw, str) or not raw:
        raise UnsafeTestEnvironment(f"{label} must be a PostgreSQL URL")
    url = urlsplit(raw)
    if (
        url.scheme not in {"postgres", "postgresql", "postgresql+asyncpg"}
        or url.hostname != "test-postgres"
        or url.port != 5432
        or url.path != f"/{DATABASE_NAME}"
        or url.username != role
    ):
        raise UnsafeTestEnvironment(
            f"{label} is not pointed at the dedicated isolated PostgreSQL service and role"
        )
    _require_non_default_password(url.password, f"{label} password")
    if schema is not None and parse_qs(url.query).get("schema") != [schema]:
        raise UnsafeTestEnvironment(f"{label} must select the {schema} schema")
    return raw


def _require_redis_url(raw: object, *, label: str) -> str:
    if not isinstance(raw, str) or not raw:
        raise UnsafeTestEnvironment(f"{label} must be a Redis URL")
    url = urlsplit(raw)
    if (
        url.scheme != "redis"
        or url.hostname != "test-redis"
        or url.port != 6379
        or url.path != "/15"
    ):
        raise UnsafeTestEnvironment(f"{label} is not pointed at the dedicated isolated Redis database")
    _require_non_default_password(url.password, f"{label} password")
    return raw


def validate_isolated_test_environment(
    values: Mapping[str, str] | None = None,
) -> IsolatedTestTarget:
    """Validate explicit test endpoints; never infer safety from a port alone."""
    env = values if values is not None else environ
    required = (
        "APP_ENV",
        "VIVIDGEN_TEST_INSTANCE_ID",
        "VIVIDGEN_EXPECTED_TEST_INSTANCE_ID",
        "VIVIDGEN_TEST_COMPOSE_PROJECT",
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
    if not _canonical_uuid(instance_id):
        raise UnsafeTestEnvironment("The test instance identity must be a canonical UUID")
    if env["APP_ENV"] != "test" or env["VIVIDGEN_EXPECTED_TEST_INSTANCE_ID"] != instance_id:
        raise UnsafeTestEnvironment("The declared application test identity does not match the expected identity")
    compose_project = expected_compose_project(instance_id)
    if env["VIVIDGEN_TEST_COMPOSE_PROJECT"] != compose_project:
        raise UnsafeTestEnvironment(
            "The run-specific Compose project does not match the declared test instance"
        )
    if env.get("VIVIDGEN_TEST_EXTERNAL_EFFECTS_DISABLED") != "true":
        raise UnsafeTestEnvironment("External effects must be explicitly disabled for integration tests")

    database_url = env["TEST_DATABASE_URL"]
    if env["DATABASE_URL"] != database_url:
        raise UnsafeTestEnvironment("DATABASE_URL must exactly match TEST_DATABASE_URL")
    database = urlsplit(database_url)
    if database.scheme not in {"postgres", "postgresql", "postgresql+asyncpg"}:
        raise UnsafeTestEnvironment("The integration database must use PostgreSQL")
    if database.path.lstrip("/") != DATABASE_NAME:
        raise UnsafeTestEnvironment("The integration database must be named vividgen_p0_test")
    if database.username != APP_ROLE or not database.password:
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
        compose_project=compose_project,
    )


def validate_service_environment(
    service: str,
    environment: Mapping[str, str],
    target: IsolatedTestTarget,
) -> None:
    """Validate the declared Compose environment for an isolated service."""
    if service == "test-postgres":
        postgres_password = _require_non_default_password(
            environment.get("POSTGRES_PASSWORD"), "POSTGRES_PASSWORD"
        )
        app_password = _require_non_default_password(
            environment.get("VIVIDGEN_TEST_APP_PASSWORD"), "VIVIDGEN_TEST_APP_PASSWORD"
        )
        migrate_password = _require_non_default_password(
            environment.get("VIVIDGEN_TEST_MIGRATE_PASSWORD"),
            "VIVIDGEN_TEST_MIGRATE_PASSWORD",
        )
        if len({postgres_password, app_password, migrate_password}) != 3:
            raise UnsafeTestEnvironment("PostgreSQL and test roles must use distinct generated credentials")
        if (
            environment.get("POSTGRES_DB") != DATABASE_NAME
            or environment.get("POSTGRES_USER") != POSTGRES_TEST_USER
            or environment.get("VIVIDGEN_TEST_INSTANCE_ID") != target.instance_id
        ):
            raise UnsafeTestEnvironment("PostgreSQL does not have the dedicated test database identity")
        return

    if service == "test-redis":
        _require_non_default_password(
            environment.get("REDIS_TEST_PASSWORD"), "REDIS_TEST_PASSWORD"
        )
        if environment.get("VIVIDGEN_TEST_INSTANCE_ID") != target.instance_id:
            raise UnsafeTestEnvironment("Redis does not have its dedicated test identity and credentials")
        return

    if service in {"test-api", "test-worker"}:
        if (
            environment.get("APP_ENV") != "test"
            or environment.get("VIVIDGEN_TEST_INSTANCE_ID") != target.instance_id
            or environment.get("VIVIDGEN_EXPECTED_TEST_INSTANCE_ID") != target.instance_id
            or environment.get("VIVIDGEN_TEST_EXTERNAL_EFFECTS_DISABLED") != "true"
        ):
            raise UnsafeTestEnvironment(f"{service} does not declare the isolated test identity")
        if environment.get("GENERATION_PROVIDER") != "fake":
            raise UnsafeTestEnvironment(f"{service} is not using the fake generation provider")
        if environment.get("EMAIL_PROVIDER") != "capture":
            raise UnsafeTestEnvironment(f"{service} is not using captured email delivery")
        for key in (
            "FAL_KEY",
            "OPENAI_API_KEY",
            "MODAL_TOKEN_ID",
            "MODAL_TOKEN_SECRET",
            "MODAL_WEBHOOK_SECRET",
            "POLAR_ACCESS_TOKEN",
        ):
            if environment.get(key):
                raise UnsafeTestEnvironment(f"{service} has live provider credentials configured: {key}")
        _require_postgres_url(
            environment.get("DATABASE_URL"), role=APP_ROLE, label=f"{service} DATABASE_URL"
        )
        _require_redis_url(environment.get("REDIS_URL"), label=f"{service} REDIS_URL")
        if (
            environment.get("TEST_DATABASE_URL") != environment.get("DATABASE_URL")
            or environment.get("TEST_REDIS_URL") != environment.get("REDIS_URL")
        ):
            raise UnsafeTestEnvironment(f"{service} test endpoint pair does not match its runtime endpoints")
        return

    if service == "test-migrate-core":
        if (
            environment.get("APP_ENV") != "test"
            or environment.get("VIVIDGEN_TEST_INSTANCE_ID") != target.instance_id
            or environment.get("VIVIDGEN_TEST_EXTERNAL_EFFECTS_DISABLED") != "true"
        ):
            raise UnsafeTestEnvironment("The core migration authority does not declare the isolated test identity")
        if environment.get("GENERATION_PROVIDER") != "fake":
            raise UnsafeTestEnvironment("The core migration authority is not using the fake provider setting")
        _require_postgres_url(
            environment.get("DATABASE_URL"),
            role=MIGRATE_ROLE,
            label="test-migrate-core DATABASE_URL",
        )
        return

    if service == "test-migrate-auth":
        _require_postgres_url(
            environment.get("DATABASE_URL"),
            role=MIGRATE_ROLE,
            schema="auth",
            label="test-migrate-auth DATABASE_URL",
        )
        return

    if service == "test-frontend":
        if environment.get("NODE_ENV") != "production":
            raise UnsafeTestEnvironment("The test frontend must run the production Next.js build/start")
        if (
            environment.get("APP_ENV") != "test"
            or environment.get("VIVIDGEN_TEST_INSTANCE_ID") != target.instance_id
            or environment.get("VIVIDGEN_EXPECTED_TEST_INSTANCE_ID") != target.instance_id
            or environment.get("VIVIDGEN_TEST_EXTERNAL_EFFECTS_DISABLED") != "true"
        ):
            raise UnsafeTestEnvironment("The test frontend does not declare the isolated test identity")
        if environment.get("EMAIL_PROVIDER") != "capture":
            raise UnsafeTestEnvironment("The test frontend must use captured email delivery")
        if any(environment.get(key) for key in ("SES_REGION", "SES_FROM_EMAIL", "SES_CONFIGURATION_SET")):
            raise UnsafeTestEnvironment("The test frontend has live SES configuration")
        if environment.get("DATABASE_URL") != environment.get("TEST_DATABASE_URL"):
            raise UnsafeTestEnvironment("The test frontend database URL is not its dedicated test URL")
        _require_postgres_url(
            environment.get("DATABASE_URL"),
            role=APP_ROLE,
            schema="auth",
            label="test-frontend DATABASE_URL",
        )
        if environment.get("BACKEND_API_URL") != "http://test-api:8000":
            raise UnsafeTestEnvironment("The test frontend is pointed at an unexpected backend runtime")
        if (
            environment.get("BETTER_AUTH_URL") != "http://127.0.0.1:13001"
            or environment.get("BETTER_AUTH_TRUSTED_ORIGINS") != "http://127.0.0.1:13001"
        ):
            raise UnsafeTestEnvironment("The test frontend auth origins are not the isolated loopback origin")
        if len(environment.get("BETTER_AUTH_SECRET", "")) < 32:
            raise UnsafeTestEnvironment("The test frontend auth secret is incomplete")
        if environment.get("POLAR_ACCESS_TOKEN") != "test-disabled" or not environment.get(
            "POLAR_WEBHOOK_SECRET"
        ):
            raise UnsafeTestEnvironment("The test frontend Polar configuration is not contained")
        return

    raise UnsafeTestEnvironment(f"Unknown isolated test service: {service}")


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
        if identity != (DATABASE_NAME, APP_ROLE, target.postgres_cluster_name, False):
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


_SERVICE_SPECS: dict[str, tuple[str | None, str | None]] = {
    "test-postgres": ("pgdata", None),
    "test-redis": ("redisdata", None),
    "test-api": (None, "58001"),
    "test-worker": (None, None),
    "test-frontend": (None, "13001"),
}

# Services the Windows host must reach. Only these attach to the run-owned
# host-facing network; the database, Redis and worker stay internal-only.
# Docker Desktop cannot publish loopback ports from an `internal` network, so
# this edge network is what makes the approved loopback ports provable there.
_HOST_REACHABLE_SERVICES = frozenset({"test-api", "test-frontend"})


def verify_isolated_test_docker(
    target: IsolatedTestTarget,
    *,
    require_frontend: bool = True,
    required_services: tuple[str, ...] | None = None,
) -> None:
    """Verify Compose labels, mounts, network isolation, and bound ports."""
    def run(*args: str) -> str:
        try:
            result = subprocess.run(
                args,
                check=True,
                capture_output=True,
                text=True,
                timeout=15,
            )
        except Exception as exc:
            raise UnsafeTestEnvironment("Docker isolation could not be verified") from exc
        return result.stdout.strip()

    project = target.compose_project
    if project != expected_compose_project(target.instance_id):
        raise UnsafeTestEnvironment(
            "The isolated Docker verification requires the run-specific Compose project"
        )
    if required_services is None:
        selected_services = ["test-postgres", "test-redis", "test-api", "test-worker"]
        if require_frontend:
            selected_services.append("test-frontend")
    else:
        selected_services = list(required_services)
        if not selected_services or len(set(selected_services)) != len(selected_services):
            raise UnsafeTestEnvironment("The isolated Docker verification requires distinct services")
        unknown = [service for service in selected_services if service not in _SERVICE_SPECS]
        if unknown:
            raise UnsafeTestEnvironment("Unknown isolated Docker service requested: " + ", ".join(unknown))

    network_name = f"{project}_isolated"
    container_ids: dict[str, str] = {}
    for service in selected_services:
        volume_suffix, port = _SERVICE_SPECS[service]
        volume = f"{project}_{volume_suffix}" if volume_suffix else None
        output = run(
            "docker",
            "ps",
            "-q",
            "--filter",
            f"label=com.docker.compose.project={project}",
            "--filter",
            f"label=com.docker.compose.service={service}",
            "--filter",
            f"label=vividgen.acceptance.run={target.instance_id}",
        )
        ids = [value for value in output.splitlines() if value]
        if len(ids) != 1:
            raise UnsafeTestEnvironment(f"Expected one running isolated service: {service}")
        container_id = ids[0]
        container_ids[service] = container_id
        record = json.loads(run("docker", "inspect", container_id))[0]
        labels = record["Config"]["Labels"] or {}
        if (
            labels.get("com.docker.compose.project") != project
            or labels.get("com.docker.compose.service") != service
            or labels.get("vividgen.acceptance.run") != target.instance_id
        ):
            raise UnsafeTestEnvironment(f"Docker labels did not identify isolated service: {service}")
        if volume and not any(
            mount.get("Type") == "volume"
            and mount.get("Name") == volume
            and mount.get("RW") is True
            for mount in record.get("Mounts", [])
        ):
            raise UnsafeTestEnvironment(f"Service is not using its dedicated volume: {service}")
        if volume:
            volume_records = json.loads(run("docker", "volume", "inspect", volume))
            volume_labels = (
                volume_records[0].get("Labels", {}) if len(volume_records) == 1 else {}
            )
            if (
                len(volume_records) != 1
                or volume_labels.get("com.docker.compose.project") != project
                or volume_labels.get("vividgen.acceptance.run") != target.instance_id
            ):
                raise UnsafeTestEnvironment(f"Dedicated volume ownership could not be verified: {service}")
        if port is not None:
            verify_active_port_binding(record, service, port)
        else:
            verify_no_published_ports(record, service)

        environment = dict(
            item.split("=", 1) for item in record["Config"].get("Env", []) if "=" in item
        )
        validate_service_environment(service, environment, target)

        command = [str(part) for part in (record.get("Config", {}).get("Cmd") or [])]
        if service == "test-frontend" and (
            "start" not in command or "dev" in command
        ):
            raise UnsafeTestEnvironment("The test frontend container is not running a production next start")
        if service == "test-worker" and not any("app.workers.worker" in part for part in command):
            raise UnsafeTestEnvironment("The worker container is not running the registered ARQ worker")
        if service == "test-api" and not any("app.main:app" in part for part in command):
            raise UnsafeTestEnvironment("The API container is not running the FastAPI application")

        mounts = record.get("Mounts", [])
        if service == "test-postgres":
            volume_mounts = [mount for mount in mounts if mount.get("Type") == "volume"]
            init_scripts = [
                mount for mount in mounts
                if mount.get("Type") == "bind" and mount.get("Destination") ==
                "/docker-entrypoint-initdb.d/20-test-app-role.sh"
            ]
            if (
                len(volume_mounts) != 1
                or volume_mounts[0].get("Name") != volume
                or volume_mounts[0].get("Destination") != "/var/lib/postgresql/data"
                or volume_mounts[0].get("RW") is not True
                or len(init_scripts) != 1
                or init_scripts[0].get("RW") is not False
                or not init_scripts[0].get("Source", "").endswith("initialize_test_app_role.sh")
            ):
                raise UnsafeTestEnvironment("PostgreSQL must use its dedicated volume and read-only role initializer")
        if service in {"test-api", "test-worker", "test-frontend"} and mounts:
            raise UnsafeTestEnvironment(f"Application service has unexpected mounted files: {service}")
        if service == "test-redis":
            volume_mounts = [mount for mount in mounts if mount.get("Type") == "volume"]
            bind_mounts = [mount for mount in mounts if mount.get("Type") == "bind"]
            if (
                len(volume_mounts) != 1
                or volume_mounts[0].get("Name") != volume
                or volume_mounts[0].get("Destination") != "/data"
                or volume_mounts[0].get("RW") is not True
                or len(bind_mounts) != 1
                or bind_mounts[0].get("Destination") != "/usr/local/bin/start-isolated-test-redis.sh"
                or bind_mounts[0].get("RW") is not False
                or not bind_mounts[0].get("Source", "").endswith("start_isolated_test_redis.sh")
            ):
                raise UnsafeTestEnvironment("Redis has unexpected or non-dedicated mounts")

    network = json.loads(run("docker", "network", "inspect", network_name))[0]
    network_labels = network.get("Labels", {})
    if (
        network.get("Internal") is not True
        or network_labels.get("com.docker.compose.project") != project
        or network_labels.get("vividgen.acceptance.run") != target.instance_id
    ):
        raise UnsafeTestEnvironment("The isolated test network permits external routing")

    # Every service this run's Compose file attaches to the internal network.
    # The check is an explicit allow-list, never "any label from this run".
    internal_network_services = frozenset({
        "test-postgres",
        "test-redis",
        "test-migrate-core",
        "test-migrate-auth",
        "test-api",
        "test-worker",
        "test-frontend",
    })

    def assert_run_owned_endpoints(
        inspected: Mapping[str, object],
        name: str,
        allowed_services: frozenset[str],
        expected_container_ids: Mapping[str, str],
        *,
        runner_allowed: bool,
    ) -> None:
        """Every endpoint on a run network must be an authorised container.

        A network's endpoint table is the authoritative answer to "who is
        attached": the container identity must be the one this run resolved (or
        a run-labelled one-off), the service must be in this network's
        allow-list, and the pytest runner may only appear on the internal
        network while its execution phase is actually running.
        """
        endpoints = inspected.get("Containers")
        if not isinstance(endpoints, Mapping):
            raise UnsafeTestEnvironment(
                f"Network {name} endpoint inventory is not readable"
            )
        for endpoint_id in endpoints:
            endpoint = json.loads(run("docker", "inspect", str(endpoint_id)))[0]
            endpoint_labels = endpoint.get("Config", {}).get("Labels") or {}
            if (
                endpoint_labels.get("com.docker.compose.project") != project
                or endpoint_labels.get("vividgen.acceptance.run") != target.instance_id
            ):
                raise UnsafeTestEnvironment(
                    f"Foreign container endpoint attached to the run network {name}"
                )
            endpoint_service = endpoint_labels.get("com.docker.compose.service")
            if endpoint_service not in allowed_services:
                raise UnsafeTestEnvironment(
                    f"An unauthorised service is attached to the run network {name}"
                )
            if endpoint_service == "test-runner":
                if not runner_allowed:
                    raise UnsafeTestEnvironment(
                        "The acceptance test runner is attached to a network it is not authorised for"
                    )
                if endpoint.get("State", {}).get("Running") is not True:
                    raise UnsafeTestEnvironment(
                        "The acceptance test runner is attached outside its execution phase"
                    )
                continue
            expected_id = expected_container_ids.get(endpoint_service)
            if expected_id is not None and (
                str(endpoint_id)[:12] != str(expected_id)[:12]
            ):
                raise UnsafeTestEnvironment(
                    f"The {name} endpoint for {endpoint_service} is not the container this run resolved"
                )

    assert_run_owned_endpoints(
        network,
        network_name,
        internal_network_services,
        container_ids,
        runner_allowed=True,
    )

    edge_name = f"{project}_edge"
    if any(service in _HOST_REACHABLE_SERVICES for service in container_ids):
        edge_network = json.loads(run("docker", "network", "inspect", edge_name))[0]
        edge_labels = edge_network.get("Labels", {})
        if (
            edge_network.get("Internal") is not False
            or edge_labels.get("com.docker.compose.project") != project
            or edge_labels.get("vividgen.acceptance.run") != target.instance_id
        ):
            raise UnsafeTestEnvironment(
                "The host-facing acceptance network is not owned by this test run"
            )
        assert_run_owned_endpoints(
            edge_network,
            edge_name,
            _HOST_REACHABLE_SERVICES,
            container_ids,
            runner_allowed=False,
        )
    for service, cid in container_ids.items():
        record = json.loads(run("docker", "inspect", cid))[0]
        attached = set(record.get("NetworkSettings", {}).get("Networks", {}))
        expected = {network_name}
        if service in _HOST_REACHABLE_SERVICES:
            expected = expected | {edge_name}
        if attached != expected:
            raise UnsafeTestEnvironment(
                "An isolated test service is attached to an unexpected network"
            )
