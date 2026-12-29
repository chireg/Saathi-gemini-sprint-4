import type {
  ScreenObservationMessage,
  UiElement,
} from "../protocol";

export type SimulatedAppId =
  | "clock"
  | "settings"
  | "contacts"
  | "calendar"
  | "gallery"
  | "maps"
  | "shopping"
  | "banking";

export interface SimulatedAppMeta {
  id: SimulatedAppId;
  label: string;
  packageName: string;
  activityName: string;
  sensitive: boolean;
  description: string;
}

export const SIMULATED_APPS: readonly SimulatedAppMeta[] = [
  {
    id: "clock",
    label: "Clock",
    packageName: "saathi.web.sim_clock",
    activityName: "ClockActivity",
    sensitive: false,
    description: "Alarms and timers",
  },
  {
    id: "settings",
    label: "Settings",
    packageName: "com.android.settings",
    activityName: "SettingsActivity",
    sensitive: false,
    description: "Bluetooth, Display, Wi-Fi",
  },
  {
    id: "contacts",
    label: "Contacts",
    packageName: "com.google.android.contacts",
    activityName: "ContactsActivity",
    sensitive: false,
    description: "Family & saved numbers",
  },
  {
    id: "calendar",
    label: "Calendar",
    packageName: "com.google.android.calendar",
    activityName: "CalendarActivity",
    sensitive: false,
    description: "Appointments & reminders",
  },
  {
    id: "gallery",
    label: "Gallery",
    packageName: "com.google.android.apps.photos",
    activityName: "PhotosActivity",
    sensitive: false,
    description: "Recent photos & albums",
  },
  {
    id: "maps",
    label: "Maps",
    packageName: "com.google.android.apps.maps",
    activityName: "MapsActivity",
    sensitive: false,
    description: "Nearby places & directions",
  },
  {
    id: "shopping",
    label: "Shopping",
    packageName: "com.saathi.sim.shopping",
    activityName: "CatalogActivity",
    sensitive: false,
    description: "Groceries & cart",
  },
  {
    id: "banking",
    label: "Banking / UPI",
    packageName: "com.saathi.sim.banking",
    activityName: "PaymentPinActivity",
    sensitive: true,
    description: "Protected screen — triggers Privacy Mode",
  },
] as const;

/** Simplified subset shown in the public web Live Demo UI. */
export const DEMO_VISIBLE_APP_IDS: readonly SimulatedAppId[] = [
  "settings",
  "shopping",
] as const;

export interface MultiAppState {
  activeApp: SimulatedAppId;
  screenVersion: number;
  settings: {
    bluetoothEnabled: boolean;
    wifiEnabled: boolean;
    displaySubpage: boolean;
    textSizePercent: 100 | 125 | 150 | 200;
  };
  contacts: {
    selectedContactId: string | null;
    searchQuery: string;
  };
  calendar: {
    selectedDay: string;
    eventAdded: boolean;
  };
  gallery: {
    selectedAlbum: "All" | "Family" | "Travel";
    selectedPhotoId: string | null;
  };
  maps: {
    searchQuery: string;
    selectedPlace: string | null;
  };
  shopping: {
    cartCount: number;
    itemsAdded: string[];
  };
}

export type MultiAppAction =
  | { type: "SWITCH_APP"; app: SimulatedAppId }
  | { type: "TOGGLE_BLUETOOTH" }
  | { type: "TOGGLE_WIFI" }
  | { type: "OPEN_DISPLAY_SETTINGS"; open: boolean }
  | { type: "SET_TEXT_SIZE"; percent: 100 | 125 | 150 | 200 }
  | { type: "SELECT_CONTACT"; id: string | null }
  | { type: "SET_CONTACT_SEARCH"; query: string }
  | { type: "SELECT_CALENDAR_DAY"; day: string }
  | { type: "ADD_CALENDAR_EVENT" }
  | { type: "SELECT_ALBUM"; album: "All" | "Family" | "Travel" }
  | { type: "SELECT_PHOTO"; id: string | null }
  | { type: "SET_MAPS_SEARCH"; query: string }
  | { type: "SELECT_PLACE"; place: string | null }
  | { type: "ADD_TO_CART"; item: string }
  | { type: "CLEAR_CART" };

export function createInitialMultiAppState(): MultiAppState {
  return {
    activeApp: "clock",
    screenVersion: 1,
    settings: {
      bluetoothEnabled: false,
      wifiEnabled: true,
      displaySubpage: false,
      textSizePercent: 100,
    },
    contacts: {
      selectedContactId: null,
      searchQuery: "",
    },
    calendar: {
      selectedDay: "Mon",
      eventAdded: false,
    },
    gallery: {
      selectedAlbum: "All",
      selectedPhotoId: null,
    },
    maps: {
      searchQuery: "",
      selectedPlace: null,
    },
    shopping: {
      cartCount: 0,
      itemsAdded: [],
    },
  };
}

