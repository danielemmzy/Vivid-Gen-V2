import pytest

from app.core.exceptions import InvalidGenerationParamsError
from app.workflows.podcast import validate_owned_source_key
from app.workflows.shorts import validate_owned_media_key


def test_podcast_source_key_must_be_under_authenticated_user_direct_upload_prefix():
    assert validate_owned_source_key(
        "inputs/user_1/direct/podcastSource/audio.mp3",
        user_id="user_1",
        input_prefix="inputs",
    )


@pytest.mark.parametrize(
    "key",
    [
        "inputs/user_2/direct/podcastSource/audio.mp3",
        "inputs/user_1/other/audio.mp3",
        "inputs/user_1/direct/podcastSource/../other.mp3",
        "https://example.test/audio.mp3",
    ],
)
def test_podcast_source_rejects_unowned_or_malformed_keys(key):
    with pytest.raises(InvalidGenerationParamsError):
        validate_owned_source_key(key, user_id="user_1", input_prefix="inputs")


def test_shorts_accepts_only_owned_generated_or_direct_upload_keys():
    assert validate_owned_media_key(
        "generations/user_1/projects/project_1/master.mp4", user_id="user_1", input_prefix="inputs"
    )
    assert validate_owned_media_key(
        "inputs/user_1/direct/shortsSource/source.mp4", user_id="user_1", input_prefix="inputs"
    )


@pytest.mark.parametrize(
    "key",
    [
        "generations/user_2/projects/project_1/master.mp4",
        "inputs/user_2/direct/shortsSource/source.mp4",
        "inputs/user_1/direct/shortsSource/../other.mp4",
    ],
)
def test_shorts_rejects_other_users_or_malformed_keys(key):
    with pytest.raises(InvalidGenerationParamsError):
        validate_owned_media_key(key, user_id="user_1", input_prefix="inputs")
