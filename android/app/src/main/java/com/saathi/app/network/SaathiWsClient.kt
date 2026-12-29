package com.saathi.app.network

import com.saathi.app.protocol.ClientMessage
import com.saathi.app.protocol.SaathiJson
import com.saathi.app.protocol.ServerMessage
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import okio.ByteString
import okio.ByteString.Companion.toByteString
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import java.io.IOException
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicBoolean
import java.util.concurrent.atomic.AtomicLong
import kotlin.math.min
import kotlin.math.pow
import kotlin.math.roundToLong
import kotlin.random.Random

/**
 * Bounded, jittered exponential backoff policy for WebSocket reconnects.
 *
 * Pure JVM-testable: base 1s, exponential doubling capped at 16s, bounded ±jitter,
 * and strict attempt cap to prevent reconnect storms.
 */
data class BackoffPolicy(
    val baseDelayMs: Long = 1000L,
    val maxDelayMs: Long = 16000L,
    val jitterRatio: Double = 0.25,
    val maxAttempts: Int = 6,
) {
    init {
        require(baseDelayMs > 0L) { "baseDelayMs must be > 0" }
        require(maxDelayMs >= baseDelayMs) { "maxDelayMs must be >= baseDelayMs" }
        require(jitterRatio in 0.0..0.5) { "jitterRatio must be in [0.0, 0.5]" }
        require(maxAttempts >= 1) { "maxAttempts must be >= 1" }
    }

    fun canRetry(attempt: Int): Boolean = attempt in 1..maxAttempts

    /**
     * Computes delay in milliseconds for 1-indexed [attempt].
     * Returns `null` when [attempt] exceeds [maxAttempts].
     *
     * [randomUnit] should be in `[0.0, 1.0)` (injected cleanly for deterministic tests).
     */
    fun delayForAttempt(
        attempt: Int,
        randomUnit: Double = Random.nextDouble(),
    ): Long? {
        if (attempt < 1 || attempt > maxAttempts) return null
        val exp = (attempt - 1).coerceAtMost(20)
        val raw = baseDelayMs.toDouble() * 2.0.pow(exp.toDouble())
        val capped = min(raw, maxDelayMs.toDouble())
        val clampedUnit = randomUnit.coerceIn(0.0, 1.0)
        val jitterFactor = 1.0 + ((clampedUnit * 2.0) - 1.0) * jitterRatio
        val jittered = (capped * jitterFactor).roundToLong()
        val floor = (baseDelayMs / 2L).coerceAtLeast(1L)
        return jittered.coerceIn(floor, maxDelayMs)
    }
}

/**
 * Typed OkHttp WebSocket client for Saathi's `/ws` endpoint.
 *
 * Security & privacy:
 * - Strict allowlist JSON encoding/decoding via [SaathiJson].
 * - Validates `ws://` or `wss://` scheme before opening.
 * - Optional `Authorization: Bearer <token>` header injection (never logged or exposed).
 * - Never logs raw audio bytes, transcripts, tokens, or UI text.
 * - Tracks inbound heartbeat/liveness timestamps for dead-socket detection.
 * - Guards every callback against stale/superseded [WebSocket] instances so
 *   closing an old socket can never clobber a healthy replacement connection.
 */
