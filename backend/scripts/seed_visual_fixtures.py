"""Deterministic, contained fixtures for the Stitch visual-fidelity harness.

Writes only to a dedicated throwaway PostgreSQL database (a temporary local
cluster during capture). Never run against a shared or production database:
the script refuses anything that is not a loopback host plus an explicit
`--i-understand-this-is-a-throwaway-db` acknowledgement.

Usage:
    python backend/scripts/seed_visual_fixtures.py \
        --database-url postgresql://user@127.0.0.1:55432/vividgen \
        --user-id <uuid of the seeded auth user> \
        --emit /tmp/vgv/fixtures.json \
        --i-understand-this-is-a-throwaway-db
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

import asyncpg

NOW = datetime.now(timezone.utc)


def ids(suffix: str) -> str:
    return f"fix-{suffix}"


async def insert(conn, table: str, values: dict) -> None:
    columns = ", ".join(f'"{key}"' for key in values)
    placeholders = ", ".join(f"${index}" for index in range(1, len(values) + 1))
    await conn.execute(
        f'INSERT INTO {table} ({columns}) VALUES ({placeholders})',
        *values.values(),
    )


async def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--database-url", required=True)
    parser.add_argument("--user-id", required=True)
    parser.add_argument("--emit", required=True)
    parser.add_argument("--i-understand-this-is-a-throwaway-db", action="store_true")
    args = parser.parse_args()

    parsed = urlparse(args.database_url)
    if parsed.hostname not in {"127.0.0.1", "localhost", "::1"}:
        print("refusing: fixtures require a loopback database", file=sys.stderr)
        return 2
    if not args.i_understand_this_is_a_throwaway_db:
        print("refusing: pass --i-understand-this-is-a-throwaway-db", file=sys.stderr)
        return 2

    user_id = args.user_id
    conn = await asyncpg.connect(args.database_url, server_settings={})
    await conn.execute("SET app.is_system_context = 'true'")

    # Idempotent re-run: remove only this seeded user's fixture rows.
    for table in (
        "core.credit_transaction",
        "core.stored_file",
        "core.brand_kit",
        "core.export",
        "core.render_job",
        "core.generation",
        "core.production_plan",
        "core.planning_job",
        "core.production",
        "core.project",
    ):
        await conn.execute(f"DELETE FROM {table} WHERE user_id = $1", user_id)

    await conn.execute(
        """
        INSERT INTO core.ai_model (
            id, provider, provider_model_id, name, generation_type, enabled,
            pricing_unit, provider_price_usd
        ) VALUES ('fixture-model', 'fixture', 'fixture/text-to-video',
                  'Fixture Video', 'text-to-video', true, 'second', 0.02)
        ON CONFLICT (id) DO NOTHING
        """
    )

    plan = {
        "title": "Solstice campaign",
        "logline": "A courier outruns the last light of summer.",
        "scenes": [
            {
                "scene_number": 1,
                "summary": "Runner leaves the harbour at dusk.",
                "shots": [
                    {
                        "prompt": "Wide shot, courier sprinting along a stone harbour",
                        "duration_seconds": 5,
                    },
                    {
                        "prompt": "Close on water spray catching the last sunlight",
                        "duration_seconds": 5,
                    },
                ],
            }
        ],
    }

    # --- projects -------------------------------------------------------
    projects = [
        ("empty", "Untitled storyboard", "draft", None),
        ("planned", "Solstice campaign", "awaiting_approval", None),
        ("editor", "Night market reel", "ready", None),
        ("rendering", "Coastal drone cut", "generating", None),
        ("exports", "Launch teaser", "ready", "outputs/launch-teaser.mp4"),
        ("versioned", "Shot detail study", "ready", None),
    ]
    project_ids: dict[str, str] = {}
    for index, (key, title, status, output_key) in enumerate(projects):
        project_id = ids(f"project-{key}")
        project_ids[key] = project_id
        await insert(
            conn,
            "core.project",
            {
                "id": project_id,
                "user_id": user_id,
                "title": title,
                "description": "Contained fixture project for visual verification.",
                "status": status,
                "aspect_ratio": "16:9",
                "resolution": "1080p",
                "output_s3_key": output_key,
                "output_duration_seconds": 10 if output_key else None,
                "metadata_json": json.dumps({"fixture": True}),
                "created_at": NOW - timedelta(days=6 - index),
                "updated_at": NOW - timedelta(hours=index + 1),
            },
        )

    # --- shots + generations -------------------------------------------
    shot_rows = [
        ("s1", project_ids["editor"], 0, "completed", "Opening: neon stalls glow"),
        ("s2", project_ids["editor"], 1, "completed", "Mid: hands trade paper lanterns"),
        ("v1", project_ids["versioned"], 0, "completed", "Portrait study, warm key light"),
        ("r1", project_ids["rendering"], 0, "completed", "Drone rises over the pier"),
    ]
    for key, project_id, order_index, status, prompt in shot_rows:
        await insert(
            conn,
            "core.shot",
            {
                "id": ids(f"shot-{key}"),
                "project_id": project_id,
                "order_index": order_index,
                "status": status,
                "prompt": prompt,
                "camera_notes": "Slow push in",
                "duration_seconds": 5,
                "character_ids": json.dumps([]),
                "created_at": NOW - timedelta(days=2),
                "updated_at": NOW - timedelta(days=1),
            },
        )

    generations = [
        ("completed", "g-completed", "completed", "text-to-video", "Harbour at dusk", project_ids["editor"], ids("shot-s1")),
        ("processing", "g-processing", "processing", "text-to-video", "Coastal drone cut", project_ids["rendering"], ids("shot-r1")),
        ("failed", "g-failed", "failed", "image-to-video", "Night market pan", project_ids["editor"], ids("shot-s2")),
        ("version", "g-version", "completed", "text-to-video", "Portrait study", project_ids["versioned"], ids("shot-v1")),
    ]
    for key, gen_id, status, gen_type, title, project_id, shot_id in generations:
        await insert(
            conn,
            "core.generation",
            {
                "id": gen_id,
                "user_id": user_id,
                "model_id": "fixture-model",
                "title": title,
                "type": gen_type,
                "status": status,
                "prompt": f"{title} — contained fixture prompt.",
                "project_id": project_id,
                "shot_id": shot_id,
                "output_s3_key": f"outputs/{gen_id}.mp4" if status == "completed" else None,
                "thumbnail_s3_key": f"thumbs/{gen_id}.jpg" if status == "completed" else None,
                "width": 1920,
                "height": 1080,
                "duration_seconds": 5,
                "resolution": "1080p",
                "aspect_ratio": "16:9",
                "estimated_provider_cost_usd": 0.02,
                "actual_provider_cost_usd": 0.02 if status == "completed" else None,
                "credits_reserved": 12,
                "credits_charged": 12 if status == "completed" else 0,
                "idempotency_key": f"fixture-{key}",
                "error_message": "The provider could not finish this render." if status == "failed" else None,
                "started_at": NOW - timedelta(hours=5),
                "completed_at": NOW - timedelta(hours=4) if status == "completed" else None,
                "failed_at": NOW - timedelta(hours=4) if status == "failed" else None,
                "created_at": NOW - timedelta(hours=6),
                "updated_at": NOW - timedelta(hours=4),
            },
        )

    # version history for the shot-detail picker
    await conn.execute(
        "UPDATE core.shot SET generation_history = $1::json WHERE id = $2",
        json.dumps(
            [
                {"generation_id": "g-version", "status": "completed", "selected": True},
                {"generation_id": "g-completed", "status": "completed", "selected": False},
            ]
        ),
        ids("shot-v1"),
    )

    # --- editor timeline -------------------------------------------------
    timeline = {
        "version": 2,
        "revision": 1,
        "clips": [
            {
                "id": "clip-1",
                "shotId": ids("shot-s1"),
                "generationId": "g-completed",
                "duration": 5,
                "trimStart": 0,
                "trimEnd": 0,
                "prompt": "Opening: neon stalls glow",
                "transition": "dissolve",
            },
            {
                "id": "clip-2",
                "shotId": ids("shot-s2"),
                "generationId": "g-failed",
                "duration": 5,
                "trimStart": 0,
                "trimEnd": 0,
                "prompt": "Mid: hands trade paper lanterns",
                "transition": "none",
            },
        ],
        "textLayers": [],
        "audioLayers": [],
        "assetLayers": [],
        "aspectRatio": "16:9",
        "sizePreset": "1080p",
    }
    await conn.execute(
        "UPDATE core.project SET metadata_json = $1::json WHERE id = $2",
        json.dumps({"fixture": True, "editor_timeline": timeline}),
        project_ids["editor"],
    )

    # --- director plan ----------------------------------------------------
    await insert(
        conn,
        "core.production",
        {
            "id": ids("production-planned"),
            "project_id": project_ids["planned"],
            "user_id": user_id,
            "status": "awaiting_approval",
            "planning_status": "completed",
            "execution_status": "draft",
            "production_type": "video",
            "created_at": NOW - timedelta(hours=3),
            "updated_at": NOW - timedelta(hours=2),
        },
    )
    await conn.execute(
        "UPDATE core.project SET current_production_id = $1 WHERE id = $2",
        ids("production-planned"),
        project_ids["planned"],
    )
    await insert(
        conn,
        "core.production_plan",
        {
            "id": ids("plan-planned"),
            "production_id": ids("production-planned"),
            "project_id": project_ids["planned"],
            "user_id": user_id,
            "version": 1,
            "status": "awaiting_approval",
            "director_input": json.dumps(
                {
                    "prompt": "A courier outruns the last light of summer.",
                    "duration_seconds": 10,
                    "aspect_ratio": "16:9",
                    "resolution": "1080p",
                    "quality": "high",
                }
            ),
            "plan_json": json.dumps(plan),
            "created_at": NOW - timedelta(hours=3),
            "updated_at": NOW - timedelta(hours=2),
        },
    )
    await insert(
        conn,
        "core.planning_job",
        {
            "id": ids("planning-planned"),
            "project_id": project_ids["planned"],
            "user_id": user_id,
            "status": "completed",
            "request_json": json.dumps({"prompt": "A courier outruns the last light of summer."}),
            "attempts": 1,
            "production_id": ids("production-planned"),
            "started_at": NOW - timedelta(hours=3),
            "finished_at": NOW - timedelta(hours=3) + timedelta(minutes=1),
        },
    )

    # --- render job -------------------------------------------------------
    await insert(
        conn,
        "core.render_job",
        {
            "id": ids("render-rendering"),
            "project_id": project_ids["rendering"],
            "user_id": user_id,
            "status": "rendering",
            "progress_percent": 42,
            "current_step": "rendering",
            "manifest_json": json.dumps({"clips": 2}),
            "attempt": 1,
            "timeline_revision": 1,
            "started_at": NOW - timedelta(minutes=4),
            "created_at": NOW - timedelta(minutes=5),
            "updated_at": NOW - timedelta(minutes=1),
        },
    )

    # --- exports ----------------------------------------------------------
    await insert(
        conn,
        "core.export",
        {
            "id": ids("export-completed"),
            "project_id": project_ids["exports"],
            "user_id": user_id,
            "platform": "youtube",
            "aspect_ratio": "16:9",
            "status": "completed",
            "s3_key": "exports/launch-teaser.mp4",
            "created_at": NOW - timedelta(days=1),
            "updated_at": NOW - timedelta(hours=20),
        },
    )

    # --- credits ----------------------------------------------------------
    balance = 150
    ledger = [
        ("grant", 150, "Welcome credits"),
        ("reserve", -12, "Reserved for Harbour at dusk"),
        ("charge", -12, "Charged for Harbour at dusk"),
        ("refund", 12, "Refund for Night market pan"),
    ]
    for index, (kind, amount, description) in enumerate(ledger):
        await insert(
            conn,
            "core.credit_transaction",
            {
                "id": ids(f"ledger-{index}"),
                "user_id": user_id,
                "type": kind,
                "amount": amount,
                "balance_before": balance,
                "balance_after": balance + amount,
                "description": description,
                "created_at": NOW - timedelta(days=5 - index),
            },
        )
        balance += amount

    # --- brand kit ---------------------------------------------------------
    await insert(
        conn,
        "core.brand_kit",
        {
            "id": ids("brand-kit"),
            "user_id": user_id,
            "name": "Solstice studio",
            "primary_color": "#E2574C",
            "secondary_color": "#1F1D1B",
            "font_family": "Geist",
            "cta_text": "Watch the full film",
            "created_at": NOW - timedelta(days=4),
            "updated_at": NOW - timedelta(days=2),
        },
    )

    # --- stored files ------------------------------------------------------
    for index, (category, name, size) in enumerate(
        [
            ("video", "harbour-dusk.mp4", 18_400_000),
            ("image", "harbour-poster.jpg", 720_000),
            ("audio", "market-ambience.wav", 4_100_000),
        ]
    ):
        await insert(
            conn,
            "core.stored_file",
            {
                "id": ids(f"file-{index}"),
                "user_id": user_id,
                "storage_key": f"uploads/{user_id}/{name}",
                "category": category,
                "source_record_type": "upload",
                "source_record_id": ids(f"file-{index}"),
                "content_type": "video/mp4" if category == "video" else "image/jpeg",
                "size_bytes": size,
                "size_verified_at": NOW - timedelta(days=2),
                "status": "available",
                "metadata_json": json.dumps({"display_name": name}),
                "created_at": NOW - timedelta(days=2),
                "updated_at": NOW - timedelta(days=2),
            },
        )

    await conn.execute(
        "UPDATE auth.\"user\" SET credits = $1 WHERE id = $2",
        max(balance, 0),
        user_id,
    )

    emitted = {
        "userId": user_id,
        "projects": project_ids,
        "completedGenerationId": "g-completed",
        "processingGenerationId": "g-processing",
        "failedGenerationId": "g-failed",
        "plannedProjectId": project_ids["planned"],
        "emptyProjectId": project_ids["empty"],
        "emptyTimelineProjectId": project_ids["versioned"],
        "editorProjectId": project_ids["editor"],
        "renderingProjectId": project_ids["rendering"],
        "exportableProjectId": project_ids["exports"],
        "versionedProjectId": project_ids["versioned"],
    }
    with open(args.emit, "w", encoding="utf-8") as handle:
        json.dump(emitted, handle, indent=2, sort_keys=True)
    await conn.close()
    print(json.dumps(emitted, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
