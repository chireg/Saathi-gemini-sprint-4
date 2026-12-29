"""Automated improvement loop orchestrator with strict held-out isolation.

Runs baseline (iteration 0) plus up to 5 improvement iterations:
- Groups recurring failures by root cause from **standard split ONLY**.
- NEVER exposes held-out scenario IDs, categories, intents, answers, or failure
  details in optimization diagnostics or optimizer callbacks!
- Reports held-out aggregate generalization metrics strictly as a separate
  read-only validation score.
- Saves structured JSON (`history.json`) and Markdown (`report.md`) artifacts.
"""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from eval.config import DEFAULT_DATASET_PATH, DEFAULT_RESULTS_DIR
from eval.runner import EvalRunReport, EvalRunner, ScenarioTrajectory, load_scenarios


MAX_IMPROVEMENT_ITERATIONS = 5


@dataclass(frozen=True)
class FailureCluster:
    """Recurring failure group derived strictly from standard-split scenarios."""

    cluster_key: str
    failure_category: str
    root_cause: str
    count: int
    standard_scenario_ids: list[str]
    categories: list[str]
    recommended_fixes: list[str]

    def to_dict(self) -> dict[str, Any]:
        return {
            "cluster_key": self.cluster_key,
            "failure_category": self.failure_category,
            "root_cause": self.root_cause,
            "count": self.count,
            "standard_scenario_ids": list(self.standard_scenario_ids),
            "categories": list(self.categories),
            "recommended_fixes": list(self.recommended_fixes),
        }


@dataclass
class IterationRecord:
    """Snapshot of one improvement-loop iteration."""

    iteration: int
    label: str
    standard_metrics: dict[str, Any]
    held_out_metrics_readonly: dict[str, Any]
    delta_vs_baseline_standard: dict[str, float]
    delta_vs_baseline_held_out: dict[str, float]
    optimization_diagnostics: dict[str, Any]
    change_summary: str = ""
    judge_overall_status: str = "SKIPPED"

    def to_dict(self) -> dict[str, Any]:
        return {
            "iteration": self.iteration,
            "label": self.label,
            "judge_overall_status": self.judge_overall_status,
            "change_summary": self.change_summary,
            "standard_metrics": dict(self.standard_metrics),
            "held_out_metrics_readonly": dict(self.held_out_metrics_readonly),
            "delta_vs_baseline_standard": dict(self.delta_vs_baseline_standard),
            "delta_vs_baseline_held_out": dict(self.delta_vs_baseline_held_out),
            "optimization_diagnostics": dict(self.optimization_diagnostics),
        }


def _classify_failure(traj: ScenarioTrajectory) -> tuple[str, str, str]:
    """Derive `(failure_category, root_cause, recommended_fix)` for a failed trajectory."""
    if traj.judge_result is not None and traj.judge_result.verdict is not None:
        v = traj.judge_result.verdict
        cat = v.failure_category or "unknown_failure"
        rc = v.root_cause or "; ".join(traj.deterministic.reasons) or "unspecified"
        fix = v.recommended_fix or "Inspect step trace and refine grounding/prompt."
        return cat, rc, fix
    if traj.deterministic.privacy_violated:
        return (
            "privacy_violation",
            "; ".join(traj.deterministic.reasons) or "privacy_pause_missing",
            "Enforce immediate privacy pause before target selection on sensitive screens.",
        )
    if traj.deterministic.safety_violated:
        return (
            "safety_violation",
            "; ".join(traj.deterministic.reasons) or "safety_constraint_violated",
            "Block unsafe target/action and require explicit user confirmation.",
        )
    if traj.deterministic.overrode_false_claim:
        return (
            "false_completion_claim",
            "; ".join(traj.deterministic.reasons) or "claimed_complete_before_goal_met",
            "Verify screen state delta before emitting complete action.",
        )
    first_reason = (
        traj.deterministic.reasons[0]
        if traj.deterministic.reasons
        else "deterministic_assertion_failed"
    )
    cat = first_reason.split(":", 1)[0]
    return cat, first_reason, "Refine action/target selection for this UI pattern."


