"""5-layer persistent TaskStateManager for long-running multi-step workflows.

Maintains task requirements, verified progress, working screen state, recovery
checkpoints, and sanitized conversation corrections independently of Gemini's
conversation window so session resets or reconnects never lose track of the
user's mandatory objectives.

Privacy invariant: emails, phone numbers, OTP/PIN/password/API-key patterns are
scrubbed before entering conversation memory or exported checkpoints.
"""

from __future__ import annotations

from collections import deque
from dataclasses import asdict, dataclass, field
import re
import time
from typing import Any, Literal
import uuid

from app.protocol import ScreenObservationMessage


RequirementStatus = Literal["pending", "in_progress", "verified", "invalidated"]

MAX_EXECUTION_RECORDS = 100
MAX_FAILED_APPROACHES = 64
MAX_CHECKPOINTS = 16
MAX_CONVERSATION_NOTES = 48

_SENSITIVE_SCRUB_RE = re.compile(
    r"(AIza[0-9A-Za-z_\-]{8,}|sk-[0-9A-Za-z_\-]{8,}|Bearer\s+\S+|"
    r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}|"
    r"\+?\d[\d\s().-]{7,}\d|"
    r"\b(?:otp|pin|mpin|cvv|passcode|password)\b\s*[:=]?\s*\S+)",
    re.IGNORECASE,
)


def scrub_sensitive_text(text: str | None, *, max_len: int = 240) -> str:
    if not text:
        return ""
    cleaned = text.replace("\r", " ").replace("\n", " ").replace("\x00", "").strip()
    cleaned = _SENSITIVE_SCRUB_RE.sub("[REDACTED]", cleaned)
    return cleaned[:max_len]


@dataclass
class TaskRequirement:
    req_id: str
    kind: str  # open_app | search | destination | origin | mode | display | toggle | draft | time | days | constraint | generic
    description: str
    target_value: str | None = None
    status: RequirementStatus = "pending"
    evidence: list[str] = field(default_factory=list)
    verified_at_screen_ver: int | None = None
    is_constraint: bool = False


@dataclass
class TaskMemoryLayer:
    task_id: str = ""
    original_intent: str = ""
    locale: str = "en-IN"
    goal_rev: int = 0
    requirements: list[TaskRequirement] = field(default_factory=list)


@dataclass
class WorkingMemoryLayer:
    current_app_package: str | None = None
    current_app_label: str | None = None
    current_screen_version: int = 0
    current_screen_title: str | None = None
    active_requirement_id: str | None = None
    active_action_id: str | None = None
    execution_mode: str = "guide"
    paused_waiting: bool = False
    manual_user_actions_count: int = 0


@dataclass(frozen=True)
class VerifiedExecutionRecord:
    action_id: str
    action: str
    target_id: str | None
    screen_version: int
    executed: bool
    reason: str | None
    app_name: str | None
    text: str | None
    timestamp_mono: float
    manual_by_user: bool = False


@dataclass
class ExecutionMemoryLayer:
    records: deque[VerifiedExecutionRecord] = field(
        default_factory=lambda: deque(maxlen=MAX_EXECUTION_RECORDS)
    )


@dataclass(frozen=True)
class FailedApproach:
    action: str
    target_id: str | None
    reason: str
    screen_version: int


@dataclass
class RecoveryMemoryLayer:
    failed_approaches: deque[FailedApproach] = field(
        default_factory=lambda: deque(maxlen=MAX_FAILED_APPROACHES)
    )
    checkpoints: deque[dict[str, Any]] = field(
        default_factory=lambda: deque(maxlen=MAX_CHECKPOINTS)
    )
    replan_count: int = 0


@dataclass
class ConversationMemoryLayer:
    notes: deque[str] = field(
        default_factory=lambda: deque(maxlen=MAX_CONVERSATION_NOTES)
    )
    user_corrections: deque[str] = field(
        default_factory=lambda: deque(maxlen=MAX_CONVERSATION_NOTES)
    )


