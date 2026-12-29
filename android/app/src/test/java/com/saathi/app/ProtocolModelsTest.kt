package com.saathi.app

import com.saathi.app.protocol.AgentMode
import com.saathi.app.protocol.CLOCK_PACKAGE_NAME
import com.saathi.app.protocol.ClientKind
import com.saathi.app.protocol.ControlItem
import com.saathi.app.protocol.ControlKind
import com.saathi.app.protocol.ControlRole
import com.saathi.app.protocol.ControlsMessage
import com.saathi.app.protocol.DayCode
import com.saathi.app.protocol.GoalSpec
import com.saathi.app.protocol.GoalUpdateMessage
import com.saathi.app.protocol.HighlightMessage
import com.saathi.app.protocol.HighlightResultMessage
import com.saathi.app.protocol.HintMessage
import com.saathi.app.protocol.HintStatus
import com.saathi.app.protocol.InterruptMessage
import com.saathi.app.protocol.InterruptReason
import com.saathi.app.protocol.LanguageMessage
import com.saathi.app.protocol.LanguageSource
import com.saathi.app.protocol.PauseMessage
import com.saathi.app.protocol.PauseReason
import com.saathi.app.protocol.PersistedAlarm
import com.saathi.app.protocol.RepeatMessage
import com.saathi.app.protocol.ResumeMessage
import com.saathi.app.protocol.SaathiJson
import com.saathi.app.protocol.ScreenType
import com.saathi.app.protocol.SessionReadyMessage
import com.saathi.app.protocol.StartMessage
import com.saathi.app.protocol.StateMessage
import com.saathi.app.protocol.StopMessage
import com.saathi.app.protocol.TextInputMessage
import kotlinx.serialization.SerializationException
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class ProtocolModelsTest {

    @Test
    fun startMessageMatchesWireContractVerbatim() {
        val json = SaathiJson.encodeClientMessage(
            StartMessage(
                clientKind = ClientKind.ANDROID_CLOCK,
                locale = "te-IN",
                micAvailable = true,
                goal = GoalSpec(6, 30, listOf(DayCode.MO, DayCode.TU), enabled = true),
                mode = AgentMode.AUTO,
            )
        )
        assertTrue(json.contains("\"type\":\"start\""))
        assertTrue(json.contains("\"clientKind\":\"android_clock\""))
        assertTrue(json.contains("\"locale\":\"te-IN\""))
        assertTrue(json.contains("\"micAvailable\":true"))
        assertTrue(json.contains("\"hour24\":6"))
        assertTrue(json.contains("\"minute\":30"))
        assertTrue(json.contains("\"mode\":\"auto\""))
    }

    @Test
    fun controlsMessageSerializesOnlyAllowlistedFieldsAndNoCoordinates() {
        val msg = ControlsMessage(
            screen = ScreenType.REPEAT,
            screenRev = 12,
            goalRev = 3,
            guidanceRev = 8,
            appId = CLOCK_PACKAGE_NAME,
            controls = listOf(
                ControlItem(
                    id = "r12_su",
                    role = ControlRole.CHECKBOX,
                    kind = ControlKind.DAY_SU,
                    label = "Sunday",
                    checked = true,
                    enabled = true,
                    visible = true,
                )
            ),
            persistedAlarms = listOf(
                PersistedAlarm(
                    alarmId = "a1",
                    hour24 = 6,
                    minute = 30,
                    days = listOf(DayCode.MO, DayCode.TU, DayCode.WE, DayCode.TH, DayCode.FR),
                    enabled = true,
                    daysKnown = true,
                )
            ),
        )
        val json = SaathiJson.encodeClientMessage(msg)
        assertTrue(json.contains("\"type\":\"controls\""))
        assertTrue(json.contains("\"appId\":\"com.google.android.deskclock\""))
        assertTrue(json.contains("\"selected\":null"))
        assertTrue(json.contains("\"daysKnown\":true"))
        for (forbidden in listOf("bounds", "rect", "left", "top", "right", "bottom", "width", "height", "password")) {
            assertFalse("Forbidden key '$forbidden' found in: $json", json.contains("\"$forbidden\""))
        }
    }

    @Test
    fun allOtherClientMessagesEncodeExactDiscriminators() {
        assertTrue(SaathiJson.encodeClientMessage(LanguageMessage("hi-IN", LanguageSource.MANUAL)).contains("\"type\":\"language\""))
        assertTrue(SaathiJson.encodeClientMessage(GoalUpdateMessage(1, 6, 30, listOf(DayCode.MO), true)).contains("\"type\":\"goal_update\""))
        assertTrue(SaathiJson.encodeClientMessage(HighlightResultMessage("req_1", "r1_su", 1, 1, 1, true, null)).contains("\"type\":\"highlight_result\""))
        assertTrue(SaathiJson.encodeClientMessage(InterruptMessage(InterruptReason.BARGE_IN, 2)).contains("\"type\":\"interrupt\""))
        assertTrue(SaathiJson.encodeClientMessage(TextInputMessage("6:30 AM daily", 1, 0)).contains("\"type\":\"text_input\""))
        assertTrue(SaathiJson.encodeClientMessage(RepeatMessage(1, 1, 1)).contains("\"type\":\"repeat\""))
        assertTrue(SaathiJson.encodeClientMessage(PauseMessage(PauseReason.LEFT_CLOCK)).contains("\"type\":\"pause\""))
        assertTrue(SaathiJson.encodeClientMessage(ResumeMessage()).contains("\"type\":\"resume\""))
        assertTrue(SaathiJson.encodeClientMessage(StopMessage()).contains("\"type\":\"stop\""))
    }

    @Test
    fun decodesServerMessagesStrictly() {
        val ready = SaathiJson.decodeServerMessage(
            """{"type":"session_ready","sessionId":"s1","modelId":"deterministic-local","mode":"deterministic","locale":"te-IN","audioInHz":16000,"audioOutHz":24000,"fixtureMode":false}"""
        ) as SessionReadyMessage
        assertEquals("s1", ready.sessionId)
        assertEquals(AgentMode.DETERMINISTIC, ready.mode)

        val hint = SaathiJson.decodeServerMessage(
            """{"type":"hint","guidanceRev":2,"screenRev":3,"goalRev":1,"locale":"hi-IN","text":"रविवार बंद करें","speak":true,"playbackGen":4,"status":"active"}"""
        ) as HintMessage
        assertEquals(HintStatus.ACTIVE, hint.status)
        assertEquals("hi-IN", hint.locale)

        val hl = SaathiJson.decodeServerMessage(
            """{"type":"highlight","requestId":"req_1","controlId":"r3_su","screenRev":3,"goalRev":1,"guidanceRev":2,"cueLabel":"Tap here"}"""
        ) as HighlightMessage
        assertEquals("req_1", hl.requestId)

        val state = SaathiJson.decodeServerMessage(
            """{"type":"state","status":"listening","playbackGen":1}"""
        ) as StateMessage
        assertEquals(1, state.playbackGen)
    }

    @Test(expected = SerializationException::class)
    fun rejectsUnknownExtraKeysOnServerMessage() {
        SaathiJson.decodeServerMessage(
            """{"type":"stopped","reason":"done","unexpectedSecret":"oops"}"""
        )
    }
}
