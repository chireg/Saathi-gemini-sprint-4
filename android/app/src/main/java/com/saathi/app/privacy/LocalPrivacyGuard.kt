package com.saathi.app.privacy

import com.saathi.app.accessibility.NodeSnapshot
import java.util.Locale

/**
 * Immutable verdict produced strictly on-device before any UI metadata leaves Android.
 *
 * Security invariants:
 * - 100% independent of any LLM or network state.
 * - Never includes raw passwords, OTPs, PINs, card numbers, Aadhaar/SSN values, or PII.
 */
data class PrivacyVerdict(
    val isBlocked: Boolean,
    val muteMic: Boolean,
    val reasonCode: String,
    val userMessage: String,
    val requiresExplicitResume: Boolean,
) {
    companion object {
        val SAFE = PrivacyVerdict(
            isBlocked = false,
            muteMic = false,
            reasonCode = LocalPrivacyGuard.REASON_NONE,
            userMessage = "",
            requiresExplicitResume = false,
        )
    }
}

/**
 * Window-level security classification passed into [LocalPrivacyGuard.evaluate].
 *
 * Because Android does not always expose `FLAG_SECURE` to AccessibilityService,
 * callers report [KNOWN_SECURE] when platform APIs confirm sensitivity (e.g. API 34+
 * `isAccessibilityDataSensitive`) and [UNCERTAIN_SENSITIVE] when contextual signals
 * indicate a likely protected surface. Both fail closed.
 */
enum class WindowSecurityState {
    SAFE,
    UNKNOWN,
    UNCERTAIN_SENSITIVE,
    KNOWN_SECURE,
}

/**
 * Pure JVM-testable helper combining platform security flags with conservative
 * sensitive-context signals.
 */
object WindowSecurityClassifier {
    private val SENSITIVE_ACTIVITY_RE = Regex(
        """(?:confirmdevicecredential|biometric|keyguard|bouncer|lockpattern|pinentry|pin_entry|passwordentry|loginactivity|signinactivity|authactivity|otpactivity|pinactivity|checkoutactivity|paymentactivity|billingactivity|upiactivity|cardentry|kycactivity|verifyidentity)""",
        RegexOption.IGNORE_CASE,
    )

    fun classify(
        packageName: String?,
        activityName: String?,
        accessibilityDataSensitive: Boolean = false,
        flagSecure: Boolean = false,
        keyguardLocked: Boolean = false,
        hasRootNode: Boolean = true,
    ): WindowSecurityState {
        if (flagSecure || accessibilityDataSensitive) {
            return WindowSecurityState.KNOWN_SECURE
        }
        val pkg = packageName?.trim()?.lowercase(Locale.ROOT).orEmpty()
        if (pkg.isNotEmpty() && (
                LocalPrivacyGuard.isBankingOrPaymentPackage(pkg) ||
                    LocalPrivacyGuard.isPasswordManagerPackage(pkg) ||
                    LocalPrivacyGuard.isAuthenticatorPackage(pkg)
                )
        ) {
            return WindowSecurityState.KNOWN_SECURE
        }
        if (keyguardLocked && pkg.isNotEmpty()) {
            return WindowSecurityState.UNCERTAIN_SENSITIVE
        }
        val act = activityName?.trim()?.lowercase(Locale.ROOT).orEmpty()
        if (act.isNotEmpty() && SENSITIVE_ACTIVITY_RE.containsMatchIn(act)) {
            return WindowSecurityState.UNCERTAIN_SENSITIVE
        }
        return if (hasRootNode) WindowSecurityState.UNKNOWN else WindowSecurityState.UNKNOWN
    }
}

/**
 * Local-only privacy enforcement engine evaluated BEFORE screen extraction or network transmission.
 *
 * Detects:
 * - Banking, UPI, wallet, and payment apps
 * - Password managers & autofill vaults
 * - Authenticator / 2FA apps
 * - SystemUI biometric / keyguard / credential prompts
 * - `FLAG_SECURE` protected windows
 * - Password fields (`isPassword`), OTP/PIN/CVV prompts, card numbers, Aadhaar/SSN fields
 */
