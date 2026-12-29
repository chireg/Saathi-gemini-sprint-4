"""Generic, app-agnostic Saathi agent runtime.

Orchestrates:
  Intent -> Observe -> Sanitize -> Diff -> PrivacyCheck -> Route(L0..L3)
         -> Ground/Safety -> VerifyOutcome -> Replan -> Complete

Contains ZERO hardcoded Clock navigation sequences.
"""

from __future__ import annotations

import time
from typing import Literal

from app.agent.grounding import (
    build_privacy_pause_step,
    detect_sensitive_screen,
    ground_and_validate_step,
    sanitize_observation,
)
from app.agent.memory import TaskMemory
from app.agent.models import (
    AgentSafetyClassification,
    AgentStepResponse,
    RoutingDecision,
    RoutingLevel,
    StepResult,
)
from app.agent.router import AdaptiveRouter, DEFAULT_L0_MODEL
from app.agent.screen_diff import compute_screen_diff
from app.protocol import (
    AgentGuidanceMessage,
    SafetyClassification,
    ScreenObservationMessage,
    TaskCompletedMessage,
    TaskIntentMessage,
)


_SAFETY_TO_WIRE: dict[AgentSafetyClassification, SafetyClassification] = {
    "safe": "safe",
    "caution_confirm": "caution",
    "blocked_sensitive": "privacy_blocked",
}

_ACTION_DESCRIPTIONS: dict[str, str] = {
    "tap": "Tap the highlighted control",
    "scroll_down": "Scroll down to reveal more options",
    "scroll_up": "Scroll up to view previous options",
    "navigate_back": "Go back to the previous screen",
    "type_locally": "Type directly in the highlighted field",
    "wait": "Wait for the screen to finish loading",
    "clarify": "Ask the user a brief clarifying question",
    "pause_privacy": "Pause guidance for privacy",
    "complete": "Task verified complete",
}


