package com.saathi.app.ui

import android.animation.ValueAnimator
import android.content.Context
import android.content.res.Configuration
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.DashPathEffect
import android.graphics.LinearGradient
import android.graphics.Matrix
import android.graphics.Paint
import android.graphics.Path
import android.graphics.RadialGradient
import android.graphics.RectF
import android.graphics.Shader
import android.graphics.SweepGradient
import android.util.AttributeSet
import android.util.TypedValue
import android.view.View
import android.view.animation.LinearInterpolator
import androidx.core.content.ContextCompat
import com.saathi.app.R
import kotlin.math.PI
import kotlin.math.cos
import kotlin.math.min
import kotlin.math.roundToInt
import kotlin.math.sin

/**
 * Luminous pearlescent circular liquid-glass orb for Saathi.
 *
 * Renders six layered optical effects at 60fps with zero per-frame allocations:
 * 1. State-reactive ambient caustic glow (teal/aqua, sunlit amber, slate-teal, or soft emerald).
 * 2. Concentric soft expanding ripple rings while LISTENING or SPEAKING.
 * 3. Outer gossamer glass halo ring + rotating conic SweepGradient specular refraction rim.
 * 4. Organic morphing frosted liquid-glass dome (48-point closed cubic spline) with pearlescent
 *    radial fill, soft inner rim shade, bounce light, and tilted top-left specular glint.
 * 5. Crisp high-contrast geometric center glyph using token_ink_primary.
 * 6. Loading skeleton mode: softly pulsing dashed translucent glass ring + rotating sheen sweep.
 *
 * Adapts automatically to Light (Daylight Mist) and Dark (Nocturnal Mist) tokens and respects
 * system/app reduced-motion preferences.
 */
