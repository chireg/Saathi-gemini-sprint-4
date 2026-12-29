import type { SessionStatus } from "./protocol";

export const LOCALE_STORAGE_KEY = "saathi.locale" as const;

export type TextDirection = "ltr" | "rtl";
export type SupportTier = "priority" | "experimental";

export interface UiStrings {
  appName: string;
  tagline: string;
  simClockHeading: string;
  simClockDisclaimer: string;
  privacyTitle: string;
  privacyBody: string;
  draftNotice: string | null;
  experimentalVoiceNotice: string;
  startGuidance: string;
  pauseGuidance: string;
  stopGuidance: string;
  repeatHint: string;
  resumeGuidance: string;
  resetDemo: string;
  helpGuideButton: string;
  floatingOrbLabel: string;
  reconnectingBanner: string;
  reconnectFailedBanner: string;
  listenAloud: string;
  stopReading: string;
  dismissOnboarding: string;
  nextStep: string;
  prevStep: string;
  languageLabel: string;
  voiceModeLabel: string;
  modeGeminiLive: string;
  modeDeterministic: string;
  modeFixture: string;
  micLabel: string;
  micReady: string;
  micActive: string;
  micDenied: string;
  micUnavailable: string;
  micHintFallback: string;
  textInputLabel: string;
  textInputPlaceholder: string;
  sendButton: string;
  quickPhrasesLabel: string;
  quickPhrases: { label: string; text: string }[];
  states: Record<SessionStatus, string>;
  onboardingTitle: string;
  onboardingBody: string;
  captionLabel: string;
  captionIdle: string;
  goalLabel: string;
  noGoalYet: string;
  errorConnection: string;
  errorMicDenied: string;
  errorMicUnavailable: string;
  errorSpeechUnsupported: string;
  errorGeneric: string;
  demoToolsTitle: string;
  seedDuplicate: string;
  seedDisabled: string;
  toggleMissingChecked: string;
  tabAlarm: string;
  tabTimer: string;
  addAlarm: string;
  editAlarm: string;
  backButton: string;
  saveButton: string;
  hourLabel: string;
  minuteLabel: string;
  amLabel: string;
  pmLabel: string;
  repeatDaysLabel: string;
  enableAlarmLabel: string;
  personalLabelTitle: string;
  personalLabelNote: string;
  personalLabelPlaceholder: string;
  timerDemoNote: string;
  noAlarmsSaved: string;
  dayUnknownLabel: string;
  dayNames: Record<"SU" | "MO" | "TU" | "WE" | "TH" | "FR" | "SA", string>;
  dayShort: Record<"SU" | "MO" | "TU" | "WE" | "TH" | "FR" | "SA", string>;
}

export interface OnboardingCopy {
  step1Title: string;
  step2Title: string;
  step3Title: string;
  micExplain: string;
  privacyExplain: string;
  clockScopeExplain: string;
  spokenScript: string;
  draftLabel: string | null;
}

export interface LanguageEntry {
  locale: string;
  nativeName: string;
  englishName: string;
  dir: TextDirection;
  tier: SupportTier;
  voiceSupported: boolean;
  uiTranslated: boolean;
  strings: UiStrings;
  onboarding: OnboardingCopy;
}

const EN_STRINGS: UiStrings = {
  appName: "Saathi",
  tagline: "Voice-first step-by-step alarm guide",
  simClockHeading: "Simulated Clock (Demo — Browser cannot inspect other apps)",
  simClockDisclaimer:
    "This interactive clock runs inside this page to demonstrate Saathi’s live guidance, recovery, and privacy-preserving controls without inspecting any external app.",
  privacyTitle: "Privacy & data flow",
  privacyBody:
    "Saathi only reads control metadata from this Simulated Clock (screen name, control roles, enabled/checked states, and alarm times). Personal alarm labels, passwords, screenshots, coordinates, and notifications are never transmitted. Only your chosen language is saved in local storage.",
  draftNotice: null,
  experimentalVoiceNotice:
    "Experimental voice language: spoken recognition and UI guidance may use English fallback copy until fluent review is complete.",
  startGuidance: "Start guidance",
  pauseGuidance: "Pause",
  stopGuidance: "Stop",
  repeatHint: "Repeat",
  resumeGuidance: "Resume",
  resetDemo: "Reset demo",
  helpGuideButton: "Guide",
  floatingOrbLabel: "Saathi floating assistant",
  reconnectingBanner: "Connection interrupted. Reconnecting gently — your confirmed goal is kept...",
  reconnectFailedBanner: "Could not reconnect automatically. Tap Resume when ready.",
  listenAloud: "Listen aloud",
  stopReading: "Stop reading",
  dismissOnboarding: "Close",
  nextStep: "Next",
  prevStep: "Back",
  languageLabel: "Language",
  voiceModeLabel: "Mode",
  modeGeminiLive: "Gemini Live",
  modeDeterministic: "Local Voice Mode",
  modeFixture: "Fixture Mode",
  micLabel: "Mic",
  micReady: "Ready",
  micActive: "Listening",
  micDenied: "Permission denied",
  micUnavailable: "Unavailable",
  micHintFallback: "You can type or tap a quick phrase below — the same Saathi session responds.",
  textInputLabel: "Type your request",
  textInputPlaceholder: "e.g. Set a 6:30 AM alarm for weekdays",
  sendButton: "Send",
  quickPhrasesLabel: "Quick phrases",
  quickPhrases: [
    { label: "6:30 AM daily", text: "Set an alarm for 6:30 AM daily" },
    { label: "Weekdays only", text: "Make it weekdays only Monday to Friday" },
    { label: "Telugu", text: "Please speak in Telugu" },
    { label: "Hindi", text: "Please speak in Hindi" },
  ],
  states: {
    listening: "Listening",
    thinking: "Thinking",
    speaking: "Speaking",
    paused: "Paused",
    disconnected: "Disconnected",
  },
  onboardingTitle: "Try a voice-guided alarm setup",
  onboardingBody:
    "Start guidance, speak or type a request like “6:30 AM daily”, and Saathi will highlight one safe step at a time while checking every change.",
  captionLabel: "Guidance",
  captionIdle: "Press “Start guidance” to begin.",
  goalLabel: "Confirmed goal",
  noGoalYet: "No goal confirmed yet",
  errorConnection: "Could not reach the Saathi server. Please check the connection and try again.",
  errorMicDenied: "Microphone access was denied. Use the text box or quick phrases below.",
  errorMicUnavailable: "No microphone detected. Use the text box or quick phrases below.",
  errorSpeechUnsupported: "Browser speech recognition is unavailable. Use text input below.",
  errorGeneric: "Something went wrong. Please retry.",
  demoToolsTitle: "Judge / demo tools",
  seedDuplicate: "Seed duplicate 6:30",
  seedDisabled: "Seed disabled 6:30",
  toggleMissingChecked: "Toggle missing checked state",
  tabAlarm: "Alarm",
  tabTimer: "Timer",
  addAlarm: "Add alarm",
  editAlarm: "Edit alarm",
  backButton: "Back",
  saveButton: "Save",
  hourLabel: "Hour",
  minuteLabel: "Minute",
  amLabel: "AM",
  pmLabel: "PM",
  repeatDaysLabel: "Repeat days",
  enableAlarmLabel: "Alarm enabled",
  personalLabelTitle: "Personal label (kept local — never sent)",
  personalLabelNote: "This note stays inside your browser memory and is excluded from all Saathi messages.",
  personalLabelPlaceholder: "e.g. Morning walk",
  timerDemoNote: "You are on the Timer tab. Switch back to Alarm to set or verify an alarm.",
  noAlarmsSaved: "No alarms saved yet.",
  dayUnknownLabel: "Repeat days unreadable",
  dayNames: {
    SU: "Sunday",
    MO: "Monday",
    TU: "Tuesday",
    WE: "Wednesday",
    TH: "Thursday",
    FR: "Friday",
    SA: "Saturday",
  },
  dayShort: {
    SU: "Sun",
    MO: "Mon",
    TU: "Tue",
    WE: "Wed",
    TH: "Thu",
    FR: "Fri",
    SA: "Sat",
  },
};

