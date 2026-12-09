"""Editor timeline contract: v1 compatibility, bounds, revisions, fades."""
from __future__ import annotations

import json

import pytest

from app.core.exceptions import EditorTimelineConflict, EditorTimelineInvalid
from app.services.editor.timeline import (
    DEFAULT_FADE_SECONDS,
    MAX_TIMELINE_BYTES,
    normalize_timeline,
    prepare_timeline_save,
    stored_revision,
)


def v1_document() -> dict:
    return {
        "version": 1,
        "clips": [
            {
                "id": "clip_1",
                "shotId": "shot_1",
                "title": "Opening",
                "prompt": "A wide shot",
                "duration": 8,
                "trimStart": 0.5,
                "trimEnd": 0.5,
                "transition": "dissolve",
                "volume": 90,
                "muted": False,
            }
        ],
        "textLayers": [
            {"id": "text_1", "text": "Hello", "start": 1, "duration": 2, "style": "title"}
        ],
        "audioLayers": [
            {
                "id": "audio_1",
                "name": "Bed",
                "assetId": None,
                "start": 0,
                "duration": 6,
                "volume": 80,
                "kind": "music",
            }
        ],
        "aspectRatio": "16:9",
        "zoom": 1,
        "selectedId": None,
    }


def test_v1_is_upgraded_to_v2_and_keeps_camel_case_output() -> None:
    timeline = normalize_timeline(v1_document())

    assert timeline.version == 2
    assert timeline.revision == 0
    assert timeline.asset_layers == []
    assert timeline.captions.enabled is True
    # The renderer never implemented dissolve/wipe.
    assert timeline.clips[0].transition == "none"
    assert timeline.clips[0].output_duration == 7.0
    # Text position/size are derived from the v1 style.
    assert timeline.text_layers[0].position == "top_center"
    assert timeline.text_layers[0].size == "md"
    # v1 audio had no source; an upload/project asset is the safe default.
    assert timeline.audio_layers[0].source == "upload"

    persisted = timeline.model_dump(by_alias=True, mode="json")
    assert persisted["textLayers"][0]["position"] == "top_center"
    assert persisted["audioLayers"][0]["source"] == "upload"
    assert persisted["clips"][0]["shotId"] == "shot_1"
    assert persisted["assetLayers"] == []
    assert persisted["aspectRatio"] == "16:9"


def test_brandkit_and_library_audio_sources_are_inferred() -> None:
    document = v1_document()
    document["audioLayers"] = [
        {
            "id": "brand",
            "name": "Logo sting",
            "assetId": "brandkit:kit_1:music",
            "start": 0,
            "duration": 2,
            "volume": 50,
            "kind": "music",
        },
        {
            "id": "library",
            "name": "Whoosh",
            "assetId": "library:lib_sfx_whoosh_01",
            "start": 1,
            "duration": 1,
            "volume": 60,
            "kind": "sfx",
        },
    ]

    timeline = normalize_timeline(document)

    assert timeline.audio_layers[0].source == "brand_kit"
    assert timeline.audio_layers[1].source == "library"


def test_first_save_assigns_revision_one_and_second_save_increments() -> None:
    first = prepare_timeline_save(v1_document(), base_revision=0, stored=None)
    assert first.revision == 1
    assert first.timeline["revision"] == 1

    second = prepare_timeline_save(first.timeline, base_revision=1, stored=first.timeline)
    assert second.revision == 2
    assert second.timeline["revision"] == 2
    # The caller cannot smuggle in its own revision.
    assert second.timeline["version"] == 2


def test_stale_base_revision_is_a_conflict_and_does_not_mutate_stored() -> None:
    stored = {"version": 2, "revision": 4, "clips": [], "textLayers": [], "audioLayers": []}
    before = json.loads(json.dumps(stored))

    with pytest.raises(EditorTimelineConflict) as error:
        prepare_timeline_save(v1_document(), base_revision=3, stored=stored)

    assert error.value.http_status == 409
    assert error.value.details["current_revision"] == 4
    assert error.value.details["current_timeline"] == before
    assert stored == before


@pytest.mark.parametrize("stored_value", [None, {}, {"revision": "7"}, {"revision": -2}, {"revision": True}])
def test_missing_or_malformed_stored_revision_is_zero(stored_value) -> None:
    assert stored_revision(stored_value) == 0


