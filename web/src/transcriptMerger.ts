export interface MergeResult {
  text: string;
  changed: boolean;
}

export const AUDIO_INTERRUPTING_CLEAR_REASONS: ReadonlySet<string> = new Set([
  "barge_in",
  "user_stop",
  "user_pause",
  "language_change",
  "privacy_blocked",
  "goal_change",
  "permission_revoked",
  "screen_locked",
  "session_closed",
  "narration_cancelled",
  "handoff_to_guide",
  "mode_switch",
  "action_completed_obsolete_audio",
  "auto_loop_stopped",
]);

export function shouldInterruptAudioForClearReason(reason: string): boolean {
  return AUDIO_INTERRUPTING_CLEAR_REASONS.has(reason);
}

function normalizeText(raw: string): string {
  return raw.replace(/\s+/g, " ").trim();
}

function isWordPrefix(shorter: readonly string[], longer: readonly string[]): boolean {
  if (shorter.length === 0 || shorter.length > longer.length) return false;
  for (let i = 0; i < shorter.length; i++) {
    if (shorter[i].toLowerCase() !== longer[i].toLowerCase()) {
      return false;
    }
  }
  return true;
}

function findTokenOverlap(prevTokens: readonly string[], incomingTokens: readonly string[]): number {
  const maxOverlap = Math.min(prevTokens.length, incomingTokens.length);
  for (let overlap = maxOverlap; overlap > 0; overlap--) {
    let matched = true;
    for (let i = 0; i < overlap; i++) {
      if (
        prevTokens[prevTokens.length - overlap + i].toLowerCase() !==
        incomingTokens[i].toLowerCase()
      ) {
        matched = false;
        break;
      }
    }
    if (matched) return overlap;
  }
  return 0;
}

/**
 * Merges streaming transcript updates for a single speaker turn without
 * duplicating cumulative prefixes, overlapping boundaries, or identical chunks.
 */
export class TranscriptStreamMerger {
  private buffer = "";

  ingest(chunk: string, isFinal = false): MergeResult {
    const incoming = normalizeText(chunk);
    if (incoming === "") {
      const snapshot = this.buffer;
      if (isFinal) {
        this.buffer = "";
      }
      return { text: snapshot, changed: false };
    }

    const prev = this.buffer;
    let next: string;

    if (prev === "") {
      next = incoming;
    } else if (incoming === prev) {
      next = prev;
    } else if (
      incoming.startsWith(prev) ||
      incoming.toLowerCase().startsWith(prev.toLowerCase())
    ) {
      next = incoming;
    } else {
      const prevTokens = prev.split(" ");
      const incomingTokens = incoming.split(" ");

      if (isWordPrefix(incomingTokens, prevTokens)) {
        next = prev;
      } else {
        const overlap = findTokenOverlap(prevTokens, incomingTokens);
        if (overlap > 0) {
          const tail = incomingTokens.slice(overlap);
          next = tail.length === 0 ? prev : `${prev} ${tail.join(" ")}`;
        } else if (/^[,.;:!?]/.test(incoming)) {
          next = `${prev}${incoming}`;
        } else {
          next = `${prev} ${incoming}`;
        }
      }
    }

    const changed = next !== prev;
    this.buffer = isFinal ? "" : next;
    return { text: next, changed };
  }

  reset(): void {
    this.buffer = "";
  }

  currentText(): string {
    return this.buffer;
  }
}
