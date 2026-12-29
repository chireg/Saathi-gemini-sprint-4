package com.saathi.app

import com.saathi.app.accessibility.LocalBounds
import com.saathi.app.overlay.EdgeSide
import com.saathi.app.overlay.FloatingPositionSolver
import com.saathi.app.overlay.ViewportBounds
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class FloatingPositionSolverTest {

    private val viewport = ViewportBounds(left = 0, top = 80, right = 1080, bottom = 2280)
    private val orbSize = 168 // 56dp @ 3x
    private val margin = 36   // 12dp @ 3x
    private val clearance = 48 // 16dp @ 3x

    @Test
    fun snapsToNearestHorizontalEdge() {
        assertEquals(EdgeSide.LEFT, FloatingPositionSolver.snapSide(200, viewport))
        assertEquals(EdgeSide.RIGHT, FloatingPositionSolver.snapSide(800, viewport))
    }

    @Test
    fun clampsPositionWithinSafeViewportInsets() {
        val topPlacement = FloatingPositionSolver.resolve(
            buttonWidth = orbSize,
            buttonHeight = orbSize,
            viewport = viewport,
            preferredSide = EdgeSide.LEFT,
            preferredY = -500,
            targetBounds = null,
            marginPx = margin,
            clearancePx = clearance,
        )
        assertEquals(viewport.left + margin, topPlacement.x)
        assertEquals(viewport.top + margin, topPlacement.y)
        assertFalse(topPlacement.avoidedObstruction)

        val bottomPlacement = FloatingPositionSolver.resolve(
            buttonWidth = orbSize,
            buttonHeight = orbSize,
            viewport = viewport,
            preferredSide = EdgeSide.RIGHT,
            preferredY = 9999,
            targetBounds = null,
            marginPx = margin,
            clearancePx = clearance,
        )
        assertEquals(viewport.right - margin - orbSize, bottomPlacement.x)
        assertEquals(viewport.bottom - margin - orbSize, bottomPlacement.y)
        assertFalse(bottomPlacement.avoidedObstruction)
    }

    @Test
    fun repositionsToOppositeEdgeWhenObstructingHighlightedControl() {
        // Highlighted control sits right under the preferred right-edge orb slot.
        val target = LocalBounds(left = 820, top = 1750, right = 1040, bottom = 1950)
        val placement = FloatingPositionSolver.resolve(
            buttonWidth = orbSize,
            buttonHeight = orbSize,
            viewport = viewport,
            preferredSide = EdgeSide.RIGHT,
            preferredY = 1780,
            targetBounds = target,
            marginPx = margin,
            clearancePx = clearance,
        )
        assertTrue(placement.avoidedObstruction)
        assertEquals(EdgeSide.LEFT, placement.side)
        assertFalse(
            FloatingPositionSolver.overlapsWithClearance(
                placement.x,
                placement.y,
                orbSize,
                orbSize,
                target,
                clearance,
            )
        )
    }

    @Test
    fun shiftsVerticallyClearOfFullWidthHighlightedBanner() {
        // Full-width control spanning both edges at y=1600..1800.
        val fullWidthTarget = LocalBounds(left = 20, top = 1600, right = 1060, bottom = 1800)
        val placement = FloatingPositionSolver.resolve(
            buttonWidth = orbSize,
            buttonHeight = orbSize,
            viewport = viewport,
            preferredSide = EdgeSide.RIGHT,
            preferredY = 1640,
            targetBounds = fullWidthTarget,
            marginPx = margin,
            clearancePx = clearance,
        )
        assertTrue(placement.avoidedObstruction)
        assertFalse(
            FloatingPositionSolver.overlapsWithClearance(
                placement.x,
                placement.y,
                orbSize,
                orbSize,
                fullWidthTarget,
                clearance,
            )
        )
        assertTrue(placement.y >= viewport.top + margin)
        assertTrue(placement.y + orbSize <= viewport.bottom - margin)
    }

    @Test
    fun keepsPreferredSlotWhenAlreadyUnobstructed() {
        val distantTarget = LocalBounds(left = 100, top = 200, right = 400, bottom = 360)
        val placement = FloatingPositionSolver.resolve(
            buttonWidth = orbSize,
            buttonHeight = orbSize,
            viewport = viewport,
            preferredSide = EdgeSide.RIGHT,
            preferredY = 1700,
            targetBounds = distantTarget,
            marginPx = margin,
            clearancePx = clearance,
        )
        assertFalse(placement.avoidedObstruction)
        assertEquals(EdgeSide.RIGHT, placement.side)
        assertEquals(1700, placement.y)
    }
}