export function multiAppReducer(
  state: MultiAppState,
  action: MultiAppAction
): MultiAppState {
  const nextVersion = state.screenVersion + 1;
  switch (action.type) {
    case "SWITCH_APP":
      return {
        ...state,
        activeApp: action.app,
        screenVersion: nextVersion,
      };
    case "TOGGLE_BLUETOOTH":
      return {
        ...state,
        screenVersion: nextVersion,
        settings: {
          ...state.settings,
          bluetoothEnabled: !state.settings.bluetoothEnabled,
        },
      };
    case "TOGGLE_WIFI":
      return {
        ...state,
        screenVersion: nextVersion,
        settings: {
          ...state.settings,
          wifiEnabled: !state.settings.wifiEnabled,
        },
      };
    case "OPEN_DISPLAY_SETTINGS":
      return {
        ...state,
        screenVersion: nextVersion,
        settings: {
          ...state.settings,
          displaySubpage: action.open,
        },
      };
    case "SET_TEXT_SIZE":
      return {
        ...state,
        screenVersion: nextVersion,
        settings: {
          ...state.settings,
          textSizePercent: action.percent,
        },
      };
    case "SELECT_CONTACT":
      return {
        ...state,
        screenVersion: nextVersion,
        contacts: { ...state.contacts, selectedContactId: action.id },
      };
    case "SET_CONTACT_SEARCH":
      return {
        ...state,
        screenVersion: nextVersion,
        contacts: { ...state.contacts, searchQuery: action.query },
      };
    case "SELECT_CALENDAR_DAY":
      return {
        ...state,
        screenVersion: nextVersion,
        calendar: { ...state.calendar, selectedDay: action.day },
      };
    case "ADD_CALENDAR_EVENT":
      return {
        ...state,
        screenVersion: nextVersion,
        calendar: { ...state.calendar, eventAdded: true },
      };
    case "SELECT_ALBUM":
      return {
        ...state,
        screenVersion: nextVersion,
        gallery: { selectedAlbum: action.album, selectedPhotoId: null },
      };
    case "SELECT_PHOTO":
      return {
        ...state,
        screenVersion: nextVersion,
        gallery: { ...state.gallery, selectedPhotoId: action.id },
      };
    case "SET_MAPS_SEARCH":
      return {
        ...state,
        screenVersion: nextVersion,
        maps: { ...state.maps, searchQuery: action.query },
      };
    case "SELECT_PLACE":
      return {
        ...state,
        screenVersion: nextVersion,
        maps: { ...state.maps, selectedPlace: action.place },
      };
    case "ADD_TO_CART":
      return {
        ...state,
        screenVersion: nextVersion,
        shopping: {
          cartCount: state.shopping.cartCount + 1,
          itemsAdded: [...state.shopping.itemsAdded, action.item],
        },
      };
    case "CLEAR_CART":
      return {
        ...state,
        screenVersion: nextVersion,
        shopping: { cartCount: 0, itemsAdded: [] },
      };
  }
}

export function getAppMeta(appId: SimulatedAppId): SimulatedAppMeta {
  return SIMULATED_APPS.find((a) => a.id === appId) ?? SIMULATED_APPS[0];
}

function makeEl(
  partial: Pick<UiElement, "id" | "role" | "boundsNorm"> &
    Partial<Omit<UiElement, "id" | "role" | "boundsNorm">>
): UiElement {
  return {
    parentId: null,
    childIds: [],
    text: null,
    contentDescription: null,
    resourceId: null,
    clickable: true,
    scrollable: false,
    checkable: false,
    checked: null,
    enabled: true,
    selected: null,
    visible: true,
    sensitiveRedacted: false,
    ...partial,
  };
}

export interface SimulatorPhoto {
  id: string;
  label: string;
  album: "Family" | "Travel";
  date: string;
}

export const SIMULATED_CONTACTS = [
  { id: "c_amma", name: "Amma", relation: "Family" },
  { id: "c_ravi", name: "Ravi", relation: "Son" },
  { id: "c_clinic", name: "City Clinic", relation: "Doctor" },
] as const;

export const SIMULATED_PHOTOS: readonly SimulatorPhoto[] = [
  { id: "p_garden", label: "Morning garden", album: "Family", date: "Today" },
  { id: "p_birthday", label: "Birthday dinner", album: "Family", date: "Last week" },
  { id: "p_lake", label: "Peaceful lake", album: "Travel", date: "Last month" },
  { id: "p_hills", label: "Sunset hills", album: "Travel", date: "Oct" },
] as const;

export const SIMULATED_PLACES = [
  { id: "pl_pharmacy", name: "Nearest Pharmacy", distance: "450 m" },
  { id: "pl_park", name: "Walking Park", distance: "800 m" },
  { id: "pl_market", name: "Fresh Market", distance: "1.2 km" },
] as const;

