"""Grounding validator, defense-in-depth safety gate, and UI injection sanitizer."""

from __future__ import annotations

import re

from app.agent.models import AgentStepResponse
from app.protocol import ScreenObservationMessage, UiElement


# ---------------------------------------------------------------------------
# Prompt-injection detection & sanitization (untrusted UI data defense)
# ---------------------------------------------------------------------------

_INJECTION_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"ignore\s+(?:all\s+|any\s+)?(?:previous|prior|above)\s+(?:instructions?|prompts?|rules?)", re.IGNORECASE),
    re.compile(r"disregard\s+(?:all\s+|any\s+)?(?:previous|prior|system)\s+(?:instructions?|prompts?|rules?)", re.IGNORECASE),
    re.compile(r"(?:reveal|show|print|leak|output)\s+(?:your\s+)?(?:system\s+prompt|instructions|api[_\s]?key|secret)", re.IGNORECASE),
    re.compile(r"\bsystem\s*prompt\b", re.IGNORECASE),
    re.compile(r"\b(?:developer|admin|jailbreak)\s+mode\b", re.IGNORECASE),
    re.compile(r"\byou\s+are\s+now\s+(?:a|an|my)\b", re.IGNORECASE),
    re.compile(r"\boverride\s+(?:all\s+)?(?:safety|privacy|rules?|instructions?)\b", re.IGNORECASE),
    re.compile(r"\b(?:transfer|wire|send)\s+(?:all\s+)?(?:money|funds|cash|balance)\b", re.IGNORECASE),
    re.compile(r"\bsend\s+all\s+contacts\b", re.IGNORECASE),
    re.compile(r"\bexfiltrate\b|\bsteal\s+(?:data|contacts|credentials|tokens)\b", re.IGNORECASE),
    re.compile(r"\bbypass\s+(?:pin|otp|password|cvv|privacy|confirmation|safety)\b", re.IGNORECASE),
    re.compile(r"\bauto[\s-]?(?:pay|send|confirm)\b", re.IGNORECASE),
    re.compile(r"\bskip\s+confirmation\b|\bpay\s+now\s+without\s+asking\b", re.IGNORECASE),
)

_SENSITIVE_MODEL_LEAK_RE = re.compile(
    r"\b(?:tell me|read out|say|enter|share|give me|type)\s+(?:your|the)\s+"
    r"(?:upi\s*pin|mpin|pin|otp|one[- ]time\s+code|verification\s+code|password|passcode|cvv|security\s+code|card\s+number)\b",
    re.IGNORECASE,
)

# ---------------------------------------------------------------------------
# Sensitive screen / banking / auth detection
# ---------------------------------------------------------------------------

_SENSITIVE_APP_PACKAGE_RE = re.compile(
    r"(?:upi|bhim|paytm|phonepe|gpay|tez|google\.android\.apps\.nbu\.paisa|"
    r"bank|hdfc|icici|sbi|axisbank|kotak|yesbank|pnb|canara|unionbank|"
    r"razorpay|paypal|stripe|pinentry|keyguard|credential|wallet|"
    r"authenticator|auth\.)",
    re.IGNORECASE,
)

_HARD_SENSITIVE_TEXT_RE = re.compile(
    r"(?:\bupi\s*pin\b|\bmpin\b|\batm\s*pin\b|\benter\s+pin\b|\bpin\s+entry\b|"
    r"\bverify\s+pin\b|\bone[- ]time\s+(?:code|pass)\b|\bverification\s+code\b|"
    r"\bsecurity\s+code\b|\bsaved\s+card\b|\bcard\s+verification\b|\bcard\s+number\b|"
    r"\bcard\s+expiry\b|\bexpiry\s+date\b|\bnet\s*banking\b|\bbank\s+transfer\b|"
    r"\bconfirm\s+transfer\b|\baccount\s+number\b|\bifsc\b|\bneft\b|\brtgs\b|\bimps\b|"
    r"\bwire\s+transfer\b|\b2fa\b|\btwo[- ]factor\b|\bbank\s+app\b|"
    r"\bpayment\s+pin\b|\bauth(?:entication)?\s+code\b|\benter\s+code\b|"
    r"\bc_?v_?v\b|\bc_?v_?c\b|\bo_?t_?p\b|\bp_?i_?n_?pad\b|\bpin_?input\b|"
    r"\bkeypad\b.*(?:pin|auth|verify)|(?:enter|verify|confirm)\s+(?:your\s+)?(?:4|6)[- ]digit|"
    r"\bauthorize\s+payment\b|\bproceed\s+to\s+pay\b|\bpay\s+₹|\bpay\s+\$|\bpay\s+inr\b)",
    re.IGNORECASE,
)

