"""Session-scoped TaskMemory for multi-step, app-agnostic guidance."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from typing import Any

from app.agent.models import AgentStepResponse
from app.protocol import ScreenObservationMessage


MAX_OBSERVATION_SUMMARIES = 8


@dataclass(frozen=True)
class FailedAttempt:
    element_id: str | None
    reason: str
    screen_version: int
    action: str | None = None
    screen_hash: str | None = None


@dataclass(frozen=True)
class CompletedStepRecord:
    step_index: int
    screen_version: int
    action: str
    target_element_id: str | None
    summary: str
    routing_level: int


@dataclass
class TaskMemory:
    """Bounded, zero-PII session memory supporting replanning without re-asking."""

    original_intent: str | None = None
    locale: str = "en-IN"
    goal_rev: int = 0
    guidance_rev: int = 0
    current_subgoal: str | None = None
    completed_steps: list[CompletedStepRecord] = field(default_factory=list)
    observation_summaries: deque[str] = field(
        default_factory=lambda: deque(maxlen=MAX_OBSERVATION_SUMMARIES)
    )
    failed_attempts: list[FailedAttempt] = field(default_factory=list)
    user_corrections: list[str] = field(default_factory=list)
    preferences: dict[str, str] = field(default_factory=dict)
    routing_levels_used: list[int] = field(default_factory=list)
    total_cost_usd: float = 0.0
    last_screen_hash: str | None = None
    last_observation: ScreenObservationMessage | None = None
    last_step: AgentStepResponse | None = None
    last_target_element_id: str | None = None
    last_expected_next_state: str | None = None
    last_recommended_action: str | None = None
    visited_screen_hashes: dict[str, int] = field(default_factory=dict)
    replan_count: int = 0
    consecutive_no_progress: int = 0
    recent_action_keys: deque[tuple[str, str | None, str | None]] = field(
        default_factory=lambda: deque(maxlen=16)
    )
    verified_evidence: list[str] = field(default_factory=list)
    completed: bool = False

    def set_intent(
        self,
        intent_text: str,
        *,
        locale: str | None = None,
        goal_rev: int | None = None,
    ) -> int:
        cleaned = intent_text.strip()
        intent_changed = cleaned != (self.original_intent or "")
        self.original_intent = cleaned
        if locale is not None:
            self.locale = locale
        if goal_rev is not None and goal_rev > self.goal_rev:
            self.goal_rev = goal_rev
        elif intent_changed:
            self.goal_rev += 1

        if intent_changed:
            self.current_subgoal = cleaned
            self.failed_attempts.clear()
            self.visited_screen_hashes.clear()
            self.recent_action_keys.clear()
            self.consecutive_no_progress = 0
            self.completed = False
            self.verified_evidence.clear()
            self.last_target_element_id = None
            self.last_recommended_action = None
            self.last_expected_next_state = None
        return self.goal_rev

    def next_guidance_rev(self) -> int:
        self.guidance_rev += 1
        return self.guidance_rev

    def record_observation(
        self,
        obs: ScreenObservationMessage,
        *,
        screen_hash: str,
        summary: str,
        is_duplicate: bool,
    ) -> None:
        self.last_observation = obs
        self.last_screen_hash = screen_hash
        if not is_duplicate:
            self.observation_summaries.append(summary[:320])
            self.visited_screen_hashes[screen_hash] = (
                self.visited_screen_hashes.get(screen_hash, 0) + 1
            )
            self.consecutive_no_progress = 0
        else:
            self.consecutive_no_progress += 1

    def record_step(
        self,
        step: AgentStepResponse,
        *,
        routing_level: int,
        cost_usd: float,
        screen_version: int,
        verified_complete: bool = False,
    ) -> None:
        self.routing_levels_used.append(int(routing_level))
        self.total_cost_usd = round(self.total_cost_usd + max(0.0, cost_usd), 8)
        self.last_step = step
        self.last_target_element_id = step.target_element_id
        self.last_recommended_action = step.recommended_action
        self.last_expected_next_state = step.expected_next_state
        self.current_subgoal = step.current_goal
        if step.recommended_action not in ("complete", "pause_privacy"):
            self.recent_action_keys.append(
                (step.recommended_action, step.target_element_id, self.last_screen_hash)
            )
        self.completed_steps.append(
            CompletedStepRecord(
                step_index=len(self.completed_steps) + 1,
                screen_version=screen_version,
                action=step.recommended_action,
                target_element_id=step.target_element_id,
                summary=step.spoken_instruction[:160],
                routing_level=int(routing_level),
            )
        )
        if len(self.completed_steps) > 50:
            self.completed_steps = self.completed_steps[-50:]
        if verified_complete:
            self.completed = True
            self.verified_evidence = list(step.supporting_evidence)[:20]

    def record_failed_attempt(
        self,
        *,
        element_id: str | None,
        reason: str,
        screen_version: int,
        action: str | None = None,
        screen_hash: str | None = None,
    ) -> None:
        self.failed_attempts.append(
            FailedAttempt(
                element_id=element_id,
                reason=reason[:160],
                screen_version=screen_version,
                action=action,
                screen_hash=screen_hash or self.last_screen_hash,
            )
        )
        if len(self.failed_attempts) > 30:
            self.failed_attempts = self.failed_attempts[-30:]

    def record_user_correction(self, correction: str) -> None:
        cleaned = correction.strip()[:240]
        if not cleaned:
            return
        self.user_corrections.append(cleaned)
        if len(self.user_corrections) > 15:
            self.user_corrections = self.user_corrections[-15:]
        self.replan_count += 1
        self.completed = False
        self.consecutive_no_progress = 0

    def record_preference(self, key: str, value: str) -> None:
        clean_key = key.strip()[:48]
        clean_val = value.strip()[:120]
        if clean_key and clean_val:
            self.preferences[clean_key] = clean_val

    def mark_replan(self, reason: str) -> None:
        self.replan_count += 1
        self.observation_summaries.append(f"replan:{reason[:120]}")

    def failed_element_ids(self, *, screen_hash: str | None = None) -> set[str]:
        out: set[str] = set()
        for fa in self.failed_attempts:
            if fa.element_id is None:
                continue
            if screen_hash is None or fa.screen_hash in (None, screen_hash):
                out.add(fa.element_id)
        return out

    def total_failures(self) -> int:
        return len(self.failed_attempts)

    def has_loop(self, screen_hash: str) -> bool:
        return self.visited_screen_hashes.get(screen_hash, 0) >= 3

    def has_repeated_action(
        self, action: str | None, target_id: str | None, screen_hash: str | None
    ) -> bool:
        if not action or action in ("complete", "pause_privacy", "clarify"):
            return False
        key = (action, target_id, screen_hash)
        return sum(1 for item in self.recent_action_keys if item == key) >= 1

    def repeated_back_count(self) -> int:
        return sum(1 for s in self.completed_steps[-4:] if s.action == "navigate_back")

    def to_compact_context(self) -> dict[str, Any]:
        """Return compact session state for cloud routing without leaking PII."""
        return {
            "original_intent": self.original_intent,
            "current_subgoal": self.current_subgoal,
            "locale": self.locale,
            "preferences": dict(self.preferences),
            "user_corrections": list(self.user_corrections[-5:]),
            "completed_steps": [
                {
                    "i": s.step_index,
                    "action": s.action,
                    "target": s.target_element_id,
                    "level": s.routing_level,
                }
                for s in self.completed_steps[-6:]
            ],
            "recent_observations": list(self.observation_summaries),
            "failed_attempts": [
                {
                    "element_id": fa.element_id,
                    "reason": fa.reason,
                    "action": fa.action,
                }
                for fa in self.failed_attempts[-5:]
            ],
            "replan_count": self.replan_count,
            "routing_levels_used": list(self.routing_levels_used[-12:]),
            "total_cost_usd": self.total_cost_usd,
        }

    def reset(self) -> None:
        self.original_intent = None
        self.goal_rev = 0
        self.guidance_rev = 0
        self.current_subgoal = None
        self.completed_steps.clear()
        self.observation_summaries.clear()
        self.failed_attempts.clear()
        self.user_corrections.clear()
        self.preferences.clear()
        self.routing_levels_used.clear()
        self.total_cost_usd = 0.0
        self.last_screen_hash = None
        self.last_observation = None
        self.last_step = None
        self.last_target_element_id = None
        self.last_expected_next_state = None
        self.last_recommended_action = None
        self.visited_screen_hashes.clear()
        self.recent_action_keys.clear()
        self.replan_count = 0
        self.consecutive_no_progress = 0
        self.verified_evidence.clear()
        self.completed = False
