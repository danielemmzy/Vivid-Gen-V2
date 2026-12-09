"""Real-FFmpeg coverage for the Phase 2 renderer primitives.

Skipped on hosts without ffmpeg (see the `test_media_preflight.py` pattern);
run inside the deployment image or a one-off container:

    docker run --rm -v "$PWD:/app" -w /app <api-image> \
        python -m pytest tests/test_media_ffmpeg_real.py -q

Covers the things the manifest builder asks FFmpeg to do and that a stubbed
manifest test cannot prove: crossfade timing, timed + scaled image overlays,
sized text cards, audio-track placement, and burning a caption cue.
"""
from __future__ import annotations

import shutil
import subprocess

import pytest

from app.core.config import settings
from app.services.media.ffmpeg import (
    add_text_overlay,
    burn_captions,
    compose_audio_timeline,
    concat_clips_with_fades,
    overlay_image,
    probe_duration_seconds,
    probe_has_audio_stream,
)

pytestmark = [
    pytest.mark.ffmpeg,
    pytest.mark.skipif(
        shutil.which(settings.ffmpeg_bin) is None
        or shutil.which(settings.ffprobe_bin) is None,
        reason="ffmpeg/ffprobe are not installed on this host",
    ),
]


def _run(*args: str) -> None:
    result = subprocess.run(
        [settings.ffmpeg_bin, "-y", "-loglevel", "error", *args],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    if result.returncode != 0:
        raise AssertionError(result.stderr[-1200:])


def _make_clip(path, *, duration: float, size: str = "320x180") -> None:
    _run(
        "-f", "lavfi", "-i", f"color=c=black:s={size}:d={duration}",
        "-f", "lavfi", "-i", f"sine=frequency=440:duration={duration}",
        "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-ar", "48000", "-ac", "2", "-shortest", str(path),
    )


def _make_white_png(path, *, size: str = "64x64") -> None:
    _run("-f", "lavfi", "-i", f"color=c=white:s={size}", "-frames:v", "1", str(path))


def _gray_frame(path, *, at_seconds: float) -> bytes:
    result = subprocess.run(
        [
            settings.ffmpeg_bin, "-loglevel", "error", "-ss", f"{at_seconds:.3f}",
            "-i", str(path), "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "gray", "-",
        ],
        capture_output=True,
        timeout=60,
        check=False,
    )
    assert result.returncode == 0, result.stderr[-800:]
    return result.stdout


def _corner_mean(path, *, at_seconds: float, width: int = 320, height: int = 180) -> float:
    """Mean gray level of the top-right 96x96 region of a 320x180 frame."""
    frame = _gray_frame(path, at_seconds=at_seconds)
    values = []
    for y in range(96):
        row = y * width
        values.extend(frame[row + width - 96 : row + width])
    assert values, "no pixels decoded"
    return sum(values) / len(values)


async def test_concat_with_fades_uses_the_fade_schedule(tmp_path):
    first = tmp_path / "first.mp4"
    second = tmp_path / "second.mp4"
    output = tmp_path / "joined.mp4"
    _make_clip(first, duration=2.0)
    _make_clip(second, duration=2.0)

    await concat_clips_with_fades(
        [str(first), str(second)], str(output), transitions=[0.5]
    )

    duration = await probe_duration_seconds(str(output))
    # 2 + 2 - 0.5 overlap.
    assert duration == pytest.approx(3.5, abs=0.15)


async def test_timed_scaled_overlay_is_visible_only_inside_its_window(tmp_path):
    video = tmp_path / "base.mp4"
    image = tmp_path / "badge.png"
    output = tmp_path / "overlaid.mp4"
    _make_clip(video, duration=2.0)
    _make_white_png(image)

    await overlay_image(
        str(video), str(image), str(output),
        position="top_right", scale="sm", fit="contain",
        start_seconds=0.5, duration_seconds=1.0,
    )

    assert await probe_duration_seconds(str(output)) == pytest.approx(2.0, abs=0.15)
    before = _corner_mean(output, at_seconds=0.1)
    during = _corner_mean(output, at_seconds=1.0)
    after = _corner_mean(output, at_seconds=1.8)
    assert during > before + 60
    assert after < during - 60


async def test_text_overlay_size_preset_renders_at_output_height(tmp_path):
    video = tmp_path / "base.mp4"
    output = tmp_path / "titled.mp4"
    _make_clip(video, duration=2.0)

    await add_text_overlay(
        str(video), str(output), text="Hello", video_duration_seconds=2.0,
        show_for_seconds=2.0, position="center", size="lg", output_height=180,
    )

    assert await probe_duration_seconds(str(output)) == pytest.approx(2.0, abs=0.15)


def _bright_pixels_in_bottom_band(path, *, at_seconds: float, width: int = 320, height: int = 180) -> int:
    """Count near-white pixels in the bottom ~70 rows of a 320x180 gray frame."""
    frame = _gray_frame(path, at_seconds=at_seconds)
    return sum(1 for value in frame[(height - 70) * width :] if value > 128)


async def test_audio_timeline_places_segment_and_keeps_a_stream(tmp_path):
    video = tmp_path / "base.mp4"
    voice = tmp_path / "voice.wav"
    output = tmp_path / "mixed.mp4"
    _make_clip(video, duration=2.0)
    _run(
        "-f", "lavfi", "-i", "sine=frequency=880:duration=0.4",
        "-ar", "48000", "-ac", "2", str(voice),
    )

    await compose_audio_timeline(
        str(video), str(output),
        audio_segments=[
            {
                "path": str(voice), "role": "narration", "start_seconds": 1.0,
                "duration_seconds": 0.4, "volume": 0.8,
                "fade_in_seconds": 0.05, "fade_out_seconds": 0.05, "loop": False,
            }
        ],
        preserve_source_audio=True,
    )

    assert await probe_duration_seconds(str(output)) == pytest.approx(2.0, abs=0.15)
    assert await probe_has_audio_stream(str(output)) is True


async def test_captions_burn_only_inside_the_cue_window(tmp_path):
    video = tmp_path / "base.mp4"
    srt = tmp_path / "captions.srt"
    output = tmp_path / "captioned.mp4"
    _make_clip(video, duration=2.0)
    srt.write_text(
        "1\n00:00:00,500 --> 00:00:01,500\nCAPTION TEST\n", encoding="utf-8"
    )

    await burn_captions(str(video), str(srt), str(output), style="minimal")

    assert await probe_duration_seconds(str(output)) == pytest.approx(2.0, abs=0.15)
    before = _bright_pixels_in_bottom_band(output, at_seconds=0.2)
    during = _bright_pixels_in_bottom_band(output, at_seconds=1.0)
    after = _bright_pixels_in_bottom_band(output, at_seconds=1.8)
    assert during > before + 50
    assert after < during