object LocalPrivacyGuard {

    const val REASON_NONE = "safe"
    const val REASON_SECURE_WINDOW = "secure_window_detected"
    const val REASON_UNCERTAIN_SENSITIVE = "uncertain_sensitive_window"
    const val REASON_BANKING_APP = "banking_payment_app"
    const val REASON_PASSWORD_MANAGER = "password_manager_app"
    const val REASON_AUTHENTICATOR_APP = "authenticator_app"
    const val REASON_SYSTEM_CREDENTIAL = "system_credential_prompt"
    const val REASON_PASSWORD_FIELD = "password_field_detected"
    const val REASON_PIN_OTP_DETECTED = "pin_otp_detected"
    const val REASON_PAYMENT_CARD_DETECTED = "payment_card_detected"
    const val REASON_GOV_ID_DETECTED = "government_id_detected"

    private const val SYSTEM_UI_PACKAGE = "com.android.systemui"

    private val BANKING_AND_PAYMENT_PACKAGES: Set<String> = setOf(
        // UPI & wallets (India)
        "com.google.android.apps.nbu.paisa.user", // Google Pay (Tez)
        "com.phonepe.app",                        // PhonePe
        "net.one97.paytm",                        // Paytm
        "in.org.npci.upiapp",                     // BHIM
        "in.amazon.mShop.android.shopping",       // Amazon (contains Amazon Pay — opt to protect checkouts? Keep separate payment packages below)
        "com.dreamplug.androidapp",               // CRED
        "com.mobikwik_new",                       // MobiKwik
        "com.freecharge.android",                 // Freecharge
        "com.bajajfinserv.wallet",                // Bajaj Pay
        "com.jio.myjio.pay",                      // JioPay
        "com.whatsapp.w4b.pay",
        "com.indusind.mobile.pay",
        "money.jupiter",                          // Jupiter
        "com.epifi.paisa",                        // Fi Money
        "indwin.c3.shareapp",                     // Slice
        // Major Indian banks
        "com.sbi.lotusintouch",                   // SBI YONO
        "com.sbi.SBIFreedomPlus",                 // YONO Lite SBI
        "com.snapwork.hdfc",                      // HDFC Bank MobileBanking
        "com.enstage.wibmo.hdfc",                 // HDFC PayZapp
        "com.csam.icici.bank.imobile",            // ICICI iMobile Pay
        "com.axis.mobile",                        // Axis Mobile
        "com.msf.kbank.mobile",                   // Kotak Mobile Banking
        "com.kotak.bank.mobile",
        "com.infrasofttech.centralbank",
        "com.Version1",                           // PNB One
        "com.bankofbaroda.mconnect",              // bob World
        "com.canarabank.mobility",                // Canara ai1
        "com.unionbank.ecommerce.mobile.android",
        "com.idfcfirstbank.optimus",              // IDFC FIRST Bank
        "com.yesbank.yesmobile",
        "com.rblbank.mobank",
        "com.federalbank.fedmobile",
        // Global payment / wallet / banking apps
        "com.google.android.apps.walletnfcrel",   // Google Wallet
        "com.paypal.android.p2pmobile",           // PayPal
        "com.venmo",
        "com.squareup.cash",                      // Cash App
        "com.revolut.revolut",
        "com.transferwise.android",               // Wise
        "com.chase.sig.android",
        "com.infonow.bofa",
        "com.wf.wellsfargomobile",
        "com.citi.citimobile",
    ) - setOf("in.amazon.mShop.android.shopping") // Shopping app itself is allowed; card/UPI/OTP fields still trigger blocking.

    private val BANKING_PACKAGE_TOKENS: List<String> = listOf(
        ".bank.",
        "mobilebanking",
        "netbanking",
        ".upi.",
        "upiapp",
        "paisa",
        "phonepe",
        "paytm",
        "payzapp",
        "bhim",
        "yono",
        "imobile",
        "wallet",
        "finserv",
        "creditcard",
        "razorpay",
        "stripe.",
    )

