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
