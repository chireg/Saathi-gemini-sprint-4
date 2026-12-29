"""Multilingual locale registry and localized guidance templates for Saathi.

Priority locales:
- te-IN (తెలుగు, LTR) — draft copy awaiting fluent native speaker review
- hi-IN (हिन्दी, LTR) — draft copy awaiting fluent native speaker review
- en-IN (English, LTR)

Extensible registry adds 12 Indian/regional locales marked `experimental` for
voice, clearly distinguishing spoken support from translated UI text.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal


TextDirection = Literal["ltr", "rtl"]
LocaleTier = Literal["priority", "experimental"]
VoiceStatus = Literal["supported", "experimental"]
UiTranslationStatus = Literal["translated", "draft_review", "english_fallback"]


@dataclass(frozen=True)
class LocaleEntry:
    code: str
    native_name: str
    english_name: str
    direction: TextDirection
    tier: LocaleTier
    voice_status: VoiceStatus
    ui_translation_status: UiTranslationStatus
    draft_review_pending: bool
    onboarding_script: str
    permission_accessibility_text: str
    permission_mic_text: str
    review_note: str | None = None

    def to_metadata(self) -> dict[str, object]:
        return {
            "code": self.code,
            "nativeName": self.native_name,
            "englishName": self.english_name,
            "direction": self.direction,
            "tier": self.tier,
            "voiceStatus": self.voice_status,
            "uiTranslationStatus": self.ui_translation_status,
            "draftReviewPending": self.draft_review_pending,
            "onboardingScript": self.onboarding_script,
            "permissionAccessibilityText": self.permission_accessibility_text,
            "permissionMicText": self.permission_mic_text,
            "reviewNote": self.review_note,
        }


LOCALE_REGISTRY: dict[str, LocaleEntry] = {
    # Priority locales
    "te-IN": LocaleEntry(
        code="te-IN",
        native_name="తెలుగు",
        english_name="Telugu",
        direction="ltr",
        tier="priority",
        voice_status="supported",
        ui_translation_status="draft_review",
        draft_review_pending=True,
        onboarding_script="నమస్కారం! నేను సాథీ. మీ క్లాక్ యాప్‌లో అలారం సెట్ చేయడానికి ఒక్కో అడుగు నెమ్మదిగా చూపిస్తాను. నేను మీ అలారాలను ఎప్పుడూ మార్చను లేదా తొలగించను.",
        permission_accessibility_text="క్లాక్ బటన్లను గుర్తించి రంగ్ చూపించడానికి మాత్రమే యాక్సెసిబిలిటీ అనుమతి అవసరం. పాస్‌వర్డ్‌లు లేదా వ్యక్తిగత పేర్లు ఎప్పుడూ పంపబడవు.",
        permission_mic_text="మీరు అలారం సమయం చెప్పడానికి మైక్రోఫోన్ అనుమతి అవసరం. మైక్ లేకపోయినా మీరు టైప్ చేసి కొనసాగవచ్చు.",
        review_note="Draft Telugu copy — awaiting fluent native review.",
    ),
    "hi-IN": LocaleEntry(
        code="hi-IN",
        native_name="हिन्दी",
        english_name="Hindi",
        direction="ltr",
        tier="priority",
        voice_status="supported",
        ui_translation_status="draft_review",
        draft_review_pending=True,
        onboarding_script="नमस्ते! मैं साथी हूँ। मैं आपके क्लॉक ऐप में अलार्म सेट करने में एक-एक आसान कदम बताऊँगा। मैं कभी भी खुद कोई बटन नहीं दबाता।",
        permission_accessibility_text="केवल क्लॉक ऐप के बटन पहचानने और हाईलाइट दिखाने के लिए एक्सेसिबिलिटी अनुमति चाहिए। पासवर्ड या निजी अलार्म नाम कभी नहीं भेजे जाते।",
        permission_mic_text="अलार्म का समय बोलकर बताने के लिए माइक्रोफ़ोन की अनुमति चाहिए। बिना माइक के भी आप लिखकर उपयोग कर सकते हैं।",
        review_note="Draft Hindi copy — awaiting fluent native review.",
    ),
    "en-IN": LocaleEntry(
        code="en-IN",
        native_name="English",
        english_name="English (India)",
        direction="ltr",
        tier="priority",
        voice_status="supported",
        ui_translation_status="translated",
        draft_review_pending=False,
        onboarding_script="Hello! I am Saathi. I will guide you step by step to set your alarm in the Clock app. I never tap buttons for you or delete alarms.",
        permission_accessibility_text="Accessibility access is used only while you are inside Clock to highlight the next button. Passwords, coordinates, and personal alarm labels are never sent.",
        permission_mic_text="Microphone access lets you speak the alarm time and days. If you prefer, you can deny the mic and type or tap quick phrases instead.",
    ),
    # Extensible 12 additional locales (experimental for voice)
    "ta-IN": LocaleEntry(
        code="ta-IN",
        native_name="தமிழ்",
        english_name="Tamil",
        direction="ltr",
        tier="experimental",
        voice_status="experimental",
        ui_translation_status="english_fallback",
        draft_review_pending=True,
        onboarding_script="வணக்கம்! நான் சாத்தி. அலாரம் அமைக்க ஒவ்வொரு படியாக வழிகாட்டுவேன். (சோதனைக் குரல்)",
        permission_accessibility_text="கடிகார பொத்தான்களை மட்டுமே அடையாளம் காண அனுமதி தேவை; கடவுச்சொற்கள் பகிரப்படாது.",
        permission_mic_text="அலாரம் நேரத்தைச் சொல்ல மைக்ரோஃபோன் அனுமதி தேவை; தட்டச்சும் செய்யலாம்.",
        review_note="Experimental voice; UI falls back to English.",
    ),
    "kn-IN": LocaleEntry(
        code="kn-IN",
        native_name="ಕನ್ನಡ",
        english_name="Kannada",
        direction="ltr",
        tier="experimental",
        voice_status="experimental",
        ui_translation_status="english_fallback",
        draft_review_pending=True,
        onboarding_script="ನಮಸ್ಕಾರ! ನಾನು ಸಾಥಿ. ಅಲಾರಾಂ ಹೊಂದಿಸಲು ಹಂತ ಹಂತವಾಗಿ ಮಾರ್ಗದರ್ಶನ ನೀಡುತ್ತೇನೆ. (ಪ್ರಾಯೋಗಿಕ ಧ್ವನಿ)",
        permission_accessibility_text="ಕ್ಲಾಕ್ ಬಟನ್‌ಗಳನ್ನು ಮಾತ್ರ ಗುರುತಿಸಲು ಅನುಮತಿ ಬೇಕು; ಪಾಸ್‌ವರ್ಡ್‌ಗಳನ್ನು ಎಂದಿಗೂ ಕಳುಹಿಸಲಾಗುವುದಿಲ್ಲ.",
        permission_mic_text="ಅಲಾರಾಂ ಸಮಯ ಹೇಳಲು ಮೈಕ್ರೋಫೋನ್ ಅನುಮತಿ ಬೇಕು; ಟೈಪ್ ಕೂಡ ಮಾಡಬಹುದು.",
        review_note="Experimental voice; UI falls back to English.",
    ),
    "ml-IN": LocaleEntry(
        code="ml-IN",
        native_name="മലയാളം",
        english_name="Malayalam",
        direction="ltr",
        tier="experimental",
        voice_status="experimental",
        ui_translation_status="english_fallback",
        draft_review_pending=True,
        onboarding_script="നമസ്കാരം! ഞാൻ സാഥി. അലാറം സജ്ജമാക്കാൻ ഓരോ ഘട്ടമായി സഹായിക്കാം. (പരീക്ഷണ ശബ്ദം)",
        permission_accessibility_text="ക്ലോക്ക് ബട്ടണുകൾ കാണിക്കാൻ മാത്രമാണ് അനുമതി; പാസ്‌വേഡുകൾ ഒരിക്കലും അയക്കില്ല.",
        permission_mic_text="അലാറം സമയം പറയാൻ മൈക്രോഫോൺ അനുമതി ആവശ്യമാണ്; ടൈപ്പ് ചെയ്തും ഉപയോഗിക്കാം.",
        review_note="Experimental voice; UI falls back to English.",
    ),
    "mr-IN": LocaleEntry(
        code="mr-IN",
        native_name="मराठी",
        english_name="Marathi",
        direction="ltr",
        tier="experimental",
        voice_status="experimental",
        ui_translation_status="english_fallback",
        draft_review_pending=True,
        onboarding_script="नमस्कार! मी साथी आहे. अलार्म सेट करण्यासाठी मी टप्प्याटप्प्याने मार्गदर्शन करेन. (प्रायोगिक आवाज)",
        permission_accessibility_text="फक्त क्लॉक अ‍ॅपमधील बटणे दाखवण्यासाठी परवानगी लागते; पासवर्ड कधीही पाठवले जात नाहीत.",
        permission_mic_text="अलार्मची वेळ सांगण्यासाठी मायक्रोफोन परवानगी लागते; तुम्ही टाइपही करू शकता.",
        review_note="Experimental voice; UI falls back to English.",
    ),
    "bn-IN": LocaleEntry(
        code="bn-IN",
        native_name="বাংলা",
        english_name="Bengali",
        direction="ltr",
        tier="experimental",
        voice_status="experimental",
        ui_translation_status="english_fallback",
        draft_review_pending=True,
        onboarding_script="নমস্কার! আমি সাথী। অ্যালার্ম সেট করতে ধাপে ধাপে সাহায্য করব। (পরীক্ষামূলক ভয়েস)",
        permission_accessibility_text="শুধুমাত্র ঘড়ির বোতাম হাইলাইট করতে অনুমতি লাগে; কোনো পাসওয়ার্ড পাঠানো হয় না।",
        permission_mic_text="অ্যালার্মের সময় বলতে মাইক্রোফোন অনুমতি লাগে; টাইপ করেও চালাতে পারবেন।",
        review_note="Experimental voice; UI falls back to English.",
    ),
    "gu-IN": LocaleEntry(
        code="gu-IN",
        native_name="ગુજરાતી",
        english_name="Gujarati",
        direction="ltr",
        tier="experimental",
        voice_status="experimental",
        ui_translation_status="english_fallback",
        draft_review_pending=True,
        onboarding_script="નમસ્તે! હું સાથી છું. અલાર્મ સેટ કરવા માટે પગલે પગલે માર્ગદર્શન આપીશ. (પ્રાયોગિક અવાજ)",
        permission_accessibility_text="માત્ર ક્લોક બટનો બતાવવા માટે પરવાનગી જરૂરી છે; પાસવર્ડ ક્યારેય મોકલાતા નથી.",
        permission_mic_text="અલાર્મનો સમય બોલવા માટે માઇક્રોફોન પરવાનગી જરૂરી છે; તમે ટાઇપ પણ કરી શકો છો.",
        review_note="Experimental voice; UI falls back to English.",
    ),
    "pa-IN": LocaleEntry(
        code="pa-IN",
        native_name="ਪੰਜਾਬੀ",
        english_name="Punjabi",
        direction="ltr",
        tier="experimental",
        voice_status="experimental",
        ui_translation_status="english_fallback",
        draft_review_pending=True,
        onboarding_script="ਸਤ ਸ੍ਰੀ ਅਕਾਲ! ਮੈਂ ਸਾਥੀ ਹਾਂ। ਅਲਾਰਮ ਸੈੱਟ ਕਰਨ ਵਿੱਚ ਕਦਮ-ਦਰ-ਕਦਮ ਮਦਦ ਕਰਾਂਗਾ। (ਪ੍ਰਯੋਗਾਤਮਕ ਆਵਾਜ਼)",
        permission_accessibility_text="ਸਿਰਫ਼ ਕਲਾਕ ਬਟਨ ਦਿਖਾਉਣ ਲਈ ਇਜਾਜ਼ਤ ਚਾਹੀਦੀ ਹੈ; ਪਾਸਵਰਡ ਕਦੇ ਨਹੀਂ ਭੇਜੇ ਜਾਂਦੇ।",
        permission_mic_text="ਅਲਾਰਮ ਦਾ ਸਮਾਂ ਬੋਲਣ ਲਈ ਮਾਈਕ੍ਰੋਫ਼ੋਨ ਇਜਾਜ਼ਤ ਚਾਹੀਦੀ ਹੈ; ਤੁਸੀਂ ਟਾਈਪ ਵੀ ਕਰ ਸਕਦੇ ਹੋ।",
        review_note="Experimental voice; UI falls back to English.",
    ),
    "ur-IN": LocaleEntry(
        code="ur-IN",
        native_name="اردو",
        english_name="Urdu",
        direction="rtl",
        tier="experimental",
        voice_status="experimental",
        ui_translation_status="english_fallback",
        draft_review_pending=True,
        onboarding_script="السلام علیکم! میں ساتھی ہوں۔ الارم لگانے میں قدم بہ قدم رہنمائی کروں گا۔ (تجرباتی آواز)",
        permission_accessibility_text="صرف گھڑی کے بٹن دکھانے کے لیے اجازت درکار ہے؛ پاس ورڈ کبھی نہیں بھیجے جاتے۔",
        permission_mic_text="الارم کا وقت بولنے کے لیے مائیکروفون کی اجازت درکار ہے؛ آپ ٹائپ بھی کر سکتے ہیں۔",
        review_note="Experimental voice (RTL); UI falls back to English.",
    ),
    "or-IN": LocaleEntry(
        code="or-IN",
        native_name="ଓଡ଼ିଆ",
        english_name="Odia",
        direction="ltr",
        tier="experimental",
        voice_status="experimental",
        ui_translation_status="english_fallback",
        draft_review_pending=True,
        onboarding_script="ନମସ୍କାର! ମୁଁ ସାଥୀ। ଆଲାର୍ମ ସେଟ୍ କରିବାରେ ଧାପେ ଧାପେ ସାହାଯ୍ୟ କରିବି। (ପରୀକ୍ଷାମୂଳକ ସ୍ୱର)",
        permission_accessibility_text="କେବଳ ଘଣ୍ଟା ବଟନ୍ ଦେଖାଇବା ପାଇଁ ଅନୁମତି ଦରକାର; ପାସୱାର୍ଡ କେବେ ପଠାଯାଏ ନାହିଁ।",
        permission_mic_text="ଆଲାର୍ମ ସମୟ କହିବା ପାଇଁ ମାଇକ୍ରୋଫୋନ୍ ଅନୁମତି ଦରକାର; ଆପଣ ଟାଇପ୍ ମଧ୍ୟ କରିପାରିବେ।",
        review_note="Experimental voice; UI falls back to English.",
    ),
    "as-IN": LocaleEntry(
        code="as-IN",
        native_name="অসমীয়া",
        english_name="Assamese",
        direction="ltr",
        tier="experimental",
        voice_status="experimental",
        ui_translation_status="english_fallback",
        draft_review_pending=True,
        onboarding_script="নমস্কাৰ! মই সাথী। এলাৰ্ম ছেট কৰাত ধাপে ধাপে সহায় কৰিম। (পৰীক্ষামূলক কণ্ঠ)",
        permission_accessibility_text="কেৱল ঘড়ীৰ বুটাম দেখুৱাবলৈ অনুমতি লাগে; পাছৱৰ্ড কেতিয়াও পঠিওৱা নহয়।",
        permission_mic_text="এলাৰ্মৰ সময় ক'বলৈ মাইক্ৰ'ফোন অনুমতি লাগে; আপুনি টাইপো কৰিব পাৰে।",
        review_note="Experimental voice; UI falls back to English.",
    ),
    "ne-NP": LocaleEntry(
        code="ne-NP",
        native_name="नेपाली",
        english_name="Nepali",
        direction="ltr",
        tier="experimental",
        voice_status="experimental",
        ui_translation_status="english_fallback",
        draft_review_pending=True,
        onboarding_script="नमस्ते! म साथी हुँ। अलार्म सेट गर्न चरणबद्ध रूपमा सहयोग गर्नेछु। (प्रयोगात्मक आवाज)",
        permission_accessibility_text="घडीका बटन मात्र देखाउन अनुमति चाहिन्छ; पासवर्ड कहिल्यै पठाइँदैन।",
        permission_mic_text="अलार्मको समय भन्न माइक्रोफोन अनुमति चाहिन्छ; तपाईं टाइप पनि गर्न सक्नुहुन्छ।",
        review_note="Experimental voice; UI falls back to English.",
    ),
    "sd-PK": LocaleEntry(
        code="sd-PK",
        native_name="سنڌي",
        english_name="Sindhi",
        direction="rtl",
        tier="experimental",
        voice_status="experimental",
        ui_translation_status="english_fallback",
        draft_review_pending=True,
        onboarding_script="اسلام عليڪم! مان ساٿي آهيان. الارم لڳائڻ ۾ قدم بہ قدم رهنمائي ڪندس. (تجرباتي آواز)",
        permission_accessibility_text="صرف گھڙيءَ جا بٽڻ ڏيکارڻ لاءِ اجازت گھرجي؛ پاسورڊ ڪڏهن به نه موڪليا ويندا.",
        permission_mic_text="الارم جو وقت ٻڌائڻ لاءِ مائڪروفون جي اجازت گھرجي؛ توهان ٽائپ پڻ ڪري سگھو ٿا.",
        review_note="Experimental voice (RTL); UI falls back to English.",
    ),
}

DAY_NAMES: dict[str, dict[str, str]] = {
    "en-IN": {
        "SU": "Sunday",
        "MO": "Monday",
        "TU": "Tuesday",
        "WE": "Wednesday",
        "TH": "Thursday",
        "FR": "Friday",
        "SA": "Saturday",
    },
    # Draft Hindi day names — awaiting fluent review
    "hi-IN": {
        "SU": "रविवार",
        "MO": "सोमवार",
        "TU": "मंगलवार",
        "WE": "बुधवार",
        "TH": "गुरुवार",
        "FR": "शुक्रवार",
        "SA": "शनिवार",
    },
    # Draft Telugu day names — awaiting fluent review
    "te-IN": {
        "SU": "ఆదివారం",
        "MO": "సోమవారం",
        "TU": "మంగళవారం",
        "WE": "బుధవారం",
        "TH": "గురువారం",
        "FR": "శుక్రవారం",
        "SA": "శనివారం",
    },
}

TEMPLATES: dict[str, dict[str, str]] = {
    "en-IN": {
        "cue_tap_here": "Tap here",
        "ask_goal": "Tell me the alarm time and days you want, like 6:30 AM weekdays.",
        "tap_alarm_tab": "You are on Timer. Tap the Alarm tab to set an alarm.",
        "tap_add_alarm": "Tap Add Alarm to create your {time} ({days}) alarm.",
        "tap_alarm_row": "Open the existing {time} alarm so we can update it without making a duplicate.",
        "wrong_saved_time": "You set {actual_time} instead of {time}. Tap that alarm to fix the time.",
        "tap_am": "Tap AM. Your {time_digits} digits stay the same.",
        "tap_pm": "Tap PM. Your {time_digits} digits stay the same.",
        "set_hour": "Set the hour to {hour12} ({period}).",
        "set_minute": "Set the minutes to {minute:02d}.",
        "tap_repeat": "Tap Repeat to choose which days the alarm rings.",
        "oneplus_select_preset": "Tap {label}.",
        "oneplus_time_wheel": "Set {time} on the highlighted time picker, then say next or tap Done.",
        "oneplus_tap_done": "Tap {label} to save your alarm.",
        "turn_off_day": "Turn off {day}.",
        "turn_on_day": "Turn {day} back on so it stays included.",
        "tap_save": "Everything matches {time} ({days}). Tap Save.",
        "tap_back_to_save": "All days match {days}. Go back to save the alarm.",
        "tap_enable_switch": "Your {time} ({days}) alarm is saved but switched off. Turn the switch on.",
        "verify_duplicate": "There are multiple {time} alarms. Tap the one you want to edit so I do not guess.",
        "verify_missing_state": "I cannot confirm which days are selected on this screen yet. Open the alarm repeat days to check.",
        "verified_complete": "Done! Your {time} ({days}) alarm is saved and turned on.",
        "missing_control": "I cannot find the right button on this screen. Nothing was highlighted. Check the Clock screen and try again.",
        "stuck_help": "We seem stuck on this step. You can tap Repeat, type the change, or Pause anytime.",
        "back_before_save_notice": "That edit was not saved yet. Let us reopen the existing alarm instead of creating a duplicate.",
        "paused_left_clock": "Paused because you left the Clock app. Open Clock and resume when ready.",
        "paused_permission": "Paused because a required permission was revoked. Re-enable it to continue.",
        "paused_locked": "Paused because the screen is locked.",
        "paused_user": "Guidance paused. Resume whenever you are ready.",
        "resumed": "Welcome back. Checking the current Clock screen.",
        "goal_updated": "Updated your goal to {time} ({days}).",
        "language_switched": "Okay, continuing in English.",
        "stopped": "Guidance stopped. Your alarms were not changed.",
        "repeat_unavailable": "There is no previous hint yet. Tell me the alarm you want to set.",
        "days_daily": "daily",
        "days_weekdays": "Monday to Friday",
        "ui_notice_draft": "",
    },
    # Draft Hindi templates — awaiting fluent native review
    "hi-IN": {
        "cue_tap_here": "यहाँ टैप करें",
        "ask_goal": "कृपया बताएं कि आप किस समय और किन दिनों के लिए अलार्म चाहते हैं, जैसे सुबह 6:30 बजे सप्ताह के दिन।",
        "tap_alarm_tab": "आप अभी टाइमर पर हैं। अलार्म टैब पर टैप करें।",
        "tap_add_alarm": "{time} ({days}) का अलार्म बनाने के लिए नया अलार्म बटन टैप करें।",
        "tap_alarm_row": "डुप्लीकेट बनाए बिना बदलाव के लिए मौजूदा {time} अलार्म खोलें।",
        "wrong_saved_time": "आपने {time} की जगह {actual_time} सेट कर दिया। समय सही करने के लिए उस अलार्म पर टैप करें।",
        "tap_am": "AM टैप करें। आपके {time_digits} के अंक वही रहेंगे।",
        "tap_pm": "PM टैप करें। आपके {time_digits} के अंक वही रहेंगे।",
        "set_hour": "घंटा {hour12} ({period}) सेट करें।",
        "set_minute": "मिनट {minute:02d} सेट करें।",
        "tap_repeat": "अलार्म के दिन चुनने के लिए दोहराएं (Repeat) टैप करें।",
        "oneplus_select_preset": "{label} दबाएं।",
        "oneplus_time_wheel": "हाईलाइट किए गए टाइम पिकर पर {time} सेट करें, फिर अगला कहें या Done दबाएं।",
        "oneplus_tap_done": "अपना अलार्म सेव करने के लिए {label} दबाएं।",
        "turn_off_day": "{day} बंद करें।",
        "turn_on_day": "{day} फिर से चालू करें ताकि वह शामिल रहे।",
        "tap_save": "सब कुछ {time} ({days}) से मेल खाता है। सेव पर टैप करें।",
        "tap_back_to_save": "सभी दिन {days} सही हैं। अलार्म सेव करने के लिए वापस जाएं।",
        "tap_enable_switch": "आपका {time} ({days}) अलार्म सेव है लेकिन बंद है। इसे चालू करें।",
        "verify_duplicate": "{time} के एक से ज़्यादा अलार्म हैं। कृपया वही चुनें जिसे आप बदलना चाहते हैं।",
        "verify_missing_state": "अभी यह पुष्टि नहीं हो पा रही कि कौन से दिन चुने हैं। कृपया दोहराने वाले दिन खोलकर जांचें।",
        "verified_complete": "हो गया! आपका {time} ({days}) अलार्म सेव है और चालू है।",
        "missing_control": "इस स्क्रीन पर सही बटन नहीं मिला। कोई रिंग नहीं दिखाई गई। कृपया स्क्रीन देखकर फिर कोशिश करें।",
        "stuck_help": "इस चरण पर रुकावट लग रही है। आप फिर से सुनें, लिखकर बताएं या रोकें चुन सकते हैं।",
        "back_before_save_notice": "यह बदलाव सेव नहीं हुआ था। डुप्लीकेट बनाने के बजाय मौजूदा अलार्म दोबारा खोलें।",
        "paused_left_clock": "आपने क्लॉक ऐप छोड़ दिया इसलिए मार्गदर्शन रुका है। वापस आकर जारी रखें।",
        "paused_permission": "ज़रूरी अनुमति हट जाने के कारण मार्गदर्शन रुका है।",
        "paused_locked": "स्क्रीन लॉक होने के कारण मार्गदर्शन रुका है।",
        "paused_user": "मार्गदर्शन रुका हुआ है। तैयार होने पर जारी रखें।",
        "resumed": "फिर से स्वागत है। मौजूदा क्लॉक स्क्रीन देख रहा हूँ।",
        "goal_updated": "लक्ष्य अपडेट हुआ: {time} ({days})।",
        "language_switched": "ठीक है, अब हिन्दी में जारी रखेंगे।",
        "stopped": "मार्गदर्शन बंद कर दिया गया। आपके अलार्म बदले नहीं गए।",
        "repeat_unavailable": "अभी कोई पिछला निर्देश नहीं है। कृपया अलार्म का समय बताएं।",
        "days_daily": "रोज़ाना",
        "days_weekdays": "सोमवार से शुक्रवार",
        "ui_notice_draft": "ड्राफ़्ट हिन्दी टेक्स्ट — समीक्षा प्रतीक्षित।",
    },
    # Draft Telugu templates — awaiting fluent native review
    "te-IN": {
        "cue_tap_here": "ఇక్కడ నొక్కండి",
        "ask_goal": "మీకు ఏ సమయానికి మరియు ఏ రోజులకు అలారం కావాలో చెప్పండి, ఉదాహరణకు ఉదయం 6:30 వారం రోజులు.",
        "tap_alarm_tab": "మీరు ప్రస్తుతం టైమర్‌లో ఉన్నారు. అలారం ట్యాబ్‌ను నొక్కండి.",
        "tap_add_alarm": "{time} ({days}) అలారం కోసం కొత్త అలారం బటన్ నొక్కండి.",
        "tap_alarm_row": "డూప్లికేట్ లేకుండా మార్చడానికి ఉన్న {time} అలారం తెరవండి.",
        "wrong_saved_time": "మీరు {time} బదులుగా {actual_time} సెట్ చేశారు. సమయం సరిచేయడానికి ఆ అలారం నొక్కండి.",
        "tap_am": "AM నొక్కండి. మీ {time_digits} అంకెలు అలాగే ఉంటాయి.",
        "tap_pm": "PM నొక్కండి. మీ {time_digits} అంకెలు అలాగే ఉంటాయి.",
        "set_hour": "గంటను {hour12} ({period}) గా సెట్ చేయండి.",
        "set_minute": "నిమిషాలను {minute:02d} గా సెట్ చేయండి.",
        "tap_repeat": "రోజులను ఎంచుకోవడానికి రిపీట్ (Repeat) నొక్కండి.",
        "oneplus_select_preset": "{label} నొక్కండి.",
        "oneplus_time_wheel": "హైలైట్ చేసిన టైమ్ పికర్‌లో {time} సెట్ చేసి, తర్వాత అనండి లేదా Done నొక్కండి.",
        "oneplus_tap_done": "మీ అలారం సేవ్ చేయడానికి {label} నొక్కండి.",
        "turn_off_day": "{day} ను ఆఫ్ చేయండి.",
        "turn_on_day": "{day} ను మళ్లీ ఆన్ చేయండి.",
        "tap_save": "అన్నీ {time} ({days}) కు సరిపోయాయి. సేవ్ నొక్కండి.",
        "tap_back_to_save": "రోజులన్నీ {days} సరిగా ఉన్నాయి. సేవ్ చేయడానికి వెనక్కి వెళ్లండి.",
        "tap_enable_switch": "మీ {time} ({days}) అలారం సేవ్ అయి ఉంది కానీ ఆఫ్‌లో ఉంది. స్విచ్ ఆన్ చేయండి.",
        "verify_duplicate": "{time} కు ఒకటి కంటే ఎక్కువ అలారాలు ఉన్నాయి. మీరు మార్చాలనుకున్న దానిని ఎంచుకోండి.",
        "verify_missing_state": "ఏ రోజులు ఎంచుకున్నారో ఇప్పుడు నిర్ధారించలేకపోతున్నాను. దయచేసి రిపీట్ రోజులను తెరిచి చూడండి.",
        "verified_complete": "అయిపోయింది! మీ {time} ({days}) అలారం సేవ్ అయి ఆన్‌లో ఉంది.",
        "missing_control": "ఈ స్క్రీన్‌లో సరైన బటన్ కనిపించలేదు. దయచేసి క్లాక్ స్క్రీన్ చూసి మళ్లీ ప్రయత్నించండి.",
        "stuck_help": "ఈ దశలో ఆగినట్లుంది. మీరు మళ్లీ వినండి, టైప్ చేయండి లేదా పాజ్ చేయండి.",
        "back_before_save_notice": "ఈ మార్పు సేవ్ కాలేదు. కొత్త అలారం కాకుండా ఉన్న దానినే మళ్లీ తెరుద్దాం.",
        "paused_left_clock": "మీరు క్లాక్ యాప్ నుండి బయటకు వెళ్లినందున ఆపాను. తిరిగి వచ్చి కొనసాగించండి.",
        "paused_permission": "అవసరమైన అనుమతి తొలగించబడినందున ఆపాను.",
        "paused_locked": "స్క్రీన్ లాక్ అయినందున ఆపాను.",
        "paused_user": "మార్గదర్శకత్వం పాజ్ చేయబడింది. సిద్ధంగా ఉన్నప్పుడు కొనసాగించండి.",
        "resumed": "తిరిగి స్వాగతం. ప్రస్తుత క్లాక్ స్క్రీన్‌ను చూస్తున్నాను.",
        "goal_updated": "లక్ష్యం మార్చబడింది: {time} ({days}).",
        "language_switched": "సరే, ఇక తెలుగులో కొనసాగిస్తాను.",
        "stopped": "మార్గదర్శకత్వం ఆపబడింది. మీ అలారాలు మార్చబడలేదు.",
        "repeat_unavailable": "ఇంకా ముందు సూచన లేదు. మీకు కావలసిన అలారం సమయం చెప్పండి.",
        "days_daily": "ప్రతిరోజూ",
        "days_weekdays": "సోమవారం నుండి శుక్రవారం",
        "ui_notice_draft": "డ్రాఫ్ట్ తెలుగు టెక్స్ట్ — సమీక్ష పెండింగ్‌లో ఉంది.",
    },
}


def is_supported_locale(code: str) -> bool:
    """Return True if code matches one of the 15 registered locales (exact or language prefix)."""
    if code in LOCALE_REGISTRY:
        return True
    prefix = code.split("-")[0].lower()
    return any(key.split("-")[0].lower() == prefix for key in LOCALE_REGISTRY)


def resolve_locale(code: str) -> LocaleEntry:
    """Resolve a locale code to its registry entry, defaulting safely to en-IN."""
    if code in LOCALE_REGISTRY:
        return LOCALE_REGISTRY[code]
    prefix = code.split("-")[0].lower()
    for key, entry in LOCALE_REGISTRY.items():
        if key.split("-")[0].lower() == prefix:
            return entry
    return LOCALE_REGISTRY["en-IN"]


def _template_locale(code: str) -> str:
    resolved = resolve_locale(code).code
    if resolved in TEMPLATES:
        return resolved
    return "en-IN"


def format_time_12h(hour24: int, minute: int) -> tuple[int, str, str, str]:
    period = "AM" if hour24 < 12 else "PM"
    hour12 = hour24 % 12
    if hour12 == 0:
        hour12 = 12
    digits = f"{hour12}:{minute:02d}"
    return hour12, period, digits, f"{digits} {period}"


def format_day_name(locale: str, day_code: str) -> str:
    tloc = _template_locale(locale)
    return DAY_NAMES.get(tloc, DAY_NAMES["en-IN"]).get(day_code, day_code)


def format_days_summary(locale: str, days: list[str]) -> str:
    tloc = _template_locale(locale)
    t = TEMPLATES[tloc]
    day_set = set(days)
    if day_set == {"SU", "MO", "TU", "WE", "TH", "FR", "SA"}:
        return t["days_daily"]
    if day_set == {"MO", "TU", "WE", "TH", "FR"}:
        return t["days_weekdays"]
    return ", ".join(format_day_name(locale, d) for d in days)


def render_template(locale: str, key: str, **kwargs: object) -> str:
    tloc = _template_locale(locale)
    template = TEMPLATES[tloc].get(key) or TEMPLATES["en-IN"][key]
    return template.format(**kwargs)


def list_locales() -> list[dict[str, object]]:
    return [entry.to_metadata() for entry in LOCALE_REGISTRY.values()]
