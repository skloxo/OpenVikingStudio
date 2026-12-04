"""Deterministic tmp_path fixture builders for skill-bundle & aliasing unit tests."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Iterable


def create_synthetic_bundle(
    skills_root: Path,
    bundle_name: str,
    scenarios: Iterable[str] = ("scenario-alpha", "scenario-beta"),
    *,
    triggers: Iterable[str] = ("t1", "t2", "t3", "t4", "t5"),
    provenance_marker: str = "B4-Self-Verified",
) -> Path:
    """Create a minimal valid skill bundle in tmp_path without touching host ~/.openviking."""
    bundle_dir = skills_root / bundle_name
    modules_dir = bundle_dir / "modules"
    scenarios_dir = bundle_dir / "scenarios"
    modules_dir.mkdir(parents=True, exist_ok=True)
    scenarios_dir.mkdir(parents=True, exist_ok=True)

    scenario_list = list(scenarios)
    trig_yaml = "\n".join(f"  - {t}" for t in triggers)
    (bundle_dir / "SKILL.md").write_text(
        f"---\nname: {bundle_name}\ndescription: Synthetic bundle {bundle_name}\ntriggers:\n{trig_yaml}\n---\n\n# {bundle_name}\n",
        encoding="utf-8",
    )

    link_lines = "\n".join(f"- [{s}](../scenarios/{s}.md)" for s in scenario_list)
    (modules_dir / "core.md").write_text(
        f"# Core Module\n\n{link_lines}\n",
        encoding="utf-8",
    )

    for s in scenario_list:
        (scenarios_dir / f"{s}.md").write_text(
            f"---\nname: {s}\ndescription: Scenario {s} under {bundle_name}\n---\n\n# {s}\n\n" + ("Detail line.\n" * 10),
            encoding="utf-8",
        )

    (bundle_dir / "ABSORPTION_PROVENANCE.json").write_text(
        json.dumps({"bundle": bundle_name, "status": provenance_marker, "scenarios": len(scenario_list)}),
        encoding="utf-8",
    )
    return bundle_dir
