import React from "react";
import { Button, Input } from "../ui";
import type { ClockAction, ClockState } from "../../clock/clockReducer";
import type { UiStrings } from "../../languages";
import { SimulatedClock } from "../SimulatedClock";
import {
  SIMULATED_APPS,
  SIMULATED_CONTACTS,
  SIMULATED_PHOTOS,
  SIMULATED_PLACES,
  SIMULATED_PRODUCTS,
  type MultiAppAction,
  type MultiAppState,
  type SimulatedAppId,
} from "../../simulator/multiAppSimulator";
import {
  AlarmIcon,
  ArrowLeftIcon,
  BagIcon,
  BluetoothIcon,
  CalendarIcon,
  ImageIcon,
  LockIcon,
  MapPinIcon,
  PhoneIcon,
  SettingsIcon,
  TextSizeIcon,
  WifiIcon,
} from "./Icons";
import { PrivacyModeScreen } from "./PrivacyModeScreen";

interface MultiAppPhoneProps {
  multiState: MultiAppState;
  clockState: ClockState;
  strings: UiStrings;
  onMultiAction: (action: MultiAppAction) => void;
  onClockAction: (action: ClockAction) => void;
  onResumeFromPrivacy: () => void;
  highlightedElementId?: string | null;
  visibleAppIds?: readonly SimulatedAppId[];
}

function renderAppIcon(id: SimulatedAppId) {
  switch (id) {
    case "clock":
      return <AlarmIcon size={15} />;
    case "settings":
      return <SettingsIcon size={15} />;
    case "contacts":
      return <PhoneIcon size={15} />;
    case "calendar":
      return <CalendarIcon size={15} />;
    case "gallery":
      return <ImageIcon size={15} />;
    case "maps":
      return <MapPinIcon size={15} />;
    case "shopping":
      return <BagIcon size={15} />;
    case "banking":
      return <LockIcon size={15} />;
  }
}