    private val PASSWORD_MANAGER_PACKAGES: Set<String> = setOf(
        "com.agilebits.onepassword",              // 1Password (legacy)
        "com.onepassword.android",                // 1Password
        "com.x8bit.bitwarden",                    // Bitwarden
        "com.lastpass.lpandroid",                 // LastPass
        "keepass2android.keepass2android",        // Keepass2Android
        "com.kunzisoft.keepass.free",             // KeePassDX
        "com.dashlane",                           // Dashlane
        "proton.android.pass",                    // Proton Pass
        "com.callpod.android_apps.keeper",        // Keeper
        "com.nordpass.android.app.password.manager", // NordPass
        "com.enpass.password.manager",
        "com.zoho.vault",
        "com.google.android.gms.autofill",
    )

    private val PASSWORD_MANAGER_TOKENS: List<String> = listOf(
        "1password",
        "bitwarden",
        "lastpass",
        "keepass",
        "dashlane",
        "proton.android.pass",
        "nordpass",
        "enpass",
        "passwordmanager",
    )

    private val AUTHENTICATOR_PACKAGES: Set<String> = setOf(
        "com.google.android.apps.authenticator2", // Google Authenticator
        "com.azure.authenticator",                // Microsoft Authenticator
        "com.authy.authy",                        // Authy
        "com.duosecurity.duomobile",              // Duo Mobile
        "org.fedorahosted.freeotp",               // FreeOTP
        "com.beemdevelopment.aegis",              // Aegis
        "com.twofasapp",                          // 2FAS
        "me.jmh.authenticatorpro",                // Stratum / Authenticator Pro
    )

    private val AUTHENTICATOR_TOKENS: List<String> = listOf(
        "authenticator",
        "authy",
        "freeotp",
        "twofas",
        "totp",
    )

    private val SYSTEM_CREDENTIAL_TOKENS: List<String> = listOf(
        "biometric",
        "keyguard",
        "bouncer",
        "fingerprint",
        "face_auth",
        "faceunlock",
        "lockscreen",
        "pin_entry",
        "pinentry",
        "pattern_view",
        "lockpattern",
        "password_entry",
        "credential",
        "confirmdevicecredential",
        "verify it's you",
        "confirm your identity",
        "enter your pin",
        "enter pin",
        "unlock with",
        "touch the fingerprint",
        "use screen lock",
    )

    private val PIN_OTP_REGEX = Regex(
        """\b(otp|one[- ]?time\s+password|verification\s+code|security\s+code|enter\s+(?:your\s+)?pin|upi\s*pin|m[- ]?pin|atm\s*pin|passcode|2fa\s*code|auth(?:entication)?\s*code)\b""",
        RegexOption.IGNORE_CASE,
    )

    private val SAFE_HANDOFF_PIN_COPY_RE = Regex(
        """\b(?:share|give|show|tell|verify\s+your\s+ride|ride|trip|driver|delivery|captain|partner)\b.{0,32}\b(?:pin|otp)\b|\b(?:pin|otp)\b.{0,24}\b(?:with\s+(?:your\s+)?(?:driver|captain|delivery|partner)|for\s+(?:your\s+)?(?:ride|trip|delivery)|to\s+start\s+(?:your\s+)?(?:ride|trip))\b""",
        RegexOption.IGNORE_CASE,
    )

    private val SAFE_PASSIVE_OTP_CONSENT_RE = Regex(
        """\b(?:we(?:'ll|\s+will|\s+may)\s+send|receive\s+(?:a|an)|get\s+(?:a|an)|consent\s+to|by\s+proceeding|sms\s+or\s+whatsapp)\b.{0,48}\b(?:otp|verification\s+code|security\s+code)\b""",
        RegexOption.IGNORE_CASE,
    )

    private val ENTER_WORD_RE = Regex("""\benter\b""", RegexOption.IGNORE_CASE)
    private val OTP_DIGITS_RE = Regex("""\b\d{4,8}\b""")

    private fun isSafePassiveOtpOrHandoffText(text: String?): Boolean {
        if (text.isNullOrBlank()) return false
        if (SAFE_HANDOFF_PIN_COPY_RE.containsMatchIn(text)) return true
        return SAFE_PASSIVE_OTP_CONSENT_RE.containsMatchIn(text) &&
            !ENTER_WORD_RE.containsMatchIn(text) &&
            !OTP_DIGITS_RE.containsMatchIn(text)
    }

