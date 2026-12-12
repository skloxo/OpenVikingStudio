"""Unit tests for symlink-aware skill auditing and cycle protection (#650)."""

from __future__ import annotations

import importlib.util
import os
import sys
from pathlib import Path

from openviking.service.skill_opt_service import SkillOptService

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_batch_audit_skills_follows_symlinks(tmp_path: Path) -> None:
    ext_skill = tmp_path / "external_skills" / "win-linked-skill"
    ext_skill.mkdir(parents=True)
    (ext_skill / "SKILL.md").write_text(
        "---\nname: win-linked-skill\ndescription: Linked Windows skill\n---\n\n# Body\n",
        encoding="utf-8",
    )

    skills_root = tmp_path / "wsl_skills"
    skills_root.mkdir()
    os.symlink(ext_skill, skills_root / "win-linked-skill")

    svc = SkillOptService()
    summary = svc.batch_audit_skills(skills_dir=str(skills_root))
    assert summary.total_audited == 1
    assert [r.skill_name for r in summary.results] == ["win-linked-skill"]


def test_walk_skills_safe_follows_symlinks_and_guards_cycles(tmp_path: Path) -> None:
    mcp_root = REPO_ROOT / "mcp-openviking"
    if str(mcp_root) not in sys.path:
        sys.path.insert(0, str(mcp_root))

    import tools.skills as mod

    ext = tmp_path / "ext" / "linked_skill"
    ext.mkdir(parents=True)
    (ext / "SKILL.md").write_text("---\nname: linked_skill\n---\n", encoding="utf-8")

    root = tmp_path / "skills_root"
    root.mkdir()
    os.symlink(ext, root / "linked_skill")
    # Create intentional symlink cycle back to root
    os.symlink(root, root / "cycle_back")

    found_files = []
    for cur_root, _dirs, files in mod._walk_skills_safe(str(root)):
        if "SKILL.md" in files:
            found_files.append(Path(cur_root).name)

    assert found_files == ["linked_skill"]
