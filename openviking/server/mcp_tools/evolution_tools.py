# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
from __future__ import annotations

from openviking.server.mcp_tools.shared import _DESTRUCTIVE_TOOL_ANNOTATIONS, _resolve_mcp_workspace_uri

import asyncio
import json
import re
import time
from pathlib import Path
from typing import List, Optional
from pydantic import Field
from openviking_cli.exceptions import NotFoundError

from openviking.server.mcp_tools.shared import _get_ctx, get_service, logger, mcp


@mcp.tool(name="openviking_record_evolution_lesson", annotations=_DESTRUCTIVE_TOOL_ANNOTATIONS)
async def openviking_record_evolution_lesson(
    skill_name: str = Field(description="目标演进技能名称（例如 diagnosing-bugs, tdd 等）"),
    lesson_title: str = Field(description="Lesson 简短标题（概括踩坑教训与物理原则）"),
    context: str = Field(default="", description="触发纠偏的上下文场景"),
    reflection: str = Field(default="", description="根因与物理逻辑分析"),
    lesson: str = Field(default="", description="提炼出的永久闭环规范"),
    delta: str = Field(default="", description="可选的3~5行物理代码Diff或错误指纹（专供代码重放轨）"),
) -> str:
    """Harness Reflexion 隐式自演进钩子：原生异步写入本地 SKILL.md 归档 Lesson，并直写 OpenViking Master Memory 与个人经验库（零 HTTP 自回环死锁）"""
    service = get_service()
    ctx = _get_ctx()

    def _append_local_skill() -> Optional[str]:
        try:
            home = Path.home()
            cwd = Path.cwd()
            candidates: List[Path] = []
            direct_path = Path(skill_name)
            if direct_path.is_file():
                candidates.append(direct_path)
            candidates.extend([
                home / ".openviking" / "skills" / skill_name / "SKILL.md",
                cwd / ".agents" / "skills" / skill_name / "SKILL.md",
                cwd / "skills" / skill_name / "SKILL.md",
                home / ".agents" / "skills" / skill_name / "SKILL.md",
                home / ".gemini" / "config" / "skills" / skill_name / "SKILL.md",
                home / ".openclaw" / "skills" / skill_name / "SKILL.md",
            ])
            delta_part = f"\n- **DELTA**：\n```diff\n{delta.strip()}\n```" if delta and delta.strip() else ""
            lesson_entry = (
                f"\n\n#### 📌 Lesson {time.strftime('%Y-%m-%d')}：{lesson_title}\n"
                f"- **CONTEXT**：{context}\n"
                f"- **REFLECTION**：{reflection}\n"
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
                skill_name,
                exc,
            )
        return None

    local_written_file = await asyncio.to_thread(_append_local_skill)

    safe_skill_slug = re.sub(r"[^a-zA-Z0-9_\-\u4e00-\u9fa5]+", "_", skill_name).strip("_") or "skill"
    clean_slug = re.sub(r"[^a-zA-Z0-9_\u4e00-\u9fa5]+", "_", lesson_title).strip("_").lower() or "lesson"
    date_str = time.strftime("%Y%m%d_%H%M%S")
    mirror_filename = f"{date_str}_{safe_skill_slug}_{clean_slug}.md"
    master_uri = f"viking://resources/master_memory/evolution_lessons/{mirror_filename}"
    user_exp_uri_raw = f"viking://~/memories/experiences/{mirror_filename}"
    user_exp_uri = _resolve_mcp_workspace_uri(user_exp_uri_raw, ctx)

    anchor_summary = f"{lesson_title}. {reflection} Rule: {lesson}"[:300]
    canonical_entities: List[str] = []
    canonical_skill = skill_name
    try:
        import importlib.util as _ilu
        _eg_path = Path(__file__).resolve().parents[2] / "packages" / "shared-core" / "shared" / "entity_grounder.py"
        if _eg_path.is_file():
            _spec = _ilu.spec_from_file_location("ov_shared_entity_grounder", _eg_path)
            if _spec and _spec.loader:
                _eg_mod = _ilu.module_from_spec(_spec)
                _spec.loader.exec_module(_eg_mod)
                canonical_skill = _eg_mod.canonicalize_name(skill_name)
                canonical_entities = _eg_mod.ground_entities(
                    f"{skill_name} {lesson_title} {context} {reflection} {lesson}"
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
    mirror_content = f"""# Evolution Lesson: {lesson_title}
- **Skill**: `{skill_name}`
- **Recorded At**: {time.strftime('%Y-%m-%d %H:%M:%S')}
- **Context**: {context}

## 🎯 Semantic Anchor (因果归因与检索场景)
{reflection}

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
        HARNESS_METRICS["most_evolved_skill"] = skill_name
        lessons_count = HARNESS_METRICS["lessons_count"]
        _record_harness_call("store", actor_peer="antigravity")
    except Exception:
        pass

    return json.dumps(
        {
            "status": "ok",
            "message": f"成功归档 Lesson '{lesson_title}' 至 {skill_name} 并镜像入脑 Master Memory",
            "lessons_count": lessons_count,
            "most_evolved_skill": skill_name,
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
