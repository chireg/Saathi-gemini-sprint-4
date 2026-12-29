package com.saathi.app

import com.saathi.app.error.SaathiErrorCatalog
import com.saathi.app.protocol.ErrorCategory
import com.saathi.app.protocol.SaathiJson
import com.saathi.app.protocol.TypedErrorMessage
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class SaathiErrorTest {

    private val expectedCodes = setOf(
        "CONN_DROPPED",
        "CONN_TIMEOUT",
        "OFFLINE",
        "TARGET_NOT_FOUND",
        "SCREEN_SHARE_STOPPED",
        "PRIVACY_BLOCKED",
        "PRIVACY_PIN_OTP",
        "AUTH_EXPIRED",
        "AUTH_INVALID",
        "QUOTA_EXCEEDED",
        "MODEL_UNAVAILABLE",
        "STALE_SCREEN",
        "MIC_DENIED",
        "A11Y_REVOKED",
        "RATE_LIMITED",
        "MAX_SESSIONS",
        "DUPLICATE_SESSION",
        "INVALID_PAYLOAD",
        "SAFETY_REFUSED",
        "INTERNAL_ERROR",
    )

    @Test
    fun catalogMatchesAll20ServerCodesAndAll9Categories() {
        assertEquals(20, SaathiErrorCatalog.allCodes().size)
        assertEquals(expectedCodes, SaathiErrorCatalog.allCodes())

        val categories = SaathiErrorCatalog.allCodes()
            .map { SaathiErrorCatalog.fromCode(it).category }
            .toSet()
        assertEquals(ErrorCategory.entries.toSet(), categories)
    }

    @Test
    fun userMessagesContainZeroStackTracesOrHttpCodes() {
        for (code in expectedCodes) {
            val err = SaathiErrorCatalog.fromCode(code)
            assertTrue(err.userMessage.isNotBlank())
            assertTrue(err.recoveryAction.isNotBlank())
            assertFalse("Unexpected exception wording in $code", err.userMessage.contains("Exception"))
            assertFalse("Unexpected HTTP code in $code", err.userMessage.contains("500"))
            assertFalse("Unexpected HTTP code in $code", err.userMessage.contains("401"))
            assertFalse("Unexpected stack trace in $code", err.userMessage.contains("Traceback"))
        }
    }

    @Test
    fun unknownCodesFallBackSafelyAndRedactSecrets() {
        val fallback = SaathiErrorCatalog.fromCode(
            "DOES_NOT_EXIST",
            overrideMessage = "Contact user@example.com with AIzaSySecretKey1234567890",
        )
        assertEquals("INTERNAL_ERROR", fallback.diagnosticCode)
        assertEquals(ErrorCategory.FATAL, fallback.category)
        assertFalse(fallback.userMessage.contains("user@example.com"))
        assertFalse(fallback.userMessage.contains("AIzaSy"))
        assertTrue(fallback.userMessage.contains("[REDACTED]"))
    }

    @Test
    fun roundTripsTypedErrorWireMessage() {
        val err = SaathiErrorCatalog.fromCode("PRIVACY_PIN_OTP")
        val wire = err.toWireMessage()
        val encoded = SaathiJson.encodeServerMessage(wire)
        assertTrue(encoded.contains("\"type\":\"typed_error\""))
        val decoded = SaathiJson.decodeServerMessage(encoded) as TypedErrorMessage
        val rebuilt = SaathiErrorCatalog.fromWireMessage(decoded)
        assertEquals(err.diagnosticCode, rebuilt.diagnosticCode)
        assertEquals(err.category, rebuilt.category)
        assertEquals(err.targetUiState, rebuilt.targetUiState)
    }
}