const TE_STRINGS: UiStrings = {
  appName: "సాథి (Saathi)",
  tagline: "మాటల ద్వారా దశలవారీగా అలారం సహాయకుడు",
  simClockHeading: "Simulated Clock (Demo — Browser cannot inspect other apps)",
  simClockDisclaimer:
    "ఇతర యాప్‌లను బ్రౌజర్ చూడలేదు. ఈ పేజీలోని నమూనా గడియారం ద్వారా మాత్రమే సాథి మార్గదర్శకత్వం మరియు గోప్యతా రక్షణను చూపిస్తాము.",
  privacyTitle: "గోప్యత & డేటా వివరాలు",
  privacyBody:
    "సాథి ఈ నమూనా గడియారంలోని నియంత్రణ వివరాలను మాత్రమే చదువుతుంది (స్క్రీన్ పేరు, బటన్ రకాలు, ఎంచుకున్న స్థితి, అలారం సమయం). వ్యక్తిగత అలారం పేర్లు, పాస్‌వర్డ్‌లు, స్క్రీన్‌షాట్‌లు, కోఆర్డినేట్‌లు ఎప్పుడూ పంపబడవు. మీరు ఎంచుకున్న భాష మాత్రమే local storage లో సేవ్ అవుతుంది.",
  draftNotice: "ముసాయిదా అనువాదం (Draft): తెలుగు పదజాలం సహజ భాషా సమీక్ష కోసం వేచి ఉంది.",
  experimentalVoiceNotice:
    "ప్రయోగాత్మక భాష: పూర్తి సమీక్ష అయ్యే వరకు కొన్ని సందేశాలు ఇంగ్లీష్‌లో కనిపించవచ్చు.",
  startGuidance: "మార్గదర్శకత్వం ప్రారంభించండి",
  pauseGuidance: "విరామం",
  stopGuidance: "ఆపండి",
  repeatHint: "మళ్ళీ చెప్పండి",
  resumeGuidance: "కొనసాగించండి",
  resetDemo: "డెమో రీసెట్",
  helpGuideButton: "సహాయం",
  floatingOrbLabel: "సాథి ఫ్లోటింగ్ సహాయకుడు",
  reconnectingBanner: "కనెక్షన్ తాత్కాలికంగా నిలిచింది. మళ్ళీ కనెక్ట్ అవుతోంది — మీ లక్ష్యం భద్రంగా ఉంది...",
  reconnectFailedBanner: "ఆటోమేటిక్ కనెక్షన్ కుదరలేదు. సిద్ధంగా ఉన్నప్పుడు కొనసాగించండి నొక్కండి.",
  listenAloud: "వినండి",
  stopReading: "చదవడం ఆపండి",
  dismissOnboarding: "మూసివేయండి",
  nextStep: "తరువాత",
  prevStep: "వెనుకకు",
  languageLabel: "భాష",
  voiceModeLabel: "మోడ్",
  modeGeminiLive: "Gemini Live",
  modeDeterministic: "Local Voice Mode",
  modeFixture: "Fixture Mode",
  micLabel: "మైక్",
  micReady: "సిద్ధం",
  micActive: "వింటోంది",
  micDenied: "అనుమతి నిరాకరించబడింది",
  micUnavailable: "అందుబాటులో లేదు",
  micHintFallback: "మీరు క్రింది బాక్స్‌లో టైప్ చేయవచ్చు లేదా త్వరిత వాక్యాన్ని నొక్కవచ్చు.",
  textInputLabel: "మీ అభ్యర్థనను టైప్ చేయండి",
  textInputPlaceholder: "ఉదా: ప్రతిరోజూ ఉదయం 6:30 కు అలారం పెట్టండి",
  sendButton: "పంపండి",
  quickPhrasesLabel: "త్వరిత వాక్యాలు",
  quickPhrases: [
    { label: "రోజూ ఉదయం 6:30", text: "ప్రతిరోజూ ఉదయం 6:30 కు అలారం పెట్టండి" },
    { label: "వారపు రోజులు మాత్రమే", text: "సోమవారం నుండి శుక్రవారం వరకు మాత్రమే పెట్టండి" },
    { label: "हिन्दी", text: "హిందీలో మాట్లాడండి" },
    { label: "English", text: "Please speak in English" },
  ],
  states: {
    listening: "వింటోంది",
    thinking: "ఆలోచిస్తోంది",
    speaking: "మాట్లాడుతోంది",
    paused: "విరామం",
    disconnected: "డిస్‌కనెక్ట్ అయింది",
  },
  onboardingTitle: "మాటల సహాయంతో అలారం సెట్ చేసి చూడండి",
  onboardingBody:
    "ప్రారంభించి “రోజూ ఉదయం 6:30” అని చెప్పండి లేదా టైప్ చేయండి. సాథి ప్రతి మార్పును తనిఖీ చేస్తూ ఒక్కో దశను చూపిస్తుంది.",
  captionLabel: "మార్గదర్శకం",
  captionIdle: "ప్రారంభించడానికి “మార్గదర్శకత్వం ప్రారంభించండి” నొక్కండి.",
  goalLabel: "నిర్ధారించిన లక్ష్యం",
  noGoalYet: "ఇంకా లక్ష్యం నిర్ధారించబడలేదు",
  errorConnection: "సాథి సర్వర్‌తో కనెక్ట్ కాలేదు. దయచేసి మళ్ళీ ప్రయత్నించండి.",
  errorMicDenied: "మైక్రోఫోన్ అనుమతి నిరాకరించబడింది. క్రింది టెక్స్ట్ బాక్స్ వాడండి.",
  errorMicUnavailable: "మైక్రోఫోన్ అందుబాటులో లేదు. క్రింది టెక్స్ట్ బాక్స్ వాడండి.",
  errorSpeechUnsupported: "బ్రౌజర్ స్పీచ్ రికగ్నిషన్ అందుబాటులో లేదు. టైప్ చేసి పంపండి.",
  errorGeneric: "ఏదో సమస్య జరిగింది. దయచేసి మళ్ళీ ప్రయత్నించండి.",
  demoToolsTitle: "డెమో టూల్స్",
  seedDuplicate: "రెండు 6:30 అలారాలు జోడించండి",
  seedDisabled: "ఆఫ్ చేసిన 6:30 అలారం జోడించండి",
  toggleMissingChecked: "Missing checked state టోగుల్",
  tabAlarm: "అలారం",
  tabTimer: "టైమర్",
  addAlarm: "అలారం జోడించండి",
  editAlarm: "అలారం మార్చండి",
  backButton: "వెనుకకు",
  saveButton: "సేవ్",
  hourLabel: "గంట",
  minuteLabel: "నిమిషం",
  amLabel: "AM",
  pmLabel: "PM",
  repeatDaysLabel: "పునరావృత రోజులు",
  enableAlarmLabel: "అలారం ఆన్",
  personalLabelTitle: "వ్యక్తిగత పేరు (స్థానికంగానే ఉంటుంది — పంపబడదు)",
  personalLabelNote: "ఈ పేరు మీ బ్రౌజర్‌లో మాత్రమే ఉంటుంది, సాథికి పంపబడదు.",
  personalLabelPlaceholder: "ఉదా: ఉదయం నడక",
  timerDemoNote: "మీరు టైమర్ ట్యాబ్‌లో ఉన్నారు. అలారం సెట్ చేయడానికి అలారం ట్యాబ్‌కు మారండి.",
  noAlarmsSaved: "ఇంకా అలారాలు సేవ్ కాలేదు.",
  dayUnknownLabel: "రోజులు చదవలేకపోయాం",
  dayNames: {
    SU: "ఆదివారం",
    MO: "సోమవారం",
    TU: "మంగళవారం",
    WE: "బుధవారం",
    TH: "గురువారం",
    FR: "శుక్రవారం",
    SA: "శనివారం",
  },
  dayShort: {
    SU: "ఆది",
    MO: "సోమ",
    TU: "మంగళ",
    WE: "బుధ",
    TH: "గురు",
    FR: "శుక్ర",
    SA: "శని",
  },
};

