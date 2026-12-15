# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
from __future__ import annotations

from openviking.server.mcp_tools.shared import _READ_ONLY_TOOL_ANNOTATIONS, _RETRY_SAFE_DESTRUCTIVE_TOOL_ANNOTATIONS

import json

from openviking.server.mcp_tools.shared import _get_ctx, logger, mcp


@mcp.tool(annotations=_READ_ONLY_TOOL_ANNOTATIONS)
async def openviking_skill_validate(
    raw_content: str,
) -> str:
    """Validate a SKILL.md draft against YAML frontmatter specifications, slug conventions, and tool contracts."""
    import json
    from openviking.service.skill_validator import SkillValidator

    result = SkillValidator.validate_content(raw_content)
    return json.dumps(result.to_dict(), ensure_ascii=False, indent=2)


@mcp.tool(annotations=_READ_ONLY_TOOL_ANNOTATIONS)
async def openviking_skill_intent_match(
    query: str,
    triggers: list[str],
    threshold: float = 0.6,
) -> str:
    """Simulate natural language intent matching against skill triggers in a zero-dependency sandbox."""
    import json
    from openviking.service.skill_intent_matcher import SkillIntentMatcher

    result = SkillIntentMatcher.match_intent(
        query=query, triggers=triggers, threshold=threshold
    )
    return json.dumps(result.to_dict(), ensure_ascii=False, indent=2)


@mcp.tool(annotations=_RETRY_SAFE_DESTRUCTIVE_TOOL_ANNOTATIONS)
async def openviking_skill_publish(
    raw_content: str,
    force_overwrite: bool = False,
) -> str:
    """Pre-flight validate and atomically publish a SKILL.md draft into the Viking master memory vault."""
    import json
    from openviking.service.skill_publisher import SkillPublisher

    result = SkillPublisher.publish_skill(
        raw_content=raw_content, force_overwrite=force_overwrite
    )
    return json.dumps(result.to_dict(), ensure_ascii=False, indent=2)


@mcp.tool(annotations=_READ_ONLY_TOOL_ANNOTATIONS)
async def openviking_skill_judge(
    raw_content: str,
    passing_score: float = 70.0,
) -> str:
    """Evaluate skill SOP quality and passing gate scores across 4 orthogonal dimensions (SkillOpt Judge)."""
    import json
    from openviking.service.skill_opt_judge import SkillOptJudge

    result = SkillOptJudge.evaluate_skill(
        raw_content=raw_content, passing_score=passing_score
    )
    return json.dumps(result.to_dict(), ensure_ascii=False, indent=2)


@mcp.tool(annotations=_READ_ONLY_TOOL_ANNOTATIONS)
async def openviking_skill_remediate(
    raw_content: str,
    skill_slug: str = "",
) -> str:
    """Audit skill health across 4 dimensions and synthesize deterministic auto-remediation patches."""
    import json
    from openviking.service.skill_health_scorer import SkillRemediationGenerator

    result = SkillRemediationGenerator.remediate(
        raw_content=raw_content, skill_slug=skill_slug or None
    )
    return json.dumps(result.to_dict(), ensure_ascii=False, indent=2)


@mcp.tool(annotations=_RETRY_SAFE_DESTRUCTIVE_TOOL_ANNOTATIONS)
async def openviking_skill_weight_tune(
    skill_slug: str,
    verdict: str = "PASS",
    confidence: float = 1.0,
    notes: str = "",
) -> str:
    """Dynamically tune and ingest skill utility weight based on Attempt feedback (SkillOpt)."""
    import json
    from openviking.service.skill_weight_tuner import SkillWeightTuner

    tuner = SkillWeightTuner.get_instance()
    result = tuner.tune_weight(
        skill_slug=skill_slug,
        verdict=verdict,
        confidence=confidence,
        notes=notes,
    )
    return json.dumps(result.to_dict(), ensure_ascii=False, indent=2)


@mcp.tool(annotations=_RETRY_SAFE_DESTRUCTIVE_TOOL_ANNOTATIONS)
async def openviking_skill_evolution_pipeline(
    action: str = "preview",
    dry_run: bool = True,
    cluster_domain: str = "",
    max_clusters: int = 10,
    min_cluster_size: int = 2,
    quarantine_timestamp: str = "",
) -> str:
    """Run, preview, or rollback the automated skill evolution and crystallization pipeline.

    Connects SkillIntentMatcher, SkillHealthScorer, SkillRemediationGenerator,
    Asset Heritage protocol, SkillOptJudge, SkillPublisher, and SkillWeightTuner into
    an automated crystallization assembly line to consolidate homogenous skills.

    Actions:
      - 'preview': Identify homogenous collision clusters and simulate crystallization (dry-run).
      - 'run': Execute full crystallization pipeline (if dry_run=False, commits to VikingFS & local mirror).
      - 'status': Query summary report of clusters, collisions, and health distribution.
      - 'rollback': Revert skills from atomic quarantine backup snapshot.
    """
    import json
    from openviking.service.skill_evolution_pipeline import SkillEvolutionPipeline

    pipeline = SkillEvolutionPipeline()
    act = action.lower().strip()

    if act == "preview":
        report = pipeline.run_pipeline(
            dry_run=True,
            max_clusters=max_clusters,
            target_domain=cluster_domain or None,
        )
        return json.dumps({"status": "ok", "dry_run": True, "report": report.to_dict()}, ensure_ascii=False, indent=2)

    elif act == "run":
        report = pipeline.run_pipeline(
            dry_run=dry_run,
            max_clusters=max_clusters,
            target_domain=cluster_domain or None,
        )
        return json.dumps({"status": "ok", "dry_run": dry_run, "report": report.to_dict()}, ensure_ascii=False, indent=2)

    elif act == "rollback":
        res = pipeline.rollback_crystallization(quarantine_timestamp=quarantine_timestamp or None)
        return json.dumps(res, ensure_ascii=False, indent=2)

    elif act == "status":
        clusters = pipeline.identify_homogenous_clusters(min_cluster_size=min_cluster_size)
        skill_metrics = pipeline.compute_real_skill_metrics()
        sample_scores = [c.avg_health_score for c in clusters if c.avg_health_score > 0]
        avg_health = sum(sample_scores) / len(sample_scores) if sample_scores else skill_metrics.get("avg_health", 0.0)
        return json.dumps(
            {
                "status": "ok",
                "metrics": {
                    "intent_collisions": len(clusters),
                    "total_homogenous_skills": sum(c.candidate_count for c in clusters),
                    "average_health_score": round(avg_health, 1),
                    "s_grade_ratio": skill_metrics.get("s_grade_ratio", 0.0),
                    "attempt_pass_rate": skill_metrics.get("attempt_pass_rate", 0.0),
                },
                "total_clusters": len(clusters),
                "clusters": [c.to_dict() for c in clusters[:10]],
            },
            ensure_ascii=False,
            indent=2,
        )

    else:
        return json.dumps(
            {"error": f"Unknown action: {action}. Expected: preview | run | rollback | status"},
            ensure_ascii=False,
        )
