package com.saathi.app.session

import com.saathi.app.protocol.SessionPhase
import com.saathi.app.protocol.SessionStateMessage
import com.saathi.app.protocol.SessionStatus
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow

/**
 * Raised when a caller invokes [SessionStateMachine.transition] with `strict = true`
 * for an illegal [SessionPhase] transition.
 */
class InvalidTransitionException(
    val fromPhase: SessionPhase,
    val toPhase: SessionPhase,
    val reason: String = "",
) : IllegalStateException(
    "Illegal session phase transition: ${fromPhase.name} -> ${toPhase.name}" +
        if (reason.isNotBlank()) " (reason=$reason)" else ""
)

/**
 * Client-side 14-state lifecycle machine matching `server/app/state_machine.py` verbatim.
 *
 * Guarantees:
 * - Guarded legal transitions per `ALLOWED_TRANSITIONS`
 * - Strictly monotonic `transitionSeq`
 * - Duplicate-session lock helper
 * - Timeout watchdog helper
 * - Observable [StateFlow] properties for UI and services
 */
class SessionStateMachine(
    initialPhase: SessionPhase = SessionPhase.IDLE,
    private val clockMs: () -> Long = { System.currentTimeMillis() },
) {
    private val lock = Any()

    private val _phase = MutableStateFlow(initialPhase)
    val phase: StateFlow<SessionPhase> = _phase.asStateFlow()

    private val _transitionSeq = MutableStateFlow(0)
    val transitionSeq: StateFlow<Int> = _transitionSeq.asStateFlow()

    @Volatile
    private var _previousPhase: SessionPhase? = null

    @Volatile
    private var _lastReason: String = ""

    @Volatile
    private var _lastTransitionAtMs: Long = clockMs()

    val currentPhase: SessionPhase get() = _phase.value
    val previousPhase: SessionPhase? get() = _previousPhase
    val lastReason: String get() = _lastReason
    val lastTransitionAtMs: Long get() = _lastTransitionAtMs
    val isTerminal: Boolean get() = _phase.value == SessionPhase.TERMINATED

    fun canTransition(toPhase: SessionPhase): Boolean = synchronized(lock) {
        val current = _phase.value
        if (toPhase == current) return@synchronized false
        toPhase in (ALLOWED_TRANSITIONS[current] ?: emptySet())
    }

    /**
     * Attempt to transition to [toPhase].
     *
     * Returns `true` if the phase changed, `false` if it was an idempotent self-transition
     * or disallowed when `strict = false`. Throws [InvalidTransitionException] when
     * `strict = true` and the transition is illegal.
     */
    fun transition(
        toPhase: SessionPhase,
        reason: String = "",
        strict: Boolean = false,
    ): Boolean = synchronized(lock) {
        val current = _phase.value
        val safeReason = sanitizeReason(reason)
        if (toPhase == current) {
            return@synchronized false
        }
        val allowed = ALLOWED_TRANSITIONS[current] ?: emptySet()
        if (toPhase !in allowed) {
            if (strict) {
                throw InvalidTransitionException(current, toPhase, safeReason)
            }
            return@synchronized false
        }
        _previousPhase = current
        _phase.value = toPhase
        _transitionSeq.value = _transitionSeq.value + 1
        _lastReason = safeReason
        _lastTransitionAtMs = clockMs()
        true
    }

    /**
     * Synchronize state from an authoritative server `session_state` frame.
     * Ignores stale sequence numbers when already ahead within the same lifecycle.
     */
    fun applyServerState(msg: SessionStateMessage): Boolean = synchronized(lock) {
        val current = _phase.value
        if (current == SessionPhase.TERMINATED) return@synchronized false
        val target = msg.phase
        if (target == current) {
            if (msg.transitionSeq > _transitionSeq.value) {
                _transitionSeq.value = msg.transitionSeq
            }
            return@synchronized false
        }
        // Never let server frames bypass an active local privacy lock.
        if (current == SessionPhase.PRIVACY_RESTRICTED && target !in setOf(
                SessionPhase.PAUSED,
                SessionPhase.OFFLINE,
                SessionPhase.FAILED,
                SessionPhase.TERMINATED,
            )
        ) {
            return@synchronized false
        }
        _previousPhase = current
        _phase.value = target
        _transitionSeq.value = maxOf(_transitionSeq.value + 1, msg.transitionSeq)
        _lastReason = sanitizeReason(msg.reason.orEmpty())
        _lastTransitionAtMs = clockMs()
        true
    }

    /**
     * Resets the state machine to `IDLE` when explicitly starting a brand-new session
     * after termination or failure.
     */
    fun reset() = synchronized(lock) {
        _previousPhase = _phase.value
        _phase.value = SessionPhase.IDLE
        _transitionSeq.value = 0
        _lastReason = ""
        _lastTransitionAtMs = clockMs()
    }

    /**
     * Duplicate-session lock helper matching `server/app/state_machine.py`.
     */
    fun isDuplicateSessionActive(
        activeSessionIds: Set<String>,
        candidateSessionId: String?,
    ): Boolean {
        if (candidateSessionId.isNullOrBlank()) return false
        return candidateSessionId in activeSessionIds
    }

    /**
     * Timeout watchdog helper returning true when the machine has spent at least
     * [timeoutMs] in a non-terminal transient phase.
     */
    fun isTimedOut(timeoutMs: Long, nowMs: Long = clockMs()): Boolean = synchronized(lock) {
        if (timeoutMs <= 0L) return@synchronized false
        val phase = _phase.value
        if (phase !in WATCHDOG_PHASES) return@synchronized false
        (nowMs - _lastTransitionAtMs) >= timeoutMs
    }

    fun toWireMessage(playbackGen: Int = 0): SessionStateMessage = synchronized(lock) {
        SessionStateMessage(
            phase = _phase.value,
            reason = _lastReason.ifBlank { null },
            transitionSeq = _transitionSeq.value,
            playbackGen = playbackGen.coerceAtLeast(0),
        )
    }

    fun toLegacyStatus(): SessionStatus = when (_phase.value) {
        SessionPhase.IDLE,
        SessionPhase.TERMINATED,
        SessionPhase.FAILED,
        SessionPhase.OFFLINE,
        SessionPhase.RECONNECTING -> SessionStatus.DISCONNECTED
        SessionPhase.INITIALIZING,
        SessionPhase.CONNECTING,
        SessionPhase.PROCESSING -> SessionStatus.THINKING
        SessionPhase.CONNECTED,
        SessionPhase.LISTENING,
        SessionPhase.WAITING_FOR_USER -> SessionStatus.LISTENING
        SessionPhase.SPEAKING -> SessionStatus.SPEAKING
        SessionPhase.PAUSED,
        SessionPhase.PRIVACY_RESTRICTED -> SessionStatus.PAUSED
    }

    private fun sanitizeReason(reason: String): String = reason
        .replace("\r", " ")
        .replace("\n", " ")
        .replace("\u0000", "")
        .trim()
        .take(128)

    companion object {
        val ALL_PHASES: List<SessionPhase> = SessionPhase.entries

        val ALLOWED_TRANSITIONS: Map<SessionPhase, Set<SessionPhase>> = mapOf(
            SessionPhase.IDLE to setOf(
                SessionPhase.INITIALIZING,
                SessionPhase.CONNECTING,
                SessionPhase.TERMINATED,
            ),
            SessionPhase.INITIALIZING to setOf(
                SessionPhase.CONNECTING,
                SessionPhase.CONNECTED,
                SessionPhase.OFFLINE,
                SessionPhase.FAILED,
                SessionPhase.TERMINATED,
            ),
            SessionPhase.CONNECTING to setOf(
                SessionPhase.CONNECTED,
                SessionPhase.RECONNECTING,
                SessionPhase.OFFLINE,
                SessionPhase.FAILED,
                SessionPhase.TERMINATED,
            ),
            SessionPhase.CONNECTED to setOf(
                SessionPhase.LISTENING,
                SessionPhase.PROCESSING,
                SessionPhase.SPEAKING,
                SessionPhase.WAITING_FOR_USER,
                SessionPhase.PAUSED,
                SessionPhase.PRIVACY_RESTRICTED,
                SessionPhase.RECONNECTING,
                SessionPhase.OFFLINE,
                SessionPhase.FAILED,
                SessionPhase.TERMINATED,
            ),
            SessionPhase.LISTENING to setOf(
                SessionPhase.PROCESSING,
                SessionPhase.SPEAKING,
                SessionPhase.WAITING_FOR_USER,
                SessionPhase.PAUSED,
                SessionPhase.PRIVACY_RESTRICTED,
                SessionPhase.RECONNECTING,
                SessionPhase.OFFLINE,
                SessionPhase.FAILED,
                SessionPhase.TERMINATED,
            ),
            SessionPhase.PROCESSING to setOf(
                SessionPhase.SPEAKING,
                SessionPhase.LISTENING,
                SessionPhase.WAITING_FOR_USER,
                SessionPhase.PAUSED,
                SessionPhase.PRIVACY_RESTRICTED,
                SessionPhase.RECONNECTING,
                SessionPhase.OFFLINE,
                SessionPhase.FAILED,
                SessionPhase.TERMINATED,
            ),
            SessionPhase.SPEAKING to setOf(
                SessionPhase.LISTENING,
                SessionPhase.WAITING_FOR_USER,
                SessionPhase.PROCESSING,
                SessionPhase.PAUSED,
                SessionPhase.PRIVACY_RESTRICTED,
                SessionPhase.RECONNECTING,
                SessionPhase.OFFLINE,
                SessionPhase.FAILED,
                SessionPhase.TERMINATED,
            ),
            SessionPhase.WAITING_FOR_USER to setOf(
                SessionPhase.LISTENING,
                SessionPhase.PROCESSING,
                SessionPhase.SPEAKING,
                SessionPhase.PAUSED,
                SessionPhase.PRIVACY_RESTRICTED,
                SessionPhase.RECONNECTING,
                SessionPhase.OFFLINE,
                SessionPhase.FAILED,
                SessionPhase.TERMINATED,
            ),
            SessionPhase.RECONNECTING to setOf(
                SessionPhase.CONNECTING,
                SessionPhase.CONNECTED,
                SessionPhase.OFFLINE,
                SessionPhase.PAUSED,
                SessionPhase.FAILED,
                SessionPhase.TERMINATED,
            ),
            SessionPhase.OFFLINE to setOf(
                SessionPhase.RECONNECTING,
                SessionPhase.CONNECTING,
                SessionPhase.PAUSED,
                SessionPhase.FAILED,
                SessionPhase.TERMINATED,
            ),
            SessionPhase.PAUSED to setOf(
                SessionPhase.CONNECTED,
                SessionPhase.LISTENING,
                SessionPhase.WAITING_FOR_USER,
                SessionPhase.PRIVACY_RESTRICTED,
                SessionPhase.RECONNECTING,
                SessionPhase.OFFLINE,
                SessionPhase.FAILED,
                SessionPhase.TERMINATED,
            ),
            SessionPhase.PRIVACY_RESTRICTED to setOf(
                SessionPhase.PAUSED,
                SessionPhase.WAITING_FOR_USER,
                SessionPhase.CONNECTED,
                SessionPhase.LISTENING,
                SessionPhase.OFFLINE,
                SessionPhase.FAILED,
                SessionPhase.TERMINATED,
            ),
            SessionPhase.FAILED to setOf(
                SessionPhase.INITIALIZING,
                SessionPhase.RECONNECTING,
                SessionPhase.CONNECTING,
                SessionPhase.TERMINATED,
            ),
            SessionPhase.TERMINATED to emptySet(),
        )

        val NON_INTERACTIVE_PHASES: Set<SessionPhase> = setOf(
            SessionPhase.IDLE,
            SessionPhase.PAUSED,
            SessionPhase.PRIVACY_RESTRICTED,
            SessionPhase.OFFLINE,
            SessionPhase.FAILED,
            SessionPhase.TERMINATED,
        )

        private val WATCHDOG_PHASES: Set<SessionPhase> = setOf(
            SessionPhase.INITIALIZING,
            SessionPhase.CONNECTING,
            SessionPhase.PROCESSING,
            SessionPhase.RECONNECTING,
        )
    }
}
