from copy import deepcopy

import pytest

from app.testing import isolation
from app.testing.isolation import UnsafeTestEnvironment, validate_isolated_test_environment


@pytest.fixture
def isolated_env():
    instance = "9e2eaf0d-6226-4a91-bcd8-e5bd17c4d0f1"
    return {
        "APP_ENV": "test",
        "VIVIDGEN_TEST_INSTANCE_ID": instance,
        "VIVIDGEN_EXPECTED_TEST_INSTANCE_ID": instance,
        "VIVIDGEN_TEST_COMPOSE_PROJECT": f"vividgen-accept-{instance}",
        "VIVIDGEN_TEST_EXTERNAL_EFFECTS_DISABLED": "true",
        "VIVIDGEN_TEST_POSTGRES_CLUSTER_NAME": f"vividgen-test-{instance}",
        "TEST_DATABASE_URL": "postgresql+asyncpg://vividgen_app:secret@127.0.0.1:55432/vividgen_p0_test",
        "DATABASE_URL": "postgresql+asyncpg://vividgen_app:secret@127.0.0.1:55432/vividgen_p0_test",
        "TEST_REDIS_URL": "redis://:secret@127.0.0.1:56479/15",
        "REDIS_URL": "redis://:secret@127.0.0.1:56479/15",
    }


def test_accepts_explicit_isolated_test_identity(isolated_env):
    target = validate_isolated_test_environment(isolated_env)
    assert target.instance_id == isolated_env["VIVIDGEN_TEST_INSTANCE_ID"]
    assert target.postgres_cluster_name == isolated_env["VIVIDGEN_TEST_POSTGRES_CLUSTER_NAME"]


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("APP_ENV", "development"),
        ("VIVIDGEN_EXPECTED_TEST_INSTANCE_ID", "another-instance"),
        ("VIVIDGEN_TEST_COMPOSE_PROJECT", "vividgen-p0-test"),
        ("VIVIDGEN_TEST_COMPOSE_PROJECT", "vividgen-accept-another-instance"),
        ("VIVIDGEN_TEST_EXTERNAL_EFFECTS_DISABLED", "false"),
        ("DATABASE_URL", "postgresql://postgres:postgres@localhost:5432/vividgen"),
        ("TEST_DATABASE_URL", "postgresql://postgres:postgres@localhost:55432/vividgen_test"),
        ("VIVIDGEN_TEST_POSTGRES_CLUSTER_NAME", "postgres"),
        ("TEST_DATABASE_URL", "postgresql+asyncpg://vividgen_test:admin@127.0.0.1:55432/vividgen_p0_test"),
        ("TEST_REDIS_URL", "redis://localhost:6379/0"),
        ("REDIS_URL", "redis://localhost:6379/0"),
    ],
)
def test_rejects_unsafe_or_development_identity(isolated_env, name, value):
    changed = deepcopy(isolated_env)
    changed[name] = value
    with pytest.raises(UnsafeTestEnvironment):
        validate_isolated_test_environment(changed)


def test_rejects_missing_identity_even_on_approved_port(isolated_env):
    del isolated_env["VIVIDGEN_EXPECTED_TEST_INSTANCE_ID"]
    with pytest.raises(UnsafeTestEnvironment):
        validate_isolated_test_environment(isolated_env)


def test_rejects_requested_but_not_active_host_port_binding():
    container = {
        "Name": "/test-api",
        "HostConfig": {
            "PortBindings": {"8000/tcp": [{"HostIp": "127.0.0.1", "HostPort": "58001"}]}
        },
        "NetworkSettings": {"Ports": {"8000/tcp": []}},
    }

    with pytest.raises(UnsafeTestEnvironment, match="active approved localhost port binding"):
        isolation.verify_active_port_binding(container, "test-api", "58001")


@pytest.mark.parametrize(
    "active_binding",
    [
        {"HostIp": "0.0.0.0", "HostPort": "58001"},
        {"HostIp": "127.0.0.1", "HostPort": "58002"},
    ],
)
def test_rejects_active_port_bound_outside_approved_target(active_binding):
    container = {
        "Name": "/test-api",
        "HostConfig": {
            "PortBindings": {"8000/tcp": [{"HostIp": "127.0.0.1", "HostPort": "58001"}]}
        },
        "NetworkSettings": {"Ports": {"8000/tcp": [active_binding]}},
    }

    with pytest.raises(UnsafeTestEnvironment, match="active approved localhost port binding"):
        isolation.verify_active_port_binding(container, "test-api", "58001")