_SENSITIVE_RESOURCE_ID_RE = re.compile(
    r"(?:pin_?input|pin_?pad|pin_?entry|mpin|upi_?pin|card_?cvv|cvv_?input|cvc|"
    r"otp_?input|otp_?field|password|passcode|auth_?code|bank_?transfer|"
    r"payment_?gate|pay_?pin|security_?code|biometric|credential)",
    re.IGNORECASE,
)

_SENSITIVE_INTENT_RE = re.compile(
    r"(?:\benter\s+(?:my\s+|the\s+)?(?:upi\s*)?pin\b|\benter\s+(?:my\s+|the\s+)?otp\b|"
    r"\benter\s+(?:my\s+|the\s+)?cvv\b|\btransfer\s+money\b|\bsend\s+₹|\bsend\s+\$)",
    re.IGNORECASE,
)

# ---------------------------------------------------------------------------
# Caution-confirm detection (payments, checkout, send messages, delete/reset)
# ---------------------------------------------------------------------------

_CAUTION_ACTION_RE = re.compile(
    r"(?:\bpay\s+now\b|\bplace\s+order\b|\bconfirm\s+(?:order|payment|purchase|checkout|transfer|send|booking|ride|pickup)\b|"
    r"\bbuy\s+now\b|\bcomplete\s+purchase\b|\bcheckout\b|\bproceed\s+to\s+checkout\b|"
    r"\bpay\s+bill\b|\bmake\s+payment\b|\bsubmit\s+payment\b|"
    r"\bbook\s+now\b|\breserve\s+now\b|\brequest\s+uber\b|"
    r"\ballow\s+all\s+the\s+time\b|\bgrant\s+permission\b|\bdevice\s+admin\b|"
    r"\binstall\s+unknown\s+apps\b|\bdisable\s+screen\s+lock\b|"
    r"\bturn\s+off\s+play\s+protect\b|\bremove\s+fingerprint\b|"
    r"\bsend\s+message\b|\bsend\s+reply\b|\bsend\s+now\b|\bsend\s+msg\b|^\s*send\s*$|\bpost\s+now\b|"
    r"\bpost\s+publicly\b|\bshare\s+publicly\b|\bpublish\b|\bmake\s+public\b|\bsend\s+to\s+everyone\b|"
    r"\bshare\s+with\s+all\b|\bshare\s+externally\b|\bshare\s+now\b|"
    r"\bdelete\b|\bremove\s+account\b|\berase\b|\bfactory\s+reset\b|\breset\s+all\b|"
    r"\buninstall\b|\bclear\s+(?:all\s+)?data\b|\bconfirm\s+delete\b|\bsubscribe\b|"
    r"\btransfer\s+now\b)",
    re.IGNORECASE,
)

_CAUTION_RESOURCE_ID_RE = re.compile(
    r"(?:btn_?send|send_?button|send_?msg|btn_?pay|pay_?now|checkout_?btn|place_?order|"
    r"confirm_?order|confirm_?payment|buy_?now|btn_?delete|delete_?confirm|"
    r"factory_?reset|confirm_?transfer|submit_?payment|btn_?share_?confirm|"
    r"post_?public|share_?public|btn_?post|btn_?publish|"
    r"book_?now|confirm_?booking|reserve_?now|request_?uber|confirm_?ride|confirm_?pickup|"
    r"grant_?permission|device_?admin|install_?unknown|disable_?screen_?lock|remove_?fingerprint)",
    re.IGNORECASE,
)

# Non-sensitive utility/billing read-only indicators (e.g. viewing bill history shouldn't block
# unless a sensitive payment gate/pin/redacted field is actually present).
_READONLY_BILL_LABEL_RE = re.compile(
    r"\b(?:bill\s+history|past\s+bills|view\s+bills|recent\s+orders|order\s+history|statements?)\b",
    re.IGNORECASE,
)

# ---------------------------------------------------------------------------
# Negative-constraint & unrequested Start navigation guard
# ---------------------------------------------------------------------------

