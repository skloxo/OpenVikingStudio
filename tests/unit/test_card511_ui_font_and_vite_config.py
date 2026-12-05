import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SRC_DIR = REPO_ROOT / "src"
VITE_CONFIG = REPO_ROOT / "vite.config.ts"

SUB_12PX_RE = re.compile(
    r"""fontSize\s*=\s*\{?\s*["']?(?:1[01]|[1-9])(?!\d)["']?\s*\}?|text-\[(?:1[01]|[1-9])px\]"""
)


def test_no_sub_12px_font_sizes_in_src():
    """All production frontend files under src/ must obey the >=12px font size floor."""
    violations = []
    for path in sorted(SRC_DIR.rglob("*")):
        if path.suffix not in {".ts", ".tsx"}:
            continue
        if ".test." in path.name or ".spec." in path.name or "__tests__" in path.parts:
            continue
        content = path.read_text(encoding="utf-8", errors="ignore")
        for lineno, line in enumerate(content.splitlines(), start=1):
            if SUB_12PX_RE.search(line):
                violations.append(f"{path.relative_to(REPO_ROOT)}:{lineno}: {line.strip()}")

    assert not violations, "Sub-12px font sizes found:\n" + "\n".join(violations)


def test_vite_config_has_no_dev_disk_write_middleware():
    """vite.config.ts must not contain harness-physical-api, execSync, or hardcoded /home/skloxo/."""
    content = VITE_CONFIG.read_text(encoding="utf-8")
    assert "harness-physical-api" not in content
    assert "write_disambiguation" not in content
    assert "refine_gate" not in content
    assert "execSync" not in content
    assert "/home/skloxo/" not in content