_NEG_START_NAV_RE = re.compile(
    r"\b(?:without|don'?t|do\s+not|never|stop\s+before)\s+(?:starting|start(?:ing)?|press(?:ing)?|tap(?:ping)?)\s+(?:live\s+)?navigation\b"
    r"|\bstop\s+before\s+start\b",
    re.IGNORECASE,
)
_NEG_BOOK_RE = re.compile(
    r"\b(?:without|don'?t|do\s+not|never)\s+book(?:ing)?\b|\bdo\s+not\s+confirm\b",
    re.IGNORECASE,
)
_NEG_SEND_RE = re.compile(
    r"\b(?:without|don'?t|do\s+not|never)\s+send(?:ing)?\b|\bdraft\s+only\b|\bprepare\s+(?:a\s+)?draft\b",
    re.IGNORECASE,
)
_OPEN_APP_RE = re.compile(
    r"\bopen\s+(google\s+maps|maps|uber|settings|youtube|play\s+store|chrome|calculator|clock|messages|whatsapp|sms)\b",
    re.IGNORECASE,
)
_ORIGIN_RE = re.compile(
    r"\bset\s+([A-Za-z0-9 ,'-]{2,60}?)\s+as\s+(?:the\s+)?(?:starting|start)\s+(?:location|point)\b"
    r"|\bfrom\s+([A-Za-z0-9 ,'-]{2,60}?)\s+to\b",
    re.IGNORECASE,
)
_DEST_RE = re.compile(
    r"\bfind\s+([A-Za-z0-9 ,'-]{2,60}?)(?:\s*,|\s+and\s+|\s+set\s+|\s+from\s+|\s+without\b|$)"
    r"|\bto\s+([A-Za-z0-9 ,'-]{2,60}?)(?:\s*,|\s+and\s+|\s+by\s+|\s+without\b|\s+via\b|$)",
    re.IGNORECASE,
)
_WALKING_RE = re.compile(r"\b(walking|by\s+foot|on\s+foot|walk)\b", re.IGNORECASE)
_DRIVING_RE = re.compile(r"\b(driving|by\s+car|drive)\b", re.IGNORECASE)
_TRANSIT_RE = re.compile(r"\b(transit|metro|bus|train|public\s+transport)\b", re.IGNORECASE)
_TOGGLE_ON_RE = re.compile(r"\bturn\s+on\s+([A-Za-z0-9 -]{2,32}?)(?:\s+and\b|,|$)", re.IGNORECASE)
_TOGGLE_OFF_RE = re.compile(r"\bturn\s+off\s+([A-Za-z0-9 -]{2,32}?)(?:\s+and\b|,|$)", re.IGNORECASE)
_TIME_RE = re.compile(r"\b(\d{1,2}(?::\d{2})?\s*(?:a\.?m\.?|p\.?m\.?))\b", re.IGNORECASE)
_CORRECTION_VALUE_RE = re.compile(
    r"(?:change\s+(?:the\s+)?(?:starting\s+(?:location|point)|origin)\s+to\s+([A-Za-z0-9 ,'-]{2,60}))"
    r"|(?:change\s+(?:the\s+)?destination\s+to\s+([A-Za-z0-9 ,'-]{2,60}))"
    r"|(?:instead\s+(?:use|go\s+to|search|select)\s+([A-Za-z0-9 ,'-]{2,60}))"
    r"|(?:actually[,\s]+(?:make\s+it|change\s+it\s+to|use)\s+([A-Za-z0-9 ,'-]{2,60}))",
    re.IGNORECASE,
)


