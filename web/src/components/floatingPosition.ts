export interface RectBox {
  left: number;
  top: number;
  width: number;
  height: number;
}

export interface ViewportSize {
  width: number;
  height: number;
}

export type EdgeSide = "left" | "right";

export interface ResolveFloatingPositionInput {
  buttonRect: { width: number; height: number };
  viewport: ViewportSize;
  targetRect: RectBox | null;
  preferredSide: EdgeSide;
  preferredY: number;
  margin?: number;
  clearance?: number;
}

export interface ResolvedFloatingPosition {
  x: number;
  y: number;
  side: EdgeSide;
  repositioned: boolean;
}

export function snapEdgeSide(
  centerX: number,
  viewportWidth: number
): EdgeSide {
  return centerX < viewportWidth / 2 ? "left" : "right";
}

export function rectsOverlapWithClearance(
  a: RectBox,
  b: RectBox,
  clearance: number
): boolean {
  const aLeft = a.left;
  const aRight = a.left + a.width;
  const aTop = a.top;
  const aBottom = a.top + a.height;

  const bLeft = b.left - clearance;
  const bRight = b.left + b.width + clearance;
  const bTop = b.top - clearance;
  const bBottom = b.top + b.height + clearance;

  return aLeft < bRight && aRight > bLeft && aTop < bBottom && aBottom > bTop;
}

function clamp(value: number, min: number, max: number): number {
  if (max < min) return min;
  return Math.max(min, Math.min(max, value));
}

function edgeX(
  side: EdgeSide,
  buttonWidth: number,
  viewportWidth: number,
  margin: number
): number {
  if (side === "left") {
    return margin;
  }
  return Math.max(margin, viewportWidth - buttonWidth - margin);
}

/**
 * Resolves the floating assistant orb's viewport coordinates:
 * 1. Snaps cleanly to the preferred left/right edge within safe margins.
 * 2. Checks whether that position overlaps the highlighted target (+ clearance).
 * 3. If obstructed, automatically selects the closest unobstructed edge slot
 *    so the orb never covers the highlighted control.
 */
export function resolveFloatingPosition(
  input: ResolveFloatingPositionInput
): ResolvedFloatingPosition {
  const margin = input.margin ?? 16;
  const clearance = input.clearance ?? 16;
  const { buttonRect, viewport, targetRect, preferredSide } = input;

  const minY = margin;
  const maxY = Math.max(margin, viewport.height - buttonRect.height - margin);
  const clampedY = clamp(input.preferredY, minY, maxY);
  const prefX = edgeX(preferredSide, buttonRect.width, viewport.width, margin);

  const preferredBox: RectBox = {
    left: prefX,
    top: clampedY,
    width: buttonRect.width,
    height: buttonRect.height,
  };

  if (
    !targetRect ||
    !rectsOverlapWithClearance(preferredBox, targetRect, clearance)
  ) {
    return {
      x: prefX,
      y: clampedY,
      side: preferredSide,
      repositioned: false,
    };
  }

  const otherSide: EdgeSide = preferredSide === "right" ? "left" : "right";
  const candidateYs = [
    clampedY,
    targetRect.top - clearance - buttonRect.height,
    targetRect.top + targetRect.height + clearance,
    minY,
    maxY,
    Math.round((minY + maxY) / 2),
  ].map((y) => clamp(y, minY, maxY));

  // Deduplicate Y candidates
  const uniqueYs = Array.from(new Set(candidateYs));

  interface Candidate {
    x: number;
    y: number;
    side: EdgeSide;
    cost: number;
    clear: boolean;
    distToTarget: number;
  }

  const targetCx = targetRect.left + targetRect.width / 2;
  const targetCy = targetRect.top + targetRect.height / 2;

  const candidates: Candidate[] = [];
  for (const side of [preferredSide, otherSide] as const) {
    const x = edgeX(side, buttonRect.width, viewport.width, margin);
    const sidePenalty = side === preferredSide ? 0 : 120;
    for (const y of uniqueYs) {
      const box: RectBox = {
        left: x,
        top: y,
        width: buttonRect.width,
        height: buttonRect.height,
      };
      const clear = !rectsOverlapWithClearance(box, targetRect, clearance);
      const cx = x + buttonRect.width / 2;
      const cy = y + buttonRect.height / 2;
      const distToTarget = Math.hypot(cx - targetCx, cy - targetCy);
      candidates.push({
        x,
        y,
        side,
        cost: Math.abs(y - clampedY) + sidePenalty,
        clear,
        distToTarget,
      });
    }
  }

  const clearCandidates = candidates.filter((c) => c.clear);
  if (clearCandidates.length > 0) {
    clearCandidates.sort((a, b) => a.cost - b.cost);
    const best = clearCandidates[0];
    return {
      x: best.x,
      y: best.y,
      side: best.side,
      repositioned: true,
    };
  }

  // Fallback for very small viewports: choose slot farthest from target center.
  candidates.sort((a, b) => b.distToTarget - a.distToTarget);
  const fallback = candidates[0];
  return {
    x: fallback.x,
    y: fallback.y,
    side: fallback.side,
    repositioned: true,
  };
}
