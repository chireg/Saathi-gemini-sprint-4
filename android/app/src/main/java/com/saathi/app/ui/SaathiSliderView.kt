package com.saathi.app.ui

import android.animation.ValueAnimator
import android.content.Context
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.RectF
import android.os.Bundle
import android.util.AttributeSet
import android.util.TypedValue
import android.view.HapticFeedbackConstants
import android.view.KeyEvent
import android.view.MotionEvent
import android.view.View
import android.view.animation.DecelerateInterpolator
import androidx.core.content.ContextCompat
import androidx.core.view.AccessibilityDelegateCompat
import androidx.core.view.ViewCompat
import androidx.core.view.accessibility.AccessibilityNodeInfoCompat
import androidx.core.view.accessibility.AccessibilityNodeInfoCompat.AccessibilityActionCompat
import androidx.core.view.accessibility.AccessibilityNodeInfoCompat.RangeInfoCompat
import com.saathi.app.R
import java.util.Locale
import kotlin.math.abs
import kotlin.math.round

/**
 * Tactile, accessible slider designed for Saathi settings (e.g., speech pace).
 *
 * Features:
 * - Refined track with filled primary progress bar and configurable preset detent ticks
 * - Balanced thumb with press/focus halo and optional floating value pill
 * - ScrollView-safe horizontal touch dragging (`requestDisallowInterceptTouchEvent`)
 * - Full TalkBack support (RangeInfo, scroll forward/backward, set progress, stateDescription)
 * - Keyboard focus & DPAD_LEFT/RIGHT stepping
 * - Reduced-motion support for halo/pill transitions
 */