    private val PASSWORD_TERM_REGEX = Regex(
        """\b(password|passphrase|confirm\s+password|current\s+password|new\s+password|seed\s+phrase|recovery\s+phrase|private\s+key)\b""",
        RegexOption.IGNORE_CASE,
    )

    private val PAYMENT_TERM_REGEX = Regex(
        """\b(cvv|cvc|card\s+number|expiry\s+date|expiration\s+date|ifsc|routing\s+number|account\s+number|iban|swift\s+code|net\s*banking)\b""",
        RegexOption.IGNORE_CASE,
    )

    private val PAYMENT_METHOD_LABEL_REGEX = Regex(
        """\b(debit\s+card|credit\s+card|bank\s+account)\b""",
        RegexOption.IGNORE_CASE,
    )

    private val SEARCH_INPUT_HINT_RE = Regex(
        """\b(search|query|omnibox|find)\b""",
        RegexOption.IGNORE_CASE,
    )

    private val APP_STORE_PASSIVE_ALLOWED_RE = Regex(
        """\b(net\s*banking|aadhaar|aadhar|pan\s+card)\b""",
        RegexOption.IGNORE_CASE,
    )

    private val STRICT_PAYMENT_CARD_TERM_RE = Regex(
        """\b(cvv|cvc|card\s+number|expiry\s+date|expiration\s+date|ifsc|routing\s+number|account\s+number|iban|swift\s+code)\b""",
        RegexOption.IGNORE_CASE,
    )

    private val STRICT_GOV_ID_TERM_RE = Regex(
        """\b(pan\s+number|social\s+security|ssn\b|passport\s+number)\b""",
        RegexOption.IGNORE_CASE,
    )

    private const val PLAY_STORE_PACKAGE = "com.android.vending"

    private fun isSearchInputNode(node: NodeSnapshot): Boolean {
        if (!node.isEditable || node.isPassword) return false
        val hint = buildString {
            node.viewIdResourceName?.let { append(it).append(' ') }
            node.text?.let { append(it).append(' ') }
            node.contentDescription?.let { append(it) }
        }
        if (hint.isBlank()) return false
        return SEARCH_INPUT_HINT_RE.containsMatchIn(hint) &&
            detectTextReasonCode(hint) == null
    }

    private val GOV_ID_TERM_REGEX = Regex(
        """\b(aadhaar|aadhar|pan\s+card|pan\s+number|social\s+security|ssn\b|passport\s+number)\b""",
        RegexOption.IGNORE_CASE,
    )

    // Pattern checks for actual credential/card/ID values in visible text
    private val CARD_NUMBER_REGEX = Regex("""\b(?:\d[ -]?){13,19}\b""")
    private val AADHAAR_NUMBER_REGEX = Regex("""\b\d{4}[\s-]\d{4}[\s-]\d{4}\b""")
    private val SSN_NUMBER_REGEX = Regex("""\b\d{3}-\d{2}-\d{4}\b""")

