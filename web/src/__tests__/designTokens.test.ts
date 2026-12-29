import { describe, expect, it } from "vitest";

async function readCssFile(relPath: string): Promise<string> {
  const fsId: string = "node:fs";
  const urlId: string = "node:url";
  const fsMod = (await import(/* @vite-ignore */ fsId)) as {
    readFileSync: (p: string, enc: string) => string;
  };
  const urlMod = (await import(/* @vite-ignore */ urlId)) as {
    fileURLToPath: (u: URL) => string;
  };
  const fileUrl = new URL(relPath, import.meta.url);
  return fsMod.readFileSync(urlMod.fileURLToPath(fileUrl), "utf8");
}

describe("Concept 4 design tokens (Daylight Mist / Nocturnal Mist) & accessibility guardrails", () => {
  it("defines exact Daylight Mist light palette and frosted glass tokens", async () => {
    const tokens = await readCssFile("../styles/tokens.css");
    expect(tokens).toContain('[data-theme="light"]');
    expect(tokens).toContain("--bg: #F4F9F8");
    expect(tokens).toContain("--bg-b: #FAF7F1");
    expect(tokens).toContain("--bg-c: #EFF5F4");
    expect(tokens).toContain("rgba(255, 255, 255, 0.78)");
    expect(tokens).toContain("blur(26px) saturate(185%)");
    expect(tokens).toContain("--primary: #0E5A58");
    expect(tokens).toContain("--amber: #D97706");
    expect(tokens).toContain("--text: #142221");
    expect(tokens).toContain("--text-muted: #4A5D5B");
  });

  it("defines exact Nocturnal Mist dark palette for manual toggle and OS preference", async () => {
    const tokens = await readCssFile("../styles/tokens.css");
    expect(tokens).toContain('[data-theme="dark"]');
    expect(tokens).toContain("@media (prefers-color-scheme: dark)");
    expect(tokens).toContain("--bg: #0B1212");
    expect(tokens).toContain("--bg-b: #101716");
    expect(tokens).toContain("--bg-c: #0D1515");
    expect(tokens).toContain("rgba(22, 32, 31, 0.74)");
    expect(tokens).toContain("--glass-bevel: rgba(255, 255, 255, 0.18)");
    expect(tokens).toContain("--primary: #66C7BF");
    expect(tokens).toContain("--primary-text: #091816");
    expect(tokens).toContain("--amber: #F5B041");
    expect(tokens).toContain("--text: #F2F5F4");
    expect(tokens).toContain("--text-muted: #A9B8B4");
  });

  it("includes 48px+ touch target token, 100/150/200 font scaling, and reduced motion", async () => {
    const tokens = await readCssFile("../styles/tokens.css");
    expect(tokens).toContain("--touch-min: 48px");
    expect(tokens).toContain('[data-font-scale="100"]');
    expect(tokens).toContain('[data-font-scale="150"]');
    expect(tokens).toContain('[data-font-scale="200"]');
    expect(tokens).toContain("@media (prefers-reduced-motion: reduce)");
    expect(tokens).toContain('[data-reduced-motion="true"]');
  });

  it("uses liquid-glass backdrop blur and shimmer skeletons without generic purple gradients", async () => {
    const styles = await readCssFile("../styles.css");
    expect(styles.toLowerCase()).toContain("backdrop-filter");
    expect(styles).toContain("@keyframes shimmer");
    expect(styles).toContain(".skeleton-bar");
    expect(styles).toContain(".skeleton-pill");
    expect(styles).toContain(".skeleton-halo");
    expect(styles.toLowerCase()).not.toContain("#7c3aed");
    expect(styles.toLowerCase()).not.toContain("#8b5cf6");
    expect(styles.toLowerCase()).not.toContain("#6366f1");
  });
});