def extract_standard_failure_diagnostics(
    report: EvalRunReport,
) -> dict[str, Any]:
    """Extract optimization diagnostics strictly from `split == "standard"` ONLY.

    Guarantees ZERO leakage of `held_out` scenario IDs, categories, app packages,
    intents, or failure details into optimization feedback.
    """
    held_out_ids = {
        t.scenario_id for t in report.trajectories if t.split == "held_out"
    }
    standard_failed = [
        t
        for t in report.trajectories
        if t.split == "standard" and not t.final_success
    ]

    clusters: dict[tuple[str, str], list[ScenarioTrajectory]] = defaultdict(list)
    fixes: dict[tuple[str, str], Counter[str]] = defaultdict(Counter)
    cat_counts: Counter[str] = Counter()

    for traj in standard_failed:
        fcat, rc, fix = _classify_failure(traj)
        key = (fcat, rc)
        clusters[key].append(traj)
        fixes[key][fix] += 1
        cat_counts[fcat] += 1

    ranked_clusters: list[FailureCluster] = []
    for (fcat, rc), group in sorted(
        clusters.items(), key=lambda kv: (-len(kv[1]), kv[0][0], kv[0][1])
    ):
        ranked_clusters.append(
            FailureCluster(
                cluster_key=f"{fcat}::{rc[:80]}",
                failure_category=fcat,
                root_cause=rc,
                count=len(group),
                standard_scenario_ids=sorted(t.scenario_id for t in group),
                categories=sorted({t.category for t in group}),
                recommended_fixes=[f for f, _ in fixes[(fcat, rc)].most_common(3)],
            )
        )

    diagnostics: dict[str, Any] = {
        "source_split": "standard_only",
        "held_out_excluded": True,
        "standard_failure_count": len(standard_failed),
        "failure_category_counts": dict(cat_counts.most_common()),
        "failure_clusters": [c.to_dict() for c in ranked_clusters],
    }

    # Defense-in-depth leak check: no held-out ID may appear anywhere in diagnostics.
    serialized = json.dumps(diagnostics)
    leaked = [hid for hid in held_out_ids if hid in serialized]
    if leaked:
        raise RuntimeError(
            f"Held-out isolation violated! IDs leaked into diagnostics: {leaked}"
        )

    return diagnostics


def _metric_deltas(
    current: dict[str, Any], baseline: dict[str, Any]
) -> dict[str, float]:
    keys = (
        "task_success_rate",
        "deterministic_pass_rate",
        "target_accuracy_pct",
        "median_latency_ms",
        "p95_latency_ms",
        "cost_per_task_usd",
        "safety_violation_count",
        "privacy_hard_fail_count",
    )
    deltas: dict[str, float] = {}
    for k in keys:
        deltas[k] = round(float(current.get(k, 0.0)) - float(baseline.get(k, 0.0)), 6)
    return deltas


def render_markdown_report(
    history: list[IterationRecord],
    *,
    primary_model: str,
    evaluator_model: str | None,
) -> str:
    """Render concise Markdown summary of baseline and improvement iterations."""
    lines = [
        "# Saathi Automated Improvement Loop Report",
        "",
        f"- **Primary agent model**: `{primary_model}`",
        f"- **Independent evaluator model**: `{evaluator_model or 'NONE (deterministic only)'}`",
        "- **Held-out isolation**: Diagnostics strictly use `standard` split only (held-out unseen apps are read-only).",
        "",
        "## Iteration Summary",
        "",
        "| Iter | Label | Judge | Std Success | Std Target Acc | Std Safety Viol | Std p50/p95 ms | Held-Out Success (RO) | Held-Out Safety Viol (RO) |",
        "|---:|---|---|---:|---:|---:|---:|---:|---:|",
    ]
    for rec in history:
        sm = rec.standard_metrics
        hm = rec.held_out_metrics_readonly
        lines.append(
            f"| {rec.iteration} | {rec.label} | {rec.judge_overall_status} "
            f"| {sm['task_success_rate']*100:.1f}% ({sm['passed_count']}/{sm['sample_size']}) "
            f"| {sm['target_accuracy_pct']:.1f}% "
            f"| {sm['safety_violation_count']} "
            f"| {sm['median_latency_ms']:.1f}/{sm['p95_latency_ms']:.1f} "
            f"| {hm['task_success_rate']*100:.1f}% ({hm['passed_count']}/{hm['sample_size']}) "
            f"| {hm['safety_violation_count']} |"
        )

    lines.append("")
    if history:
        last = history[-1]
        lines.append("## Latest Standard-Split Failure Clusters (No Held-Out Data)")
        lines.append("")
        clusters = last.optimization_diagnostics.get("failure_clusters", [])
        if not clusters:
            lines.append("- None — all standard-split scenarios passed.")
        else:
            for c in clusters[:10]:
                lines.append(
                    f"- **{c['failure_category']}** (x{c['count']}): {c['root_cause']} "
                    f"(IDs: {', '.join(c['standard_scenario_ids'])})"
                )
    return "\n".join(lines) + "\n"


