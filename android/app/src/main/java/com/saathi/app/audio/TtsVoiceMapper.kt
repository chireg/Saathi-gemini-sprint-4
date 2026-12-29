package com.saathi.app.audio

import android.speech.tts.TextToSpeech
import java.util.Locale

/**
 * Voice profile tuning for each preset exposed in `VoiceCatalog`.
 */
data class VoiceProfile(
    val id: String,
    val pitch: Float,
    val rateMultiplier: Float,
    val preferredGender: String,
    val indexHint: Int,
)

/**
 * Pure JVM-testable representation of an installed TTS voice.
 */
data class VoiceCandidate(
    val name: String,
    val language: String,
    val country: String = "",
    val isNetworkConnectionRequired: Boolean = false,
)

/**
 * Maps Saathi voice presets and user speech speed preferences to Android [TextToSpeech]
 * engine parameters (locale, distinct voice, effective speech rate, and pitch).
 */
object TtsVoiceMapper {
    const val DEFAULT_VOICE_ID = "Fola"
    const val MIN_EFFECTIVE_RATE = 0.60f
    const val MAX_EFFECTIVE_RATE = 1.60f

    private val MALE_KEYWORD_REGEX = Regex("""(^|[^a-z])(male|man|boy)([^a-z]|$)""")

    val profiles: List<VoiceProfile> = listOf(
        VoiceProfile(
            id = "Fola",
            pitch = 1.00f,
            rateMultiplier = 1.00f,
            preferredGender = "female",
            indexHint = 0,
        ),
        VoiceProfile(
            id = "Kavi",
            pitch = 0.90f,
            rateMultiplier = 0.92f,
            preferredGender = "male",
            indexHint = 1,
        ),
        VoiceProfile(
            id = "Meera",
            pitch = 1.12f,
            rateMultiplier = 1.04f,
            preferredGender = "female",
            indexHint = 2,
        ),
        VoiceProfile(
            id = "Aarav",
            pitch = 0.84f,
            rateMultiplier = 0.96f,
            preferredGender = "male",
            indexHint = 3,
        ),
    )

    fun resolveProfile(voiceId: String?): VoiceProfile =
        profiles.firstOrNull { it.id.equals(voiceId?.trim(), ignoreCase = true) }
            ?: profiles.first()

    /**
     * Computes the effective TTS speech rate for [userRate] and [voiceId], clamped safely
     * into `[0.60f, 1.60f]` and guarding against NaN, Infinity, zero, or negative values.
     */
    fun computeEffectiveRate(userRate: Float, voiceId: String): Float {
        val safeUserRate = if (userRate.isFinite() && userRate > 0f) userRate else 1.0f
        val profile = resolveProfile(voiceId)
        return (safeUserRate * profile.rateMultiplier).coerceIn(MIN_EFFECTIVE_RATE, MAX_EFFECTIVE_RATE)
    }

    /**
     * Returns the tuned pitch multiplier for [voiceId].
     */
    fun resolvePitch(voiceId: String): Float = resolveProfile(voiceId).pitch

    /**
     * Deterministically selects a voice name from [available] matching [localeTag] and [voiceId].
     *
     * Prefers country-exact matches over language-only matches, offline/local voices over
     * network voices, gender-keyword matches when present, and spreads presets across
     * distinct candidates via [VoiceProfile.indexHint] modulo candidate count.
     */
    fun selectVoiceName(
        available: List<VoiceCandidate>,
        localeTag: String,
        voiceId: String,
    ): String? {
        if (available.isEmpty()) return null

        val normalizedTag = localeTag.trim().replace('_', '-')
        val locale = Locale.forLanguageTag(normalizedTag)
        val targetLang = locale.language.lowercase(Locale.ROOT)
        val targetCountry = locale.country.lowercase(Locale.ROOT)
        if (targetLang.isEmpty()) return null

        val langMatches = available.filter {
            it.language.trim().lowercase(Locale.ROOT) == targetLang
        }
        if (langMatches.isEmpty()) return null

        val exactMatches = if (targetCountry.isNotEmpty()) {
            langMatches.filter {
                it.country.trim().lowercase(Locale.ROOT) == targetCountry
            }
        } else {
            emptyList()
        }

        val localePool = exactMatches.ifEmpty { langMatches }
        val localPool = localePool.filterNot { it.isNetworkConnectionRequired }
        val sortedPool = (if (localPool.isNotEmpty()) localPool else localePool)
            .sortedBy { it.name.lowercase(Locale.ROOT) }

        if (sortedPool.size == 1) {
            return sortedPool[0].name
        }

        val profile = resolveProfile(voiceId)
        val genderMatches = sortedPool.filter { candidate ->
            matchesGenderHint(candidate.name, profile.preferredGender)
        }

        if (genderMatches.isNotEmpty()) {
            // Pair female hints (0, 2 -> offsets 0, 1) and male hints (1, 3 -> offsets 0, 1)
            // so two same-gender presets select distinct voices when multiple are installed.
            val genderOffset = profile.indexHint / 2
            return genderMatches[genderOffset % genderMatches.size].name
        }

        return sortedPool[profile.indexHint % sortedPool.size].name
    }

    /**
     * Applies language, matched voice (when available), effective speech rate, and pitch
     * to an Android [TextToSpeech] engine safely.
     */
    fun applyToEngine(
        engine: TextToSpeech,
        localeTag: String,
        voiceId: String,
        userSpeechRate: Float,
    ) {
        val normalizedTag = localeTag.trim().replace('_', '-')
        val locale = Locale.forLanguageTag(normalizedTag)
        try {
            engine.language = locale
        } catch (_: Throwable) {
            // Ignore vendor TTS locale edge cases.
        }

        try {
            val voices = engine.voices
            if (!voices.isNullOrEmpty()) {
                val candidates = voices.mapNotNull { voice ->
                    val vLocale = voice.locale ?: return@mapNotNull null
                    val vName = voice.name ?: return@mapNotNull null
                    VoiceCandidate(
                        name = vName,
                        language = vLocale.language.orEmpty(),
                        country = vLocale.country.orEmpty(),
                        isNetworkConnectionRequired = voice.isNetworkConnectionRequired,
                    )
                }
                val selectedName = selectVoiceName(candidates, localeTag, voiceId)
                if (selectedName != null) {
                    val matchedVoice = voices.firstOrNull { it.name == selectedName }
                    if (matchedVoice != null) {
                        engine.voice = matchedVoice
                    }
                }
            }
        } catch (_: Throwable) {
            // Some TTS engines throw when querying or assigning voices.
        }

        val effectiveRate = computeEffectiveRate(userSpeechRate, voiceId)
        val pitch = resolvePitch(voiceId)
        try {
            engine.setSpeechRate(effectiveRate)
        } catch (_: Throwable) {
            // Best-effort.
        }
        try {
            engine.setPitch(pitch)
        } catch (_: Throwable) {
            // Best-effort.
        }
    }

    private fun matchesGenderHint(voiceName: String, preferredGender: String): Boolean {
        val lower = voiceName.lowercase(Locale.ROOT)
        val isFemale = lower.contains("female") || lower.contains("woman") || lower.contains("girl")
        val isMale = !isFemale && MALE_KEYWORD_REGEX.containsMatchIn(lower)
        return when (preferredGender.lowercase(Locale.ROOT)) {
            "female" -> isFemale
            "male" -> isMale
            else -> false
        }
    }
}