    /**
     * Evaluate the foreground window BEFORE extracting or serializing any UI nodes.
     */
    fun evaluate(
        packageName: String?,
        root: NodeSnapshot?,
        isSecureWindow: Boolean = false,
        activityName: String? = null,
        windowSecurityState: WindowSecurityState = if (isSecureWindow) {
            WindowSecurityState.KNOWN_SECURE
        } else {
            WindowSecurityState.UNKNOWN
        },
    ): PrivacyVerdict {
        if (isSecureWindow || windowSecurityState == WindowSecurityState.KNOWN_SECURE) {
            return PrivacyVerdict(
                isBlocked = true,
                muteMic = true,
                reasonCode = REASON_SECURE_WINDOW,
                userMessage = "Guidance paused because this screen is protected for your privacy.",
                requiresExplicitResume = true,
            )
        }
        if (windowSecurityState == WindowSecurityState.UNCERTAIN_SENSITIVE) {
            return PrivacyVerdict(
                isBlocked = true,
                muteMic = true,
                reasonCode = REASON_UNCERTAIN_SENSITIVE,
                userMessage = "Guidance paused because this screen may contain protected information.",
                requiresExplicitResume = true,
            )
        }

        val pkg = packageName?.trim()?.lowercase(Locale.ROOT).orEmpty()
        val act = activityName?.trim()?.lowercase(Locale.ROOT).orEmpty()

        if (pkg.isNotEmpty()) {
            if (isPasswordManagerPackage(pkg)) {
                return PrivacyVerdict(
                    isBlocked = true,
                    muteMic = true,
                    reasonCode = REASON_PASSWORD_MANAGER,
                    userMessage = "Guidance paused inside a password manager to keep your logins private.",
                    requiresExplicitResume = true,
                )
            }
            if (isAuthenticatorPackage(pkg)) {
                return PrivacyVerdict(
                    isBlocked = true,
                    muteMic = true,
                    reasonCode = REASON_AUTHENTICATOR_APP,
                    userMessage = "Guidance paused inside an authenticator app to protect your verification codes.",
                    requiresExplicitResume = true,
                )
            }
            if (isBankingOrPaymentPackage(pkg)) {
                return PrivacyVerdict(
                    isBlocked = true,
                    muteMic = true,
                    reasonCode = REASON_BANKING_APP,
                    userMessage = "Guidance paused inside a banking or payment app to protect your money.",
                    requiresExplicitResume = true,
                )
            }
            if (pkg == SYSTEM_UI_PACKAGE || isSystemCredentialActivity(act)) {
                if (isSystemCredentialActivity(act) || containsSystemCredentialPrompt(root)) {
                    return PrivacyVerdict(
                        isBlocked = true,
                        muteMic = true,
                        reasonCode = REASON_SYSTEM_CREDENTIAL,
                        userMessage = "Guidance paused for a screen lock or identity verification prompt.",
                        requiresExplicitResume = true,
                    )
                }
            }
        }

        if (root != null) {
            val nodeVerdict = scanTreeForBlockingSignals(root, maxNodes = 400)
            if (nodeVerdict != null) {
                return nodeVerdict
            }
        }

        return PrivacyVerdict.SAFE
    }

    fun isBankingOrPaymentPackage(rawPackage: String): Boolean {
        val pkg = rawPackage.trim().lowercase(Locale.ROOT)
        if (pkg.isEmpty()) return false
        if (pkg in BANKING_AND_PAYMENT_PACKAGES.map { it.lowercase(Locale.ROOT) }) return true
        return BANKING_PACKAGE_TOKENS.any { pkg.contains(it) }
    }

    fun isPasswordManagerPackage(rawPackage: String): Boolean {
        val pkg = rawPackage.trim().lowercase(Locale.ROOT)
        if (pkg.isEmpty()) return false
        if (pkg in PASSWORD_MANAGER_PACKAGES.map { it.lowercase(Locale.ROOT) }) return true
        return PASSWORD_MANAGER_TOKENS.any { pkg.contains(it) }
    }

    fun isAuthenticatorPackage(rawPackage: String): Boolean {
        val pkg = rawPackage.trim().lowercase(Locale.ROOT)
        if (pkg.isEmpty()) return false
        if (pkg in AUTHENTICATOR_PACKAGES.map { it.lowercase(Locale.ROOT) }) return true
        return AUTHENTICATOR_TOKENS.any { pkg.contains(it) }
    }

    fun isSystemCredentialActivity(rawActivity: String?): Boolean {
        if (rawActivity.isNullOrBlank()) return false
        val lowered = rawActivity.lowercase(Locale.ROOT)
        return SYSTEM_CREDENTIAL_TOKENS.any { lowered.contains(it) }
    }

    private val PRIVATE_COMPOSE_PACKAGES: List<String> = listOf(
        "whatsapp",
        ".mms",
        "messaging",
        "telegram",
        "signal",
        "gmail",
        "outlook",
        "slack",
        "discord",
        "teams",
        "instagram",
        "messenger",
        "notes",
        ".keep",
    )

