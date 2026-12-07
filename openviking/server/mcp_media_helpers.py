# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Pure media URI classification, MIME sniffing, and MCP content block builders."""

from __future__ import annotations

import base64
from pathlib import PurePosixPath
from typing import Optional
from urllib.parse import quote

from mcp.types import AudioContent, ImageContent

from openviking.utils.media_limits import MAX_INLINE_TOOL_RESULT_MEDIA_BYTES

_MCP_IMAGE_EXTENSIONS = {".gif", ".jpeg", ".jpg", ".png", ".webp"}
_MCP_AUDIO_EXTENSIONS = {".flac", ".m4a", ".mp3", ".oga", ".ogg", ".wav"}
_MCP_VIDEO_EXTENSIONS = {".avi", ".m4v", ".mkv", ".mov", ".mp4", ".webm"}
_MCP_MEDIA_MAX_BYTES = MAX_INLINE_TOOL_RESULT_MEDIA_BYTES


def _mcp_uri_suffix(uri: str) -> str:
    """Lowercased file extension of a URI, ignoring any query or fragment."""
    path = uri.split("#", 1)[0].split("?", 1)[0]
    return PurePosixPath(path).suffix.lower()


def _is_mcp_image_uri(uri: str) -> bool:
    return _mcp_uri_suffix(uri) in _MCP_IMAGE_EXTENSIONS


def _is_mcp_audio_uri(uri: str) -> bool:
    return _mcp_uri_suffix(uri) in _MCP_AUDIO_EXTENSIONS


def _is_mcp_video_uri(uri: str) -> bool:
    return _mcp_uri_suffix(uri) in _MCP_VIDEO_EXTENSIONS


def _sniff_mcp_image_mime_type(data: bytes) -> Optional[str]:
    """Recognize the raster formats shared by common MCP coding clients."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if len(data) >= 12 and data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def _mcp_image_content(data: bytes, mime_type: str) -> ImageContent:
    encoded = base64.b64encode(data).decode("ascii")
    return ImageContent(type="image", data=encoded, mimeType=mime_type)


def _sniff_mcp_audio_mime_type(data: bytes, uri: str) -> Optional[str]:
    """Recognize audio formats represented by MCP AudioContent."""
    suffix = _mcp_uri_suffix(uri)
    if data.startswith(b"RIFF") and len(data) >= 12 and data[8:12] == b"WAVE":
        return "audio/wav"
    if data.startswith(b"fLaC"):
        return "audio/flac"
    if data.startswith(b"OggS") and suffix in {".oga", ".ogg"}:
        return "audio/ogg"
    if data.startswith(b"ID3") or (len(data) >= 2 and data[0] == 0xFF and data[1] & 0xE0 == 0xE0):
        return "audio/mpeg"
    if len(data) >= 12 and data[4:8] == b"ftyp" and suffix == ".m4a":
        return "audio/mp4"
    return None


def _mcp_audio_content(data: bytes, mime_type: str) -> AudioContent:
    encoded = base64.b64encode(data).decode("ascii")
    return AudioContent(type="audio", data=encoded, mimeType=mime_type)


def _mcp_media_download_hint(uri: str) -> str:
    """Return actionable fallbacks when media cannot be inlined."""
    path = uri.split("#", 1)[0].split("?", 1)[0]
    filename = PurePosixPath(path).name or "download"
    encoded_uri = quote(uri, safe="")
    return (
        f'Use `ov get "{uri}" "./{filename}"` or GET '
        f"`/api/v1/content/download?uri={encoded_uri}` to fetch the original file."
    )
