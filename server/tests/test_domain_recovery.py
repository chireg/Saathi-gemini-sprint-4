"""Deterministic unit tests for Saathi domain recovery engine, fixtures, and languages."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.domain import (
    SaathiDomainState,
    compute_next_plan,
    compute_observation_hash,
    validate_highlight,
    verify_persisted_goal,
)
from app.gemini_adapter import parse_multilingual_intent
from app.languages import list_locales, resolve_locale
from app.protocol import (
    CANONICAL_DAYS,
    ControlsMessage,
    GoalSpec,
    WEEKDAYS,
    parse_client_dict,
)


FIXTURES_PATH = Path(__file__).resolve().parents[2] / "fixtures" / "wire_snapshots.json"


@pytest.fixture(scope="module")
def snapshots() -> dict[str, dict[str, object]]:
    data = json.loads(FIXTURES_PATH.read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return data


def _load_obs(snapshots: dict[str, dict[str, object]], name: str) -> ControlsMessage:
    parsed = parse_client_dict(snapshots[name])
    assert isinstance(parsed, ControlsMessage)
    return parsed


def test_all_wire_snapshots_strictly_validate(snapshots: dict[str, dict[str, object]]) -> None:
    expected = {
        "alarm_list",
        "timer",
        "alarm_edit_pm",
        "alarm_edit_am_daily",
        "repeat_all_days",
        "repeat_sunday_off",
        "repeat_wednesday_off",
        "duplicate_0630_alarms",
        "missing_checked_state",
        "disabled_saved_alarm",
        "verified_saved_weekdays_0630",
    }
    assert expected.issubset(snapshots.keys())
    for name in expected:
        obs = _load_obs(snapshots, name)
        assert obs.type == "controls"


def test_locale_registry_priority_and_experimental_rtl() -> None:
    locales = list_locales()
    by_code = {loc["code"]: loc for loc in locales}

    assert {"te-IN", "hi-IN", "en-IN"}.issubset(by_code.keys())
    assert by_code["te-IN"]["draftReviewPending"] is True
    assert by_code["hi-IN"]["draftReviewPending"] is True
    assert by_code["en-IN"]["draftReviewPending"] is False

    experimental = [loc for loc in locales if loc["tier"] == "experimental"]
    assert len(experimental) == 12
    assert by_code["ur-IN"]["direction"] == "rtl"
    assert by_code["sd-PK"]["direction"] == "rtl"
    assert all(loc["voiceStatus"] == "experimental" for loc in experimental)
    assert all(loc["uiTranslationStatus"] == "english_fallback" for loc in experimental)
    assert resolve_locale("unknown-XX").code == "en-IN"


def test_timer_wrong_turn_highlights_alarm_tab(snapshots: dict[str, dict[str, object]]) -> None:
    state = SaathiDomainState(locale="te-IN")
    state.update_goal(GoalSpec(hour24=6, minute=30, days=list(CANONICAL_DAYS)))
    obs = _load_obs(snapshots, "timer")
    plan = compute_next_plan(state, obs)
    assert plan.status == "active"
    assert plan.hint_key == "tap_alarm_tab"
    assert plan.highlight_control_id == "r2_tab_alarm"


def test_pm_to_am_preserves_digits(snapshots: dict[str, dict[str, object]]) -> None:
    state = SaathiDomainState(locale="en-IN")
    state.update_goal(GoalSpec(hour24=6, minute=30, days=list(CANONICAL_DAYS)))
    obs = _load_obs(snapshots, "alarm_edit_pm")
    plan = compute_next_plan(state, obs)
    assert plan.status == "active"
    assert plan.hint_key == "tap_am"
    assert plan.highlight_control_id == "r3_am"
    assert "6:30" in plan.hint_text


def test_daily_to_weekdays_preserves_0630_and_mixed_speech_does_not_switch() -> None:
    daily_goal = GoalSpec(hour24=6, minute=30, days=list(CANONICAL_DAYS))

    # English change without repeating time
    i1 = parse_multilingual_intent("actually weekdays only", daily_goal)
    assert i1.action == "goal" and i1.goal is not None
    assert (i1.goal.hour24, i1.goal.minute) == (6, 30)
    assert i1.goal.days == list(WEEKDAYS)

    # Hindi Devanagari phrase without repeating time
    i2 = parse_multilingual_intent("सप्ताह के दिन कर दो", daily_goal)
    assert i2.action == "goal" and i2.goal is not None
    assert (i2.goal.hour24, i2.goal.minute) == (6, 30)
    assert i2.goal.days == list(WEEKDAYS)

    # Telugu phrase without repeating time
    i3 = parse_multilingual_intent("వారం రోజులు మాత్రమే", daily_goal)
    assert i3.action == "goal" and i3.goal is not None
    assert (i3.goal.hour24, i3.goal.minute) == (6, 30)
    assert i3.goal.days == list(WEEKDAYS)

    # Mixed speech with English digits does NOT trigger language switch
    i4 = parse_multilingual_intent("సరే 6:30 AM daily పెట్టండి", None)
    assert i4.action == "goal" and i4.locale is None

    # Devanagari digits work
    i5 = parse_multilingual_intent("सुबह ६:३० रोज़", None)
    assert i5.action == "goal" and i5.goal is not None
    assert (i5.goal.hour24, i5.goal.minute) == (6, 30)
    assert i5.goal.days == list(CANONICAL_DAYS)

    # Explicit switch works
    i6 = parse_multilingual_intent("switch to Hindi please", daily_goal)
    assert i6.action == "language" and i6.locale == "hi-IN"

    i7 = parse_multilingual_intent("తెలుగులో చెప్పండి", daily_goal)
    assert i7.action == "language" and i7.locale == "te-IN"


def test_sunday_off_before_saturday_and_wednesday_restore(
    snapshots: dict[str, dict[str, object]],
) -> None:
    state = SaathiDomainState(locale="en-IN")
    state.update_goal(GoalSpec(hour24=6, minute=30, days=list(WEEKDAYS)))

    # From all days -> suggests turning off Sunday first
    p_all = compute_next_plan(state, _load_obs(snapshots, "repeat_all_days"))
    assert p_all.hint_key == "turn_off_SU"
    assert p_all.highlight_control_id == "r5_su"

    # Sunday already off -> accepts it and moves to Saturday
    p_sun = compute_next_plan(state, _load_obs(snapshots, "repeat_sunday_off"))
    assert p_sun.hint_key == "turn_off_SA"
    assert p_sun.highlight_control_id == "r6_sa"

    # Wednesday accidentally disabled -> restores Wednesday!
    p_wed = compute_next_plan(state, _load_obs(snapshots, "repeat_wednesday_off"))
    assert p_wed.hint_key == "turn_on_WE"
    assert p_wed.highlight_control_id == "r7_we"


def test_semantic_resolution_independent_of_clock_language() -> None:
    # Telugu UI labels on controls with identical semantic kinds
    obs = parse_client_dict(
        {
            "type": "controls",
            "screen": "timer",
            "screenRev": 4,
            "goalRev": 1,
            "guidanceRev": 1,
            "appId": "com.google.android.deskclock",
            "controls": [
                {"id": "x_native_1", "role": "tab", "kind": "tab_alarm", "label": "అలారం", "enabled": True, "visible": True},
                {"id": "x_native_2", "role": "tab", "kind": "tab_timer", "label": "టైమర్", "enabled": True, "visible": True},
            ],
            "persistedAlarms": [],
        }
    )
    assert isinstance(obs, ControlsMessage)
    state = SaathiDomainState(locale="hi-IN")
    state.update_goal(GoalSpec(hour24=6, minute=30, days=list(WEEKDAYS)))
    plan = compute_next_plan(state, obs)
    # Never translates control ID
    assert plan.highlight_control_id == "x_native_1"


def test_back_before_save_reopens_existing_alarm_without_duplicating() -> None:
    state = SaathiDomainState(locale="en-IN")
    state.update_goal(GoalSpec(hour24=6, minute=30, days=list(WEEKDAYS)))

    # User was editing an alarm
    edit_obs = parse_client_dict(
        {
            "type": "controls",
            "screen": "alarm_edit",
            "screenRev": 2,
            "goalRev": 1,
            "guidanceRev": 1,
            "appId": "saathi.web.sim_clock",
            "controls": [
                {"id": "r2_save", "role": "save", "kind": "save", "label": "Save"},
            ],
            "persistedAlarms": [],
        }
    )
    assert isinstance(edit_obs, ControlsMessage)
    state.record_observation(edit_obs)

    # User tapped Back before Save; persistedAlarms still has daily 06:30 alarm a1
    list_after_back = parse_client_dict(
        {
            "type": "controls",
            "screen": "alarm_list",
            "screenRev": 3,
            "goalRev": 1,
            "guidanceRev": 2,
            "appId": "saathi.web.sim_clock",
            "controls": [
                {"id": "r3_row_a1", "role": "alarm_row", "kind": "alarm_row", "label": "6:30 AM", "alarmId": "a1", "hour24": 6, "minute": 30, "days": list(CANONICAL_DAYS)},
                {"id": "r3_add", "role": "button", "kind": "add_alarm", "label": "Add alarm"},
            ],
            "persistedAlarms": [
                {"alarmId": "a1", "hour24": 6, "minute": 30, "days": list(CANONICAL_DAYS), "enabled": True, "daysKnown": True}
            ],
        }
    )
    assert isinstance(list_after_back, ControlsMessage)
    state.record_observation(list_after_back)
    plan = compute_next_plan(state, list_after_back)
    assert plan.hint_key == "tap_alarm_row"
    assert plan.highlight_control_id == "r3_row_a1"
    assert "duplicate" in plan.hint_text.lower()


def test_duplicate_0630_and_missing_checked_states_withhold_success(
    snapshots: dict[str, dict[str, object]],
) -> None:
    state = SaathiDomainState(locale="en-IN")
    state.update_goal(GoalSpec(hour24=6, minute=30, days=list(WEEKDAYS)))

    dup_obs = _load_obs(snapshots, "duplicate_0630_alarms")
    p_dup = compute_next_plan(state, dup_obs)
    assert p_dup.status == "clarify"
    assert p_dup.hint_key == "verify_duplicate"
    assert p_dup.highlight_control_id is None

    miss_obs = _load_obs(snapshots, "missing_checked_state")
    p_miss = compute_next_plan(state, miss_obs)
    assert p_miss.status == "clarify"
    assert p_miss.hint_key == "verify_missing_state"
    assert p_miss.highlight_control_id is None

    # Verify helper also withholds success when daysKnown=False
    v_status, _, _ = verify_persisted_goal(
        state.confirmed_goal, miss_obs.persistedAlarms  # type: ignore[arg-type]
    )
    assert v_status == "unknown_days"


def test_disabled_saved_alarm_then_verified_completion(
    snapshots: dict[str, dict[str, object]],
) -> None:
    state = SaathiDomainState(locale="en-IN")
    state.update_goal(GoalSpec(hour24=6, minute=30, days=list(WEEKDAYS)))

    dis_obs = _load_obs(snapshots, "disabled_saved_alarm")
    p_dis = compute_next_plan(state, dis_obs)
    assert p_dis.status == "active"
    assert p_dis.hint_key == "tap_enable_switch"
    assert p_dis.highlight_control_id == "r10_sw_a1"

    ver_obs = _load_obs(snapshots, "verified_saved_weekdays_0630")
    p_ver = compute_next_plan(state, ver_obs)
    assert p_ver.status == "completed"
    assert p_ver.highlight_control_id is None
    assert p_ver.verified_alarm is not None
    assert p_ver.verified_alarm.alarmId == "a1"
    assert p_ver.verified_alarm.enabled is True
    assert p_ver.verified_alarm.daysKnown is True
    assert p_ver.verified_alarm.days == list(WEEKDAYS)


def test_stuck_twice_and_missing_control_withdraws_ring(
    snapshots: dict[str, dict[str, object]],
) -> None:
    state = SaathiDomainState(locale="en-IN")
    state.update_goal(GoalSpec(hour24=6, minute=30, days=list(WEEKDAYS)))
    timer_obs = _load_obs(snapshots, "timer")

    p1 = compute_next_plan(state, timer_obs, is_progress=True)
    assert p1.status == "active"
    p2 = compute_next_plan(state, timer_obs, is_progress=False)
    assert p2.status == "active"
    p3 = compute_next_plan(state, timer_obs, is_progress=False)
    assert p3.status == "stuck"

    missing_obs = parse_client_dict(
        {
            "type": "controls",
            "screen": "alarm_list",
            "screenRev": 99,
            "goalRev": 1,
            "guidanceRev": 1,
            "appId": "saathi.web.sim_clock",
            "controls": [],
            "persistedAlarms": [],
        }
    )
    assert isinstance(missing_obs, ControlsMessage)
    p_miss = compute_next_plan(state, missing_obs)
    assert p_miss.status == "clarify"
    assert p_miss.highlight_control_id is None
    assert p_miss.clear_previous_highlight is True


def test_duplicate_hash_ignores_guidance_rev(
    snapshots: dict[str, dict[str, object]],
) -> None:
    obs1 = _load_obs(snapshots, "timer")
    obs2 = obs1.model_copy(update={"guidanceRev": obs1.guidanceRev + 5})
    assert compute_observation_hash(obs1) == compute_observation_hash(obs2)


def test_validate_highlight_checks_revisions_and_visibility(
    snapshots: dict[str, dict[str, object]],
) -> None:
    obs = _load_obs(snapshots, "timer")
    assert validate_highlight(obs, "r2_tab_alarm", 2, 1, 1, 1, 1) == (True, None)
    assert validate_highlight(obs, "r2_tab_alarm", 1, 1, 1, 1, 1) == (False, "stale_screen_rev")
    assert validate_highlight(obs, "r2_tab_alarm", 2, 0, 1, 1, 1) == (False, "stale_goal_rev")
    assert validate_highlight(obs, "r2_tab_alarm", 2, 1, 0, 1, 1) == (False, "stale_guidance_rev")
    assert validate_highlight(obs, "nonexistent", 2, 1, 1, 1, 1) == (False, "control_missing")


def test_all_15_languages_spoken_switches_and_mixed_speech_non_switching() -> None:
    goal = GoalSpec(hour24=6, minute=30, days=list(WEEKDAYS))

    # Every one of the 15 supported locales via English & native-script phrases
    switch_cases = [
        ("switch to English", "en-IN"),
        ("switch to Telugu", "te-IN"),
        ("తెలుగులో చెప్పండి", "te-IN"),
        ("speak in Hindi", "hi-IN"),
        ("हिन्दी में बोलो", "hi-IN"),
        ("switch to Tamil", "ta-IN"),
        ("தமிழில் பேசு", "ta-IN"),
        ("speak in Kannada", "kn-IN"),
        ("ಕನ್ನಡದಲ್ಲಿ", "kn-IN"),
        ("switch to Malayalam", "ml-IN"),
        ("മലയാളത്തിൽ", "ml-IN"),
        ("speak in Marathi", "mr-IN"),
        ("मराठीत बोला", "mr-IN"),
        ("speak in Bengali", "bn-IN"),
        ("বাংলায় বলুন", "bn-IN"),
        ("switch to Gujarati", "gu-IN"),
        ("ગુજરાતીમાં", "gu-IN"),
        ("speak in Punjabi", "pa-IN"),
        ("ਪੰਜਾਬੀ ਵਿੱਚ", "pa-IN"),
        ("Urdu please", "ur-IN"),
        ("اردو میں بولیں", "ur-IN"),
        ("switch to Odia", "or-IN"),
        ("ଓଡ଼ିଆରେ", "or-IN"),
        ("speak in Assamese", "as-IN"),
        ("অসমীয়াত", "as-IN"),
        ("switch to Nepali", "ne-NP"),
        ("नेपालीमा", "ne-NP"),
        ("Sindhi please", "sd-PK"),
        ("سنڌي ۾", "sd-PK"),
    ]
    seen_locales = set()
    for phrase, expected_locale in switch_cases:
        parsed = parse_multilingual_intent(phrase, goal)
        assert parsed.action == "language", f"Failed to detect switch for: {phrase}"
        assert parsed.locale == expected_locale
        seen_locales.add(expected_locale)
    assert len(seen_locales) == 15

    # Mixed speech alone MUST NEVER switch language
    mixed_phrases = [
        "6:30 AM weekdays set cheyyandi",
        "सुबह 6:30 AM weekdays alarm लगाओ",
        "சரி 6:30 AM weekdays",
        "अच्छा okay 6:30 daily",
    ]
    for phrase in mixed_phrases:
        parsed = parse_multilingual_intent(phrase, goal)
        assert parsed.action != "language", f"Mixed speech wrongly switched: {phrase}"

    # Verify all 15 locales carry onboarding & permission metadata
    locales = list_locales()
    assert len(locales) == 15
    for loc in locales:
        assert isinstance(loc["onboardingScript"], str) and loc["onboardingScript"]
        assert isinstance(loc["permissionAccessibilityText"], str) and loc["permissionAccessibilityText"]
        assert isinstance(loc["permissionMicText"], str) and loc["permissionMicText"]


def test_oneplus_clock_preset_repeat_chips_weekdays_and_daily() -> None:
    obs = parse_client_dict(
        {
            "type": "controls",
            "screen": "alarm_edit",
            "screenRev": 5,
            "goalRev": 1,
            "guidanceRev": 0,
            "appId": "com.oneplus.deskclock",
            "controls": [
                {"id": "op_wheel", "role": "time_hour", "kind": "hour_field", "label": "Time picker", "hour24": None, "minute": None},
                {"id": "op_once", "role": "checkbox", "kind": "repeat_open", "label": "Ring once", "checked": True},
                {"id": "op_weekdays", "role": "checkbox", "kind": "repeat_open", "label": "Weekdays", "checked": False},
                {"id": "op_daily", "role": "checkbox", "kind": "repeat_open", "label": "Every day", "checked": False},
                {"id": "op_done", "role": "save", "kind": "save", "label": "Done"},
            ],
            "persistedAlarms": [],
        }
    )
    assert isinstance(obs, ControlsMessage)

    # Weekdays goal -> highlights Weekdays preset chip with exact label
    st_wd = SaathiDomainState(locale="en-IN")
    st_wd.update_goal(GoalSpec(hour24=6, minute=30, days=list(WEEKDAYS)))
    p_wd = compute_next_plan(st_wd, obs)
    assert p_wd.status == "active"
    assert p_wd.hint_key == "tap_repeat"
    assert p_wd.highlight_control_id == "op_weekdays"
    assert p_wd.hint_text == "Tap Weekdays."

    # Daily goal -> highlights Every day preset chip with exact label
    st_daily = SaathiDomainState(locale="en-IN")
    st_daily.update_goal(GoalSpec(hour24=6, minute=30, days=list(CANONICAL_DAYS)))
    p_daily = compute_next_plan(st_daily, obs)
    assert p_daily.status == "active"
    assert p_daily.hint_key == "tap_repeat"
    assert p_daily.highlight_control_id == "op_daily"
    assert p_daily.hint_text == "Tap Every day."

    # Once Weekdays is checked -> highlights custom wheel first, then Done (save)
    obs_checked = parse_client_dict(
        {
            "type": "controls",
            "screen": "alarm_edit",
            "screenRev": 6,
            "goalRev": 1,
            "guidanceRev": 1,
            "appId": "com.oneplus.deskclock",
            "controls": [
                {"id": "op_wheel", "role": "time_hour", "kind": "hour_field", "label": "Time picker", "hour24": None, "minute": None},
                {"id": "op_once", "role": "checkbox", "kind": "repeat_open", "label": "Ring once", "checked": False},
                {"id": "op_weekdays", "role": "checkbox", "kind": "repeat_open", "label": "Weekdays", "checked": True},
                {"id": "op_daily", "role": "checkbox", "kind": "repeat_open", "label": "Every day", "checked": False},
                {"id": "op_done", "role": "save", "kind": "save", "label": "Done"},
            ],
            "persistedAlarms": [],
        }
    )
    assert isinstance(obs_checked, ControlsMessage)
    p_wheel = compute_next_plan(st_wd, obs_checked, is_progress=True)
    assert p_wheel.hint_key == "set_hour"
    assert p_wheel.highlight_control_id == "op_wheel"
    assert "time picker" in p_wheel.hint_text.lower()
    assert st_wd.time_wheel_guided_for_goal_rev == st_wd.goal_rev

    p_save = compute_next_plan(st_wd, obs_checked, is_progress=True)
    assert p_save.hint_key == "tap_save"
    assert p_save.highlight_control_id == "op_done"
    assert p_save.hint_text == "Tap Done to save your alarm."


def test_wrong_saved_time_on_alarm_list_highlights_wrong_row() -> None:
    # Case 1: Same 12-hour digits but wrong AM/PM (6:30 PM instead of 6:30 AM)
    st = SaathiDomainState(locale="en-IN")
    st.update_goal(GoalSpec(hour24=6, minute=30, days=list(WEEKDAYS)))
    obs_pm = parse_client_dict(
        {
            "type": "controls",
            "screen": "alarm_list",
            "screenRev": 1,
            "goalRev": 1,
            "guidanceRev": 0,
            "appId": "com.oneplus.deskclock",
            "controls": [
                {"id": "row_pm", "role": "alarm_row", "kind": "alarm_row", "label": "6:30 PM", "alarmId": "a_pm", "hour24": 18, "minute": 30},
                {"id": "btn_add", "role": "button", "kind": "add_alarm", "label": "Add alarm"},
            ],
            "persistedAlarms": [
                {"alarmId": "a_pm", "hour24": 18, "minute": 30, "days": list(WEEKDAYS), "enabled": True, "daysKnown": True},
            ],
        }
    )
    assert isinstance(obs_pm, ControlsMessage)
    p_pm = compute_next_plan(st, obs_pm)
    assert p_pm.status == "active"
    assert p_pm.hint_key == "wrong_saved_time"
    assert p_pm.highlight_control_id == "row_pm"
    assert "6:30 PM" in p_pm.hint_text and "6:30 AM" in p_pm.hint_text

    # Case 2: Newly added alarm after visiting edit screen with wrong time (7:15 AM)
    st2 = SaathiDomainState(locale="en-IN")
    st2.update_goal(GoalSpec(hour24=6, minute=30, days=list(WEEKDAYS)))
    obs_baseline = parse_client_dict(
        {
            "type": "controls",
            "screen": "alarm_list",
            "screenRev": 1,
            "goalRev": 1,
            "guidanceRev": 0,
            "appId": "com.oneplus.deskclock",
            "controls": [
                {"id": "row_old", "role": "alarm_row", "kind": "alarm_row", "label": "8:00 AM", "alarmId": "a_old", "hour24": 8, "minute": 0},
                {"id": "btn_add", "role": "button", "kind": "add_alarm", "label": "Add alarm"},
            ],
            "persistedAlarms": [
                {"alarmId": "a_old", "hour24": 8, "minute": 0, "days": list(WEEKDAYS), "enabled": True, "daysKnown": True},
            ],
        }
    )
    obs_edit = parse_client_dict(
        {
            "type": "controls",
            "screen": "alarm_edit",
            "screenRev": 2,
            "goalRev": 1,
            "guidanceRev": 1,
            "appId": "com.oneplus.deskclock",
            "controls": [{"id": "btn_save", "role": "save", "kind": "save", "label": "Done"}],
            "persistedAlarms": [],
        }
    )
    obs_new_wrong = parse_client_dict(
        {
            "type": "controls",
            "screen": "alarm_list",
            "screenRev": 3,
            "goalRev": 1,
            "guidanceRev": 2,
            "appId": "com.oneplus.deskclock",
            "controls": [
                {"id": "row_old", "role": "alarm_row", "kind": "alarm_row", "label": "8:00 AM", "alarmId": "a_old", "hour24": 8, "minute": 0},
                {"id": "row_new", "role": "alarm_row", "kind": "alarm_row", "label": "7:15 AM", "alarmId": "a_new", "hour24": 7, "minute": 15},
                {"id": "btn_add", "role": "button", "kind": "add_alarm", "label": "Add alarm"},
            ],
            "persistedAlarms": [
                {"alarmId": "a_old", "hour24": 8, "minute": 0, "days": list(WEEKDAYS), "enabled": True, "daysKnown": True},
                {"alarmId": "a_new", "hour24": 7, "minute": 15, "days": list(WEEKDAYS), "enabled": True, "daysKnown": True},
            ],
        }
    )
    assert isinstance(obs_baseline, ControlsMessage)
    assert isinstance(obs_edit, ControlsMessage)
    assert isinstance(obs_new_wrong, ControlsMessage)
    st2.record_observation(obs_baseline)
    st2.record_observation(obs_edit)
    st2.record_observation(obs_new_wrong)
    p_new = compute_next_plan(st2, obs_new_wrong)
    assert p_new.status == "active"
    assert p_new.hint_key == "wrong_saved_time"
    assert p_new.highlight_control_id == "row_new"
    assert "7:15 AM" in p_new.hint_text and "6:30 AM" in p_new.hint_text
