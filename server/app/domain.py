"""Pure, deterministic recovery engine for Saathi.

No network I/O, no LLM calls, no hidden state. Controls are resolved semantically
by `kind`/`role` (never translating IDs and independent of Clock display language).
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field, replace
from typing import Literal

from app.languages import (
    format_day_name,
    format_days_summary,
    format_time_12h,
    render_template,
)
from app.protocol import (
    CANONICAL_DAYS,
    ControlItem,
    ControlKind,
    ControlsMessage,
    DayCode,
    GoalSpec,
    HintStatus,
    PersistedAlarm,
    ScreenType,
    WEEKDAYS,
)


DAY_TO_KIND: dict[DayCode, ControlKind] = {
    "SU": "day_SU",
    "MO": "day_MO",
    "TU": "day_TU",
    "WE": "day_WE",
    "TH": "day_TH",
    "FR": "day_FR",
    "SA": "day_SA",
}

KIND_TO_DAY: dict[ControlKind, DayCode] = {v: k for k, v in DAY_TO_KIND.items()}


VerificationStatus = Literal[
    "verified_match",
    "disabled_match",
    "unknown_days",
    "duplicate_time",
    "partial_match",
    "none",
]


@dataclass(frozen=True)
class PendingSuggestion:
    control_id: str
    screen_rev: int
    goal_rev: int
    guidance_rev: int
    reason_key: str


@dataclass(frozen=True)
class GuidancePlan:
    status: HintStatus
    hint_key: str
    hint_text: str
    highlight_control_id: str | None
    cue_label: str
    speak: bool = True
    clear_previous_highlight: bool = False
    verified_alarm: PersistedAlarm | None = None
    clarify_reason: str | None = None


@dataclass
class SaathiDomainState:
    locale: str = "te-IN"
    confirmed_goal: GoalSpec | None = None
    goal_rev: int = 0
    guidance_rev: int = 0
    observed_screen: ControlsMessage | None = None
    selected_alarm_id: str | None = None
    pending_suggestion: PendingSuggestion | None = None
    last_verified_state: PersistedAlarm | None = None
    last_observation_hash: str | None = None
    stuck_count: int = 0
    last_hint_key: str | None = None
    last_hint_text: str | None = None
    last_hint_status: HintStatus | None = None
    last_highlight_control_id: str | None = None
    last_screen: ScreenType | None = None
    back_before_save_pending: bool = False
    saw_unsaved_edit: bool = False
    time_wheel_guided_for_goal_rev: int | None = None
    completed_for_goal_rev: int | None = None
    baseline_alarm_ids: set[str] = field(default_factory=set)
    visited_edit_for_goal_rev: int | None = None
    screen_history: list[ScreenType] = field(default_factory=list)

    def update_goal(self, goal: GoalSpec, *, new_goal_rev: int | None = None) -> int:
        if new_goal_rev is not None:
            if new_goal_rev > self.goal_rev:
                self.goal_rev = new_goal_rev
            elif new_goal_rev == self.goal_rev:
                # Explicit update with same rev increments safely only if goal changed
                if self.confirmed_goal != goal:
                    self.goal_rev += 1
        else:
            self.goal_rev += 1
        self.confirmed_goal = goal
        self.pending_suggestion = None
        self.last_verified_state = None
        self.last_observation_hash = None
        self.stuck_count = 0
        self.time_wheel_guided_for_goal_rev = None
        self.completed_for_goal_rev = None
        self.baseline_alarm_ids = set()
        self.visited_edit_for_goal_rev = None
        return self.goal_rev

    def set_locale(self, locale: str) -> None:
        self.locale = locale
        self.last_observation_hash = None

    def next_guidance_rev(self) -> int:
        self.guidance_rev += 1
        return self.guidance_rev

    def record_observation(self, obs: ControlsMessage) -> tuple[bool, str]:
        """Record an observation and return (is_duplicate, observation_hash)."""
        obs_hash = compute_observation_hash(obs)
        is_duplicate = obs_hash == self.last_observation_hash
        prev_screen = self.last_screen

        if prev_screen in ("alarm_edit", "time_picker", "repeat") and obs.screen == "alarm_list":
            if self.saw_unsaved_edit:
                self.back_before_save_pending = True
                self.saw_unsaved_edit = False
        elif obs.screen in ("alarm_edit", "time_picker", "repeat"):
            self.saw_unsaved_edit = True
            self.back_before_save_pending = False

        if obs.screen in ("alarm_edit", "time_picker"):
            self.visited_edit_for_goal_rev = self.goal_rev
        else:
            self.time_wheel_guided_for_goal_rev = None
            if (
                obs.screen == "alarm_list"
                and self.visited_edit_for_goal_rev != self.goal_rev
            ):
                self.baseline_alarm_ids = {a.alarmId for a in obs.persistedAlarms}

        self.observed_screen = obs
        self.last_screen = obs.screen
        self.last_observation_hash = obs_hash
        if not self.screen_history or self.screen_history[-1] != obs.screen:
            self.screen_history.append(obs.screen)
            if len(self.screen_history) > 20:
                self.screen_history.pop(0)
        return is_duplicate, obs_hash

    def reset_for_reconnect(self) -> dict[str, object]:
        """Return safe reconnect snapshot containing only confirmed goal + fresh screen summary."""
        self.last_observation_hash = None
        self.pending_suggestion = None
        return {
            "locale": self.locale,
            "goalRev": self.goal_rev,
            "guidanceRev": self.guidance_rev,
            "goal": self.confirmed_goal.model_dump() if self.confirmed_goal else None,
            "selectedAlarmId": self.selected_alarm_id,
        }


def compute_observation_hash(obs: ControlsMessage) -> str:
    """Semantic hash ignoring guidanceRev/screenRev to suppress duplicate snapshots."""
    payload = {
        "appId": obs.appId,
        "screen": obs.screen,
        "controls": [
            {
                "id": c.id,
                "role": c.role,
                "kind": c.kind,
                "checked": c.checked,
                "enabled": c.enabled,
                "visible": c.visible,
                "selected": c.selected,
                "alarmId": c.alarmId,
                "hour24": c.hour24,
                "minute": c.minute,
                "days": c.days,
            }
            for c in obs.controls
        ],
        "persistedAlarms": [
            {
                "alarmId": a.alarmId,
                "hour24": a.hour24,
                "minute": a.minute,
                "days": a.days,
                "enabled": a.enabled,
                "daysKnown": a.daysKnown,
            }
            for a in obs.persistedAlarms
        ],
    }
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


def find_control(
    obs: ControlsMessage,
    kind: ControlKind,
    *,
    alarm_id: str | None = None,
    require_actionable: bool = True,
) -> ControlItem | None:
    """Find a control semantically by kind (and optional alarmId), never translating IDs."""
    for ctrl in obs.controls:
        if ctrl.kind != kind:
            continue
        if alarm_id is not None and ctrl.alarmId != alarm_id:
            continue
        if require_actionable and (not ctrl.visible or not ctrl.enabled):
            continue
        return ctrl
    return None


def find_controls(
    obs: ControlsMessage,
    kind: ControlKind,
    *,
    require_visible: bool = True,
) -> list[ControlItem]:
    return [
        ctrl
        for ctrl in obs.controls
        if ctrl.kind == kind and (not require_visible or ctrl.visible)
    ]


def validate_highlight_target(
    state: SaathiDomainState,
    obs: ControlsMessage | None,
    control_id: str,
) -> tuple[bool, str | None]:
    """Validate that a highlight target exists, is visible, and is enabled on the observed screen."""
    _ = state
    if obs is None:
        return False, "no_observation"
    for ctrl in obs.controls:
        if ctrl.id == control_id:
            if not ctrl.visible:
                return False, "control_hidden"
            if not ctrl.enabled:
                return False, "control_disabled"
            return True, None
    return False, "control_missing"


def validate_highlight(
    obs: ControlsMessage,
    control_id: str,
    expected_screen_rev: int,
    expected_goal_rev: int,
    expected_guidance_rev: int,
    current_goal_rev: int,
    current_guidance_rev: int,
) -> tuple[bool, str | None]:
    """Validate that a highlight target is fresh, visible, and enabled."""
    if obs.screenRev != expected_screen_rev:
        return False, "stale_screen_rev"
    if current_goal_rev != expected_goal_rev:
        return False, "stale_goal_rev"
    if current_guidance_rev != expected_guidance_rev:
        return False, "stale_guidance_rev"
    for ctrl in obs.controls:
        if ctrl.id == control_id:
            if not ctrl.visible:
                return False, "control_hidden"
            if not ctrl.enabled:
                return False, "control_disabled"
            return True, None
    return False, "control_missing"


def verify_persisted_goal(
    goal: GoalSpec,
    persisted_alarms: list[PersistedAlarm],
    *,
    selected_alarm_id: str | None = None,
) -> tuple[VerificationStatus, PersistedAlarm | None, list[PersistedAlarm]]:
    """Verify persisted alarms against the confirmed goal.

    Only returns `verified_match` when `enabled=True`, `hour24`, `minute`,
    exact `days` match, and `daysKnown=True` on a single unambiguous alarm.
    """
    same_time = [
        a
        for a in persisted_alarms
        if a.hour24 == goal.hour24 and a.minute == goal.minute
    ]

    if selected_alarm_id is not None:
        chosen = [a for a in persisted_alarms if a.alarmId == selected_alarm_id]
        if len(chosen) == 1:
            alarm = chosen[0]
            if alarm.hour24 == goal.hour24 and alarm.minute == goal.minute:
                if not alarm.daysKnown:
                    return "unknown_days", alarm, [alarm]
                if alarm.days == goal.days:
                    if alarm.enabled == goal.enabled:
                        return "verified_match", alarm, [alarm]
                    return "disabled_match", alarm, [alarm]
                return "partial_match", alarm, [alarm]

    if len(same_time) > 1:
        return "duplicate_time", None, same_time

    if len(same_time) == 1:
        alarm = same_time[0]
        if not alarm.daysKnown:
            return "unknown_days", alarm, same_time
        if alarm.days == goal.days:
            if alarm.enabled == goal.enabled:
                return "verified_match", alarm, same_time
            return "disabled_match", alarm, same_time
        return "partial_match", alarm, same_time

    return "none", None, []


def _format_goal_ctx(locale: str, goal: GoalSpec) -> dict[str, object]:
    hour12, period, digits, full_time = format_time_12h(goal.hour24, goal.minute)
    return {
        "hour12": hour12,
        "minute": goal.minute,
        "period": period,
        "time_digits": digits,
        "time": full_time,
        "days": format_days_summary(locale, list(goal.days)),
    }


def _apply_stuck_guard(
    state: SaathiDomainState,
    plan: GuidancePlan,
    *,
    is_progress: bool,
) -> GuidancePlan:
    if plan.status == "completed":
        state.stuck_count = 0
        return plan

    if not is_progress and plan.hint_key == state.last_hint_key and (
        plan.highlight_control_id == state.last_highlight_control_id
    ):
        state.stuck_count += 1
    else:
        state.stuck_count = 0

    if state.stuck_count >= 2:
        stuck_text = render_template(state.locale, "stuck_help")
        return GuidancePlan(
            status="stuck",
            hint_key="stuck_help",
            hint_text=stuck_text,
            highlight_control_id=plan.highlight_control_id,
            cue_label=plan.cue_label,
            speak=True,
            clear_previous_highlight=False,
            clarify_reason="stuck_repeated",
        )
    return plan


def _missing_control_plan(locale: str, cue: str) -> GuidancePlan:
    return GuidancePlan(
        status="clarify",
        hint_key="missing_control",
        hint_text=render_template(locale, "missing_control"),
        highlight_control_id=None,
        cue_label=cue,
        speak=True,
        clear_previous_highlight=True,
        clarify_reason="control_missing",
    )


def _reconcile_days(
    obs: ControlsMessage,
    goal: GoalSpec,
    locale: str,
    cue: str,
    *,
    require_all_days: bool,
) -> GuidancePlan | None:
    """Reconcile repeat day checkboxes. Returns GuidancePlan if action/clarify needed, None if all match."""
    day_controls: dict[DayCode, ControlItem] = {}
    for ctrl in obs.controls:
        day = KIND_TO_DAY.get(ctrl.kind)
        if day is not None and ctrl.visible:
            day_controls[day] = ctrl

    if not day_controls:
        return None if not require_all_days else _missing_control_plan(locale, cue)

    # Check for missing checked states first — never guess or declare success.
    for day in CANONICAL_DAYS:
        ctrl = day_controls.get(day)
        if ctrl is not None and ctrl.checked is None:
            return GuidancePlan(
                status="clarify",
                hint_key="verify_missing_state",
                hint_text=render_template(locale, "verify_missing_state"),
                highlight_control_id=None,
                cue_label=cue,
                speak=True,
                clear_previous_highlight=True,
                clarify_reason="missing_checked_state",
            )

    if require_all_days and len(day_controls) < 7:
        return GuidancePlan(
            status="clarify",
            hint_key="verify_missing_state",
            hint_text=render_template(locale, "verify_missing_state"),
            highlight_control_id=None,
            cue_label=cue,
            speak=True,
            clear_previous_highlight=True,
            clarify_reason="incomplete_day_controls",
        )

    goal_days = set(goal.days)
    missing_on: list[DayCode] = []
    extra_on: list[DayCode] = []
    for day in CANONICAL_DAYS:
        ctrl = day_controls.get(day)
        if ctrl is None:
            continue
        if day in goal_days and ctrl.checked is False:
            missing_on.append(day)
        elif day not in goal_days and ctrl.checked is True:
            extra_on.append(day)

    # Restore accidentally disabled target days first (e.g. Wednesday disabled).
    if missing_on:
        target_day = missing_on[0]
        ctrl = day_controls[target_day]
        if not ctrl.enabled:
            return _missing_control_plan(locale, cue)
        return GuidancePlan(
            status="active",
            hint_key=f"turn_on_{target_day}",
            hint_text=render_template(
                locale, "turn_on_day", day=format_day_name(locale, target_day)
            ),
            highlight_control_id=ctrl.id,
            cue_label=cue,
            speak=True,
        )

    # Turn off extra non-goal days (e.g. Sunday off before Saturday; accepts either order).
    if extra_on:
        target_day = extra_on[0]
        ctrl = day_controls[target_day]
        if not ctrl.enabled:
            return _missing_control_plan(locale, cue)
        return GuidancePlan(
            status="active",
            hint_key=f"turn_off_{target_day}",
            hint_text=render_template(
                locale, "turn_off_day", day=format_day_name(locale, target_day)
            ),
            highlight_control_id=ctrl.id,
            cue_label=cue,
            speak=True,
        )

    return None


def _is_period_selected(ctrl: ControlItem | None) -> bool | None:
    if ctrl is None:
        return None
    if ctrl.selected is not None:
        return ctrl.selected
    if ctrl.checked is not None:
        return ctrl.checked
    return None


def peek_next_plan(
    state: SaathiDomainState,
    obs: ControlsMessage,
) -> GuidancePlan:
    """Compute the next guidance plan without mutating domain state."""
    snapshot = replace(
        state,
        baseline_alarm_ids=set(state.baseline_alarm_ids),
        screen_history=list(state.screen_history),
    )
    return compute_next_plan(snapshot, obs, is_progress=False)


def compute_next_plan(
    state: SaathiDomainState,
    obs: ControlsMessage,
    *,
    is_progress: bool = True,
) -> GuidancePlan:
    """Compute the next deterministic guidance plan for the current screen observation.

    Never deletes an alarm and never discards edits.
    """
    locale = state.locale
    cue = render_template(locale, "cue_tap_here")

    if state.confirmed_goal is None:
        plan = GuidancePlan(
            status="clarify",
            hint_key="ask_goal",
            hint_text=render_template(locale, "ask_goal"),
            highlight_control_id=None,
            cue_label=cue,
            speak=True,
            clear_previous_highlight=True,
            clarify_reason="no_goal",
        )
        return _record_plan(state, plan)

    goal = state.confirmed_goal
    ctx = _format_goal_ctx(locale, goal)

    if obs.screen == "timer":
        tab_alarm = find_control(obs, "tab_alarm")
        if tab_alarm is None:
            plan = _missing_control_plan(locale, cue)
        else:
            plan = GuidancePlan(
                status="active",
                hint_key="tap_alarm_tab",
                hint_text=render_template(locale, "tap_alarm_tab"),
                highlight_control_id=tab_alarm.id,
                cue_label=cue,
            )
    elif obs.screen == "alarm_list":
        plan = _plan_alarm_list(state, obs, goal, locale, cue, ctx)
    elif obs.screen in ("alarm_edit", "time_picker"):
        plan = _plan_alarm_edit(state, obs, goal, locale, cue, ctx, is_progress=is_progress)
    elif obs.screen == "repeat":
        plan = _plan_repeat(obs, goal, locale, cue, ctx)
    else:
        plan = _missing_control_plan(locale, cue)

    plan = _apply_stuck_guard(state, plan, is_progress=is_progress)
    if plan.status == "completed" and is_progress:
        state.completed_for_goal_rev = state.goal_rev
    return _record_plan(state, plan)


def _plan_alarm_list(
    state: SaathiDomainState,
    obs: ControlsMessage,
    goal: GoalSpec,
    locale: str,
    cue: str,
    ctx: dict[str, object],
) -> GuidancePlan:
    v_status, alarm, matches = verify_persisted_goal(
        goal, obs.persistedAlarms, selected_alarm_id=state.selected_alarm_id
    )
    prefix = ""
    if state.back_before_save_pending:
        prefix = render_template(locale, "back_before_save_notice") + " "
        state.back_before_save_pending = False

    if v_status == "verified_match" and alarm is not None:
        state.last_verified_state = alarm
        state.selected_alarm_id = alarm.alarmId
        return GuidancePlan(
            status="completed",
            hint_key="verified_complete",
            hint_text=render_template(locale, "verified_complete", **ctx),
            highlight_control_id=None,
            cue_label=cue,
            clear_previous_highlight=True,
            verified_alarm=alarm,
        )

    if v_status == "duplicate_time":
        return GuidancePlan(
            status="clarify",
            hint_key="verify_duplicate",
            hint_text=prefix + render_template(locale, "verify_duplicate", **ctx),
            highlight_control_id=None,
            cue_label=cue,
            clear_previous_highlight=True,
            clarify_reason="duplicate_alarms",
        )

    if v_status == "unknown_days" and alarm is not None:
        row = find_control(obs, "alarm_row", alarm_id=alarm.alarmId)
        return GuidancePlan(
            status="clarify",
            hint_key="verify_missing_state",
            hint_text=prefix + render_template(locale, "verify_missing_state"),
            highlight_control_id=row.id if row else None,
            cue_label=cue,
            clear_previous_highlight=(row is None),
            clarify_reason="days_unknown",
        )

    if v_status == "disabled_match" and alarm is not None:
        switch = find_control(obs, "enable_switch", alarm_id=alarm.alarmId)
        if switch is not None:
            return GuidancePlan(
                status="active",
                hint_key="tap_enable_switch",
                hint_text=prefix + render_template(locale, "tap_enable_switch", **ctx),
                highlight_control_id=switch.id,
                cue_label=cue,
            )
        row = find_control(obs, "alarm_row", alarm_id=alarm.alarmId)
        if row is not None:
            return GuidancePlan(
                status="active",
                hint_key="tap_alarm_row",
                hint_text=prefix + render_template(locale, "tap_alarm_row", **ctx),
                highlight_control_id=row.id,
                cue_label=cue,
            )
        return _missing_control_plan(locale, cue)

    if v_status == "partial_match" and alarm is not None:
        row = find_control(obs, "alarm_row", alarm_id=alarm.alarmId)
        if row is not None:
            return GuidancePlan(
                status="active",
                hint_key="tap_alarm_row",
                hint_text=prefix + render_template(locale, "tap_alarm_row", **ctx),
                highlight_control_id=row.id,
                cue_label=cue,
            )

    if v_status == "none":
        wrong_alarm: PersistedAlarm | None = None
        # 1) Same 12-hour digits but wrong AM/PM (e.g. 6:30 PM instead of 6:30 AM)
        for cand in obs.persistedAlarms:
            if (
                (cand.hour24 % 12) == (goal.hour24 % 12)
                and cand.minute == goal.minute
                and cand.hour24 != goal.hour24
            ):
                wrong_alarm = cand
                break
        # 2) Newly added alarm after visiting edit screen with the wrong time
        if wrong_alarm is None and state.visited_edit_for_goal_rev == state.goal_rev:
            for cand in obs.persistedAlarms:
                if cand.alarmId not in state.baseline_alarm_ids and (
                    cand.hour24 != goal.hour24 or cand.minute != goal.minute
                ):
                    wrong_alarm = cand
                    break
        if wrong_alarm is not None:
            row = find_control(obs, "alarm_row", alarm_id=wrong_alarm.alarmId)
            if row is not None:
                _, _, _, actual_time = format_time_12h(
                    wrong_alarm.hour24, wrong_alarm.minute
                )
                return GuidancePlan(
                    status="active",
                    hint_key="wrong_saved_time",
                    hint_text=prefix
                    + render_template(
                        locale, "wrong_saved_time", actual_time=actual_time, **ctx
                    ),
                    highlight_control_id=row.id,
                    cue_label=cue,
                )

    add_btn = find_control(obs, "add_alarm")
    if add_btn is None:
        return _missing_control_plan(locale, cue)
    return GuidancePlan(
        status="active",
        hint_key="tap_add_alarm",
        hint_text=prefix + render_template(locale, "tap_add_alarm", **ctx),
        highlight_control_id=add_btn.id,
        cue_label=cue,
    )


def _plan_alarm_edit(
    state: SaathiDomainState,
    obs: ControlsMessage,
    goal: GoalSpec,
    locale: str,
    cue: str,
    ctx: dict[str, object],
    *,
    is_progress: bool = True,
) -> GuidancePlan:
    # 1. Check AM/PM period without resetting digits.
    am_ctrl = find_control(obs, "period_am", require_actionable=False)
    pm_ctrl = find_control(obs, "period_pm", require_actionable=False)
    want_am = goal.hour24 < 12
    am_sel = _is_period_selected(am_ctrl)
    pm_sel = _is_period_selected(pm_ctrl)

    if want_am and (pm_sel is True or am_sel is False):
        if am_ctrl is not None and am_ctrl.visible and am_ctrl.enabled:
            return GuidancePlan(
                status="active",
                hint_key="tap_am",
                hint_text=render_template(locale, "tap_am", **ctx),
                highlight_control_id=am_ctrl.id,
                cue_label=cue,
            )
        return _missing_control_plan(locale, cue)

    if not want_am and (am_sel is True or pm_sel is False):
        if pm_ctrl is not None and pm_ctrl.visible and pm_ctrl.enabled:
            return GuidancePlan(
                status="active",
                hint_key="tap_pm",
                hint_text=render_template(locale, "tap_pm", **ctx),
                highlight_control_id=pm_ctrl.id,
                cue_label=cue,
            )
        return _missing_control_plan(locale, cue)

    # 2. Check hour and minute fields.
    hour_ctrl = find_control(obs, "hour_field", require_actionable=False)
    if hour_ctrl is not None and hour_ctrl.hour24 is not None:
        has_period_toggle = am_ctrl is not None or pm_ctrl is not None
        hour_mismatch = (
            (hour_ctrl.hour24 % 12) != (goal.hour24 % 12)
            if has_period_toggle
            else hour_ctrl.hour24 != goal.hour24
        )
        if hour_mismatch:
            if not hour_ctrl.visible or not hour_ctrl.enabled:
                return _missing_control_plan(locale, cue)
            return GuidancePlan(
                status="active",
                hint_key="set_hour",
                hint_text=render_template(locale, "set_hour", **ctx),
                highlight_control_id=hour_ctrl.id,
                cue_label=cue,
            )

    minute_ctrl = find_control(obs, "minute_field", require_actionable=False)
    if minute_ctrl is not None and minute_ctrl.minute is not None:
        if minute_ctrl.minute != goal.minute:
            if not minute_ctrl.visible or not minute_ctrl.enabled:
                return _missing_control_plan(locale, cue)
            return GuidancePlan(
                status="active",
                hint_key="set_minute",
                hint_text=render_template(locale, "set_minute", **ctx),
                highlight_control_id=minute_ctrl.id,
                cue_label=cue,
            )

    # 3. Check inline day chips if present on alarm_edit.
    inline_day_plan = _reconcile_days(obs, goal, locale, cue, require_all_days=False)
    if inline_day_plan is not None:
        return inline_day_plan

    # 4. If days are not inline, check repeat_open (including OnePlus preset chips)
    #    or metadata days on edit controls.
    has_inline_days = any(
        KIND_TO_DAY.get(c.kind) is not None and c.visible for c in obs.controls
    )
    if not has_inline_days:
        repeat_ctrls = [
            c for c in obs.controls if c.kind == "repeat_open" and c.visible and c.enabled
        ]
        preset_chips = [c for c in repeat_ctrls if c.checked is not None]
        if preset_chips:
            goal_day_set = set(goal.days)
            goal_is_weekdays = goal_day_set == set(WEEKDAYS)
            goal_is_daily = goal_day_set == set(CANONICAL_DAYS)
            matched_chip: ControlItem | None = None
            if goal_is_weekdays:
                for c in preset_chips:
                    lbl = (c.label or "").lower()
                    if "weekday" in lbl or "mon" in lbl:
                        matched_chip = c
                        break
            elif goal_is_daily:
                for c in preset_chips:
                    lbl = (c.label or "").lower()
                    if "every day" in lbl or "everyday" in lbl or "daily" in lbl:
                        matched_chip = c
                        break

            if matched_chip is not None:
                if matched_chip.checked is False:
                    return GuidancePlan(
                        status="active",
                        hint_key="tap_repeat",
                        hint_text=render_template(
                            locale,
                            "oneplus_select_preset",
                            label=matched_chip.label or "Repeat",
                        ),
                        highlight_control_id=matched_chip.id,
                        cue_label=cue,
                    )
            else:
                # Fall back to a Custom / Repeat button if available
                custom_ctrl = next(
                    (
                        c
                        for c in repeat_ctrls
                        if "custom" in (c.label or "").lower() or c.checked is None
                    ),
                    repeat_ctrls[0] if repeat_ctrls else None,
                )
                if custom_ctrl is not None and custom_ctrl.checked is not True:
                    return GuidancePlan(
                        status="active",
                        hint_key="tap_repeat",
                        hint_text=render_template(locale, "tap_repeat"),
                        highlight_control_id=custom_ctrl.id,
                        cue_label=cue,
                    )
        else:
            known_days = None
            for ctrl in obs.controls:
                if ctrl.days is not None:
                    known_days = ctrl.days
                    break
            if known_days is None or known_days != goal.days:
                repeat_ctrl = find_control(obs, "repeat_open")
                if repeat_ctrl is not None:
                    return GuidancePlan(
                        status="active",
                        hint_key="tap_repeat",
                        hint_text=render_template(locale, "tap_repeat"),
                        highlight_control_id=repeat_ctrl.id,
                        cue_label=cue,
                    )

    # 4b. Custom wheel time picker (e.g. OnePlus Clock `hour24 is None`, label="Time picker"):
    #     guide user to set the wheel once per goal_rev, then advance cleanly to Save/Done.
    is_custom_wheel = (
        hour_ctrl is not None
        and hour_ctrl.hour24 is None
        and hour_ctrl.visible
        and hour_ctrl.enabled
        and "time picker" in (hour_ctrl.label or "").lower()
    )
    if is_custom_wheel and state.time_wheel_guided_for_goal_rev != state.goal_rev:
        if is_progress:
            state.time_wheel_guided_for_goal_rev = state.goal_rev
        return GuidancePlan(
            status="active",
            hint_key="set_hour",
            hint_text=render_template(locale, "oneplus_time_wheel", **ctx),
            highlight_control_id=hour_ctrl.id,
            cue_label=cue,
        )

    # 5. Check enable switch before save if explicitly off.
    enable_ctrl = find_control(obs, "enable_switch", require_actionable=False)
    if enable_ctrl is not None and enable_ctrl.checked is False:
        if enable_ctrl.visible and enable_ctrl.enabled:
            return GuidancePlan(
                status="active",
                hint_key="tap_enable_switch",
                hint_text=render_template(locale, "tap_enable_switch", **ctx),
                highlight_control_id=enable_ctrl.id,
                cue_label=cue,
            )

    # 6. Ready to save.
    save_ctrl = find_control(obs, "save")
    if save_ctrl is None:
        return _missing_control_plan(locale, cue)
    if is_custom_wheel:
        return GuidancePlan(
            status="active",
            hint_key="tap_save",
            hint_text=render_template(
                locale,
                "oneplus_tap_done",
                label=save_ctrl.label or "Done",
            ),
            highlight_control_id=save_ctrl.id,
            cue_label=cue,
        )
    return GuidancePlan(
        status="active",
        hint_key="tap_save",
        hint_text=render_template(locale, "tap_save", **ctx),
        highlight_control_id=save_ctrl.id,
        cue_label=cue,
    )


def _plan_repeat(
    obs: ControlsMessage,
    goal: GoalSpec,
    locale: str,
    cue: str,
    ctx: dict[str, object],
) -> GuidancePlan:
    day_plan = _reconcile_days(obs, goal, locale, cue, require_all_days=True)
    if day_plan is not None:
        return day_plan

    save_ctrl = find_control(obs, "save")
    if save_ctrl is not None:
        return GuidancePlan(
            status="active",
            hint_key="tap_save",
            hint_text=render_template(locale, "tap_save", **ctx),
            highlight_control_id=save_ctrl.id,
            cue_label=cue,
        )

    back_ctrl = find_control(obs, "back")
    if back_ctrl is not None:
        return GuidancePlan(
            status="active",
            hint_key="tap_back_to_save",
            hint_text=render_template(locale, "tap_back_to_save", **ctx),
            highlight_control_id=back_ctrl.id,
            cue_label=cue,
        )

    return _missing_control_plan(locale, cue)


def _record_plan(state: SaathiDomainState, plan: GuidancePlan) -> GuidancePlan:
    state.last_hint_key = plan.hint_key
    state.last_hint_text = plan.hint_text
    state.last_hint_status = plan.status
    state.last_highlight_control_id = plan.highlight_control_id
    return plan


class ClockRegressionAdapter:
    """Compatibility marker wrapping legacy v1 Clock deterministic helpers.

    CONFIRMED: Clock has ZERO privileged role in Saathi's generic agent runtime
    (`app.agent.runtime.GenericAgentRuntime`). These functions are retained solely
    for Protocol v1 Clock regression compatibility.
    """

    privileged_in_generic_runtime: bool = False

    @staticmethod
    def compute_plan(
        state: SaathiDomainState,
        obs: ControlsMessage,
        *,
        is_progress: bool = True,
    ) -> GuidancePlan:
        return compute_next_plan(state, obs, is_progress=is_progress)

    @staticmethod
    def peek_plan(state: SaathiDomainState, obs: ControlsMessage) -> GuidancePlan:
        return peek_next_plan(state, obs)

    @staticmethod
    def validate_target(
        state: SaathiDomainState, obs: ControlsMessage | None, control_id: str
    ) -> tuple[bool, str | None]:
        return validate_highlight_target(state, obs, control_id)