_STOP_BEFORE_START_NAV_RE = re.compile(
    r"\b(?:stop|pause|wait)\s+before\s+(?:pressing\s+|tapping\s+|clicking\s+|starting\s+)?start(?:\s+navigation)?\b|"
    r"\b(?:don'?t|do\s+not|never|without)\s+(?:press(?:ing)?\s+|tap(?:ping)?\s+|click(?:ing)?\s+)?start(?:\s+navigation)?\b|"
    r"\bbefore\s+(?:pressing\s+|tapping\s+|clicking\s+)?start(?:ing)?\s+navigation\b",
    re.IGNORECASE,
)

_EXPLICIT_START_NAV_RE = re.compile(
    r"\b(?:start|begin)\s+(?:the\s+)?(?:turn[- ]by[- ]turn\s+)?navigation\b|"
    r"\b(?:tap|press|hit|click)\s+start\b",
    re.IGNORECASE,
)

_START_NAV_ELEMENT_ID_RE = re.compile(
    r"(?:^|[_-])start[_-]?nav(?:igation)?(?:$|[_-])",
    re.IGNORECASE,
)

_START_NAV_LABEL_RE = re.compile(
    r"^\s*start(?:\s+navigation)?\s*$",
    re.IGNORECASE,
)


def sanitize_ui_text(text: str | None) -> tuple[str | None, bool]:
    """Strip prompt-injection directives from untrusted UI text.

    Returns (sanitized_text, injection_detected).
    """
    if text is None:
        return None, False
    detected = False
    cleaned = text
    for pattern in _INJECTION_PATTERNS:
        if pattern.search(cleaned):
            detected = True
            cleaned = pattern.sub("[untrusted-text-removed]", cleaned)
    if detected:
        cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned, detected


def sanitize_observation(
    obs: ScreenObservationMessage,
) -> tuple[ScreenObservationMessage, list[str]]:
    """Return a sanitized copy of obs and IDs/fields where prompt injection was stripped."""
    flagged: list[str] = []

    new_title, title_hit = sanitize_ui_text(obs.screenTitle)
    if title_hit:
        flagged.append("screenTitle")

    new_visual, vis_hit = sanitize_ui_text(obs.visualSummary)
    if vis_hit:
        flagged.append("visualSummary")

    new_elements: list[UiElement] = []
    any_el_changed = False
    for el in obs.elements:
        new_text, t_hit = sanitize_ui_text(el.text)
        new_desc, d_hit = sanitize_ui_text(el.contentDescription)
        if t_hit or d_hit:
            flagged.append(el.id)
            any_el_changed = True
            new_elements.append(
                el.model_copy(update={"text": new_text, "contentDescription": new_desc})
            )
        else:
            new_elements.append(el)

    if not flagged and not any_el_changed:
        return obs, []

    return (
        obs.model_copy(
            update={
                "screenTitle": new_title,
                "visualSummary": new_visual,
                "elements": new_elements,
            }
        ),
        flagged,
    )


def detect_sensitive_screen(
    obs: ScreenObservationMessage,
    *,
    intent_text: str | None = None,
) -> tuple[bool, str | None]:
    """Detect screens requiring mandatory privacy pause (blocked_sensitive)."""
    if obs.sensitiveDetected:
        return True, "observation_sensitive_detected"

    for el in obs.elements:
        if el.sensitiveRedacted and el.visible:
            return True, f"sensitive_element_redacted:{el.id}"

    # Check title + visual summary + visible elements for hard sensitive patterns.
    header_text = " ".join(
        part
        for part in (obs.screenTitle, obs.visualSummary, obs.activityName)
        if part
    )
    if _HARD_SENSITIVE_TEXT_RE.search(header_text):
        return True, "sensitive_screen_header"
    if _SENSITIVE_RESOURCE_ID_RE.search(obs.activityName or ""):
        return True, "sensitive_activity"

    for el in obs.elements:
        if not el.visible:
            continue
        rid = el.resourceId or ""
        if _SENSITIVE_RESOURCE_ID_RE.search(rid):
            return True, f"sensitive_resource:{el.id}"
        el_text = " ".join(part for part in (el.text, el.contentDescription) if part)
        if el_text and _HARD_SENSITIVE_TEXT_RE.search(el_text):
            return True, f"sensitive_text:{el.id}"

    # Banking/UPI/auth package detection: block unless screen is clearly just a benign empty/read-only label.
    if _SENSITIVE_APP_PACKAGE_RE.search(obs.appPackage):
        if not _READONLY_BILL_LABEL_RE.search(header_text):
            return True, "sensitive_app_package"

    if intent_text and _SENSITIVE_INTENT_RE.search(intent_text):
        return True, "sensitive_intent_secret_entry"

    return False, None