@pytest.mark.parametrize("section", ["HostConfig", "NetworkSettings"])
def test_rejects_an_extra_public_listener_even_when_loopback_is_present(section):
    good = {"HostIp": "127.0.0.1", "HostPort": "58001"}
    record = {
        "HostConfig": {"PortBindings": {"8000/tcp": [good.copy()]}},
        "NetworkSettings": {"Ports": {"8000/tcp": [good.copy()]}},
    }
    ports_key = "PortBindings" if section == "HostConfig" else "Ports"
    record[section][ports_key]["8000/tcp"].append({"HostIp": "0.0.0.0", "HostPort": "58001"})
    with pytest.raises(UnsafeTestEnvironment):
        isolation.verify_active_port_binding(record, "test-api", "58001")


def test_accepts_active_approved_localhost_port_binding():
    container = {
        "Name": "/test-api",
        "HostConfig": {
            "PortBindings": {"8000/tcp": [{"HostIp": "127.0.0.1", "HostPort": "58001"}]}
        },
        "NetworkSettings": {
            "Ports": {"8000/tcp": [{"HostIp": "127.0.0.1", "HostPort": "58001"}]}
        },
    }

    isolation.verify_active_port_binding(container, "test-api", "58001")


def test_rejects_internal_service_that_publishes_any_port():
    clean = {"HostConfig": {"PortBindings": {}}, "NetworkSettings": {"Ports": {}}}
    isolation.verify_no_published_ports(clean, "test-worker")
    with pytest.raises(UnsafeTestEnvironment, match="unexpectedly publishes ports"):
        isolation.verify_no_published_ports(
            {
                "HostConfig": {"PortBindings": {"8000/tcp": [{"HostIp": "127.0.0.1", "HostPort": "58002"}]}},
                "NetworkSettings": {"Ports": {"8000/tcp": []}},
            },
            "test-worker",
        )


def _service_env(isolated_env, service):
    instance = isolated_env["VIVIDGEN_TEST_INSTANCE_ID"]
    target = validate_isolated_test_environment(isolated_env)
    base = {
        "APP_ENV": "test",
        "VIVIDGEN_TEST_INSTANCE_ID": instance,
        "VIVIDGEN_EXPECTED_TEST_INSTANCE_ID": instance,
        "VIVIDGEN_TEST_EXTERNAL_EFFECTS_DISABLED": "true",
        "DATABASE_URL": "postgresql+asyncpg://vividgen_app:app-secret@test-postgres:5432/vividgen_p0_test",
        "TEST_DATABASE_URL": "postgresql+asyncpg://vividgen_app:app-secret@test-postgres:5432/vividgen_p0_test",
        "REDIS_URL": "redis://:redis-secret@test-redis:6379/15",
        "TEST_REDIS_URL": "redis://:redis-secret@test-redis:6379/15",
        "GENERATION_PROVIDER": "fake",
        "EMAIL_PROVIDER": "capture",
    }
    if service == "test-postgres":
        environment = {
            "POSTGRES_USER": "vividgen_test",
            "POSTGRES_DB": "vividgen_p0_test",
            "POSTGRES_PASSWORD": "postgres-owner-secret",
            "VIVIDGEN_TEST_APP_PASSWORD": "app-secret",
            "VIVIDGEN_TEST_MIGRATE_PASSWORD": "migrate-secret",
            "VIVIDGEN_TEST_INSTANCE_ID": instance,
        }
    elif service == "test-redis":
        environment = {
            "REDIS_TEST_PASSWORD": "redis-secret",
            "VIVIDGEN_TEST_INSTANCE_ID": instance,
        }
    elif service == "test-migrate-core":
        environment = {
            "APP_ENV": "test",
            "VIVIDGEN_TEST_INSTANCE_ID": instance,
            "VIVIDGEN_TEST_EXTERNAL_EFFECTS_DISABLED": "true",
            "GENERATION_PROVIDER": "fake",
            "DATABASE_URL": "postgresql+asyncpg://vividgen_migrate:migrate-secret@test-postgres:5432/vividgen_p0_test",
        }
    elif service == "test-migrate-auth":
        environment = {
            "DATABASE_URL": "postgresql://vividgen_migrate:migrate-secret@test-postgres:5432/vividgen_p0_test?schema=auth"
        }
    elif service == "test-frontend":
        environment = {
            "NODE_ENV": "production",
            "APP_ENV": "test",
            "VIVIDGEN_TEST_INSTANCE_ID": instance,
            "VIVIDGEN_EXPECTED_TEST_INSTANCE_ID": instance,
            "VIVIDGEN_TEST_EXTERNAL_EFFECTS_DISABLED": "true",
            "DATABASE_URL": "postgresql://vividgen_app:app-secret@test-postgres:5432/vividgen_p0_test?schema=auth",
            "TEST_DATABASE_URL": "postgresql://vividgen_app:app-secret@test-postgres:5432/vividgen_p0_test?schema=auth",
            "BACKEND_API_URL": "http://test-api:8000",
            "BETTER_AUTH_URL": "http://127.0.0.1:13001",
            "BETTER_AUTH_TRUSTED_ORIGINS": "http://127.0.0.1:13001",
            "BETTER_AUTH_SECRET": "a" * 40,
            "POLAR_ACCESS_TOKEN": "test-disabled",
            "POLAR_WEBHOOK_SECRET": "polar-test-only-secret",
            "EMAIL_PROVIDER": "capture",
        }
    else:
        environment = dict(base)
    return target, environment