export const MultiAppPhone: React.FC<MultiAppPhoneProps> = ({
  multiState,
  clockState,
  strings,
  onMultiAction,
  onClockAction,
  onResumeFromPrivacy,
  highlightedElementId,
  visibleAppIds,
}) => {
  const isHighlighted = (id: string) => highlightedElementId === id;
  const appsToShow = visibleAppIds
    ? SIMULATED_APPS.filter((app) => visibleAppIds.includes(app.id))
    : SIMULATED_APPS;

  return (
    <div className="phone-simulator-wrap" data-testid="multi-app-simulator">
      <div className="app-switcher-bar" role="tablist" aria-label="Simulated phone apps">
        {appsToShow.map((app) => {
          const active = multiState.activeApp === app.id;
          return (
            <button
              key={app.id}
              type="button"
              role="tab"
              aria-selected={active}
              className={`app-switcher-chip ${active ? "is-active" : ""} ${
                app.sensitive ? "is-sensitive" : ""
              }`}
              onClick={() => onMultiAction({ type: "SWITCH_APP", app: app.id })}
              data-testid={`switch-app-${app.id}`}
            >
              {renderAppIcon(app.id)}
              <span>{app.label}</span>
            </button>
          );
        })}
      </div>

      {multiState.activeApp === "clock" && (
        <SimulatedClock
          state={clockState}
          strings={strings}
          onAction={onClockAction}
        />
      )}

      {multiState.activeApp === "banking" && (
        <PrivacyModeScreen
          reason="Banking / UPI screen detected. Guidance paused so your PIN, OTP, and balances stay completely private."
          onResumeSafely={onResumeFromPrivacy}
          onLeaveSensitiveApp={() => onMultiAction({ type: "SWITCH_APP", app: "settings" })}
        />
      )}

      {multiState.activeApp === "settings" && (
        <section
          className="clock-card sim-app-card"
          data-saathi-app="com.android.settings"
          data-testid="sim-app-settings"
        >
          <header className="sim-app-header">
            <div className="clock-bezel-notch" aria-hidden="true" />
            {multiState.settings.displaySubpage ? (
              <div className="sim-subhead">
                <button
                  type="button"
                  className={`btn-icon ${isHighlighted("el_settings_back") ? "is-v2-highlighted" : ""}`}
                  aria-label="Back to Settings"
                  data-saathi-id="el_settings_back"
                  onClick={() => onMultiAction({ type: "OPEN_DISPLAY_SETTINGS", open: false })}
                >
                  <ArrowLeftIcon size={18} />
                </button>
                <h2 className="sim-app-title">Display & text size</h2>
              </div>
            ) : (
              <>
                <span className="demo-badge">SIMULATED PHONE · SETTINGS</span>
                <h2 className="sim-app-title">Settings</h2>
              </>
            )}
          </header>

          {!multiState.settings.displaySubpage ? (
            <div className="sim-list">
              <div className="sim-row">
                <div className="sim-row-lead">
                  <span className="sim-row-icon"><BluetoothIcon size={18} /></span>
                  <div>
                    <div className="sim-row-title">Bluetooth</div>
                    <div className="sim-row-sub">
                      {multiState.settings.bluetoothEnabled ? "On · Ready to pair" : "Off"}
                    </div>
                  </div>
                </div>
                <button
                  type="button"
                  role="switch"
                  aria-checked={multiState.settings.bluetoothEnabled}
                  aria-label="Bluetooth"
                  className={`switch-btn ${multiState.settings.bluetoothEnabled ? "is-on" : "is-off"} ${
                    isHighlighted("el_bluetooth_switch") ? "is-v2-highlighted" : ""
                  }`}
                  data-saathi-id="el_bluetooth_switch"
                  data-testid="sim-bluetooth-switch"
                  onClick={() => onMultiAction({ type: "TOGGLE_BLUETOOTH" })}
                >
                  <span className="switch-thumb" aria-hidden="true" />
                </button>
              </div>

              <div className="sim-row">
                <div className="sim-row-lead">
                  <span className="sim-row-icon"><WifiIcon size={18} /></span>
                  <div>
                    <div className="sim-row-title">Wi-Fi</div>
                    <div className="sim-row-sub">
                      {multiState.settings.wifiEnabled ? "Connected" : "Off"}
                    </div>
                  </div>
                </div>
                <button
                  type="button"
                  role="switch"
                  aria-checked={multiState.settings.wifiEnabled}
                  aria-label="Wi-Fi"
                  className={`switch-btn ${multiState.settings.wifiEnabled ? "is-on" : "is-off"} ${
                    isHighlighted("el_wifi_switch") ? "is-v2-highlighted" : ""
                  }`}
                  data-saathi-id="el_wifi_switch"
                  data-testid="sim-wifi-switch"
                  onClick={() => onMultiAction({ type: "TOGGLE_WIFI" })}
                >
                  <span className="switch-thumb" aria-hidden="true" />
                </button>
              </div>

              <button
                type="button"
                className={`sim-row sim-row-btn ${
                  isHighlighted("el_display_row") ? "is-v2-highlighted" : ""
                }`}
                data-saathi-id="el_display_row"
                onClick={() => onMultiAction({ type: "OPEN_DISPLAY_SETTINGS", open: true })}
                data-testid="sim-display-row"
              >
                <div className="sim-row-lead">
                  <span className="sim-row-icon"><TextSizeIcon size={18} /></span>
                  <div>
                    <div className="sim-row-title">Display & text size</div>
                    <div className="sim-row-sub">
                      Current: {multiState.settings.textSizePercent}%
                    </div>
                  </div>
                </div>
                <span className="sim-row-chevron" aria-hidden="true">›</span>
              </button>
            </div>
          ) : (
            <div className="sim-subpage-body">
              <p className="muted-note">Choose a comfortable reading size for this phone.</p>
              <div className="sim-chip-row">
                {([100, 125, 150, 200] as const).map((pct) => (
                  <button
                    key={pct}
                    type="button"
                    className={`choice-pill ${
                      multiState.settings.textSizePercent === pct ? "is-selected" : ""
                    } ${isHighlighted(`el_text_size_${pct}`) ? "is-v2-highlighted" : ""}`}
                    aria-pressed={multiState.settings.textSizePercent === pct}
                    data-saathi-id={`el_text_size_${pct}`}
                    onClick={() => onMultiAction({ type: "SET_TEXT_SIZE", percent: pct })}
                    data-testid={`sim-text-size-${pct}`}
                  >
                    {pct}%
                  </button>
                ))}
              </div>
              <div
                className="sim-preview-card"
                style={{ fontSize: `${(multiState.settings.textSizePercent / 100) * 1}rem` }}
              >
                Sample phone text — easy to read at {multiState.settings.textSizePercent}%.
              </div>
            </div>
          )}
        </section>
      )}

      {multiState.activeApp === "contacts" && (
        <section
          className="clock-card sim-app-card"
          data-saathi-app="com.google.android.contacts"
          data-testid="sim-app-contacts"
        >
          <header className="sim-app-header">
            <div className="clock-bezel-notch" aria-hidden="true" />
            <span className="demo-badge">SIMULATED PHONE · CONTACTS</span>
            <h2 className="sim-app-title">Contacts</h2>
          </header>
          <div
            className={isHighlighted("el_contact_search") ? "is-v2-highlighted" : undefined}
            data-saathi-id="el_contact_search"
          >
            <Input
              type="search"
              search
              clearable
              onClear={() => onMultiAction({ type: "SET_CONTACT_SEARCH", query: "" })}
              clearLabel="Clear contact search"
              className="sim-search"
              placeholder="Search family or clinic"
              value={multiState.contacts.searchQuery}
              onChange={(e) =>
                onMultiAction({ type: "SET_CONTACT_SEARCH", query: e.target.value })
              }
            />
          </div>
          <div className="sim-list">
            {SIMULATED_CONTACTS.filter((c) =>
              c.name.toLowerCase().includes(multiState.contacts.searchQuery.toLowerCase())
            ).map((c) => (
              <button
                key={c.id}
                type="button"
                className={`sim-row sim-row-btn ${
                  multiState.contacts.selectedContactId === c.id ? "is-selected" : ""
                } ${isHighlighted(`el_contact_${c.id}`) ? "is-v2-highlighted" : ""}`}
                data-saathi-id={`el_contact_${c.id}`}
                onClick={() => onMultiAction({ type: "SELECT_CONTACT", id: c.id })}
              >
                <div className="sim-row-lead">
                  <span className="sim-avatar">{c.name[0]}</span>
                  <div>
                    <div className="sim-row-title">{c.name}</div>
                    <div className="sim-row-sub">{c.relation}</div>
                  </div>
                </div>
                <PhoneIcon size={17} />
              </button>
            ))}
          </div>
        </section>
      )}

      {multiState.activeApp === "calendar" && (
        <section
          className="clock-card sim-app-card"
          data-saathi-app="com.google.android.calendar"
          data-testid="sim-app-calendar"
        >
          <header className="sim-app-header">
            <div className="clock-bezel-notch" aria-hidden="true" />
            <span className="demo-badge">SIMULATED PHONE · CALENDAR</span>
            <h2 className="sim-app-title">Calendar</h2>
          </header>
          <div className="sim-chip-row">
            {["Mon", "Tue", "Wed", "Thu", "Fri"].map((day) => (
              <button
                key={day}
                type="button"
                className={`choice-pill ${
                  multiState.calendar.selectedDay === day ? "is-selected" : ""
                } ${isHighlighted(`el_cal_${day.toLowerCase()}`) ? "is-v2-highlighted" : ""}`}
                data-saathi-id={`el_cal_${day.toLowerCase()}`}
                onClick={() => onMultiAction({ type: "SELECT_CALENDAR_DAY", day })}
              >
                {day}
              </button>
            ))}
          </div>
          <div className="sim-preview-card">
            <strong>{multiState.calendar.selectedDay}</strong>
            <p className="muted-note">
              {multiState.calendar.eventAdded
                ? "Evening walk reminder added for 5:30 PM."
                : "No reminders scheduled yet."}
            </p>
          </div>
          <Button
            variant="primary"
            size="md"
            fullWidth
            className={isHighlighted("el_cal_add_event") ? "is-v2-highlighted" : undefined}
            data-saathi-id="el_cal_add_event"
            onClick={() => onMultiAction({ type: "ADD_CALENDAR_EVENT" })}
          >
            New reminder
          </Button>
        </section>
      )}

      {multiState.activeApp === "gallery" && (
        <section
          className="clock-card sim-app-card"
          data-saathi-app="com.google.android.apps.photos"
          data-testid="sim-app-gallery"
        >
          <header className="sim-app-header">
            <div className="clock-bezel-notch" aria-hidden="true" />
            <span className="demo-badge">SIMULATED PHONE · GALLERY</span>
            <h2 className="sim-app-title">Gallery</h2>
          </header>
          <div className="sim-chip-row">
            {(["All", "Family", "Travel"] as const).map((album) => (
              <button
                key={album}
                type="button"
                className={`choice-pill ${
                  multiState.gallery.selectedAlbum === album ? "is-selected" : ""
                } ${isHighlighted(`el_album_${album.toLowerCase()}`) ? "is-v2-highlighted" : ""}`}
                data-saathi-id={`el_album_${album.toLowerCase()}`}
                onClick={() => onMultiAction({ type: "SELECT_ALBUM", album })}
              >
                {album}
              </button>
            ))}
          </div>
          <div className="sim-photo-grid">
            {SIMULATED_PHOTOS.filter(
              (p) =>
                multiState.gallery.selectedAlbum === "All" ||
                p.album === multiState.gallery.selectedAlbum
            ).map((p) => (
              <button
                key={p.id}
                type="button"
                className={`sim-photo-tile ${
                  multiState.gallery.selectedPhotoId === p.id ? "is-selected" : ""
                } ${isHighlighted(`el_photo_${p.id}`) ? "is-v2-highlighted" : ""}`}
                data-saathi-id={`el_photo_${p.id}`}
                onClick={() => onMultiAction({ type: "SELECT_PHOTO", id: p.id })}
              >
                <ImageIcon size={22} />
                <span className="sim-photo-label">{p.label}</span>
                <small>{p.date}</small>
              </button>
            ))}
          </div>
        </section>
      )}

      {multiState.activeApp === "maps" && (
        <section
          className="clock-card sim-app-card"
          data-saathi-app="com.google.android.apps.maps"
          data-testid="sim-app-maps"
        >
          <header className="sim-app-header">
            <div className="clock-bezel-notch" aria-hidden="true" />
            <span className="demo-badge">SIMULATED PHONE · MAPS</span>
            <h2 className="sim-app-title">Nearby places</h2>
          </header>
          <div
            className={isHighlighted("el_maps_search") ? "is-v2-highlighted" : undefined}
            data-saathi-id="el_maps_search"
          >
            <Input
              type="search"
              search
              clearable
              onClear={() => onMultiAction({ type: "SET_MAPS_SEARCH", query: "" })}
              clearLabel="Clear maps search"
              className="sim-search"
              placeholder="Search pharmacy, park, market"
              value={multiState.maps.searchQuery}
              onChange={(e) => onMultiAction({ type: "SET_MAPS_SEARCH", query: e.target.value })}
            />
          </div>
          <div className="sim-list">
            {SIMULATED_PLACES.filter((pl) =>
              pl.name.toLowerCase().includes(multiState.maps.searchQuery.toLowerCase())
            ).map((pl) => (
              <button
                key={pl.id}
                type="button"
                className={`sim-row sim-row-btn ${
                  multiState.maps.selectedPlace === pl.id ? "is-selected" : ""
                } ${isHighlighted(`el_place_${pl.id}`) ? "is-v2-highlighted" : ""}`}
                data-saathi-id={`el_place_${pl.id}`}
                onClick={() => onMultiAction({ type: "SELECT_PLACE", place: pl.id })}
              >
                <div className="sim-row-lead">
                  <span className="sim-row-icon"><MapPinIcon size={18} /></span>
                  <div>
                    <div className="sim-row-title">{pl.name}</div>
                    <div className="sim-row-sub">{pl.distance} away</div>
                  </div>
                </div>
                <span className="sim-row-chevron" aria-hidden="true">›</span>
              </button>
            ))}
          </div>
        </section>
      )}

      {multiState.activeApp === "shopping" && (
        <section
          className="clock-card sim-app-card"
          data-saathi-app="com.saathi.sim.shopping"
          data-testid="sim-app-shopping"
        >
          <header className="sim-app-header">
            <div className="clock-bezel-notch" aria-hidden="true" />
            <span className="demo-badge">SIMULATED PHONE · SHOPPING</span>
            <div className="sim-header-flex">
              <h2 className="sim-app-title">Groceries</h2>
              <span className="subtle-tag">Cart: {multiState.shopping.cartCount}</span>
            </div>
          </header>
          <div className="sim-list">
            {SIMULATED_PRODUCTS.map((pr) => (
              <div key={pr.id} className="sim-row">
                <div>
                  <div className="sim-row-title">{pr.name}</div>
                  <div className="sim-row-sub">Rs {pr.price}</div>
                </div>
                <Button
                  variant="secondary"
                  size="sm"
                  className={isHighlighted(`el_add_${pr.id}`) ? "is-v2-highlighted" : undefined}
                  data-saathi-id={`el_add_${pr.id}`}
                  onClick={() => onMultiAction({ type: "ADD_TO_CART", item: pr.name })}
                >
                  Add
                </Button>
              </div>
            ))}
          </div>
          {multiState.shopping.cartCount > 0 && (
            <Button
              variant="tertiary"
              size="sm"
              onClick={() => onMultiAction({ type: "CLEAR_CART" })}
            >
              Clear cart
            </Button>
          )}
        </section>
      )}
    </div>
  );
};
