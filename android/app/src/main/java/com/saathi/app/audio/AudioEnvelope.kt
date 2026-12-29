package com.saathi.app.audio

import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.nio.charset.CharacterCodingException
import java.nio.charset.CodingErrorAction
import java.nio.charset.StandardCharsets

/**
 * Pure JVM versioned binary audio envelope (`SAAT` v1).
 * Byte-for-byte identical to Python (`server/app/audio_envelope.py`) and
 * TypeScript (`web/src/audio/audioEnvelope.ts`).
 *
 * Layout:
 * - [0..4): ASCII magic `SAAT` (0x53 0x41 0x41 0x54)
 * - [4]: u8 protocolVersion (1)
 * - [5]: u8 audioFormat (1 = 24kHz mono PCM16 LE, 2 = 16kHz mono PCM16 LE)
 * - [6]: u8 narrationCategoryCode (1..9)
 * - [7]: u8 expiryPolicyCode (1..5)
 * - [8..12): u32 big-endian playbackGeneration
 * - [12..16): u32 big-endian sequenceNumber
 * - [16..20): u32 big-endian goalRevision
 * - [20..24): u32 big-endian sourceScreenVersion
 * - [24..26): u16 big-endian metaJsonLen (<= 512)
 * - [26 .. 26+metaJsonLen): UTF-8 compact JSON
 *     {"s":"<sessionId>","t":"<turnId>","n":"<narrationId>","a":"<actionId>"}
 *     (zero PII; empty strings omitted)
 * - [26+metaJsonLen .. end): raw PCM16 LE payload
 */
enum class AudioFormatCode(val code: Int) {
    PCM_24K_MONO_S16LE(1),
    PCM_16K_MONO_S16LE(2),
    ;

    companion object {
        fun fromCode(code: Int): AudioFormatCode? = entries.firstOrNull { it.code == code }
    }
}

enum class NarrationCategoryCode(val code: Int) {
    INITIAL_ACKNOWLEDGMENT(1),
    ACTION_PROGRESS(2),
    ACTION_RESULT(3),
    GUIDE_INSTRUCTION(4),
    CLARIFICATION(5),
    ERROR_RECOVERY(6),
    SAFETY_WARNING(7),
    TASK_COMPLETION(8),
    USER_REQUESTED_REPEAT(9),
    ;

    companion object {
        fun fromCode(code: Int): NarrationCategoryCode? = entries.firstOrNull { it.code == code }
    }
}

enum class ExpiryPolicyCode(val code: Int) {
    ON_ACTION_COMPLETE(1),
    ON_SCREEN_CHANGE(2),
    ON_GOAL_CHANGE(3),
    ON_MODE_CHANGE(4),
    NEVER(5),
    ;

    companion object {
        fun fromCode(code: Int): ExpiryPolicyCode? = entries.firstOrNull { it.code == code }
    }
}

data class AudioEnvelope(
    val protocolVersion: Int = AudioEnvelopeCodec.AUDIO_FRAME_PROTOCOL_V1,
    val sessionId: String = "",
    val turnId: String = "",
    val narrationId: String = "",
    val actionId: String = "",
    val goalRevision: Int = 0,
    val sourceScreenVersion: Int = 0,
    val playbackGeneration: Int = 0,
    val sequenceNumber: Int = 0,
    val narrationCategory: NarrationCategoryCode = NarrationCategoryCode.GUIDE_INSTRUCTION,
    val audioFormat: AudioFormatCode = AudioFormatCode.PCM_24K_MONO_S16LE,
    val expiryPolicy: ExpiryPolicyCode = ExpiryPolicyCode.ON_SCREEN_CHANGE,
    val pcm: ByteArray = ByteArray(0),
    val isLegacyRaw: Boolean = false,
) {
    override fun equals(other: Any?): Boolean {
        if (this === other) return true
        if (other !is AudioEnvelope) return false
        return protocolVersion == other.protocolVersion &&
            sessionId == other.sessionId &&
            turnId == other.turnId &&
            narrationId == other.narrationId &&
            actionId == other.actionId &&
            goalRevision == other.goalRevision &&
            sourceScreenVersion == other.sourceScreenVersion &&
            playbackGeneration == other.playbackGeneration &&
            sequenceNumber == other.sequenceNumber &&
            narrationCategory == other.narrationCategory &&
            audioFormat == other.audioFormat &&
            expiryPolicy == other.expiryPolicy &&
            isLegacyRaw == other.isLegacyRaw &&
            pcm.contentEquals(other.pcm)
    }

    override fun hashCode(): Int {
        var result = protocolVersion
        result = 31 * result + sessionId.hashCode()
        result = 31 * result + turnId.hashCode()
        result = 31 * result + narrationId.hashCode()
        result = 31 * result + actionId.hashCode()
        result = 31 * result + goalRevision
        result = 31 * result + sourceScreenVersion
        result = 31 * result + playbackGeneration
        result = 31 * result + sequenceNumber
        result = 31 * result + narrationCategory.hashCode()
        result = 31 * result + audioFormat.hashCode()
        result = 31 * result + expiryPolicy.hashCode()
        result = 31 * result + isLegacyRaw.hashCode()
        result = 31 * result + pcm.contentHashCode()
        return result
    }

    companion object {
        const val AUDIO_FRAME_PROTOCOL_V1: Int = AudioEnvelopeCodec.AUDIO_FRAME_PROTOCOL_V1
        const val HEADER_SIZE: Int = AudioEnvelopeCodec.HEADER_SIZE
        const val MAX_META_JSON_BYTES: Int = AudioEnvelopeCodec.MAX_META_JSON_BYTES
        val MAGIC: ByteArray get() = AudioEnvelopeCodec.MAGIC.copyOf()

        fun pcmDurationMs(
            byteLen: Int,
            sampleRate: Int = 24000,
            channels: Int = 1,
            bytesPerSample: Int = 2,
        ): Double = AudioEnvelopeCodec.pcmDurationMs(byteLen, sampleRate, channels, bytesPerSample)

        fun encode(env: AudioEnvelope): ByteArray = AudioEnvelopeCodec.encode(env)

        fun decode(bytes: ByteArray): AudioEnvelope? = AudioEnvelopeCodec.decode(bytes)
    }
}