class SaathiWsClient(
    private val listener: Listener,
    val backoffPolicy: BackoffPolicy = BackoffPolicy(),
    private val connectTimeoutMs: Long = DEFAULT_CONNECT_TIMEOUT_MS,
    private val pingIntervalSeconds: Long = DEFAULT_PING_INTERVAL_SECONDS,
) {
    interface Listener {
        fun onOpen()
        fun onServerMessage(message: ServerMessage)
        /**
         * Strictly non-blocking binary WebSocket receive callback.
         * Passes exact raw frame bytes (SAAT v1 envelope or legacy PCM24k) without re-stamping
         * any playback generation.
         */
        fun onAudioChunk(pcm24kLeMono: ByteArray)
        fun onClosed(reason: String)
        fun onFailure(message: String)
        fun onProtocolError(message: String) = Unit
    }

    private val client: OkHttpClient = OkHttpClient.Builder()
        .pingInterval(pingIntervalSeconds, TimeUnit.SECONDS)
        .connectTimeout(connectTimeoutMs, TimeUnit.MILLISECONDS)
        .readTimeout(0, TimeUnit.MILLISECONDS)
        .build()

    @Volatile
    private var webSocket: WebSocket? = null
    private val connected = AtomicBoolean(false)
    private val lastInboundAtMs = AtomicLong(0L)

    fun isConnected(): Boolean = connected.get()

    fun lastActivityAtMs(): Long = lastInboundAtMs.get()

    fun markHeartbeat(nowMs: Long = System.currentTimeMillis()) {
        lastInboundAtMs.set(nowMs)
    }

    fun isStale(
        livenessTimeoutMs: Long = DEFAULT_LIVENESS_TIMEOUT_MS,
        nowMs: Long = System.currentTimeMillis(),
    ): Boolean {
        if (!connected.get()) return false
        val last = lastInboundAtMs.get()
        if (last <= 0L) return false
        return (nowMs - last) >= livenessTimeoutMs
    }

    internal fun attachSocketForTest(socket: WebSocket): WebSocketListener {
        val wsListener = buildSocketListener()
        webSocket = socket
        return wsListener
    }

    private fun buildSocketListener(): WebSocketListener = object : WebSocketListener() {
        override fun onOpen(webSocket: WebSocket, response: Response) {
            if (this@SaathiWsClient.webSocket !== webSocket) return
            lastInboundAtMs.set(System.currentTimeMillis())
            connected.set(true)
            listener.onOpen()
        }

        override fun onMessage(webSocket: WebSocket, text: String) {
            if (this@SaathiWsClient.webSocket !== webSocket) return
            lastInboundAtMs.set(System.currentTimeMillis())
            val parsed = try {
                SaathiJson.decodeServerMessage(text)
            } catch (_: Exception) {
                // Non-fatal decode error: never trigger WS reconnect storm on a malformed frame.
                listener.onProtocolError("Ignored invalid server message format")
                return
            }
            listener.onServerMessage(parsed)
        }

        override fun onMessage(webSocket: WebSocket, bytes: ByteString) {
            if (this@SaathiWsClient.webSocket !== webSocket) return
            lastInboundAtMs.set(System.currentTimeMillis())
            listener.onAudioChunk(bytes.toByteArray())
        }

        override fun onClosing(webSocket: WebSocket, code: Int, reason: String) {
            if (this@SaathiWsClient.webSocket !== webSocket) return
            connected.set(false)
            webSocket.close(code, reason)
        }

        override fun onClosed(webSocket: WebSocket, code: Int, reason: String) {
            if (this@SaathiWsClient.webSocket !== webSocket) return
            connected.set(false)
            listener.onClosed(reason.ifBlank { "closed" })
        }

        override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) {
            if (this@SaathiWsClient.webSocket !== webSocket) return
            connected.set(false)
            listener.onFailure(t.javaClass.simpleName)
        }
    }

    /**
     * Opens a WebSocket connection to [url]. If [authToken] is provided, attaches an
     * `Authorization: Bearer <token>` header without logging or retaining the token.
     */
    fun connect(url: String, authToken: String? = null): Boolean {
        val trimmed = url.trim()
        if (!trimmed.startsWith("ws://") && !trimmed.startsWith("wss://")) {
            listener.onFailure("WebSocket URL must start with ws:// or wss://")
            return false
        }
        close("reconnect")
        val request = try {
            val builder = Request.Builder().url(trimmed)
            val cleanToken = authToken?.trim()
            if (!cleanToken.isNullOrEmpty() && '\r' !in cleanToken && '\n' !in cleanToken) {
                builder.header("Authorization", "Bearer $cleanToken")
            }
            builder.build()
        } catch (_: IllegalArgumentException) {
            listener.onFailure("Invalid WebSocket URL")
            return false
        }

        webSocket = client.newWebSocket(request, buildSocketListener())
        return true
    }

    fun send(message: ClientMessage): Boolean {
        val ws = webSocket ?: return false
        if (!connected.get()) return false
        val encoded = SaathiJson.encodeClientMessage(message)
        return ws.send(encoded)
    }

    fun sendAudioChunk(pcm16kLeMono: ByteArray): Boolean {
        val ws = webSocket ?: return false
        if (!connected.get() || pcm16kLeMono.isEmpty()) return false
        // Guard against unbounded outbound queue pressure.
        if (ws.queueSize() > MAX_OUTBOUND_QUEUE_BYTES) return false
        return ws.send(pcm16kLeMono.toByteString(0, pcm16kLeMono.size))
    }

    fun close(reason: String = "user_stop") {
        val old = webSocket
        webSocket = null
        connected.set(false)
        lastInboundAtMs.set(0L)
        old?.close(1000, reason)
    }

    /**
     * Attempts a single synchronous token refresh against `/api/auth/refresh` using
     * the existing session token. Never logs the token or response body.
     */
    fun refreshAuthToken(wsUrl: String, currentToken: String): String? {
        val cleanToken = currentToken.trim()
        if (cleanToken.isEmpty() || '\r' in cleanToken || '\n' in cleanToken) return null
        val refreshUrl = buildHttpRefreshUrl(wsUrl) ?: return null
        val emptyBody = "{}".toRequestBody("application/json; charset=utf-8".toMediaType())
        val request = try {
            Request.Builder()
                .url(refreshUrl)
                .post(emptyBody)
                .header("Authorization", "Bearer $cleanToken")
                .build()
        } catch (_: IllegalArgumentException) {
            return null
        }
        return try {
            client.newCall(request).execute().use { response ->
                if (!response.isSuccessful) return null
                val raw = response.body?.string().orEmpty()
                parseRefreshedToken(raw)
            }
        } catch (_: IOException) {
            null
        }
    }

    fun shutdown() {
        close("shutdown")
        client.dispatcher.executorService.shutdown()
    }

    companion object {
        private const val MAX_OUTBOUND_QUEUE_BYTES = 256L * 1024L
        const val DEFAULT_CONNECT_TIMEOUT_MS = 10_000L
        const val DEFAULT_PING_INTERVAL_SECONDS = 20L
        const val DEFAULT_LIVENESS_TIMEOUT_MS = 45_000L
        const val CLOSE_REASON_AUTH_EXPIRED = "AUTH_EXPIRED"

        fun isAuthExpiredReason(reason: String?): Boolean {
            if (reason.isNullOrBlank()) return false
            val normalized = reason.trim().uppercase()
            return normalized == CLOSE_REASON_AUTH_EXPIRED || normalized.contains("AUTH_EXPIRED")
        }

        fun buildHttpRefreshUrl(wsUrl: String): String? {
            val trimmed = wsUrl.trim()
            val schemeReplaced = when {
                trimmed.startsWith("wss://") -> "https://" + trimmed.removePrefix("wss://")
                trimmed.startsWith("ws://") -> "http://" + trimmed.removePrefix("ws://")
                else -> return null
            }
            val noFragment = schemeReplaced.substringBefore('#').substringBefore('?')
            val schemeEnd = noFragment.indexOf("://")
            if (schemeEnd < 0) return null
            val pathStart = noFragment.indexOf('/', startIndex = schemeEnd + 3)
            val origin = if (pathStart >= 0) noFragment.substring(0, pathStart) else noFragment
            return if (origin.length > "https://".length || (origin.startsWith("http://") && origin.length > "http://".length)) {
                "$origin/api/auth/refresh"
            } else {
                null
            }
        }

        fun parseRefreshedToken(rawJson: String): String? {
            if (rawJson.isBlank()) return null
            return try {
                val obj = Json.parseToJsonElement(rawJson).jsonObject
                val token = obj["token"]?.jsonPrimitive?.content
                    ?: obj["access_token"]?.jsonPrimitive?.content
                token?.trim()?.takeIf { it.isNotEmpty() && '\r' !in it && '\n' !in it }
            } catch (_: Exception) {
                null
            }
        }
    }
}