class LiquidGlassOrbView @JvmOverloads constructor(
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

    // Public state & configuration
    private var orbState: OrbState = OrbState.IDLE
    private var reducedMotionOverride: Boolean = false
    private var isLoading: Boolean = false

    // Resolved theme colors (updated via refreshTheme)
    private var colorPrimary: Int = 0
    private var colorOnPrimaryContainer: Int = 0
    private var colorAmber: Int = 0
    private var colorOnAmberContainer: Int = 0
    private var colorSuccess: Int = 0
    private var colorOnSuccessContainer: Int = 0
    private var colorOnPrivacyContainer: Int = 0
    private var colorInkPrimary: Int = 0
    private var colorDomeCenter: Int = 0
    private var colorDomeEdge: Int = 0
    private var colorGlint: Int = 0
    private var colorRimHi: Int = 0
    private var colorRimLo: Int = 0
    private var colorShimmerBase: Int = 0
    private var colorShimmerHi: Int = 0
    private var colorAccent: Int = 0
    private var colorAccentSecondary: Int = 0

    // Cached geometry (updated in onSizeChanged)
    private var cx: Float = 0f
    private var cy: Float = 0f
    private var outerR: Float = 0f
    private var domeR: Float = 0f
    private var defaultSizePx: Int = 0
    private var shadersDirty: Boolean = true
    private var lastGradientKey: Int = 0

    // Animation state (single continuous ValueAnimator, zero wrap seams)
    private var animator: ValueAnimator? = null
    private var lastAnimRaw: Float = 0f
    private var wobblePhaseA: Float = 0f
    private var wobblePhaseB: Float = 0f
    private var breathPhase: Float = 0f
    private var rimAngleDeg: Float = 0f
    private var ripplePhase: Float = 0f
    private var wavePhase: Float = 0f
    private var sheenAngleDeg: Float = 0f
    private var domeSheenPhase: Float = 0f
    private var loadingPulsePhase: Float = 0f

    // Cached motion speeds (primitive fields, zero per-frame allocations)
    private var wobbleSpeed: Float = 0.55f
    private var rimSpeedDeg: Float = 24f
    private var rippleSpeed: Float = 0f
    private var breathSpeed: Float = 0.72f
    private var waveSpeed: Float = 0f

    // Preallocated paints (zero allocations in onDraw)
    private val ambientGlowPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.FILL }
    private val causticPoolPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.FILL }
    private val ripplePaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        strokeCap = Paint.Cap.ROUND
    }
    private val haloRingPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.STROKE }
    private val refractionRimPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.STROKE }
    private val domeFillPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.FILL }
    private val domeInnerShadePaint = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.FILL }
    private val domeGlintPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.FILL }
    private val bounceGlintPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.FILL }
    private val rimHairlinePaint = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.STROKE }
    private val loadingDashPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        strokeCap = Paint.Cap.ROUND
    }
    private val loadingSheenPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.FILL }
    private val domeSheenPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.FILL }
    private val orbitArcPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        strokeCap = Paint.Cap.ROUND
    }
    private val glyphFillPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.FILL }
    private val glyphStrokePaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        strokeCap = Paint.Cap.ROUND
        strokeJoin = Paint.Join.ROUND
    }

    // Preallocated shaders & matrices (rebuilt only on size/state/theme change)
    private var rimSweepShader: SweepGradient? = null
    private var sheenSweepShader: SweepGradient? = null
    private var domeSheenShader: LinearGradient? = null
    private val rimMatrix = Matrix()
    private val sheenMatrix = Matrix()
    private val domeSheenMatrix = Matrix()

    // Preallocated paths, rects & sample buffers (zero allocations in onDraw)
    private val domePath = Path()
    private val shieldPath = Path()
    private val checkPath = Path()
    private val ovalRect = RectF()
    private val domeX = FloatArray(DOME_POINTS)
    private val domeY = FloatArray(DOME_POINTS)
    private val dashIntervals = FloatArray(2)

    // Preallocated waveform geometry arrays
    private val waveOffsets = floatArrayOf(-0.68f, -0.34f, 0f, 0.34f, 0.68f)
    private val waveBaseHeights = floatArrayOf(0.30f, 0.66f, 0.94f, 0.62f, 0.28f)

    // Stroke dimensions cached once on init
    private val rimStrokePx: Float
    private val haloStrokePx: Float
    private val hairlineStrokePx: Float
    private val loadingDashStrokePx: Float
    private val orbitStrokePx: Float
    private val rippleStrokePx: Float
    private val minGlyphStrokePx: Float
    private val minDotRadiusPx: Float

    init {
        defaultSizePx = dpF(168f).roundToInt()
        rimStrokePx = dpF(1.6f)
        haloStrokePx = dpF(1.0f)
        hairlineStrokePx = dpF(0.9f)
        loadingDashStrokePx = dpF(2.0f)
        orbitStrokePx = dpF(2.6f)
        rippleStrokePx = dpF(1.8f)
        minGlyphStrokePx = dpF(2.1f)
        minDotRadiusPx = dpF(2.2f)

        refractionRimPaint.strokeWidth = rimStrokePx
        haloRingPaint.strokeWidth = haloStrokePx
        rimHairlinePaint.strokeWidth = hairlineStrokePx
        loadingDashPaint.strokeWidth = loadingDashStrokePx
        orbitArcPaint.strokeWidth = orbitStrokePx
        ripplePaint.strokeWidth = rippleStrokePx

        refreshTheme()
        updateContentDescription()
        isClickable = true
        isFocusable = true
    }

    /** Sets the live assistant state and transitions shaders/animation smoothly. */
    fun setState(newState: OrbState) {
        if (orbState == newState) return
        orbState = newState
        updateAccentColors()
        updateMotionProfile()
        shadersDirty = true
        updateContentDescription()
        updateAnimator()
        invalidate()
    }

    /** Returns the current [OrbState]. */
    fun getState(): OrbState = orbState

    /** Overrides motion reduction (combined with system ANIMATOR_DURATION_SCALE). */
    fun setReducedMotion(enabled: Boolean) {
        if (reducedMotionOverride == enabled) return
        reducedMotionOverride = enabled
        updateAnimator()
        invalidate()
    }

    /** Enables or disables the pulsing dashed glass-ring + sheen skeleton loading state. */
    fun setLoading(loading: Boolean) {
        if (isLoading == loading) return
        isLoading = loading
        updateMotionProfile()
        updateContentDescription()
        updateAnimator()
        invalidate()
    }

    /** Reloads all theme color tokens and invalidates precomputed shaders. */
    fun refreshTheme() {
        colorPrimary = ContextCompat.getColor(context, R.color.token_primary)
        colorOnPrimaryContainer = ContextCompat.getColor(context, R.color.token_on_primary_container)
        colorAmber = ContextCompat.getColor(context, R.color.token_highlight_amber)
        colorOnAmberContainer = ContextCompat.getColor(context, R.color.token_on_amber_container)
        colorSuccess = ContextCompat.getColor(context, R.color.token_success)
        colorOnSuccessContainer = ContextCompat.getColor(context, R.color.token_on_success_container)
        colorOnPrivacyContainer = ContextCompat.getColor(context, R.color.token_on_privacy_container)
        colorInkPrimary = ContextCompat.getColor(context, R.color.token_ink_primary)
        colorDomeCenter = ContextCompat.getColor(context, R.color.token_glass_dome_center)
        colorDomeEdge = ContextCompat.getColor(context, R.color.token_glass_dome_edge)
        colorGlint = ContextCompat.getColor(context, R.color.token_glass_glint)
        colorRimHi = ContextCompat.getColor(context, R.color.token_glass_rim_hi)
        colorRimLo = ContextCompat.getColor(context, R.color.token_glass_rim_lo)
        colorShimmerBase = ContextCompat.getColor(context, R.color.token_shimmer_base)
        colorShimmerHi = ContextCompat.getColor(context, R.color.token_shimmer_hi)

        glyphFillPaint.color = colorInkPrimary
        glyphStrokePaint.color = colorInkPrimary

        updateAccentColors()
        updateMotionProfile()
        shadersDirty = true
        if (width > 0 && height > 0) {
            rebuildShaders()
        }
        invalidate()
    }

    private fun updateAccentColors() {
        when (orbState) {
            OrbState.IDLE, OrbState.LISTENING -> {
                colorAccent = colorPrimary
                colorAccentSecondary = blendColors(colorPrimary, AQUA_HIGHLIGHT, 0.45f)
            }
            OrbState.UNDERSTANDING -> {
                colorAccent = blendColors(colorPrimary, COOL_SLATE_TEAL, 0.35f)
                colorAccentSecondary = blendColors(colorPrimary, AQUA_HIGHLIGHT, 0.25f)
            }
            OrbState.SPEAKING, OrbState.WAITING_FOR_USER, OrbState.RECONNECTING -> {
                colorAccent = colorAmber
                colorAccentSecondary = blendColors(colorAmber, WARM_SUNLIT_GOLD, 0.40f)
            }
            OrbState.PRIVACY_MODE -> {
                colorAccent = blendColors(colorPrimary, COOL_SLATE_TEAL, 0.58f)
                colorAccentSecondary = COOL_SLATE_TEAL
            }
            OrbState.COMPLETED -> {
                colorAccent = colorSuccess
                colorAccentSecondary = blendColors(colorSuccess, AQUA_HIGHLIGHT, 0.30f)
            }
        }
    }

    private fun isMotionReduced(): Boolean =
        AccessibilityHelpers.isReducedMotionEnabled(context, reducedMotionOverride)

    private fun updateContentDescription() {
        val labelRes = if (isLoading) {
            R.string.splash_initializing
        } else {
            when (orbState) {
                OrbState.IDLE -> R.string.live_state_idle
                OrbState.LISTENING -> R.string.live_state_listening
                OrbState.UNDERSTANDING -> R.string.live_state_understanding
                OrbState.SPEAKING -> R.string.live_state_speaking
                OrbState.WAITING_FOR_USER -> R.string.live_state_waiting
                OrbState.RECONNECTING -> R.string.live_state_reconnecting
                OrbState.PRIVACY_MODE -> R.string.live_state_privacy
                OrbState.COMPLETED -> R.string.live_state_completed
            }
        }
        contentDescription = context.getString(labelRes)
    }

    private fun shouldAnimate(): Boolean {
        if (!isAttachedToWindow || visibility != VISIBLE || isMotionReduced()) return false
        if (isLoading) return true
        return when (orbState) {
            OrbState.PRIVACY_MODE, OrbState.COMPLETED -> false
            else -> true
        }
    }

    private fun updateAnimator() {
        if (!shouldAnimate()) {
            cancelAnimator()
            if (isMotionReduced()) {
                resetMotionPhases()
            }
            return
        }
        if (animator?.isRunning == true) return

        cancelAnimator()
        lastAnimRaw = 0f
        animator = ValueAnimator.ofFloat(0f, 1f).apply {
            duration = BASE_LOOP_MS
            repeatCount = ValueAnimator.INFINITE
            repeatMode = ValueAnimator.RESTART
            interpolator = LinearInterpolator()
            addUpdateListener { va ->
                val raw = va.animatedValue as Float
                var delta = raw - lastAnimRaw
                if (delta < 0f) delta += 1f
                lastAnimRaw = raw
                advancePhases(delta)
                invalidate()
            }
            start()
        }
    }

    private fun cancelAnimator() {
        animator?.cancel()
        animator = null
    }

    private fun resetMotionPhases() {
        wobblePhaseA = 0f
        wobblePhaseB = 0f
        breathPhase = 0f
        rimAngleDeg = 0f
        ripplePhase = 0f
        wavePhase = 0f
        sheenAngleDeg = 0f
        domeSheenPhase = 0f
        loadingPulsePhase = 0f
    }

    private fun updateMotionProfile() {
        when {
            isLoading -> {
                wobbleSpeed = 0.65f
                rimSpeedDeg = 38f
                rippleSpeed = 0f
                breathSpeed = 1.05f
                waveSpeed = 0f
            }
            orbState == OrbState.IDLE -> {
                wobbleSpeed = 0.55f
                rimSpeedDeg = 24f
                rippleSpeed = 0f
                breathSpeed = 0.72f
                waveSpeed = 0f
            }
            orbState == OrbState.LISTENING -> {
                wobbleSpeed = 1.15f
                rimSpeedDeg = 52f
                rippleSpeed = 0.72f
                breathSpeed = 1.25f
                waveSpeed = 1.65f
            }
            orbState == OrbState.UNDERSTANDING -> {
                wobbleSpeed = 0.95f
                rimSpeedDeg = 82f
                rippleSpeed = 0f
                breathSpeed = 1.05f
                waveSpeed = 0f
            }
            orbState == OrbState.SPEAKING -> {
                wobbleSpeed = 1.30f
                rimSpeedDeg = 64f
                rippleSpeed = 0.92f
                breathSpeed = 1.50f
                waveSpeed = 2.25f
            }
            orbState == OrbState.WAITING_FOR_USER -> {
                wobbleSpeed = 0.45f
                rimSpeedDeg = 18f
                rippleSpeed = 0f
                breathSpeed = 0.65f
                waveSpeed = 0f
            }
            orbState == OrbState.RECONNECTING -> {
                wobbleSpeed = 0.70f
                rimSpeedDeg = 96f
                rippleSpeed = 0f
                breathSpeed = 0.95f
                waveSpeed = 0f
            }
            else -> {
                wobbleSpeed = 0f
                rimSpeedDeg = 0f
                rippleSpeed = 0f
                breathSpeed = 0f
                waveSpeed = 0f
            }
        }
    }

    private fun advancePhases(delta: Float) {
        wobblePhaseA = (wobblePhaseA + delta * TWO_PI_F * wobbleSpeed) % TWO_PI_F
        wobblePhaseB = (wobblePhaseB + delta * TWO_PI_F * wobbleSpeed * 1.3f) % TWO_PI_F
        breathPhase = (breathPhase + delta * TWO_PI_F * breathSpeed) % TWO_PI_F
        rimAngleDeg = (rimAngleDeg + delta * rimSpeedDeg) % 360f
        ripplePhase = (ripplePhase + delta * rippleSpeed) % 1f
        wavePhase = (wavePhase + delta * TWO_PI_F * waveSpeed) % TWO_PI_F
        sheenAngleDeg = (sheenAngleDeg + delta * 145f) % 360f
        domeSheenPhase = (domeSheenPhase + delta * (BASE_LOOP_MS.toFloat() / 6800f)) % 1f
        loadingPulsePhase = (loadingPulsePhase + delta * TWO_PI_F * 1.1f) % TWO_PI_F
    }

    override fun onMeasure(widthMeasureSpec: Int, heightMeasureSpec: Int) {
        val w = resolveSize(defaultSizePx, widthMeasureSpec)
        val h = resolveSize(defaultSizePx, heightMeasureSpec)
        setMeasuredDimension(w, h)
    }

    override fun onSizeChanged(w: Int, h: Int, oldw: Int, oldh: Int) {
        super.onSizeChanged(w, h, oldw, oldh)
        cx = w * 0.5f
        cy = h * 0.5f
        outerR = (min(w, h) * 0.5f) - dpF(4f)
        domeR = (outerR * 0.63f).coerceAtLeast(0f)

        if (domeR > 0f) {
            // Precompute dash pattern proportional to ring circumference
            val ringCircumference = TWO_PI_F * (outerR * 0.80f)
            val dashCount = 18
            val segment = ringCircumference / dashCount
            dashIntervals[0] = segment * 0.52f
            dashIntervals[1] = segment * 0.48f
            loadingDashPaint.pathEffect = DashPathEffect(dashIntervals, 0f)
            rebuildShaders()
        }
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

    private fun rebuildShaders() {
        if (outerR <= 0f || domeR <= 0f) return

        val key = 31 * (31 * orbState.ordinal + colorAccent) + colorDomeCenter +
            (domeR.roundToInt() shl 4)
        if (!shadersDirty && key == lastGradientKey) return
        shadersDirty = false
        lastGradientKey = key

        // Layer 1a: Primary centered ambient caustic glow
        ambientGlowPaint.shader = RadialGradient(
            cx,
            cy,
            outerR * 1.02f,
            intArrayOf(
                withAlpha(colorAccent, 108),
                withAlpha(colorAccentSecondary, 62),
                withAlpha(colorAccent, 18),
                withAlpha(colorAccent, 0),
            ),
            floatArrayOf(0f, 0.46f, 0.78f, 1f),
            Shader.TileMode.CLAMP,
        )

        // Layer 1b: Soft secondary bottom-right refracted caustic pool
        causticPoolPaint.shader = RadialGradient(
            cx + domeR * 0.34f,
            cy + domeR * 0.38f,
            outerR * 0.68f,
            intArrayOf(
                withAlpha(colorAccentSecondary, 74),
                withAlpha(colorAccent, 24),
                withAlpha(colorAccent, 0),
            ),
            floatArrayOf(0f, 0.55f, 1f),
            Shader.TileMode.CLAMP,
        )

        // Layer 3: Rotating conic specular refraction bevel rim
        val rimShader = SweepGradient(
            cx,
            cy,
            intArrayOf(
                withAlpha(colorRimHi, 235),
                withAlpha(colorRimLo, 145),
                withAlpha(colorAccentSecondary, 165),
                withAlpha(colorRimHi, 220),
                withAlpha(colorRimLo, 130),
                withAlpha(colorAccent, 135),
                withAlpha(colorRimHi, 235),
            ),
            floatArrayOf(0f, 0.16f, 0.32f, 0.52f, 0.69f, 0.85f, 1f),
        )
        rimSweepShader = rimShader
        refractionRimPaint.shader = rimShader

        // Layer 4a: Pearlescent frosted dome fill (light origin upper-left)
        val domeMid = blendColors(colorDomeCenter, colorDomeEdge, 0.42f)
        domeFillPaint.shader = RadialGradient(
            cx - domeR * 0.24f,
            cy - domeR * 0.28f,
            domeR * 1.38f,
            intArrayOf(
                colorDomeCenter,
                blendColors(colorDomeCenter, colorAccentSecondary, 0.08f),
                domeMid,
                colorDomeEdge,
            ),
            floatArrayOf(0f, 0.38f, 0.74f, 1f),
            Shader.TileMode.CLAMP,
        )

        // Layer 4b: Soft inner lavender-slate / sage rim shadow for optical dome thickness
        val edgeTint = blendColors(colorDomeEdge, colorAccent, 0.26f)
        domeInnerShadePaint.shader = RadialGradient(
            cx + domeR * 0.06f,
            cy + domeR * 0.10f,
            domeR * 1.06f,
            intArrayOf(
                withAlpha(edgeTint, 0),
                withAlpha(edgeTint, 0),
                withAlpha(edgeTint, 46),
                withAlpha(edgeTint, 112),
            ),
            floatArrayOf(0f, 0.56f, 0.86f, 1f),
            Shader.TileMode.CLAMP,
        )

        // Layer 4c: Tilted top-left elliptical specular glass glint (local coords centered at 0,0)
        val glintRx = domeR * 0.40f
        val glintRy = domeR * 0.19f
        domeGlintPaint.shader = LinearGradient(
            0f,
            -glintRy,
            0f,
            glintRy,
            intArrayOf(
                withAlpha(colorGlint, 228),
                withAlpha(colorGlint, 128),
                withAlpha(colorGlint, 0),
            ),
            floatArrayOf(0f, 0.52f, 1f),
            Shader.TileMode.CLAMP,
        )

        // Layer 4d: Subtle bottom-right internal glass bounce highlight
        bounceGlintPaint.shader = RadialGradient(
            cx + domeR * 0.38f,
            cy + domeR * 0.42f,
            domeR * 0.52f,
            intArrayOf(
                withAlpha(colorGlint, 92),
                withAlpha(colorAccentSecondary, 34),
                withAlpha(colorGlint, 0),
            ),
            floatArrayOf(0f, 0.55f, 1f),
            Shader.TileMode.CLAMP,
        )

        // Subtle outer dome hairline border
        rimHairlinePaint.color = withAlpha(colorRimHi, 190)

        // Layer 6: Rotating loading sheen sweep
        val sheenShader = SweepGradient(
            cx,
            cy,
            intArrayOf(
                withAlpha(colorShimmerHi, 0),
                withAlpha(colorShimmerHi, 145),
                withAlpha(colorShimmerBase, 42),
                withAlpha(colorShimmerHi, 0),
                withAlpha(colorShimmerHi, 0),
            ),
            floatArrayOf(0f, 0.12f, 0.24f, 0.36f, 1f),
        )
        sheenSweepShader = sheenShader
        loadingSheenPaint.shader = sheenShader

        // Layer 4d: Continuous diagonal liquid-glass sheen sweep (6.8s cycle matching browser .halo-outer::after)
        val bandHalf = domeR * 0.48f
        val dSheen = LinearGradient(
            -bandHalf, 0f, bandHalf, 0f,
            intArrayOf(
                withAlpha(Color.WHITE, 0),
                withAlpha(Color.WHITE, 108),
                withAlpha(Color.WHITE, 0),
            ),
            floatArrayOf(0f, 0.5f, 1f),
            Shader.TileMode.CLAMP,
        )
        domeSheenShader = dSheen
        domeSheenPaint.shader = dSheen
    }

    override fun onDraw(canvas: Canvas) {
        super.onDraw(canvas)
        if (outerR <= 0f || domeR <= 0f) return
        if (shadersDirty) {
            rebuildShaders()
        }

        val motionOn = !isMotionReduced()
        val breath = if (motionOn) 0.5f + 0.5f * sin(breathPhase) else 0.35f
        val effectiveDomeR = domeR * (1f + if (motionOn) getBreathScale() * (breath - 0.5f) else 0f)

        // Layer 1: State-reactive ambient caustic glow
        drawAmbientGlow(canvas, breath, motionOn)

        // Layer 2: Concentric soft expanding ripple rings (or loading dashed ring)
        if (isLoading) {
            drawLoadingRing(canvas, motionOn)
        } else {
            drawRippleRings(canvas, effectiveDomeR, motionOn)
        }

        // Layer 3a: Outer gossamer glass halo & concentric bevel rings
        drawOuterHaloRings(canvas, effectiveDomeR)

        // Layer 4: Organic morphing liquid-glass dome with pearlescent fill & specular glint
        buildDomePath(effectiveDomeR, motionOn)
        drawLiquidGlassDome(canvas, effectiveDomeR, motionOn)

        // Layer 3b: Rotating conic SweepGradient specular refraction bevel rim hugging dome contour
        drawRefractionRim(canvas, motionOn)

        // Layer 6 overlay: Rotating shimmer sheen sweep inside dome when loading
        if (isLoading) {
            drawLoadingSheen(canvas, motionOn)
        }

        // Orbiting rim accent for UNDERSTANDING / RECONNECTING
        if (!isLoading && (orbState == OrbState.UNDERSTANDING || orbState == OrbState.RECONNECTING)) {
            drawRimOrbitArc(canvas, effectiveDomeR, motionOn)
        }

        // Layer 5: Crisp high-contrast geometric center glyph
        drawCenterGlyph(canvas, effectiveDomeR, motionOn)
    }

    private fun getBreathScale(): Float = when {
        isLoading -> 0.030f
        orbState == OrbState.LISTENING -> 0.055f
        orbState == OrbState.SPEAKING -> 0.062f
        orbState == OrbState.UNDERSTANDING -> 0.038f
        orbState == OrbState.IDLE -> 0.028f
        orbState == OrbState.WAITING_FOR_USER -> 0.020f
        else -> 0.015f
    }

    private fun getWobbleAmplitude(): Float = when {
        isLoading -> 0.65f
        orbState == OrbState.SPEAKING -> 1.35f
        orbState == OrbState.LISTENING -> 1.25f
        orbState == OrbState.UNDERSTANDING -> 0.95f
        orbState == OrbState.RECONNECTING -> 0.85f
        else -> 0.55f
    }

    private fun drawAmbientGlow(canvas: Canvas, breath: Float, motionOn: Boolean) {
        val glowAlpha = when {
            isLoading -> if (motionOn) 130 + (60 * breath).roundToInt() else 140
            orbState == OrbState.LISTENING -> 185 + (60 * breath).roundToInt()
            orbState == OrbState.SPEAKING -> 190 + (60 * breath).roundToInt()
            orbState == OrbState.PRIVACY_MODE -> 145
            orbState == OrbState.COMPLETED -> 175
            else -> 150 + (45 * breath).roundToInt()
        }.coerceIn(0, 255)

        ambientGlowPaint.alpha = glowAlpha
        canvas.drawCircle(cx, cy, outerR, ambientGlowPaint)

        causticPoolPaint.alpha = (glowAlpha * 0.72f).roundToInt().coerceIn(0, 255)
        canvas.drawCircle(cx + domeR * 0.34f, cy + domeR * 0.38f, outerR * 0.68f, causticPoolPaint)
    }

    private fun drawRippleRings(canvas: Canvas, currentDomeR: Float, motionOn: Boolean) {
        val span = outerR - currentDomeR
        if (span <= 0f) return

        when (orbState) {
            OrbState.LISTENING -> {
                ripplePaint.color = colorPrimary
                ripplePaint.strokeWidth = rippleStrokePx
                if (motionOn) {
                    for (i in 0 until 2) {
                        val p = (ripplePhase + i * 0.5f) % 1f
                        val eased = 1f - (1f - p) * (1f - p)
                        val r = currentDomeR * 1.04f + span * 0.90f * eased
                        ripplePaint.alpha = ((1f - p) * (1f - p) * 150f).roundToInt().coerceIn(0, 255)
                        canvas.drawCircle(cx, cy, r, ripplePaint)
                    }
                } else {
                    ripplePaint.alpha = 95
                    canvas.drawCircle(cx, cy, currentDomeR + span * 0.36f, ripplePaint)
                    ripplePaint.alpha = 52
                    canvas.drawCircle(cx, cy, currentDomeR + span * 0.72f, ripplePaint)
                }
            }
            OrbState.SPEAKING -> {
                ripplePaint.color = colorAmber
                ripplePaint.strokeWidth = rippleStrokePx * 1.05f
                if (motionOn) {
                    for (i in 0 until 3) {
                        val p = (ripplePhase + i * (1f / 3f)) % 1f
                        val eased = 1f - (1f - p) * (1f - p)
                        val r = currentDomeR * 1.04f + span * 0.94f * eased
                        ripplePaint.alpha = ((1f - p) * (1f - p) * 165f).roundToInt().coerceIn(0, 255)
                        canvas.drawCircle(cx, cy, r, ripplePaint)
                    }
                } else {
                    ripplePaint.alpha = 110
                    canvas.drawCircle(cx, cy, currentDomeR + span * 0.34f, ripplePaint)
                    ripplePaint.alpha = 60
                    canvas.drawCircle(cx, cy, currentDomeR + span * 0.68f, ripplePaint)
                }
            }
            OrbState.WAITING_FOR_USER -> {
                ripplePaint.color = colorAmber
                ripplePaint.strokeWidth = haloStrokePx * 1.3f
                ripplePaint.alpha = 88
                canvas.drawCircle(cx, cy, currentDomeR + span * 0.42f, ripplePaint)
            }
            OrbState.PRIVACY_MODE -> {
                ripplePaint.color = colorAccent
                ripplePaint.strokeWidth = haloStrokePx * 1.3f
                ripplePaint.alpha = 96
                canvas.drawCircle(cx, cy, currentDomeR + span * 0.44f, ripplePaint)
            }
            OrbState.COMPLETED -> {
                ripplePaint.color = colorSuccess
                ripplePaint.strokeWidth = haloStrokePx * 1.4f
                ripplePaint.alpha = 112
                canvas.drawCircle(cx, cy, currentDomeR + span * 0.46f, ripplePaint)
            }
            else -> Unit
        }
    }

    private fun drawLoadingRing(canvas: Canvas, motionOn: Boolean) {
        val pulse = if (motionOn) 0.5f + 0.5f * sin(loadingPulsePhase) else 0.6f
        val ringR = outerR * 0.80f
        loadingDashPaint.color = withAlpha(colorRimHi, 110 + (115 * pulse).roundToInt())

        if (motionOn) {
            canvas.save()
            canvas.rotate(rimAngleDeg * 0.65f, cx, cy)
            canvas.drawCircle(cx, cy, ringR, loadingDashPaint)
            canvas.restore()
        } else {
            canvas.drawCircle(cx, cy, ringR, loadingDashPaint)
        }
    }

    private fun drawOuterHaloRings(canvas: Canvas, currentDomeR: Float) {
        // Outer gossamer glass halo ring
        haloRingPaint.color = withAlpha(colorRimHi, 118)
        canvas.drawCircle(cx, cy, currentDomeR * 1.13f, haloRingPaint)

        // Subtle intermediate concentric bevel ring (echoes screenshot's layered glass edges)
        haloRingPaint.color = withAlpha(colorRimLo, 92)
        canvas.drawCircle(cx, cy, currentDomeR * 1.07f, haloRingPaint)
    }

    private fun drawRefractionRim(canvas: Canvas, motionOn: Boolean) {
        val shader = rimSweepShader
        if (shader != null) {
            rimMatrix.setRotate(if (motionOn) rimAngleDeg else -32f, cx, cy)
            shader.setLocalMatrix(rimMatrix)
        }
        canvas.drawPath(domePath, refractionRimPaint)
    }

    private fun buildDomePath(baseRadius: Float, motionOn: Boolean) {
        domePath.reset()
        if (!motionOn) {
            domePath.addCircle(cx, cy, baseRadius, Path.Direction.CW)
            return
        }

        val amp = getWobbleAmplitude()
        // Populate 48 polar sample points with subtle multi-harmonic liquid wobble
        for (i in 0 until DOME_POINTS) {
            val theta = DOME_THETA[i]
            val wobble = amp * (
                0.018f * sin(3f * theta + wobblePhaseA) +
                    0.011f * cos(5f * theta - wobblePhaseB)
                )
            val r = baseRadius * (1f + wobble)
            domeX[i] = cx + r * DOME_COS[i]
            domeY[i] = cy + r * DOME_SIN[i]
        }

        // Convert closed sample ring into C1-smooth cubic Bezier spline (Catmull-Rom, zero allocations)
        domePath.moveTo(domeX[0], domeY[0])
        for (i in 0 until DOME_POINTS) {
            val p0 = (i - 1 + DOME_POINTS) % DOME_POINTS
            val p1 = i
            val p2 = (i + 1) % DOME_POINTS
            val p3 = (i + 2) % DOME_POINTS

            val c1x = domeX[p1] + (domeX[p2] - domeX[p0]) * SPLINE_FACTOR
            val c1y = domeY[p1] + (domeY[p2] - domeY[p0]) * SPLINE_FACTOR
            val c2x = domeX[p2] - (domeX[p3] - domeX[p1]) * SPLINE_FACTOR
            val c2y = domeY[p2] - (domeY[p3] - domeY[p1]) * SPLINE_FACTOR
            domePath.cubicTo(c1x, c1y, c2x, c2y, domeX[p2], domeY[p2])
        }
        domePath.close()
    }

    private fun drawLiquidGlassDome(canvas: Canvas, currentDomeR: Float, motionOn: Boolean) {
        // Pearlescent frosted dome fill
        canvas.drawPath(domePath, domeFillPaint)

        // Inner optical edge shadow + specular glint clipped strictly inside dome
        canvas.save()
        canvas.clipPath(domePath)

        canvas.drawRect(
            cx - currentDomeR * 1.15f,
            cy - currentDomeR * 1.15f,
            cx + currentDomeR * 1.15f,
            cy + currentDomeR * 1.15f,
            domeInnerShadePaint,
        )

        // Soft bottom-right internal bounce caustic
        canvas.drawCircle(
            cx + currentDomeR * 0.38f,
            cy + currentDomeR * 0.42f,
            currentDomeR * 0.52f,
            bounceGlintPaint,
        )

        // Tilted elliptical top-left specular glass glint
        val glintCx = cx - currentDomeR * 0.30f
        val glintCy = cy - currentDomeR * 0.40f
        val glintRx = currentDomeR * 0.40f
        val glintRy = currentDomeR * 0.19f
        canvas.save()
        canvas.translate(glintCx, glintCy)
        canvas.rotate(-36f)
        ovalRect.set(-glintRx, -glintRy, glintRx, glintRy)
        canvas.drawOval(ovalRect, domeGlintPaint)
        canvas.restore()

        // Secondary delicate upper-left catch-light dot
        bounceGlintPaint.alpha = 200
        canvas.drawCircle(
            cx - currentDomeR * 0.52f,
            cy - currentDomeR * 0.14f,
            currentDomeR * 0.055f,
            bounceGlintPaint,
        )
        bounceGlintPaint.alpha = 255

        // Diagonal sweeping glass sheen matching browser `.halo-outer::after` (6.8s cycle)
        if (motionOn && !isLoading && domeSheenShader != null && domeSheenPhase < 0.42f) {
            val sweepProgress = domeSheenPhase / 0.42f
            val sweepX = cx - currentDomeR * 1.9f + sweepProgress * (currentDomeR * 3.8f)
            domeSheenMatrix.setRotate(22f, 0f, 0f)
            domeSheenMatrix.postTranslate(sweepX, cy)
            domeSheenShader?.setLocalMatrix(domeSheenMatrix)
            canvas.drawRect(
                cx - currentDomeR * 1.15f,
                cy - currentDomeR * 1.15f,
                cx + currentDomeR * 1.15f,
                cy + currentDomeR * 1.15f,
                domeSheenPaint,
            )
        }

        canvas.restore()

        // Crisp delicate glass edge hairline
        canvas.drawPath(domePath, rimHairlinePaint)
    }

    private fun drawLoadingSheen(canvas: Canvas, motionOn: Boolean) {
        val shader = sheenSweepShader ?: return
        sheenMatrix.setRotate(if (motionOn) sheenAngleDeg else 35f, cx, cy)
        shader.setLocalMatrix(sheenMatrix)

        canvas.save()
        canvas.clipPath(domePath)
        canvas.drawPath(domePath, loadingSheenPaint)
        canvas.restore()
    }

    private fun drawRimOrbitArc(canvas: Canvas, currentDomeR: Float, motionOn: Boolean) {
        val arcR = currentDomeR * 1.24f
        ovalRect.set(cx - arcR, cy - arcR, cx + arcR, cy + arcR)
        orbitArcPaint.color = withAlpha(colorAccent, 215)
        orbitArcPaint.strokeWidth = orbitStrokePx

        val baseDeg = if (motionOn) rimAngleDeg * 1.4f else -55f
        if (orbState == OrbState.UNDERSTANDING) {
            canvas.drawArc(ovalRect, baseDeg, 96f, false, orbitArcPaint)
        } else {
            canvas.drawArc(ovalRect, baseDeg, 68f, false, orbitArcPaint)
            canvas.drawArc(ovalRect, baseDeg + 180f, 68f, false, orbitArcPaint)
        }
    }

    private fun drawCenterGlyph(canvas: Canvas, currentDomeR: Float, motionOn: Boolean) {
        val unit = currentDomeR * 0.36f
        val strokeW = (unit * 0.21f).coerceAtLeast(minGlyphStrokePx)
        glyphStrokePaint.strokeWidth = strokeW
        val glyphColor = when (orbState) {
            OrbState.LISTENING -> colorOnPrimaryContainer
            OrbState.SPEAKING -> colorOnAmberContainer
            OrbState.COMPLETED -> colorOnSuccessContainer
            OrbState.PRIVACY_MODE -> colorOnPrivacyContainer
            else -> colorInkPrimary
        }
        glyphFillPaint.color = glyphColor
        glyphStrokePaint.color = glyphColor

        val glyphAlpha = if (isLoading) 150 else 255
        glyphFillPaint.alpha = glyphAlpha
        glyphStrokePaint.alpha = glyphAlpha

        when (orbState) {
            OrbState.IDLE -> drawMicrophoneGlyph(canvas, unit, motionOn)
            OrbState.LISTENING, OrbState.SPEAKING -> drawWaveformGlyph(canvas, unit, motionOn)
            OrbState.UNDERSTANDING -> drawOrbitGlyph(canvas, unit, dualArc = false, motionOn = motionOn)
            OrbState.RECONNECTING -> drawOrbitGlyph(canvas, unit, dualArc = true, motionOn = motionOn)
            OrbState.PRIVACY_MODE -> drawShieldGlyph(canvas, unit)
            OrbState.COMPLETED -> drawCheckGlyph(canvas, unit)
            OrbState.WAITING_FOR_USER -> drawPauseGlyph(canvas, unit)
        }
    }

    private fun drawMicrophoneGlyph(canvas: Canvas, unit: Float, motionOn: Boolean) {
        val scale = if (orbState == OrbState.LISTENING && motionOn) {
            1f + 0.055f * sin(breathPhase)
        } else {
            1f
        }
        val u = unit * scale

        val capW = u * 0.62f
        val capH = u * 1.14f
        ovalRect.set(cx - capW * 0.5f, cy - u * 0.90f, cx + capW * 0.5f, cy - u * 0.90f + capH)
        canvas.drawRoundRect(ovalRect, capW * 0.5f, capW * 0.5f, glyphFillPaint)

        val cradleR = u * 0.62f
        ovalRect.set(cx - cradleR, cy - u * 0.44f, cx + cradleR, cy + u * 0.50f)
        canvas.drawArc(ovalRect, 10f, 160f, false, glyphStrokePaint)
        canvas.drawLine(cx, cy + u * 0.50f, cx, cy + u * 0.88f, glyphStrokePaint)
        canvas.drawLine(cx - u * 0.42f, cy + u * 0.88f, cx + u * 0.42f, cy + u * 0.88f, glyphStrokePaint)
    }

    private fun drawWaveformGlyph(canvas: Canvas, unit: Float, motionOn: Boolean) {
        val barWidth = (unit * 0.22f).coerceAtLeast(minGlyphStrokePx * 1.05f)
        glyphStrokePaint.strokeWidth = barWidth
        for (i in 0 until waveOffsets.size) {
            val wave = if (motionOn) {
                0.62f + 0.38f * sin(wavePhase + i * 0.92f)
            } else {
                0.92f
            }
            val halfH = unit * waveBaseHeights[i] * wave * 0.92f
            val x = cx + unit * waveOffsets[i]
            canvas.drawLine(x, cy - halfH, x, cy + halfH, glyphStrokePaint)
        }
    }

    private fun drawOrbitGlyph(canvas: Canvas, unit: Float, dualArc: Boolean, motionOn: Boolean) {
        val arcR = unit * 0.78f
        ovalRect.set(cx - arcR, cy - arcR, cx + arcR, cy + arcR)
        val startDeg = if (motionOn) rimAngleDeg * 2.2f else -42f

        if (dualArc) {
            canvas.drawArc(ovalRect, startDeg, 105f, false, glyphStrokePaint)
            canvas.drawArc(ovalRect, startDeg + 180f, 105f, false, glyphStrokePaint)
            canvas.drawCircle(cx, cy, (unit * 0.16f).coerceAtLeast(minDotRadiusPx), glyphFillPaint)
        } else {
            canvas.drawArc(ovalRect, startDeg, 235f, false, glyphStrokePaint)
            val rad = Math.toRadians((startDeg + 235f).toDouble())
            val dotX = cx + (arcR * cos(rad)).toFloat()
            val dotY = cy + (arcR * sin(rad)).toFloat()
            canvas.drawCircle(dotX, dotY, (unit * 0.15f).coerceAtLeast(minDotRadiusPx), glyphFillPaint)
            canvas.drawCircle(cx, cy, (unit * 0.18f).coerceAtLeast(minDotRadiusPx), glyphFillPaint)
        }
    }

    private fun drawShieldGlyph(canvas: Canvas, unit: Float) {
        shieldPath.reset()
        shieldPath.moveTo(cx, cy - unit * 0.94f)
        shieldPath.lineTo(cx + unit * 0.78f, cy - unit * 0.58f)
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
        shieldPath.lineTo(cx - unit * 0.78f, cy - unit * 0.58f)
        shieldPath.close()
        canvas.drawPath(shieldPath, glyphStrokePaint)

        checkPath.reset()
        checkPath.moveTo(cx - unit * 0.30f, cy + unit * 0.04f)
        checkPath.lineTo(cx - unit * 0.06f, cy + unit * 0.28f)
        checkPath.lineTo(cx + unit * 0.34f, cy - unit * 0.16f)
        canvas.drawPath(checkPath, glyphStrokePaint)
    }

    private fun drawCheckGlyph(canvas: Canvas, unit: Float) {
        checkPath.reset()
        checkPath.moveTo(cx - unit * 0.58f, cy + unit * 0.04f)
        checkPath.lineTo(cx - unit * 0.14f, cy + unit * 0.48f)
        checkPath.lineTo(cx + unit * 0.64f, cy - unit * 0.40f)
        canvas.drawPath(checkPath, glyphStrokePaint)
    }

    private fun drawPauseGlyph(canvas: Canvas, unit: Float) {
        val barW = unit * 0.32f
        val barH = unit * 1.18f
        val gap = unit * 0.20f
        ovalRect.set(cx - gap - barW, cy - barH * 0.5f, cx - gap, cy + barH * 0.5f)
        canvas.drawRoundRect(ovalRect, barW * 0.5f, barW * 0.5f, glyphFillPaint)
        ovalRect.set(cx + gap, cy - barH * 0.5f, cx + gap + barW, cy + barH * 0.5f)
        canvas.drawRoundRect(ovalRect, barW * 0.5f, barW * 0.5f, glyphFillPaint)
    }

    private fun dpF(value: Float): Float = TypedValue.applyDimension(
        TypedValue.COMPLEX_UNIT_DIP,
        value,
        resources.displayMetrics,
    )

    companion object {
        private const val DOME_POINTS = 48
        private const val TWO_PI_F = (2.0 * PI).toFloat()
        private const val SPLINE_FACTOR = 1f / 6f
        private const val BASE_LOOP_MS = 1000L

        // Subtle optical tint helpers blended with active theme tokens
        private const val AQUA_HIGHLIGHT = 0xFF5EEAD4.toInt()
        private const val WARM_SUNLIT_GOLD = 0xFFFBBF24.toInt()
        private const val COOL_SLATE_TEAL = 0xFF527182.toInt()

        // Precomputed unit-circle tables for zero-trig-per-frame dome construction
        private val DOME_THETA = FloatArray(DOME_POINTS) { i ->
            (i.toFloat() / DOME_POINTS) * TWO_PI_F
        }
        private val DOME_COS = FloatArray(DOME_POINTS) { i ->
            cos(DOME_THETA[i].toDouble()).toFloat()
        }
        private val DOME_SIN = FloatArray(DOME_POINTS) { i ->
            sin(DOME_THETA[i].toDouble()).toFloat()
        }

        private fun withAlpha(color: Int, alpha: Int): Int {
            return (color and 0x00FFFFFF) or (alpha.coerceIn(0, 255) shl 24)
        }

        private fun blendColors(c1: Int, c2: Int, ratio: Float): Int {
            val t = ratio.coerceIn(0f, 1f)
            val inv = 1f - t
            val a = (((c1 ushr 24) and 0xFF) * inv + ((c2 ushr 24) and 0xFF) * t).roundToInt()
            val r = (((c1 ushr 16) and 0xFF) * inv + ((c2 ushr 16) and 0xFF) * t).roundToInt()
            val g = (((c1 ushr 8) and 0xFF) * inv + ((c2 ushr 8) and 0xFF) * t).roundToInt()
            val b = ((c1 and 0xFF) * inv + (c2 and 0xFF) * t).roundToInt()
            return (a shl 24) or (r shl 16) or (g shl 8) or b
        }
    }
}
