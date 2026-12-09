"""Deterministic repair of a Director plan into something the render path can
actually execute.

Why this exists: `plan_validator.py` rejects plans that cannot become a video
(a scene type the executor drops, continuity on a still, a timeline that does
not match the requested duration). Rejecting is correct, but the Director is
an LLM: a free/queued model will occasionally emit `generated_image` scenes
with `continuity_mode="character"`, and the user is then stuck on the
storyboard screen with a 422 and no way forward.

The fix belongs at the boundary, not in the prompt: after parsing the
Director's output, coerce the plan into the subset of the contract the
renderer supports, deterministically. Nothing here asks the model again, so
it cannot fail, cannot add latency, and cannot invent content. It only
narrows choices the model was never entitled to make:

- A finished video is a concat of clips. `generated_image` / `stock_image` /
  `text_graphic` are not clips, so they become `generated_video` (which,
  with `reference_image_s3_key`/`character_id` set, is exactly image-to-video).
- `user_asset` / `stock_video` need a key/URL to be executable; without one
  they become `generated_video` instead of dead-ending the approval step.
- Continuity only makes sense between generated video scenes.
- The scene timeline must add up to the requested duration; a mismatch is
  redistributed proportionally rather than rejected.

Callers should treat this as idempotent: applying it twice is a no-op.
"""
from app.orchestration.executor import is_scene_executable
from app.orchestration.production_plan import ProductionPlan, ScenePlan

# Mirrors ScenePlan's own Field(ge=..., le=...) bounds.
MIN_SCENE_SECONDS = 2
MAX_SCENE_SECONDS = 30
SHORT_FORM_MAX_SECONDS = 60
LONG_FORM_MAX_SECONDS = 600


def normalize_plan_for_render(plan: ProductionPlan) -> ProductionPlan:
    """Return a copy of `plan` that the executor can render end to end."""
    scenes = [scene.model_copy() for scene in plan.scenes]

    for scene in scenes:
        _coerce_to_renderable(scene)

    _renumber_if_duplicated(scenes)
    _reconcile_timeline(scenes, plan.duration_seconds)
    _repair_continuity(scenes)

    return plan.model_copy(
        update={
            "scenes": scenes,
            "budget_profile": _budget_profile_for(plan),
        }
    )


def _coerce_to_renderable(scene: ScenePlan) -> None:
    if _is_renderable(scene):
        return
    scene.visual_type = "generated_video"
    # A stock URL/asset key on a now-generated scene would be ignored by the
    # executor, and the validator rejects keys outside this user's uploads.
    scene.stock_source_url = None
    scene.source_asset_s3_key = None


def _is_renderable(scene: ScenePlan) -> bool:
    # `is_scene_executable` treats every user_asset scene as executable; the
    # validator additionally requires the asset key, so a keyless pass-through
    # shot is still unapprovable and must be generated instead.
    if scene.visual_type == "user_asset":
        return bool(scene.source_asset_s3_key)
    return is_scene_executable(scene)


def _renumber_if_duplicated(scenes: list[ScenePlan]) -> None:
    numbers = [scene.scene_number for scene in scenes]
    if len(numbers) == len(set(numbers)):
        return
    # List order is the intended order; duplicate numbers are unusable and
    # cannot be fixed from the storyboard UI, so rebuild them.
    for index, scene in enumerate(scenes, start=1):
        scene.scene_number = index
        scene.reference_scene_number = None
        scene.continuity_mode = "none"


def _reconcile_timeline(scenes: list[ScenePlan], target_seconds: int) -> None:
    """Scale scene durations so their sum equals the requested duration."""
    if not scenes:
        return
    minimum = MIN_SCENE_SECONDS * len(scenes)
    maximum = MAX_SCENE_SECONDS * len(scenes)
    if not minimum <= target_seconds <= maximum:
        # Not expressible with this many scenes; leave the plan alone so the
        # validator can report a specific, actionable error.
        return

    total = sum(scene.duration_seconds for scene in scenes)
    if total == target_seconds:
        return

    scaled = [
        _clamp(round(scene.duration_seconds * target_seconds / total))
        for scene in scenes
    ]
    remainder = target_seconds - sum(scaled)
    index = len(scaled) - 1
    while remainder != 0 and index >= 0:
        if remainder > 0:
            step = min(remainder, MAX_SCENE_SECONDS - scaled[index])
        else:
            step = max(remainder, MIN_SCENE_SECONDS - scaled[index])
        scaled[index] += step
        remainder -= step
        index -= 1

    for scene, duration in zip(scenes, scaled):
        scene.duration_seconds = duration


def _repair_continuity(scenes: list[ScenePlan]) -> None:
    by_number = {scene.scene_number: scene for scene in scenes}
    for scene in sorted(scenes, key=lambda item: item.scene_number):
        if scene.visual_type != "generated_video":
            scene.continuity_mode = "none"
            scene.reference_scene_number = None
            continue

        if scene.continuity_mode == "character" and not scene.character_id:
            scene.continuity_mode = "none"

        if scene.continuity_mode == "scene_reference" and scene.reference_scene_number is None:
            scene.continuity_mode = "none"

        reference = scene.reference_scene_number
        if reference is None and scene.continuity_mode == "previous_final_frame":
            earlier = [number for number in by_number if number < scene.scene_number]
            reference = max(earlier) if earlier else None
            scene.reference_scene_number = reference
            if reference is None:
                scene.continuity_mode = "none"

        if reference is None:
            continue

        referenced = by_number.get(reference)
        if (
            referenced is None
            or reference >= scene.scene_number
            or referenced.visual_type != "generated_video"
        ):
            scene.continuity_mode = "none"
            scene.reference_scene_number = None


def _budget_profile_for(plan: ProductionPlan) -> str:
    duration = plan.duration_seconds
    if duration > LONG_FORM_MAX_SECONDS:
        return "long_form"
    if plan.budget_profile == "short_form" and duration > SHORT_FORM_MAX_SECONDS:
        return "long_form"
    if plan.budget_profile is not None:
        return plan.budget_profile
    return "short_form" if duration <= SHORT_FORM_MAX_SECONDS else "long_form"


def _clamp(seconds: int) -> int:
    return max(MIN_SCENE_SECONDS, min(MAX_SCENE_SECONDS, seconds))
