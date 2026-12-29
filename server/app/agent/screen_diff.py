"""Semantic screen differencing and duplicate-frame suppression.

Ignores volatile status-bar clocks, ticking timers, and battery percentages
so redundant observations skip expensive model calls while keeping meaningful
UI changes (including actual alarm time rows and scroll updates) distinct.
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.protocol import ScreenObservationMessage, UiElement


_VOLATILE_ID_RE = re.compile(
    r"(status_bar|status[-_]?clock|battery|signal|wifi_icon|charging|"
    r"countdown|timer_tick|stopwatch|elapsed|live_time|system_clock|notification_icon)",
    re.IGNORECASE,
)
_PURE_BATTERY_RE = re.compile(
    r"^\s*(?:battery\s*)?\d{1,3}\s*%(?:\s*(?:battery|charged|charging|left|remaining))?\s*$",
    re.IGNORECASE,
)
_PURE_TIMER_TICK_RE = re.compile(r"^\s*\d{1,2}:\d{2}:\d{2}(?:\.\d+)?\s*$")
_LIVE_STATUS_TIME_RE = re.compile(
    r"^\s*(?:[01]?\d|2[0-3]):[0-5]\d(?:\s*[AP]\.?M\.?)?\s*$",
    re.IGNORECASE,
)


class ScreenDiff(BaseModel):
    """Compact semantic delta between consecutive screen observations."""

    model_config = ConfigDict(extra="forbid")

    is_duplicate: bool
    screen_hash: str
    added_ids: list[str] = Field(default_factory=list)
    removed_ids: list[str] = Field(default_factory=list)
    state_changed_ids: list[str] = Field(default_factory=list)
    summary_text: str


def _is_volatile_element(el: UiElement) -> bool:
    meta = f"{el.id} {el.resourceId or ''} {el.contentDescription or ''}"
    return bool(_VOLATILE_ID_RE.search(meta))


def _normalize_text_for_hash(el: UiElement, value: str | None) -> str | None:
    if value is None:
        return None
    stripped = value.strip()
    if not stripped:
        return None
    if _PURE_BATTERY_RE.fullmatch(stripped):
        return "<battery%>"
    if _PURE_TIMER_TICK_RE.fullmatch(stripped):
        return "<timer>"
    if _is_volatile_element(el):
        if _LIVE_STATUS_TIME_RE.fullmatch(stripped):
            return "<clock>"
        return "<volatile>"
    return re.sub(r"\s+", " ", stripped)


def _element_signature(el: UiElement) -> dict[str, Any]:
    return {
        "id": el.id,
        "role": el.role,
        "text": _normalize_text_for_hash(el, el.text),
        "desc": _normalize_text_for_hash(el, el.contentDescription),
        "resourceId": el.resourceId,
        "clickable": el.clickable,
        "scrollable": el.scrollable,
        "checkable": el.checkable,
        "checked": el.checked,
        "enabled": el.enabled,
        "selected": el.selected,
        "visible": el.visible,
        "sensitiveRedacted": el.sensitiveRedacted,
    }


def _element_state_tuple(el: UiElement) -> tuple[Any, ...]:
    return (
        el.role,
        _normalize_text_for_hash(el, el.text),
        _normalize_text_for_hash(el, el.contentDescription),
        el.checked,
        el.selected,
        el.enabled,
        el.visible,
        el.sensitiveRedacted,
    )


def compute_screen_hash(obs: ScreenObservationMessage) -> str:
    """Compute a deterministic semantic hash ignoring volatile metadata."""
    payload = {
        "appPackage": obs.appPackage,
        "activityName": obs.activityName,
        "screenTitle": obs.screenTitle,
        "orientation": obs.orientation,
        "sensitiveDetected": obs.sensitiveDetected,
        "visualSummary": obs.visualSummary,
        "elements": [_element_signature(el) for el in obs.elements],
    }
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


def build_compact_screen_summary(
    obs: ScreenObservationMessage, *, max_elements: int = 32
) -> str:
    """Produce a token-compact, sanitized summary of an observation."""
    app_name = obs.appLabel or obs.appPackage
    title = obs.screenTitle or obs.activityName or "screen"
    parts = [f"app={app_name}", f"title={title}", f"v={obs.screenVersion}"]
    if obs.sensitiveDetected:
        parts.append("SENSITIVE=true")
        return " | ".join(parts)

    visible_els = [el for el in obs.elements if el.visible]
    parts.append(f"elements={len(visible_els)}")

    snippets: list[str] = []
    for el in visible_els[:max_elements]:
        label = el.text or el.contentDescription or (
            el.resourceId.rsplit("/", 1)[-1] if el.resourceId else el.id
        )
        flags: list[str] = [el.role]
        if el.checked is True:
            flags.append("on")
        elif el.checked is False:
            flags.append("off")
        if el.selected is True:
            flags.append("sel")
        if not el.enabled:
            flags.append("dis")
        if el.scrollable:
            flags.append("scroll")
        if el.sensitiveRedacted:
            flags.append("redacted")
        snippets.append(f"{el.id}:'{label[:28]}'({','.join(flags)})")

    if snippets:
        parts.append("ui=[" + "; ".join(snippets) + "]")
    if len(visible_els) > max_elements:
        parts.append(f"+{len(visible_els) - max_elements}_more")
    if obs.visualSummary:
        parts.append(f"visual='{obs.visualSummary[:120]}'")
    return " | ".join(parts)


def compute_screen_diff(
    previous: ScreenObservationMessage | None,
    current: ScreenObservationMessage,
    *,
    previous_hash: str | None = None,
) -> ScreenDiff:
    """Compute semantic diff and duplicate flag between two observations."""
    screen_hash = compute_screen_hash(current)
    prev_hash = previous_hash or (
        compute_screen_hash(previous) if previous is not None else None
    )

    if previous is None:
        return ScreenDiff(
            is_duplicate=(prev_hash == screen_hash if prev_hash is not None else False),
            screen_hash=screen_hash,
            added_ids=[el.id for el in current.elements if el.visible],
            removed_ids=[],
            state_changed_ids=[],
            summary_text=build_compact_screen_summary(current),
        )

    if screen_hash == prev_hash:
        return ScreenDiff(
            is_duplicate=True,
            screen_hash=screen_hash,
            added_ids=[],
            removed_ids=[],
            state_changed_ids=[],
            summary_text=f"unchanged ({current.appLabel or current.appPackage}: {current.screenTitle or 'screen'})",
        )

    prev_map = {el.id: el for el in previous.elements}
    curr_map = {el.id: el for el in current.elements}

    added_ids = [eid for eid in curr_map if eid not in prev_map]
    removed_ids = [eid for eid in prev_map if eid not in curr_map]
    state_changed_ids = [
        eid
        for eid, el in curr_map.items()
        if eid in prev_map and _element_state_tuple(el) != _element_state_tuple(prev_map[eid])
    ]

    delta_parts: list[str] = []
    if previous.appPackage != current.appPackage:
        delta_parts.append(
            f"app_changed:{previous.appLabel or previous.appPackage}->{current.appLabel or current.appPackage}"
        )
    if previous.screenTitle != current.screenTitle:
        delta_parts.append(
            f"title:{previous.screenTitle or '-'}->{current.screenTitle or '-'}"
        )
    if added_ids:
        delta_parts.append(f"+{len(added_ids)}({','.join(added_ids[:6])})")
    if removed_ids:
        delta_parts.append(f"-{len(removed_ids)}({','.join(removed_ids[:6])})")
    if state_changed_ids:
        delta_parts.append(
            f"~{len(state_changed_ids)}({','.join(state_changed_ids[:6])})"
        )
    if not delta_parts:
        delta_parts.append("visual_or_meta_changed")

    summary = f"diff[{'; '.join(delta_parts)}] | {build_compact_screen_summary(current, max_elements=18)}"
    return ScreenDiff(
        is_duplicate=False,
        screen_hash=screen_hash,
        added_ids=added_ids,
        removed_ids=removed_ids,
        state_changed_ids=state_changed_ids,
        summary_text=summary,
    )
