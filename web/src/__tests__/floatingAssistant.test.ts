import { describe, expect, it } from "vitest";
import {
  rectsOverlapWithClearance,
  resolveFloatingPosition,
  snapEdgeSide,
} from "../components/floatingPosition";
import { LANGUAGE_REGISTRY } from "../languages";

describe("resolveFloatingPosition edge-snapping and obstruction avoidance", () => {
  const viewport = { width: 1280, height: 720 };
  const buttonRect = { width: 60, height: 60 };

  it("snaps to nearest left or right edge cleanly", () => {
    expect(snapEdgeSide(120, 1280)).toBe("left");
    expect(snapEdgeSide(1000, 1280)).toBe("right");
  });

  it("clamps preferred Y within viewport safe margins when unobstructed", () => {
    const pos = resolveFloatingPosition({
      buttonRect,
      viewport,
      targetRect: null,
      preferredSide: "right",
      preferredY: 900,
      margin: 16,
    });
    expect(pos).toEqual({
      x: 1280 - 60 - 16,
      y: 720 - 60 - 16,
      side: "right",
      repositioned: false,
    });

    const topPos = resolveFloatingPosition({
      buttonRect,
      viewport,
      targetRect: null,
      preferredSide: "left",
      preferredY: -50,
      margin: 16,
    });
    expect(topPos).toEqual({
      x: 16,
      y: 16,
      side: "left",
      repositioned: false,
    });
  });

  it("stays at preferred slot when target rect is far away", () => {
    const pos = resolveFloatingPosition({
      buttonRect,
      viewport,
      targetRect: { left: 100, top: 100, width: 120, height: 48 },
      preferredSide: "right",
      preferredY: 600,
      margin: 16,
      clearance: 16,
    });
    expect(pos.repositioned).toBe(false);
    expect(pos.side).toBe("right");
    expect(pos.y).toBe(600);
  });

  it("automatically repositions clear of an overlapping highlighted control (+16px clearance)", () => {
    // Target sits right where the bottom-right orb would be
    const targetRect = { left: 1180, top: 580, width: 90, height: 60 };
    const pos = resolveFloatingPosition({
      buttonRect,
      viewport,
      targetRect,
      preferredSide: "right",
      preferredY: 590,
      margin: 16,
      clearance: 16,
    });
    expect(pos.repositioned).toBe(true);
    expect(
      rectsOverlapWithClearance(
        { left: pos.x, top: pos.y, width: buttonRect.width, height: buttonRect.height },
        targetRect,
        16
      )
    ).toBe(false);
    // Must stay within viewport safe margins
    expect(pos.x).toBeGreaterThanOrEqual(16);
    expect(pos.x + buttonRect.width).toBeLessThanOrEqual(viewport.width - 16);
    expect(pos.y).toBeGreaterThanOrEqual(16);
    expect(pos.y + buttonRect.height).toBeLessThanOrEqual(viewport.height - 16);
  });
});

describe("15-language voice-assisted onboarding strings", () => {
  it("provides complete localized onboarding & permission copy for all 15 locales", () => {
    expect(LANGUAGE_REGISTRY.length).toBe(15);
    for (const entry of LANGUAGE_REGISTRY) {
      expect(entry.onboarding.step1Title.trim().length).toBeGreaterThan(0);
      expect(entry.onboarding.step2Title.trim().length).toBeGreaterThan(0);
      expect(entry.onboarding.step3Title.trim().length).toBeGreaterThan(0);
      expect(entry.onboarding.micExplain.trim().length).toBeGreaterThan(10);
      expect(entry.onboarding.privacyExplain.trim().length).toBeGreaterThan(10);
      expect(entry.onboarding.clockScopeExplain.trim().length).toBeGreaterThan(10);
      expect(entry.onboarding.spokenScript.trim().length).toBeGreaterThan(20);

      if (entry.tier === "experimental") {
        expect(entry.onboarding.draftLabel).toContain("Experimental");
      }
      if (entry.locale === "te-IN" || entry.locale === "hi-IN") {
        expect(entry.onboarding.draftLabel).toContain("Draft");
      }
    }
  });
});
