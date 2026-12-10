import pytest
from pydantic import ValidationError

from app.schemas.generation import TextToImageRequest


def test_text_to_image_rejects_unsupported_multiple_outputs():
    with pytest.raises(ValidationError):
        TextToImageRequest(prompt="single output only", num_images=2)
