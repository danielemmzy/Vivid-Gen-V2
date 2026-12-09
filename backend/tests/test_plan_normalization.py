"""The Director boundary must always produce an approvable plan.

Two independent failures motivated these tests, both observed on a real
image-led storyboard:

1. The Director returned three `generated_image` scenes with
   `continuity_mode="character"`. Nothing in the render path can turn a still
   into a clip, so `plan_validator` reported "Only 0s of the 15s timeline is
   executable" and the user could not leave the storyboard screen.
2. The same plan referenced `uploads/{user}/imageToVideoSource/....png`, the
   exact key the image-to-video workflow tells the Director to use, but the
   validator's purpose allowlist did not include that prefix.

`plan_normalizer.normalize_plan_for_render` narrows the first case
deterministically, and the validator now checks key ownership rather than the
upload purpose.
"""
from app.core.config import settings
from app.orchestration.executor import is_scene_executable
from app.orchestration.plan_normalizer import normalize_plan_for_render
from app.orchestration.plan_validator import _is_owned_upload_key
from app.orchestration.planner import director_tool_schema
from app.orchestration.production_plan import ProductionPlan, ScenePlan

USER_ID = "user_test"

SCENE_DEFAULTS = {
    "purpose": "hook",
    "visual_prompt": "Close-up of the product on a windowsill at sunrise.",
}


def _scene(**overrides) -> ScenePlan:
    return ScenePlan(**{**SCENE_DEFAULTS, **overrides})


def _plan(scenes, duration_seconds=15, **overrides) -> ProductionPlan:
    return ProductionPlan(
        project_type="product_video",
        title="Health 101",
        duration_seconds=duration_seconds,
        scenes=scenes,
        **overrides,
    )


def test_director_schema_only_offers_renderable_scene_types():
    schema = director_tool_schema()
    visual_type = schema["$defs"]["ScenePlan"]["properties"]["visual_type"]
    assert visual_type["enum"] == ["generated_video"]


def test_image_scenes_become_generated_video_and_stay_executable():
    plan = _plan([
        _scene(scene_number=1, duration_seconds=5, visual_type="generated_image", continuity_mode="character", character_id="char_1"),
        _scene(scene_number=2, duration_seconds=5, visual_type="generated_image", continuity_mode="character", character_id="char_1"),
        _scene(scene_number=3, duration_seconds=5, visual_type="generated_image", continuity_mode="character", character_id="char_1"),
    ])

    normalized = normalize_plan_for_render(plan)

    assert {scene.visual_type for scene in normalized.scenes} == {"generated_video"}
    # Character continuity is meaningful again once the scene is a clip.
    assert {scene.continuity_mode for scene in normalized.scenes} == {"character"}
    assert all(is_scene_executable(scene) for scene in normalized.scenes)
    assert normalized.total_scene_seconds() == normalized.duration_seconds


def test_non_clip_scene_types_are_coerced():
    plan = _plan([
        _scene(scene_number=1, duration_seconds=5, visual_type="text_graphic"),
        _scene(scene_number=2, duration_seconds=5, visual_type="stock_image", stock_source_url="https://example.test/a.jpg"),
        _scene(scene_number=3, duration_seconds=5, visual_type="user_asset"),
    ])

    normalized = normalize_plan_for_render(plan)

    assert all(scene.visual_type == "generated_video" for scene in normalized.scenes)
    # Keys that only make sense for the removed source type are cleared.
    assert all(scene.stock_source_url is None for scene in normalized.scenes)
    assert all(scene.source_asset_s3_key is None for scene in normalized.scenes)


def test_executable_stock_and_user_assets_are_preserved():
    plan = _plan([
        _scene(
            scene_number=1,
            duration_seconds=5,
            visual_type="stock_video",
            stock_source_url="https://example.test/clip.mp4",
        ),
        _scene(
            scene_number=2,
            duration_seconds=5,
            visual_type="user_asset",
            source_asset_s3_key=f"uploads/{USER_ID}/media/own.mp4",
        ),
        _scene(scene_number=3, duration_seconds=5),
    ])

    normalized = normalize_plan_for_render(plan)

    assert [scene.visual_type for scene in normalized.scenes] == [
        "stock_video",
        "user_asset",
        "generated_video",
    ]
    assert all(is_scene_executable(scene) for scene in normalized.scenes)


