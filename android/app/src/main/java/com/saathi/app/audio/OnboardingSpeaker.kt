package com.saathi.app.audio

import android.content.Context
import android.speech.tts.TextToSpeech
import android.speech.tts.UtteranceProgressListener
import com.saathi.app.session.SaathiSessionState
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import java.util.concurrent.atomic.AtomicBoolean
import java.util.concurrent.atomic.AtomicInteger

/**
 * Lifecycle-safe Android TextToSpeech wrapper used for voice-assisted onboarding,
 * voice/speed previews, and permission explanations in the user's selected locale.
 */
class OnboardingSpeaker(context: Context) {

    private data class PendingSpeak(
        val key: String,
        val text: String,
        val localeTag: String,
        val voiceId: String?,
        val speechRate: Float?,
    )

    private val ready = AtomicBoolean(false)
    private val utteranceSeq = AtomicInteger(0)
    private val _isSpeaking = MutableStateFlow(false)
    val isSpeaking: StateFlow<Boolean> = _isSpeaking.asStateFlow()

    private val _speakingKey = MutableStateFlow<String?>(null)
    val speakingKey: StateFlow<String?> = _speakingKey.asStateFlow()

    @Volatile
    private var activeUtteranceId: String? = null
    private var pendingSpeak: PendingSpeak? = null
    private var tts: TextToSpeech? = null

    init {
        tts = TextToSpeech(context.applicationContext) { status ->
            val ok = status == TextToSpeech.SUCCESS
            ready.set(ok)
            if (ok) {
                tts?.setOnUtteranceProgressListener(object : UtteranceProgressListener() {
                    override fun onStart(utteranceId: String?) {
                        if (utteranceId == null || utteranceId == activeUtteranceId) {
                            _isSpeaking.value = true
                        }
                    }

                    override fun onDone(utteranceId: String?) {
                        if (utteranceId == null || utteranceId == activeUtteranceId) {
                            _isSpeaking.value = false
                            _speakingKey.value = null
                        }
                    }

                    @Deprecated("Deprecated in Java")
                    override fun onError(utteranceId: String?) {
                        if (utteranceId == null || utteranceId == activeUtteranceId) {
                            _isSpeaking.value = false
                            _speakingKey.value = null
                        }
                    }

                    override fun onError(utteranceId: String?, errorCode: Int) {
                        if (utteranceId == null || utteranceId == activeUtteranceId) {
                            _isSpeaking.value = false
                            _speakingKey.value = null
                        }
                    }
                })
                pendingSpeak?.let { pending ->
                    pendingSpeak = null
                    speak(pending.key, pending.text, pending.localeTag, pending.voiceId, pending.speechRate)
                }
            }
        }
    }

    fun toggleSpeak(
        key: String,
        text: String,
        localeTag: String,
        voiceId: String? = null,
        speechRate: Float? = null,
    ) {
        if (_isSpeaking.value && _speakingKey.value == key) {
            stop()
            return
        }
        speak(key, text, localeTag, voiceId, speechRate)
    }

    /**
     * Immediately stops any active utterance and speaks [text] using the requested
     * (or live session) voice and speech rate. Ideal for instant voice/speed previews.
     */
    fun speakForce(
        key: String,
        text: String,
        localeTag: String,
        voiceId: String? = null,
        speechRate: Float? = null,
    ) {
        if (text.isBlank()) return
        stop()
        speak(key, text, localeTag, voiceId, speechRate)
    }

    fun speak(
        key: String,
        text: String,
        localeTag: String,
        voiceId: String? = null,
        speechRate: Float? = null,
    ) {
        if (text.isBlank()) return
        if (!ready.get()) {
            pendingSpeak = PendingSpeak(key, text, localeTag, voiceId, speechRate)
            return
        }
        val engine = tts ?: return
        val resolvedVoiceId = voiceId ?: SaathiSessionState.voiceId.value
        val resolvedSpeechRate = speechRate ?: SaathiSessionState.speechRate.value
        TtsVoiceMapper.applyToEngine(
            engine = engine,
            localeTag = localeTag,
            voiceId = resolvedVoiceId,
            userSpeechRate = resolvedSpeechRate,
        )
        val id = "onboarding_${utteranceSeq.incrementAndGet()}"
        activeUtteranceId = id
        _speakingKey.value = key
        _isSpeaking.value = true
        engine.speak(text, TextToSpeech.QUEUE_FLUSH, null, id)
    }

    fun stop() {
        pendingSpeak = null
        activeUtteranceId = null
        tts?.stop()
        _isSpeaking.value = false
        _speakingKey.value = null
    }

    fun shutdown() {
        stop()
        tts?.shutdown()
        tts = null
        ready.set(false)
    }
}
