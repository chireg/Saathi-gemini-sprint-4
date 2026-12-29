package com.saathi.app.ui

import android.animation.ValueAnimator
import android.content.Context
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.LinearGradient
import android.graphics.Matrix
import android.graphics.Paint
import android.graphics.Path
import android.graphics.PathMeasure
import android.graphics.RadialGradient
import android.graphics.RectF
import android.graphics.Shader
import android.os.SystemClock
import android.util.AttributeSet
import android.view.View
import android.view.animation.LinearInterpolator
import kotlin.math.PI

/**
 * Native animated "Voice Pebble" brand mark matching the browser's `SaathiMark`
 * (`web/src/components/screens/Icons.tsx` & `web/src/styles.css:2996-3127`).
 *
 * Renders the 64x64 river-stone squircle with Deep Ocean-Sage gradient, frosted
 * liquid-glass rim sheen, diagonal gloss sweep, aqua acoustic echo arc, white
 * S-wave voice ribbon, warm Amber halo/dot, and specular glint with zero
 * allocations inside [onDraw].
 */
class SaathiPebbleLogoView @JvmOverloads constructor(
    context: Context,
    attrs: AttributeSet? = null,
    defStyleAttr: Int = 0,
) : View(context, attrs, defStyleAttr) {

    enum class LogoMode {
        SPLASH,
        HEADER,
    }

    enum class LogoState {
        IDLE,
        LISTENING,
        SPEAKING,
        COMPLETED,
    }

    private var logoMode: LogoMode = LogoMode.HEADER
    private var logoState: LogoState = LogoState.IDLE
    private var reducedMotionOverride: Boolean = false

    private var animator: ValueAnimator? = null
    private var startElapsedMs: Long = SystemClock.elapsedRealtime()
    private var completedNodStartMs: Long = -1L

    // Preallocated paints (zero allocations in onDraw)
    private val bgPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.FILL }
    private val rimFillPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.FILL }
    private val rimStrokePaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        color = Color.parseColor("#7366C7BF")
        strokeWidth = 1.2f
    }
    private val sheenPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.FILL }
    private val echoPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        color = Color.parseColor("#FF2AA89B")
        strokeWidth = 3f
        strokeCap = Paint.Cap.ROUND
    }
    private val ribbonPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        strokeWidth = 6.5f
        strokeCap = Paint.Cap.ROUND
        strokeJoin = Paint.Join.ROUND
    }
    private val amberHaloPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.FILL
        color = Color.parseColor("#FFF5B041")
    }
    private val amberDotPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.FILL }
    private val amberGlintPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.FILL
        color = Color.WHITE
    }

    // Preallocated geometry in 64x64 logical units
    private val outerRect = RectF(4f, 4f, 60f, 60f)
    private val rimRect = RectF(5f, 5f, 59f, 59f)
    private val tileClipPath = Path().apply {
        addRoundRect(outerRect, 18f, 18f, Path.Direction.CW)
    }
    private val sheenMatrix = Matrix()
    private val echoPath = Path().apply {
        moveTo(18f, 39f)
        cubicTo(21f, 43f, 27f, 45f, 32f, 45f)
        cubicTo(40f, 45f, 45f, 40f, 45f, 34f)
    }
    private val ribbonFullPath = Path().apply {
        moveTo(40.5f, 19.5f)
        cubicTo(37.2f, 16.5f, 31.2f, 15.6f, 26.2f, 17.8f)
        cubicTo(21.2f, 20f, 19.8f, 25.4f, 23.6f, 28.9f)
        cubicTo(27.2f, 32.2f, 36.8f, 31.2f, 40.4f, 34.8f)
        cubicTo(44.2f, 38.6f, 42.4f, 44.6f, 36.8f, 47f)
        cubicTo(31.2f, 49.4f, 24.4f, 47.8f, 20.8f, 43.8f)
    }
    private val ribbonMeasure = PathMeasure(ribbonFullPath, false)
    private val ribbonLength: Float = ribbonMeasure.length
    private val ribbonPartialPath = Path()

    private var glossShader: LinearGradient? = null

    init {
        bgPaint.shader = LinearGradient(
            8f, 6f, 56f, 58f,
            intArrayOf(
                Color.parseColor("#FF14736F"),
                Color.parseColor("#FF0E5A58"),
                Color.parseColor("#FF083635"),
            ),
            floatArrayOf(0f, 0.52f, 1f),
            Shader.TileMode.CLAMP,
        )
        rimFillPaint.shader = LinearGradient(
            16f, 6f, 46f, 34f,
            intArrayOf(
                Color.parseColor("#57FFFFFF"),
                Color.parseColor("#2966C7BF"),
                Color.parseColor("#002AA89B"),
            ),
            floatArrayOf(0f, 0.5f, 1f),
            Shader.TileMode.CLAMP,
        )
        ribbonPaint.shader = LinearGradient(
            18f, 16f, 46f, 48f,
            intArrayOf(
                Color.parseColor("#FFFFFFFF"),
                Color.parseColor("#FFDDF4F1"),
            ),
            floatArrayOf(0f, 1f),
            Shader.TileMode.CLAMP,
        )
        amberDotPaint.shader = RadialGradient(
            AMBER_CX - 1.44f,
            AMBER_CY - 1.44f,
            6.24f,
            intArrayOf(
                Color.parseColor("#FFFDE68A"),
                Color.parseColor("#FFF5B041"),
                Color.parseColor("#FFD97706"),
            ),
            floatArrayOf(0f, 0.6f, 1f),
            Shader.TileMode.CLAMP,
        )
        glossShader = LinearGradient(
            -26f, 0f, -4f, 0f,
            intArrayOf(
                Color.parseColor("#00FFFFFF"),
                Color.parseColor("#6BFFFFFF"),
                Color.parseColor("#00FFFFFF"),
            ),
            floatArrayOf(0f, 0.5f, 1f),
            Shader.TileMode.CLAMP,
        )
        sheenPaint.shader = glossShader
    }

    fun setLogoMode(mode: LogoMode) {
        if (logoMode == mode) return
        logoMode = mode
        if (mode == LogoMode.SPLASH) {
            startElapsedMs = SystemClock.elapsedRealtime()
        }
        invalidate()
    }

    fun setLogoState(state: LogoState) {
        if (logoState == state) return
        logoState = state
        if (state == LogoState.COMPLETED && !isMotionReduced()) {
            completedNodStartMs = SystemClock.elapsedRealtime()
        } else if (state != LogoState.COMPLETED) {
            completedNodStartMs = -1L
        }
        invalidate()
    }

    fun setReducedMotion(enabled: Boolean) {
        if (reducedMotionOverride == enabled) return
        reducedMotionOverride = enabled
        updateAnimator()
        invalidate()
    }

    fun restartSplashReveal() {
        startElapsedMs = SystemClock.elapsedRealtime()
        completedNodStartMs = -1L
        updateAnimator()
        invalidate()
    }

    private fun isMotionReduced(): Boolean =
        AccessibilityHelpers.isReducedMotionEnabled(context, reducedMotionOverride)

    private fun updateAnimator() {
        val shouldRun = isAttachedToWindow && visibility == VISIBLE && !isMotionReduced()
        if (!shouldRun) {
            animator?.cancel()
            animator = null
            return
        }
        if (animator?.isRunning == true) return
        animator = ValueAnimator.ofFloat(0f, 1f).apply {
            duration = 60_000L
            repeatCount = ValueAnimator.INFINITE
            repeatMode = ValueAnimator.RESTART
            interpolator = LinearInterpolator()
            addUpdateListener { invalidate() }
            start()
        }
    }

    override fun onAttachedToWindow() {
        super.onAttachedToWindow()
        updateAnimator()
    }

    override fun onDetachedFromWindow() {
        animator?.cancel()
        animator = null
        super.onDetachedFromWindow()
    }

    override fun onVisibilityChanged(changedView: View, visibility: Int) {
        super.onVisibilityChanged(changedView, visibility)
        updateAnimator()
    }

    override fun onDraw(canvas: Canvas) {
        super.onDraw(canvas)
        val w = width.toFloat()
        val h = height.toFloat()
        if (w <= 0f || h <= 0f) return

        val reduced = isMotionReduced()
        val nowMs = SystemClock.elapsedRealtime()
        val elapsedMs = (nowMs - startElapsedMs).coerceAtLeast(0L)
        val scale = minOf(w, h) / 64f
        val offsetX = (w - 64f * scale) * 0.5f
        val offsetY = (h - 64f * scale) * 0.5f

        canvas.save()
        canvas.translate(offsetX, offsetY)
        canvas.scale(scale, scale)

        // Completed nod transform on header emblem
        if (logoMode == LogoMode.HEADER && completedNodStartMs >= 0L) {
            val nodElapsed = (nowMs - completedNodStartMs).coerceAtLeast(0L)
            val (ty, rot, nodScale) = PebbleMotionCurves.completedNodTransform(nodElapsed, reduced)
            if (nodElapsed > COMPLETED_NOD_MS) {
                completedNodStartMs = -1L
            } else {
                canvas.translate(0f, ty)
                canvas.rotate(rot, 32f, 32f)
                canvas.scale(nodScale, nodScale, 32f, 32f)
            }
        }

        // 1. Squircle tile base
        canvas.drawRoundRect(outerRect, 18f, 18f, bgPaint)

        // 2. Frosted liquid-glass rim overlay
        canvas.drawRoundRect(rimRect, 17f, 17f, rimFillPaint)
        canvas.drawRoundRect(rimRect, 17f, 17f, rimStrokePaint)

        // 3. Diagonal liquid-glass gloss sweep clipped to squircle
        val sheenPeriod = if (logoMode == LogoMode.SPLASH) SPLASH_SHEEN_PERIOD_MS else HEADER_SHEEN_PERIOD_MS
        val sheenDelay = if (logoMode == LogoMode.SPLASH) SPLASH_SHEEN_DELAY_MS else 0L
        val (sheenX, sheenAlpha) = PebbleMotionCurves.sheenProgress(elapsedMs, sheenPeriod, sheenDelay, reduced)
        if (sheenAlpha > 0.005f) {
            canvas.save()
            canvas.clipPath(tileClipPath)
            sheenMatrix.setTranslate(sheenX, 0f)
            sheenMatrix.postSkew(-0.404f, 0f) // ~skewX(-22deg)
            sheenPaint.shader?.setLocalMatrix(sheenMatrix)
            sheenPaint.alpha = (sheenAlpha * 255f).toInt().coerceIn(0, 255)
            canvas.drawRect(0f, 0f, 64f, 64f, sheenPaint)
            canvas.restore()
        }

        // 4. Soft aqua acoustic echo curve
        val eAlpha = PebbleMotionCurves.echoAlpha(elapsedMs, logoState, reduced)
        echoPaint.alpha = (eAlpha * 255f).toInt().coerceIn(0, 255)
        canvas.drawPath(echoPath, echoPaint)

        // 5. Continuous white S-wave voice ribbon (stroke-drawn reveal in SPLASH mode)
        if (logoMode == LogoMode.SPLASH) {
            val frac = PebbleMotionCurves.splashRibbonFraction(elapsedMs, reduced)
            if (frac >= 0.999f) {
                canvas.drawPath(ribbonFullPath, ribbonPaint)
            } else if (frac > 0.001f) {
                ribbonPartialPath.reset()
                ribbonMeasure.getSegment(0f, ribbonLength * frac, ribbonPartialPath, true)
                canvas.drawPath(ribbonPartialPath, ribbonPaint)
            }
        } else {
            canvas.drawPath(ribbonFullPath, ribbonPaint)
        }

        // 6. Warm Amber acoustic halo, dot, and glint
        val (amberScale, amberAlpha) = if (logoMode == LogoMode.SPLASH && elapsedMs < SPLASH_SPARK_END_MS) {
            PebbleMotionCurves.splashAmberScale(elapsedMs, reduced)
        } else {
            val dotScale = PebbleMotionCurves.amberDotScale(elapsedMs, logoState, reduced)
            dotScale to 1f
        }
        val (haloScale, haloAlpha) = if (logoMode == LogoMode.SPLASH && elapsedMs < SPLASH_SPARK_END_MS) {
            amberScale to (0.26f * amberAlpha)
        } else {
            PebbleMotionCurves.amberHaloMetrics(elapsedMs, logoState, reduced)
        }

        // Halo
        canvas.save()
        canvas.scale(haloScale, haloScale, AMBER_CX, AMBER_CY)
        amberHaloPaint.alpha = (haloAlpha * 255f).toInt().coerceIn(0, 255)
        canvas.drawCircle(AMBER_CX, AMBER_CY, 8.2f, amberHaloPaint)
        canvas.restore()

        // Dot + glint
        canvas.save()
        canvas.scale(amberScale, amberScale, AMBER_CX, AMBER_CY)
        amberDotPaint.alpha = (amberAlpha * 255f).toInt().coerceIn(0, 255)
        canvas.drawCircle(AMBER_CX, AMBER_CY, 4.8f, amberDotPaint)
        amberGlintPaint.alpha = (0.78f * amberAlpha * 255f).toInt().coerceIn(0, 255)
        canvas.drawCircle(42.8f, 18.1f, 1.4f, amberGlintPaint)
        canvas.restore()

        canvas.restore()
    }

    /**
     * Pure JVM-testable animation math mirroring `web/src/styles.css:2996-3127`.
     */
    object PebbleMotionCurves {
        const val SPLASH_RIBBON_MS = 950L
        const val SPLASH_SPARK_DELAY_MS = 520L
        const val SPLASH_SPARK_DURATION_MS = 550L
        const val SPLASH_SPARK_END_MS = SPLASH_SPARK_DELAY_MS + SPLASH_SPARK_DURATION_MS
        const val HEADER_SHEEN_PERIOD_MS = 5600L
        const val SPLASH_SHEEN_PERIOD_MS = 4400L
        const val SPLASH_SHEEN_DELAY_MS = 900L
        const val IDLE_BREATH_MS = 3800L
        const val LISTEN_ECHO_MS = 1800L
        const val SPEAK_CADENCE_MS = 1500L
        const val COMPLETED_NOD_MS = 950L

        /** Smooth deceleration curve matching CSS `cubic-bezier(0.22, 1, 0.36, 1)`. */
        private fun easeCalm(t: Float): Float {
            val c = t.coerceIn(0f, 1f)
            val inv = 1f - c
            return 1f - (inv * inv * inv)
        }

        private fun smoothWave(phase01: Float): Float =
            0.5f - 0.5f * kotlin.math.cos(phase01 * 2.0 * PI).toFloat()

        private fun lerp(a: Float, b: Float, t: Float): Float = a + (b - a) * t

        fun splashRibbonFraction(elapsedMs: Long, reducedMotion: Boolean): Float {
            if (reducedMotion || elapsedMs >= SPLASH_RIBBON_MS) return 1f
            if (elapsedMs <= 0L) return 0f
            return easeCalm(elapsedMs.toFloat() / SPLASH_RIBBON_MS.toFloat())
        }

        /** Returns `(scale, alpha)` matching `saathi-pebble-spark-bloom`. */
        fun splashAmberScale(elapsedMs: Long, reducedMotion: Boolean): Pair<Float, Float> {
            if (reducedMotion) return 1f to 1f
            val local = elapsedMs - SPLASH_SPARK_DELAY_MS
            if (local <= 0L) return 0.2f to 0f
            if (local >= SPLASH_SPARK_DURATION_MS) return 1f to 1f
            val p = local.toFloat() / SPLASH_SPARK_DURATION_MS.toFloat()
            return if (p < 0.65f) {
                val u = easeCalm(p / 0.65f)
                lerp(0.2f, 1.22f, u) to u
            } else {
                val u = easeCalm((p - 0.65f) / 0.35f)
                lerp(1.22f, 1.0f, u) to 1f
            }
        }

        /** Returns `(translateXIn64Units, alpha)` matching `saathi-pebble-sheen`. */
        fun sheenProgress(
            elapsedMs: Long,
            periodMs: Long,
            delayMs: Long,
            reducedMotion: Boolean,
        ): Pair<Float, Float> {
            if (reducedMotion || periodMs <= 0L) return 0f to 0f
            val adjusted = elapsedMs - delayMs
            if (adjusted < 0L) return -12f to 0f
            val p = (adjusted % periodMs).toFloat() / periodMs.toFloat()
            return when {
                p < 0.08f -> lerp(-12f, 15f, p / 0.08f) to (p / 0.08f)
                p < 0.32f -> lerp(15f, 96f, (p - 0.08f) / 0.24f) to 1f
                p < 0.38f -> 96f to (1f - (p - 0.32f) / 0.06f)
                else -> 96f to 0f
            }
        }

        private fun speakCadenceScale(phase01: Float): Float = when {
            phase01 < 0.18f -> lerp(0.96f, 1.24f, easeCalm(phase01 / 0.18f))
            phase01 < 0.34f -> lerp(1.24f, 1.0f, easeCalm((phase01 - 0.18f) / 0.16f))
            phase01 < 0.52f -> lerp(1.0f, 1.28f, easeCalm((phase01 - 0.34f) / 0.18f))
            phase01 < 0.70f -> lerp(1.28f, 1.0f, easeCalm((phase01 - 0.52f) / 0.18f))
            else -> lerp(1.0f, 0.96f, (phase01 - 0.70f) / 0.30f)
        }

        fun amberDotScale(elapsedMs: Long, state: LogoState, reducedMotion: Boolean): Float {
            if (reducedMotion) return 1f
            val safe = elapsedMs.coerceAtLeast(0L)
            return if (state == LogoState.SPEAKING) {
                speakCadenceScale((safe % SPEAK_CADENCE_MS).toFloat() / SPEAK_CADENCE_MS.toFloat())
            } else {
                lerp(1f, 1.12f, smoothWave((safe % IDLE_BREATH_MS).toFloat() / IDLE_BREATH_MS.toFloat()))
            }
        }

        /** Returns `(scale, alpha)` for the warm Amber halo behind the dot. */
        fun amberHaloMetrics(elapsedMs: Long, state: LogoState, reducedMotion: Boolean): Pair<Float, Float> {
            if (reducedMotion) return 1f to 0.24f
            val safe = elapsedMs.coerceAtLeast(0L)
            return if (state == LogoState.SPEAKING) {
                val s = speakCadenceScale((safe % SPEAK_CADENCE_MS).toFloat() / SPEAK_CADENCE_MS.toFloat())
                val a = (0.20f + (s - 0.96f) * 1.1f).coerceIn(0.16f, 0.54f)
                s to a
            } else {
                val w = smoothWave((safe % IDLE_BREATH_MS).toFloat() / IDLE_BREATH_MS.toFloat())
                lerp(0.90f, 1.24f, w) to lerp(0.16f, 0.38f, w)
            }
        }

        fun echoAlpha(elapsedMs: Long, state: LogoState, reducedMotion: Boolean): Float {
            if (reducedMotion || state != LogoState.LISTENING) return 0.45f
            val safe = elapsedMs.coerceAtLeast(0L)
            val w = smoothWave((safe % LISTEN_ECHO_MS).toFloat() / LISTEN_ECHO_MS.toFloat())
            return lerp(0.35f, 0.95f, w)
        }

        /** Returns `(translateY, rotateDeg, scale)` matching `saathi-pebble-nod`. */
        fun completedNodTransform(nodElapsedMs: Long, reducedMotion: Boolean): Triple<Float, Float, Float> {
            if (reducedMotion || nodElapsedMs <= 0L || nodElapsedMs >= COMPLETED_NOD_MS) {
                return Triple(0f, 0f, 1f)
            }
            val p = nodElapsedMs.toFloat() / COMPLETED_NOD_MS.toFloat()
            return when {
                p < 0.26f -> {
                    val u = easeCalm(p / 0.26f)
                    Triple(lerp(0f, 2f, u), lerp(0f, -2f, u), lerp(1f, 0.96f, u))
                }
                p < 0.58f -> {
                    val u = easeCalm((p - 0.26f) / 0.32f)
                    Triple(lerp(2f, -3f, u), lerp(-2f, 4f, u), lerp(0.96f, 1.04f, u))
                }
                else -> {
                    val u = easeCalm((p - 0.58f) / 0.42f)
                    Triple(lerp(-3f, 0f, u), lerp(4f, 0f, u), lerp(1.04f, 1f, u))
                }
            }
        }
    }

    companion object {
        private const val AMBER_CX = 44.2f
        private const val AMBER_CY = 19.5f
        private const val SPLASH_SPARK_END_MS = PebbleMotionCurves.SPLASH_SPARK_END_MS
        private const val SPLASH_SHEEN_PERIOD_MS = PebbleMotionCurves.SPLASH_SHEEN_PERIOD_MS
        private const val HEADER_SHEEN_PERIOD_MS = PebbleMotionCurves.HEADER_SHEEN_PERIOD_MS
        private const val SPLASH_SHEEN_DELAY_MS = PebbleMotionCurves.SPLASH_SHEEN_DELAY_MS
        private const val COMPLETED_NOD_MS = PebbleMotionCurves.COMPLETED_NOD_MS
    }
}
