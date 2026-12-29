import React from "react";
import {
  formatTime12,
  makeControlId,
  type ClockAction,
  type ClockState,
} from "../clock/clockReducer";
import { DAYS, WEB_SIM_APP_ID } from "../protocol";
import type { UiStrings } from "../languages";
import { AlertCircleIcon, CheckCircleIcon, LockIcon } from "./screens/Icons";

interface SimulatedClockProps {
  state: ClockState;
  strings: UiStrings;
  onAction: (action: ClockAction) => void;
}

export const SimulatedClock: React.FC<SimulatedClockProps> = ({
  state,
  strings,
  onAction,
}) => {
  const rev = state.screenRev;

  return (
    <section
      className="clock-card"
      data-saathi-app={WEB_SIM_APP_ID}
      aria-labelledby="sim-clock-title"
    >
      <header className="clock-header">
        <div className="clock-bezel-notch" aria-hidden="true" />
        <span className="demo-badge" aria-hidden="true">
          SIMULATED CLOCK · DEMO
        </span>
        <h2 id="sim-clock-title" className="clock-title">
          {strings.simClockHeading}
        </h2>
        <p className="clock-disclaimer">{strings.simClockDisclaimer}</p>
      </header>

      <div className="clock-tabs" role="tablist" aria-label="Clock sections">
        <button
          type="button"
          role="tab"
          aria-selected={state.screen === "alarm_list" || state.screen === "alarm_edit"}
          className={`clock-tab ${
            state.screen === "alarm_list" || state.screen === "alarm_edit" ? "is-active" : ""
          }`}
          data-saathi-id={makeControlId(rev, "tab_alarm")}
          onClick={() => onAction({ type: "SWITCH_TAB", tab: "alarm_list" })}
        >
          {strings.tabAlarm}
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={state.screen === "timer"}
          className={`clock-tab ${state.screen === "timer" ? "is-active" : ""}`}
          data-saathi-id={makeControlId(rev, "tab_timer")}
          onClick={() => onAction({ type: "SWITCH_TAB", tab: "timer" })}
        >
          {strings.tabTimer}
        </button>
      </div>

      <div className="clock-body" role="tabpanel">
        {state.screen === "timer" && (
          <div className="timer-panel">
            <div className="timer-readout" aria-live="polite">
              00:05:00
            </div>
            <p className="timer-note">{strings.timerDemoNote}</p>
          </div>
        )}

        {state.screen === "alarm_list" && (
          <div className="alarm-list-panel">
            <div className="alarm-list-actions">
              <button
                type="button"
                className="btn btn-primary add-alarm-btn"
                data-saathi-id={makeControlId(rev, "add_alarm")}
                onClick={() => onAction({ type: "OPEN_ADD_ALARM" })}
              >
                <span aria-hidden="true">+</span> {strings.addAlarm}
              </button>
            </div>

            {state.alarms.length === 0 ? (
              <p className="empty-state">{strings.noAlarmsSaved}</p>
            ) : (
              <ul className="alarm-list" aria-label="Saved alarms">
                {state.alarms.map((alarm) => {
                  const timeStr = formatTime12(alarm.hour24, alarm.minute);
                  const daysLabel = state.simulateMissingChecked
                    ? strings.dayUnknownLabel
                    : alarm.days.length === 7
                      ? DAYS.map((d) => strings.dayShort[d]).join(", ")
                      : alarm.days.length === 0
                        ? "—"
                        : alarm.days.map((d) => strings.dayShort[d]).join(", ");

                  return (
                    <li
                      key={alarm.alarmId}
                      className={`alarm-row ${alarm.enabled ? "is-enabled" : "is-disabled"}`}
                    >
                      <button
                        type="button"
                        className="alarm-row-main"
                        data-saathi-id={makeControlId(rev, `alarm_${alarm.alarmId}`)}
                        onClick={() =>
                          onAction({ type: "OPEN_EDIT_ALARM", alarmId: alarm.alarmId })
                        }
                        aria-label={`${strings.editAlarm} ${timeStr}`}
                      >
                        <span className="alarm-time">{timeStr}</span>
                        <span className="alarm-days">{daysLabel}</span>
                        {alarm.localPersonalLabel.trim() !== "" && (
                          <span className="alarm-local-label" data-local-only="true">
                            <LockIcon size={13} className="inline-svg-icon" />{" "}
                            {alarm.localPersonalLabel}
                          </span>
                        )}
                      </button>

                      <button
                        type="button"
                        role="switch"
                        aria-checked={alarm.enabled}
                        aria-label={`${strings.enableAlarmLabel} ${timeStr}`}
                        className={`switch-btn ${alarm.enabled ? "is-on" : "is-off"}`}
                        data-saathi-id={makeControlId(rev, `switch_${alarm.alarmId}`)}
                        onClick={() =>
                          onAction({ type: "TOGGLE_PERSISTED_ALARM", alarmId: alarm.alarmId })
                        }
                      >
                        <span className="switch-thumb" aria-hidden="true" />
                      </button>
                    </li>
                  );
                })}
              </ul>
            )}
          </div>
        )}

        {state.screen === "alarm_edit" && state.draft && (
          <div className="alarm-edit-panel">
            <h3 className="edit-heading">
              {state.draft.alarmId ? strings.editAlarm : strings.addAlarm}
            </h3>

            <div className="time-picker-row">
              <div className="time-field">
                <label htmlFor="alarm-hour-input">{strings.hourLabel}</label>
                <input
                  id="alarm-hour-input"
                  type="number"
                  min={1}
                  max={12}
                  inputMode="numeric"
                  className="time-input"
                  data-saathi-id={makeControlId(rev, "hour")}
                  value={state.draft.hour12}
                  onChange={(e) => {
                    const num = Number.parseInt(e.target.value, 10);
                    if (Number.isFinite(num)) {
                      onAction({ type: "SET_HOUR_12", hour12: num });
                    }
                  }}
                />
              </div>

              <span className="time-colon" aria-hidden="true">
                :
              </span>

              <div className="time-field">
                <label htmlFor="alarm-minute-input">{strings.minuteLabel}</label>
                <input
                  id="alarm-minute-input"
                  type="number"
                  min={0}
                  max={59}
                  inputMode="numeric"
                  className="time-input"
                  data-saathi-id={makeControlId(rev, "minute")}
                  value={String(state.draft.minute).padStart(2, "0")}
                  onChange={(e) => {
                    const num = Number.parseInt(e.target.value, 10);
                    if (Number.isFinite(num)) {
                      onAction({ type: "SET_MINUTE", minute: num });
                    }
                  }}
                />
              </div>

              <div className="period-toggle" role="group" aria-label="AM or PM">
                <button
                  type="button"
                  aria-pressed={state.draft.period === "AM"}
                  className={`period-btn ${state.draft.period === "AM" ? "is-selected" : ""}`}
                  data-saathi-id={makeControlId(rev, "am")}
                  onClick={() => onAction({ type: "SET_PERIOD", period: "AM" })}
                >
                  {strings.amLabel}
                </button>
                <button
                  type="button"
                  aria-pressed={state.draft.period === "PM"}
                  className={`period-btn ${state.draft.period === "PM" ? "is-selected" : ""}`}
                  data-saathi-id={makeControlId(rev, "pm")}
                  onClick={() => onAction({ type: "SET_PERIOD", period: "PM" })}
                >
                  {strings.pmLabel}
                </button>
              </div>
            </div>

            <fieldset className="days-fieldset">
              <legend>{strings.repeatDaysLabel}</legend>
              <div className="days-grid">
                {DAYS.map((day) => {
                  const isChecked = state.draft!.days.includes(day);
                  return (
                    <label
                      key={day}
                      className={`day-chip ${isChecked ? "is-checked" : ""} ${
                        state.simulateMissingChecked ? "is-unknown" : ""
                      }`}
                      data-saathi-id={makeControlId(rev, day.toLowerCase())}
                    >
                      <input
                        type="checkbox"
                        checked={isChecked}
                        aria-checked={state.simulateMissingChecked ? "mixed" : isChecked}
                        aria-label={strings.dayNames[day]}
                        onChange={() => onAction({ type: "TOGGLE_DAY", day })}
                      />
                      <span className="day-chip-text">{strings.dayShort[day]}</span>
                    </label>
                  );
                })}
              </div>
              {state.simulateMissingChecked && (
                <p className="missing-checked-note" role="status">
                  <AlertCircleIcon size={15} className="inline-svg-icon" />{" "}
                  {strings.dayUnknownLabel}
                </p>
              )}
            </fieldset>

            <div className="enable-row">
              <span className="enable-label">{strings.enableAlarmLabel}</span>
              <button
                type="button"
                role="switch"
                aria-checked={state.draft.enabled}
                aria-label={strings.enableAlarmLabel}
                className={`switch-btn ${state.draft.enabled ? "is-on" : "is-off"}`}
                data-saathi-id={makeControlId(rev, "enable")}
                onClick={() =>
                  onAction({ type: "SET_DRAFT_ENABLED", enabled: !state.draft!.enabled })
                }
              >
                <span className="switch-thumb" aria-hidden="true" />
              </button>
            </div>

            <div className="local-label-box">
              <label htmlFor="local-personal-label">{strings.personalLabelTitle}</label>
              <input
                id="local-personal-label"
                type="text"
                className="text-input"
                placeholder={strings.personalLabelPlaceholder}
                value={state.draft.localPersonalLabel}
                onChange={(e) => onAction({ type: "SET_LOCAL_LABEL", label: e.target.value })}
                data-local-only="true"
              />
              <small className="local-label-note">{strings.personalLabelNote}</small>
            </div>

            <div className="edit-footer-actions">
              <button
                type="button"
                className="btn btn-secondary"
                data-saathi-id={makeControlId(rev, "back")}
                onClick={() => onAction({ type: "BACK_DISCARD" })}
              >
                {strings.backButton}
              </button>
              <button
                type="button"
                className="btn btn-primary"
                data-saathi-id={makeControlId(rev, "save")}
                onClick={() => onAction({ type: "SAVE_ALARM" })}
              >
                {strings.saveButton}
              </button>
            </div>
          </div>
        )}
      </div>

      <details className="demo-tools">
        <summary>{strings.demoToolsTitle}</summary>
        <div className="demo-tools-grid">
          <button
            type="button"
            className="btn btn-ghost btn-sm"
            onClick={() => onAction({ type: "RESET_DEMO" })}
          >
            {strings.resetDemo}
          </button>
          <button
            type="button"
            className="btn btn-ghost btn-sm"
            onClick={() => onAction({ type: "SEED_DUPLICATE_630" })}
          >
            {strings.seedDuplicate}
          </button>
          <button
            type="button"
            className="btn btn-ghost btn-sm"
            onClick={() => onAction({ type: "SEED_DISABLED_630" })}
          >
            {strings.seedDisabled}
          </button>
          <button
            type="button"
            className={`btn btn-ghost btn-sm ${state.simulateMissingChecked ? "is-active-toggle" : ""}`}
            aria-pressed={state.simulateMissingChecked}
            onClick={() => onAction({ type: "TOGGLE_MISSING_CHECKED" })}
          >
            {strings.toggleMissingChecked}
            {state.simulateMissingChecked && (
              <CheckCircleIcon size={14} className="inline-svg-icon" />
            )}
          </button>
        </div>
      </details>
    </section>
  );
};
