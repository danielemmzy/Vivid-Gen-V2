"""Benchmark free OpenRouter models against the real Director contract.

Why this exists: `POST /projects/{id}/plan` blocks the storyboard screen, and
the Director model is the only variable in that latency. Paid models are out
of scope for this project's local setup, so this script measures what the
*currently available* free OpenRouter tiers actually do with the production
prompt, tool definition and `ProductionPlan` schema — no simplified test
schema, no guessed model IDs.

It is read-only with respect to app data: it never creates projects, spends
credits, or writes rows. The only database use is the real
`plan_validator.validate_plan` (read queries) so a plan is judged exactly the
way approval judges it.

Run it from the host through `scripts/run_bench_director.ps1`, which points
`DATABASE_URL` at the published PostgreSQL port (`localhost:5432`) because the
API's `.env` targets the Docker service hostname. Use `docker compose exec` if
you prefer to run inside the API image.

Usage (from `backend/`):

    ..\.venv\Scripts\python.exe scripts\bench_director_models.py --list-free
    ..\.venv\Scripts\python.exe scripts\bench_director_models.py --trials 2
    ..\.venv\Scripts\python.exe scripts\bench_director_models.py \
        --models nvidia/nemotron-3.5-lightning:free,google/gemma-4-31b-it:free --trials 3

Exit code is 0 even when models fail; the report is the product.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import statistics
import sys
import time
from pathlib import Path
from typing import Any

BACKEND_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_ROOT))

import httpx  # noqa: E402
from openai import AsyncOpenAI  # noqa: E402
from pydantic import ValidationError  # noqa: E402

from app.core.config import settings  # noqa: E402
from app.orchestration.executor import is_scene_executable  # noqa: E402
from app.orchestration.plan_normalizer import normalize_plan_for_render  # noqa: E402
from app.orchestration.plan_validator import validate_plan  # noqa: E402
from app.orchestration.planner import (  # noqa: E402
    _DIRECTOR_TOOL_SCHEMA,
    _SYSTEM_PROMPT,
    _build_user_message,
)
from app.orchestration.production_plan import ProductionPlan  # noqa: E402

# Mirrors what the image-led/product-video workflow actually sends
# (routers/projects.py::create_plan -> planner.create_production_plan).
PRODUCTION_INPUT = dict(
    prompt="turn this to a very very beautiful product video named health101",
    project_type="product_video",
    duration_seconds=15,
    aspect_ratio="16:9",
    target_platform=None,
    style="cinematic",
    audience=None,
    language="en",
    source_facts=None,
    existing_characters=None,
)

TOOL = [{
    "type": "function",
    "function": {
        "name": "submit_production_plan",
        "description": "Submit the finished ProductionPlan.",
        "parameters": _DIRECTOR_TOOL_SCHEMA,
    },
}]


def _env_file_value(key: str) -> str:
    """Read one key from backend/.env without adding a settings field.

    `OPENAI_BASE_URL` is deliberately not a Settings field (the OpenAI SDK
    reads it directly), but the benchmark must never silently fall back to
    api.openai.com — that would be a paid endpoint and would invalidate the
    free-model comparison.
    """
    env_path = BACKEND_ROOT / ".env"
    if not env_path.exists():
        return ""
    for line in env_path.read_text(encoding="utf-8", errors="ignore").splitlines():
        if line.strip().startswith(f"{key}=") and not line.strip().startswith("#"):
            return line.split("=", 1)[1].strip().strip('"').strip("'")
    return ""


def base_url() -> str:
    return os.environ.get("OPENAI_BASE_URL") or _env_file_value("OPENAI_BASE_URL")


def free_models_with_tools() -> list[dict[str, Any]]:
    """Ask OpenRouter which models are free *right now* and support tools."""
    response = httpx.get("https://openrouter.ai/api/v1/models", timeout=30)
    response.raise_for_status()
    models = response.json().get("data", [])
    return [
        model
        for model in models
        if model["id"].endswith(":free")
        and "tools" in (model.get("supported_parameters") or [])
    ]


class TrialResult(dict):
    pass


async def run_trial(
    client: AsyncOpenAI,
    model: str,
    *,
    session,
    user_id: str,
    timeout: float,
    trial: int,
) -> TrialResult:
    user_message = _build_user_message(**PRODUCTION_INPUT)
    result = TrialResult(
        model=model,
        trial=trial,
        latency_seconds=None,
        ok=False,
        stage="not-started",
        error=None,
    )
    started = time.perf_counter()
    try:
        completion = await asyncio.wait_for(
            client.chat.completions.create(
                model=model,
                max_tokens=settings.director_max_tokens,
                messages=[
                    {"role": "system", "content": _SYSTEM_PROMPT},
                    {"role": "user", "content": user_message},
                ],
                tools=TOOL,
                tool_choice={"type": "function", "function": {"name": "submit_production_plan"}},
                parallel_tool_calls=False,
            ),
            timeout=timeout,
        )
    except asyncio.TimeoutError:
        result.update(
            latency_seconds=round(time.perf_counter() - started, 2),
            stage="timeout",
            error=f"no response within {timeout}s",
        )
        return result
    except Exception as exc:  # noqa: BLE001 - provider errors are data here
        result.update(
            latency_seconds=round(time.perf_counter() - started, 2),
            stage="provider_error",
            error=f"{type(exc).__name__}: {str(exc)[:200]}",
        )
        return result

    result["latency_seconds"] = round(time.perf_counter() - started, 2)
    result["usage"] = {
        "prompt_tokens": getattr(completion.usage, "prompt_tokens", None),
        "completion_tokens": getattr(completion.usage, "completion_tokens", None),
    } if completion.usage else None

    message = completion.choices[0].message if completion.choices else None
    tool_call = next(
        (call for call in (message.tool_calls or []) if call.function.name == "submit_production_plan"),
        None,
    ) if message else None
    if tool_call is None:
        result.update(stage="no_tool_call", error="model answered without the plan tool call")
        return result

    try:
        raw = json.loads(tool_call.function.arguments)
    except json.JSONDecodeError as exc:
        result.update(stage="bad_json", error=str(exc)[:200])
        return result

    try:
        plan = ProductionPlan.model_validate(raw)
    except ValidationError as exc:
        result.update(stage="schema_invalid", error=json.dumps(exc.errors()[:3], default=str)[:400])
        return result

    # Did the model obey the narrowed scene-type contract on its own?
    model_scene_types = sorted({scene.visual_type for scene in plan.scenes})
    normalized = normalize_plan_for_render(plan)
    repairs = {
        "scene_type_changes": sum(
            before.visual_type != after.visual_type
            for before, after in zip(plan.scenes, normalized.scenes)
        ),
        "timeline_changed": plan.total_scene_seconds() != normalized.total_scene_seconds(),
        "continuity_changes": sum(
            (before.continuity_mode, before.reference_scene_number)
            != (after.continuity_mode, after.reference_scene_number)
            for before, after in zip(plan.scenes, normalized.scenes)
        ),
    }

    errors = await validate_plan(session, user_id, "proj_benchmark_does_not_exist", normalized)

    result.update(
        ok=not errors,
        stage="validated",
        scenes=len(normalized.scenes),
        total_scene_seconds=normalized.total_scene_seconds(),
        requested_seconds=normalized.duration_seconds,
        scene_types=model_scene_types,
        executable_seconds=sum(
            scene.duration_seconds for scene in normalized.scenes if is_scene_executable(scene)
        ),
        repairs=repairs,
        validator_errors=errors[:5],
        error=None if not errors else "plan_validator rejected the plan",
    )
    return result


async def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--models", help="comma-separated model IDs (default: every free model with tools)")
    parser.add_argument("--trials", type=int, default=2)
    parser.add_argument("--timeout", type=float, default=60.0)
    parser.add_argument("--pause", type=float, default=3.0, help="seconds between calls (free-tier rate limits)")
    parser.add_argument("--list-free", action="store_true", help="print free tool-capable model IDs and exit")
    parser.add_argument("--out", help="write the JSON report here")
    parser.add_argument("--user-id", default=os.environ.get("BENCH_USER_ID", ""))
    args = parser.parse_args()

    discovered = free_models_with_tools()
    if args.list_free:
        for model in discovered:
            print(model["id"])
        return 0

    if args.models:
        model_ids = [m.strip() for m in args.models.split(",") if m.strip()]
    else:
        model_ids = [model["id"] for model in discovered]

    if not args.user_id:
        print(
            "error: pass --user-id or set BENCH_USER_ID to a real user id; plan_validator "
            "reads that user's entitlement to judge the plan",
            file=sys.stderr,
        )
        return 2

    if not settings.openai_api_key:
        print("error: OPENAI_API_KEY is not configured", file=sys.stderr)
        return 2

    resolved_base_url = base_url()
    if not resolved_base_url:
        print(
            "error: OPENAI_BASE_URL is not configured; refusing to run so the benchmark "
            "cannot fall back to the paid OpenAI endpoint",
            file=sys.stderr,
        )
        return 2

    client = AsyncOpenAI(
        api_key=settings.openai_api_key,
        base_url=resolved_base_url,
        timeout=args.timeout,
        max_retries=0,
    )

    from app.core.database import SessionLocal

    results: list[TrialResult] = []
    async with SessionLocal() as session:
        for model in model_ids:
            for trial in range(1, args.trials + 1):
                result = await run_trial(
                    client, model, session=session, user_id=args.user_id,
                    timeout=args.timeout, trial=trial,
                )
                results.append(result)
                print(json.dumps(result), flush=True)
                await asyncio.sleep(args.pause)

    # Per-model summary: median latency of successes, success rate, failure modes.
    summary: dict[str, Any] = {}
    for model in model_ids:
        trials = [r for r in results if r["model"] == model]
        successes = [r for r in trials if r["ok"]]
        latencies = [r["latency_seconds"] for r in trials if r["latency_seconds"] is not None]
        success_latencies = [r["latency_seconds"] for r in successes]
        summary[model] = {
            "trials": len(trials),
            "valid_plans": len(successes),
            "success_rate": round(len(successes) / len(trials), 2) if trials else 0,
            "median_latency_all": round(statistics.median(latencies), 2) if latencies else None,
            "median_latency_valid": round(statistics.median(success_latencies), 2) if success_latencies else None,
            "stages": sorted({r["stage"] for r in trials}),
            "obeyed_scene_type_contract": all(
                r.get("scene_types") == ["generated_video"] for r in successes
            ) if successes else None,
            "repairs_needed": max(
                (sum(r["repairs"].values()) for r in successes), default=None
            ),
        }

    report = {"input": PRODUCTION_INPUT, "schema": "ProductionPlan (real, narrowed visual_type)", "summary": summary, "trials": results}
    if args.out:
        Path(args.out).write_text(json.dumps(report, indent=2), encoding="utf-8")

    print("\n=== summary ===")
    for model, stats in summary.items():
        print(
            f"{model}: valid {stats['valid_plans']}/{stats['trials']} "
            f"median_valid={stats['median_latency_valid']}s "
            f"median_all={stats['median_latency_all']}s "
            f"stages={','.join(stats['stages'])}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