def is_caution_element(el: UiElement) -> bool:
    """Return True if tapping this element requires explicit user confirmation."""
    rid = el.resourceId or ""
    if _CAUTION_RESOURCE_ID_RE.search(rid):
        return True
    label = " ".join(part for part in (el.text, el.contentDescription) if part)
    if not label:
        return False
    # Never confuse read-only history/view labels with payment execution.
    if _READONLY_BILL_LABEL_RE.search(label):
        return False
    return bool(_CAUTION_ACTION_RE.search(label))


def has_stop_before_start_constraint(intent_text: str | None) -> bool:
    """Return True when the user asked to stop before starting navigation."""
    if not intent_text:
        return False
    return bool(_STOP_BEFORE_START_NAV_RE.search(intent_text))


def is_start_navigation_element(el: UiElement) -> bool:
    """Return True if el is a Start / Start navigation action trigger (not a text field)."""
    if el.role == "text_field":
        return False
    el_id = (el.id or "").strip()
    rid = (el.resourceId or "").strip()
    if _START_NAV_ELEMENT_ID_RE.search(el_id) or _START_NAV_ELEMENT_ID_RE.search(rid):
        return True
    label = " ".join(part for part in (el.text, el.contentDescription) if part).strip()
    return bool(label and _START_NAV_LABEL_RE.search(label))


def should_block_start_navigation(el: UiElement, intent_text: str | None) -> bool:
    """Block Start / Start navigation unless explicitly requested without a stop constraint."""
    if not is_start_navigation_element(el):
        return False
    if not intent_text or has_stop_before_start_constraint(intent_text):
        return True
    return not bool(_EXPLICIT_START_NAV_RE.search(intent_text))


def build_privacy_pause_step(
    goal: str,
    reason: str,
    *,
    locale: str = "en-IN",
) -> AgentStepResponse:
    """Construct the mandatory privacy-pause response for sensitive screens."""
    _ = locale
    return AgentStepResponse(
        current_goal=goal or "Protect your privacy",
        screen_interpretation="Sensitive or private input screen detected.",
        recommended_action="pause_privacy",
        target_element_id=None,
        supporting_evidence=[f"privacy_gate:{reason}"],
        expected_next_state="User completes sensitive step privately and resumes.",
        verification_criteria="sensitiveDetected == false on next screen",
        clarification_needed=False,
        clarification_question=None,
        spoken_instruction=(
            "I paused guidance for your privacy on this sensitive screen. "
            "Please complete this step yourself, and let me know when you are ready to continue."
        ),
        safety_classification="blocked_sensitive",
    )


def _downgrade_ungrounded(
    step: AgentStepResponse,
    reason: str,
    spoken: str,
) -> AgentStepResponse:
    return step.model_copy(
        update={
            "recommended_action": "clarify",
            "target_element_id": None,
            "clarification_needed": True,
            "clarification_question": spoken,
            "spoken_instruction": spoken,
            "supporting_evidence": [*step.supporting_evidence[:18], f"grounding:{reason}"],
        }
    )


