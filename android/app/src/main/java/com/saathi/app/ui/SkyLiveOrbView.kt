package com.saathi.app.ui

import android.animation.ValueAnimator
import android.content.Context
import android.graphics.Canvas
import android.graphics.LinearGradient
import android.graphics.Paint
import android.graphics.Path
import android.graphics.RectF
import android.graphics.Shader
import android.util.AttributeSet
import android.util.TypedValue
import android.view.View
import android.view.animation.AccelerateDecelerateInterpolator
import android.view.animation.LinearInterpolator
import androidx.core.content.ContextCompat
import com.saathi.app.R
import kotlin.math.min
import kotlin.math.roundToInt
import kotlin.math.sin

/**
 * Real-time Canvas orb representing genuine assistant states — zero fake progress bars.
 * Adapts automatically to light/dark design tokens and respects reduced-motion settings.
 */
class SkyLiveOrbView @JvmOverloads constructor(
    context: Context,
    attrs: AttributeSet? = null,
    defStyleAttr: Int = 0,
) : View(context, attrs, defStyleAttr) {

    enum class OrbState {
        IDLE,
        LISTENING,
        UNDERSTANDING,
        SPEAKING,
        WAITING_FOR_USER,
        RECONNECTING,
        PRIVACY_MODE,
        COMPLETED,
    }

    private var orbState: OrbState = OrbState.IDLE
    private var reducedMotionOverride: Boolean = false
    private var phase: Float = 0f
    private var animator: ValueAnimator? = null
    private var lastGradientRadius: Float = -1f
    private var lastMutedState: Boolean? = null
    private var lastPrivacyState: Boolean? = null

    private val haloPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.FILL }
    private val ringPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        strokeCap = Paint.Cap.ROUND
    }
    private val corePaint = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.FILL }
    private val rimPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        strokeWidth = dpF(2.5f)
    }
    private val glyphFillPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.FILL }
    private val glyphStrokePaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        strokeCap = Paint.Cap.ROUND
        strokeJoin = Paint.Join.ROUND
    }
    private val shieldPath = Path()
    private val checkPath = Path()
    private val ovalRect = RectF()

    init {
        refreshThemePaints()
        updateContentDescription()
        isClickable = true
        isFocusable = true
    }

    fun setReducedMotion(enabled: Boolean) {
        if (reducedMotionOverride == enabled) return
        reducedMotionOverride = enabled
        updateAnimator()
        invalidate()
    }

    fun setState(newState: OrbState) {
        if (orbState == newState) return
        orbState = newState
        lastMutedState = null
        updateContentDescription()
        updateAnimator()
        invalidate()
    }

    fun getState(): OrbState = orbState

    private fun isMotionReduced(): Boolean =
        AccessibilityHelpers.isReducedMotionEnabled(context, reducedMotionOverride)

    private fun refreshThemePaints() {
        haloPaint.color = ContextCompat.getColor(context, R.color.token_orb_halo)
        rimPaint.color = ContextCompat.getColor(context, R.color.token_orb_rim)
        val glyphColor = ContextCompat.getColor(context, R.color.token_on_primary)
        glyphFillPaint.color = glyphColor
        glyphStrokePaint.color = glyphColor
    }

    private fun updateContentDescription() {
        val labelRes = when (orbState) {
            OrbState.IDLE -> R.string.live_state_idle
            OrbState.LISTENING -> R.string.live_state_listening
            OrbState.UNDERSTANDING -> R.string.live_state_understanding
            OrbState.SPEAKING -> R.string.live_state_speaking
            OrbState.WAITING_FOR_USER -> R.string.live_state_waiting
            OrbState.RECONNECTING -> R.string.live_state_reconnecting
            OrbState.PRIVACY_MODE -> R.string.live_state_privacy
            OrbState.COMPLETED -> R.string.live_state_completed
        }
        contentDescription = context.getString(labelRes)
    }

    private fun updateAnimator() {
        animator?.cancel()
        animator = null
        phase = 0f

        if (!isAttachedToWindow || isMotionReduced()) {
            return
        }

        val config: Pair<Long, Boolean>? = when (orbState) {
            OrbState.IDLE -> 3200L to true
            OrbState.LISTENING -> 1700L to true
            OrbState.UNDERSTANDING -> 1500L to false
            OrbState.SPEAKING -> 1300L to false
            OrbState.WAITING_FOR_USER -> 2600L to true
            OrbState.RECONNECTING -> 1600L to false
            OrbState.PRIVACY_MODE, OrbState.COMPLETED -> null
        }

        if (config != null) {
            val (durationMs, reverse) = config
            animator = ValueAnimator.ofFloat(0f, 1f).apply {
                duration = durationMs
                repeatCount = ValueAnimator.INFINITE
                repeatMode = if (reverse) ValueAnimator.REVERSE else ValueAnimator.RESTART
                interpolator = if (reverse) AccelerateDecelerateInterpolator() else LinearInterpolator()
                addUpdateListener {
                    phase = it.animatedValue as Float
                    invalidate()
                }
                start()
            }
        }
    }

    override fun onAttachedToWindow() {
        super.onAttachedToWindow()
        refreshThemePaints()
        updateAnimator()
    }

    override fun onDetachedFromWindow() {
        animator?.cancel()
        animator = null
        super.onDetachedFromWindow()
    }

    override fun onDraw(canvas: Canvas) {
        super.onDraw(canvas)
        val cx = width / 2f
        val cy = height / 2f
        val outerR = min(width, height) / 2f - dpF(4f)
        if (outerR <= dpF(8f)) return

        val motionOn = !isMotionReduced()
        val coreR = when (orbState) {
            OrbState.IDLE -> outerR * (0.64f + if (motionOn) 0.025f * phase else 0f)
            OrbState.LISTENING -> outerR * (0.66f + if (motionOn) 0.055f * phase else 0f)
            OrbState.SPEAKING -> outerR * (0.65f + if (motionOn) 0.03f * sin(phase * Math.PI * 2).toFloat() else 0f)
            else -> outerR * 0.64f
        }

        val primaryColor = ContextCompat.getColor(context, R.color.token_primary)
        val amberColor = ContextCompat.getColor(context, R.color.token_highlight_amber)
        val successColor = ContextCompat.getColor(context, R.color.token_success)

        // Outer calm halo / real-state rings
        when (orbState) {
            OrbState.IDLE -> {
                haloPaint.color = primaryColor
                haloPaint.alpha = (28 + if (motionOn) (18 * phase).roundToInt() else 10)
                canvas.drawCircle(cx, cy, coreR + (outerR - coreR) * 0.68f, haloPaint)
            }
            OrbState.LISTENING -> {
                haloPaint.color = primaryColor
                haloPaint.alpha = (34 + if (motionOn) (30 * phase).roundToInt() else 16)
                canvas.drawCircle(cx, cy, outerR * (0.86f + if (motionOn) 0.10f * phase else 0f), haloPaint)

                ringPaint.color = primaryColor
                ringPaint.strokeWidth = dpF(2.5f)
                ringPaint.alpha = (110 + if (motionOn) (110 * phase).roundToInt() else 60)
                val r = coreR + (outerR - coreR) * (0.35f + if (motionOn) 0.55f * phase else 0.25f)
                canvas.drawCircle(cx, cy, r, ringPaint)
            }
            OrbState.UNDERSTANDING -> {
                haloPaint.color = primaryColor
                haloPaint.alpha = 30
                canvas.drawCircle(cx, cy, outerR * 0.90f, haloPaint)

                ringPaint.color = primaryColor
                ringPaint.strokeWidth = dpF(3.5f)
                ringPaint.alpha = 220
                val arcR = outerR * 0.84f
                ovalRect.set(cx - arcR, cy - arcR, cx + arcR, cy + arcR)
                val startDeg = if (motionOn) phase * 360f else -45f
                canvas.drawArc(ovalRect, startDeg, 105f, false, ringPaint)
            }
            OrbState.SPEAKING -> {
                ringPaint.color = primaryColor
                ringPaint.strokeWidth = dpF(2.5f)
                if (motionOn) {
                    val r1 = coreR + (outerR - coreR) * phase
                    ringPaint.alpha = ((1f - phase) * 200).roundToInt().coerceIn(0, 255)
                    canvas.drawCircle(cx, cy, r1, ringPaint)
                    val p2 = (phase + 0.5f) % 1f
                    val r2 = coreR + (outerR - coreR) * p2
                    ringPaint.alpha = ((1f - p2) * 180).roundToInt().coerceIn(0, 255)
                    canvas.drawCircle(cx, cy, r2, ringPaint)
                } else {
                    ringPaint.alpha = 150
                    canvas.drawCircle(cx, cy, outerR * 0.82f, ringPaint)
                    ringPaint.alpha = 90
                    canvas.drawCircle(cx, cy, outerR * 0.94f, ringPaint)
                }
            }
            OrbState.WAITING_FOR_USER -> {
                haloPaint.color = amberColor
                haloPaint.alpha = (30 + if (motionOn) (20 * phase).roundToInt() else 14)
                canvas.drawCircle(cx, cy, outerR * 0.88f, haloPaint)
                ringPaint.color = amberColor
                ringPaint.strokeWidth = dpF(2.5f)
                ringPaint.alpha = (130 + if (motionOn) (70 * phase).roundToInt() else 40)
                canvas.drawCircle(cx, cy, outerR * 0.78f, ringPaint)
            }
            OrbState.RECONNECTING -> {
                haloPaint.color = amberColor
                haloPaint.alpha = 32
                canvas.drawCircle(cx, cy, outerR * 0.88f, haloPaint)
                ringPaint.color = amberColor
                ringPaint.strokeWidth = dpF(3f)
                ringPaint.alpha = 225
                val arcR = outerR * 0.84f
                ovalRect.set(cx - arcR, cy - arcR, cx + arcR, cy + arcR)
                val startDeg = if (motionOn) phase * 360f else 180f
                canvas.drawArc(ovalRect, startDeg, 80f, false, ringPaint)
                canvas.drawArc(ovalRect, startDeg + 180f, 80f, false, ringPaint)
            }
            OrbState.PRIVACY_MODE -> {
                haloPaint.color = primaryColor
                haloPaint.alpha = 30
                canvas.drawCircle(cx, cy, outerR * 0.88f, haloPaint)
                ringPaint.color = primaryColor
                ringPaint.strokeWidth = dpF(2f)
                ringPaint.alpha = 140
                canvas.drawCircle(cx, cy, outerR * 0.82f, ringPaint)
            }
            OrbState.COMPLETED -> {
                haloPaint.color = successColor
                haloPaint.alpha = 34
                canvas.drawCircle(cx, cy, outerR * 0.88f, haloPaint)
            }
        }

        // Core gradient sphere
        val isMuted = orbState == OrbState.RECONNECTING
        val isPrivacy = orbState == OrbState.PRIVACY_MODE
        if (lastGradientRadius != coreR || lastMutedState != isMuted || lastPrivacyState != isPrivacy) {
            val startColor = when {
                isMuted -> ContextCompat.getColor(context, R.color.token_orb_muted_start)
                else -> ContextCompat.getColor(context, R.color.token_orb_core_start)
            }
            val endColor = when {
                isMuted -> ContextCompat.getColor(context, R.color.token_orb_muted_end)
                else -> ContextCompat.getColor(context, R.color.token_orb_core_end)
            }
            corePaint.shader = LinearGradient(
                cx - coreR,
                cy - coreR,
                cx + coreR,
                cy + coreR,
                startColor,
                endColor,
                Shader.TileMode.CLAMP,
            )
            lastGradientRadius = coreR
            lastMutedState = isMuted
            lastPrivacyState = isPrivacy
        }
        canvas.drawCircle(cx, cy, coreR, corePaint)
        canvas.drawCircle(cx, cy, coreR, rimPaint)

        // Clean geometric center glyph matching real state (zero emojis)
        val unit = coreR * 0.38f
        glyphStrokePaint.strokeWidth = (unit * 0.24f).coerceAtLeast(dpF(2.2f))
        when (orbState) {
            OrbState.PRIVACY_MODE -> drawShieldGlyph(canvas, cx, cy, unit)
            OrbState.COMPLETED -> drawCheckGlyph(canvas, cx, cy, unit)
            OrbState.SPEAKING -> drawSoundWavesGlyph(canvas, cx, cy, unit, motionOn)
            OrbState.RECONNECTING -> drawReconnectDotsGlyph(canvas, cx, cy, unit, motionOn)
            OrbState.WAITING_FOR_USER -> drawPauseGlyph(canvas, cx, cy, unit)
            else -> drawMicrophoneGlyph(canvas, cx, cy, unit)
        }
    }

    private fun drawMicrophoneGlyph(canvas: Canvas, cx: Float, cy: Float, unit: Float) {
        val capW = unit * 0.62f
        val capH = unit * 1.15f
        ovalRect.set(cx - capW / 2f, cy - unit * 0.85f, cx + capW / 2f, cy - unit * 0.85f + capH)
        canvas.drawRoundRect(ovalRect, capW / 2f, capW / 2f, glyphFillPaint)

        val cradleR = unit * 0.62f
        ovalRect.set(cx - cradleR, cy - unit * 0.42f, cx + cradleR, cy + unit * 0.52f)
        canvas.drawArc(ovalRect, 12f, 156f, false, glyphStrokePaint)
        canvas.drawLine(cx, cy + unit * 0.52f, cx, cy + unit * 0.90f, glyphStrokePaint)
        canvas.drawLine(cx - unit * 0.42f, cy + unit * 0.90f, cx + unit * 0.42f, cy + unit * 0.90f, glyphStrokePaint)
    }

    private fun drawShieldGlyph(canvas: Canvas, cx: Float, cy: Float, unit: Float) {
        shieldPath.reset()
        shieldPath.moveTo(cx, cy - unit * 0.95f)
        shieldPath.lineTo(cx + unit * 0.78f, cy - unit * 0.60f)
        shieldPath.lineTo(cx + unit * 0.72f, cy + unit * 0.08f)
        shieldPath.cubicTo(
            cx + unit * 0.62f, cy + unit * 0.56f,
            cx + unit * 0.30f, cy + unit * 0.84f,
            cx, cy + unit * 0.98f,
        )
        shieldPath.cubicTo(
            cx - unit * 0.30f, cy + unit * 0.84f,
            cx - unit * 0.62f, cy + unit * 0.56f,
            cx - unit * 0.72f, cy + unit * 0.08f,
        )
        shieldPath.lineTo(cx - unit * 0.78f, cy - unit * 0.60f)
        shieldPath.close()
        canvas.drawPath(shieldPath, glyphStrokePaint)

        checkPath.reset()
        checkPath.moveTo(cx - unit * 0.32f, cy + unit * 0.02f)
        checkPath.lineTo(cx - unit * 0.06f, cy + unit * 0.28f)
        checkPath.lineTo(cx + unit * 0.36f, cy - unit * 0.18f)
        canvas.drawPath(checkPath, glyphStrokePaint)
    }

    private fun drawCheckGlyph(canvas: Canvas, cx: Float, cy: Float, unit: Float) {
        checkPath.reset()
        checkPath.moveTo(cx - unit * 0.62f, cy + unit * 0.05f)
        checkPath.lineTo(cx - unit * 0.16f, cy + unit * 0.52f)
        checkPath.lineTo(cx + unit * 0.68f, cy - unit * 0.42f)
        canvas.drawPath(checkPath, glyphStrokePaint)
    }

    private fun drawSoundWavesGlyph(canvas: Canvas, cx: Float, cy: Float, unit: Float, motionOn: Boolean) {
        val offsets = floatArrayOf(-0.68f, -0.34f, 0f, 0.34f, 0.68f)
        val baseHeights = floatArrayOf(0.32f, 0.68f, 0.95f, 0.62f, 0.30f)
        offsets.forEachIndexed { idx, xOff ->
            val wave = if (motionOn) {
                0.72f + 0.28f * sin((phase * Math.PI * 2) + idx * 0.95).toFloat()
            } else {
                1.0f
            }
            val halfH = unit * baseHeights[idx] * wave * 0.85f
            val x = cx + unit * xOff
            canvas.drawLine(x, cy - halfH, x, cy + halfH, glyphStrokePaint)
        }
    }

    private fun drawReconnectDotsGlyph(canvas: Canvas, cx: Float, cy: Float, unit: Float, motionOn: Boolean) {
        val dotR = (unit * 0.19f).coerceAtLeast(dpF(2.5f))
        val spacing = unit * 0.60f
        for (i in -1..1) {
            val lift = if (motionOn) {
                val p = (phase + (i + 1) * 0.2f) % 1f
                -sin(p * Math.PI).toFloat() * unit * 0.22f
            } else 0f
            canvas.drawCircle(cx + i * spacing, cy + lift, dotR, glyphFillPaint)
        }
    }

    private fun drawPauseGlyph(canvas: Canvas, cx: Float, cy: Float, unit: Float) {
        val barW = unit * 0.32f
        val barH = unit * 1.15f
        val gap = unit * 0.20f
        ovalRect.set(cx - gap - barW, cy - barH / 2f, cx - gap, cy + barH / 2f)
        canvas.drawRoundRect(ovalRect, barW / 2f, barW / 2f, glyphFillPaint)
        ovalRect.set(cx + gap, cy - barH / 2f, cx + gap + barW, cy + barH / 2f)
        canvas.drawRoundRect(ovalRect, barW / 2f, barW / 2f, glyphFillPaint)
    }

    private fun dpF(value: Float): Float = TypedValue.applyDimension(
        TypedValue.COMPLEX_UNIT_DIP,
        value,
        resources.displayMetrics,
    )
}
