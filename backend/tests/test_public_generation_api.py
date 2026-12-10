from app.schemas.generation import (
    GenerationEstimateResponse,
    GenerationResponse,
    ModelCatalogResponse,
    ProductionEstimateResponse,
)
from app.mappers.generation import public_error_code


def test_generation_response_keeps_credit_status_but_hides_provider_details():
    response = GenerationResponse.model_validate(
        {
            "id": "gen_1",
            "status": "failed",
            "type": "text_to_video",
            "model_id": "model_1",
            "credits_reserved": 20,
            "credits_charged": 0,
            "estimated_provider_cost_usd": 0.22,
            "actual_provider_cost_usd": 0.31,
            "actual_cost_source": "provider_invoice",
            "retry_count": 1,
            "error_code": "GENERATION_FAILED",
            "error_message": "Raw provider response body",
            "provider_cancel_status": "CANCEL_REQUESTED",
        }
    )

    public = response.model_dump()
    assert public["credits_reserved"] == 20
    assert public["credits_charged"] == 0
    assert not {
        "estimated_provider_cost_usd",
        "actual_provider_cost_usd",
        "actual_cost_source",
        "retry_count",
        "error_message",
        "provider_cancel_status",
    } & public.keys()


def test_generation_estimate_exposes_credit_quote_not_provider_economics():
    response = GenerationEstimateResponse.model_validate(
        {
            "generation_type": "text_to_video",
            "model_id": "model_1",
            "model_name": "Model One",
            "provider": "provider-internal",
            "provider_model_id": "provider/model-v1",
            "quality_tier": "standard",
            "estimated_provider_cost_usd": 0.22,
            "estimated_reservation_cost_usd": 0.25,
            "credits_to_reserve": 20,
            "credit_usd_value": 0.0125,
            "pricing_strategy": "provider_cost_plus_margin",
            "cost_estimate_basis": "private contract rate",
            "cost_rate_version": "2026-12",
            "capabilities": {
                "resolutions": ["720p"],
                "cost_estimate_basis": "private contract rate",
            },
        }
    )

    public = response.model_dump()
    assert public["credits_to_reserve"] == 20
    assert "model_name" in public
    assert not {
        "provider",
        "provider_model_id",
        "estimated_provider_cost_usd",
        "estimated_reservation_cost_usd",
        "credit_usd_value",
        "pricing_strategy",
        "cost_estimate_basis",
        "cost_rate_version",
    } & public.keys()


def test_production_estimate_exposes_total_credits_not_provider_cost():
    response = ProductionEstimateResponse.model_validate(
        {
            "generation_type": "text_to_video",
            "target_duration_seconds": 30,
            "model_id": "model_1",
            "model_name": "Model One",
            "provider": "provider-internal",
            "provider_model_id": "provider/model-v1",
            "quality_tier": "standard",
            "resolution": "720p",
            "max_shot_duration_seconds": 5,
            "shot_count": 6,
            "scene_count_estimate": 6,
            "billable_generation_seconds": 30,
            "estimated_provider_cost_usd": 0.66,
            "credits_to_reserve": 60,
            "credit_usd_value": 0.011,
            "pricing_strategy": "provider_cost_plus_margin",
            "cost_estimate_basis": "private contract rate",
            "cost_rate_version": "2026-12",
            "capabilities": {
                "resolutions": ["720p"],
                "cost_estimate_basis": "private contract rate",
                "provider_resolution": "internal-provider-size",
            },
            "included": [],
            "excluded": [],
            "note": "Example",
        }
    )

    public = response.model_dump()
    assert public["credits_to_reserve"] == 60
    assert public["resolution"] == "720p"
    assert not {
        "provider",
        "provider_model_id",
        "estimated_provider_cost_usd",
        "credit_usd_value",
        "pricing_strategy",
        "cost_estimate_basis",
        "cost_rate_version",
    } & public.keys()


def test_model_catalog_projects_only_user_facing_fields():
    response = ModelCatalogResponse.model_validate(
        {
            "models": [
                {
                    "id": "model_1",
                    "name": "Model One",
                    "type": "text_to_video",
                    "execution_family": "fal",
                    "unit": "second",
                    "provider": "provider-internal",
                    "provider_model_id": "provider/model-v1",
                    "price": 0.022,
                    "credits_per_unit": 2,
                    "provider_configured": True,
                    "required_plan": "free",
                    "cost_estimate_basis": "private contract rate",
                    "capabilities": {
                        "resolutions": ["720p"],
                        "duration_options": [5],
                        "pricing_strategy": "provider_cost_plus_margin",
                        "cost_estimate_basis": "private contract rate",
                    },
                }
            ]
        }
    )

    public = response.model_dump()
    item = public["models"][0]
    assert item["id"] == "model_1"
    assert item["credits_per_unit"] == 2
    assert item["capabilities"]["resolutions"] == ["720p"]
    assert not {
        "provider",
        "provider_model_id",
        "price",
        "cost_estimate_basis",
    } & item.keys()
    assert not {"pricing_strategy", "cost_estimate_basis"} & item["capabilities"].keys()


def test_generation_error_mapping_keeps_only_safe_customer_states():
    assert public_error_code("PROVIDER_OUTCOME_UNKNOWN") == "PROVIDER_OUTCOME_UNKNOWN"
    assert public_error_code("PROVIDER_TIMEOUT_INTERNAL") == "GENERATION_FAILED"
    assert public_error_code(None) is None