def test_unknown_version_is_rejected_not_guessed() -> None:
    document = v1_document()
    document["version"] = 3

    with pytest.raises(EditorTimelineInvalid) as error:
        normalize_timeline(document)

    assert error.value.details["errors"][0]["path"] == "version"


def test_clip_and_layer_bounds_are_enforced() -> None:
    document = v1_document()
    clip = document["clips"][0]
    document["clips"] = [{**clip, "id": f"clip_{index}"} for index in range(301)]

    with pytest.raises(EditorTimelineInvalid) as error:
        normalize_timeline(document)

    assert any(
        item["path"] == "clips" for item in error.value.details["errors"]
    )


def test_serialized_timeline_is_bounded_to_500kb() -> None:
    document = v1_document()
    clip = document["clips"][0]
    document["clips"] = [
        {**clip, "id": f"clip_{index}", "prompt": "x" * 2000} for index in range(300)
    ]

    with pytest.raises(EditorTimelineInvalid) as error:
        normalize_timeline(document)

    assert error.value.details["errors"][0]["message"].startswith("must be 500 KB")
    assert MAX_TIMELINE_BYTES == 500_000


def test_fade_longer_than_neighbour_limit_is_rejected() -> None:
    document = v1_document()
    document["clips"] = [
        {
            "id": "a",
            "shotId": "shot_1",
            "prompt": "a",
            "duration": 1,
            "transition": "fade",
            "transitionDuration": 0.5,
            "volume": 100,
            "muted": False,
        },
        {
            "id": "b",
            "shotId": "shot_2",
            "prompt": "b",
            "duration": 10,
            "transition": "none",
            "volume": 100,
            "muted": False,
        },
    ]

    with pytest.raises(EditorTimelineInvalid) as error:
        normalize_timeline(document)

    assert error.value.details["errors"][0]["path"] == "clips.0.transitionDuration"


def test_fade_defaults_and_valid_neighbours_are_accepted() -> None:
    document = v1_document()
    base = {
        "shotId": "shot_1",
        "prompt": "p",
        "duration": 10,
        "volume": 100,
        "muted": False,
    }
    document["clips"] = [
        {**base, "id": "a", "transition": "fade"},
        {**base, "id": "b", "transition": "fade", "transitionDuration": 0.5},
        {**base, "id": "c", "transition": "none"},
    ]

    timeline = normalize_timeline(document)

    assert timeline.clips[0].transition_duration == DEFAULT_FADE_SECONDS
    assert timeline.clips[1].transition_duration == 0.5


def test_trim_must_leave_a_positive_source() -> None:
    document = v1_document()
    document["clips"][0]["trimEnd"] = 7.5

    with pytest.raises(EditorTimelineInvalid) as error:
        normalize_timeline(document)

    assert error.value.details["errors"][0]["path"].startswith("clips.0")


def test_text_timing_outside_the_window_is_rejected() -> None:
    document = v1_document()
    document["textLayers"][0]["start"] = 3599
    document["textLayers"][0]["duration"] = 5

    with pytest.raises(EditorTimelineInvalid) as error:
        normalize_timeline(document)

    assert error.value.details["errors"][0]["path"].startswith("textLayers.0")


def test_asset_layers_validate_opacity_and_timing() -> None:
    document = v1_document()
    document["assetLayers"] = [
        {
            "id": "layer_1",
            "assetId": "lib_badge_new_01",
            "start": 0,
            "duration": 3,
            "position": "bottom_right",
            "size": "md",
            "opacity": 0.8,
        }
    ]

    timeline = normalize_timeline(document)
    assert timeline.asset_layers[0].opacity == 0.8

    document["assetLayers"][0]["opacity"] = 1.5
    with pytest.raises(EditorTimelineInvalid) as error:
        normalize_timeline(document)
    assert error.value.details["errors"][0]["path"] == "assetLayers.0.opacity"


def test_unknown_keys_are_ignored_for_forward_compatibility() -> None:
    document = v1_document()
    document["futureField"] = {"anything": True}
    document["clips"][0]["futureClipField"] = 1

    timeline = normalize_timeline(document)

    assert timeline.version == 2
    assert not hasattr(timeline, "futureField")


def test_naive_nan_json_is_rejected_cleanly() -> None:
    document = v1_document()
    document["clips"][0]["duration"] = float("nan")

    with pytest.raises(EditorTimelineInvalid):
        normalize_timeline(document)
