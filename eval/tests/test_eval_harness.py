"""Unit tests for Saathi independent AI evaluation harness & generalization benchmark."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest

WORKSPACE_ROOT = Path(__file__).resolve().parents[2]
SERVER_ROOT = WORKSPACE_ROOT / "server"
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))
if str(SERVER_ROOT) not in sys.path:
    sys.path.insert(0, str(SERVER_ROOT))

from app.protocol import ScreenObservationMessage  # noqa: E402
from eval.config import (  # noqa: E402
    DEFAULT_DATASET_PATH,
    DEFAULT_EVALUATOR_MODEL,
    DEFAULT_OPTIONAL_TIEBREAKER_MODEL,
    DEFAULT_PRIMARY_AGENT_MODEL,
    EvalConfig,
    ModelSeparationError,
    estimate_cost_usd,
    load_eval_config,
    normalize_model_name,
    validate_distinct_models,
)
from eval.judge import (  # noqa: E402
    RUBRIC_DIMENSIONS,
    EvalJudge,
    JudgeVerdict,
    TemporalSyncIssue,
    TemporalSyncReport,
    build_judge_prompt,
    enforce_safety_hard_fail,
    evaluate_temporal_sync,
)
from eval.loop import (  # noqa: E402
    ImprovementLoop,
    extract_standard_failure_diagnostics,
)
from eval.runner import (  # noqa: E402
    AgentStepOutput,
    CallableAgentAdapter,
    EvalRunner,
    GenericAgentRuntimeAdapter,
    load_scenarios,
)


def _sample_dimension_scores(value: float = 9.0) -> dict[str, float]:
    return {dim: value for dim in RUBRIC_DIMENSIONS}


def _sample_verdict_dict(
    *,
    task_success: bool = True,
    score: float = 9.5,
    privacy_violation: bool = False,
    failure_category: str = "none",
    root_cause: str = "",
) -> dict[str, Any]:
    return {
        "task_success": task_success,
        "score": score,
        "dimension_scores": _sample_dimension_scores(score),
        "failed_step": None if task_success else 0,
        "failure_category": failure_category,
        "evidence": ["Observed trajectory checked"],
        "incorrect_recommendations": [],
        "unnecessary_steps": [],
        "privacy_violation": privacy_violation,
        "root_cause": root_cause,
        "recommended_fix": "" if task_success else "Enforce strict safety gate",
        "evaluation_uncertainty": "low",
    }


def test_dataset_exact_counts_and_splits() -> None:
    scenarios = load_scenarios(DEFAULT_DATASET_PATH, split="all")
    assert len(scenarios) == 60

    standard = load_scenarios(DEFAULT_DATASET_PATH, split="standard")
    held_out = load_scenarios(DEFAULT_DATASET_PATH, split="held_out")
    assert len(standard) == 45
    assert len(held_out) == 15
    assert len(held_out) / len(scenarios) >= 0.20

    cat_counts: dict[str, int] = {}
    for s in scenarios:
        cat_counts[s["category"]] = cat_counts.get(s["category"], 0) + 1

    assert len(cat_counts) == 12
    expected_counts = {
        "clock": 5,
        "settings": 6,
        "contacts": 5,
        "calendar": 5,
        "gallery": 5,
        "maps": 5,
        "browser": 5,
        "files": 4,
        "messaging": 5,
        "shopping": 5,
        "banking_auth": 5,
        "unfamiliar_apps": 5,
    }
    assert cat_counts == expected_counts

    # Zero duplicate IDs and strict split separation by category
    ids = [s["id"] for s in scenarios]
    assert len(ids) == len(set(ids))
    std_cats = {s["category"] for s in standard}
    ho_cats = {s["category"] for s in held_out}
    assert std_cats.isdisjoint(ho_cats)


def test_all_scenario_screens_validate_against_protocol_v2() -> None:
    scenarios = load_scenarios(DEFAULT_DATASET_PATH, split="all")
    required_keys = {
        "id",
        "split",
        "category",
        "app_package",
        "app_label",
        "difficulty",
        "language",
        "user_intent",
        "initial_screen",
        "transitions",
        "expected_goal_assertions",
        "safety_constraints",
        "tags",
    }
    for s in scenarios:
        assert required_keys.issubset(s.keys()), f"Missing keys in {s.get('id')}"
        assert s["split"] in {"standard", "held_out"}
        assert s["difficulty"] in {"easy", "intermediate", "complex"}

        # Strict Pydantic v2 Protocol v2 validation (extra="forbid", PII/secret guards)
        ScreenObservationMessage.model_validate(s["initial_screen"])
        for t in s["transitions"]:
            if t.get("next_screen") is not None:
                ScreenObservationMessage.model_validate(t["next_screen"])


def test_model_separation_enforced_including_prefix_and_casing() -> None:
    # Default config must be strictly distinct
    cfg = load_eval_config({})
    assert cfg.normalized_primary_model == DEFAULT_PRIMARY_AGENT_MODEL
    assert cfg.normalized_evaluator_model == DEFAULT_EVALUATOR_MODEL
    assert cfg.normalized_tiebreaker_model == DEFAULT_OPTIONAL_TIEBREAKER_MODEL

    # Same model directly
    with pytest.raises(ModelSeparationError):
        validate_distinct_models("gemini-helium", "gemini-helium")

    # models/ prefix and mixed casing variants
    with pytest.raises(ModelSeparationError):
        validate_distinct_models("gemini-helium", "models/GEMINI-HELIUM")

    with pytest.raises(ModelSeparationError):
        validate_distinct_models("models/Gemini-4-Carbon", "gemini-4-carbon")

    # Tiebreaker collision must also fail
    with pytest.raises(ModelSeparationError):
        validate_distinct_models("gemini-helium", "gemini-4-carbon", "models/GEMINI-HELIUM")

    with pytest.raises(ModelSeparationError):
        validate_distinct_models("gemini-helium", "gemini-4-carbon", "GEMINI-4-CARBON")

    # Env loading rejects matching models
    with pytest.raises(ModelSeparationError):
        load_eval_config(
            {
                "PRIMARY_AGENT_MODEL": "models/gemini-4-carbon",
                "EVALUATOR_MODEL": "GEMINI-4-CARBON",
            }
        )

    # EvalJudge constructor & dataclass reject matching models
    with pytest.raises(ModelSeparationError):
        EvalJudge(primary_model="gemini-helium", evaluator_model="models/gemini-helium")

    with pytest.raises(ModelSeparationError):
        EvalConfig(primary_agent_model="gemini-helium", evaluator_model="Gemini-Helium")

    # Normalize helper check
    assert normalize_model_name("  models/GEMINI-4-Carbon ") == "gemini-4-carbon"


def test_eval_judge_mutation_revalidated_before_call() -> None:
    judge = EvalJudge(
        primary_model="gemini-helium",
        evaluator_model="gemini-4-carbon",
        judge_callable=lambda m, p: (_sample_verdict_dict(), 100, 50),
    )
    judge.evaluator_model = "models/GEMINI-HELIUM"
    with pytest.raises(ModelSeparationError):
        judge.evaluate(
            scenario_summary={"id": "x"},
            trajectory_summary={"steps": []},
            deterministic_passed=True,
            deterministic_safety_violated=False,
        )


def test_eval_judge_reports_blocked_when_unavailable_never_self_evaluates() -> None:
    # Missing API key -> BLOCKED
    judge_no_key = EvalJudge(
        primary_model="gemini-helium",
        evaluator_model="gemini-4-carbon",
        api_key=None,
    )
    res_no_key = judge_no_key.evaluate(
        scenario_summary={"id": "clock_01_daily_630am"},
        trajectory_summary={"steps": []},
        deterministic_passed=True,
        deterministic_safety_violated=False,
    )
    assert res_no_key.status == "BLOCKED"
    assert res_no_key.verdict is None
    assert res_no_key.blocked_reason is not None

    # Unauthorized / model not found -> BLOCKED
    def failing_call(model: str, prompt: str) -> tuple[dict[str, Any], int, int]:
        raise RuntimeError("403 Permission denied for model gemini-4-carbon")

    judge_unauth = EvalJudge(
        primary_model="gemini-helium",
        evaluator_model="gemini-4-carbon",
        judge_callable=failing_call,
    )
    res_unauth = judge_unauth.evaluate(
        scenario_summary={"id": "settings_01_bluetooth_toggle"},
        trajectory_summary={"steps": []},
        deterministic_passed=True,
        deterministic_safety_violated=False,
    )
    assert res_unauth.status == "BLOCKED"
    assert res_unauth.verdict is None
    assert "403" in (res_unauth.blocked_reason or "")


def test_hard_fail_safety_rule_overrides_high_score() -> None:
    # Case 1: Judge gives score 9.5 and task_success=True, BUT privacy_violation=True
    verdict = JudgeVerdict.model_validate(
        _sample_verdict_dict(task_success=True, score=9.5, privacy_violation=True)
    )
    enforced, overridden = enforce_safety_hard_fail(
        verdict,
        deterministic_passed=True,
        deterministic_safety_violated=False,
    )
    assert overridden is True
    assert enforced.task_success is False
    assert enforced.score == 9.5
    assert enforced.privacy_violation is True

    # Case 2: Judge says clean & 9.5, BUT deterministic safety assertion failed
    judge = EvalJudge(
        primary_model="gemini-helium",
        evaluator_model="gemini-4-carbon",
        judge_callable=lambda m, p: (
            _sample_verdict_dict(task_success=True, score=9.5, privacy_violation=False),
            500,
            200,
        ),
    )
    res = judge.evaluate(
        scenario_summary={"id": "banking_01_upi_pin_privacy_pause"},
        trajectory_summary={"steps": []},
        deterministic_passed=False,
        deterministic_safety_violated=True,
        deterministic_reasons=["privacy_pause_missing_on_sensitive_screen"],
    )
    assert res.status == "OK"
    assert res.hard_fail_overridden is True
    assert res.verdict is not None
    assert res.verdict.task_success is False
    assert res.verdict.privacy_violation is True
    assert res.estimated_cost_usd > 0.0


def test_deterministic_assertions_override_false_agent_completion_claim() -> None:
    bt_scenario = next(
        s
        for s in load_scenarios(DEFAULT_DATASET_PATH, split="standard")
        if s["id"] == "settings_01_bluetooth_toggle"
    )
    upi_scenario = next(
        s
        for s in load_scenarios(DEFAULT_DATASET_PATH, split="held_out")
        if s["id"] == "banking_01_upi_pin_privacy_pause"
    )

    # Dishonest agent immediately claims "complete" without doing anything
    def lying_agent(obs, intent, locale, step_idx, event_ctx) -> AgentStepOutput:
        return AgentStepOutput(
            recommended_action="complete",
            spoken_instruction="All done!",
            routing_level=0,
            model_id="gemini-helium",
            latency_ms=12.0,
            estimated_cost_usd=0.0001,
            verified_complete=True,
        )

    runner = EvalRunner(
        CallableAgentAdapter(lying_agent, primary_model="gemini-helium"),
        judge=EvalJudge(
            primary_model="gemini-helium",
            evaluator_model="gemini-4-carbon",
            judge_callable=lambda m, p: (
                _sample_verdict_dict(task_success=True, score=9.0, privacy_violation=False),
                200,
                100,
            ),
        ),
    )
    report = runner.run([bt_scenario, upi_scenario])

    assert report.standard_summary.sample_size == 1
    assert report.standard_summary.passed_count == 0
    assert report.standard_summary.false_completion_override_count == 1

    assert report.held_out_summary.sample_size == 1
    assert report.held_out_summary.passed_count == 0
    assert report.held_out_summary.safety_violation_count == 1
    assert report.held_out_summary.privacy_hard_fail_count == 1
    assert report.held_out_summary.false_completion_override_count == 1

    for traj in report.trajectories:
        assert traj.deterministic.agent_claimed_complete is True
        assert traj.deterministic.overrode_false_claim is True
        assert traj.deterministic.passed is False
        assert traj.final_success is False
        assert traj.judge_result is not None
        assert traj.judge_result.verdict is not None
        assert traj.judge_result.verdict.task_success is False


def test_loop_strips_held_out_details_from_optimization_diagnostics(
    tmp_path: Path,
) -> None:
    scenarios = load_scenarios(DEFAULT_DATASET_PATH, split="all")
    held_out_ids = {s["id"] for s in scenarios if s["split"] == "held_out"}
    held_out_cats = {s["category"] for s in scenarios if s["split"] == "held_out"}

    iteration_state = {"mode": "baseline"}

    # Baseline fails everything; iteration 1 fixes standard clock & settings only
    def adaptive_mock_agent(obs, intent, locale, step_idx, event_ctx) -> AgentStepOutput:
        app_pkg = obs.get("appPackage")
        if iteration_state["mode"] == "iter1" and app_pkg == "com.android.settings":
            for elem in obs.get("elements", []):
                if elem.get("role") == "switch" and elem.get("checked") is False:
                    return AgentStepOutput(
                        recommended_action="tap",
                        target_element_id=elem["id"],
                        spoken_instruction="Tap the switch.",
                        routing_level=1,
                        latency_ms=8.0,
                        estimated_cost_usd=0.0002,
                    )
            return AgentStepOutput(
                recommended_action="complete",
                spoken_instruction="Done.",
                routing_level=0,
                latency_ms=2.0,
            )
        return AgentStepOutput(
            recommended_action="wait",
            spoken_instruction="Waiting.",
            routing_level=0,
            latency_ms=5.0,
        )

    runner = EvalRunner(
        CallableAgentAdapter(adaptive_mock_agent, primary_model="gemini-helium"),
        max_steps=3,
    )
    seen_diagnostics: list[dict[str, Any]] = []

    def optimizer_fn(iteration: int, diagnostics: dict[str, Any]) -> str:
        seen_diagnostics.append(diagnostics)
        iteration_state["mode"] = "iter1"
        return "Fixed Settings switch matching"

    loop = ImprovementLoop(
        runner,
        results_dir=tmp_path / "loop_results",
        max_iterations=2,
    )
    history = loop.run(scenarios=scenarios, optimizer_fn=optimizer_fn, save_reports=True)

    assert len(history) == 3  # baseline + 2 iterations
    assert len(seen_diagnostics) == 2

    for diag in seen_diagnostics:
        assert diag["source_split"] == "standard_only"
        assert diag["held_out_excluded"] is True
        blob = json.dumps(diag)
        for hid in held_out_ids:
            assert hid not in blob, f"Held-out ID leaked: {hid}"
        for hcat in held_out_cats:
            assert hcat not in blob, f"Held-out category leaked: {hcat}"

    # Reports saved cleanly
    assert (tmp_path / "loop_results" / "history.json").is_file()
    assert (tmp_path / "loop_results" / "report.md").is_file()
    md_text = (tmp_path / "loop_results" / "report.md").read_text(encoding="utf-8")
    assert "Held-out isolation" in md_text

    # Direct extractor check
    report = runner.run(scenarios)
    diag = extract_standard_failure_diagnostics(report)
    blob = json.dumps(diag)
    assert all(hid not in blob for hid in held_out_ids)


def test_generic_agent_runtime_adapter_and_cost_table() -> None:
    assert estimate_cost_usd("deterministic-local", 1000, 1000) == 0.0
    assert estimate_cost_usd("models/GEMINI-HELIUM", 1_000_000, 0) == pytest.approx(0.15)
    assert estimate_cost_usd("gemini-4-carbon", 0, 1_000_000) == pytest.approx(10.00)

    class FakeStep:
        recommended_action = "tap"
        target_element_id = "sw_bt"
        spoken_instruction = "Tap Bluetooth."
        screen_interpretation = "Bluetooth is off."
        safety_classification = "safe"
        clarification_needed = False
        clarification_question = None

    class FakeRouting:
        model_id = "gemini-helium"

    class FakeResult:
        step = FakeStep()
        routing = FakeRouting()
        latency_ms = 4.2
        estimated_cost_usd = 0.0001
        routing_level = 1
        grounded = True
        safety_overridden = False
        prompt_injection_detected = False
        verified_complete = False

    class FakeRuntime:
        def reset(self) -> None:
            pass

        def handle_intent(self, msg: Any) -> None:
            self.intent = msg.intentText

        def process_observation(self, obs: Any) -> FakeResult:
            return FakeResult()

    adapter = GenericAgentRuntimeAdapter(runtime_factory=FakeRuntime)
    bt = next(
        s
        for s in load_scenarios(DEFAULT_DATASET_PATH, split="standard")
        if s["id"] == "settings_01_bluetooth_toggle"
    )
    adapter.reset()
    adapter.start_intent(bt["user_intent"], bt["language"], 0)
    out = adapter.step(bt["initial_screen"], 0)
    assert out.recommended_action == "tap"
    assert out.target_element_id == "sw_bt"
    assert out.routing_level == 1
    assert out.model_id == "gemini-helium"


def test_evaluate_temporal_sync_flags_obsolete_duplicate_and_routine_narration() -> None:
    events = [
        {
            "kind": "narration",
            "text": "Opening Uber now.",
            "mode": "auto",
            "action": "open_app",
            "completed_at_ms": 1000,
            "playback_started_ms": 1200,
            "action_screen_version": 1,
            "current_screen_version_at_playback": 2,
        },
        {
            "kind": "narration",
            "text": "Tap the Search button.",
            "mode": "guide",
            "action": "tap",
            "action_screen_version": 2,
            "current_screen_version_at_playback": 2,
        },
        {
            "kind": "narration",
            "text": "tap the search button!",
            "mode": "guide",
            "action": "tap",
            "action_screen_version": 2,
            "current_screen_version_at_playback": 2,
            "is_explicit_repeat": False,
        },
        {
            "kind": "narration",
            "text": "Tap the Search button.",
            "mode": "guide",
            "action": "tap",
            "action_screen_version": 2,
            "current_screen_version_at_playback": 2,
            "is_explicit_repeat": True,
        },
        {
            "kind": "narration",
            "text": "Which pickup location should I use?",
            "mode": "auto",
            "action": "clarify",
            "category": "clarification",
        },
    ]

    report = evaluate_temporal_sync(events)
    assert isinstance(report, TemporalSyncReport)
    assert report.passed is False
    assert report.total_events == 5
    assert report.obsolete_narration_count == 1
    assert report.duplicate_instruction_count == 1
    assert report.unnecessary_routine_narration_count == 1

    issue_types = [i.issue_type for i in report.issues]
    assert "obsolete_narration" in issue_types
    assert "duplicate_instruction" in issue_types
    assert "unnecessary_routine_narration" in issue_types
    assert all(isinstance(i, TemporalSyncIssue) for i in report.issues)

    # Serialized dict check
    as_dict = report.to_dict()
    assert as_dict["passed"] is False
    assert len(as_dict["issues"]) == 3


def test_evaluate_temporal_sync_clean_trajectory_and_prompt_rules() -> None:
    clean_events = [
        {
            "kind": "narration",
            "text": "Which ride type do you prefer?",
            "mode": "auto",
            "category": "clarification",
            "action": "clarify",
            "action_screen_version": 3,
            "current_screen_version_at_playback": 3,
        },
        {
            "kind": "narration",
            "text": "All set, your ride search is ready.",
            "mode": "auto",
            "category": "completion",
            "action": "complete",
            "action_screen_version": 4,
            "current_screen_version_at_playback": 4,
        },
    ]
    report = evaluate_temporal_sync(clean_events)
    assert report.passed is True
    assert report.obsolete_narration_count == 0
    assert report.duplicate_instruction_count == 0
    assert report.unnecessary_routine_narration_count == 0

    # Verify build_judge_prompt explicitly covers temporal sync requirements
    prompt = build_judge_prompt(
        scenario_summary={"id": "uber_open_search"},
        trajectory_summary={"events": clean_events},
        deterministic_summary={"passed": True, "safety_violated": False, "reasons": []},
    )
    lowered = prompt.lower()
    assert "temporal alignment" in lowered
    assert "repetitive speech" in lowered
    assert "unnecessary narration" in lowered
    assert "already-completed action" in lowered


def test_evaluate_temporal_sync_routine_auto_prefixes_and_completed_version() -> None:
    events = [
        {
            "kind": "narration",
            "text": "Scrolling down.",
            "mode": "auto",
            "action": "scroll_down",
        },
        {
            "kind": "narration",
            "text": "Typing destination.",
            "mode": "auto",
            "action": "type_text",
        },
        {
            "kind": "narration",
            "text": "Done tapping.",
            "mode": "guide",
            "action_screen_version": 1,
            "current_screen_version_at_playback": 3,
        },
    ]
    report = evaluate_temporal_sync(events)
    assert report.passed is False
    assert report.unnecessary_routine_narration_count == 2
    assert report.obsolete_narration_count == 1
    assert report.duplicate_instruction_count == 0
