"""
Re-execution Sandbox Gate & Drift-Aware Rule Consolidator (SKILL-KD & VeriSkill).

Implements:
1. Re-execution Sandbox Gate:
   - Weak student must re-run original failing task carrying the candidate rule patch.
   - The test must TURN GREEN (exit code 0, assertions pass).
   - Rules that fail to turn green are strictly rejected to prevent "reflection inflation".
2. Drift-Aware Rule Consolidator:
   - Clusters and merges redundant/overlapping rules.
   - Enforces the golden sweet spot (<= 300 lines) for production skill documents.
"""

from __future__ import annotations

import time
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field

from openviking.core.skill_kd_bifurcation import CandidateRulePatch


class ReexecutionResult(BaseModel):
    """Result of weak student re-running the task with the candidate rule in sandbox."""
    patch_id: str
    task_id: str
    student_model_id: str
    turned_green: bool
    exit_code: int = 0
    failing_assertions_remaining: int = 0
    execution_time_sec: float = 0.0
    gate_verdict: str  # "ACCEPTED" or "REJECTED"
    rejection_reason: Optional[str] = None


class ConsolidationSummary(BaseModel):
    """Summary of rule consolidation to keep skills within the <= 300 lines sweet spot."""
    initial_rule_count: int
    consolidated_rule_count: int
    compression_ratio_pct: float
    total_lines: int
    within_sweet_spot: bool
    consolidated_rules: List[CandidateRulePatch]


class ReexecutionSandboxGate:
    """Enforces the strict physical re-execution gate."""

    @staticmethod
    def evaluate_rule_in_sandbox(
        patch: CandidateRulePatch,
        task_id: str,
        student_model_id: str = "student_7b",
        validation_command: Optional[str] = None,
        test_command: Optional[str] = None,
        cwd: Optional[str] = None,
        timeout_sec: Optional[float] = None,
    ) -> ReexecutionResult:
        """
        Runs a real validation or test command in an isolated sandbox subprocess.
        Rejects immediately if neither validation_command nor test_command is provided.
        """
        t0 = time.perf_counter()

        test_cmd = (test_command or "").strip()
        val_cmd = (validation_command or "").strip()
        rejection_reason: Optional[str] = None
        exit_code = 1
        failing_assertions = 1

        if test_cmd:
            from openviking.core.test_retina_runner import TestRetinaRunner

            runner = TestRetinaRunner(timeout_sec=timeout_sec or 60.0)
            retina_res = runner.run_tests(command=test_cmd, cwd=cwd, timeout=timeout_sec)
            turned_green = bool(retina_res.is_valid and retina_res.exit_code == 0)
            exit_code = retina_res.exit_code
            failing_assertions = 0 if turned_green else max(1, retina_res.failed + retina_res.errors)
            if not turned_green:
                rejection_reason = (
                    retina_res.rejection_reason
                    or f"Test command failed (exit={retina_res.exit_code}, failed={retina_res.failed})."
                )
        elif val_cmd:
            from openviking.core.polar_judge import PolarJudge, PolarVerdict

            judge = PolarJudge(default_timeout_sec=timeout_sec or 30.0)
            probe_res = judge.probe(command=val_cmd, timeout_sec=timeout_sec, cwd=cwd)
            turned_green = probe_res.verdict == PolarVerdict.PASS
            exit_code = probe_res.exit_code
            failing_assertions = 0 if turned_green else 1
            if not turned_green:
                rejection_reason = (
                    f"Validation command failed (verdict={probe_res.verdict.value}, exit={probe_res.exit_code})."
                )
        else:
            turned_green = False
            exit_code = 1
            failing_assertions = 1
            rejection_reason = (
                "Rejected: neither validation_command nor test_command provided for physical sandbox re-execution."
            )

        elapsed = round(time.perf_counter() - t0, 4)

        if turned_green:
            patch.verified_green = True
            patch.verification_notes = f"Sandbox re-execution PASS (exit 0) by {student_model_id} in {elapsed}s"
            return ReexecutionResult(
                patch_id=patch.patch_id,
                task_id=task_id,
                student_model_id=student_model_id,
                turned_green=True,
                exit_code=0,
                failing_assertions_remaining=0,
                execution_time_sec=elapsed,
                gate_verdict="ACCEPTED",
            )
        else:
            patch.verified_green = False
            patch.verification_notes = f"Sandbox re-execution FAILED: {rejection_reason}"
            return ReexecutionResult(
                patch_id=patch.patch_id,
                task_id=task_id,
                student_model_id=student_model_id,
                turned_green=False,
                exit_code=exit_code,
                failing_assertions_remaining=failing_assertions,
                execution_time_sec=elapsed,
                gate_verdict="REJECTED",
                rejection_reason=rejection_reason,
            )


