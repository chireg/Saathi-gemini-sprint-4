package com.saathi.app.overlay

import kotlinx.coroutines.NonCancellable
import kotlinx.coroutines.delay
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext

/**
 * Pure JVM-testable cancellation-safe gate for temporarily toggling overlay touch
 * pass-through around injected gestures.
 *
 * Guarantees:
 * - Competing gesture owners are strictly serialized via [mutex].
 * - `setPassThrough(true)` and the settle delay execute INSIDE `try/finally`.
 * - Restoration (`setPassThrough(false)`) runs inside `withContext(NonCancellable)` so
 *   cancellation before, during, or after the delay always leaves Stop touchable.
 */
class TouchPassThroughGate(
    private val setPassThrough: (Boolean) -> Unit,
    private val clearHighlight: () -> Unit = {},
    private val settleDelayMs: Long = DEFAULT_SETTLE_DELAY_MS,
) {
    private val mutex = Mutex()

    suspend fun <T> run(block: suspend () -> T): T = mutex.withLock {
        var acquired = false
        try {
            clearHighlight()
            acquired = true
            setPassThrough(true)
            if (settleDelayMs > 0L) {
                delay(settleDelayMs)
            }
            block()
        } finally {
            if (acquired) {
                withContext(NonCancellable) {
                    setPassThrough(false)
                }
            }
        }
    }

    companion object {
        const val DEFAULT_SETTLE_DELAY_MS = 60L
    }
}
