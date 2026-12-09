"""Deployment-image FFmpeg capability preflight.

The editor renderer depends on filters and encoders that a minimal FFmpeg build
can omit. This module checks the *actual* binary at startup/CI time and raises
`MediaCapabilityMissing` with an actionable remedy, so a broken image fails
before a user's render does.

Parsing is separate from process execution so the detection logic is unit-tested
against captured `ffmpeg -filters` / `-encoders` output without needing FFmpeg.
"""
from __future__ import annotations

import re
import shutil
import subprocess
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Literal

from app.core.config import settings
from app.core.exceptions import MediaCapabilityMissing

CapabilityKind = Literal["binary", "filter", "encoder", "font"]

REQUIRED_BINARIES: tuple[str, ...] = ("ffmpeg", "ffprobe")
REQUIRED_FILTERS: tuple[str, ...] = ("xfade", "acrossfade", "overlay", "drawtext", "subtitles")
REQUIRED_ENCODERS: tuple[str, ...] = ("libx264", "aac")
REQUIRED_FONT_FAMILIES: tuple[str, ...] = ("DejaVu Sans", "DejaVu Serif")

_REMEDIES: dict[CapabilityKind, str] = {
    "binary": "Install FFmpeg in the deployment image (backend/Dockerfile) and rebuild.",
    "filter": (
        "Use a full distribution FFmpeg build (Debian's ffmpeg includes xfade, "
        "acrossfade, overlay, drawtext and subtitles) and rebuild the image."
    ),
    "encoder": (
        "Use an FFmpeg build with libx264 and the native AAC encoder; Debian's "
        "ffmpeg package provides both."
    ),
    "font": (
        "Install fontconfig and DejaVu fonts (fonts-dejavu-core) so drawtext and "
        "subtitle rendering are deterministic."
    ),
}

_ARROW_RE = re.compile(r"\S+->\S+")
_ENCODER_RE = re.compile(r"^\s*[VAS][F.][S.][X.][B.][D.]\s+(\S+)")


@dataclass(frozen=True)
class MissingCapability:
    kind: CapabilityKind
    name: str
    remedy: str

    def as_dict(self) -> dict[str, str]:
        return {"kind": self.kind, "name": self.name, "remedy": self.remedy}


@dataclass
class CapabilityReport:
    ok: bool
    ffmpeg_version: str | None = None
    binaries: dict[str, str | None] = field(default_factory=dict)
    filters: tuple[str, ...] = ()
    encoders: tuple[str, ...] = ()
    fonts: tuple[str, ...] = ()
    missing: list[MissingCapability] = field(default_factory=list)

    def as_dict(self) -> dict[str, object]:
        return {
            "ok": self.ok,
            "ffmpeg_version": self.ffmpeg_version,
            "binaries": self.binaries,
            "filters": list(self.filters),
            "encoders": list(self.encoders),
            "fonts": list(self.fonts),
            "missing": [item.as_dict() for item in self.missing],
        }


def parse_filter_names(output: str) -> set[str]:
    """Extract filter names from `ffmpeg -filters`.

    A filter row is ` <flags> <name> <in->out> <description>`; locating the
    `in->out` token avoids depending on the flags column width.
    """
    names: set[str] = set()
    for line in output.splitlines():
        tokens = line.split()
        for index in range(len(tokens) - 1):
            if _ARROW_RE.fullmatch(tokens[index + 1]):
                names.add(tokens[index])
                break
    return names


def parse_encoder_names(output: str) -> set[str]:
    names: set[str] = set()
    for line in output.splitlines():
        match = _ENCODER_RE.match(line)
        if match and match.group(1) != "=":
            names.add(match.group(1))
    return names


def parse_font_families(output: str) -> set[str]:
    """Extract families from `fc-list` output.

    Rows look like `/path/DejaVuSans.ttf: DejaVu Sans:style=Book`.
    """
    families: set[str] = set()
    for line in output.splitlines():
        if ": " not in line:
            continue
        tail = line.split(": ", 1)[1]
        family = tail.split(":", 1)[0].strip()
        if family:
            families.add(family)
    return families


def evaluate_capabilities(
    *,
    binaries: dict[str, str | None],
    filters: Iterable[str],
    encoders: Iterable[str],
    fonts: Iterable[str],
) -> list[MissingCapability]:
    present_filters = set(filters)
    present_encoders = set(encoders)
    present_fonts = set(fonts)
    missing: list[MissingCapability] = []
    for name in REQUIRED_BINARIES:
        if not binaries.get(name):
            missing.append(MissingCapability("binary", name, _REMEDIES["binary"]))
    for name in REQUIRED_FILTERS:
        if name not in present_filters:
            missing.append(MissingCapability("filter", name, _REMEDIES["filter"]))
    for name in REQUIRED_ENCODERS:
        if name not in present_encoders:
            missing.append(MissingCapability("encoder", name, _REMEDIES["encoder"]))
    for name in REQUIRED_FONT_FAMILIES:
        if name not in present_fonts:
            missing.append(MissingCapability("font", name, _REMEDIES["font"]))
    return missing


def _run(command: list[str], *, timeout: int = 20) -> str:
    result = subprocess.run(
        command, check=False, capture_output=True, text=True, timeout=timeout
    )
    if result.returncode != 0:
        raise MediaCapabilityMissing(
            f"Command failed: {' '.join(command)}",
            details={"missing": [{"kind": "binary", "name": command[0], "stderr": result.stderr[:500]}]},
        )
    return result.stdout + result.stderr


def probe_media_capabilities(ffmpeg_bin: str | None = None) -> CapabilityReport:
    """Inspect the real binaries. Never raises for a missing capability."""
    ffmpeg = shutil.which(ffmpeg_bin or settings.ffmpeg_bin)
    ffprobe = shutil.which("ffprobe")
    binaries = {"ffmpeg": ffmpeg, "ffprobe": ffprobe}
    filters: set[str] = set()
    encoders: set[str] = set()
    fonts: set[str] = set()
    version: str | None = None

    if ffmpeg:
        version_output = _run([ffmpeg, "-hide_banner", "-version"])
        version = version_output.splitlines()[0].strip() if version_output else None
        filters = parse_filter_names(_run([ffmpeg, "-hide_banner", "-filters"]))
        encoders = parse_encoder_names(_run([ffmpeg, "-hide_banner", "-encoders"]))

    fc_list = shutil.which("fc-list")
    if fc_list:
        fonts = parse_font_families(_run([fc_list]))

    missing = evaluate_capabilities(
        binaries=binaries,
        filters=filters,
        encoders=encoders,
        fonts=fonts,
    )
    return CapabilityReport(
        ok=not missing,
        ffmpeg_version=version,
        binaries=binaries,
        filters=tuple(sorted(filters)),
        encoders=tuple(sorted(encoders)),
        fonts=tuple(sorted(fonts)),
        missing=missing,
    )


def ensure_media_capabilities(ffmpeg_bin: str | None = None) -> CapabilityReport:
    """Raise MediaCapabilityMissing unless every renderer requirement is met."""
    report = probe_media_capabilities(ffmpeg_bin)
    if not report.ok:
        summary = ", ".join(f"{item.kind}:{item.name}" for item in report.missing)
        raise MediaCapabilityMissing(
            f"The renderer image is missing required media capabilities: {summary}",
            details={
                "missing": [item.as_dict() for item in report.missing],
                "ffmpeg_version": report.ffmpeg_version,
            },
        )
    return report
