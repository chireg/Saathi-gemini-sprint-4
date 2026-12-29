package com.saathi.app

import com.saathi.app.overlay.EdgeSide
import com.saathi.app.overlay.FloatingOverlayPolicy
import com.saathi.app.overlay.ViewportBounds
import com.saathi.app.protocol.ExecutionMode
import com.saathi.app.protocol.PauseReason
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class FloatingOverlayPolicyTest {

    private val viewport = ViewportBounds(left = 0, top = 80, right = 1080, bottom = 2280)
    private val orbSize = 168 // 56dp @ 3x
    private val gap = 18      // 6dp @ 3x
    private val margin = 36   // 12dp @ 3x

    @Test
    fun hidesCollapsedChipForTransientActiveGuideStates() {
        val chip = FloatingOverlayPolicy.resolveCollapsedChipText(
            privacyOn = false,
            offline = false,
            reconnecting = false,
            paused = false,
            pausedReason = null,
            executionMode = ExecutionMode.GUIDE,
            actionLabel = null,
            handoffBanner = null,
        )
        assertNull(chip)

        // Blank action label in Auto mode also stays hidden.
        val blankAutoChip = FloatingOverlayPolicy.resolveCollapsedChipText(
            privacyOn = false,
            offline = false,
            reconnecting = false,
            paused = false,
            pausedReason = null,
            executionMode = ExecutionMode.AUTO,
            actionLabel = "   ",
            handoffBanner = null,
        )
        assertNull(blankAutoChip)
    }

    @Test
    fun showsCollapsedChipOnlyForPersistentOrActionableStatesWithPrecedence() {
        assertNull(
            FloatingOverlayPolicy.resolveCollapsedChipText(
                privacyOn = true,
                offline = true,
                reconnecting = true,
                paused = true,
                pausedReason = PauseReason.SCREEN_LOCKED,
                executionMode = ExecutionMode.AUTO,
                actionLabel = "Tapping Search",
                handoffBanner = "Please enter OTP",
            )
        )
        assertEquals(
            "Offline",
            FloatingOverlayPolicy.resolveCollapsedChipText(
                privacyOn = false,
                offline = true,
                reconnecting = true,
                paused = true,
                pausedReason = PauseReason.SCREEN_LOCKED,
                executionMode = ExecutionMode.AUTO,
                actionLabel = "Tapping Search",
                handoffBanner = "Please enter OTP",
            )
        )
        assertEquals(
            "Reconnecting…",
            FloatingOverlayPolicy.resolveCollapsedChipText(
                privacyOn = false,
                offline = false,
                reconnecting = true,
                paused = true,
                pausedReason = PauseReason.USER_PAUSE,
                executionMode = ExecutionMode.AUTO,
                actionLabel = "Tapping Search",
                handoffBanner = "Please enter OTP",
            )
        )
        assertEquals(
            "Sleeping",
            FloatingOverlayPolicy.resolveCollapsedChipText(
                privacyOn = false,
                offline = false,
                reconnecting = false,
                paused = true,
                pausedReason = PauseReason.SCREEN_LOCKED,
                executionMode = ExecutionMode.AUTO,
                actionLabel = "Tapping Search",
                handoffBanner = "Please enter OTP",
            )
        )
        assertEquals(
            "Paused",
            FloatingOverlayPolicy.resolveCollapsedChipText(
                privacyOn = false,
                offline = false,
                reconnecting = false,
                paused = true,
                pausedReason = PauseReason.USER_PAUSE,
                executionMode = ExecutionMode.AUTO,
                actionLabel = "Tapping Search",
                handoffBanner = "Please enter OTP",
            )
        )
        assertEquals(
            "Tapping Search",
            FloatingOverlayPolicy.resolveCollapsedChipText(
                privacyOn = false,
                offline = false,
                reconnecting = false,
                paused = false,
                pausedReason = null,
                executionMode = ExecutionMode.AUTO,
                actionLabel = "Tapping Search",
                handoffBanner = null,
            )
        )
        assertEquals(
            "Your turn",
            FloatingOverlayPolicy.resolveCollapsedChipText(
                privacyOn = false,
                offline = false,
                reconnecting = false,
                paused = false,
                pausedReason = null,
                executionMode = ExecutionMode.GUIDE,
                actionLabel = null,
                handoffBanner = "Enter your PIN",
            )
        )
    }

    @Test
    fun orbContentDescriptionKeepsTalkBackStateWhenChipHidden() {
        val base = "Saathi Floating Assistant"
        assertEquals(
            "Saathi Floating Assistant — Thinking…",
            FloatingOverlayPolicy.resolveOrbContentDescription(base, chipText = null, statusLabel = "Thinking…"),
        )
        assertEquals(
            "Saathi Floating Assistant — Offline",
            FloatingOverlayPolicy.resolveOrbContentDescription(base, chipText = "Offline", statusLabel = "Thinking…"),
        )
        assertEquals(
            "Saathi Floating Assistant",
            FloatingOverlayPolicy.resolveOrbContentDescription(base, chipText = null, statusLabel = null),
        )
    }

    @Test
    fun detachedChipPositionsAboveOrbOrBesideWhenNearTop() {
        val orbRightX = viewport.right - margin - orbSize
        val midY = 1600
        val chipW = 300
        val chipH = 72

        // Normal room above: right-aligned directly above right-edge orb.
        val (ax, ay) = FloatingOverlayPolicy.resolveChipPosition(
            orbX = orbRightX,
            orbY = midY,
            orbSizePx = orbSize,
            chipWidthPx = chipW,
            chipHeightPx = chipH,
            side = EdgeSide.RIGHT,
            viewport = viewport,
            gapPx = gap,
            marginPx = margin,
        )
        assertEquals(orbRightX + orbSize - chipW, ax)
        assertEquals(midY - gap - chipH, ay)

        // Near top edge: falls back cleanly beside the orb (to its left for RIGHT edge).
        val topOrbY = viewport.top + margin
        val (bx, by) = FloatingOverlayPolicy.resolveChipPosition(
            orbX = orbRightX,
            orbY = topOrbY,
            orbSizePx = orbSize,
            chipWidthPx = chipW,
            chipHeightPx = chipH,
            side = EdgeSide.RIGHT,
            viewport = viewport,
            gapPx = gap,
            marginPx = margin,
        )
        assertEquals(orbRightX - gap - chipW, bx)
        assertTrue(bx + chipW <= orbRightX)
        assertTrue(by >= viewport.top + margin)

        // Left-edge orb near top: falls back cleanly to the right of the orb.
        val orbLeftX = viewport.left + margin
        val (lx, ly) = FloatingOverlayPolicy.resolveChipPosition(
            orbX = orbLeftX,
            orbY = topOrbY,
            orbSizePx = orbSize,
            chipWidthPx = chipW,
            chipHeightPx = chipH,
            side = EdgeSide.LEFT,
            viewport = viewport,
            gapPx = gap,
            marginPx = margin,
        )
        assertEquals(orbLeftX + orbSize + gap, lx)
        assertTrue(lx >= orbLeftX + orbSize)
        assertTrue(ly >= viewport.top + margin)
    }

    @Test
    fun anchoredOriginLocksOrbBottomAndEdgeAcrossExpandAndCollapse() {
        val collapsedX = viewport.right - margin - orbSize
        val collapsedY = 1800
        val anchorRight = collapsedX + orbSize
        val anchorBottom = collapsedY + orbSize

        // Expand upward and leftward on RIGHT edge.
        val expandedW = 620
        val expandedH = 920
        val (expX, expY) = FloatingOverlayPolicy.resolveAnchoredOrigin(
            anchorEdgeX = anchorRight,
            anchorBottom = anchorBottom,
            newWidth = expandedW,
            newHeight = expandedH,
            side = EdgeSide.RIGHT,
            viewport = viewport,
            marginPx = margin,
        )
        assertEquals(anchorRight, expX + expandedW)
        assertEquals(anchorBottom, expY + expandedH)

        // Collapse returns orb to exact original coordinates.
        val (colX, colY) = FloatingOverlayPolicy.resolveAnchoredOrigin(
            anchorEdgeX = expX + expandedW,
            anchorBottom = expY + expandedH,
            newWidth = orbSize,
            newHeight = orbSize,
            side = EdgeSide.RIGHT,
            viewport = viewport,
            marginPx = margin,
        )
        assertEquals(collapsedX, colX)
        assertEquals(collapsedY, colY)

        // LEFT edge locks left edge and bottom edge.
        val leftX = viewport.left + margin
        val (lexpX, lexpY) = FloatingOverlayPolicy.resolveAnchoredOrigin(
            anchorEdgeX = leftX,
            anchorBottom = anchorBottom,
            newWidth = expandedW,
            newHeight = expandedH,
            side = EdgeSide.LEFT,
            viewport = viewport,
            marginPx = margin,
        )
        assertEquals(leftX, lexpX)
        assertEquals(anchorBottom, lexpY + expandedH)
    }
}