object AudioEnvelopeCodec {
    val MAGIC: ByteArray = byteArrayOf(0x53, 0x41, 0x41, 0x54) // "SAAT"
    const val AUDIO_FRAME_PROTOCOL_V1: Int = 1
    const val HEADER_SIZE: Int = 26
    const val MAX_META_JSON_BYTES: Int = 512

    private val strictJson = Json {
        isLenient = false
        ignoreUnknownKeys = true
    }

    fun pcmDurationMs(
        byteLen: Int,
        sampleRate: Int = 24000,
        channels: Int = 1,
        bytesPerSample: Int = 2,
    ): Double {
        if (byteLen <= 0 || sampleRate <= 0 || channels <= 0 || bytesPerSample <= 0) {
            return 0.0
        }
        val bytesPerSecond = sampleRate.toDouble() * channels.toDouble() * bytesPerSample.toDouble()
        return (byteLen.toDouble() / bytesPerSecond) * 1000.0
    }

    fun encode(env: AudioEnvelope): ByteArray {
        require(env.protocolVersion == AUDIO_FRAME_PROTOCOL_V1) {
            "Unsupported SAAT protocol version: ${env.protocolVersion}"
        }
        require(env.playbackGeneration >= 0) { "playbackGeneration must be non-negative" }
        require(env.sequenceNumber >= 0) { "sequenceNumber must be non-negative" }
        require(env.goalRevision >= 0) { "goalRevision must be non-negative" }
        require(env.sourceScreenVersion >= 0) { "sourceScreenVersion must be non-negative" }

        val metaJson = buildJsonObject {
            if (env.sessionId.isNotEmpty()) put("s", env.sessionId)
            if (env.turnId.isNotEmpty()) put("t", env.turnId)
            if (env.narrationId.isNotEmpty()) put("n", env.narrationId)
            if (env.actionId.isNotEmpty()) put("a", env.actionId)
        }.toString()

        val metaBytes = metaJson.toByteArray(StandardCharsets.UTF_8)
        require(metaBytes.size <= MAX_META_JSON_BYTES) {
            "metadata JSON exceeds maximum size (${metaBytes.size} > $MAX_META_JSON_BYTES)"
        }

        val buffer = ByteBuffer.allocate(HEADER_SIZE + metaBytes.size + env.pcm.size)
            .order(ByteOrder.BIG_ENDIAN)

        buffer.put(MAGIC)
        buffer.put(AUDIO_FRAME_PROTOCOL_V1.toByte())
        buffer.put(env.audioFormat.code.toByte())
        buffer.put(env.narrationCategory.code.toByte())
        buffer.put(env.expiryPolicy.code.toByte())
        buffer.putInt(env.playbackGeneration)
        buffer.putInt(env.sequenceNumber)
        buffer.putInt(env.goalRevision)
        buffer.putInt(env.sourceScreenVersion)
        buffer.putShort(metaBytes.size.toShort())
        buffer.put(metaBytes)
        buffer.put(env.pcm)

        return buffer.array()
    }

