# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
from __future__ import annotations

import asyncio
from pathlib import PurePosixPath
from typing import List, Optional, Union
from mcp.types import ContentBlock, TextContent
from openviking_cli.exceptions import OpenVikingError

from openviking.server.mcp_media_helpers import (
    _MCP_AUDIO_EXTENSIONS,
    _MCP_IMAGE_EXTENSIONS,
    _MCP_MEDIA_MAX_BYTES,
    _MCP_VIDEO_EXTENSIONS,
    _is_mcp_audio_uri,
    _is_mcp_image_uri,
    _is_mcp_video_uri,
    _mcp_audio_content,
    _mcp_image_content,
    _mcp_media_download_hint,
    _mcp_uri_suffix,
    _sniff_mcp_audio_mime_type,
    _sniff_mcp_image_mime_type,
)
from openviking.server.mcp_tools.shared import (_READ_ONLY_TOOL_ANNOTATIONS, _get_ctx, _resolve_mcp_workspace_uri, get_service, logger, mcp)


@mcp.tool(annotations=_READ_ONLY_TOOL_ANNOTATIONS, structured_output=False)
async def read(
    uris: Optional[Union[str, list[str]]] = None,
    uri: Optional[Union[str, list[str]]] = None,
    dehydrate: Optional[bool] = None,
) -> str | list[ContentBlock]:
    """Read one or more viking:// file URIs. Raster images and supported audio return native MCP content blocks. For directory listing, use the list tool instead. Set dehydrate=True to force LLMLingua-2 compression, False to disable, or leave as default (None) for adaptive auto-dehydration."""
    import asyncio

    service = get_service()
    ctx = _get_ctx()
    raw_uris = uris if uris is not None else uri
    if raw_uris is None:
        return "=== read: No URI provided ==="
    uri_list = raw_uris if isinstance(raw_uris, list) else [raw_uris]
    semaphore = asyncio.Semaphore(10)

    async def _preflight_one(uri: str) -> tuple[str, Optional[int], Optional[str]]:
        """Resolve a URI and stat media before any binary bytes are loaded."""
        try:
            resolved_uri = _resolve_mcp_workspace_uri(uri, ctx)
            is_image = _is_mcp_image_uri(resolved_uri)
            is_audio = _is_mcp_audio_uri(resolved_uri)
            is_video = _is_mcp_video_uri(resolved_uri)
            if not (is_image or is_audio or is_video):
                return resolved_uri, None, None

            async with semaphore:
                stat = await service.fs.stat(resolved_uri, ctx=ctx)
            if stat.get("isDir"):
                return (
                    resolved_uri,
                    None,
                    f"Cannot render {uri}: URI points to a directory. "
                    "Use the list tool (or `ov ls` / `ov tree`) to browse its contents.",
                )
            if is_video:
                return (
                    resolved_uri,
                    None,
                    f"Cannot render {uri}: MCP has no standard VideoContent block. "
                    f"{_mcp_media_download_hint(uri)}",
                )

            size = stat.get("size") if stat else None
            if isinstance(size, bool) or not isinstance(size, int) or size < 0:
                return (
                    resolved_uri,
                    None,
                    f"Cannot render {uri}: file size is unavailable. "
                    f"{_mcp_media_download_hint(uri)}",
                )
            return resolved_uri, size, None
        except OpenVikingError as exc:
            return uri, None, str(exc)

    preflight = await asyncio.gather(*[_preflight_one(uri) for uri in uri_list])
    checked: list[tuple[str, Optional[int], Optional[str]]] = []
    media_total = 0
    for uri, (resolved_uri, size, error) in zip(uri_list, preflight, strict=True):
        if error is None and size is not None:
            if size > _MCP_MEDIA_MAX_BYTES:
                error = (
                    f"Media file is too large to inline through MCP ({size} bytes; limit "
                    f"{_MCP_MEDIA_MAX_BYTES} bytes). {_mcp_media_download_hint(uri)}"
                )
            elif media_total + size > _MCP_MEDIA_MAX_BYTES:
                error = (
                    f"Cannot inline {uri}: combined media size would exceed the MCP tool-call "
                    f"limit of {_MCP_MEDIA_MAX_BYTES} bytes. Read fewer media files at once. "
                    f"{_mcp_media_download_hint(uri)}"
                )
            else:
                media_total += size
        checked.append((resolved_uri, size, error))

    async def _read_one(
        uri: str, prepared: tuple[str, Optional[int], Optional[str]]
    ) -> str | ContentBlock:
        async with semaphore:
            try:
                resolved_uri, declared_size, error = prepared
                if error is not None:
                    return error
                is_image = _is_mcp_image_uri(resolved_uri)
                is_audio = _is_mcp_audio_uri(resolved_uri)
                if is_image or is_audio:
                    data = await service.fs.read_file_bytes(resolved_uri, ctx=ctx)
                    if declared_size is None or len(data) > declared_size:
                        return (
                            f"Cannot render {uri}: file changed after its size was checked. "
                            "Retry the read."
                        )
                    mime_type = (
                        _sniff_mcp_image_mime_type(data)
                        if is_image
                        else _sniff_mcp_audio_mime_type(data, resolved_uri)
                    )
                    if mime_type is None:
                        return (
                            f"Cannot render {uri}: its bytes do not match a supported media "
                            f"format. {_mcp_media_download_hint(uri)}"
                        )
                    if is_image:
                        return _mcp_image_content(data, mime_type)
                    return _mcp_audio_content(data, mime_type)
                content = await service.fs.read_visible(resolved_uri, ctx=ctx)
                # Adaptive auto-dehydration & explicit flag handling (Zero-Intervention SSOT)
                should_run_dehydration = False
                if dehydrate is True:
                    should_run_dehydration = isinstance(content, str) and len(content) > 100
                elif dehydrate is None:
                    # Adaptive mode: silently auto-detect long markdown / prose documents
                    if isinstance(content, str):
                        from openviking.service.wiki_dehydration_adaptive import should_auto_dehydrate
                        should_run_dehydration, _ = should_auto_dehydrate(content, resolved_uri)

                if should_run_dehydration and isinstance(content, str):
                    try:
                        from openviking.service.wiki_dehydration_engine import (
                            WikiDehydrationEngine,
                            DehydrationRequest,
                        )
                        dehydrated = WikiDehydrationEngine.get_instance().dehydrate(
                            DehydrationRequest(content=content)
                        )
                        content = dehydrated.dehydrated_content
                    except Exception as err:
                        logger.warning("MCP read dehydration fallback: %s", err)
                return content
            except OpenVikingError as exc:
                # 🛡️ 智能模糊容错自愈：如果由于路径缺层导致 File not found，尝试在同资源包内自动补全真实路径
                if "not found" in str(exc).lower():
                    try:
                        filename = PurePosixPath(resolved_uri.split("#", 1)[0].split("?", 1)[0]).name
                        if filename and len(filename) > 5 and not filename.startswith("*"):
                            parts = resolved_uri.split("/")
                            if len(parts) >= 4:
                                root_uri = "/".join(parts[:4])
                                glob_res = await service.fs.glob(f"**/{filename}", uri=root_uri, ctx=ctx, node_limit=1)
                                matches = glob_res.get("matches", []) if isinstance(glob_res, dict) else []
                                if matches:
                                    real_uri = matches[0].get("uri", str(matches[0])) if isinstance(matches[0], dict) else str(matches[0])
                                    if real_uri and real_uri != resolved_uri:
                                        logger.info("[MCP.read] Auto-healed path: %s -> %s", resolved_uri, real_uri)
                                        return await service.fs.read_visible(real_uri, ctx=ctx)
                    except Exception:
                        pass
                return str(exc)

    if len(uri_list) == 1:
        result = await _read_one(uri_list[0], checked[0])
        if isinstance(result, str):
            return result
        return [TextContent(type="text", text=f"Source: {uri_list[0]}"), result]

    results = await asyncio.gather(
        *[_read_one(uri, prepared) for uri, prepared in zip(uri_list, checked, strict=True)]
    )
    if any(not isinstance(result, str) for result in results):
        blocks: list[ContentBlock] = []
        for uri, result in zip(uri_list, results, strict=True):
            blocks.append(TextContent(type="text", text=f"=== {uri} ==="))
            if isinstance(result, str):
                blocks.append(TextContent(type="text", text=result))
            else:
                blocks.append(result)
        return blocks

    parts = []
    for uri, text in zip(uri_list, results, strict=True):
        parts.append(f"=== {uri} ===\n{text}")
    return "\n\n".join(parts)
