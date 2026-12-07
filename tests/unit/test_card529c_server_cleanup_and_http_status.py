# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Unit tests for Card #591 (#529c): temp upload cleanup, bot task_id validation, and HTTP error codes."""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException

from openviking.server.routers import bot as bot_router
from openviking.server.routers import code_catalog as code_catalog_router
from openviking.server.routers import skill_opt as skill_opt_router
from openviking.server.routers import skill_zip as skill_zip_router
from openviking.server.temp_upload_store import TempUploadStore
from openviking_cli.exceptions import InvalidArgumentError


def test_temp_upload_store_closes_and_unlinks_on_oversize(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    upload_dir = tmp_path / "uploads"
    upload_dir.mkdir()
    store = TempUploadStore.__new__(TempUploadStore)
    store.temp_cfg = SimpleNamespace(shared_max_size_bytes=5, ttl_seconds=60)

    fake_cfg = SimpleNamespace(storage=SimpleNamespace(get_upload_temp_dir=lambda: upload_dir))
    monkeypatch.setattr("openviking.server.temp_upload_store.get_openviking_config", lambda: fake_cfg)

    chunks = [b"1234", b"5678"]

    async def fake_read(_size):
        return chunks.pop(0) if chunks else b""

    upload = SimpleNamespace(filename="big.bin", read=fake_read)

    with pytest.raises(InvalidArgumentError):
        asyncio.run(store._save_local(upload))

    # Partial oversized file must be unlinked after handle close
    assert list(upload_dir.iterdir()) == []


def test_temp_upload_cleanup_tolerates_concurrent_delete(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    store = TempUploadStore.__new__(TempUploadStore)
    store.temp_cfg = SimpleNamespace(ttl_seconds=10)
    ghost = tmp_path / "ghost.tmp"
    ghost.write_bytes(b"x")

    orig_stat = Path.stat

    def flaky_stat(self, *args, **kwargs):
        if self.name == "ghost.tmp":
            raise FileNotFoundError("already removed")
        return orig_stat(self, *args, **kwargs)

    monkeypatch.setattr(Path, "stat", flaky_stat)
    # Must not raise FileNotFoundError
    store._cleanup_local_temp_files(tmp_path)


def test_bot_compile_rejects_traversal_task_id():
    req = MagicMock()
    ctx = MagicMock()
    with pytest.raises(HTTPException) as exc_info:
        asyncio.run(bot_router.get_compile("../health", req, ctx))
    assert exc_info.value.status_code == 400

    with pytest.raises(HTTPException) as exc_info2:
        asyncio.run(bot_router.cancel_compile("a/b", req, ctx))
    assert exc_info2.value.status_code == 400


def test_code_catalog_unknown_role_returns_400():
    with pytest.raises(HTTPException) as exc_info:
        asyncio.run(code_catalog_router.get_role_projection("invalid_role"))
    assert exc_info.value.status_code == 400


def test_skill_opt_apply_raises_proper_http_status():
    req = skill_opt_router.ApplySkillPatchRequest(skill_slug="demo", optimized_content="# demo")
    ctx = MagicMock()

    with patch("openviking.service.skill_opt_apply.SkillOptApplyService") as cls_mock:
        cls_mock.return_value.apply_patch.side_effect = ValueError("bad patch")
        with pytest.raises(HTTPException) as exc400:
            asyncio.run(skill_opt_router.apply_skill_patch(req, ctx))
        assert exc400.value.status_code == 400

        cls_mock.return_value.apply_patch.side_effect = FileNotFoundError("missing")
        with pytest.raises(HTTPException) as exc404:
            asyncio.run(skill_opt_router.apply_skill_patch(req, ctx))
        assert exc404.value.status_code == 404

        cls_mock.return_value.apply_patch.side_effect = RuntimeError("crash")
        with pytest.raises(HTTPException) as exc500:
            asyncio.run(skill_opt_router.apply_skill_patch(req, ctx))
        assert exc500.value.status_code == 500


def test_skill_zip_apply_raises_proper_http_status():
    req = skill_zip_router.ApplySkillZipRequest(skill_slug="demo", compressed_content="# demo")
    ctx = MagicMock()

    with patch.object(skill_zip_router, "SkillZipApplyService") as cls_mock:
        cls_mock.return_value.apply_compressed_skill.side_effect = ValueError("bad zip")
        with pytest.raises(HTTPException) as exc400:
            asyncio.run(skill_zip_router.apply_compressed_skill(req, ctx))
        assert exc400.value.status_code == 400

        cls_mock.return_value.apply_compressed_skill.side_effect = FileNotFoundError("missing")
        with pytest.raises(HTTPException) as exc404:
            asyncio.run(skill_zip_router.apply_compressed_skill(req, ctx))
        assert exc404.value.status_code == 404

        cls_mock.return_value.apply_compressed_skill.side_effect = RuntimeError("crash")
        with pytest.raises(HTTPException) as exc500:
            asyncio.run(skill_zip_router.apply_compressed_skill(req, ctx))
        assert exc500.value.status_code == 500