const HI_STRINGS: UiStrings = {
  appName: "साथी (Saathi)",
  tagline: "आवाज़ से कदम-दर-कदम अलार्म मार्गदर्शक",
  simClockHeading: "Simulated Clock (Demo — Browser cannot inspect other apps)",
  simClockDisclaimer:
    "ब्राउज़र दूसरे ऐप नहीं देख सकता। यह सिम्युलेटेड घड़ी इसी पेज पर चलती है ताकि साथी का सुरक्षित मार्गदर्शन और गोपनीयता दिखाई जा सके।",
  privacyTitle: "गोपनीयता और डेटा प्रवाह",
  privacyBody:
    "साथी केवल इस सिम्युलेटेड घड़ी के कंट्रोल मेटाडेटा पढ़ता है (स्क्रीन का नाम, बटन प्रकार, चुनी हुई स्थिति, और अलार्म का समय)। व्यक्तिगत अलार्म नाम, पासवर्ड, स्क्रीनशॉट, कोऑर्डिनेट और नोटिफिकेशन कभी नहीं भेजे जाते। केवल आपकी चुनी हुई भाषा local storage में सहेजी जाती है।",
  draftNotice: "ड्राफ्ट अनुवाद (Draft): हिन्दी शब्दावली विशेषज्ञ समीक्षा के लिए लंबित है।",
  experimentalVoiceNotice:
    "प्रयोगात्मक भाषा: समीक्षा पूरी होने तक कुछ संदेश अंग्रेज़ी में दिख सकते हैं।",
  startGuidance: "मार्गदर्शन शुरू करें",
  pauseGuidance: "रोकें (विराम)",
  stopGuidance: "बंद करें",
  repeatHint: "दोहराएँ",
  resumeGuidance: "फिर शुरू करें",
  resetDemo: "डेमो रीसेट",
  helpGuideButton: "सहायता",
  floatingOrbLabel: "साथी फ्लोटिंग सहायक",
  reconnectingBanner: "कनेक्शन थोड़ी देर के लिए रुका है। फिर से जुड़ रहे हैं — आपका लक्ष्य सुरक्षित है...",
  reconnectFailedBanner: "अपने-आप कनेक्शन नहीं जुड़ पाया। तैयार होने पर 'फिर शुरू करें' दबाएँ।",
  listenAloud: "सुनें",
  stopReading: "पढ़ना रोकें",
  dismissOnboarding: "बंद करें",
  nextStep: "आगे",
  prevStep: "पीछे",
  languageLabel: "भाषा",
  voiceModeLabel: "मोड",
  modeGeminiLive: "Gemini Live",
  modeDeterministic: "Local Voice Mode",
  modeFixture: "Fixture Mode",
  micLabel: "माइक",
  micReady: "तैयार",
  micActive: "सुन रहा है",
  micDenied: "अनुमति नहीं मिली",
  micUnavailable: "उपलब्ध नहीं",
  micHintFallback: "आप नीचे लिख सकते हैं या त्वरित वाक्य चुन सकते हैं।",
  textInputLabel: "अपना अनुरोध लिखें",
  textInputPlaceholder: "जैसे: रोज़ सुबह 6:30 का अलार्म लगाओ",
  sendButton: "भेजें",
  quickPhrasesLabel: "त्वरित वाक्य",
  quickPhrases: [
    { label: "रोज़ सुबह 6:30", text: "रोज़ सुबह 6:30 का अलार्म लगाओ" },
    { label: "सिर्फ़ सोमवार–शुक्रवार", text: "सिर्फ़ सोमवार से शुक्रवार तक का अलार्म" },
    { label: "తెలుగు", text: "तेलुगु में बोलें" },
    { label: "English", text: "Please speak in English" },
  ],
  states: {
    listening: "सुन रहा है",
    thinking: "सोच रहा है",
    speaking: "बोल रहा है",
    paused: "रुका हुआ",
    disconnected: "कनेक्शन बंद",
  },
  onboardingTitle: "आवाज़ के साथ अलार्म सेट करके देखें",
  onboardingBody:
    "शुरू करें और “रोज़ सुबह 6:30” बोलें या लिखें। साथी हर बदलाव को जाँचकर एक-एक सुरक्षित कदम बताएगा।",
  captionLabel: "मार्गदर्शन",
  captionIdle: "शुरू करने के लिए “मार्गदर्शन शुरू करें” दबाएँ।",
  goalLabel: "पुष्ट लक्ष्य",
  noGoalYet: "अभी कोई लक्ष्य तय नहीं हुआ",
  errorConnection: "साथी सर्वर से जुड़ नहीं पाया। कृपया दोबारा प्रयास करें।",
  errorMicDenied: "माइक्रोफ़ोन की अनुमति नहीं मिली। नीचे टेक्स्ट बॉक्स का उपयोग करें।",
  errorMicUnavailable: "माइक्रोफ़ोन उपलब्ध नहीं है। नीचे टेक्स्ट बॉक्स का उपयोग करें।",
  errorSpeechUnsupported: "ब्राउज़र स्पीच पहचान उपलब्ध नहीं है। नीचे लिखकर भेजें।",
  errorGeneric: "कुछ गड़बड़ हुई। कृपया फिर प्रयास करें।",
  demoToolsTitle: "डेमो टूल",
  seedDuplicate: "डुप्लिकेट 6:30 जोड़ें",
  seedDisabled: "बंद 6:30 जोड़ें",
  toggleMissingChecked: "Missing checked state टॉगल",
  tabAlarm: "अलार्म",
  tabTimer: "टाइमर",
  addAlarm: "अलार्म जोड़ें",
  editAlarm: "अलार्म बदलें",
  backButton: "पीछे",
  saveButton: "सेव करें",
  hourLabel: "घंटा",
  minuteLabel: "मिनट",
  amLabel: "AM",
  pmLabel: "PM",
  repeatDaysLabel: "दोहराने के दिन",
  enableAlarmLabel: "अलार्म चालू",
  personalLabelTitle: "निजी नाम (सिर्फ़ ब्राउज़र में — कभी नहीं भेजा जाता)",
  personalLabelNote: "यह नाम आपके ब्राउज़र में ही रहता है और किसी संदेश में नहीं जाता।",
  personalLabelPlaceholder: "जैसे: सुबह की सैर",
  timerDemoNote: "आप टाइमर टैब पर हैं। अलार्म सेट करने के लिए अलार्म टैब पर वापस जाएँ।",
  noAlarmsSaved: "अभी कोई अलार्म सहेजा नहीं गया।",
  dayUnknownLabel: "दिन स्पष्ट नहीं पढ़े जा सके",
  dayNames: {
    SU: "रविवार",
    MO: "सोमवार",
    TU: "मंगलवार",
    WE: "बुधवार",
    TH: "गुरुवार",
    FR: "शुक्रवार",
    SA: "शनिवार",
  },
  dayShort: {
    SU: "रवि",
    MO: "सोम",
    TU: "मंगल",
    WE: "बुध",
    TH: "गुरु",
    FR: "शुक्र",
    SA: "शनि",
  },
};