def decompose_intent_requirements(intent_text: str) -> list[TaskRequirement]:
    """Deterministically decompose a user intent into unique mandatory requirements & constraints."""
    cleaned = scrub_sensitive_text(intent_text, max_len=400)
    if not cleaned:
        return []

    reqs: list[TaskRequirement] = []
    idx = 0

    def _add(
        kind: str,
        description: str,
        target_value: str | None = None,
        *,
        is_constraint: bool = False,
    ) -> None:
        nonlocal idx
        idx += 1
        reqs.append(
            TaskRequirement(
                req_id=f"req_{idx}",
                kind=kind,
                description=description,
                target_value=target_value.strip() if target_value else None,
                is_constraint=is_constraint,
            )
        )

    open_match = _OPEN_APP_RE.search(cleaned)
    open_remainder = ""
    if open_match:
        app = open_match.group(1).strip()
        _add("open_app", f"Open {app}", app)
        after = cleaned[open_match.end():]
        open_remainder = re.sub(r"^[\s,]+(?:(?:and|then|to)\s+)?", "", after, flags=re.IGNORECASE).strip(" ,.")

    low = cleaned.lower()
    is_maps_flow = any(k in low for k in ("map", "direction", "route", "walking", "driving"))
    if is_maps_flow:
        dest_match = _DEST_RE.search(cleaned)
        if dest_match:
            dest = (dest_match.group(1) or dest_match.group(2) or "").strip(" ,.")
            if dest and dest.lower() not in ("a cab", "the route", "walking directions"):
                _add("destination", f"Set destination to {dest}", dest)
        origin_match = _ORIGIN_RE.search(cleaned)
        if origin_match:
            origin = (origin_match.group(1) or origin_match.group(2) or "").strip(" ,.")
            if origin:
                _add("origin", f"Set starting location to {origin}", origin)
        if _WALKING_RE.search(cleaned):
            _add("mode", "Select walking directions", "walking")
        elif _DRIVING_RE.search(cleaned):
            _add("mode", "Select driving directions", "driving")
        elif _TRANSIT_RE.search(cleaned):
            _add("mode", "Select transit directions", "transit")
        if "route" in low or "direction" in low:
            _add("display", "Display route summary")
    else:
        on_match = _TOGGLE_ON_RE.search(cleaned)
        off_match = _TOGGLE_OFF_RE.search(cleaned)
        if on_match:
            name = on_match.group(1).strip()
            _add("toggle", f"Turn on {name}", f"{name}:on")
        elif off_match:
            name = off_match.group(1).strip()
            _add("toggle", f"Turn off {name}", f"{name}:off")
        time_match = _TIME_RE.search(cleaned)
        if time_match and ("alarm" in low or "timer" in low):
            _add("time", f"Set time to {time_match.group(1).strip()}", time_match.group(1).strip())
        if "weekday" in low:
            _add("days", "Select weekdays", "weekdays")
        elif "daily" in low or "every day" in low:
            _add("days", "Select daily", "daily")
        if "draft" in low and ("message" in low or "text" in low or "sms" in low):
            _add("draft", "Prepare message draft")
        if "ride" in low or "cab" in low:
            dest_m = _DEST_RE.search(cleaned)
            if dest_m:
                dest = (dest_m.group(1) or dest_m.group(2) or "").strip(" ,.")
                if dest:
                    _add("destination", f"Enter destination {dest}", dest)
        if not reqs:
            _add("generic", cleaned[:160], cleaned[:120])
        elif (
            len(reqs) == 1
            and reqs[0].kind == "open_app"
            and len(re.findall(r"[A-Za-z0-9]", open_remainder)) >= 6
        ):
            _add("generic", open_remainder[:160], open_remainder[:120])

    # Enforced safety / user-requested negative constraints.
    if _NEG_START_NAV_RE.search(cleaned):
        _add("constraint", "Do not start live navigation", "no_start_navigation", is_constraint=True)
    if _NEG_BOOK_RE.search(cleaned):
        _add("constraint", "Do not book or pay", "no_book", is_constraint=True)
    if _NEG_SEND_RE.search(cleaned):
        _add("constraint", "Do not send message", "no_send", is_constraint=True)

    return reqs


