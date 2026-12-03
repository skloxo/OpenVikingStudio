"""Unit tests for #484: media metadata parsing, parse_content, VectorDB base_url, and offline graph_view."""

from __future__ import annotations

import asyncio
import base64
import io
import math
import struct
import sys
import wave
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from PIL import Image

_ROOT = Path(__file__).resolve().parents[2]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))


def _make_wav_bytes(sample_rate: int = 16000, duration_s: float = 0.25) -> bytes:
    buf = io.BytesIO()
    n_frames = int(sample_rate * duration_s)
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        frames = bytearray()
        for i in range(n_frames):
            val = int(10000 * math.sin(2 * math.pi * 440 * i / sample_rate))
            frames.extend(struct.pack("<h", val))
        wf.writeframes(bytes(frames))
    return buf.getvalue()


def _fake_viking_fs() -> MagicMock:
    vfs = MagicMock()
    vfs.create_temp_uri.return_value = "viking://temp/media_test"
    vfs.mkdir = AsyncMock()
    vfs.write_file_bytes = AsyncMock()
    vfs.write_file = AsyncMock()
    return vfs


def test_audio_parser_extracts_real_metadata(tmp_path: Path) -> None:
    from openviking.parse.parsers.media.audio import AudioParser

    wav_path = tmp_path / "tone.wav"
    wav_path.write_bytes(_make_wav_bytes(sample_rate=16000, duration_s=0.25))

    parser = AudioParser()
    with patch("openviking.storage.viking_fs.get_viking_fs", return_value=_fake_viking_fs()):
        result = asyncio.run(parser.parse(str(wav_path)))
    meta = result.root.meta
    assert meta["duration"] > 0
    assert meta["sample_rate"] == 16000
    assert meta["channels"] == 1


def test_video_parser_extracts_metadata_and_parses_content(tmp_path: Path) -> None:
    from openviking.parse.parsers.media.video import VideoParser

    mp4_path = tmp_path / "clip.mp4"
    mp4_bytes = b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isom"
    mp4_path.write_bytes(mp4_bytes)

    parser = VideoParser()
    fake_meta = {"duration": 12.5, "width": 1920, "height": 1080, "fps": 30.0}
    with (
        patch("openviking.storage.viking_fs.get_viking_fs", return_value=_fake_viking_fs()),
        patch("openviking.parse.parsers.media.video.probe_video_metadata", return_value=fake_meta),
    ):
        result = asyncio.run(parser.parse(str(mp4_path)))
        assert result.root.meta["duration"] == 12.5
        assert result.root.meta["width"] == 1920
        assert result.root.meta["height"] == 1080
        assert result.root.meta["fps"] == 30.0

        b64 = base64.b64encode(mp4_bytes).decode("ascii")
        content_res = asyncio.run(parser.parse_content(b64, source_path="demo.mp4"))
        assert content_res.root.meta["duration"] == 12.5


def test_image_parser_parse_content_decodes_base64() -> None:
    from openviking.parse.parsers.media.image import ImageParser

    buf = io.BytesIO()
    Image.new("RGB", (4, 4), color=(10, 20, 30)).save(buf, format="PNG")
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")

    parser = ImageParser()
    with patch("openviking.parse.parsers.media.image.get_viking_fs", return_value=_fake_viking_fs()):
        res = asyncio.run(parser.parse_content(f"data:image/png;base64,{b64}", source_path="dot.png"))
    assert res.source_path == "dot.png"
    assert res.root.meta["format"] == "png"


def test_http_collection_and_project_base_url(monkeypatch: pytest.MonkeyPatch) -> None:
    from openviking.storage.vectordb.collection.http_collection import HttpCollection
    from openviking.storage.vectordb.project.http_project import HttpProject

    monkeypatch.setenv("OPENVIKING_VECTORDB_URL", "http://vdb.internal:5100")
    col = HttpCollection()
    assert col.url_prefix == "http://vdb.internal:5100/"

    col_explicit = HttpCollection(base_url="https://vdb.prod:8443/")
    assert col_explicit.url_prefix == "https://vdb.prod:8443/"

    with patch("openviking.storage.vectordb.project.http_project.list_vikingdb_collections", return_value=[]):
        proj = HttpProject(base_url="http://vdb.cluster:5200")
    assert proj.base_url == "http://vdb.cluster:5200"


def test_graph_view_uses_local_vis_network_without_cdn() -> None:
    from openviking.session.memory.graph_view import _render_graph_html

    html = _render_graph_html([], [])
    assert "unpkg.com" not in html
    assert 'window.__OPENVIKING_VIS_NETWORK_SOURCE__ = "local";' in html
    assert "vis.Network" in html