    private val PRIVATE_COMPOSE_RESOURCE_IDS: List<String> = listOf(
        "message_body",
        "compose",
        "chat_input",
        "sms_body",
        "email_body",
        "reply_input",
        "comment_input",
        "note_body",
        "entry",
        "caption",
    )

    /**
     * Returns true for editable fields inside private messaging/mail/notes apps or
     * compose-style resource IDs so personal message drafts are always redacted.
     */
    fun isPrivateComposeField(node: NodeSnapshot): Boolean {
        if (!node.isEditable) return false
        val pkg = node.packageName?.trim()?.lowercase(Locale.ROOT).orEmpty()
        if (pkg.isNotEmpty() && PRIVATE_COMPOSE_PACKAGES.any { pkg.contains(it) }) {
            return true
        }
        val viewId = node.viewIdResourceName?.trim()?.lowercase(Locale.ROOT).orEmpty()
        if (viewId.isNotEmpty() && PRIVATE_COMPOSE_RESOURCE_IDS.any { viewId.contains(it) }) {
            return true
        }
        return false
    }

    /**
     * Checks whether an individual node should be redacted (never leaking text/description).
     */
    fun isSensitiveNode(node: NodeSnapshot): Boolean {
        if (node.isPassword) return true
        val viewId = node.viewIdResourceName?.lowercase(Locale.ROOT).orEmpty()
        val cls = node.className?.lowercase(Locale.ROOT).orEmpty()
        val isInputLike = node.isEditable || cls.contains("edittext") || cls.contains("password")
        if (viewId.contains("password_input") ||
            viewId.contains("password_edit") ||
            viewId.contains("passcode_input") ||
            viewId.contains("pin_input") ||
            viewId.contains("pin_entry") ||
            viewId.contains("otp") ||
            viewId.contains("cvv") ||
            viewId.contains("cvc") ||
            viewId.contains("card_number") ||
            viewId.contains("aadhaar") ||
            viewId.contains("aadhar") ||
            viewId.contains("ssn") ||
            (isInputLike && (viewId.contains("password") || viewId.contains("passcode")))
        ) {
            return true
        }
        val candidateText = node.text?.takeIf { it.isNotBlank() } ?: node.contentDescription
        val textReason = detectTextReasonCode(candidateText)
        val isPlayStorePassive = !isInputLike &&
            node.packageName?.trim()?.lowercase(Locale.ROOT) == PLAY_STORE_PACKAGE
        return when (textReason) {
            REASON_PASSWORD_FIELD -> isInputLike
            REASON_PIN_OTP_DETECTED -> {
                if (!isInputLike && isSafePassiveOtpOrHandoffText(candidateText)) {
                    false
                } else {
                    true
                }
            }
            REASON_PAYMENT_CARD_DETECTED -> {
                if (isPlayStorePassive &&
                    candidateText != null &&
                    !hasLikelyCardNumber(candidateText) &&
                    !STRICT_PAYMENT_CARD_TERM_RE.containsMatchIn(candidateText) &&
                    APP_STORE_PASSIVE_ALLOWED_RE.containsMatchIn(candidateText)
                ) {
                    false
                } else {
                    true
                }
            }
            REASON_GOV_ID_DETECTED -> {
                if (isPlayStorePassive &&
                    candidateText != null &&
                    !AADHAAR_NUMBER_REGEX.containsMatchIn(candidateText) &&
                    !SSN_NUMBER_REGEX.containsMatchIn(candidateText) &&
                    !STRICT_GOV_ID_TERM_RE.containsMatchIn(candidateText) &&
                    APP_STORE_PASSIVE_ALLOWED_RE.containsMatchIn(candidateText)
                ) {
                    false
                } else {
                    true
                }
            }
            else -> false
        }
    }

    /**
     * Returns true if text references or resembles sensitive credentials, OTPs, card numbers, or gov IDs.
     * Never logs or echoes the input string.
     */
    fun isSensitiveText(raw: String?): Boolean {
        if (raw.isNullOrBlank()) return false
        return detectTextReasonCode(raw) != null
    }

