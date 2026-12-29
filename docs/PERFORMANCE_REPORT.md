# Saathi Backend Performance & Load Benchmark Report

> **Generated**: 2026-12-28 18:14:47 IST
> **Platform**: Darwin arm64 · Python 3.12.16
> **Inference Mode**: Local deterministic / mocked upstream (`0` paid API calls)
> **Agent Runtime**: `app.agent.runtime.GenericAgentRuntime`

## Workload Per Virtual Client

Each concurrent client executes a full multi-turn Protocol v2 session **plus reconnect**:
1. Connect `WS /ws?userId=load_u_<i>`
2. `voice_config` (`Fola`, `en-IN`) → `session_state(CONNECTED)`
3. `task_intent` (`"Turn on Wi-Fi"`) → `session_state(WAITING_FOR_USER)`
4. `screen_observation` (Wi-Fi switch OFF) → `agent_guidance`
5. `interrupt` (`barge_in`) → `state(listening)`
6. `privacy_state(active=True, reason="pin_otp_detected")` → `PRIVACY_RESTRICTED` + `PRIVACY_PIN_OTP`
7. Safe `screen_observation` while private (verified suppressed)
8. `privacy_state(active=False, userConfirmedResume=True)` → `CONNECTED`
9. `stop` → `stopped`, disconnect
10. **Reconnect** with same `userId` → `task_intent` + `screen_observation` → `agent_guidance` → `stop`

## Measured Results (10 / 50 / 100 Concurrent WebSocket Sessions)

| Concurrency | Succeeded / Total | Error Rate | Elapsed (s) | Throughput (msgs/s) | p50 Latency (ms) | p95 Latency (ms) | Max Latency (ms) | Peak RSS (MB) | Privacy Pauses |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **10** | 10 / 10 | 0.00% | 0.038 | 11066.3 | 1.79 | 3.79 | 5.03 | 62.20 | 10 |
| **50** | 50 / 50 | 0.00% | 0.135 | 15594.4 | 7.47 | 16.22 | 19.60 | 76.58 | 50 |
| **100** | 100 / 100 | 0.00% | 0.252 | 16648.9 | 14.42 | 32.63 | 39.94 | 91.69 | 100 |

## Server Routing & Error Breakdown

| Concurrency | Messages Sent | Messages Received | Routing Levels | Error Counts |
|---:|---:|---:|---|---|
| 10 | 110 | 310 | L0:20 | PRIVACY_PIN_OTP:10 |
| 50 | 550 | 1550 | L0:100 | PRIVACY_PIN_OTP:50 |
| 100 | 1100 | 3100 | L0:200 | PRIVACY_PIN_OTP:100 |

## Observed Bottlenecks & Scaling Notes

- **Single-process event loop**: All 10/50/100 WS sessions and the benchmark clients share the same Python process and localhost loopback; real production deployments isolate clients across network links and Cloud Run instances.
- **In-memory quota & metrics state**: `UserQuotaGuard`, `ConnectionGuard`, and `MetricsRegistry` are process-local. Multi-instance horizontal scaling should back per-user session ownership and rate limits with Redis or a shared store.
- **Upstream model latency not included**: Cloud Gemini calls (L1/L2/L3) dominate wall-clock latency in live mode; L0 local matching keeps local frame handling in the sub-millisecond to low-millisecond range.
- **Zero-PII telemetry**: All metrics recorded above exclude user IDs, raw text, transcripts, audio bytes, and API keys.