function makeExperimentalEntry(
  locale: string,
  nativeName: string,
  englishName: string,
  onboarding: OnboardingCopy,
  dir: TextDirection = "ltr"
): LanguageEntry {
  return {
    locale,
    nativeName,
    englishName,
    dir,
    tier: "experimental",
    voiceSupported: false,
    uiTranslated: false,
    strings: EN_STRINGS,
    onboarding,
  };
}

export const LANGUAGE_REGISTRY: readonly LanguageEntry[] = [
  {
    locale: "te-IN",
    nativeName: "తెలుగు",
    englishName: "Telugu",
    dir: "ltr",
    tier: "priority",
    voiceSupported: true,
    uiTranslated: true,
    strings: TE_STRINGS,
    onboarding: {
      step1Title: "భాష ఎంచుకోండి",
      step2Title: "అనుమతులు & గోప్యత",
      step3Title: "ప్రారంభించండి",
      micExplain: "మీ అలారం అభ్యర్థన వినడానికి మాత్రమే మైక్రోఫోన్ వాడతాము. మైక్ లేకపోయినా టైప్ చేయవచ్చు.",
      privacyExplain: "వ్యక్తిగత అలారం పేర్లు, పాస్‌వర్డ్‌లు, స్క్రీన్‌షాట్‌లు ఎప్పుడూ పంపబడవు.",
      clockScopeExplain: "ఈ పేజీలోని నమూనా గడియారం మాత్రమే సాథికి కనిపిస్తుంది; ఇతర యాప్‌లను చూడదు.",
      spokenScript:
        "నమస్కారం! సాథి మీకు దశలవారీగా అలారం పెట్టడంలో సహాయం చేస్తుంది. ముందుగా మీ భాషను ఎంచుకోండి. మేము ఈ నమూనా గడియారాన్ని మాత్రమే చూస్తాము, వ్యక్తిగత పేర్లు ఎప్పుడూ పంపము. ప్రారంభించడానికి స్టార్ట్ నొక్కండి.",
      draftLabel: "ముసాయిదా అనువాదం (Draft): తెలుగు పదజాలం సహజ భాషా సమీక్ష కోసం వేచి ఉంది.",
    },
  },
  {
    locale: "hi-IN",
    nativeName: "हिन्दी",
    englishName: "Hindi",
    dir: "ltr",
    tier: "priority",
    voiceSupported: true,
    uiTranslated: true,
    strings: HI_STRINGS,
    onboarding: {
      step1Title: "भाषा चुनें",
      step2Title: "अनुमतियाँ और गोपनीयता",
      step3Title: "शुरू करें",
      micExplain: "आपका अलार्म अनुरोध सुनने के लिए माइक का उपयोग होता है। आप चाहें तो लिखकर भी बता सकते हैं।",
      privacyExplain: "निजी अलार्म नाम, पासवर्ड, स्क्रीनशॉट या नोटिफिकेशन कभी नहीं भेजे जाते।",
      clockScopeExplain: "साथी केवल इस पेज की सिम्युलेटेड घड़ी के बटन पढ़ता है, किसी दूसरे ऐप को नहीं।",
      spokenScript:
        "नमस्ते! साथी आपको कदम-दर-कदम अलार्म लगाने में मदद करता है। पहले अपनी भाषा चुनें। हम केवल इस सिम्युलेटेड घड़ी के बटन देखते हैं और निजी जानकारी कभी नहीं भेजते। शुरू करने के लिए मार्गदर्शन शुरू करें दबाएँ।",
      draftLabel: "ड्राफ्ट अनुवाद (Draft): हिन्दी शब्दावली विशेषज्ञ समीक्षा के लिए लंबित है।",
    },
  },
  {
    locale: "en-IN",
    nativeName: "English",
    englishName: "English (India)",
    dir: "ltr",
    tier: "priority",
    voiceSupported: true,
    uiTranslated: true,
    strings: EN_STRINGS,
    onboarding: {
      step1Title: "Choose language",
      step2Title: "Permissions & privacy",
      step3Title: "Start guidance",
      micExplain: "Microphone is used only while you speak your alarm request. Typing always works if mic is off.",
      privacyExplain: "Personal alarm labels, passwords, screenshots, and coordinates are never transmitted.",
      clockScopeExplain: "Saathi only reads controls inside this Simulated Clock demo — browsers cannot inspect other apps.",
      spokenScript:
        "Welcome to Saathi. Choose your preferred language, review how we protect your privacy by reading only this Simulated Clock, and press Start guidance to set an alarm step by step.",
      draftLabel: null,
    },
  },
  makeExperimentalEntry("ta-IN", "தமிழ்", "Tamil", {
    step1Title: "மொழியைத் தேர்ந்தெடுக்கவும்",
    step2Title: "அனுமதிகள் & தனியுரிமை",
    step3Title: "வழிகாட்டலைத் தொடங்குக",
    micExplain: "உங்கள் அலாரம் கோரிக்கையைக் கேட்க மட்டுமே மைக்ரோஃபோன் பயன்படும்; தட்டச்சும் செய்யலாம்.",
    privacyExplain: "தனிப்பட்ட அலாரம் பெயர்கள், கடவுச்சொற்கள், திரைப்பிடிப்புகள் ஒருபோதும் அனுப்பப்படாது.",
    clockScopeExplain: "இந்தப் பக்கத்தின் மாதிரி கடிகாரத்தை மட்டுமே சாத்தி பார்க்கும்; பிற செயலிகளைப் பார்க்காது.",
    spokenScript:
      "வணக்கம்! சாத்தி உங்களுக்கு படிப்படியாக அலாரம் அமைக்க உதவும். உங்கள் மொழியைத் தேர்ந்தெடுத்து, தனியுரிமை விவரங்களைப் பார்த்து, வழிகாட்டலைத் தொடங்குக.",
    draftLabel: "Experimental / Draft (தமிழ்): Voice recognition and full UI translation are experimental.",
  }),
  makeExperimentalEntry("kn-IN", "ಕನ್ನಡ", "Kannada", {
    step1Title: "ಭಾಷೆಯನ್ನು ಆಯ್ಕೆಮಾಡಿ",
    step2Title: "ಅನುಮತಿಗಳು ಮತ್ತು ಗೌಪ್ಯತೆ",
    step3Title: "ಮಾರ್ಗದರ್ಶನ ಪ್ರಾರಂಭಿಸಿ",
    micExplain: "ನಿಮ್ಮ ಅಲಾರಂ ವಿನಂತಿಯನ್ನು ಕೇಳಲು ಮಾತ್ರ ಮೈಕ್ರೋಫೋನ್ ಬಳಸಲಾಗುತ್ತದೆ; ಟೈಪ್ ಕೂಡ ಮಾಡಬಹುದು.",
    privacyExplain: "ವೈಯಕ್ತಿಕ ಅಲಾರಂ ಹೆಸರುಗಳು, ಪಾಸ್‌ವರ್ಡ್‌ಗಳು ಅಥವಾ ಸ್ಕ್ರೀನ್‌ಶಾಟ್‌ಗಳನ್ನು ಎಂದಿಗೂ ಕಳುಹಿಸಲಾಗುವುದಿಲ್ಲ.",
    clockScopeExplain: "ಸಾಥಿ ಈ ಪುಟದ ಮಾದರಿ ಗಡಿಯಾರವನ್ನು ಮಾತ್ರ ಓದುತ್ತದೆ; ಇತರ ಆ್ಯಪ್‌ಗಳನ್ನು ನೋಡುವುದಿಲ್ಲ.",
    spokenScript:
      "ನಮಸ್ಕಾರ! ಸಾಥಿ ನಿಮಗೆ ಹಂತ ಹಂತವಾಗಿ ಅಲಾರಂ ಇಡಲು ಸಹಾಯ ಮಾಡುತ್ತದೆ. ನಿಮ್ಮ ಭಾಷೆಯನ್ನು ಆಯ್ಕೆಮಾಡಿ ಮತ್ತು ಮಾರ್ಗದರ್ಶನ ಪ್ರಾರಂಭಿಸಿ.",
    draftLabel: "Experimental / Draft (ಕನ್ನಡ): Voice recognition and full UI translation are experimental.",
  }),
  makeExperimentalEntry("ml-IN", "മലയാളം", "Malayalam", {
    step1Title: "ഭാഷ തിരഞ്ഞെടുക്കുക",
    step2Title: "അനുമതികളും സ്വകാര്യതയും",
    step3Title: "മാർഗ്ഗനിർദ്ദേശം തുടങ്ങുക",
    micExplain: "നിങ്ങളുടെ അലാറം ആവശ്യം കേൾക്കാൻ മാത്രമാണ് മൈക്രോഫോൺ ഉപയോഗിക്കുന്നത്; ടൈപ്പ് ചെയ്യാനും കഴിയും.",
    privacyExplain: "സ്വകാര്യ അലാറം പേരുകൾ, പാസ്‌വേഡുകൾ, സ്‌ക്രീൻഷോട്ടുകൾ എന്നിവ ഒരിക്കലും അയയ്ക്കില്ല.",
    clockScopeExplain: "ഈ പേജിലെ മാതൃകാ ഘടികാരം മാത്രമേ സാത്തി പരിശോധിക്കൂ; മറ്റ് ആപ്പുകൾ കാണില്ല.",
    spokenScript:
      "നമസ്കാരം! ഘട്ടം ഘട്ടമായി അലാറം സജ്ജമാക്കാൻ സാത്തി നിങ്ങളെ സഹായിക്കും. ഭാഷ തിരഞ്ഞെടുത്ത് മാർഗ്ഗനിർദ്ദേശം തുടങ്ങുക.",
    draftLabel: "Experimental / Draft (മലയാളം): Voice recognition and full UI translation are experimental.",
  }),
  makeExperimentalEntry("mr-IN", "मराठी", "Marathi", {
    step1Title: "भाषा निवडा",
    step2Title: "परवानग्या आणि गोपनीयता",
    step3Title: "मार्गदर्शन सुरू करा",
    micExplain: "तुमची अलार्म विनंती ऐकण्यासाठीच माइक वापरला जातो; तुम्ही टाइपही करू शकता.",
    privacyExplain: "वैयक्तिक अलार्म नावे, पासवर्ड किंवा स्क्रीनशॉट कधीही पाठवले जात नाहीत.",
    clockScopeExplain: "साथी फक्त या पेजवरील नमुना घड्याळातील बटणे वाचते; इतर अॅप्स पाहत नाही.",
    spokenScript:
      "नमस्कार! साथी तुम्हाला टप्प्याटप्प्याने अलार्म लावायला मदत करेल. तुमची भाषा निवडा आणि मार्गदर्शन सुरू करा.",
    draftLabel: "Experimental / Draft (मराठी): Voice recognition and full UI translation are experimental.",
  }),
  makeExperimentalEntry("bn-IN", "বাংলা", "Bengali", {
    step1Title: "ভাষা নির্বাচন করুন",
    step2Title: "অনুমতি ও গোপনীয়তা",
    step3Title: "নির্দেশনা শুরু করুন",
    micExplain: "আপনার অ্যালার্ম অনুরোধ শোনার জন্যই কেবল মাইক্রোফোন ব্যবহৃত হয়; টাইপ করেও কাজ করা যাবে।",
    privacyExplain: "ব্যক্তিগত অ্যালার্মের নাম, পাসওয়ার্ড বা স্ক্রিনশট কখনোই পাঠানো হয় না।",
    clockScopeExplain: "সাথী কেবল এই পাতার নমুনা ঘড়ির নিয়ন্ত্রণ দেখে; অন্য কোনো অ্যাপ দেখে না।",
    spokenScript:
      "নমস্কার! সাথী আপনাকে ধাপে ধাপে অ্যালার্ম সেট করতে সাহায্য করবে। আপনার ভাষা বেছে নিয়ে নির্দেশনা শুরু করুন।",
    draftLabel: "Experimental / Draft (বাংলা): Voice recognition and full UI translation are experimental.",
  }),
  makeExperimentalEntry("gu-IN", "ગુજરાતી", "Gujarati", {
    step1Title: "ભાષા પસંદ કરો",
    step2Title: "પરવાનગીઓ અને ગોપનીયતા",
    step3Title: "માર્ગદર્શન શરૂ કરો",
    micExplain: "તમારી અલાર્મ વિનંતી સાંભળવા માટે જ માઇક્રોફોન વપરાય છે; તમે ટાઇપ પણ કરી શકો છો.",
    privacyExplain: "અંગત અલાર્મ નામો, પાસવર્ડ અથવા સ્ક્રીનશૉટ ક્યારેય મોકલવામાં આવતા નથી.",
    clockScopeExplain: "સાથી માત્ર આ પેજની નમૂના ઘડિયાળના બટનો જુએ છે; અન્ય એપ્સ જોતું નથી.",
    spokenScript:
      "નમસ્તે! સાથી તમને પગલે-પગલે અલાર્મ સેટ કરવામાં મદદ કરશે. તમારી ભાષા પસંદ કરો અને માર્ગદર્શન શરૂ કરો.",
    draftLabel: "Experimental / Draft (ગુજરાતી): Voice recognition and full UI translation are experimental.",
  }),
  makeExperimentalEntry("pa-IN", "ਪੰਜਾਬੀ", "Punjabi", {
    step1Title: "ਭਾਸ਼ਾ ਚੁਣੋ",
    step2Title: "ਇਜਾਜ਼ਤਾਂ ਅਤੇ ਗੋਪਨੀਯਤਾ",
    step3Title: "ਮਾਰਗਦਰਸ਼ਨ ਸ਼ੁਰੂ ਕਰੋ",
    micExplain: "ਤੁਹਾਡੀ ਅਲਾਰਮ ਬੇਨਤੀ ਸੁਣਨ ਲਈ ਹੀ ਮਾਈਕ ਵਰਤਿਆ ਜਾਂਦਾ ਹੈ; ਤੁਸੀਂ ਟਾਈਪ ਵੀ ਕਰ ਸਕਦੇ ਹੋ।",
    privacyExplain: "ਨਿੱਜੀ ਅਲਾਰਮ ਨਾਮ, ਪਾਸਵਰਡ ਜਾਂ ਸਕ੍ਰੀਨਸ਼ਾਟ ਕਦੇ ਨਹੀਂ ਭੇਜੇ ਜਾਂਦੇ।",
    clockScopeExplain: "ਸਾਥੀ ਸਿਰਫ਼ ਇਸ ਪੰਨੇ ਦੀ ਨਮੂਨਾ ਘੜੀ ਦੇ ਬਟਨ ਪੜ੍ਹਦਾ ਹੈ; ਹੋਰ ਐਪਾਂ ਨਹੀਂ ਦੇਖਦਾ।",
    spokenScript:
      "ਸਤ ਸ੍ਰੀ ਅਕਾਲ! ਸਾਥੀ ਤੁਹਾਨੂੰ ਕਦਮ-ਦਰ-ਕਦਮ ਅਲਾਰਮ ਲਗਾਉਣ ਵਿੱਚ ਮਦਦ ਕਰੇਗਾ। ਆਪਣੀ ਭਾਸ਼ਾ ਚੁਣੋ ਅਤੇ ਮਾਰਗਦਰਸ਼ਨ ਸ਼ੁਰੂ ਕਰੋ।",
    draftLabel: "Experimental / Draft (ਪੰਜਾਬੀ): Voice recognition and full UI translation are experimental.",
  }),
  makeExperimentalEntry(
    "ur-IN",
    "اردو",
    "Urdu",
    {
      step1Title: "زبان منتخب کریں",
      step2Title: "اجازتیں اور رازداری",
      step3Title: "رہنمائی شروع کریں",
      micExplain: "مائیکروفون صرف آپ کی الارم درخواست سننے کے لیے استعمال ہوتا ہے؛ آپ ٹائپ بھی کر سکتے ہیں۔",
      privacyExplain: "ذاتی الارم نام، پاس ورڈ یا اسکرین شاٹس کبھی نہیں بھیجے جاتے۔",
      clockScopeExplain: "ساتھی صرف اس صفحے کی نمونہ گھڑی کے بٹن پڑھتا ہے، کسی اور ایپ کو نہیں دیکھتا۔",
      spokenScript:
        "السلام علیکم! ساتھی آپ کو قدم بہ قدم الارم لگانے میں مدد دے گا۔ اپنی زبان منتخب کریں اور رہنمائی شروع کریں۔",
      draftLabel: "Experimental / Draft (اردو): Voice recognition and full UI translation are experimental.",
    },
    "rtl"
  ),
  makeExperimentalEntry("or-IN", "ଓଡ଼ିଆ", "Odia", {
    step1Title: "ଭାଷା ବାଛନ୍ତୁ",
    step2Title: "ଅନୁମତି ଏବଂ ଗୋପନୀୟତା",
    step3Title: "ମାର୍ଗଦର୍ଶନ ଆରମ୍ଭ କରନ୍ତୁ",
    micExplain: "ଆପଣଙ୍କ ଆଲାର୍ମ ଅନୁରୋଧ ଶୁଣିବା ପାଇଁ କେବଳ ମାଇକ୍ରୋଫୋନ୍ ବ୍ୟବହୃତ ହୁଏ; ଆପଣ ଟାଇପ୍ ମଧ୍ୟ କରିପାରିବେ।",
    privacyExplain: "ବ୍ୟକ୍ତିଗତ ଆଲାର୍ମ ନାମ, ପାସୱାର୍ଡ କିମ୍ବା ସ୍କ୍ରିନସଟ୍ କେବେବି ପଠାଯାଏ ନାହିଁ।",
    clockScopeExplain: "ସାଥୀ କେବଳ ଏହି ପୃଷ୍ଠାର ନମୁନା ଘଣ୍ଟାକୁ ପଢ଼େ; ଅନ୍ୟ କୌଣସି ଆପ୍ ଦେଖେ ନାହିଁ।",
    spokenScript:
      "ନମସ୍କାର! ସାଥୀ ଆପଣଙ୍କୁ ଧାପେ ଧାପେ ଆଲାର୍ମ ସେଟ୍ କରିବାରେ ସାହାଯ୍ୟ କରିବ। ଭାଷା ବାଛି ମାର୍ଗଦର୍ଶନ ଆରମ୍ଭ କରନ୍ତୁ।",
    draftLabel: "Experimental / Draft (ଓଡ଼ିଆ): Voice recognition and full UI translation are experimental.",
  }),
  makeExperimentalEntry("as-IN", "অসমীয়া", "Assamese", {
    step1Title: "ভাষা বাছক",
    step2Title: "অনুমতি আৰু গোপনীয়তা",
    step3Title: "নিৰ্দেশনা আৰম্ভ কৰক",
    micExplain: "আপোনাৰ এলাৰ্ম অনুৰোধ শুনিবলৈহে মাইক্ৰ'ফোন ব্যৱহাৰ হয়; আপুনি টাইপো কৰিব পাৰে।",
    privacyExplain: "ব্যক্তিগত এলাৰ্মৰ নাম, পাছৱৰ্ড বা স্ক্ৰীণশ্বট কেতিয়াও পঠিওৱা নহয়।",
    clockScopeExplain: "সাথীয়ে কেৱল এই পৃষ্ঠাৰ নমুনা ঘড়ীৰ বুটাম পঢ়ে; আন কোনো এপ নাচায়।",
    spokenScript:
      "নমস্কাৰ! সাথীয়ে আপোনাক খোজকৈ খোজকৈ এলাৰ্ম চেট কৰাত সহায় কৰিব। ভাষা বাছি নিৰ্দেশনা আৰম্ভ কৰক।",
    draftLabel: "Experimental / Draft (অসমীয়া): Voice recognition and full UI translation are experimental.",
  }),
  makeExperimentalEntry("ne-NP", "नेपाली", "Nepali", {
    step1Title: "भाषा छान्नुहोस्",
    step2Title: "अनुमति र गोपनीयता",
    step3Title: "मार्गदर्शन सुरु गर्नुहोस्",
    micExplain: "तपाईंको अलार्म अनुरोध सुन्न मात्र माइक्रोफोन प्रयोग हुन्छ; तपाईं टाइप पनि गर्न सक्नुहुन्छ।",
    privacyExplain: "व्यक्तिगत अलार्म नाम, पासवर्ड वा स्क्रिनसट कहिल्यै पठाइँदैन।",
    clockScopeExplain: "साथीले यस पृष्ठको नमुना घडी मात्र पढ्छ; अन्य एपहरू हेर्दैन।",
    spokenScript:
      "नमस्ते! साथीले तपाईंलाई चरणबद्ध रूपमा अलार्म सेट गर्न मद्दत गर्छ। आफ्नो भाषा छानेर मार्गदर्शन सुरु गर्नुहोस्।",
    draftLabel: "Experimental / Draft (नेपाली): Voice recognition and full UI translation are experimental.",
  }),
  makeExperimentalEntry(
    "sd-PK",
    "سنڌي",
    "Sindhi",
    {
      step1Title: "ٻولي چونڊيو",
      step2Title: "اجازتون ۽ رازداري",
      step3Title: "رھنمائي شروع ڪريو",
      micExplain: "مائيڪروفون رڳو اوھان جي الارم درخواست ٻڌڻ لاءِ استعمال ٿئي ٿو؛ اوھان ٽائيپ بہ ڪري سگھو ٿا.",
      privacyExplain: "ذاتي الارم نالا، پاسورڊ يا اسڪرين شاٽ ڪڏھن بہ نہ موڪليا ويندا آھن.",
      clockScopeExplain: "ساٿي رڳو ھن صفحي جي نموني گھڙي جا بٽڻ پڙھي ٿو، ٻين ايپس کي نہ ڏسي ٿو.",
      spokenScript:
        "اسلام عليڪم! ساٿي اوھان کي قدم بہ قدم الارم لڳائڻ ۾ مدد ڪندو. پنھنجي ٻولي چونڊيو ۽ رھنمائي شروع ڪريو.",
      draftLabel: "Experimental / Draft (سنڌي): Voice recognition and full UI translation are experimental.",
    },
    "rtl"
  ),
];