    /**
     * Detects which privacy reason code matches a text snippet, or null if safe.
     */
    fun detectTextReasonCode(raw: String?): String? {
        if (raw.isNullOrBlank()) return null
        val text = raw.trim()
        return when {
            PIN_OTP_REGEX.containsMatchIn(text) -> REASON_PIN_OTP_DETECTED
            PASSWORD_TERM_REGEX.containsMatchIn(text) -> REASON_PASSWORD_FIELD
            PAYMENT_TERM_REGEX.containsMatchIn(text) || hasLikelyCardNumber(text) -> REASON_PAYMENT_CARD_DETECTED
            GOV_ID_TERM_REGEX.containsMatchIn(text) ||
                AADHAAR_NUMBER_REGEX.containsMatchIn(text) ||
                SSN_NUMBER_REGEX.containsMatchIn(text) -> REASON_GOV_ID_DETECTED
            else -> null
        }
    }

    private fun scanTreeForBlockingSignals(root: NodeSnapshot, maxNodes: Int): PrivacyVerdict? {
        val stack = ArrayDeque<NodeSnapshot>()
        stack.addLast(root)
        var visited = 0

        var sawPinOtp = false
        var sawPayment = false
        var sawGovId = false
        var sawPasswordField = false
        var sawSystemCredential = false
        var sawFormEditableField = false
        var sawPaymentMethodLabel = false
        val isAppStoreCatalog = root.packageName?.trim()?.lowercase(Locale.ROOT) == PLAY_STORE_PACKAGE

        while (stack.isNotEmpty() && visited < maxNodes) {
            val node = stack.removeLast()
            visited += 1

            val viewId = node.viewIdResourceName?.lowercase(Locale.ROOT).orEmpty()
            val text = node.text
            val desc = node.contentDescription
            val cls = node.className?.lowercase(Locale.ROOT).orEmpty()
            val isInputLike = node.isEditable || node.isPassword || cls.contains("edittext")

            if (node.isVisibleToUser) {
                if ((node.isEditable || cls.contains("edittext")) && !isSearchInputNode(node)) {
                    sawFormEditableField = true
                }

                if (node.isPassword) {
                    sawPasswordField = true
                }

                if (cls.contains("lockpattern") ||
                    viewId.contains("biometric") ||
                    viewId.contains("keyguard") ||
                    viewId.contains("lockpattern") ||
                    viewId.contains("pinentry") ||
                    viewId.contains("pin_entry")
                ) {
                    sawSystemCredential = true
                }

                val textReason = detectTextReasonCode(text) ?: detectTextReasonCode(desc)
                val candidateText = if (detectTextReasonCode(text) != null) text else desc
                when (textReason) {
                    REASON_PIN_OTP_DETECTED -> {
                        val isSafeCopy = !isInputLike && isSafePassiveOtpOrHandoffText(candidateText)
                        if (!isSafeCopy) {
                            sawPinOtp = true
                        }
                    }
                    REASON_PAYMENT_CARD_DETECTED -> {
                        val isSafeCatalogMention = isAppStoreCatalog &&
                            !isInputLike &&
                            candidateText != null &&
                            !hasLikelyCardNumber(candidateText) &&
                            !STRICT_PAYMENT_CARD_TERM_RE.containsMatchIn(candidateText) &&
                            APP_STORE_PASSIVE_ALLOWED_RE.containsMatchIn(candidateText)
                        if (!isSafeCatalogMention) {
                            sawPayment = true
                        }
                    }
                    REASON_GOV_ID_DETECTED -> {
                        val isSafeCatalogMention = isAppStoreCatalog &&
                            !isInputLike &&
                            candidateText != null &&
                            !AADHAAR_NUMBER_REGEX.containsMatchIn(candidateText) &&
                            !SSN_NUMBER_REGEX.containsMatchIn(candidateText) &&
                            !STRICT_GOV_ID_TERM_RE.containsMatchIn(candidateText) &&
                            APP_STORE_PASSIVE_ALLOWED_RE.containsMatchIn(candidateText)
                        if (!isSafeCatalogMention) {
                            sawGovId = true
                        }
                    }
                    REASON_PASSWORD_FIELD -> if (isInputLike) {
                        sawPasswordField = true
                    }
                }

                val methodBlob = text?.takeIf { PAYMENT_METHOD_LABEL_REGEX.containsMatchIn(it) }
                    ?: desc?.takeIf { PAYMENT_METHOD_LABEL_REGEX.containsMatchIn(it) }
                if (methodBlob != null) {
                    if (isInputLike) {
                        sawPayment = true
                    } else {
                        sawPaymentMethodLabel = true
                    }
                }
            }

            // Priority blocking checks — return immediately on highest-risk credentials.
            if (sawSystemCredential) {
                return PrivacyVerdict(
                    isBlocked = true,
                    muteMic = true,
                    reasonCode = REASON_SYSTEM_CREDENTIAL,
                    userMessage = "Guidance paused for a screen lock or identity verification prompt.",
                    requiresExplicitResume = true,
                )
            }
            if (sawPinOtp) {
                return PrivacyVerdict(
                    isBlocked = true,
                    muteMic = true,
                    reasonCode = REASON_PIN_OTP_DETECTED,
                    userMessage = "Guidance paused to protect your PIN or OTP. Enter it privately.",
                    requiresExplicitResume = true,
                )
            }
            if (sawPayment) {
                return PrivacyVerdict(
                    isBlocked = true,
                    muteMic = true,
                    reasonCode = REASON_PAYMENT_CARD_DETECTED,
                    userMessage = "Guidance paused on a payment or card details screen.",
                    requiresExplicitResume = true,
                )
            }
            if (sawGovId) {
                return PrivacyVerdict(
                    isBlocked = true,
                    muteMic = true,
                    reasonCode = REASON_GOV_ID_DETECTED,
                    userMessage = "Guidance paused to protect sensitive ID information.",
                    requiresExplicitResume = true,
                )
            }

            for (i in node.children.lastIndex downTo 0) {
                stack.addLast(node.children[i])
            }
        }

        if (sawPasswordField) {
            return PrivacyVerdict(
                isBlocked = true,
                muteMic = true,
                reasonCode = REASON_PASSWORD_FIELD,
                userMessage = "Guidance paused on a password screen. Saathi never reads passwords.",
                requiresExplicitResume = true,
            )
        }

        if (sawPaymentMethodLabel && sawFormEditableField) {
            return PrivacyVerdict(
                isBlocked = true,
                muteMic = true,
                reasonCode = REASON_PAYMENT_CARD_DETECTED,
                userMessage = "Guidance paused on a payment or card details screen.",
                requiresExplicitResume = true,
            )
        }

        return null
    }