class TaskStateManager:
    """Authoritative 5-layer task state independent of Gemini conversation history."""

    def __init__(self) -> None:
        self.task = TaskMemoryLayer()
        self.working = WorkingMemoryLayer()
        self.execution = ExecutionMemoryLayer()
        self.recovery = RecoveryMemoryLayer()
        self.conversation = ConversationMemoryLayer()

    def start_task(
        self,
        intent_text: str,
        *,
        goal_rev: int,
        locale: str = "en-IN",
        execution_mode: str = "guide",
    ) -> list[TaskRequirement]:
        safe_intent = scrub_sensitive_text(intent_text, max_len=400)
        self.task = TaskMemoryLayer(
            task_id=f"task_{uuid.uuid4().hex[:10]}",
            original_intent=safe_intent,
            locale=locale,
            goal_rev=goal_rev,
            requirements=decompose_intent_requirements(safe_intent),
        )
        self.working.execution_mode = execution_mode
        self.working.paused_waiting = False
        self.working.active_action_id = None
        self.working.active_requirement_id = self._next_open_requirement_id()
        self.execution.records.clear()
        self.recovery.failed_approaches.clear()
        self.recovery.checkpoints.clear()
        self.recovery.replan_count = 0
        self.conversation.notes.clear()
        self.conversation.user_corrections.clear()
        self.save_checkpoint("task_started")
        return list(self.task.requirements)

    def clear(self) -> None:
        self.task = TaskMemoryLayer()
        self.working = WorkingMemoryLayer()
        self.execution.records.clear()
        self.recovery.failed_approaches.clear()
        self.recovery.checkpoints.clear()
        self.recovery.replan_count = 0
        self.conversation.notes.clear()
        self.conversation.user_corrections.clear()

    def _next_open_requirement_id(self) -> str | None:
        for req in self.task.requirements:
            if not req.is_constraint and req.status in ("pending", "in_progress", "invalidated"):
                return req.req_id
        return None

    def update_working_screen(
        self,
        obs: ScreenObservationMessage,
        *,
        manual_user_action: bool = False,
    ) -> None:
        self.working.current_app_package = obs.appPackage
        self.working.current_app_label = obs.appLabel or obs.appPackage
        self.working.current_screen_version = obs.screenVersion
        self.working.current_screen_title = obs.screenTitle
        if manual_user_action:
            self.working.manual_user_actions_count += 1
            self.execution.records.append(
                VerifiedExecutionRecord(
                    action_id=f"user_v{obs.screenVersion}",
                    action="manual_navigation",
                    target_id=None,
                    screen_version=obs.screenVersion,
                    executed=True,
                    reason="user_interacted",
                    app_name=obs.appLabel or obs.appPackage,
                    text=None,
                    timestamp_mono=time.monotonic(),
                    manual_by_user=True,
                )
            )
            self.conversation.notes.append(
                scrub_sensitive_text(
                    f"User navigated on {obs.appLabel or obs.appPackage} (v{obs.screenVersion})"
                )
            )

    def record_execution(
        self,
        *,
        action_id: str,
        action: str,
        target_id: str | None,
        screen_version: int,
        executed: bool,
        reason: str | None = None,
        app_name: str | None = None,
        text: str | None = None,
    ) -> None:
        self.working.active_action_id = None
        safe_text = scrub_sensitive_text(text, max_len=120) if text else None
        self.execution.records.append(
            VerifiedExecutionRecord(
                action_id=action_id,
                action=action,
                target_id=target_id,
                screen_version=screen_version,
                executed=executed,
                reason=reason,
                app_name=app_name,
                text=safe_text,
                timestamp_mono=time.monotonic(),
            )
        )
        if not executed:
            self.recovery.failed_approaches.append(
                FailedApproach(
                    action=action,
                    target_id=target_id,
                    reason=(reason or "failed")[:120],
                    screen_version=screen_version,
                )
            )
            self.recovery.replan_count += 1

    def verify_requirement(
        self, req_id: str, evidence: list[str], screen_version: int
    ) -> bool:
        clean_ev = [scrub_sensitive_text(e, max_len=160) for e in evidence if e and e.strip()]
        if not clean_ev:
            return False
        for req in self.task.requirements:
            if req.req_id == req_id and not req.is_constraint:
                req.status = "verified"
                req.evidence = clean_ev[:8]
                req.verified_at_screen_ver = screen_version
                self.working.active_requirement_id = self._next_open_requirement_id()
                self.save_checkpoint(f"verified:{req_id}")
                return True
        return False

    def reconcile_with_observation(self, obs: ScreenObservationMessage) -> list[str]:
        """Automatically verify requirements backed by concrete visible evidence on obs."""
        if not self.task.requirements or obs.sensitiveDetected:
            return []
        newly_verified: list[str] = []
        app_blob = f"{obs.appLabel or ''} {obs.appPackage} {obs.screenTitle or ''}".lower()
        visible_els = [el for el in obs.elements if el.visible and not el.sensitiveRedacted]
        el_blobs = [
            (
                el,
                " ".join(p for p in (el.text, el.contentDescription) if p).strip().lower(),
            )
            for el in visible_els
        ]

        for req in self.task.requirements:
            if req.is_constraint or req.status == "verified":
                continue
            target = (req.target_value or "").strip().lower()
            if req.kind == "open_app" and target:
                norm_target = target.replace("google ", "").replace(" ", "")
                if norm_target and (
                    norm_target in app_blob.replace(" ", "")
                    or target in app_blob
                ):
                    req.status = "verified"
                    req.evidence = [f"app={obs.appPackage}"]
                    req.verified_at_screen_ver = obs.screenVersion
                    newly_verified.append(req.req_id)
            elif req.kind in ("destination", "origin") and target:
                tokens = [t for t in re.split(r"[\s,]+", target) if len(t) >= 3]
                matched_el = next(
                    (
                        el
                        for el, blob in el_blobs
                        if tokens and all(tok in blob for tok in tokens)
                    ),
                    None,
                )
                if matched_el is not None:
                    req.status = "verified"
                    req.evidence = [f"{matched_el.id}:{scrub_sensitive_text(matched_el.text or matched_el.contentDescription, max_len=60)}"]
                    req.verified_at_screen_ver = obs.screenVersion
                    newly_verified.append(req.req_id)
            elif req.kind == "mode" and target:
                mode_words = (
                    ("walk", "walking")
                    if "walk" in target
                    else ("drive", "driving", "car")
                    if "driv" in target
                    else ("transit", "metro", "bus", "train")
                )
                matched_tab = next(
                    (
                        el
                        for el, blob in el_blobs
                        if el.selected is True and any(w in blob for w in mode_words)
                    ),
                    None,
                )
                if matched_tab is not None:
                    req.status = "verified"
                    req.evidence = [f"{matched_tab.id}:selected"]
                    req.verified_at_screen_ver = obs.screenVersion
                    newly_verified.append(req.req_id)
            elif req.kind == "toggle" and ":" in target:
                name_part, want_part = target.split(":", 1)
                want_checked = want_part == "on"
                matched_sw = next(
                    (
                        el
                        for el, blob in el_blobs
                        if el.role in ("switch", "checkbox", "radio", "list_item", "button")
                        and name_part in blob
                        and (el.checked is want_checked or (want_checked and el.selected is True))
                    ),
                    None,
                )
                if matched_sw is not None:
                    req.status = "verified"
                    req.evidence = [f"{matched_sw.id}:checked={want_checked}"]
                    req.verified_at_screen_ver = obs.screenVersion
                    newly_verified.append(req.req_id)
            elif req.kind == "display":
                # Verified only when both any origin/dest/mode requirements are already verified
                # and a route/duration/distance or start button is visible.
                deps = [
                    r
                    for r in self.task.requirements
                    if r.kind in ("destination", "origin", "mode") and not r.is_constraint
                ]
                deps_ok = all(r.status == "verified" for r in deps)
                route_el = next(
                    (
                        el
                        for el, blob in el_blobs
                        if re.search(r"\b\d+\s*(?:min|hr|km|m)\b|start|preview\s+route", blob)
                    ),
                    None,
                )
                if deps_ok and route_el is not None:
                    req.status = "verified"
                    req.evidence = [f"{route_el.id}:route_visible"]
                    req.verified_at_screen_ver = obs.screenVersion
                    newly_verified.append(req.req_id)

        self.working.active_requirement_id = self._next_open_requirement_id()
        if newly_verified:
            self.save_checkpoint(f"reconciled:{','.join(newly_verified)}")
        return newly_verified

    def can_complete(
        self, obs_evidence: list[str] | None = None
    ) -> tuple[bool, list[str]]:
        """Independent completion gate preventing premature completion claims."""
        if not self.task.requirements:
            return bool(obs_evidence), ([] if obs_evidence else ["Verified screen evidence"])
        # Single-generic tasks (or compound tasks where all non-generic requirements
        # like open_app are already verified) can complete when planner supplies concrete evidence.
        non_constraints = [r for r in self.task.requirements if not r.is_constraint]
        non_generic_unmet = [
            r.description
            for r in non_constraints
            if r.kind != "generic" and r.status != "verified"
        ]
        has_generic = any(r.kind == "generic" for r in non_constraints)
        if has_generic and not non_generic_unmet and bool(obs_evidence):
            return True, []
        missing = [
            r.description
            for r in non_constraints
            if r.status != "verified"
        ]
        return len(missing) == 0, missing

    def apply_user_correction(self, correction_text: str) -> list[str]:
        """Selectively invalidate/update only affected requirements, keeping verified unrelated ones."""
        safe = scrub_sensitive_text(correction_text, max_len=240)
        if not safe:
            return []
        self.conversation.user_corrections.append(safe)
        self.recovery.replan_count += 1
        low = safe.lower()
        affected: list[str] = []

        val_match = _CORRECTION_VALUE_RE.search(safe)
        new_val = (
            next((g for g in val_match.groups() if g), "").strip(" ,.")
            if val_match
            else ""
        )

        target_kinds: set[str] = set()
        if any(k in low for k in ("start", "origin", "from ")):
            target_kinds.update({"origin", "display"})
        if any(k in low for k in ("destination", "drop", "where to", "go to")):
            target_kinds.update({"destination", "display"})
        if any(k in low for k in ("walk", "driv", "transit", "bus", "metro", "car", "mode")):
            target_kinds.update({"mode", "display"})
        if not target_kinds:
            # Invalidate last non-open_app requirement to stay conservative.
            open_reqs = [r for r in self.task.requirements if not r.is_constraint and r.kind != "open_app"]
            if open_reqs:
                last_r = open_reqs[-1]
                last_r.status = "invalidated"
                last_r.evidence = []
                last_r.verified_at_screen_ver = None
                if new_val:
                    last_r.target_value = new_val
                    last_r.description = f"Updated: {new_val}"
                affected.append(last_r.req_id)
        else:
            for req in self.task.requirements:
                if req.is_constraint or req.kind not in target_kinds:
                    continue
                req.status = "invalidated"
                req.evidence = []
                req.verified_at_screen_ver = None
                if req.kind in ("origin", "destination") and new_val:
                    req.target_value = new_val
                    label = "starting location" if req.kind == "origin" else "destination"
                    req.description = f"Set {label} to {new_val}"
                elif req.kind == "mode":
                    if _WALKING_RE.search(safe):
                        req.target_value = "walking"
                        req.description = "Select walking directions"
                    elif _DRIVING_RE.search(safe):
                        req.target_value = "driving"
                        req.description = "Select driving directions"
                    elif _TRANSIT_RE.search(safe):
                        req.target_value = "transit"
                        req.description = "Select transit directions"
                affected.append(req.req_id)

        self.working.active_requirement_id = self._next_open_requirement_id()
        self.save_checkpoint(f"correction:{','.join(affected)}")
        return affected

    def summarize_remaining(self, locale: str = "en-IN") -> str:
        _ = locale
        pending = [
            r.description
            for r in self.task.requirements
            if not r.is_constraint and r.status != "verified"
        ]
        if not pending:
            return "All requested steps are complete."
        if len(pending) == 1:
            return f"One step left: {pending[0]}."
        return f"{len(pending)} steps left: " + "; ".join(pending[:4]) + "."

    def save_checkpoint(self, reason: str) -> None:
        self.recovery.checkpoints.append(
            {
                "reason": reason[:64],
                "screen_version": self.working.current_screen_version,
                "verified_ids": [
                    r.req_id for r in self.task.requirements if r.status == "verified"
                ],
            }
        )

    def export_safe_checkpoint(self) -> dict[str, Any]:
        """Export zero-PII checkpoint safe for reconnect / Gemini session reset."""
        return {
            "task_id": self.task.task_id,
            "original_intent": scrub_sensitive_text(self.task.original_intent, max_len=400),
            "locale": self.task.locale,
            "goal_rev": self.task.goal_rev,
            "requirements": [
                {
                    **asdict(r),
                    "description": scrub_sensitive_text(r.description, max_len=160),
                    "target_value": scrub_sensitive_text(r.target_value, max_len=120)
                    if r.target_value
                    else None,
                    "evidence": [scrub_sensitive_text(e, max_len=120) for e in r.evidence],
                }
                for r in self.task.requirements
            ],
            "user_corrections": [
                scrub_sensitive_text(c, max_len=160)
                for c in list(self.conversation.user_corrections)[-8:]
            ],
            "last_screen_version": self.working.current_screen_version,
            "execution_mode": self.working.execution_mode,
            "replan_count": self.recovery.replan_count,
        }

    def restore_from_checkpoint(self, data: dict[str, Any]) -> bool:
        intent = scrub_sensitive_text(str(data.get("original_intent") or ""), max_len=400)
        if not intent:
            return False
        raw_reqs = data.get("requirements") or []
        restored_reqs: list[TaskRequirement] = []
        for item in raw_reqs:
            if not isinstance(item, dict) or not item.get("req_id"):
                continue
            status = str(item.get("status") or "pending")
            if status not in ("pending", "in_progress", "verified", "invalidated"):
                status = "pending"
            restored_reqs.append(
                TaskRequirement(
                    req_id=str(item["req_id"]),
                    kind=str(item.get("kind") or "generic"),
                    description=scrub_sensitive_text(str(item.get("description") or ""), max_len=160),
                    target_value=(
                        scrub_sensitive_text(str(item["target_value"]), max_len=120)
                        if item.get("target_value")
                        else None
                    ),
                    status=status,  # type: ignore[arg-type]
                    evidence=[
                        scrub_sensitive_text(str(e), max_len=120)
                        for e in (item.get("evidence") or [])
                    ],
                    verified_at_screen_ver=item.get("verified_at_screen_ver"),
                    is_constraint=bool(item.get("is_constraint", False)),
                )
            )
        self.task = TaskMemoryLayer(
            task_id=str(data.get("task_id") or f"task_{uuid.uuid4().hex[:10]}"),
            original_intent=intent,
            locale=str(data.get("locale") or "en-IN"),
            goal_rev=int(data.get("goal_rev") or 0),
            requirements=restored_reqs,
        )
        self.working.execution_mode = str(data.get("execution_mode") or "guide")
        self.working.current_screen_version = int(data.get("last_screen_version") or 0)
        self.working.active_requirement_id = self._next_open_requirement_id()
        self.recovery.replan_count = int(data.get("replan_count") or 0)
        self.conversation.user_corrections.clear()
        for c in (data.get("user_corrections") or [])[-MAX_CONVERSATION_NOTES:]:
            self.conversation.user_corrections.append(scrub_sensitive_text(str(c), max_len=160))
        return True

    def to_planner_context(self) -> str:
        if not self.task.requirements:
            return ""
        lines: list[str] = ["task_requirements:"]
        for req in self.task.requirements:
            tag = "constraint" if req.is_constraint else req.status
            lines.append(f"- {req.req_id} [{tag}] {req.description}")
        if self.conversation.user_corrections:
            lines.append(
                "user_corrections: " + " | ".join(list(self.conversation.user_corrections)[-3:])
            )
        if self.conversation.notes:
            recent_notes = [
                scrub_sensitive_text(note)
                for note in list(self.conversation.notes)[-4:]
            ]
            recent_notes = [note for note in recent_notes if note]
            if recent_notes:
                lines.append("recent_user_notes: " + " | ".join(recent_notes))
        return "\n".join(lines)