export const PRIORITY_LOCALES = LANGUAGE_REGISTRY.filter((l) => l.tier === "priority");
export const EXPERIMENTAL_LOCALES = LANGUAGE_REGISTRY.filter((l) => l.tier === "experimental");

export const DEFAULT_LOCALE = "te-IN";

export function getLanguageEntry(locale: string): LanguageEntry {
  return (
    LANGUAGE_REGISTRY.find((entry) => entry.locale === locale) ??
    LANGUAGE_REGISTRY.find((entry) => entry.locale === DEFAULT_LOCALE)!
  );
}

export function loadSavedLocale(): string {
  try {
    const saved = window.localStorage.getItem(LOCALE_STORAGE_KEY);
    if (saved && LANGUAGE_REGISTRY.some((l) => l.locale === saved)) {
      return saved;
    }
  } catch {
    // Ignore storage errors (private browsing, sandboxed iframes).
  }
  return DEFAULT_LOCALE;
}

export function saveLocale(locale: string): void {
  if (!LANGUAGE_REGISTRY.some((l) => l.locale === locale)) return;
  try {
    window.localStorage.setItem(LOCALE_STORAGE_KEY, locale);
  } catch {
    // Ignore storage errors.
  }
}

export function applyDocumentLanguage(locale: string): void {
  const entry = getLanguageEntry(locale);
  if (typeof document !== "undefined") {
    document.documentElement.lang = entry.locale;
    document.documentElement.dir = entry.dir;
  }
}