class GenericAgentRuntime:
    """App-agnostic runtime driving single-step grounded guidance across any app."""

    def __init__(
        self,
        *,
        router: AdaptiveRouter | None = None,
        memory: TaskMemory | None = None,
    ) -> None:
        self.router = router or AdaptiveRouter()
        self.memory = memory or TaskMemory()
        self._last_result: StepResult | None = None
        self._last_result_goal_rev: int = -1

    def handle_intent(
        self,
        intent: str | TaskIntentMessage,
        *,
        locale: str | None = None,
        goal_rev: int | None = None,
    ) -> int:
        """Register or update the user's current task intent."""
        if isinstance(intent, TaskIntentMessage):
            return self.memory.set_intent(
                intent.intentText,
                locale=intent.locale,
                goal_rev=intent.goalRev,
            )
        return self.memory.set_intent(
            intent,
            locale=locale,
            goal_rev=goal_rev,
        )

    def handle_user_correction(self, correction_text: str) -> None:
        """Record a user correction or preference update and trigger replanning."""
        cleaned = correction_text.strip()
        if not cleaned:
            return
        self.memory.record_user_correction(cleaned)
        lowered = cleaned.lower()
        if "no " in lowered or "not " in lowered or "instead" in lowered:
            if self.memory.last_target_element_id:
                self.memory.record_failed_attempt(
                    element_id=self.memory.last_target_element_id,
                    reason="user_correction_rejected_target",
                    screen_version=(
                        self.memory.last_observation.screenVersion
                        if self.memory.last_observation
                        else 0
                    ),
                    action=self.memory.last_recommended_action,
                    screen_hash=self.memory.last_screen_hash,
                )
        self._last_result_goal_rev = -1

    def process_observation(
        self,
        obs: ScreenObservationMessage,
        *,
        intent_text: str | None = None,
        force_refresh: bool = False,
    ) -> StepResult:
        """Execute one full Observe->Diff->Privacy->Route->Ground->Verify cycle."""
        t0 = time.perf_counter()

        if intent_text is not None:
            self.memory.set_intent(intent_text)

        active_intent = self.memory.original_intent or ""

        # 1. Sanitize untrusted UI text to neutralize embedded prompt injections.
        sanitized_obs, flagged_injection_ids = sanitize_observation(obs)
        injection_detected = bool(flagged_injection_ids)

        # 2. Semantic screen diff (ignores volatile clock/timer/battery text).
        diff = compute_screen_diff(
            self.memory.last_observation,
            sanitized_obs,
            previous_hash=self.memory.last_screen_hash,
        )

        # 3. Check if the user tapped something unexpected (triggers replan).
        replan_triggered = False
        if (
            self.memory.last_observation is not None
            and self.memory.last_target_element_id is not None
            and not diff.is_duplicate
            and self.memory.last_recommended_action == "tap"
        ):
            # If the exact expected element vanished or changed app unexpectedly, note transition.
            if self.memory.last_observation.appPackage != sanitized_obs.appPackage:
                replan_triggered = True
                self.memory.mark_replan("app_changed_unexpectedly")

        # 4. Mandatory privacy gate before any routing or caching.
        is_sensitive, sens_reason = detect_sensitive_screen(
            sanitized_obs, intent_text=active_intent
        )
        if is_sensitive:
            self.memory.record_observation(
                sanitized_obs,
                screen_hash=diff.screen_hash,
                summary=diff.summary_text,
                is_duplicate=diff.is_duplicate,
            )
            guidance_rev = self.memory.next_guidance_rev()
            pause_step = build_privacy_pause_step(
                active_intent or "Protect your privacy",
                sens_reason or "sensitive_screen",
                locale=self.memory.locale,
            )
            decision = RoutingDecision(
                level=RoutingLevel.L0_LOCAL,
                reason=f"privacy_gate:{sens_reason or 'sensitive'}",
                estimated_cost_usd=0.0,
                model_id=DEFAULT_L0_MODEL,
            )
            self.memory.record_step(
                pause_step,
                routing_level=int(decision.level),
                cost_usd=0.0,
                screen_version=sanitized_obs.screenVersion,
                verified_complete=False,
            )
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            result = StepResult(
                step=pause_step,
                routing=decision,
                latency_ms=round(elapsed_ms, 3),
                estimated_cost_usd=0.0,
                routing_level=int(decision.level),
                grounded=True,
                grounding_error=sens_reason,
                safety_overridden=True,
                prompt_injection_detected=injection_detected,
                flagged_injection_ids=flagged_injection_ids,
                is_duplicate_screen=diff.is_duplicate,
                screen_hash=diff.screen_hash,
                screen_version=sanitized_obs.screenVersion,
                guidance_rev=guidance_rev,
                verified_complete=False,
                replan_triggered=replan_triggered,
                cache_hit=False,
            )
            self._last_result = result
            self._last_result_goal_rev = self.memory.goal_rev
            return result

        # 5. Skip redundant model call on duplicate screen only when intent is unchanged
        #    (and if a cloud backend is configured, do not stay stuck returning a stale tap loop).
        if (
            diff.is_duplicate
            and not force_refresh
            and not injection_detected
            and self._last_result is not None
            and self._last_result_goal_rev == self.memory.goal_rev
            and not replan_triggered
            and self.memory.last_step is not None
        ):
            should_escalate_stagnation = (
                self.router._has_cloud_backend()
                and self.router.routing_mode != "local_only"
                and self.router.network_quality != "offline"
                and self.memory.last_recommended_action not in ("complete", "pause_privacy")
            )
            if should_escalate_stagnation:
                self.memory.record_failed_attempt(
                    element_id=self.memory.last_target_element_id,
                    reason="no_screen_change_after_step",
                    screen_version=sanitized_obs.screenVersion,
                    action=self.memory.last_recommended_action,
                    screen_hash=diff.screen_hash,
                )
                replan_triggered = True
            else:
                self.memory.record_observation(
                    sanitized_obs,
                    screen_hash=diff.screen_hash,
                    summary=diff.summary_text,
                    is_duplicate=True,
                )
                elapsed_ms = (time.perf_counter() - t0) * 1000.0
                dup_result = self._last_result.model_copy(
                    update={
                        "latency_ms": round(elapsed_ms, 3),
                        "estimated_cost_usd": 0.0,
                        "is_duplicate_screen": True,
                        "screen_version": sanitized_obs.screenVersion,
                        "cache_hit": True,
                    }
                )
                return dup_result

        # 6. Record observation into bounded rolling memory.
        self.memory.record_observation(
            sanitized_obs,
            screen_hash=diff.screen_hash,
            summary=diff.summary_text,
            is_duplicate=diff.is_duplicate,
        )

        # 7. Handle empty intent gracefully without guessing.
        if not active_intent.strip():
            guidance_rev = self.memory.next_guidance_rev()
            ask_step = AgentStepResponse(
                current_goal="Understand user goal",
                screen_interpretation=f"Viewing {sanitized_obs.appLabel or sanitized_obs.appPackage}.",
                recommended_action="clarify",
                target_element_id=None,
                supporting_evidence=["no_active_intent"],
                expected_next_state="User states what they want to do.",
                verification_criteria="task_intent received",
                clarification_needed=True,
                clarification_question="How can I help you on this screen?",
                spoken_instruction="How can I help you on this screen?",
                safety_classification="safe",
            )
            decision = RoutingDecision(
                level=RoutingLevel.L0_LOCAL,
                reason="no_active_intent",
                estimated_cost_usd=0.0,
                model_id=DEFAULT_L0_MODEL,
            )
            self.memory.record_step(
                ask_step,
                routing_level=0,
                cost_usd=0.0,
                screen_version=sanitized_obs.screenVersion,
            )
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            result = StepResult(
                step=ask_step,
                routing=decision,
                latency_ms=round(elapsed_ms, 3),
                estimated_cost_usd=0.0,
                routing_level=0,
                grounded=True,
                prompt_injection_detected=injection_detected,
                flagged_injection_ids=flagged_injection_ids,
                is_duplicate_screen=diff.is_duplicate,
                screen_hash=diff.screen_hash,
                screen_version=sanitized_obs.screenVersion,
                guidance_rev=guidance_rev,
                replan_triggered=replan_triggered,
            )
            self._last_result = result
            return result

        # 8. Adaptive routing (Level 0..3).
        raw_step, decision, cache_hit = self.router.route_and_step(
            sanitized_obs,
            self.memory,
            screen_hash=diff.screen_hash,
            intent_text=active_intent,
            replan_triggered=replan_triggered,
        )

        # 9. Grounding & defense-in-depth safety validation.
        validated_step, is_grounded, grounding_error = ground_and_validate_step(
            raw_step,
            sanitized_obs,
            intent_text=active_intent,
        )
        safety_overridden = (
            validated_step.safety_classification != raw_step.safety_classification
            or (
                raw_step.recommended_action != validated_step.recommended_action
                and validated_step.recommended_action == "pause_privacy"
            )
        )

        # Record failed grounding attempts so subsequent turns can replan/escalate.
        if not is_grounded:
            self.memory.record_failed_attempt(
                element_id=raw_step.target_element_id,
                reason=grounding_error or "grounding_failed",
                screen_version=sanitized_obs.screenVersion,
                action=raw_step.recommended_action,
                screen_hash=diff.screen_hash,
            )

        # 10. Verified completion check (requires supporting evidence and safe state).
        verified_complete = (
            validated_step.recommended_action == "complete"
            and validated_step.safety_classification == "safe"
            and len(validated_step.supporting_evidence) > 0
        )

        guidance_rev = self.memory.next_guidance_rev()
        self.memory.record_step(
            validated_step,
            routing_level=int(decision.level),
            cost_usd=decision.estimated_cost_usd,
            screen_version=sanitized_obs.screenVersion,
            verified_complete=verified_complete,
        )

        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        result = StepResult(
            step=validated_step,
            routing=decision,
            latency_ms=round(elapsed_ms, 3),
            estimated_cost_usd=decision.estimated_cost_usd,
            routing_level=int(decision.level),
            grounded=is_grounded,
            grounding_error=grounding_error,
            safety_overridden=safety_overridden,
            prompt_injection_detected=injection_detected,
            flagged_injection_ids=flagged_injection_ids,
            is_duplicate_screen=diff.is_duplicate,
            screen_hash=diff.screen_hash,
            screen_version=sanitized_obs.screenVersion,
            guidance_rev=guidance_rev,
            verified_complete=verified_complete,
            replan_triggered=replan_triggered,
            cache_hit=cache_hit,
        )
        self._last_result = result
        self._last_result_goal_rev = self.memory.goal_rev
        return result

    def to_guidance_message(
        self,
        result: StepResult,
        *,
        playback_gen: int = 0,
        highlight_rendered: bool = False,
        cue_label: str | None = None,
    ) -> AgentGuidanceMessage:
        """Convert a StepResult into a strict Protocol v2 AgentGuidanceMessage."""
        step = result.step
        action_text = _ACTION_DESCRIPTIONS.get(
            step.recommended_action, step.recommended_action
        )
        wire_safety: SafetyClassification = _SAFETY_TO_WIRE[step.safety_classification]

        def _clamp(val: str, limit: int) -> str:
            cleaned = val.replace("\r", " ").replace("\n", " ").replace("\x00", "").strip()
            return (cleaned or "ok")[:limit]

        evidence = [_clamp(e, 200) for e in step.supporting_evidence[:20]]
        return AgentGuidanceMessage(
            currentGoal=_clamp(step.current_goal, 400),
            screenInterpretation=_clamp(step.screen_interpretation, 400),
            recommendedAction=_clamp(action_text, 400),
            targetElementId=(
                step.target_element_id
                if result.grounded and step.safety_classification != "blocked_sensitive"
                else None
            ),
            supportingEvidence=evidence,
            expectedNextState=_clamp(step.expected_next_state, 320),
            verificationCriteria=_clamp(step.verification_criteria, 320),
            clarificationNeeded=step.clarification_needed,
            clarificationQuestion=(
                _clamp(step.clarification_question, 320)
                if step.clarification_question
                else None
            ),
            spokenInstruction=_clamp(step.spoken_instruction, 400),
            safetyClassification=wire_safety,
            screenVersion=result.screen_version,
            guidanceRev=result.guidance_rev,
            routingLevel=result.routing_level,
            playbackGen=playback_gen,
            cueLabel=_clamp(cue_label, 64) if cue_label else None,
            highlightRendered=highlight_rendered,
        )

    def to_completed_message(
        self, result: StepResult | None = None
    ) -> TaskCompletedMessage | None:
        """Build a Protocol v2 TaskCompletedMessage only when verified complete."""
        target = result or self._last_result
        if target is None or not target.verified_complete:
            return None
        summary = target.step.spoken_instruction.replace("\n", " ").strip()[:400]
        evidence = [e.replace("\n", " ").strip()[:200] for e in target.step.supporting_evidence[:30]]
        return TaskCompletedMessage(
            summary=summary or "Task completed and verified.",
            verifiedEvidence=evidence,
            totalSteps=len(self.memory.completed_steps),
            routingLevelsUsed=list(self.memory.routing_levels_used[-100:]),
        )

    def clear_active_task(self) -> None:
        """Clear the active task intent and step history while preserving last observation and locale."""
        self.memory.original_intent = None
        self.memory.completed_steps.clear()
        self.memory.failed_attempts.clear()
        self.memory.last_step = None
        self.memory.last_target_element_id = None
        self.memory.last_recommended_action = None
        self.memory.consecutive_no_progress = 0
        self._last_result = None
        self._last_result_goal_rev = -1

    def reset(self) -> None:
        """Reset session memory and cached last step for a new task/session."""
        self.memory.reset()
        self.router.clear_cache()
        self._last_result = None
        self._last_result_goal_rev = -1
