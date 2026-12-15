import pytest
from pydantic import ValidationError

from app.core.exceptions import InvalidGenerationParamsError
from app.schemas.generation import GenerationEstimateRequest, TextToImageRequest
from app.services.generation.service import GenerationService


def test_text_to_image_rejects_unsupported_multiple_outputs():
    with pytest.raises(ValidationError):
        TextToImageRequest(prompt="single output only", num_images=2)


def test_generation_estimate_rejects_unsupported_multiple_outputs():
    with pytest.raises(ValidationError):
        GenerationEstimateRequest(generation_type="text_to_image", num_images=2)


@pytest.mark.asyncio
async def test_generation_service_rejects_multiple_outputs_before_database_access():
    service = GenerationService(session=object())

    with pytest.raises(InvalidGenerationParamsError) as exc_info:
        await service.create(
            user_id="synthetic-user",
            generation_type="text_to_image",
            model_id="synthetic-model",
            prompt="single output only",
            num_images=2,
        )

    assert exc_info.value.details["code"] == "MULTI_OUTPUT_UNAVAILABLE"
