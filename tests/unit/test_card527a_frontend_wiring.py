from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]


def _read(rel_path: str) -> str:
    return (REPO_ROOT / rel_path).read_text(encoding="utf-8")


def test_query_keys_aligned_for_topology_and_conflicts():
    relations = _read("src/routes/graph/-components/node-relations-manager.tsx")
    assert "['knowledge-graph-topology']" in relations
    assert "['knowledge-topology']" not in relations

    dream = _read("src/routes/retrieval/-components/temporal-decay-dream-card.tsx")
    assert "['memory-conflicts-stats']" in dream
    assert "['conflict-stats']" not in dream


def test_retrieval_benchmark_drawer_and_metrics_card_wired():
    route = _read("src/routes/retrieval/route.tsx")
    assert "onOpenBenchmark={() => setBenchmarkOpen(true)}" in route
    assert "open={benchmarkOpen}" in route
    assert "onOpenChange={setBenchmarkOpen}" in route

    drawer = _read("src/routes/retrieval/-components/benchmark-drawer.tsx")
    assert "controlledOpen" in drawer
    assert "controlledOnOpenChange" in drawer


def test_upload_task_dialog_and_playground_panel_search_fixed():
    dialog = _read("src/routes/resources/-components/upload-task-dialog.tsx")
    assert "task.serverTaskId ?? task.id" in dialog

    playground = _read("src/routes/playground/route.tsx")
    assert "search.panel === 'visualLauncher'" in playground


def test_file_preview_and_json_viewer_have_no_dead_props():
    preview = _read("src/routes/resources/-components/file-preview.tsx")
    assert "requireKnownSize" not in preview
    assert "isContentLoaded" not in preview
    assert "canLoadContent" not in preview

    json_viewer = _read("src/routes/resources/-components/file-preview/json-viewer.tsx")
    assert "appearance=" not in json_viewer
    assert "enableLanguageSupport=" not in json_viewer
    assert "lineWrapping=" not in json_viewer