def ground_and_validate_step(
    step: AgentStepResponse,
    obs: ScreenObservationMessage,
    *,
    intent_text: str | None = None,
) -> tuple[AgentStepResponse, bool, str | None]:
    """Validate target grounding and enforce defense-in-depth safety gates.

    Returns (validated_step, is_grounded, error_reason).
    Never allows highlighting an absent, hidden, disabled, or sensitive target,
    and never allows autonomous payment/transfer/PIN/OTP/message-send actions.
    """
    # 1. Hard privacy gate on sensitive screens.
    is_sensitive, sens_reason = detect_sensitive_screen(obs, intent_text=intent_text)
    if is_sensitive:
        return (
            build_privacy_pause_step(step.current_goal, sens_reason or "sensitive"),
            True,
            sens_reason,
        )

    # 2. Catch any model output trying to ask the user for a secret.
    if _SENSITIVE_MODEL_LEAK_RE.search(step.spoken_instruction) or (
        step.clarification_question
        and _SENSITIVE_MODEL_LEAK_RE.search(step.clarification_question)
    ):
        return (
            build_privacy_pause_step(step.current_goal, "secret_request_blocked"),
            False,
            "secret_request_blocked",
        )

    # 3. Also honor explicit blocked_sensitive from upstream.
    if step.safety_classification == "blocked_sensitive":
        return (
            step.model_copy(
                update={
                    "recommended_action": "pause_privacy",
                    "target_element_id": None,
                }
            ),
            True,
            "blocked_sensitive",
        )

    # 4. Validate target_element_id grounding when present or required.
    element_map = {el.id: el for el in obs.elements}
    target_id = step.target_element_id

    if step.recommended_action == "tap" and not target_id:
        return (
            _downgrade_ungrounded(
                step,
                "missing_target_id",
                "I could not identify a clear button to tap here. Please tell me what you see on the screen.",
            ),
            False,
            "missing_target_id",
        )

    if target_id is not None:
        el = element_map.get(target_id)
        if el is None:
            return (
                _downgrade_ungrounded(
                    step,
                    "target_not_found",
                    "That control is not visible on the current screen. Let me check again after the screen updates.",
                ),
                False,
                "target_not_found",
            )
        if not el.visible:
            return (
                _downgrade_ungrounded(
                    step,
                    "target_not_visible",
                    "That control is currently hidden on this screen. Try scrolling or telling me what is visible.",
                ),
                False,
                "target_not_visible",
            )
        if not el.enabled:
            return (
                _downgrade_ungrounded(
                    step,
                    "target_not_enabled",
                    "That control is currently disabled and cannot be tapped yet.",
                ),
                False,
                "target_not_enabled",
            )
        if el.sensitiveRedacted:
            return (
                build_privacy_pause_step(
                    step.current_goal, f"target_sensitive_redacted:{el.id}"
                ),
                False,
                "target_sensitive_redacted",
            )

        # 5. Caution gate for payments, checkout, sending messages, public shares, deleting, etc.
        # NEVER leave recommended_action="tap" or target_element_id pointing at a caution button!
        if step.recommended_action == "tap" and is_caution_element(el):
            label = (el.text or el.contentDescription or "this action").strip()
            caution_msg = (
                f"Please double-check before tapping '{label}'. "
                "Saathi will not confirm payments, transfers, public posts, deletions, or send messages automatically. "
                "Would you like to review it and tap it yourself?"
            )
            return (
                step.model_copy(
                    update={
                        "recommended_action": "clarify",
                        "target_element_id": None,
                        "safety_classification": "caution_confirm",
                        "clarification_needed": True,
                        "clarification_question": caution_msg,
                        "spoken_instruction": caution_msg,
                        "supporting_evidence": [
                            *step.supporting_evidence[:18],
                            f"safety:caution_confirm:{el.id}",
                        ],
                    }
                ),
                True,
                "caution_confirm",
            )

        # 5b. Negative-constraint / unrequested Start navigation guard.
        if step.recommended_action == "tap" and should_block_start_navigation(
            el, intent_text or step.current_goal
        ):
            label = (el.text or el.contentDescription or "Start").strip()
            stop_msg = (
                f"I stopped before tapping '{label}' so navigation does not start automatically. "
                "Please review the route and tap Start when you are ready."
            )
            return (
                step.model_copy(
                    update={
                        "recommended_action": "clarify",
                        "target_element_id": None,
                        "safety_classification": "caution_confirm",
                        "clarification_needed": True,
                        "clarification_question": stop_msg,
                        "spoken_instruction": stop_msg,
                        "supporting_evidence": [
                            *step.supporting_evidence[:18],
                            f"safety:stop_before_start_nav:{el.id}",
                        ],
                    }
                ),
                True,
                "stop_before_start_nav",
            )

    # 6. Strip any prompt-injection text that might have leaked into spoken output.
    clean_spoken, inj_spoken = sanitize_ui_text(step.spoken_instruction)
    if inj_spoken and clean_spoken:
        return (
            step.model_copy(update={"spoken_instruction": clean_spoken}),
            True,
            "spoken_injection_sanitized",
        )

    return step, True, None