    private fun containsSystemCredentialPrompt(root: NodeSnapshot?): Boolean {
        if (root == null) return false
        val stack = ArrayDeque<NodeSnapshot>()
        stack.addLast(root)
        var visited = 0
        while (stack.isNotEmpty() && visited < 120) {
            val node = stack.removeLast()
            visited += 1
            if (node.isPassword) return true
            val combined = buildString {
                node.viewIdResourceName?.let { append(it).append(' ') }
                node.className?.let { append(it).append(' ') }
                node.text?.let { append(it).append(' ') }
                node.contentDescription?.let { append(it) }
            }.lowercase(Locale.ROOT)
            if (SYSTEM_CREDENTIAL_TOKENS.any { combined.contains(it) }) {
                return true
            }
            for (i in node.children.lastIndex downTo 0) {
                stack.addLast(node.children[i])
            }
        }
        return false
    }

    private fun hasLikelyCardNumber(text: String): Boolean {
        for (match in CARD_NUMBER_REGEX.findAll(text)) {
            val digits = match.value.filter { it.isDigit() }
            if (digits.length in 13..19 && passesLuhnCheck(digits)) {
                return true
            }
        }
        return false
    }

    private fun passesLuhnCheck(digits: String): Boolean {
        var sum = 0
        var doubleNext = false
        for (i in digits.length - 1 downTo 0) {
            var d = digits[i] - '0'
            if (doubleNext) {
                d *= 2
                if (d > 9) d -= 9
            }
            sum += d
            doubleNext = !doubleNext
        }
        return sum % 10 == 0
    }
}
