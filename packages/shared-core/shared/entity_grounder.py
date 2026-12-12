"""Deterministic entity vocabulary grounding for OpenViking (#625).

Single-source glossary mapping cluster/system aliases to canonical names
without mutating original prose or URLs.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Dict, List, Optional, Pattern, Tuple

DEFAULT_GLOSSARY: Dict[str, List[str]] = {
    "2080Ti": ["2080ti", "RTX2080Ti", "本地2080Ti", "本地GPU机", "2080Ti节点"],
    "3070": ["3070节点", "RTX3070", "远程3070"],
    "MacStudio": ["mac studio", "Mac Studio", "macstudio"],
    "DidiJumpHost": ["滴滴跳板机", "跳板机", "10.132.182.32"],
    "OpenViking": ["openviking", "VK", "vk.tide.red", "体外大脑"],
    "Tududi": ["tududi", "todo.tide.red"],
    "GridPlatform": ["网格化管理平台", "美丽园区网格化", "fsk.tide.red", "gmp.db"],
    "CPA": ["cpa", "cpa-squad", "cpa_squad"],
    "SearchGateway": ["search-gateway", "search_gateway", "spa.tide.red", "Crawl4AI"],
    "KeePass": ["keepass", "keepass-vault", "KeePassXC"],
    "MOP": ["mop", "mobile-operator"],
    "Komari": ["komari", "home.tide.red"],
    "FastMCP": ["fastmcp", "MCP"],
    "SQLite-WAL": ["sqlite wal", "sqlite-wal"],
    "WSL2": ["wsl2", "wsl", "Ubuntu-24.04"],
}

_ASCII_WORD_RE = re.compile(r"^[a-zA-Z0-9_.\-]+$")


def load_glossary(custom_path: Optional[Path] = None) -> Dict[str, List[str]]:
    """Load built-in glossary merged with optional ~/.openviking/entity_glossary.json."""
    merged: Dict[str, List[str]] = {k: list(v) for k, v in DEFAULT_GLOSSARY.items()}
    path = custom_path or (Path.home() / ".openviking" / "entity_glossary.json")
    if path.is_file():
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                for canonical, aliases in raw.items():
                    if isinstance(canonical, str) and isinstance(aliases, list):
                        existing = merged.setdefault(canonical.strip(), [])
                        for a in aliases:
                            if isinstance(a, str) and a.strip() and a.strip() not in existing:
                                existing.append(a.strip())
        except Exception:
            pass
    return merged


class EntityGrounder:
    """Word-boundary-safe deterministic entity matcher and canonicalizer."""

    def __init__(self, glossary: Optional[Dict[str, List[str]]] = None) -> None:
        self._glossary = glossary if glossary is not None else load_glossary()
        self._exact_map: Dict[str, str] = {}
        self._patterns: List[Tuple[str, Pattern[str]]] = []

        # Sort aliases longest-first so specific terms match before shorter ones
        candidates: List[Tuple[str, str]] = []
        for canonical, aliases in self._glossary.items():
            self._exact_map[canonical.lower()] = canonical
            candidates.append((canonical, canonical))
            for alias in aliases:
                clean = alias.strip()
                if clean:
                    self._exact_map[clean.lower()] = canonical
                    candidates.append((clean, canonical))

        candidates.sort(key=lambda pair: len(pair[0]), reverse=True)
        for term, canonical in candidates:
            escaped = re.escape(term)
            if _ASCII_WORD_RE.match(term):
                pat = re.compile(rf"(?<![a-zA-Z0-9_]){escaped}(?![a-zA-Z0-9_])", re.IGNORECASE)
            else:
                pat = re.compile(escaped, re.IGNORECASE)
            self._patterns.append((canonical, pat))

    def canonicalize_name(self, name: str) -> str:
        """Map a single entity/skill name to its canonical form if known."""
        clean = str(name or "").strip()
        if not clean:
            return ""
        return self._exact_map.get(clean.lower(), clean)

    def ground_entities(self, text: str) -> List[str]:
        """Extract deduplicated canonical entity names from text without modifying it."""
        if not text:
            return []
        found: List[str] = []
        seen = set()
        for canonical, pat in self._patterns:
            if canonical not in seen and pat.search(text):
                seen.add(canonical)
                found.append(canonical)
        return found


_DEFAULT_GROUNDER: Optional[EntityGrounder] = None


def get_grounder() -> EntityGrounder:
    global _DEFAULT_GROUNDER
    if _DEFAULT_GROUNDER is None:
        _DEFAULT_GROUNDER = EntityGrounder()
    return _DEFAULT_GROUNDER


def ground_entities(text: str) -> List[str]:
    return get_grounder().ground_entities(text)


def canonicalize_name(name: str) -> str:
    return get_grounder().canonicalize_name(name)
