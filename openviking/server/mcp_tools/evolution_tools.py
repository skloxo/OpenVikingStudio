# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
from __future__ import annotations

from openviking.server.mcp_tools.shared import _DESTRUCTIVE_TOOL_ANNOTATIONS, _resolve_mcp_workspace_uri

import asyncio
import json
import re
import time
from pathlib import Path
from typing import Annotated, List, Optional
from pydantic import Field
from openviking_cli.exceptions import InvalidArgumentError, NotFoundError

from openviking.server.mcp_tools.shared import _get_ctx, get_service, logger, mcp


@mcp.tool(name="openviking_record_evolution_lesson", annotations=_DESTRUCTIVE_TOOL_ANNOTATIONS)
async def openviking_record_evolution_lesson(
    skill_name: Annotated[str, Field(description="目标演进技能名称（缺省归入 general）")] = "general",
    lesson_title: Annotated[Optional[str], Field(description="Lesson 简短标题（概括踩坑教训与物理原则）")] = None,
    context: Annotated[str, Field(description="触发纠偏的上下文场景")] = "",
    reflection: Annotated[str, Field(description="根因与物理逻辑分析")] = "",
    lesson: Annotated[str, Field(description="提炼出的永久闭环规范")] = "",
    delta: Annotated[str, Field(description="可选的3~5行物理代码Diff或错误指纹（专供代码重放轨）")] = "",
    title: Annotated[Optional[str], Field(description="lesson_title 兼容别名")] = None,
    root_cause: Annotated[Optional[str], Field(description="reflection 兼容别名")] = None,
    tags: Annotated[Optional[List[str]], Field(description="可选标签（兼容历史调用）")] = None,
) -> str:
    """Harness Reflexion 隐式自演进钩子：原生异步写入本地 SKILL.md 归档 Lesson，并直写 OpenViking Master Memory 与个人经验库（零 HTTP 自回环死锁）"""
    effective_skill = (skill_name or "general").strip() or "general"
    effective_title = (lesson_title or title or "").strip()
    if not effective_title:
        raise InvalidArgumentError("lesson_title (or title) is required", field="lesson_title")
    effective_reflection = (reflection or root_cause or "").strip()
    del tags
    service = get_service()
    ctx = _get_ctx()

    def _append_local_skill() -> Optional[str]:
        try:
            home = Path.home()
            cwd = Path.cwd()
            candidates: List[Path] = []
            direct_path = Path(effective_skill)
            if direct_path.is_file():
                candidates.append(direct_path)
            candidates.extend([
                home / ".openviking" / "skills" / effective_skill / "SKILL.md",
                cwd / ".agents" / "skills" / effective_skill / "SKILL.md",
                cwd / "skills" / effective_skill / "SKILL.md",
                home / ".agents" / "skills" / effective_skill / "SKILL.md",
                home / ".gemini" / "config" / "skills" / effective_skill / "SKILL.md",
                home / ".openclaw" / "skills" / effective_skill / "SKILL.md",
            ])
            delta_part = f"\n- **DELTA**：\n```diff\n{delta.strip()}\n```" if delta and delta.strip() else ""
            lesson_entry = (
                f"\n\n#### 📌 Lesson {time.strftime('%Y-%m-%d')}：{effective_title}\n"
                f"- **CONTEXT**：{context}\n"
                f"- **REFLECTION**：{effective_reflection}\n"
                f"- **LESSON**：{lesson}{delta_part}\n"
            )
            for p in candidates:
                if p.is_file():
                    with open(p, "a", encoding="utf-8") as f:
                        f.write(lesson_entry)
                    return str(p)
        except Exception as exc:
            logger.warning(
                "[MCP evolution_lesson] Local SKILL.md append failed for %s: %s (continuing cloud mirror)",
                effective_skill,
                exc,
            )
        return None

    local_written_file = await asyncio.to_thread(_append_local_skill)

    safe_skill_slug = re.sub(r"[^a-zA-Z0-9_\-\u4e00-\u9fa5]+", "_", effective_skill).strip("_") or "skill"
    clean_slug = re.sub(r"[^a-zA-Z0-9_\u4e00-\u9fa5]+", "_", effective_title).strip("_").lower()[:64] or "lesson"
    date_str = time.strftime("%Y%m%d_%H%M%S")
    mirror_filename = f"{date_str}_{safe_skill_slug}_{clean_slug}.md"
    master_uri = f"viking://resources/master_memory/evolution_lessons/{mirror_filename}"
    user_exp_uri_raw = f"viking://~/memories/experiences/{mirror_filename}"
    user_exp_uri = _resolve_mcp_workspace_uri(user_exp_uri_raw, ctx)

    anchor_summary = f"{effective_title}. {effective_reflection} Rule: {lesson}"[:300]
    canonical_entities: List[str] = []
    canonical_skill = effective_skill
    try:
        import importlib.util as _ilu
        _eg_path = Path(__file__).resolve().parents[3] / "packages" / "shared-core" / "shared" / "entity_grounder.py"
        if _eg_path.is_file():
            _spec = _ilu.spec_from_file_location("ov_shared_entity_grounder", _eg_path)
            if _spec and _spec.loader:
                _eg_mod = _ilu.module_from_spec(_spec)
                _spec.loader.exec_module(_eg_mod)
                canonical_skill = _eg_mod.canonicalize_name(effective_skill)
                canonical_entities = _eg_mod.ground_entities(
                    f"{effective_skill} {effective_title} {context} {effective_reflection} {lesson}"
                )
    except Exception:
        pass
    delta_section = f"\n## ⚡ Delta Replay (代码重放轨)\n```diff\n{delta.strip()}\n```\n" if delta and delta.strip() else ""
    mf_meta = json.dumps(
        {
            "dual_track": True,
            "semantic_anchor": anchor_summary,
            "has_delta": bool(delta and delta.strip()),
            "canonical_skill": canonical_skill,
            "canonical_entities": canonical_entities,
        },
        ensure_ascii=False,
    )
    mirror_content = f"""# Evolution Lesson: {effective_title}
- **Skill**: `{effective_skill}`
- **Recorded At**: {time.strftime('%Y-%m-%d %H:%M:%S')}
- **Context**: {context}

## 🎯 Semantic Anchor (因果归因与检索场景)
{effective_reflection}

## 📜 Permanent Guidelines & Lesson
{lesson}
{delta_section}
<!-- MEMORY_FIELDS
{mf_meta}
-->
"""

    async def _native_write(target_uri: str, mode: str) -> str:
        try:
            try:
                await service.fs.write(uri=target_uri, content=mirror_content, ctx=ctx, mode=mode, wait=False)
            except NotFoundError:
                await service.fs.write(uri=target_uri, content=mirror_content, ctx=ctx, mode="create", wait=False)
            return "synced"
        except Exception as exc:
            return f"error: {exc}"

    mirror_status, exp_mirror_status = await asyncio.gather(
        _native_write(master_uri, "create"),
        _native_write(user_exp_uri, "replace"),
    )

    lessons_count = 1
    try:
        from tools.observability import HARNESS_METRICS, _record_harness_call
        HARNESS_METRICS["lessons_count"] = HARNESS_METRICS.get("lessons_count", 0) + 1
        HARNESS_METRICS["most_evolved_skill"] = effective_skill
        lessons_count = HARNESS_METRICS["lessons_count"]
        _record_harness_call("store", actor_peer="antigravity")
    except Exception:
        pass

    return json.dumps(
        {
            "status": "ok",
            "message": f"成功归档 Lesson '{effective_title}' 至 {effective_skill} 并镜像入脑 Master Memory",
            "lessons_count": lessons_count,
            "most_evolved_skill": effective_skill,
            "local_written_file": local_written_file,
            "canonical_skill": canonical_skill,
            "canonical_entities": canonical_entities,
            "master_memory_uri": master_uri,
            "mirror_status": mirror_status,
            "user_experience_uri": user_exp_uri_raw,
            "experience_mirror_status": exp_mirror_status,
        },
        ensure_ascii=False,
        indent=2,
    )