    fun decode(bytes: ByteArray): AudioEnvelope? {
        if (!hasSaatMagic(bytes)) {
            return AudioEnvelope(
                protocolVersion = 0,
                sessionId = "",
                turnId = "",
                narrationId = "",
                actionId = "",
                goalRevision = 0,
                sourceScreenVersion = 0,
                playbackGeneration = 0,
                sequenceNumber = 0,
                narrationCategory = NarrationCategoryCode.GUIDE_INSTRUCTION,
                audioFormat = AudioFormatCode.PCM_24K_MONO_S16LE,
                expiryPolicy = ExpiryPolicyCode.ON_SCREEN_CHANGE,
                pcm = bytes,
                isLegacyRaw = true,
            )
        }

        if (bytes.size < HEADER_SIZE) {
            return null
        }

        val buffer = ByteBuffer.wrap(bytes).order(ByteOrder.BIG_ENDIAN)
        // Skip magic (4 bytes)
        buffer.position(4)

        val protocolVersion = buffer.get().toInt() and 0xFF
        if (protocolVersion != AUDIO_FRAME_PROTOCOL_V1) {
            return null
        }

        val rawFormat = buffer.get().toInt() and 0xFF
        val rawCategory = buffer.get().toInt() and 0xFF
        val rawExpiry = buffer.get().toInt() and 0xFF

        val audioFormat = AudioFormatCode.fromCode(rawFormat) ?: return null
        val narrationCategory = NarrationCategoryCode.fromCode(rawCategory) ?: return null
        val expiryPolicy = ExpiryPolicyCode.fromCode(rawExpiry) ?: return null

        val playbackGenLong = buffer.getInt().toLong() and 0xFFFF_FFFFL
        val sequenceNumLong = buffer.getInt().toLong() and 0xFFFF_FFFFL
        val goalRevLong = buffer.getInt().toLong() and 0xFFFF_FFFFL
        val screenVerLong = buffer.getInt().toLong() and 0xFFFF_FFFFL
        if (playbackGenLong > Int.MAX_VALUE ||
            sequenceNumLong > Int.MAX_VALUE ||
            goalRevLong > Int.MAX_VALUE ||
            screenVerLong > Int.MAX_VALUE
        ) {
            return null
        }

        val metaJsonLen = buffer.getShort().toInt() and 0xFFFF
        if (metaJsonLen > MAX_META_JSON_BYTES) {
            return null
        }

        val metaEnd = HEADER_SIZE + metaJsonLen
        if (metaEnd > bytes.size) {
            return null
        }

        val metaStr = decodeStrictUtf8(bytes, HEADER_SIZE, metaJsonLen) ?: return null
        val metaObj = try {
            strictJson.parseToJsonElement(metaStr) as? JsonObject ?: return null
        } catch (_: Exception) {
            return null
        }

        val sessionId = readMetaString(metaObj, "s") ?: return null
        val turnId = readMetaString(metaObj, "t") ?: return null
        val narrationId = readMetaString(metaObj, "n") ?: return null
        val actionId = readMetaString(metaObj, "a") ?: return null

        val pcm = bytes.copyOfRange(metaEnd, bytes.size)

        return AudioEnvelope(
            protocolVersion = protocolVersion,
            sessionId = sessionId,
            turnId = turnId,
            narrationId = narrationId,
            actionId = actionId,
            goalRevision = goalRevLong.toInt(),
            sourceScreenVersion = screenVerLong.toInt(),
            playbackGeneration = playbackGenLong.toInt(),
            sequenceNumber = sequenceNumLong.toInt(),
            narrationCategory = narrationCategory,
            audioFormat = audioFormat,
            expiryPolicy = expiryPolicy,
            pcm = pcm,
            isLegacyRaw = false,
        )
    }

    private fun hasSaatMagic(bytes: ByteArray): Boolean {
        if (bytes.size < 4) return false
        return bytes[0] == MAGIC[0] &&
            bytes[1] == MAGIC[1] &&
            bytes[2] == MAGIC[2] &&
            bytes[3] == MAGIC[3]
    }

    private fun decodeStrictUtf8(bytes: ByteArray, offset: Int, length: Int): String? {
        return try {
            val decoder = StandardCharsets.UTF_8.newDecoder()
                .onMalformedInput(CodingErrorAction.REPORT)
                .onUnmappableCharacter(CodingErrorAction.REPORT)
            decoder.decode(ByteBuffer.wrap(bytes, offset, length)).toString()
        } catch (_: CharacterCodingException) {
            null
        }
    }

    private fun readMetaString(obj: JsonObject, key: String): String? {
        val elem = obj[key] ?: return ""
        if (elem !is JsonPrimitive) return null
        if (!elem.isString) {
            return if (elem.content == "null") "" else null
        }
        return elem.content
    }
}
