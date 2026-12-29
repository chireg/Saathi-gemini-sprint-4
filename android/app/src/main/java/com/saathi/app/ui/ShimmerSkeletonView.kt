package com.saathi.app.ui

import android.animation.ValueAnimator
import android.content.Context
import android.content.res.Configuration
import android.graphics.Canvas
import android.graphics.LinearGradient
import android.graphics.Matrix
import android.graphics.Paint
import android.graphics.RectF
import android.graphics.Shader
import android.util.AttributeSet
import android.util.TypedValue
import android.view.View
import android.view.animation.LinearInterpolator
import androidx.core.content.ContextCompat
import com.saathi.app.R
import kotlin.math.min

/**
 * Liquid-glass shimmer skeleton placeholder view.
 *
 * Supports rounded-rectangle, pill (large corner radius), and circular placeholders using a
 * preallocated [LinearGradient] swept horizontally via [Matrix] translation — zero per-frame
 * allocations. Renders a calm static muted fill when reduced motion is enabled.
 */
class ShimmerSkeletonView @JvmOverloads constructor(
    context: Context,
    attrs: AttributeSet? = null,
    defStyleAttr: Int = 0,
) : View(context, attrs, defStyleAttr) {

    private var cornerRadiusPx: Float = dpF(12f)
    private var isCircle: Boolean = false
    private var reducedMotionOverride: Boolean = false

    private var shimmerBaseColor: Int = 0
    private var shimmerHiColor: Int = 0

    private var shimmerFraction: Float = 0f
    private var animator: ValueAnimator? = null

    private val basePaint = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.FILL }
    private val shimmerPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.FILL }
    private val rimPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        strokeWidth = dpF(0.8f)
    }
    private val boundsRect = RectF()
    private val shimmerMatrix = Matrix()
    private var shimmerShader: LinearGradient? = null
    private var sweepSpan: Float = 0f

    init {
        refreshTheme()
        importantForAccessibility = IMPORTANT_FOR_ACCESSIBILITY_NO
    }

    /** Sets the corner radius in dp for rounded-rect or pill placeholders. */
    fun setCornerRadiusDp(radiusDp: Float) {
        val nextPx = dpF(radiusDp.coerceAtLeast(0f))
        if (cornerRadiusPx == nextPx) return
        cornerRadiusPx = nextPx
        invalidate()
    }

    /** Switches between circular placeholder mode and rounded-rectangle/pill mode. */
    fun setCircle(circle: Boolean) {
        if (isCircle == circle) return
        isCircle = circle
        invalidate()
    }

    /** Overrides motion reduction (combined with system ANIMATOR_DURATION_SCALE). */
    fun setReducedMotion(enabled: Boolean) {
        if (reducedMotionOverride == enabled) return
        reducedMotionOverride = enabled
        updateAnimator()
        invalidate()
    }

    /** Reloads theme shimmer tokens and rebuilds the preallocated gradient shader. */
    fun refreshTheme() {
        shimmerBaseColor = ContextCompat.getColor(context, R.color.token_shimmer_base)
        shimmerHiColor = ContextCompat.getColor(context, R.color.token_shimmer_hi)
        basePaint.color = shimmerBaseColor
        rimPaint.color = withAlpha(shimmerHiColor, 90)
        rebuildShader()
        invalidate()
    }

    private fun isMotionReduced(): Boolean =
        AccessibilityHelpers.isReducedMotionEnabled(context, reducedMotionOverride)

    private fun shouldAnimate(): Boolean =
        isAttachedToWindow && visibility == VISIBLE && !isMotionReduced()

    private fun updateAnimator() {
        if (!shouldAnimate()) {
            cancelAnimator()
            shimmerFraction = 0f
            return
        }
        if (animator?.isRunning == true) return

        cancelAnimator()
        animator = ValueAnimator.ofFloat(0f, 1f).apply {
            duration = SHIMMER_DURATION_MS
            repeatCount = ValueAnimator.INFINITE
            repeatMode = ValueAnimator.RESTART
            interpolator = LinearInterpolator()
            addUpdateListener { va ->
                shimmerFraction = va.animatedValue as Float
                invalidate()
            }
            start()
        }
    }

    private fun cancelAnimator() {
        animator?.cancel()
        animator = null
    }

    private fun rebuildShader() {
        val w = width.toFloat()
        val h = height.toFloat()
        if (w <= 0f || h <= 0f) {
            shimmerShader = null
            shimmerPaint.shader = null
            return
        }

        // Gentle diagonal tilt for a smooth glass-like sheen pass
        val bandWidth = (w * 0.85f).coerceAtLeast(dpF(96f))
        sweepSpan = w + bandWidth
        val tiltY = h * 0.22f
        val shader = LinearGradient(
            -bandWidth,
            0f,
            0f,
            tiltY,
            intArrayOf(
                shimmerBaseColor,
                shimmerHiColor,
                shimmerBaseColor,
            ),
            floatArrayOf(0f, 0.5f, 1f),
            Shader.TileMode.CLAMP,
        )
        shimmerShader = shader
        shimmerPaint.shader = shader
    }

    override fun onSizeChanged(w: Int, h: Int, oldw: Int, oldh: Int) {
        super.onSizeChanged(w, h, oldw, oldh)
        val inset = rimPaint.strokeWidth * 0.5f
        boundsRect.set(inset, inset, w - inset, h - inset)
        rebuildShader()
    }

    override fun onConfigurationChanged(newConfig: Configuration?) {
        super.onConfigurationChanged(newConfig)
        refreshTheme()
    }

    override fun onVisibilityChanged(changedView: View, visibility: Int) {
        super.onVisibilityChanged(changedView, visibility)
        updateAnimator()
    }

    override fun onAttachedToWindow() {
        super.onAttachedToWindow()
        refreshTheme()
        updateAnimator()
    }

    override fun onDetachedFromWindow() {
        cancelAnimator()
        super.onDetachedFromWindow()
    }

    override fun onDraw(canvas: Canvas) {
        super.onDraw(canvas)
        val w = width.toFloat()
        val h = height.toFloat()
        if (w <= 0f || h <= 0f) return

        val motionOn = !isMotionReduced()
        val fillPaint = if (motionOn && shimmerShader != null) {
            shimmerMatrix.setTranslate(shimmerFraction * sweepSpan, 0f)
            shimmerShader?.setLocalMatrix(shimmerMatrix)
            shimmerPaint
        } else {
            basePaint
        }

        if (isCircle) {
            val r = (min(w, h) - rimPaint.strokeWidth) * 0.5f
            if (r > 0f) {
                val cx = w * 0.5f
                val cy = h * 0.5f
                canvas.drawCircle(cx, cy, r, fillPaint)
                canvas.drawCircle(cx, cy, r, rimPaint)
            }
        } else {
            val maxR = min(boundsRect.width(), boundsRect.height()) * 0.5f
            val r = cornerRadiusPx.coerceAtMost(maxR)
            canvas.drawRoundRect(boundsRect, r, r, fillPaint)
            canvas.drawRoundRect(boundsRect, r, r, rimPaint)
        }
    }

    private fun dpF(value: Float): Float = TypedValue.applyDimension(
        TypedValue.COMPLEX_UNIT_DIP,
        value,
        resources.displayMetrics,
    )

    companion object {
        private const val SHIMMER_DURATION_MS = 1450L

        private fun withAlpha(color: Int, alpha: Int): Int {
            return (color and 0x00FFFFFF) or (alpha.coerceIn(0, 255) shl 24)
        }
    }
}
