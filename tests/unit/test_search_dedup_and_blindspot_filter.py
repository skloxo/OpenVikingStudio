"""Unit tests for retrieval URI deduplication and blindspot chatter filtering (#803)."""

from __future__ import annotations

from types import SimpleNamespace

from openviking.service.blindspot_filter import is_conversational_chatter
from openviking.service.knowledge_deficit import sanitize_blindspot_query
from openviking.service.search_result_dedup import canonical_dedup_key, deduplicate_find_result


def test_dedup_prefers_canonical_resources_over_legacy_agent_skill_and_user_mirror():
    result = SimpleNamespace(
        resources=[
            SimpleNamespace(
                uri="viking://resources/master_memory/evolution_lessons/20261215_wsl2_ext4.md",
                score=0.76,
            ),
            SimpleNamespace(
                uri="viking://resources/skills/keepass-vault/SKILL.md",
                score=0.75,
            ),
        ],
        skills=[
            SimpleNamespace(
                uri="viking://agent/skills/keepass-vault/SKILL.md",
                score=0.80,
            ),
            SimpleNamespace(
                uri="viking://agent/skills/only-in-agent/SKILL.md",
                score=0.70,
            ),
        ],
        memories=[
            SimpleNamespace(
                uri="viking://user/antigravity@2080ti/memories/experiences/20261215_wsl2_ext4.md",
                score=0.74,
            ),
            SimpleNamespace(
                uri="viking://user/antigravity@2080ti/memories/entities/unique.md",
                score=0.68,
            ),
        ],
    )

    deduplicate_find_result(result)

    assert [x.uri for x in result.resources] == [
        "viking://resources/master_memory/evolution_lessons/20261215_wsl2_ext4.md",
        "viking://resources/skills/keepass-vault/SKILL.md",
    ]
    assert [x.uri for x in result.skills] == [
        "viking://agent/skills/only-in-agent/SKILL.md",
    ]
    assert [x.uri for x in result.memories] == [
        "viking://user/antigravity@2080ti/memories/entities/unique.md",
    ]


def test_dedup_keeps_highest_score_for_identical_uri():
    result = SimpleNamespace(
        resources=[
            SimpleNamespace(uri="viking://resources/a.md", score=0.55),
            SimpleNamespace(uri="viking://resources/a.md/", score=0.88),
        ],
        skills=[],
        memories=[],
    )
    deduplicate_find_result(result)
    assert len(result.resources) == 1
    assert result.resources[0].score == 0.88


def test_blindspot_filter_rejects_chatter_and_preserves_technical_queries():
    assert is_conversational_chatter("同意") is True
    assert is_conversational_chatter("好，可以的。现在还有什么任务没完成？") is True
    assert is_conversational_chatter("我还在纠结，你看其实乱堆乱放和环卫绿化差别真的挺大的") is True
    assert is_conversational_chatter("@[Quote] 同意") is True
    assert sanitize_blindspot_query("看看今天的遥测、评价、调用反馈如何。 看看还有什么未完成的todo") == ""

    assert is_conversational_chatter("GateKit wsl_ext4 配置") is False
    assert sanitize_blindspot_query("KeePass 凭据保险库") == "KeePass 凭据保险库"
    assert canonical_dedup_key("viking://agent/skills/foo/SKILL.md")[0] == "skill:foo/skill.md"
