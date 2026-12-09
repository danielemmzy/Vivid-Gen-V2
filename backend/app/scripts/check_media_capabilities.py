"""Fail-fast check that the running image can render editor media.

Usage (from `backend/`):

    python -m app.scripts.check_media_capabilities
    python -m app.scripts.check_media_capabilities --json

Exit code 0 means every required binary, filter, encoder, and font is present.
Exit code 1 prints the missing capability and its remedy. Run this in CI and
during deployment before switching traffic to a new worker image.
"""
from __future__ import annotations

import argparse
import json
import sys

from app.services.media.preflight import probe_media_capabilities


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="print the full report as JSON")
    parser.add_argument("--ffmpeg", default=None, help="path to the ffmpeg binary")
    args = parser.parse_args(argv)

    report = probe_media_capabilities(args.ffmpeg)
    if args.json:
        print(json.dumps(report.as_dict(), indent=2, sort_keys=True))
    elif report.ok:
        print(f"OK: {report.ffmpeg_version}")
        print(f"filters: {len(report.filters)} available")
        print(f"fonts: {', '.join(report.fonts[:8]) or 'none detected'}")
    else:
        print("MISSING MEDIA CAPABILITIES", file=sys.stderr)
        for item in report.missing:
            print(f"- {item.kind}: {item.name}\n  remedy: {item.remedy}", file=sys.stderr)
        if report.ffmpeg_version:
            print(f"ffmpeg: {report.ffmpeg_version}", file=sys.stderr)
    return 0 if report.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
