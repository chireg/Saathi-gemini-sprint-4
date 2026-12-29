/**
 * Single configuration point for the Saathi Landing Page demo video.
 *
 * Set `SAATHI_DEMO_YOUTUBE_URL` to any standard YouTube link
 * (`youtube.com/watch?v=...`, `youtu.be/...`, `youtube.com/shorts/...`, or
 * `youtube.com/embed/...`) to switch the landing page placeholder to a live
 * privacy-enhanced embed (`youtube-nocookie.com`).
 */
export const SAATHI_DEMO_YOUTUBE_URL: string | null =
  "https://youtu.be/44IzuEQLg98";

const YOUTUBE_ID_RE = /^[A-Za-z0-9_-]{11}$/;

/** Extracts a strictly validated 11-character YouTube video ID, or null. */
export function extractYouTubeVideoId(
  rawUrl: string | null | undefined
): string | null {
  if (!rawUrl || typeof rawUrl !== "string") return null;
  const trimmed = rawUrl.trim();
  if (!trimmed) return null;

  let parsed: URL;
  try {
    parsed = new URL(trimmed);
  } catch {
    return null;
  }

  if (parsed.protocol !== "https:" && parsed.protocol !== "http:") {
    return null;
  }

  const host = parsed.hostname.toLowerCase().replace(/^www\./, "");
  let candidate: string | null = null;

  if (host === "youtu.be") {
    candidate = parsed.pathname.split("/").filter(Boolean)[0] ?? null;
  } else if (
    host === "youtube.com" ||
    host === "m.youtube.com" ||
    host === "youtube-nocookie.com"
  ) {
    const parts = parsed.pathname.split("/").filter(Boolean);
    if (parts[0] === "watch") {
      candidate = parsed.searchParams.get("v");
    } else if (
      (parts[0] === "embed" || parts[0] === "shorts" || parts[0] === "live") &&
      parts[1]
    ) {
      candidate = parts[1];
    }
  }

  return candidate && YOUTUBE_ID_RE.test(candidate) ? candidate : null;
}

/** Returns a privacy-enhanced YouTube embed URL, or null if invalid/unset. */
export function extractYouTubeEmbedUrl(
  rawUrl: string | null | undefined
): string | null {
  const id = extractYouTubeVideoId(rawUrl);
  if (!id) return null;
  return `https://www.youtube-nocookie.com/embed/${id}?rel=0`;
}