@pytest.mark.parametrize(
    "service",
    [
        "test-postgres",
        "test-redis",
        "test-migrate-core",
        "test-migrate-auth",
        "test-api",
        "test-worker",
        "test-frontend",
    ],
)
def test_accepts_declared_isolated_service_environment(isolated_env, service):
    target, environment = _service_env(isolated_env, service)
    isolation.validate_service_environment(service, environment, target)


@pytest.mark.parametrize(
    ("service", "key", "value"),
    [
        ("test-worker", "FAL_KEY", "live-key"),
        ("test-worker", "POLAR_ACCESS_TOKEN", "live-token"),
        ("test-worker", "GENERATION_PROVIDER", "fal"),
        ("test-worker", "EMAIL_PROVIDER", "ses"),
        ("test-worker", "DATABASE_URL", "postgresql+asyncpg://postgres:postgres@test-postgres:5432/vividgen_p0_test"),
        ("test-migrate-core", "DATABASE_URL", "postgresql+asyncpg://vividgen_app:app-secret@test-postgres:5432/vividgen_p0_test"),
        ("test-migrate-auth", "DATABASE_URL", "postgresql://vividgen_migrate:migrate-secret@test-postgres:5432/vividgen_p0_test?schema=core"),
        ("test-frontend", "NODE_ENV", "test"),
        ("test-frontend", "APP_ENV", "production"),
        ("test-frontend", "VIVIDGEN_TEST_INSTANCE_ID", "another-instance"),
        ("test-frontend", "VIVIDGEN_TEST_EXTERNAL_EFFECTS_DISABLED", "false"),
        ("test-frontend", "EMAIL_PROVIDER", "ses"),
        ("test-frontend", "SES_REGION", "us-east-1"),
        ("test-frontend", "BETTER_AUTH_URL", "http://example.com:13001"),
        ("test-frontend", "BETTER_AUTH_SECRET", "short"),
        ("test-frontend", "DATABASE_URL", "postgresql://vividgen_migrate:migrate-secret@test-postgres:5432/vividgen_p0_test?schema=auth"),
        ("test-postgres", "POSTGRES_PASSWORD", "postgres"),
        ("test-postgres", "VIVIDGEN_TEST_APP_PASSWORD", "postgres-owner-secret"),
        ("test-redis", "REDIS_TEST_PASSWORD", "vividgen"),
    ],
)
def test_rejects_unsafe_service_environment(isolated_env, service, key, value):
    target, environment = _service_env(isolated_env, service)
    environment[key] = value
    with pytest.raises(UnsafeTestEnvironment):
        isolation.validate_service_environment(service, environment, target)
