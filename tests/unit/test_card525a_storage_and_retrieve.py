import asyncio
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from openviking.retrieve.hybrid_retriever import HybridRetriever
from openviking.retrieve.minhash_dedup import MinHashDedup
from openviking.retrieve.rrf_fusion import rrf_fuse
from openviking.storage.vectordb.index.local_index import LocalIndex, PersistentIndex


def test_local_index_close_drops_engine_proxy():
    idx = object.__new__(LocalIndex)
    idx._stop_dense_rebuild_worker = MagicMock()
    idx.dense_search = None
    proxy = MagicMock()
    idx.engine_proxy = proxy

    idx.close()

    proxy.drop.assert_called_once()
    assert idx.engine_proxy is None


def test_persistent_index_persist_updates_version_and_cleans_on_failure(tmp_path):
    vdir = tmp_path / "versions"
    vdir.mkdir()
    idx = object.__new__(PersistentIndex)
    idx.version_dir = str(vdir)
    idx.now_version = "100"

    # Case 1: dump fails (< 0) -> no leaked temp directory in version_dir
    proxy_fail = MagicMock()
    proxy_fail.get_update_ts.return_value = 200
    proxy_fail.dump.return_value = -1
    idx.engine_proxy = proxy_fail

    assert idx.persist() == 0
    assert list(vdir.iterdir()) == []
    assert idx.now_version == "100"

    # Case 2: dump succeeds -> moves to dump_version, writes .write_done, updates now_version
    proxy_ok = MagicMock()
    proxy_ok.get_update_ts.return_value = 300
    proxy_ok.dump.return_value = 300
    idx.engine_proxy = proxy_ok

    assert idx.persist() == 300
    assert idx.now_version == "300"
    assert (vdir / "300").is_dir()
    assert (vdir / "300.write_done").is_file()


def test_hybrid_retriever_offloads_sqlite_io_to_thread():
    retriever = object.__new__(HybridRetriever)
    retriever.bm25_index = MagicMock()
    retriever.bm25_index.search.return_value = []
    retriever.telemetry = MagicMock()

    called_funcs = []
    real_to_thread = asyncio.to_thread

    async def spy_to_thread(func, *args, **kwargs):
        called_funcs.append(getattr(func, "__name__", repr(func)))
        return await real_to_thread(func, *args, **kwargs)

    with (
        patch("openviking.retrieve.hybrid_retriever.asyncio.to_thread", side_effect=spy_to_thread),
        patch(
            "openviking.service.memory_lifecycle_fsm.get_lifecycle_records_batch",
            return_value={},
        ),
    ):
        fused = asyncio.run(
            retriever.retrieve_hybrid(
                query="test",
                dense_candidates=[{"uri": "viking://resources/doc1", "title": "Doc 1", "_score": 0.85}],
                limit=5,
            )
        )

    assert len(fused) == 1
    assert any("get_lifecycle_records_batch" in name for name in called_funcs)
    assert any("record" in name for name in called_funcs)
    assert len(called_funcs) == 3
    retriever.telemetry.record.assert_called_once()


def test_rrf_fuse_deduplicates_streams_and_reads_underscore_score():
    dense = [
        {"uri": "viking://a", "title": "A-top", "_score": 0.91},
        {"uri": "viking://a", "title": "A-dup", "_score": 0.12},
        {"uri": "viking://b", "title": "B", "score": 0.50},
    ]
    sparse = [
        {"uri": "viking://a", "bm25_score": 12.0},
        {"uri": "viking://a", "bm25_score": 1.0},
    ]

    fused = rrf_fuse(dense_results=dense, sparse_results=sparse, k=60, top_k=5)
    by_uri = {c.uri: c for c in fused}

    cand_a = by_uri["viking://a"]
    assert cand_a.dense_rank == 1
    assert cand_a.sparse_rank == 1
    assert cand_a.dense_score == pytest.approx(0.91)
    assert cand_a.bm25_score == pytest.approx(12.0)
    assert cand_a.origin == "hybrid"
    assert "_score" not in cand_a.extra_metadata
    # Exact RRF: 1/(60+1) + 1/(60+1) = 2/61, NOT 3/61
    assert cand_a.rrf_score == pytest.approx(round(2.0 / 61.0, 6))

    # B should get dense_rank == 2 (duplicate A did not consume a rank)
    assert by_uri["viking://b"].dense_rank == 2


def test_minhash_lsh_band_key_delimiter_prevents_false_collision():
    dedup = MinHashDedup(num_perm=2, num_bands=1, threshold=0.0)
    sigs = iter([[1, 23], [12, 3]])
    with patch.object(dedup, "compute_signature", side_effect=lambda _s: next(sigs)):
        results = dedup.deduplicate([("c1", "alpha beta"), ("c2", "gamma delta")])

    assert len(results) == 2
    assert results[0].is_duplicate is False
    assert results[1].is_duplicate is False