def test_duration_mismatch_is_redistributed():
    plan = _plan([_scene(scene_number=1, duration_seconds=4), _scene(scene_number=2, duration_seconds=4)], duration_seconds=20)

    normalized = normalize_plan_for_render(plan)

    assert normalized.total_scene_seconds() == 20
    assert all(2 <= scene.duration_seconds <= 30 for scene in normalized.scenes)


def test_unreachable_duration_is_left_for_the_validator():
    # Two scenes can express at most 60s; 120s is not achievable here and must
    # stay a specific validation error rather than being silently rewritten.
    plan = _plan([_scene(scene_number=1, duration_seconds=5), _scene(scene_number=2, duration_seconds=5)], duration_seconds=120)

    normalized = normalize_plan_for_render(plan)

    assert normalized.total_scene_seconds() != normalized.duration_seconds


def test_continuity_without_a_target_is_dropped():
    plan = _plan([
        _scene(scene_number=1, duration_seconds=5, continuity_mode="previous_final_frame"),
        _scene(scene_number=2, duration_seconds=5, continuity_mode="character"),
        _scene(scene_number=3, duration_seconds=5, continuity_mode="scene_reference"),
    ])

    normalized = normalize_plan_for_render(plan)

    assert normalized.scenes[0].continuity_mode == "none"
    assert normalized.scenes[0].reference_scene_number is None
    assert normalized.scenes[1].continuity_mode == "none"
    assert normalized.scenes[2].continuity_mode == "none"


def test_previous_final_frame_targets_the_preceding_scene():
    plan = _plan([
        _scene(scene_number=1, duration_seconds=5),
        _scene(scene_number=2, duration_seconds=5, continuity_mode="previous_final_frame"),
        _scene(scene_number=3, duration_seconds=5),
    ])

    normalized = normalize_plan_for_render(plan)

    assert normalized.scenes[1].reference_scene_number == 1
    assert normalized.scenes[1].continuity_mode == "previous_final_frame"


def test_duplicate_scene_numbers_are_rebuilt():
    plan = _plan([
        _scene(scene_number=1, duration_seconds=5),
        _scene(scene_number=1, duration_seconds=5),
    ], duration_seconds=10)

    normalized = normalize_plan_for_render(plan)

    assert [scene.scene_number for scene in normalized.scenes] == [1, 2]


def test_budget_profile_follows_the_finished_duration():
    short = normalize_plan_for_render(_plan([_scene(scene_number=1, duration_seconds=30), _scene(scene_number=2, duration_seconds=30)], duration_seconds=60, budget_profile="short_form"))
    assert short.budget_profile == "short_form"

    promoted = normalize_plan_for_render(_plan([_scene(scene_number=1, duration_seconds=30), _scene(scene_number=2, duration_seconds=30), _scene(scene_number=3, duration_seconds=30)], duration_seconds=90, budget_profile="short_form"))
    assert promoted.budget_profile == "long_form"


def test_normalization_is_idempotent():
    plan = _plan([
        _scene(scene_number=1, duration_seconds=5, visual_type="generated_image", continuity_mode="character", character_id="char_1"),
        _scene(scene_number=2, duration_seconds=5, visual_type="generated_image", continuity_mode="character", character_id="char_1"),
    ], duration_seconds=15)

    once = normalize_plan_for_render(plan)
    twice = normalize_plan_for_render(once)

    assert once.model_dump() == twice.model_dump()


def test_reference_images_are_validated_by_ownership_not_upload_purpose():
    prefix = f"{settings.s3_input_prefix.rstrip('/')}/{USER_ID}/"

    # The key the image-to-video workflow actually produces.
    assert _is_owned_upload_key(f"uploads/{USER_ID}/imageToVideoSource/hash.png", prefix)
    assert _is_owned_upload_key(f"uploads/{USER_ID}/url-reference/hash.png", prefix)

    assert not _is_owned_upload_key("uploads/other_user/imageToVideoSource/hash.png", prefix)
    assert not _is_owned_upload_key(f"uploads/{USER_ID}/../other_user/hash.png", prefix)
    assert not _is_owned_upload_key("https://evil.test/hash.png", prefix)
