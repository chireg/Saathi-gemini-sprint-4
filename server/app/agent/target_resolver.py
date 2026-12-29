"""Shared target resolution engine for both Guide Me highlights and Auto actions.

Ensures visual highlights and executed gestures always bind to the exact same
verified, visible, enabled, non-redacted, unambiguous UI element on the exact
current screen version, with fail-closed policy enforcement.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.protocol import ScreenObservationMessage


@dataclass(frozen=True)
class ResolvedTarget:
    element_id: str
    role: str
    label: str
    bounds_norm: tuple[float, float, float, float] | None
    screen_version: int
    element: Any


@dataclass(frozen=True)
class TargetResolutionResult:
    ok: bool
    reason: str | None = None
    target: ResolvedTarget | None = None
    policy_error: Exception | None = None


def is_ambiguous_target(obs: ScreenObservationMessage, target_el: Any) -> bool:
    """Return True if >1 visible enabled element shares exact label + role."""
    target_label = (
        (target_el.text or target_el.contentDescription or "").strip().lower()
    )
    if not target_label:
        return False
    matches = 0
    for el in obs.elements:
        if not el.visible or not el.enabled:
            continue
        el_label = (el.text or el.contentDescription or "").strip().lower()
        if el.role == target_el.role and el_label == target_label:
            matches += 1
            if matches > 1:
                return True
    return False


class SharedTargetResolver:
    """Authoritative single target-resolution engine shared by Guide Me and Auto Mode."""

    @staticmethod
    def resolve(
        obs: ScreenObservationMessage | None,
        element_id: str | None,
        *,
        screen_version: int,
        intent_text: str | None = None,
        check_ambiguity: bool = True,
        check_caution: bool = True,
        check_navigation_block: bool = False,
    ) -> TargetResolutionResult:
        if obs is None:
            return TargetResolutionResult(ok=False, reason="no_observation")
        if obs.screenVersion != screen_version:
            return TargetResolutionResult(ok=False, reason="stale_screen_version")
        if not element_id:
            return TargetResolutionResult(ok=False, reason="missing_target_element")

        target_el = next((el for el in obs.elements if el.id == element_id), None)
        if target_el is None:
            return TargetResolutionResult(ok=False, reason="element_not_found")
        if not target_el.visible:
            return TargetResolutionResult(ok=False, reason="element_not_visible")
        if not target_el.enabled:
            return TargetResolutionResult(ok=False, reason="element_disabled")
        if target_el.sensitiveRedacted:
            return TargetResolutionResult(ok=False, reason="privacy_blocked")
        if check_ambiguity and is_ambiguous_target(obs, target_el):
            return TargetResolutionResult(ok=False, reason="ambiguous_target")

        if check_caution or check_navigation_block:
            try:
                from app.agent.grounding import (
                    is_caution_element,
                    should_block_start_navigation,
                )

                if check_caution and is_caution_element(target_el):
                    return TargetResolutionResult(
                        ok=False, reason="caution_confirmation_required"
                    )
                if check_navigation_block and should_block_start_navigation(
                    target_el, intent_text
                ):
                    return TargetResolutionResult(
                        ok=False, reason="caution_confirmation_required"
                    )
            except Exception as exc:
                return TargetResolutionResult(
                    ok=False, reason="policy_check_error", policy_error=exc
                )

        raw_bounds = target_el.boundsNorm
        bounds_tuple: tuple[float, float, float, float] | None = None
        if raw_bounds is not None and len(raw_bounds) == 4:
            bounds_tuple = (
                float(raw_bounds[0]),
                float(raw_bounds[1]),
                float(raw_bounds[2]),
                float(raw_bounds[3]),
            )
        label = (
            (target_el.text or target_el.contentDescription or target_el.id).strip()[:64]
        )
        return TargetResolutionResult(
            ok=True,
            target=ResolvedTarget(
                element_id=target_el.id,
                role=str(target_el.role or "other"),
                label=label,
                bounds_norm=bounds_tuple,
                screen_version=obs.screenVersion,
                element=target_el,
            ),
        )
