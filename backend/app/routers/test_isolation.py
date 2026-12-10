"""Test-runtime identity probe; never mounted outside APP_ENV=test."""

from fastapi import APIRouter, HTTPException

from app.core.config import settings
from app.testing.isolation import (
    UnsafeTestEnvironment,
    validate_isolated_test_environment,
    verify_live_isolated_test_services,
)

# This is an API router module, not a pytest module. Its filename otherwise
# causes pytest to collect the route handler below as a test function.
__test__ = False

router = APIRouter(tags=["test isolation"])


@router.get("/__test/isolation", include_in_schema=False)
async def test_isolation_identity():
    if settings.app_env != "test":
        raise HTTPException(status_code=404)
    try:
        target = validate_isolated_test_environment()
        if settings.database_url != target.database_url or settings.redis_url != target.redis_url:
            raise UnsafeTestEnvironment("Application endpoint mismatch")
        await verify_live_isolated_test_services(target)
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Isolated test service identity is unverified") from exc
    return {"isolated": True, "instance_id": target.instance_id}