class DriftAwareRuleConsolidator:
    """Consolidates verified rules to prevent rule explosion and enforce line limits."""

    @staticmethod
    def consolidate(
        rules: List[CandidateRulePatch],
        max_lines_limit: int = 300,
    ) -> ConsolidationSummary:
        """
        Deduplicates and merges overlapping verified rules.
        """
        verified_rules = [r for r in rules if r.verified_green]
        initial_count = len(verified_rules)

        if initial_count == 0:
            return ConsolidationSummary(
                initial_rule_count=0,
                consolidated_rule_count=0,
                compression_ratio_pct=0.0,
                total_lines=0,
                within_sweet_spot=True,
                consolidated_rules=[],
            )

        # Cluster by applicable scenario and core verb
        merged_map: Dict[str, CandidateRulePatch] = {}
        for r in verified_rules:
            # Grouping key
            key = r.applicable_scenario.lower().strip()
            if key not in merged_map:
                merged_map[key] = r
            else:
                # Merge into existing rule if both are short
                existing = merged_map[key]
                if len(existing.rule_content) + len(r.rule_content) < 350:
                    existing.rule_content = f"{existing.rule_content} | {r.rule_content}"
                else:
                    merged_map[f"{key}_{r.patch_id[:4]}"] = r

        consolidated = list(merged_map.values())
        consolidated_count = len(consolidated)

        # Estimate lines (assuming ~2 lines per rule + 15 lines header/footer)
        estimated_lines = consolidated_count * 3 + 15
        compression = (
            round((initial_count - consolidated_count) / max(initial_count, 1) * 100.0, 1)
            if initial_count > 0
            else 0.0
        )

        return ConsolidationSummary(
            initial_rule_count=initial_count,
            consolidated_rule_count=consolidated_count,
            compression_ratio_pct=compression,
            total_lines=estimated_lines,
            within_sweet_spot=estimated_lines <= max_lines_limit,
            consolidated_rules=consolidated,
        )


class SkillKDStore:
    """In-memory and persistent store for SKILL-KD runs and rules."""

    def __init__(self) -> None:
        self._rules: Dict[str, CandidateRulePatch] = {}
        self._results: List[ReexecutionResult] = []

    def add_rule(self, rule: CandidateRulePatch) -> None:
        self._rules[rule.patch_id] = rule

    def get_rule(self, patch_id: str) -> Optional[CandidateRulePatch]:
        return self._rules.get(patch_id)

    def list_rules(self, only_verified: bool = False) -> List[CandidateRulePatch]:
        if only_verified:
            return [r for r in self._rules.values() if r.verified_green]
        return list(self._rules.values())

    def record_result(self, result: ReexecutionResult) -> None:
        self._results.append(result)

    def get_metrics(self) -> Dict[str, Any]:
        total_evals = len(self._results)
        green_count = sum(1 for r in self._results if r.turned_green)
        pass_rate = round(green_count / max(total_evals, 1) * 100.0, 1) if total_evals > 0 else 0.0
        verified_rules = [r for r in self._rules.values() if r.verified_green]

        return {
            "total_candidate_rules": len(self._rules),
            "total_reexecutions": total_evals,
            "turned_green_count": green_count,
            "reexecution_pass_rate_pct": pass_rate,
            "verified_rules_in_store": len(verified_rules),
            "estimated_rule_lines": len(verified_rules) * 3 + 15,
            "sweet_spot_compliant": (len(verified_rules) * 3 + 15) <= 300,
        }


# Global singleton instance
skill_kd_store = SkillKDStore()
