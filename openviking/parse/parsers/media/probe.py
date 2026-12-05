# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Shared media metadata probing (ffprobe/mutagen/wave) and base64 content helper."""

from __future__ import annotations

import asyncio
import base64
import json
import os
import shutil
import subprocess
import tempfile
import wave
from pathlib import Path
from typing import Any, Awaitable, Callable, Dict, Optional

from openviking_cli.utils.logger import get_logger

logger = get_logger(__name__)


def _run_ffprobe(file_path: str) -> Optional[Dict[str, Any]]:
    """Run ffprobe JSON inspection if ffprobe is available."""
    ffprobe_bin = shutil.which("ffprobe")
    if not ffprobe_bin:
        return None
    try:
        proc = subprocess.run(
            [
                ffprobe_bin,
                "-v",
                "quiet",
                "-print_format",
                "json",
                "-show_format",
                "-show_streams",
                str(file_path),
            ],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        if proc.returncode != 0 or not proc.stdout:
            return None
        return json.loads(proc.stdout)
    except Exception as exc:
        logger.debug("ffprobe failed for %s: %s", file_path, exc)
        return None


def _parse_fps(rate_str: str) -> float:
    if not rate_str or rate_str == "0/0":
        return 0.0
    if "/" in rate_str:
        num, den = rate_str.split("/", 1)
        try:
            d = float(den)
            return round(float(num) / d, 2) if d > 0 else 0.0
        except ValueError:
            return 0.0
    try:
        return round(float(rate_str), 2)
    except ValueError:
        return 0.0


def probe_video_metadata(file_path: str) -> Dict[str, Any]:
    """Extract duration, width, height, fps for a video file."""
    meta: Dict[str, Any] = {"duration": 0.0, "width": 0, "height": 0, "fps": 0.0}
    data = _run_ffprobe(file_path)
    if not data:
        return meta

    fmt = data.get("format") or {}
    if fmt.get("duration") is not None:
        try:
            meta["duration"] = round(float(fmt["duration"]), 3)
        except (TypeError, ValueError):
            pass

    for stream in data.get("streams") or []:
        if stream.get("codec_type") == "video":
            meta["width"] = int(stream.get("width") or 0)
            meta["height"] = int(stream.get("height") or 0)
            meta["fps"] = _parse_fps(
                str(stream.get("avg_frame_rate") or stream.get("r_frame_rate") or "0")
            )
            if meta["duration"] == 0.0 and stream.get("duration") is not None:
                try:
                    meta["duration"] = round(float(stream["duration"]), 3)
                except (TypeError, ValueError):
                    pass
            break
    return meta


def probe_audio_metadata(file_path: str) -> Dict[str, Any]:
    """Extract duration, sample_rate, channels for an audio file."""
    meta: Dict[str, Any] = {"duration": 0.0, "sample_rate": 0, "channels": 0}
    data = _run_ffprobe(file_path)
    if data:
        fmt = data.get("format") or {}
        if fmt.get("duration") is not None:
            try:
                meta["duration"] = round(float(fmt["duration"]), 3)
            except (TypeError, ValueError):
                pass
        for stream in data.get("streams") or []:
            if stream.get("codec_type") == "audio":
                meta["sample_rate"] = int(stream.get("sample_rate") or 0)
                meta["channels"] = int(stream.get("channels") or 0)
                if meta["duration"] == 0.0 and stream.get("duration") is not None:
                    try:
                        meta["duration"] = round(float(stream["duration"]), 3)
                    except (TypeError, ValueError):
                        pass
                break
        if meta["sample_rate"] > 0 or meta["duration"] > 0:
            return meta

    # Fallback 1: optional mutagen
    try:
        import mutagen  # type: ignore

        mf = mutagen.File(file_path)
        if mf is not None and getattr(mf, "info", None) is not None:
            meta["duration"] = round(float(getattr(mf.info, "length", 0.0) or 0.0), 3)
            meta["sample_rate"] = int(getattr(mf.info, "sample_rate", 0) or 0)
            meta["channels"] = int(getattr(mf.info, "channels", 0) or 0)
            if meta["sample_rate"] > 0 or meta["duration"] > 0:
                return meta
    except Exception:
        pass

    # Fallback 2: Python stdlib wave for WAV files
    if Path(file_path).suffix.lower() == ".wav":
        try:
            with wave.open(file_path, "rb") as wf:
                frames = wf.getnframes()
                rate = wf.getframerate()
                meta["sample_rate"] = int(rate)
                meta["channels"] = int(wf.getnchannels())
                meta["duration"] = round(frames / float(rate), 3) if rate > 0 else 0.0
        except Exception:
            pass

    return meta


async def probe_video_metadata_async(file_path: str) -> Dict[str, Any]:
    """Async wrapper for probe_video_metadata off the event loop."""
    return await asyncio.to_thread(probe_video_metadata, file_path)


async def probe_audio_metadata_async(file_path: str) -> Dict[str, Any]:
    """Async wrapper for probe_audio_metadata off the event loop."""
    return await asyncio.to_thread(probe_audio_metadata, file_path)


def _write_base64_temp_file(content: str, suffix: str) -> str:
    raw = content
    if raw.startswith("data:") and "," in raw:
        raw = raw.split(",", 1)[1]
    media_bytes = base64.b64decode(raw, validate=True)
    with tempfile.NamedTemporaryFile(mode="wb", suffix=suffix, delete=False) as temp_file:
        temp_file.write(media_bytes)
        return temp_file.name


async def parse_base64_media_content(
    parse_fn: Callable[..., Awaitable[Any]],
    content: str,
    default_suffix: str,
    source_path: Optional[str] = None,
    instruction: str = "",
    **kwargs: Any,
) -> Any:
    """Decode base64/data-URI media content into a temporary file and invoke parse_fn."""
    temp_file_path = None
    try:
        suffix = Path(source_path).suffix if source_path else default_suffix
        if not suffix:
            suffix = default_suffix

        temp_file_path = await asyncio.to_thread(_write_base64_temp_file, content, suffix)

        result = await parse_fn(temp_file_path, instruction=instruction, **kwargs)
        if source_path:
            result.source_path = source_path
        return result
    except Exception as exc:
        logger.exception("Failed to parse media content: %s", exc)
        raise ValueError(f"Invalid media content: {exc}") from exc
    finally:
        if temp_file_path and os.path.exists(temp_file_path):
            try:
                await asyncio.to_thread(os.remove, temp_file_path)
            except Exception as cleanup_error:
                logger.warning(
                    "Failed to cleanup temporary parse file %s: %s",
                    temp_file_path,
                    cleanup_error,
                )
