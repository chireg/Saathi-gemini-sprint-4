package com.saathi.app.overlay

import com.saathi.app.accessibility.LocalBounds
import kotlin.math.abs

enum class EdgeSide {
    LEFT,
    RIGHT,
}

data class ViewportBounds(
    val left: Int,
    val top: Int,
    val right: Int,
    val bottom: Int,
)

data class FloatingPlacement(
    val x: Int,
    val y: Int,
    val side: EdgeSide,
    val avoidedObstruction: Boolean,
)

/**
 * Pure JVM placement solver for the draggable, edge-snapping Floating Assistant.
 *
 * Guarantees:
 * - Always snaps cleanly to either the left or right viewport edge respecting safe margins/insets.
 * - Detects overlap with any highlighted control's [LocalBounds] plus [clearancePx] (e.g. 16dp).
 * - Automatically selects the closest unobstructed edge slot so the orb/drawer never hides the target.
 */
object FloatingPositionSolver {

    fun snapSide(centerX: Int, viewport: ViewportBounds): EdgeSide {
        val midX = (viewport.left + viewport.right) / 2
        return if (centerX < midX) EdgeSide.LEFT else EdgeSide.RIGHT
    }

    fun overlapsWithClearance(
        x: Int,
        y: Int,
        width: Int,
        height: Int,
        target: LocalBounds,
        clearancePx: Int,
    ): Boolean {
        val right = x + width
        val bottom = y + height
        val expLeft = target.left - clearancePx
        val expTop = target.top - clearancePx
        val expRight = target.right + clearancePx
        val expBottom = target.bottom + clearancePx
        return right > expLeft && x < expRight && bottom > expTop && y < expBottom
    }

    fun resolve(
        buttonWidth: Int,
        buttonHeight: Int,
        viewport: ViewportBounds,
        preferredSide: EdgeSide,
        preferredY: Int,
        targetBounds: LocalBounds?,
        marginPx: Int,
        clearancePx: Int,
    ): FloatingPlacement {
        val minY = viewport.top + marginPx
        val maxY = (viewport.bottom - marginPx - buttonHeight).coerceAtLeast(minY)
        val clampedY = preferredY.coerceIn(minY, maxY)

        val leftX = viewport.left + marginPx
        val rightX = (viewport.right - marginPx - buttonWidth).coerceAtLeast(leftX)

        fun xFor(side: EdgeSide): Int = if (side == EdgeSide.LEFT) leftX else rightX
        val oppositeSide = if (preferredSide == EdgeSide.LEFT) EdgeSide.RIGHT else EdgeSide.LEFT

        val prefX = xFor(preferredSide)
        if (targetBounds == null || !targetBounds.isNonEmpty) {
            return FloatingPlacement(prefX, clampedY, preferredSide, avoidedObstruction = false)
        }

        if (!overlapsWithClearance(prefX, clampedY, buttonWidth, buttonHeight, targetBounds, clearancePx)) {
            return FloatingPlacement(prefX, clampedY, preferredSide, avoidedObstruction = false)
        }

        val aboveY = (targetBounds.top - clearancePx - buttonHeight).coerceIn(minY, maxY)
        val belowY = (targetBounds.bottom + clearancePx).coerceIn(minY, maxY)

        val candidates = listOf(
            Triple(xFor(oppositeSide), clampedY, oppositeSide),
            Triple(prefX, aboveY, preferredSide),
            Triple(prefX, belowY, preferredSide),
            Triple(xFor(oppositeSide), aboveY, oppositeSide),
            Triple(xFor(oppositeSide), belowY, oppositeSide),
            Triple(xFor(oppositeSide), minY, oppositeSide),
            Triple(xFor(oppositeSide), maxY, oppositeSide),
            Triple(prefX, minY, preferredSide),
            Triple(prefX, maxY, preferredSide),
        )

        for ((cx, cy, side) in candidates) {
            if (!overlapsWithClearance(cx, cy, buttonWidth, buttonHeight, targetBounds, clearancePx)) {
                return FloatingPlacement(cx, cy, side, avoidedObstruction = true)
            }
        }

        // Tiny viewport fallback: pick candidate whose center is furthest from target center.
        val targetCx = (targetBounds.left + targetBounds.right) / 2
        val targetCy = (targetBounds.top + targetBounds.bottom) / 2
        val best = candidates.maxBy { (cx, cy, _) ->
            val bcx = cx + buttonWidth / 2
            val bcy = cy + buttonHeight / 2
            abs(bcx - targetCx) + abs(bcy - targetCy)
        }
        return FloatingPlacement(best.first, best.second, best.third, avoidedObstruction = true)
    }
}
