import ast
import inspect
from pathlib import Path

from openviking.session.memory.session_extract_context_provider import (
    SessionExtractContextProvider,
)

REPO_ROOT = Path(__file__).resolve().parents[2]

TARGET_FILES = [
    "openviking/session/memory/session_extract_context_provider.py",
    "openviking/storage/vectordb/utils/validation.py",
    "openviking/session/memory/utils/messages.py",
    "openviking/retrieve/read_write_decoupling.py",
    "openviking/retrieve/retrieval_stats.py",
    "openviking/search/zg_engine.py",
    "openviking/observability/context.py",
    "openviking/storage/queuefs/dlq_manager.py",
    "openviking/server/app.py",
    "openviking/server/auth/plugins/ldap.py",
    "openviking/service/search_service.py",
    "openviking/parse/parsers/media/image.py",
]


def test_no_bare_except_or_broad_except_pass_in_target_files():
    bare_excepts = []
    broad_passes = []

    for rel in TARGET_FILES:
        tree = ast.parse((REPO_ROOT / rel).read_text(encoding="utf-8"), filename=rel)
        for node in ast.walk(tree):
            if isinstance(node, ast.ExceptHandler):
                if node.type is None:
                    bare_excepts.append(f"{rel}:{node.lineno}")
                elif (
                    isinstance(node.type, ast.Name)
                    and node.type.id == "Exception"
                    and len(node.body) == 1
                    and isinstance(node.body[0], ast.Pass)
                ):
                    broad_passes.append(f"{rel}:{node.lineno}")

    assert not bare_excepts, f"Bare except found: {bare_excepts}"
    assert not broad_passes, f"Broad except Exception: pass found: {broad_passes}"


def test_create_tool_context_has_no_mutable_default_and_image_docstring_updated():
    sig = inspect.signature(SessionExtractContextProvider.create_tool_context)
    assert sig.parameters["default_search_uris"].default is None

    img_src = (REPO_ROOT / "openviking/parse/parsers/media/image.py").read_text(encoding="utf-8")
    assert "raise NotImplementedError" not in img_src
