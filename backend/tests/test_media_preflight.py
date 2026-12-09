"""FFmpeg capability detection and real-image preflight (marked `ffmpeg`)."""
from __future__ import annotations

import shutil

import pytest

from app.core.config import settings
from app.services.media.preflight import (
    REQUIRED_ENCODERS,
    REQUIRED_FILTERS,
    REQUIRED_FONT_FAMILIES,
    CapabilityReport,
    evaluate_capabilities,
    parse_encoder_names,
    parse_filter_names,
    parse_font_families,
    probe_media_capabilities,
)

FILTERS_OUTPUT = """Filters:
 T.. = Timeline support
 ... acrossfade        A->A       Cross fade two input audio streams.
 T.C drawtext          V->V       Draw text on top of video frames using libfreetype library.
 ... overlay           VV->V      Overlay a video source on top of the input.
 ... subtitles         V->V       Render text subtitles onto input video using the libass library.
 ..C xfade             VV->V      Cross fade one video with another video.
"""

ENCODERS_OUTPUT = """Encoders:
 V..... = Video
 V....D libx264              libx264 H.264 / AVC / MPEG-4 AVC (codec h264)
 A....D aac                  AAC (Advanced Audio Coding)
"""

FONTS_OUTPUT = """  /usr/share/fonts/truetype/dejavu/DejaVuSans.ttf: DejaVu Sans:style=Book
  /usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf: DejaVu Serif:style=Book
"""


def test_filter_parser_reads_names_not_flags() -> None:
    names = parse_filter_names(FILTERS_OUTPUT)

    assert set(REQUIRED_FILTERS).issubset(names)
    assert "=" not in names
    assert "Timeline" not in names


def test_encoder_parser_ignores_header_rows() -> None:
    names = parse_encoder_names(ENCODERS_OUTPUT)

    assert set(REQUIRED_ENCODERS).issubset(names)
    assert "=" not in names
    assert "Video" not in names


def test_font_parser_reads_families() -> None:
    families = parse_font_families(FONTS_OUTPUT)

    assert set(REQUIRED_FONT_FAMILIES).issubset(families)


def test_complete_capability_set_has_no_missing_items() -> None:
    missing = evaluate_capabilities(
        binaries={"ffmpeg": "/usr/bin/ffmpeg", "ffprobe": "/usr/bin/ffprobe"},
        filters=parse_filter_names(FILTERS_OUTPUT),
        encoders=parse_encoder_names(ENCODERS_OUTPUT),
        fonts=parse_font_families(FONTS_OUTPUT),
    )

    assert missing == []


def test_missing_filter_encoder_and_font_are_all_reported() -> None:
    missing = evaluate_capabilities(
        binaries={"ffmpeg": "/usr/bin/ffmpeg", "ffprobe": None},
        filters={"drawtext"},
        encoders={"aac"},
        fonts={"Liberation Sans"},
    )

    kinds_and_names = {(item.kind, item.name) for item in missing}
    assert ("binary", "ffprobe") in kinds_and_names
    assert ("filter", "xfade") in kinds_and_names
    assert ("encoder", "libx264") in kinds_and_names
    assert ("font", "DejaVu Sans") in kinds_and_names
    assert all(item.remedy for item in missing)


def test_capability_report_is_json_safe() -> None:
    report = CapabilityReport(ok=False, missing=evaluate_capabilities(
        binaries={}, filters=(), encoders=(), fonts=()
    ))

    payload = report.as_dict()

    assert payload["ok"] is False
    assert payload["missing"]
    assert all({"kind", "name", "remedy"} <= set(item) for item in payload["missing"])


@pytest.mark.ffmpeg
@pytest.mark.skipif(
    shutil.which(settings.ffmpeg_bin) is None,
    reason="ffmpeg is not installed on this host; run inside the deployment image",
)
def test_real_deployment_image_has_required_capabilities() -> None:
    report = probe_media_capabilities()

    assert report.ok, report.as_dict()
    assert report.ffmpeg_version
    assert {"xfade", "acrossfade", "overlay", "drawtext", "subtitles"}.issubset(report.filters)
    assert {"libx264", "aac"}.issubset(report.encoders)
    assert {"DejaVu Sans", "DejaVu Serif"}.issubset(report.fonts)
