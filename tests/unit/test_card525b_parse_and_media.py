import asyncio
import shutil
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from openviking.parse.accessors.web_importer import WebImportOptions, WebImporter
from openviking.parse.parsers.media import probe
from openviking.parse.parsers.media.audio import AudioParser
from openviking.parse.parsers.media.video import VideoParser
from openviking.parse.parsers.pdf import PDFParser
from openviking.parse.understanding_api import UnderstandingAPI


def _make_chars(text: str, size: float, top: float) -> list[dict]:
    return [
        {"text": ch, "size": size, "top": top, "x0": float(i * 6)}
        for i, ch in enumerate(text)
    ]


def test_pdf_font_heading_page_number_is_1_based():
    """pdfplumber page.page_number is already 1-based; headings must not be shifted +1."""
    body_text = "Regular body paragraph content repeated for dominant font detection. " * 3
    pages = []
    for pnum in range(1, 5):
        chars = _make_chars(body_text, size=10.0, top=400.0)
        if pnum == 1:
            chars = _make_chars("Introduction", size=20.0, top=50.0) + chars
        page = SimpleNamespace(page_number=pnum, height=800.0, chars=chars)
        pages.append(page)

    fake_pdf = SimpleNamespace(pages=pages)
    parser = PDFParser()
    with patch.object(parser, "_release_page_cache"):
        headings = parser._detect_headings_by_font(fake_pdf)

    assert len(headings) == 1
    assert headings[0]["title"] == "Introduction"
    assert headings[0]["page_num"] == 1


def test_web_importer_sets_cleanup_path():
    """WebImporter.import_to_directory must set meta['_cleanup_path'] to the ov_web_* root."""
    fake_page = SimpleNamespace(
        url="https://example.com/",
        final_url="https://example.com/",
        depth=0,
        status="success",
        html="<html><body>Hello</body></html>",
        error=None,
    )
    fake_crawl = SimpleNamespace(
        pages=[fake_page],
        downloads=[],
        total_crawled=1,
        total_failed=0,
        total_skipped=0,
        total_downloads=0,
    )

    importer = WebImporter()
    result = None
    try:
        with patch(
            "openviking.parse.accessors.web_importer.ScrapyWebCrawler.crawl",
            new=AsyncMock(return_value=fake_crawl),
        ):
            result = asyncio.run(
                importer.import_to_directory(
                    root_url="https://example.com/",
                    options=WebImportOptions(),
                )
            )

        cleanup_path = result.meta.get("_cleanup_path")
        assert cleanup_path is not None
        assert Path(cleanup_path).is_dir()
        assert Path(result.path).parent == Path(cleanup_path)
    finally:
        if result is not None and result.meta.get("_cleanup_path"):
            shutil.rmtree(result.meta["_cleanup_path"], ignore_errors=True)


def test_audio_and_video_reject_bad_magic_before_temp_uri_and_cleanup_on_error(tmp_path):
    """Invalid magic rejects before create_temp_uri; write failure cleans up temp_uri."""
    bad_wav = tmp_path / "bad.wav"
    bad_wav.write_bytes(b"NOT_A_WAV_FILE_DATA")
    bad_mp4 = tmp_path / "bad.mp4"
    bad_mp4.write_bytes(b"NOT_AN_MP4_FILE_DATA")

    vfs = MagicMock()
    vfs.create_temp_uri.return_value = "viking://temp/media_1"
    vfs.mkdir = AsyncMock()
    vfs.write_file_bytes = AsyncMock(side_effect=RuntimeError("disk full"))
    vfs.rm = AsyncMock()

    with patch("openviking.storage.viking_fs.get_viking_fs", return_value=vfs):
        with pytest.raises(ValueError, match="Invalid audio file"):
            asyncio.run(AudioParser().parse(bad_wav))
        with pytest.raises(ValueError, match="Invalid video file"):
            asyncio.run(VideoParser().parse(bad_mp4))

        vfs.create_temp_uri.assert_not_called()

        # Valid magic bytes -> temp_uri allocated, then cleaned up on write error
        good_wav = tmp_path / "good.wav"
        good_wav.write_bytes(b"RIFF\x00\x00\x00\x00WAVEfmt ")
        with pytest.raises(RuntimeError, match="disk full"):
            asyncio.run(AudioParser().parse(good_wav))
        vfs.rm.assert_awaited_once_with("viking://temp/media_1", recursive=True)

        vfs.rm.reset_mock()
        good_mp4 = tmp_path / "good.mp4"
        good_mp4.write_bytes(b"\x00\x00\x00\x18ftypmp42")
        with pytest.raises(RuntimeError, match="disk full"):
            asyncio.run(VideoParser().parse(good_mp4))
        vfs.rm.assert_awaited_once_with("viking://temp/media_1", recursive=True)


def test_probe_async_wrappers_and_understanding_api_offload_io():
    """Async probe wrappers and UnderstandingAPI._download_zip offload blocking IO via to_thread."""
    with patch.object(
        probe, "probe_audio_metadata", return_value={"duration": 1.5, "sample_rate": 44100, "channels": 2}
    ):
        audio_meta = asyncio.run(probe.probe_audio_metadata_async("dummy.wav"))
    assert audio_meta["duration"] == 1.5

    with patch.object(
        probe, "probe_video_metadata", return_value={"duration": 2.0, "width": 1920, "height": 1080, "fps": 30.0}
    ):
        video_meta = asyncio.run(probe.probe_video_metadata_async("dummy.mp4"))
    assert video_meta["width"] == 1920

    api = object.__new__(UnderstandingAPI)
    fake_resp = MagicMock()
    fake_resp.content = b"PK\x05\x06" + b"\x00" * 18
    fake_resp.raise_for_status = MagicMock()

    fake_client = AsyncMock()
    fake_client.get = AsyncMock(return_value=fake_resp)
    fake_client.__aenter__ = AsyncMock(return_value=fake_client)
    fake_client.__aexit__ = AsyncMock(return_value=False)

    to_thread_calls = 0
    real_to_thread = asyncio.to_thread

    async def spy_to_thread(func, *args, **kwargs):
        nonlocal to_thread_calls
        to_thread_calls += 1
        return await real_to_thread(func, *args, **kwargs)

    zip_path = None
    try:
        with (
            patch("openviking.parse.understanding_api.httpx.AsyncClient", return_value=fake_client),
            patch("openviking.parse.understanding_api.asyncio.to_thread", side_effect=spy_to_thread),
        ):
            zip_path = asyncio.run(api._download_zip("https://example.com/result.zip"))
        assert to_thread_calls == 1
        assert zip_path.is_file()
        assert zip_path.read_bytes() == fake_resp.content
    finally:
        if zip_path is not None and zip_path.exists():
            zip_path.unlink()
