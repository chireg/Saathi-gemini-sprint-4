package com.saathi.app.languages

import android.content.Context

data class OnboardingCopy(
    val welcomeTitle: String,
    val step1LanguageTitle: String,
    val step2AccessibilityTitle: String,
    val step2AccessibilityBody: String,
    val step3MicPrivacyTitle: String,
    val step3MicPrivacyBody: String,
    val listenLabel: String,
    val stopReadingLabel: String,
)

data class LanguageEntry(
    val locale: String,
    val nativeName: String,
    val englishName: String,
    val isRtl: Boolean = false,
    val priority: Boolean = false,
    val voiceExperimental: Boolean = false,
    val translationDraft: Boolean = false,
    val uiTranslated: Boolean = false,
    val onboarding: OnboardingCopy,
) {
    fun displayLabel(): String = buildString {
        append(nativeName)
        append(" (")
        append(englishName)
        if (voiceExperimental) append(" · experimental")
        if (translationDraft) append(" · draft")
        if (isRtl) append(" · RTL")
        append(")")
    }
}

object LanguageRegistry {
    const val DEFAULT_LOCALE = "te-IN"
    private const val PREFS_NAME = "saathi_prefs"
    private const val KEY_LOCALE = "locale"

    val supported: List<LanguageEntry> = listOf(
        // Priority locales (te-IN, hi-IN, en-IN)
        LanguageEntry(
            locale = "te-IN",
            nativeName = "తెలుగు",
            englishName = "Telugu",
            priority = true,
            translationDraft = true,
            uiTranslated = true,
            onboarding = OnboardingCopy(
                welcomeTitle = "సాథి — సులభమైన 3 దశల సెటప్ (డ్రాఫ్ట్)",
                step1LanguageTitle = "1. మీ భాషను ఎంచుకోండి",
                step2AccessibilityTitle = "2. గూగుల్ క్లాక్ హైలైట్ అనుమతి",
                step2AccessibilityBody = "మీరు సెషన్ ప్రారంభించినప్పుడు మాత్రమే సాథి గూగుల్ క్లాక్ బటన్లను చూపిస్తుంది. ఇది ఎప్పుడూ స్వయంగా ట్యాప్ చేయదు, స్క్రీన్‌షాట్లు తీయదు లేదా వ్యక్తిగత అలారం పేర్లను చదవదు.",
                step3MicPrivacyTitle = "3. మైక్రోఫోన్ మరియు గోప్యత",
                step3MicPrivacyBody = "మీ మాట వినడానికి మైక్రోఫోన్ అనుమతి అవసరం. సురక్షిత బటన్ సమాచారం మరియు అలారం సమయాలు మాత్రమే పంపబడతాయి. క్లాక్ మూసినప్పుడు లేదా స్క్రీన్ లాక్ అయినప్పుడు మార్గదర్శకత్వం వెంటనే ఆగిపోతుంది.",
                listenLabel = "వినండి",
                stopReadingLabel = "చదవడం ఆపండి",
            ),
        ),
        LanguageEntry(
            locale = "hi-IN",
            nativeName = "हिन्दी",
            englishName = "Hindi",
            priority = true,
            translationDraft = true,
            uiTranslated = true,
            onboarding = OnboardingCopy(
                welcomeTitle = "साथी — आसान 3-चरण सेटअप (ड्राफ़्ट)",
                step1LanguageTitle = "1. अपनी भाषा चुनें",
                step2AccessibilityTitle = "2. गूगल क्लॉक हाईलाइट अनुमति",
                step2AccessibilityBody = "जब आप सत्र शुरू करते हैं, तभी साथी गूगल क्लॉक के बटन दिखाता है। यह कभी खुद टैप नहीं करता, स्क्रीनशॉट नहीं लेता, और निजी अलार्म नाम या पासवर्ड नहीं पढ़ता।",
                step3MicPrivacyTitle = "3. माइक्रोफ़ोन और गोपनीयता",
                step3MicPrivacyBody = "आपकी आवाज़ सुनने के लिए माइक्रोफ़ोन अनुमति चाहिए। केवल सुरक्षित कंट्रोल और अलार्म समय ही भेजे जाते हैं। क्लॉक छोड़ने या स्क्रीन लॉक होने पर मार्गदर्शन तुरंत रुक जाता है।",
                listenLabel = "सुनें",
                stopReadingLabel = "पढ़ना रोकें",
            ),
        ),
        LanguageEntry(
            locale = "en-IN",
            nativeName = "English",
            englishName = "English",
            priority = true,
            uiTranslated = true,
            onboarding = OnboardingCopy(
                welcomeTitle = "Saathi — Calm 3-Step Setup",
                step1LanguageTitle = "1. Choose your language",
                step2AccessibilityTitle = "2. Highlight permission for Google Clock",
                step2AccessibilityBody = "Saathi highlights buttons only inside Google Clock during an active session. It never taps for you, never takes screenshots, and never reads personal alarm labels, text fields, or passwords.",
                step3MicPrivacyTitle = "3. Microphone & privacy",
                step3MicPrivacyBody = "Microphone access lets you speak naturally. Only safe button types and alarm times are sent to your configured server. Coordinates stay on this phone, and leaving Clock or locking the screen immediately pauses guidance.",
                listenLabel = "Listen aloud",
                stopReadingLabel = "Stop reading",
            ),
        ),
        // Extensible 12 Indian languages (experimental for voice, localized onboarding draft copy)
        LanguageEntry(
            locale = "ta-IN",
            nativeName = "தமிழ்",
            englishName = "Tamil",
            voiceExperimental = true,
            translationDraft = true,
            onboarding = OnboardingCopy(
                welcomeTitle = "சாத்தி — எளிய 3 படி அமைப்பு (சோதனை)",
                step1LanguageTitle = "1. உங்கள் மொழியைத் தேர்ந்தெடுக்கவும்",
                step2AccessibilityTitle = "2. கூகுள் கிளாக் வழிகாட்டி அனுமதி",
                step2AccessibilityBody = "நீங்கள் தொடங்கும் போது மட்டுமே சாத்தி கூகுள் கிளாக் பொத்தான்களைக் காட்டும். இது தானாக அழுத்தாது, ஸ்கிரீன்ஷாட் எடுக்காது, தனிப்பட்ட அலாரம் பெயர்களைப் படிக்காது.",
                step3MicPrivacyTitle = "3. மைக்ரோஃபோன் மற்றும் தனியுரிமை",
                step3MicPrivacyBody = "உங்கள் குரலைக் கேட்க மைக்ரோஃபோன் அனுமதி தேவை. பாதுகாப்பான பொத்தான் தகவலும் அலாரம் நேரமும் மட்டுமே அனுப்பப்படும். கிளாக்கை விட்டு வெளியேறினால் உடனே நிற்கும்.",
                listenLabel = "கேளுங்கள்",
                stopReadingLabel = "நிறுத்து",
            ),
        ),
        LanguageEntry(
            locale = "kn-IN",
            nativeName = "ಕನ್ನಡ",
            englishName = "Kannada",
            voiceExperimental = true,
            translationDraft = true,
            onboarding = OnboardingCopy(
                welcomeTitle = "ಸಾಥಿ — ಸುಲಭ 3 ಹಂತದ ಸೆಟಪ್ (ಪ್ರಾಯೋಗಿಕ)",
                step1LanguageTitle = "1. ನಿಮ್ಮ ಭಾಷೆಯನ್ನು ಆಯ್ಕೆಮಾಡಿ",
                step2AccessibilityTitle = "2. ಗೂಗಲ್ ಕ್ಲಾಕ್ ಹೈಲೈಟ್ ಅನುಮತಿ",
                step2AccessibilityBody = "ನೀವು ಸೆಷನ್ ಪ್ರಾರಂಭಿಸಿದಾಗ ಮಾತ್ರ ಸಾಥಿ ಗೂಗಲ್ ಕ್ಲಾಕ್ ಬಟನ್‌ಗಳನ್ನು ತೋರಿಸುತ್ತದೆ. ಇದು ತಾನಾಗಿಯೇ ಟ್ಯಾಪ್ ಮಾಡುವುದಿಲ್ಲ, ಸ್ಕ್ರೀನ್‌ಶಾಟ್ ತೆಗೆಯುವುದಿಲ್ಲ, ವೈಯಕ್ತಿಕ ಅಲಾರಾಂ ಹೆಸರುಗಳನ್ನು ಓದುವುದಿಲ್ಲ.",
                step3MicPrivacyTitle = "3. ಮೈಕ್ರೋಫೋನ್ ಮತ್ತು ಗೌಪ್ಯತೆ",
                step3MicPrivacyBody = "ನಿಮ್ಮ ಧ್ವನಿ ಕೇಳಲು ಮೈಕ್ರೋಫೋನ್ ಅನುಮತಿ ಬೇಕು. ಸುರಕ್ಷಿತ ಬಟನ್ ಮಾಹಿತಿ ಮತ್ತು ಅಲಾರಾಂ ಸಮಯ ಮಾತ್ರ ಕಳುಹಿಸಲಾಗುತ್ತದೆ. ಕ್ಲಾಕ್ ಬಿಟ್ಟರೆ ತಕ್ಷಣ ವಿರಾಮವಾಗುತ್ತದೆ.",
                listenLabel = "ಕೇಳಿ",
                stopReadingLabel = "ನಿಲ್ಲಿಸಿ",
            ),
        ),
        LanguageEntry(
            locale = "ml-IN",
            nativeName = "മലയാളം",
            englishName = "Malayalam",
            voiceExperimental = true,
            translationDraft = true,
            onboarding = OnboardingCopy(
                welcomeTitle = "സാഥി — ലളിതമായ 3 ഘട്ട സജ്ജീകരണം (പരീക്ഷണാത്മകം)",
                step1LanguageTitle = "1. നിങ്ങളുടെ ഭാഷ തിരഞ്ഞെടുക്കുക",
                step2AccessibilityTitle = "2. ഗൂഗിൾ ക്ലോക്ക് ഹൈലൈറ്റ് അനുമതി",
                step2AccessibilityBody = "നിങ്ങൾ ആരംഭിക്കുമ്പോൾ മാത്രമേ സാഥി ഗൂഗിൾ ക്ലോക്ക് ബട്ടണുകൾ കാണിക്കൂ. ഇത് സ്വയം ടാപ്പ് ചെയ്യില്ല, സ്ക്രീൻഷോട്ട് എടുക്കില്ല, സ്വകാര്യ അലാറം പേരുകൾ വായിക്കില്ല.",
                step3MicPrivacyTitle = "3. മൈക്രോഫോണും സ്വകാര്യതയും",
                step3MicPrivacyBody = "നിങ്ങളുടെ ശബ്ദം കേൾക്കാൻ മൈക്രോഫോൺ അനുമതി ആവശ്യമാണ്. സുരക്ഷിത ബട്ടൺ വിവരങ്ങളും അലാറം സമയവും മാത്രമേ അയയ്ക്കൂ. ക്ലോക്ക് വിട്ടാൽ ഉടൻ നിർത്തും.",
                listenLabel = "കേൾക്കുക",
                stopReadingLabel = "നിർത്തുക",
            ),
        ),
        LanguageEntry(
            locale = "mr-IN",
            nativeName = "मराठी",
            englishName = "Marathi",
            voiceExperimental = true,
            translationDraft = true,
            onboarding = OnboardingCopy(
                welcomeTitle = "साथी — सोपे 3 टप्पे (प्रायोगिक)",
                step1LanguageTitle = "1. तुमची भाषा निवडा",
                step2AccessibilityTitle = "2. गूगल क्लॉक हायलाइट परवानगी",
                step2AccessibilityBody = "तुम्ही सत्र सुरू केल्यावरच साथी गूगल क्लॉकची बटणे दाखवतो. तो स्वतः टॅप करत नाही, स्क्रीनशॉट घेत नाही आणि वैयक्तिक अलार्म नावे वाचत नाही.",
                step3MicPrivacyTitle = "3. मायक्रोफोन आणि गोपनीयता",
                step3MicPrivacyBody = "तुमचा आवाज ऐकण्यासाठी मायक्रोफोन परवानगी लागते. फक्त सुरक्षित बटण माहिती व अलार्म वेळ पाठवली जाते. क्लॉक बंद करताच मार्गदर्शन थांबते.",
                listenLabel = "ऐका",
                stopReadingLabel = "थांबवा",
            ),
        ),
        LanguageEntry(
            locale = "bn-IN",
            nativeName = "বাংলা",
            englishName = "Bengali",
            voiceExperimental = true,
            translationDraft = true,
            onboarding = OnboardingCopy(
                welcomeTitle = "সাথী — সহজ ৩ ধাপের সেটআপ (পরীক্ষামূলক)",
                step1LanguageTitle = "1. আপনার ভাষা বেছে নিন",
                step2AccessibilityTitle = "2. গুগল ক্লক হাইলাইট অনুমতি",
                step2AccessibilityBody = "আপনি সেশন শুরু করলেই কেবল সাথী গুগল ক্লকের বোতাম দেখায়। এটি নিজে ট্যাপ করে না, স্ক্রিনশট নেয় না এবং ব্যক্তিগত অ্যালার্মের নাম পড়ে না।",
                step3MicPrivacyTitle = "3. মাইক্রোফোন ও গোপনীয়তা",
                step3MicPrivacyBody = "আপনার কথা শোনার জন্য মাইক্রোফোন অনুমতি প্রয়োজন। কেবল নিরাপদ বোতাম তথ্য ও অ্যালার্ম সময় পাঠানো হয়। ক্লক ছাড়লে সাথে সাথে বিরতি হয়।",
                listenLabel = "শুনুন",
                stopReadingLabel = "থামান",
            ),
        ),
        LanguageEntry(
            locale = "gu-IN",
            nativeName = "ગુજરાતી",
            englishName = "Gujarati",
            voiceExperimental = true,
            translationDraft = true,
            onboarding = OnboardingCopy(
                welcomeTitle = "સાથી — સરળ 3 પગલાં સેટઅપ (પ્રાયોગિક)",
                step1LanguageTitle = "1. તમારી ભાષા પસંદ કરો",
                step2AccessibilityTitle = "2. ગૂગલ ક્લોક હાઇલાઇટ પરવાનગી",
                step2AccessibilityBody = "તમે સત્ર શરૂ કરો ત્યારે જ સાથી ગૂગલ ક્લોકના બટનો બતાવે છે. તે જાતે ટેપ કરતું નથી, સ્ક્રીનશોટ લેતું નથી અને ખાનગી અલાર્મ નામ વાંચતું નથી.",
                step3MicPrivacyTitle = "3. માઇક્રોફોન અને ગોપનીયતા",
                step3MicPrivacyBody = "તમારો અવાજ સાંભળવા માટે માઇક્રોફોન પરવાનગી જરૂરી છે. ફક્ત સુરક્ષિત બટન માહિતી અને અલાર્મ સમય જ મોકલાય છે. ક્લોક છોડતાં જ માર્ગદર્શન અટકી જાય છે.",
                listenLabel = "સાંભળો",
                stopReadingLabel = "રોકો",
            ),
        ),
        LanguageEntry(
            locale = "pa-IN",
            nativeName = "ਪੰਜਾਬੀ",
            englishName = "Punjabi",
            voiceExperimental = true,
            translationDraft = true,
            onboarding = OnboardingCopy(
                welcomeTitle = "ਸਾਥੀ — ਸੌਖਾ 3-ਪੜਾਅ ਸੈੱਟਅੱਪ (ਪ੍ਰਯੋਗਾਤਮਕ)",
                step1LanguageTitle = "1. ਆਪਣੀ ਭਾਸ਼ਾ ਚੁਣੋ",
                step2AccessibilityTitle = "2. ਗੂਗਲ ਕਲੌਕ ਹਾਈਲਾਈਟ ਇਜਾਜ਼ਤ",
                step2AccessibilityBody = "ਜਦੋਂ ਤੁਸੀਂ ਸੈਸ਼ਨ ਸ਼ੁਰੂ ਕਰਦੇ ਹੋ, ਸਿਰਫ਼ ਉਦੋਂ ਹੀ ਸਾਥੀ ਗੂਗਲ ਕਲੌਕ ਦੇ ਬਟਨ ਦਿਖਾਉਂਦਾ ਹੈ। ਇਹ ਆਪਣੇ ਆਪ ਟੈਪ ਨਹੀਂ ਕਰਦਾ, ਸਕ੍ਰੀਨਸ਼ਾਟ ਨਹੀਂ ਲੈਂਦਾ, ਅਤੇ ਨਿੱਜੀ ਅਲਾਰਮ ਨਾਂ ਨਹੀਂ ਪੜ੍ਹਦਾ।",
                step3MicPrivacyTitle = "3. ਮਾਈਕ੍ਰੋਫ਼ੋਨ ਅਤੇ ਨਿੱਜਤਾ",
                step3MicPrivacyBody = "ਤੁਹਾਡੀ ਆਵਾਜ਼ ਸੁਣਨ ਲਈ ਮਾਈਕ੍ਰੋਫ਼ੋਨ ਇਜਾਜ਼ਤ ਚਾਹੀਦੀ ਹੈ। ਸਿਰਫ਼ ਸੁਰੱਖਿਅਤ ਬਟਨ ਜਾਣਕਾਰੀ ਅਤੇ ਅਲਾਰਮ ਸਮਾਂ ਭੇਜਿਆ ਜਾਂਦਾ ਹੈ। ਕਲੌਕ ਛੱਡਣ ਤੇ ਤੁਰੰਤ ਰੁਕ ਜਾਂਦਾ ਹੈ।",
                listenLabel = "ਸੁਣੋ",
                stopReadingLabel = "ਰੋਕੋ",
            ),
        ),
        LanguageEntry(
            locale = "ur-IN",
            nativeName = "اردو",
            englishName = "Urdu",
            isRtl = true,
            voiceExperimental = true,
            translationDraft = true,
            onboarding = OnboardingCopy(
                welcomeTitle = "ساتھی — آسان 3 مرحلوں کا سیٹ اپ (تجرباتی)",
                step1LanguageTitle = "1. اپنی زبان منتخب کریں",
                step2AccessibilityTitle = "2. گوگل کلاک ہائی لائٹ کی اجازت",
                step2AccessibilityBody = "ساتھی صرف فعال سیشن کے دوران گوگل کلاک کے بٹن دکھاتا ہے۔ یہ خود ٹیپ نہیں کرتا، اسکرین شاٹ نہیں لیتا، اور ذاتی الارم نام یا پاس ورڈ نہیں پڑھتا۔",
                step3MicPrivacyTitle = "3. مائیکروفون اور رازداری",
                step3MicPrivacyBody = "آپ کی آواز سننے کے لیے مائیکروفون کی اجازت درکار ہے۔ صرف محفوظ بٹن معلومات اور الارم کا وقت بھیجا جاتا ہے۔ کلاک بند کرنے یا اسکرین لاک ہونے پر رہنمائی فوراً رک جاتی ہے۔",
                listenLabel = "سنیں",
                stopReadingLabel = "پڑھنا روکیں",
            ),
        ),
        LanguageEntry(
            locale = "or-IN",
            nativeName = "ଓଡ଼ିଆ",
            englishName = "Odia",
            voiceExperimental = true,
            translationDraft = true,
            onboarding = OnboardingCopy(
                welcomeTitle = "ସାଥୀ — ସହଜ ୩ ପଦକ୍ଷେପ ସେଟଅପ୍ (ପରୀକ୍ଷାମୂଳକ)",
                step1LanguageTitle = "1. ଆପଣଙ୍କ ଭାଷା ବାଛନ୍ତୁ",
                step2AccessibilityTitle = "2. ଗୁଗୁଲ୍ କ୍ଲକ୍ ହାଇଲାଇଟ୍ ଅନୁମତି",
                step2AccessibilityBody = "ଆପଣ ସେସନ୍ ଆରମ୍ଭ କଲେ ହିଁ ସାଥୀ ଗୁଗୁଲ୍ କ୍ଲକ୍ ବଟନ୍ ଦେଖାଏ। ଏହା ନିଜେ ଟ୍ୟାପ୍ କରେ ନାହିଁ, ସ୍କ୍ରିନସଟ୍ ନିଏ ନାହିଁ, ଏବଂ ବ୍ୟକ୍ତିଗତ ଆଲାର୍ମ ନାମ ପଢ଼େ ନାହିଁ।",
                step3MicPrivacyTitle = "3. ମାଇକ୍ରୋଫୋନ୍ ଓ ଗୋପନୀୟତା",
                step3MicPrivacyBody = "ଆପଣଙ୍କ କଥା ଶୁଣିବା ପାଇଁ ମାଇକ୍ରୋଫୋନ୍ ଅନୁମତି ଆବଶ୍ୟକ। କେବଳ ସୁରକ୍ଷିତ ବଟନ୍ ତଥ୍ୟ ଓ ଆଲାର୍ମ ସମୟ ପଠାଯାଏ। କ୍ଲକ୍ ଛାଡ଼ିଲେ ତୁରନ୍ତ ବିରତି ହୁଏ।",
                listenLabel = "ଶୁଣନ୍ତୁ",
                stopReadingLabel = "ରୋକନ୍ତୁ",
            ),
        ),
        LanguageEntry(
            locale = "as-IN",
            nativeName = "অসমীয়া",
            englishName = "Assamese",
            voiceExperimental = true,
            translationDraft = true,
            onboarding = OnboardingCopy(
                welcomeTitle = "সাথী — সহজ ৩ স্তৰৰ ছেটআপ (পৰীক্ষামূলক)",
                step1LanguageTitle = "1. আপোনাৰ ভাষা বাছনি কৰক",
                step2AccessibilityTitle = "2. গুগল ক্লক হাইলাইট অনুমতি",
                step2AccessibilityBody = "আপুনি ছেছন আৰম্ভ কৰিলেহে সাথীয়ে গুগল ক্লকৰ বুটাম দেখুৱায়। ই নিজে টেপ নকৰে, স্ক্ৰীণশ্বট নলয় আৰু ব্যক্তিগত এলাৰ্মৰ নাম নপঢ়ে।",
                step3MicPrivacyTitle = "3. মাইক্ৰফোন আৰু গোপনীয়তা",
                step3MicPrivacyBody = "আপোনাৰ মাত শুনিবলৈ মাইক্ৰফোন অনুমতি লাগিব। কেৱল নিৰাপদ বুটাম তথ্য আৰু এলাৰ্ম সময় পঠিওৱা হয়। ক্লক এৰিলে লগে লগে বিৰতি হয়।",
                listenLabel = "শুনক",
                stopReadingLabel = "ৰখাব",
            ),
        ),
        LanguageEntry(
            locale = "ne-NP",
            nativeName = "नेपाली",
            englishName = "Nepali",
            voiceExperimental = true,
            translationDraft = true,
            onboarding = OnboardingCopy(
                welcomeTitle = "साथी — सजिलो ३ चरणको सेटअप (प्रयोगात्मक)",
                step1LanguageTitle = "1. आफ्नो भाषा छान्नुहोस्",
                step2AccessibilityTitle = "2. गुगल क्लक हाइलाइट अनुमति",
                step2AccessibilityBody = "तपाईंले सत्र सुरु गर्दा मात्र साथीले गुगल क्लकका बटन देखाउँछ। यसले आफैं ट्याप गर्दैन, स्क्रिनसट लिँदैन र निजी अलार्म नाम पढ्दैन।",
                step3MicPrivacyTitle = "3. माइक्रोफोन र गोपनीयता",
                step3MicPrivacyBody = "तपाईंको आवाज सुन्न माइक्रोफोन अनुमति चाहिन्छ। सुरक्षित बटन जानकारी र अलार्म समय मात्र पठाइन्छ। क्लक छोड्दा वा स्क्रिन लक हुँदा तुरुन्त रोकिन्छ।",
                listenLabel = "सुन्नुहोस्",
                stopReadingLabel = "रोक्नुहोस्",
            ),
        ),
        LanguageEntry(
            locale = "sd-PK",
            nativeName = "سنڌي",
            englishName = "Sindhi",
            isRtl = true,
            voiceExperimental = true,
            translationDraft = true,
            onboarding = OnboardingCopy(
                welcomeTitle = "ساٿي — آسان 3 مرحلن وارو سيٽ اپ (تجرباتي)",
                step1LanguageTitle = "1. پنهنجي ٻولي چونڊيو",
                step2AccessibilityTitle = "2. گوگل ڪلاڪ هاءِ لائيٽ جي اجازت",
                step2AccessibilityBody = "ساٿي رڳو فعال سيشن دوران گوگل ڪلاڪ جا بٽڻ ڏيکاري ٿو. هي پاڻ ٽيپ نٿو ڪري، اسڪرين شاٽ نٿو وٺي، ۽ ذاتي الارم نالا نٿو پڙهي.",
                step3MicPrivacyTitle = "3. مائڪروفون ۽ رازداري",
                step3MicPrivacyBody = "توهان جو آواز ٻڌڻ لاءِ مائڪروفون جي اجازت گهرجي. رڳو محفوظ بٽڻ معلومات ۽ الارم وقت موڪليو وڃي ٿو. ڪلاڪ ڇڏڻ تي رهنمائي فوري رڪجي وڃي ٿي.",
                listenLabel = "ٻڌو",
                stopReadingLabel = "روڪيو",
            ),
        ),
    )

    fun byLocale(locale: String): LanguageEntry =
        supported.firstOrNull { it.locale.equals(locale, ignoreCase = true) }
            ?: supported.first { it.locale == DEFAULT_LOCALE }

    /**
     * Persists ONLY the user's explicit language selection.
     */
    fun loadSavedLocale(context: Context): String {
        val prefs = context.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)
        val saved = prefs.getString(KEY_LOCALE, DEFAULT_LOCALE) ?: DEFAULT_LOCALE
        return byLocale(saved).locale
    }

    fun saveLocale(context: Context, locale: String) {
        val valid = byLocale(locale).locale
        context.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)
            .edit()
            .putString(KEY_LOCALE, valid)
            .apply()
    }
}
