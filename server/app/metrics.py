"""Zero-PII, thread-safe observability metrics registry for Saathi.

Never stores user IDs, raw text, transcripts, audio, labels, or API keys.
"""

from __future__ import annotations

from collections import defaultdict, deque
import math
import re
import threading
import time
from typing import Deque, Sequence


_SAFE_KEY_RE = re.compile(r"^[A-Za-z0-9_.:>-]{1,96}$")


def compute_percentile(values: Sequence[float], pct: float) -> float:
    """Compute linear-interpolated percentile (0..100) for a sequence of floats."""
    if not values:
        return 0.0
    ordered = sorted(values)
    if len(ordered) == 1:
        return float(ordered[0])
    clamped = max(0.0, min(100.0, float(pct)))
    rank = (clamped / 100.0) * (len(ordered) - 1)
    lo = math.floor(rank)
    hi = math.ceil(rank)
    if lo == hi:
        return float(ordered[lo])
    frac = rank - lo
    return float(ordered[lo] + (ordered[hi] - ordered[lo]) * frac)


def _safe_metric_key(raw: str, fallback: str = "UNKNOWN") -> str:
    cleaned = raw.strip()
    if _SAFE_KEY_RE.fullmatch(cleaned):
        return cleaned
    return fallback


class MetricsRegistry:
    """Thread-safe aggregate metrics registry containing zero PII."""

    def __init__(self, *, latency_window: int = 10_000) -> None:
        self._lock = threading.Lock()
        self._started_at = time.time()
        self._latency_window = max(64, int(latency_window))
        self._active_sessions = 0
        self._total_sessions = 0
        self._state_transitions: dict[str, int] = defaultdict(int)
        self._routing_levels: dict[int, int] = {0: 0, 1: 0, 2: 0, 3: 0}
        self._latencies_ms: Deque[float] = deque(maxlen=self._latency_window)
        self._total_estimated_cost_usd = 0.0
        self._task_count = 0
        self._error_counts: dict[str, int] = defaultdict(int)
        self._messages_processed = 0
        self._privacy_pauses = 0
        self._duplicate_rejections = 0
        self._rate_limit_rejections = 0

    def session_started(self) -> None:
        with self._lock:
            self._active_sessions += 1
            self._total_sessions += 1

    def session_ended(self) -> None:
        with self._lock:
            if self._active_sessions > 0:
                self._active_sessions -= 1

    def record_transition(self, from_phase: str, to_phase: str) -> None:
        key = f"{_safe_metric_key(from_phase)}->{_safe_metric_key(to_phase)}"
        with self._lock:
            self._state_transitions[key] += 1

    def record_routing(
        self,
        level: int,
        latency_ms: float = 0.0,
        cost_usd: float = 0.0,
    ) -> None:
        clamped_level = int(level)
        if clamped_level not in (0, 1, 2, 3):
            clamped_level = 0
        safe_latency = max(0.0, float(latency_ms)) if math.isfinite(latency_ms) else 0.0
        safe_cost = max(0.0, float(cost_usd)) if math.isfinite(cost_usd) else 0.0
        with self._lock:
            self._routing_levels[clamped_level] += 1
            self._latencies_ms.append(safe_latency)
            self._total_estimated_cost_usd += safe_cost

    def record_task_completed(self, cost_usd: float = 0.0) -> None:
        safe_cost = max(0.0, float(cost_usd)) if math.isfinite(cost_usd) else 0.0
        with self._lock:
            self._task_count += 1
            self._total_estimated_cost_usd += safe_cost

    def record_error(self, diagnostic_code: str) -> None:
        key = _safe_metric_key(diagnostic_code, "INTERNAL_ERROR")
        with self._lock:
            self._error_counts[key] += 1

    def record_message(self) -> None:
        with self._lock:
            self._messages_processed += 1

    def record_privacy_pause(self) -> None:
        with self._lock:
            self._privacy_pauses += 1

    def record_duplicate_rejection(self) -> None:
        with self._lock:
            self._duplicate_rejections += 1

    def record_rate_limit_rejection(self) -> None:
        with self._lock:
            self._rate_limit_rejections += 1

    def snapshot(self) -> dict[str, object]:
        """Return a JSON-serializable, zero-PII snapshot for ``GET /api/metrics``."""
        with self._lock:
            samples = list(self._latencies_ms)
            p50 = round(compute_percentile(samples, 50.0), 3)
            p95 = round(compute_percentile(samples, 95.0), 3)
            avg_cost = (
                round(self._total_estimated_cost_usd / self._task_count, 6)
                if self._task_count > 0
                else 0.0
            )
            return {
                "uptimeSeconds": round(max(0.0, time.time() - self._started_at), 2),
                "activeSessions": self._active_sessions,
                "totalSessions": self._total_sessions,
                "messagesProcessed": self._messages_processed,
                "stateTransitions": dict(sorted(self._state_transitions.items())),
                "routingLevels": {
                    f"L{k}": v for k, v in sorted(self._routing_levels.items())
                },
                "stepLatencyMs": {
                    "count": len(samples),
                    "p50": p50,
                    "p95": p95,
                },
                "estimatedCostUsd": {
                    "total": round(self._total_estimated_cost_usd, 6),
                    "perTask": avg_cost,
                    "completedTasks": self._task_count,
                },
                "errorCounts": dict(sorted(self._error_counts.items())),
                "privacyPauses": self._privacy_pauses,
                "duplicateRejections": self._duplicate_rejections,
                "rateLimitRejections": self._rate_limit_rejections,
            }

    def reset(self) -> None:
        with self._lock:
            self._started_at = time.time()
            self._active_sessions = 0
            self._total_sessions = 0
            self._state_transitions.clear()
            self._routing_levels = {0: 0, 1: 0, 2: 0, 3: 0}
            self._latencies_ms.clear()
            self._total_estimated_cost_usd = 0.0
            self._task_count = 0
            self._error_counts.clear()
            self._messages_processed = 0
            self._privacy_pauses = 0
            self._duplicate_rejections = 0
            self._rate_limit_rejections = 0
