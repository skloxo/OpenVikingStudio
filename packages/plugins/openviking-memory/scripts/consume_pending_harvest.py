#!/usr/bin/env python3
"""Three-stage funnel consumer for OpenViking pending_harvest/ backlog (#645).

Stages:
1. DROP_EMPTY: empty or <30-char error_summary -> archive locally without touching VK.
2. DEDUP_SKIP: EntityGrounder + /api/v1/search similarity >= 0.88 -> archive locally.
3. PROMOTE: write distilled candidate to master_memory/evolution_lessons/ and archive locally.

Defaults to --dry-run (read-only preview). Pass --apply to mutate.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import urllib.request
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

PLUGIN_DIR = Path(__file__).resolve().parent.parent
MIN_SUMMARY_CHARS = 30
DEFAULT_DEDUP_THRESHOLD = 0.88


def _load_api_config(plugin_dir: Path) -> Tuple[str, str]:
    api = os.environ.get("OPENVIKING_API", "").strip()
    key = os.environ.get("OPENVIKING_API_KEY", "").strip()
    candidates = [
        plugin_dir / "config.json",
        Path.home() / ".gemini" / "config" / "plugins" / "openviking-memory" / "config.json",
    ]
    for cfg_file in candidates:
        if cfg_file.is_file():
            try:
                cfg = json.loads(cfg_file.read_text(encoding="utf-8"))
                api = api or str(cfg.get("api_url", "")).strip()
                key = key or str(cfg.get("api_key", "")).strip()
            except Exception:
                pass
    return (api or "http://127.0.0.1:1933").rstrip("/"), key


def _ground_entities(plugin_dir: Path, text: str) -> List[str]:
    shared_dir = plugin_dir / "shared"
    if str(shared_dir) not in sys.path:
        sys.path.insert(0, str(shared_dir))
    try:
        from entity_grounder import ground_entities
        return ground_entities(text)
    except Exception:
        return []


def _http_search(api: str, key: str, query: str) -> Optional[float]:
    url = f"{api}/api/v1/search/find"
    headers = {"Content-Type": "application/json"}
    if key:
        headers["X-API-Key"] = key
        headers["Authorization"] = f"Bearer {key}"
    body = json.dumps({"query": query[:300], "limit": 3}, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=3.0) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
            items = data.get("result") or data.get("results") or data.get("matched_contexts") or []
            if isinstance(items, dict):
                items = items.get("matched_contexts") or items.get("memories") or []
            scores = [float(it.get("score", 0.0)) for it in items if isinstance(it, dict)]
            return max(scores) if scores else 0.0
    except Exception:
        return None


def _http_write(api: str, key: str, uri: str, content: str) -> bool:
    url = f"{api}/api/v1/content/write?valet=false"
    headers = {"Content-Type": "application/json"}
    if key:
        headers["X-API-Key"] = key
        headers["Authorization"] = f"Bearer {key}"
    body = json.dumps(
        {"uri": uri, "content": content, "mode": "replace", "wait": False},
        ensure_ascii=False,
    ).encode("utf-8")
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=5.0) as resp:
            return resp.status == 200
    except Exception:
        return False


def _archive_file(src: Path, archive_dir: Path) -> None:
    archive_dir.mkdir(parents=True, exist_ok=True)
    shutil.move(str(src), str(archive_dir / src.name))


def consume_pending_harvest(
    pending_dir: Path,
    *,
    plugin_dir: Optional[Path] = None,
    apply: bool = False,
    dedup_threshold: float = DEFAULT_DEDUP_THRESHOLD,
    search_fn: Optional[Callable[[str], Optional[float]]] = None,
    write_fn: Optional[Callable[[str, str], bool]] = None,
) -> Dict[str, Any]:
    """Scan pending_harvest/harvest_*.json, classify, and optionally promote/archive."""
    eff_plugin_dir = plugin_dir or PLUGIN_DIR
    api, key = _load_api_config(eff_plugin_dir)
    do_search = search_fn or (lambda q: _http_search(api, key, q))
    do_write = write_fn or (lambda u, c: _http_write(api, key, u, c))

    archive_dir = pending_dir / ".archived"
    files = sorted(pending_dir.glob("harvest_*.json")) if pending_dir.is_dir() else []

    decisions: List[Dict[str, Any]] = []
    counts = {"DROP_EMPTY": 0, "DEDUP_SKIP": 0, "PROMOTE": 0, "DEFERRED_OFFLINE": 0}

    for fpath in files:
        try:
            data = json.loads(fpath.read_text(encoding="utf-8"))
        except Exception:
            counts["DROP_EMPTY"] += 1
            decisions.append({"file": fpath.name, "action": "DROP_EMPTY", "reason": "invalid_json"})
            if apply:
                _archive_file(fpath, archive_dir)
            continue

        summaries = [str(s).strip() for s in (data.get("error_summary") or []) if str(s).strip()]
        joined = "\n".join(summaries).strip()
        if len(joined) < MIN_SUMMARY_CHARS:
            counts["DROP_EMPTY"] += 1
            decisions.append({"file": fpath.name, "action": "DROP_EMPTY", "reason": "empty_or_too_short"})
            if apply:
                _archive_file(fpath, archive_dir)
            continue

        entities = list(
            dict.fromkeys(
                [*(data.get("canonical_entities") or []), *_ground_entities(eff_plugin_dir, joined)]
            )
        )
        max_sim = do_search(joined)
        if max_sim is None:
            counts["DEFERRED_OFFLINE"] += 1
            decisions.append({"file": fpath.name, "action": "DEFERRED_OFFLINE", "entities": entities})
            continue

        if max_sim >= dedup_threshold:
            counts["DEDUP_SKIP"] += 1
            decisions.append(
                {"file": fpath.name, "action": "DEDUP_SKIP", "max_sim": round(max_sim, 4), "entities": entities}
            )
            if apply:
                _archive_file(fpath, archive_dir)
            continue

        target_uri = f"viking://resources/master_memory/evolution_lessons/{fpath.stem}.md"
        counts["PROMOTE"] += 1
        decisions.append(
            {
                "file": fpath.name,
                "action": "PROMOTE",
                "target_uri": target_uri,
                "max_sim": round(max_sim, 4),
                "entities": entities,
            }
        )
        if apply:
            md = (
                f"# Harvested Self-Heal Lesson ({fpath.stem})\n"
                f"- **Session ID**: `{data.get('session_id', '')}`\n"
                f"- **Timestamp**: `{data.get('timestamp', '')}`\n"
                f"- **Canonical Entities**: {', '.join(entities) if entities else 'none'}\n\n"
                f"## Summary\n{joined}\n"
            )
            if do_write(target_uri, md):
                _archive_file(fpath, archive_dir)

    return {
        "mode": "apply" if apply else "dry_run",
        "scanned": len(files),
        "counts": counts,
        "decisions": decisions,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Consume OpenViking pending_harvest backlog")
    parser.add_argument("--pending-dir", type=Path, default=PLUGIN_DIR / "pending_harvest")
    parser.add_argument("--apply", action="store_true", help="Actually write to VK and archive files")
    parser.add_argument("--threshold", type=float, default=DEFAULT_DEDUP_THRESHOLD)
    args = parser.parse_args()

    report = consume_pending_harvest(
        args.pending_dir,
        apply=args.apply,
        dedup_threshold=args.threshold,
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