export const SIMULATED_PRODUCTS = [
  { id: "pr_tea", name: "Ginger Tea Pack", price: "140" },
  { id: "pr_honey", name: "Forest Honey Jar", price: "260" },
  { id: "pr_biscuits", name: "Digestive Biscuits", price: "65" },
] as const;

export function buildScreenObservation(
  state: MultiAppState,
  goalRev = 0,
  guidanceRev = 0,
  timestampMs = Date.now()
): ScreenObservationMessage {
  const meta = getAppMeta(state.activeApp);
  const base = {
    type: "screen_observation" as const,
    appPackage: meta.packageName,
    appLabel: meta.label,
    activityName: meta.activityName,
    screenVersion: state.screenVersion,
    timestampMs,
    viewportWidth: 390,
    viewportHeight: 844,
    orientation: "portrait" as const,
    sensitiveDetected: meta.sensitive,
    visualFallbackAllowed: false,
    visualSummary: null,
    goalRev,
    guidanceRev,
  };

  if (state.activeApp === "banking") {
    return {
      ...base,
      screenTitle: "Protected Payment Screen",
      sensitiveDetected: true,
      elements: [
        makeEl({
          id: "el_sensitive_redacted",
          role: "heading",
          text: null,
          contentDescription: "Sensitive content hidden for your safety",
          clickable: false,
          boundsNorm: [0.08, 0.25, 0.92, 0.42],
          sensitiveRedacted: true,
        }),
      ],
    };
  }

  if (state.activeApp === "settings") {
    if (state.settings.displaySubpage) {
      return {
        ...base,
        screenTitle: "Display & text size",
        elements: [
          makeEl({
            id: "el_settings_back",
            role: "button",
            text: "Back",
            contentDescription: "Back to Settings",
            resourceId: "com.android.settings:id/back",
            boundsNorm: [0.06, 0.08, 0.28, 0.14],
          }),
          makeEl({
            id: "el_text_size_100",
            role: "button",
            text: "Default (100%)",
            selected: state.settings.textSizePercent === 100,
            boundsNorm: [0.06, 0.24, 0.48, 0.34],
          }),
          makeEl({
            id: "el_text_size_125",
            role: "button",
            text: "Medium (125%)",
            selected: state.settings.textSizePercent === 125,
            boundsNorm: [0.52, 0.24, 0.94, 0.34],
          }),
          makeEl({
            id: "el_text_size_150",
            role: "button",
            text: "Large (150%)",
            selected: state.settings.textSizePercent === 150,
            boundsNorm: [0.06, 0.38, 0.48, 0.48],
          }),
          makeEl({
            id: "el_text_size_200",
            role: "button",
            text: "Largest (200%)",
            selected: state.settings.textSizePercent === 200,
            boundsNorm: [0.52, 0.38, 0.94, 0.48],
          }),
        ],
      };
    }

    return {
      ...base,
      screenTitle: "Settings",
      elements: [
        makeEl({
          id: "el_row_bluetooth",
          childIds: ["el_bluetooth_switch"],
          role: "list_item",
          text: "Bluetooth",
          boundsNorm: [0.06, 0.2, 0.94, 0.32],
          clickable: false,
        }),
        makeEl({
          id: "el_bluetooth_switch",
          parentId: "el_row_bluetooth",
          role: "switch",
          text: "Bluetooth",
          contentDescription: "Toggle Bluetooth",
          resourceId: "com.android.settings:id/switch_bluetooth",
          checkable: true,
          checked: state.settings.bluetoothEnabled,
          boundsNorm: [0.74, 0.22, 0.92, 0.3],
        }),
        makeEl({
          id: "el_row_wifi",
          childIds: ["el_wifi_switch"],
          role: "list_item",
          text: "Wi-Fi",
          boundsNorm: [0.06, 0.36, 0.94, 0.48],
          clickable: false,
        }),
        makeEl({
          id: "el_wifi_switch",
          parentId: "el_row_wifi",
          role: "switch",
          text: "Wi-Fi",
          contentDescription: "Toggle Wi-Fi",
          resourceId: "com.android.settings:id/switch_wifi",
          checkable: true,
          checked: state.settings.wifiEnabled,
          boundsNorm: [0.74, 0.38, 0.92, 0.46],
        }),
        makeEl({
          id: "el_display_row",
          role: "list_item",
          text: "Display & text size",
          contentDescription: "Open Display and text size settings",
          resourceId: "com.android.settings:id/display_text_size",
          boundsNorm: [0.06, 0.52, 0.94, 0.64],
        }),
      ],
    };
  }

  if (state.activeApp === "contacts") {
    return {
      ...base,
      screenTitle: "Contacts",
      elements: [
        makeEl({
          id: "el_contact_search",
          role: "text_field",
          text: state.contacts.searchQuery || null,
          contentDescription: "Search contacts",
          boundsNorm: [0.06, 0.14, 0.94, 0.22],
        }),
        ...SIMULATED_CONTACTS.map((c, idx) =>
          makeEl({
            id: `el_contact_${c.id}`,
            role: "list_item",
            text: c.name,
            contentDescription: `${c.name}, ${c.relation}`,
            selected: state.contacts.selectedContactId === c.id,
            boundsNorm: [0.06, 0.28 + idx * 0.13, 0.94, 0.39 + idx * 0.13],
          })
        ),
      ],
    };
  }

  if (state.activeApp === "calendar") {
    return {
      ...base,
      screenTitle: "Calendar",
      elements: [
        makeEl({
          id: "el_cal_add_event",
          role: "button",
          text: "New reminder",
          contentDescription: "Add a calendar reminder",
          boundsNorm: [0.5, 0.14, 0.94, 0.22],
        }),
        ...["Mon", "Tue", "Wed", "Thu", "Fri"].map((day, idx) =>
          makeEl({
            id: `el_cal_${day.toLowerCase()}`,
            role: "tab",
            text: day,
            selected: state.calendar.selectedDay === day,
            boundsNorm: [0.06 + idx * 0.18, 0.28, 0.22 + idx * 0.18, 0.36],
          })
        ),
      ],
    };
  }

  if (state.activeApp === "gallery") {
    const visiblePhotos =
      state.gallery.selectedAlbum === "All"
        ? SIMULATED_PHOTOS
        : SIMULATED_PHOTOS.filter((p) => p.album === state.gallery.selectedAlbum);

    return {
      ...base,
      screenTitle: "Gallery",
      elements: [
        ...(["All", "Family", "Travel"] as const).map((album, idx) =>
          makeEl({
            id: `el_album_${album.toLowerCase()}`,
            role: "tab",
            text: album,
            selected: state.gallery.selectedAlbum === album,
            boundsNorm: [0.06 + idx * 0.3, 0.15, 0.33 + idx * 0.3, 0.22],
          })
        ),
        ...visiblePhotos.map((p, idx) =>
          makeEl({
            id: `el_photo_${p.id}`,
            role: "button",
            text: p.label,
            contentDescription: `${p.label}, ${p.date}`,
            selected: state.gallery.selectedPhotoId === p.id,
            boundsNorm: [
              idx % 2 === 0 ? 0.06 : 0.52,
              0.28 + Math.floor(idx / 2) * 0.24,
              idx % 2 === 0 ? 0.48 : 0.94,
              0.48 + Math.floor(idx / 2) * 0.24,
            ],
          })
        ),
      ],
    };
  }

  if (state.activeApp === "maps") {
    return {
      ...base,
      screenTitle: "Maps",
      elements: [
        makeEl({
          id: "el_maps_search",
          role: "text_field",
          text: state.maps.searchQuery || null,
          contentDescription: "Search nearby places",
          boundsNorm: [0.06, 0.14, 0.94, 0.22],
        }),
        ...SIMULATED_PLACES.map((pl, idx) =>
          makeEl({
            id: `el_place_${pl.id}`,
            role: "list_item",
            text: pl.name,
            contentDescription: `${pl.name}, ${pl.distance}`,
            selected: state.maps.selectedPlace === pl.id,
            boundsNorm: [0.06, 0.29 + idx * 0.14, 0.94, 0.4 + idx * 0.14],
          })
        ),
      ],
    };
  }

  if (state.activeApp === "shopping") {
    return {
      ...base,
      screenTitle: "Shopping",
      elements: [
        ...SIMULATED_PRODUCTS.map((pr, idx) =>
          makeEl({
            id: `el_add_${pr.id}`,
            role: "button",
            text: `Add ${pr.name}`,
            contentDescription: `Add ${pr.name} to cart`,
            boundsNorm: [0.06, 0.22 + idx * 0.16, 0.94, 0.34 + idx * 0.16],
          })
        ),
      ],
    };
  }

  // Clock summary v2 observation (v1 controls still sent separately for Clock regression).
  return {
    ...base,
    screenTitle: "Clock",
    elements: [
      makeEl({
        id: "el_clock_tab_alarm",
        role: "tab",
        text: "Alarm",
        selected: true,
        boundsNorm: [0.08, 0.22, 0.48, 0.3],
      }),
      makeEl({
        id: "el_clock_tab_timer",
        role: "tab",
        text: "Timer",
        selected: false,
        boundsNorm: [0.52, 0.22, 0.92, 0.3],
      }),
      makeEl({
        id: "el_clock_add_alarm",
        role: "button",
        text: "Add alarm",
        boundsNorm: [0.54, 0.34, 0.92, 0.42],
      }),
    ],
  };
}
