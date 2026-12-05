# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""
Video parser - Future implementation.

Planned Features:
1. Key frame extraction at regular intervals
2. Audio track transcription using ASR
3. VLM-based scene description for key frames
4. Video metadata extraction (duration, resolution, codec)
5. Generate structured ResourceNode combining visual and audio

Example workflow:
    1. Load video file
    2. Extract metadata (duration, resolution, fps)
    3. Extract audio track → transcribe using AudioParser
    4. Extract key frames at specified intervals
    5. For each frame: generate VLM description
    6. Create ResourceNode tree:
       - Root: video metadata
       - Children: timeline nodes (each with frame + transcript)
    7. Return ParseResult

Supported formats: MP4, AVI, MOV, MKV, WEBM
"""

import asyncio
from pathlib import Path
from typing import List, Optional, Union

from openviking.parse.base import NodeType, ParseResult, ResourceNode
from openviking.parse.parsers.base_parser import BaseParser
from openviking.parse.parsers.media.constants import VIDEO_EXTENSIONS
from openviking.parse.parsers.media.naming import resolve_media_names
from openviking.parse.parsers.media.probe import parse_base64_media_content, probe_video_metadata
from openviking_cli.utils.config.parser_config import VideoConfig


class VideoParser(BaseParser):
    """
    Video parser for video files.
    """

    def __init__(self, config: Optional[VideoConfig] = None, **kwargs):
        """
        Initialize VideoParser.

        Args:
            config: Video parsing configuration
            **kwargs: Additional configuration parameters
        """
        self.config = config or VideoConfig()

    @property
    def supported_extensions(self) -> List[str]:
        """Return supported video file extensions."""
        return VIDEO_EXTENSIONS

    async def parse(self, source: Union[str, Path], instruction: str = "", **kwargs) -> ParseResult:
        """
        Parse video file - only copy original file and extract basic metadata, no content understanding.

        Args:
            source: Video file path
            **kwargs: Additional parsing parameters

        Returns:
            ParseResult with video content

        Raises:
            FileNotFoundError: If source file does not exist
            IOError: If video processing fails
        """
        from openviking.storage.viking_fs import get_viking_fs

        # Convert to Path object
        file_path = Path(source) if isinstance(source, str) else source
        if not file_path.exists():
            raise FileNotFoundError(f"Video file not found: {source}")

        ext = file_path.suffix
        ext_lower = ext.lower()

        # Validate video file header using magic bytes BEFORE allocating temp_uri or reading full file
        video_magic_bytes = {
            ".mp4": [b"\x00\x00\x00", b"ftyp"],
            ".avi": [b"RIFF"],
            ".mov": [b"\x00\x00\x00", b"ftyp"],
            ".mkv": [b"\x1a\x45\xdf\xa3"],
            ".webm": [b"\x1a\x45\xdf\xa3"],
            ".flv": [b"FLV"],
            ".wmv": [b"\x30\x26\xb2\x75\x8e\x66\xcf\x11"],
        }

        def _read_header(p: Path) -> bytes:
            with open(p, "rb") as fh:
                return fh.read(16)

        header_bytes = await asyncio.to_thread(_read_header, file_path)
        magic_list = video_magic_bytes.get(ext_lower, [])
        valid = any(
            len(header_bytes) >= len(magic) and header_bytes.startswith(magic)
            for magic in magic_list
        )
        if not valid:
            raise ValueError(
                f"Invalid video file: {file_path}. File signature does not match expected format {ext_lower}"
            )

        video_bytes = await asyncio.to_thread(file_path.read_bytes)

        from openviking_cli.utils.uri import VikingURI

        viking_fs = get_viking_fs()
        temp_uri = viking_fs.create_temp_uri()
        try:
            # Resolve the resource name from the caller's resource_name / source_name
            # (falling back to the temp file name) so the filename, URI and title
            # reflect the real upload, not the internal temp id — see resolve_media_names.
            display_stem, stem, original_filename = resolve_media_names(file_path, ext, **kwargs)
            # Root directory name: filename stem + _ + extension (without dot)
            ext_no_dot = ext[1:] if ext else ""
            root_dir_name = VikingURI.sanitize_segment(f"{stem}_{ext_no_dot}")
            root_dir_uri = f"{temp_uri}/{root_dir_name}"
            await viking_fs.mkdir(root_dir_uri, exist_ok=True)

            # 1.1 Save original video with original filename (sanitized)
            await viking_fs.write_file_bytes(f"{root_dir_uri}/{original_filename}", video_bytes)

            # Extract real video metadata via ffprobe off event loop (falls back to 0 when unavailable)
            probed = await asyncio.to_thread(probe_video_metadata, str(file_path))
        except Exception:
            try:
                await viking_fs.rm(temp_uri, recursive=True)
            except Exception:
                pass
            raise

        duration = probed["duration"]
        width = probed["width"]
        height = probed["height"]
        fps = probed["fps"]
        format_str = ext[1:].upper()

        # Create ResourceNode - metadata only, no content understanding yet
        root_node = ResourceNode(
            type=NodeType.ROOT,
            title=display_stem,
            level=0,
            detail_file=None,
            content_path=None,
            children=[],
            meta={
                "duration": duration,
                "width": width,
                "height": height,
                "fps": fps,
                "format": format_str.lower(),
                "content_type": "video",
                "source_title": display_stem,
                "semantic_name": display_stem,
                "original_filename": original_filename,
            },
        )

        # Phase 3: Build directory structure (handled by TreeBuilder)
        return ParseResult(
            root=root_node,
            source_path=str(file_path),
            temp_dir_path=temp_uri,
            source_format="video",
            parser_name="VideoParser",
            meta={"content_type": "video", "format": format_str.lower()},
        )

    async def parse_content(
        self, content: str, source_path: Optional[str] = None, instruction: str = "", **kwargs
    ) -> ParseResult:
        """Parse video from base64 or data-URI content string."""
        return await parse_base64_media_content(
            self.parse,
            content,
            default_suffix=".mp4",
            source_path=source_path,
            instruction=instruction,
            **kwargs,
        )
