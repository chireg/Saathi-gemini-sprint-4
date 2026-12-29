package com.saathi.app

import com.saathi.app.accessibility.LocalBounds
import com.saathi.app.accessibility.NodeSnapshot
import com.saathi.app.privacy.LocalPrivacyGuard
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class LocalPrivacyGuardTest {

    private class FakeNode(
        override val packageName: String? = "com.example.app",
        override val className: String? = "android.widget.FrameLayout",
        override val viewIdResourceName: String? = null,
        override val text: String? = null,
        override val contentDescription: String? = null,
        override val isEnabled: Boolean = true,
        override val isChecked: Boolean = false,
        override val isCheckable: Boolean = false,
        override val isSelected: Boolean = false,
        override val isVisibleToUser: Boolean = true,
        override val isClickable: Boolean = false,
        override val isEditable: Boolean = false,
        override val isPassword: Boolean = false,
        override val boundsInScreen: LocalBounds = LocalBounds(0, 0, 1080, 2400),
        override val children: List<NodeSnapshot> = emptyList(),
        override val parent: NodeSnapshot? = null,
    ) : NodeSnapshot

    @Test
    fun blocksBankingUpiAndWalletPackages() {
        val bankingPkgs = listOf(
            "com.google.android.apps.nbu.paisa.user",
            "com.phonepe.app",
            "net.one97.paytm",
            "in.org.npci.upiapp",
            "com.sbi.lotusintouch",
            "com.snapwork.hdfc",
            "com.csam.icici.bank.imobile",
            "com.axis.mobile",
            "com.msf.kbank.mobile",
        )
        for (pkg in bankingPkgs) {
            val verdict = LocalPrivacyGuard.evaluate(packageName = pkg, root = null)
            assertTrue("Expected block for $pkg", verdict.isBlocked)
            assertTrue("Expected mic mute for $pkg", verdict.muteMic)
            assertTrue(verdict.requiresExplicitResume)
            assertEquals(LocalPrivacyGuard.REASON_BANKING_APP, verdict.reasonCode)
        }
    }

    @Test
    fun blocksPasswordManagersAndAuthenticators() {
        val pmPkgs = listOf(
            "com.onepassword.android",
            "com.x8bit.bitwarden",
            "com.lastpass.lpandroid",
            "keepass2android.keepass2android",
        )
        for (pkg in pmPkgs) {
            val verdict = LocalPrivacyGuard.evaluate(packageName = pkg, root = null)
            assertTrue("Expected block for $pkg", verdict.isBlocked)
            assertTrue(verdict.muteMic)
            assertEquals(LocalPrivacyGuard.REASON_PASSWORD_MANAGER, verdict.reasonCode)
        }

        val authPkgs = listOf(
            "com.google.android.apps.authenticator2",
            "com.azure.authenticator",
            "com.authy.authy",
        )
        for (pkg in authPkgs) {
            val verdict = LocalPrivacyGuard.evaluate(packageName = pkg, root = null)
            assertTrue("Expected block for $pkg", verdict.isBlocked)
            assertTrue(verdict.muteMic)
            assertEquals(LocalPrivacyGuard.REASON_AUTHENTICATOR_APP, verdict.reasonCode)
        }
    }

    @Test
    fun blocksSecureWindowImmediately() {
        val verdict = LocalPrivacyGuard.evaluate(
            packageName = "com.android.settings",
            root = null,
            isSecureWindow = true,
        )
        assertTrue(verdict.isBlocked)
        assertTrue(verdict.muteMic)
        assertTrue(verdict.requiresExplicitResume)
        assertEquals(LocalPrivacyGuard.REASON_SECURE_WINDOW, verdict.reasonCode)
    }

    @Test
    fun blocksSystemUiBiometricAndKeyguardPrompts() {
        val root = FakeNode(
            packageName = "com.android.systemui",
            children = listOf(
                FakeNode(
                    packageName = "com.android.systemui",
                    viewIdResourceName = "com.android.systemui:id/biometric_prompt_dialog",
                    text = "Confirm your identity",
                )
            ),
        )
        val verdict = LocalPrivacyGuard.evaluate(
            packageName = "com.android.systemui",
            root = root,
        )
        assertTrue(verdict.isBlocked)
        assertTrue(verdict.muteMic)
        assertEquals(LocalPrivacyGuard.REASON_SYSTEM_CREDENTIAL, verdict.reasonCode)
    }

    @Test
    fun blocksPasswordOtpCvvAndAadhaarWithoutLeakingValues() {
        val secretOtpRoot = FakeNode(
            children = listOf(
                FakeNode(text = "Enter your 6-digit OTP code 482910"),
            )
        )
        val otpVerdict = LocalPrivacyGuard.evaluate("com.example.shop", secretOtpRoot)
        assertTrue(otpVerdict.isBlocked)
        assertTrue(otpVerdict.muteMic)
        assertEquals(LocalPrivacyGuard.REASON_PIN_OTP_DETECTED, otpVerdict.reasonCode)
        assertFalse(otpVerdict.userMessage.contains("482910"))

        val passwordRoot = FakeNode(
            children = listOf(
                FakeNode(className = "android.widget.EditText", isPassword = true, isEditable = true),
            )
        )
        val pwVerdict = LocalPrivacyGuard.evaluate("com.example.mail", passwordRoot)
        assertTrue(pwVerdict.isBlocked)
        assertTrue(pwVerdict.muteMic)
        assertEquals(LocalPrivacyGuard.REASON_PASSWORD_FIELD, pwVerdict.reasonCode)

        val aadhaarSecret = "1234 5678 9012"
        val govRoot = FakeNode(children = listOf(FakeNode(text = aadhaarSecret)))
        val govVerdict = LocalPrivacyGuard.evaluate("com.example.form", govRoot)
        assertTrue(govVerdict.isBlocked)
        assertEquals(LocalPrivacyGuard.REASON_GOV_ID_DETECTED, govVerdict.reasonCode)
        assertFalse(govVerdict.userMessage.contains(aadhaarSecret))
    }

    @Test
    fun allowsOrdinaryAppsAndNormalScreens() {
        val root = FakeNode(
            packageName = "com.android.settings",
            children = listOf(
                FakeNode(packageName = "com.android.settings", text = "Display & brightness"),
                FakeNode(packageName = "com.android.settings", text = "Font size"),
                FakeNode(packageName = "com.android.settings", text = "Password & security", isClickable = true),
                FakeNode(packageName = "com.android.settings", text = "Passwords & accounts", isClickable = true),
            ),
        )
        val verdict = LocalPrivacyGuard.evaluate("com.android.settings", root)
        assertFalse(verdict.isBlocked)
        assertFalse(verdict.muteMic)
        assertEquals(LocalPrivacyGuard.REASON_NONE, verdict.reasonCode)

        val menuNode = FakeNode(packageName = "com.android.settings", text = "Password & security", isClickable = true)
        assertFalse(LocalPrivacyGuard.isSensitiveNode(menuNode))

        val pwInput = FakeNode(packageName = "com.android.settings", className = "android.widget.EditText", isEditable = true, isPassword = true)
        assertTrue(LocalPrivacyGuard.isSensitiveNode(pwInput))
    }

    @Test
    fun allowsUberRideHandoffCopyAndReadOnlyPaymentMethodLabels() {
        val uberRideRoot = FakeNode(
            packageName = "com.ubercab",
            children = listOf(
                FakeNode(packageName = "com.ubercab", text = "Share PIN with your driver"),
                FakeNode(packageName = "com.ubercab", text = "Verify your ride with PIN"),
                FakeNode(packageName = "com.ubercab", text = "Share OTP with driver"),
                FakeNode(packageName = "com.ubercab", text = "Credit Card", isClickable = true),
                FakeNode(packageName = "com.ubercab", text = "Debit Card", isClickable = true),
            ),
        )
        val verdict = LocalPrivacyGuard.evaluate("com.ubercab", uberRideRoot)
        assertFalse(verdict.isBlocked)
        assertFalse(verdict.muteMic)
        assertEquals(LocalPrivacyGuard.REASON_NONE, verdict.reasonCode)
        assertFalse(LocalPrivacyGuard.isSensitiveNode(FakeNode(packageName = "com.ubercab", text = "Share PIN with your driver")))
    }

    @Test
    fun stillBlocksRealUberOtpLoginAndCardEntryForms() {
        val otpLoginRoot = FakeNode(
            packageName = "com.ubercab",
            children = listOf(
                FakeNode(packageName = "com.ubercab", text = "Enter the 4-digit verification code"),
                FakeNode(packageName = "com.ubercab", className = "android.widget.EditText", isEditable = true),
            ),
        )
        val otpVerdict = LocalPrivacyGuard.evaluate("com.ubercab", otpLoginRoot)
        assertTrue(otpVerdict.isBlocked)
        assertTrue(otpVerdict.muteMic)
        assertTrue(otpVerdict.requiresExplicitResume)
        assertEquals(LocalPrivacyGuard.REASON_PIN_OTP_DETECTED, otpVerdict.reasonCode)

        val enterOtpRoot = FakeNode(
            packageName = "com.ubercab",
            children = listOf(FakeNode(packageName = "com.ubercab", text = "Enter OTP")),
        )
        assertTrue(LocalPrivacyGuard.evaluate("com.ubercab", enterOtpRoot).isBlocked)

        val cardFormRoot = FakeNode(
            packageName = "com.ubercab",
            children = listOf(
                FakeNode(packageName = "com.ubercab", text = "Credit Card"),
                FakeNode(packageName = "com.ubercab", className = "android.widget.EditText", isEditable = true),
            ),
        )
        val cardFormVerdict = LocalPrivacyGuard.evaluate("com.ubercab", cardFormRoot)
        assertTrue(cardFormVerdict.isBlocked)
        assertTrue(cardFormVerdict.muteMic)
        assertTrue(cardFormVerdict.requiresExplicitResume)
        assertEquals(LocalPrivacyGuard.REASON_PAYMENT_CARD_DETECTED, cardFormVerdict.reasonCode)

        val cvvRoot = FakeNode(
            packageName = "com.ubercab",
            children = listOf(FakeNode(packageName = "com.ubercab", text = "CVV")),
        )
        assertTrue(LocalPrivacyGuard.evaluate("com.ubercab", cvvRoot).isBlocked)

        val cardNumRoot = FakeNode(
            packageName = "com.ubercab",
            children = listOf(FakeNode(packageName = "com.ubercab", text = "Card number")),
        )
        assertTrue(LocalPrivacyGuard.evaluate("com.ubercab", cardNumRoot).isBlocked)
    }

    @Test
    fun ignoresInvisibleOffscreenSensitiveNodesAndAllowsPassiveOtpConsentCopy() {
        val invisibleContainerWithOffscreenPassword = FakeNode(
            packageName = "com.ubercab",
            isVisibleToUser = false,
            children = listOf(
                FakeNode(
                    packageName = "com.ubercab",
                    className = "android.widget.EditText",
                    isPassword = true,
                    isEditable = true,
                    isVisibleToUser = false,
                ),
                FakeNode(
                    packageName = "com.ubercab",
                    text = "Enter verification code",
                    isVisibleToUser = false,
                ),
            ),
        )
        val invisibleVerdict = LocalPrivacyGuard.evaluate("com.ubercab", invisibleContainerWithOffscreenPassword)
        assertFalse(invisibleVerdict.isBlocked)
        assertEquals(LocalPrivacyGuard.REASON_NONE, invisibleVerdict.reasonCode)

        val visibleChildInsideInvisibleContainer = FakeNode(
            packageName = "com.ubercab",
            isVisibleToUser = false,
            children = listOf(
                FakeNode(
                    packageName = "com.ubercab",
                    text = "Enter verification code",
                    isVisibleToUser = true,
                ),
            ),
        )
        assertTrue(LocalPrivacyGuard.evaluate("com.ubercab", visibleChildInsideInvisibleContainer).isBlocked)

        val passiveFooterRoot = FakeNode(
            packageName = "com.ubercab",
            children = listOf(
                FakeNode(
                    packageName = "com.ubercab",
                    text = "By proceeding, we will send a verification code via SMS",
                    isVisibleToUser = true,
                ),
            ),
        )
        val consentVerdict = LocalPrivacyGuard.evaluate("com.ubercab", passiveFooterRoot)
        assertFalse(consentVerdict.isBlocked)
        assertFalse(LocalPrivacyGuard.isSensitiveNode(passiveFooterRoot.children.first()))

        val realOtpPrompt = FakeNode(
            packageName = "com.ubercab",
            children = listOf(
                FakeNode(
                    packageName = "com.ubercab",
                    text = "Enter your 6-digit OTP code 482910",
                    isVisibleToUser = true,
                ),
            ),
        )
        assertTrue(LocalPrivacyGuard.evaluate("com.ubercab", realOtpPrompt).isBlocked)
    }

    @Test
    fun allowsPlayStoreAppCatalogCardsWithSearchBarWhileBlockingRealBillingForms() {
        val playCatalogRoot = FakeNode(
            packageName = "com.android.vending",
            children = listOf(
                FakeNode(
                    packageName = "com.android.vending",
                    className = "android.widget.EditText",
                    text = "Search apps & games",
                    isEditable = true,
                    isClickable = true,
                ),
                FakeNode(packageName = "com.android.vending", text = "Credit Card Bill Pay"),
                FakeNode(packageName = "com.android.vending", text = "mAadhaar"),
                FakeNode(packageName = "com.android.vending", text = "PAN Card Services"),
                FakeNode(packageName = "com.android.vending", text = "Net Banking"),
            ),
        )
        val catalogVerdict = LocalPrivacyGuard.evaluate("com.android.vending", playCatalogRoot)
        assertFalse(catalogVerdict.isBlocked)
        assertEquals(LocalPrivacyGuard.REASON_NONE, catalogVerdict.reasonCode)

        val playBillingCardNum = FakeNode(
            packageName = "com.android.vending",
            children = listOf(
                FakeNode(packageName = "com.android.vending", text = "Card number"),
                FakeNode(packageName = "com.android.vending", className = "android.widget.EditText", isEditable = true),
            ),
        )
        assertTrue(LocalPrivacyGuard.evaluate("com.android.vending", playBillingCardNum).isBlocked)

        val playBillingCvv = FakeNode(
            packageName = "com.android.vending",
            children = listOf(FakeNode(packageName = "com.android.vending", text = "CVV")),
        )
        assertTrue(LocalPrivacyGuard.evaluate("com.android.vending", playBillingCvv).isBlocked)

        val playBillingForm = FakeNode(
            packageName = "com.android.vending",
            children = listOf(
                FakeNode(packageName = "com.android.vending", text = "Credit Card"),
                FakeNode(packageName = "com.android.vending", className = "android.widget.EditText", isEditable = true),
            ),
        )
        assertTrue(LocalPrivacyGuard.evaluate("com.android.vending", playBillingForm).isBlocked)
    }
}