class SaathiSliderView @JvmOverloads constructor(
    context: Context,
    attrs: AttributeSet? = null,
    defStyleAttr: Int = 0,
) : View(context, attrs, defStyleAttr) {

    /** Pure JVM-testable slider mathematics. */
    object Math {
        fun clamp(value: Float, min: Float, max: Float): Float {
            if (min.isNaN() || max.isNaN()) return 0f
            if (max <= min) return min
            if (value.isNaN()) return min
            return when {
                value < min -> min
                value > max -> max
                else -> value
            }
        }

        fun snap(value: Float, min: Float, max: Float, step: Float): Float {
            val clamped = clamp(value, min, max)
            if (max <= min || step <= 0f || step.isNaN() || step.isInfinite()) {
                return clamped
            }
            val steps = round((clamped.toDouble() - min.toDouble()) / step.toDouble())
            val snapped = (min.toDouble() + steps * step.toDouble()).toFloat()
            return clamp(snapped, min, max)
        }

        fun valueToFraction(value: Float, min: Float, max: Float): Float {
            if (min.isNaN() || max.isNaN() || max <= min) return 0f
            val clamped = clamp(value, min, max)
            return ((clamped.toDouble() - min.toDouble()) / (max.toDouble() - min.toDouble()))
                .toFloat()
                .coerceIn(0f, 1f)
        }

        fun fractionToValue(fraction: Float, min: Float, max: Float, step: Float): Float {
            if (min.isNaN() || max.isNaN() || max <= min) return if (min.isNaN()) 0f else min
            val safeFraction = if (fraction.isNaN()) 0f else fraction.coerceIn(0f, 1f)
            val raw = (min.toDouble() + safeFraction.toDouble() * (max.toDouble() - min.toDouble())).toFloat()
            return snap(raw, min, max, step)
        }

        fun stepValue(current: Float, direction: Int, min: Float, max: Float, step: Float): Float {
            if (min.isNaN() || max.isNaN() || max <= min) return if (min.isNaN()) 0f else min
            val effectiveStep = if (step > 0f && !step.isNaN() && !step.isInfinite()) {
                step
            } else {
                (max - min) / 20f
            }
            val dir = when {
                direction > 0 -> 1
                direction < 0 -> -1
                else -> 0
            }
            val base = snap(current, min, max, step)
            if (dir == 0) return base
            val candidate = (base.toDouble() + dir * effectiveStep.toDouble()).toFloat()
            return snap(candidate, min, max, step)
        }
    }

    var onValueChange: ((Float) -> Unit)? = null
    var onValueChangeFinished: ((Float) -> Unit)? = null

    var minValue: Float = 0.6f
        private set
    var maxValue: Float = 1.5f
        private set
    var stepSize: Float = 0.05f
        private set
    var value: Float = 1.0f
        private set

    private var presetValues: FloatArray = floatArrayOf(0.75f, 1.0f, 1.3f)
    private var valueFormatter: (Float) -> String = { v ->
        String.format(Locale.US, "%.2f×", v)
    }
    private var reducedMotion: Boolean = false
    private var showValuePill: Boolean = true

    private var isDragging: Boolean = false
    private var lastHapticPresetIndex: Int = -1
    private var focusOrDragProgress: Float = 0f
    private var indicatorAnimator: ValueAnimator? = null

    // Metrics
    private val density = resources.displayMetrics.density
    private val trackHeight = resources.getDimension(R.dimen.slider_track_height)
    private val thumbRadius = resources.getDimension(R.dimen.slider_thumb_diameter) / 2f
    private val haloRadius = resources.getDimension(R.dimen.slider_halo_diameter) / 2f
    private val tickRadius = resources.getDimension(R.dimen.slider_tick_radius)
    private val touchHeight = resources.getDimension(R.dimen.slider_touch_height)
    private val pillBottomGap = 8f * density
    private val pillPadH = 9f * density

    private fun computePillHeight(): Float {
        val fm = pillTextPaint.fontMetrics
        return (fm.descent - fm.ascent + 10f * density).coerceAtLeast(24f * density)
    }
    private val focusStrokeWidth = resources.getDimension(R.dimen.stroke_focus)
    private val hairlineStroke = resources.getDimension(R.dimen.stroke_hairline)
    private val thumbStrokeWidth = 2.5f * density
    private val shadowOffsetY = 1.5f * density

    // Colors
    private val colorPrimary = ContextCompat.getColor(context, R.color.token_primary)
    private val colorOnPrimaryContainer = ContextCompat.getColor(context, R.color.token_on_primary_container)
    private val colorPrimaryContainer = ContextCompat.getColor(context, R.color.token_primary_container)
    private val colorSurface = ContextCompat.getColor(context, R.color.token_surface)
    private val colorSurfaceHover = ContextCompat.getColor(context, R.color.token_surface_hover)
    private val colorSurfaceActive = ContextCompat.getColor(context, R.color.token_surface_active)
    private val colorDisabledBg = ContextCompat.getColor(context, R.color.token_disabled_bg)
    private val colorDisabledInk = ContextCompat.getColor(context, R.color.token_disabled_ink)
    private val colorFocusRing = ContextCompat.getColor(context, R.color.token_focus_ring)
    private val colorTrack = ContextCompat.getColor(context, R.color.token_slider_track)
    private val colorTick = ContextCompat.getColor(context, R.color.token_slider_tick)
    private val colorSheetOutline = ContextCompat.getColor(context, R.color.token_sheet_outline)
    private val colorShadow = Color.argb(38, 0, 0, 0)

    // Paints & reusable geometry
    private val trackPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.FILL }
    private val activeTrackPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.FILL }
    private val tickPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.FILL }
    private val haloPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.FILL }
    private val focusRingPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        strokeWidth = focusStrokeWidth
        color = colorFocusRing
    }
    private val shadowPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.FILL
        color = colorShadow
    }
    private val thumbFillPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.FILL }
    private val thumbStrokePaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        strokeWidth = thumbStrokeWidth
    }
    private val pillBgPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.FILL
        color = colorPrimaryContainer
    }
    private val pillStrokePaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        strokeWidth = hairlineStroke
        color = colorSheetOutline
    }
    private val pillTextPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = colorOnPrimaryContainer
        textSize = TypedValue.applyDimension(
            TypedValue.COMPLEX_UNIT_SP,
            12.5f,
            resources.displayMetrics,
        )
        isFakeBoldText = true
        textAlign = Paint.Align.CENTER
    }
    private val trackRect = RectF()
    private val pillRect = RectF()

    init {
        isFocusable = true
        isFocusableInTouchMode = false
        isClickable = true
        importantForAccessibility = IMPORTANT_FOR_ACCESSIBILITY_YES
        updateStateDescription()
        installAccessibilityDelegate()
    }

    fun setRange(min: Float, max: Float, step: Float = 0.05f) {
        val safeMin = if (min.isNaN()) 0f else min
        val safeMax = if (max.isNaN() || max < safeMin) safeMin else max
        minValue = safeMin
        maxValue = safeMax
        stepSize = if (step > 0f && !step.isNaN()) step else 0f
        value = Math.snap(value, minValue, maxValue, stepSize)
        updateStateDescription()
        invalidate()
    }

    fun setValue(newValue: Float, notify: Boolean = false) {
        val snapped = Math.snap(newValue, minValue, maxValue, stepSize)
        val changed = abs(snapped - value) > 1e-5f
        value = snapped
        updateStateDescription()
        invalidate()
        if (notify && changed) {
            onValueChange?.invoke(value)
        }
    }

    fun setPresets(presets: FloatArray) {
        presetValues = presets.copyOf()
        invalidate()
    }

    fun setValueFormatter(formatter: (Float) -> String) {
        valueFormatter = formatter
        updateStateDescription()
        invalidate()
    }

    fun setReducedMotion(enabled: Boolean) {
        reducedMotion = enabled
        if (enabled) {
            indicatorAnimator?.cancel()
            focusOrDragProgress = if (isDragging || isFocused) 1f else 0f
            invalidate()
        }
    }

    fun setShowValuePill(show: Boolean) {
        if (showValuePill != show) {
            showValuePill = show
            requestLayout()
            invalidate()
        }
    }

    override fun setEnabled(enabled: Boolean) {
        super.setEnabled(enabled)
        isFocusable = enabled
        if (!enabled && isDragging) {
            isDragging = false
            parent?.requestDisallowInterceptTouchEvent(false)
            animateIndicator(false)
        }
        invalidate()
    }

    override fun onFocusChanged(gainFocus: Boolean, direction: Int, previouslyFocusedRect: android.graphics.Rect?) {
        super.onFocusChanged(gainFocus, direction, previouslyFocusedRect)
        animateIndicator(gainFocus || isDragging)
    }

    override fun onMeasure(widthMeasureSpec: Int, heightMeasureSpec: Int) {
        val desiredWidth = (240f * density).toInt() + paddingStart + paddingEnd
        val pillReserve = if (showValuePill) (computePillHeight() + pillBottomGap).toInt() else 0
        val desiredHeight = (touchHeight.toInt() + pillReserve + paddingTop + paddingBottom)
            .coerceAtLeast(touchHeight.toInt())
        val width = resolveSize(desiredWidth, widthMeasureSpec)
        val height = resolveSize(desiredHeight, heightMeasureSpec)
        setMeasuredDimension(width, height)
    }

    override fun onDraw(canvas: Canvas) {
        super.onDraw(canvas)

        val left = (paddingStart + haloRadius).coerceAtLeast(haloRadius)
        val right = (width - paddingEnd - haloRadius).coerceAtLeast(left + 1f)
        val trackWidth = right - left
        val trackCenterY = computeTrackCenterY()
        val halfTrack = trackHeight / 2f

        val isRtl = layoutDirection == LAYOUT_DIRECTION_RTL
        val fraction = Math.valueToFraction(value, minValue, maxValue)
        val visualFraction = if (isRtl) 1f - fraction else fraction
        val thumbX = left + trackWidth * visualFraction

        // Track background
        trackPaint.color = if (isEnabled) colorTrack else colorDisabledBg
        trackRect.set(left, trackCenterY - halfTrack, right, trackCenterY + halfTrack)
        canvas.drawRoundRect(trackRect, halfTrack, halfTrack, trackPaint)

        // Active filled progress bar
        activeTrackPaint.color = if (isEnabled) colorPrimary else colorDisabledInk
        if (isRtl) {
            trackRect.set(thumbX, trackCenterY - halfTrack, right, trackCenterY + halfTrack)
        } else {
            trackRect.set(left, trackCenterY - halfTrack, thumbX, trackCenterY + halfTrack)
        }
        if (trackRect.width() > 0f) {
            canvas.drawRoundRect(trackRect, halfTrack, halfTrack, activeTrackPaint)
        }

        // Preset detent tick marks
        if (maxValue > minValue) {
            for (preset in presetValues) {
                if (preset < minValue || preset > maxValue) continue
                val pf = Math.valueToFraction(preset, minValue, maxValue)
                val pVisual = if (isRtl) 1f - pf else pf
                val px = left + trackWidth * pVisual
                val isCovered = if (isRtl) px >= thumbX else px <= thumbX
                tickPaint.color = when {
                    !isEnabled -> colorSurface
                    isCovered -> colorSurface
                    else -> colorTick
                }
                canvas.drawCircle(px, trackCenterY, tickRadius, tickPaint)
            }
        }

        // Press / focus halo
        if (isEnabled && focusOrDragProgress > 0.01f) {
            val baseHalo = if (isDragging) colorSurfaceActive else colorSurfaceHover
            haloPaint.color = scaleAlpha(baseHalo, focusOrDragProgress)
            val currentHaloRadius = haloRadius * (0.65f + 0.35f * focusOrDragProgress)
            canvas.drawCircle(thumbX, trackCenterY, currentHaloRadius, haloPaint)

            if (isFocused) {
                focusRingPaint.alpha = (255f * focusOrDragProgress).toInt().coerceIn(0, 255)
                canvas.drawCircle(thumbX, trackCenterY, haloRadius - focusStrokeWidth / 2f, focusRingPaint)
            }
        }

        // Thumb shadow (hardware-safe concentric circle)
        if (isEnabled) {
            canvas.drawCircle(thumbX, trackCenterY + shadowOffsetY, thumbRadius + 0.5f * density, shadowPaint)
        }

        // Thumb body
        thumbFillPaint.color = if (isEnabled) colorSurface else colorDisabledBg
        thumbStrokePaint.color = if (isEnabled) colorPrimary else colorDisabledInk
        canvas.drawCircle(thumbX, trackCenterY, thumbRadius - thumbStrokeWidth / 2f, thumbFillPaint)
        canvas.drawCircle(thumbX, trackCenterY, thumbRadius - thumbStrokeWidth / 2f, thumbStrokePaint)

        // Floating value pill above thumb
        if (showValuePill && isEnabled && focusOrDragProgress > 0.01f) {
            drawValuePill(canvas, thumbX, trackCenterY, focusOrDragProgress)
        }
    }

    private fun computeTrackCenterY(): Float {
        val availTop = paddingTop.toFloat()
        val availBottom = (height - paddingBottom).toFloat()
        val availHeight = (availBottom - availTop).coerceAtLeast(touchHeight)
        val pillH = computePillHeight()
        return if (showValuePill && availHeight >= touchHeight + pillH * 0.8f) {
            availBottom - (touchHeight / 2f)
        } else {
            (availTop + availBottom) / 2f
        }
    }

    private fun drawValuePill(canvas: Canvas, anchorX: Float, trackCenterY: Float, alphaProgress: Float) {
        val label = valueFormatter(value)
        val textWidth = pillTextPaint.measureText(label)
        val pillH = computePillHeight()
        val pillWidth = (textWidth + pillPadH * 2f).coerceAtLeast(48f * density)
        val halfW = pillWidth / 2f
        val minCenter = paddingStart + halfW
        val maxCenter = (width - paddingEnd - halfW).coerceAtLeast(minCenter)
        val pillCenterX = anchorX.coerceIn(minCenter, maxCenter)

        val pillBottom = (trackCenterY - thumbRadius - pillBottomGap).coerceAtLeast(pillH + 1f * density)
        val pillTop = (pillBottom - pillH).coerceAtLeast(1f * density)
        val corner = pillH / 2f

        pillRect.set(pillCenterX - halfW, pillTop, pillCenterX + halfW, pillTop + pillH)

        val alphaInt = (255f * alphaProgress).toInt().coerceIn(0, 255)
        pillBgPaint.alpha = alphaInt
        pillStrokePaint.alpha = (Color.alpha(colorSheetOutline) * alphaProgress).toInt().coerceIn(0, 255)
        pillTextPaint.alpha = alphaInt

        canvas.drawRoundRect(pillRect, corner, corner, pillBgPaint)
        canvas.drawRoundRect(pillRect, corner, corner, pillStrokePaint)

        val fm = pillTextPaint.fontMetrics
        val baseline = pillRect.centerY() - (fm.ascent + fm.descent) / 2f
        canvas.drawText(label, pillCenterX, baseline, pillTextPaint)
    }

    override fun onTouchEvent(event: MotionEvent): Boolean {
        if (!isEnabled) return false

        when (event.actionMasked) {
            MotionEvent.ACTION_DOWN -> {
                parent?.requestDisallowInterceptTouchEvent(true)
                isDragging = true
                lastHapticPresetIndex = findNearestPresetIndex(value)
                animateIndicator(true)
                updateValueFromTouchX(event.x, allowHaptic = false)
                return true
            }
            MotionEvent.ACTION_MOVE -> {
                if (isDragging) {
                    parent?.requestDisallowInterceptTouchEvent(true)
                    updateValueFromTouchX(event.x, allowHaptic = true)
                    return true
                }
            }
            MotionEvent.ACTION_UP -> {
                if (isDragging) {
                    updateValueFromTouchX(event.x, allowHaptic = true)
                    isDragging = false
                    parent?.requestDisallowInterceptTouchEvent(false)
                    animateIndicator(isFocused)
                    performClick()
                    onValueChangeFinished?.invoke(value)
                    return true
                }
            }
            MotionEvent.ACTION_CANCEL -> {
                if (isDragging) {
                    isDragging = false
                    parent?.requestDisallowInterceptTouchEvent(false)
                    animateIndicator(isFocused)
                    onValueChangeFinished?.invoke(value)
                    return true
                }
            }
        }
        return super.onTouchEvent(event)
    }

    override fun performClick(): Boolean {
        return super.performClick()
    }

    override fun onKeyDown(keyCode: Int, event: KeyEvent?): Boolean {
        if (!isEnabled) return super.onKeyDown(keyCode, event)
        val isRtl = layoutDirection == LAYOUT_DIRECTION_RTL
        val direction = when (keyCode) {
            KeyEvent.KEYCODE_DPAD_RIGHT -> if (isRtl) -1 else 1
            KeyEvent.KEYCODE_DPAD_LEFT -> if (isRtl) 1 else -1
            KeyEvent.KEYCODE_PLUS, KeyEvent.KEYCODE_EQUALS -> 1
            KeyEvent.KEYCODE_MINUS -> -1
            else -> 0
        }
        if (direction != 0) {
            val next = Math.stepValue(value, direction, minValue, maxValue, stepSize)
            if (abs(next - value) > 1e-5f) {
                value = next
                updateStateDescription()
                invalidate()
                performHapticFeedback(HapticFeedbackConstants.CLOCK_TICK)
                onValueChange?.invoke(value)
                onValueChangeFinished?.invoke(value)
            }
            return true
        }
        return super.onKeyDown(keyCode, event)
    }

    private fun updateValueFromTouchX(touchX: Float, allowHaptic: Boolean) {
        val left = (paddingStart + haloRadius).coerceAtLeast(haloRadius)
        val right = (width - paddingEnd - haloRadius).coerceAtLeast(left + 1f)
        val rawFraction = ((touchX - left) / (right - left)).coerceIn(0f, 1f)
        val logicalFraction = if (layoutDirection == LAYOUT_DIRECTION_RTL) 1f - rawFraction else rawFraction
        val snapped = Math.fractionToValue(logicalFraction, minValue, maxValue, stepSize)
        if (abs(snapped - value) > 1e-5f) {
            value = snapped
            updateStateDescription()
            invalidate()
            if (allowHaptic) {
                val presetIdx = findNearestPresetIndex(value)
                if (presetIdx != -1 && presetIdx != lastHapticPresetIndex) {
                    performHapticFeedback(HapticFeedbackConstants.CLOCK_TICK)
                }
                lastHapticPresetIndex = presetIdx
            }
            onValueChange?.invoke(value)
        }
    }

    private fun findNearestPresetIndex(current: Float): Int {
        val threshold = (stepSize.takeIf { it > 0f } ?: ((maxValue - minValue) / 20f)) * 0.6f
        for (i in presetValues.indices) {
            if (abs(current - presetValues[i]) <= threshold) return i
        }
        return -1
    }

    private fun animateIndicator(active: Boolean) {
        val target = if (active) 1f else 0f
        indicatorAnimator?.cancel()
        if (reducedMotion || !isAttachedToWindow) {
            focusOrDragProgress = target
            invalidate()
            return
        }
        indicatorAnimator = ValueAnimator.ofFloat(focusOrDragProgress, target).apply {
            duration = if (active) 130L else 180L
            interpolator = DecelerateInterpolator()
            addUpdateListener { anim ->
                focusOrDragProgress = anim.animatedValue as Float
                invalidate()
            }
            start()
        }
    }

    private fun scaleAlpha(color: Int, progress: Float): Int {
        val alpha = (Color.alpha(color) * progress).toInt().coerceIn(0, 255)
        return Color.argb(alpha, Color.red(color), Color.green(color), Color.blue(color))
    }

    private fun updateStateDescription() {
        ViewCompat.setStateDescription(this, valueFormatter(value))
    }

    private fun installAccessibilityDelegate() {
        ViewCompat.setAccessibilityDelegate(this, object : AccessibilityDelegateCompat() {
            override fun onInitializeAccessibilityNodeInfo(
                host: View,
                info: AccessibilityNodeInfoCompat,
            ) {
                super.onInitializeAccessibilityNodeInfo(host, info)
                info.className = "android.widget.SeekBar"
                info.isEnabled = isEnabled
                info.rangeInfo = RangeInfoCompat.obtain(
                    RangeInfoCompat.RANGE_TYPE_FLOAT,
                    minValue,
                    maxValue,
                    value,
                )
                if (isEnabled) {
                    if (value < maxValue - 1e-5f) {
                        info.addAction(AccessibilityActionCompat.ACTION_SCROLL_FORWARD)
                    }
                    if (value > minValue + 1e-5f) {
                        info.addAction(AccessibilityActionCompat.ACTION_SCROLL_BACKWARD)
                    }
                    info.addAction(AccessibilityActionCompat.ACTION_SET_PROGRESS)
                }
            }

            override fun performAccessibilityAction(
                host: View,
                action: Int,
                args: Bundle?,
            ): Boolean {
                if (!isEnabled) return false
                when (action) {
                    AccessibilityNodeInfoCompat.ACTION_SCROLL_FORWARD -> {
                        val next = Math.stepValue(value, 1, minValue, maxValue, stepSize)
                        return applyAccessibilityValue(next)
                    }
                    AccessibilityNodeInfoCompat.ACTION_SCROLL_BACKWARD -> {
                        val next = Math.stepValue(value, -1, minValue, maxValue, stepSize)
                        return applyAccessibilityValue(next)
                    }
                    android.R.id.accessibilityActionSetProgress -> {
                        val requested = args?.getFloat(
                            AccessibilityNodeInfoCompat.ACTION_ARGUMENT_PROGRESS_VALUE,
                            value,
                        ) ?: return false
                        val next = Math.snap(requested, minValue, maxValue, stepSize)
                        return applyAccessibilityValue(next)
                    }
                }
                return super.performAccessibilityAction(host, action, args)
            }
        })
    }

    private fun applyAccessibilityValue(next: Float): Boolean {
        if (abs(next - value) <= 1e-5f) return false
        value = next
        updateStateDescription()
        invalidate()
        onValueChange?.invoke(value)
        onValueChangeFinished?.invoke(value)
        return true
    }

    override fun onDetachedFromWindow() {
        indicatorAnimator?.cancel()
        indicatorAnimator = null
        super.onDetachedFromWindow()
    }
}
