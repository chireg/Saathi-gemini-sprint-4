package com.saathi.app

import com.saathi.app.audio.SaathiMicrophoneService
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class ClearHighlightAudioPolicyTest {

    @Test
    fun visualOnlyClearReasonsDoNotInterruptAudio() {
        assertFalse(SaathiMicrophoneService.shouldInterruptAudioForClearReason("screen_change"))
        assertFalse(SaathiMicrophoneService.shouldInterruptAudioForClearReason("no_target"))
        assertFalse(SaathiMicrophoneService.shouldInterruptAudioForClearReason("task_completed"))
        assertFalse(SaathiMicrophoneService.shouldInterruptAudioForClearReason("highlight_timeout"))
        assertFalse(SaathiMicrophoneService.shouldInterruptAudioForClearReason("ws_closed"))
    }

    @Test
    fun explicitStopAndPrivacyClearReasonsDoInterruptAudio() {
        assertTrue(SaathiMicrophoneService.shouldInterruptAudioForClearReason("barge_in"))
        assertTrue(SaathiMicrophoneService.shouldInterruptAudioForClearReason("privacy_blocked"))
        assertTrue(SaathiMicrophoneService.shouldInterruptAudioForClearReason("user_stop"))
        assertTrue(SaathiMicrophoneService.shouldInterruptAudioForClearReason("user_pause"))
        assertTrue(SaathiMicrophoneService.shouldInterruptAudioForClearReason("goal_change"))
        assertTrue(SaathiMicrophoneService.shouldInterruptAudioForClearReason("language_change"))
        assertTrue(SaathiMicrophoneService.shouldInterruptAudioForClearReason("permission_revoked"))
        assertTrue(SaathiMicrophoneService.shouldInterruptAudioForClearReason("screen_locked"))
        assertTrue(SaathiMicrophoneService.shouldInterruptAudioForClearReason("session_closed"))
    }
}