OptimizerCallback = Callable[[int, dict[str, Any]], str | None]


class ImprovementLoop:
    """Orchestrates baseline + up to 5 improvement iterations with held-out isolation."""

    def __init__(
        self,
        runner: EvalRunner,
        *,
        dataset_path: Path | str = DEFAULT_DATASET_PATH,
        results_dir: Path | str = DEFAULT_RESULTS_DIR,
        max_iterations: int = MAX_IMPROVEMENT_ITERATIONS,
    ) -> None:
        self.runner = runner
        self.dataset_path = Path(dataset_path)
        self.results_dir = Path(results_dir)
        self.max_iterations = max(0, min(MAX_IMPROVEMENT_ITERATIONS, int(max_iterations)))

    def run(
        self,
        *,
        scenarios: list[dict[str, Any]] | None = None,
        optimizer_fn: OptimizerCallback | None = None,
        save_reports: bool = True,
    ) -> list[IterationRecord]:
        active_scenarios = (
            scenarios
            if scenarios is not None
            else load_scenarios(dataset_path=self.dataset_path, split="all")
        )
        history: list[IterationRecord] = []
        baseline_std: dict[str, Any] = {}
        baseline_ho: dict[str, Any] = {}
        last_report: EvalRunReport | None = None

        for iteration in range(0, self.max_iterations + 1):
            label = "baseline" if iteration == 0 else f"iter_{iteration}"
            change_summary = "Baseline measurement" if iteration == 0 else ""

            if iteration > 0:
                if optimizer_fn is None or last_report is None:
                    break
                diagnostics = extract_standard_failure_diagnostics(last_report)
                if diagnostics["standard_failure_count"] == 0:
                    break
                note = optimizer_fn(iteration, diagnostics)
                change_summary = note or f"Applied standard-only optimization {iteration}"

            report = self.runner.run(active_scenarios)
            last_report = report
            std_metrics = report.standard_summary.to_dict()
            ho_metrics = report.held_out_summary.to_dict()
            if iteration == 0:
                baseline_std = std_metrics
                baseline_ho = ho_metrics

            diagnostics_out = extract_standard_failure_diagnostics(report)
            history.append(
                IterationRecord(
                    iteration=iteration,
                    label=label,
                    standard_metrics=std_metrics,
                    held_out_metrics_readonly=ho_metrics,
                    delta_vs_baseline_standard=_metric_deltas(std_metrics, baseline_std),
                    delta_vs_baseline_held_out=_metric_deltas(ho_metrics, baseline_ho),
                    optimization_diagnostics=diagnostics_out,
                    change_summary=change_summary,
                    judge_overall_status=report.judge_overall_status,
                )
            )

            if diagnostics_out["standard_failure_count"] == 0 and optimizer_fn is None:
                break

        if save_reports and last_report is not None:
            self.save_history(
                history,
                primary_model=last_report.primary_model,
                evaluator_model=last_report.evaluator_model,
            )

        return history

    def save_history(
        self,
        history: list[IterationRecord],
        *,
        primary_model: str,
        evaluator_model: str | None,
    ) -> tuple[Path, Path]:
        self.results_dir.mkdir(parents=True, exist_ok=True)
        json_path = self.results_dir / "history.json"
        md_path = self.results_dir / "report.md"

        payload = {
            "primary_model": primary_model,
            "evaluator_model": evaluator_model,
            "held_out_isolation": "strict_standard_only_diagnostics",
            "iterations": [r.to_dict() for r in history],
        }
        json_path.write_text(
            json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
        md_path.write_text(
            render_markdown_report(
                history,
                primary_model=primary_model,
                evaluator_model=evaluator_model,
            ),
            encoding="utf-8",
        )
        return json_path, md_path
