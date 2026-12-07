# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Safe asynchronous archive download and extraction utilities."""

from __future__ import annotations

import asyncio
import os
import shutil
import stat
import urllib.request
import zipfile
from pathlib import Path, PurePosixPath
from typing import Optional
from urllib.parse import quote, urlparse

from openviking_cli.utils.logger import get_logger

logger = get_logger(__name__)


def extract_zip_safe(zip_path: str | Path, extract_dir: str | Path, log_prefix: str = "") -> Path:
    """Safely extract a ZIP archive with Zip Slip and symlink protection.

    Returns the single top-level directory if the archive contains exactly one
    top-level directory (standard for GitHub archive ZIPs), otherwise ``extract_dir``.
    """
    extract_root = Path(extract_dir)
    extract_root.mkdir(parents=True, exist_ok=True)
    target = extract_root.resolve()
    prefix = f"{log_prefix} " if log_prefix else ""

    with zipfile.ZipFile(zip_path, "r") as zf:
        for info in zf.infolist():
            mode = info.external_attr >> 16
            if info.is_dir() or stat.S_ISDIR(mode):
                continue
            if stat.S_ISLNK(mode):
                logger.warning(f"{prefix}Skipping symlink entry in ZIP: {info.filename}")
                continue
            raw = info.filename.replace("\\", "/")
            raw_parts = [p for p in raw.split("/") if p]
            if ".." in raw_parts or PurePosixPath(raw).is_absolute():
                raise ValueError(f"Zip Slip detected in archive: {info.filename!r}")
            extracted = Path(zf.extract(info, extract_dir)).resolve()
            if not extracted.is_relative_to(target):
                extracted.unlink(missing_ok=True)
                raise ValueError(f"Zip Slip detected in archive: {info.filename!r}")

    top_level = [d for d in extract_root.iterdir() if d.is_dir()]
    return top_level[0] if len(top_level) == 1 else extract_root


async def download_and_extract_github_zip_safe(
    repo_url: str,
    target_dir: str,
    branch: Optional[str] = None,
    *,
    log_prefix: str = "",
    write_source_marker: bool = False,
    timeout: int = 1800,
) -> Path:
    """Download a GitHub repository ZIP and safely extract it off the event loop."""
    parsed = urlparse(repo_url)
    path_parts = [p for p in parsed.path.split("/") if p]
    owner = path_parts[0]
    repo_raw = path_parts[1]
    repo_slug = repo_raw[:-4] if repo_raw.endswith(".git") else repo_raw

    ref = quote(branch or "HEAD", safe="/")
    zip_url = f"https://github.com/{owner}/{repo_slug}/archive/{ref}.zip"

    prefix = f"{log_prefix} " if log_prefix else ""
    logger.info(f"{prefix}Downloading GitHub ZIP: {zip_url}")

    zip_path = os.path.join(target_dir, "_archive.zip")
    extract_dir = os.path.join(target_dir, "_extracted")
    os.makedirs(extract_dir, exist_ok=True)

    def _download() -> None:
        headers = {"User-Agent": "OpenViking"}
        github_token = os.environ.get("GITHUB_TOKEN")
        if github_token:
            headers["Authorization"] = f"token {github_token}"

        req = urllib.request.Request(zip_url, headers=headers)
        with urllib.request.urlopen(req, timeout=timeout) as resp, open(zip_path, "wb") as f:
            shutil.copyfileobj(resp, f)

    try:
        await asyncio.to_thread(_download)
    except Exception as exc:
        raise RuntimeError(f"Failed to download GitHub ZIP {zip_url}: {exc}") from exc

    try:
        content_dir = await asyncio.to_thread(extract_zip_safe, zip_path, extract_dir, log_prefix)
    finally:
        def _cleanup_archive() -> None:
            try:
                os.unlink(zip_path)
            except OSError:
                pass

        await asyncio.to_thread(_cleanup_archive)

    if write_source_marker:
        def _write_marker() -> None:
            (content_dir / ".git_source_repo").write_text(repo_url, encoding="utf-8")

        await asyncio.to_thread(_write_marker)

    return content_dir
