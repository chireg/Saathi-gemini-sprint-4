"""Cloud Run readiness tests: proxy-header IP extraction, rate-limit isolation,
Dockerfile/cloudrun.sh/.env.example static checks, and deployment env validation.
"""

from __future__ import annotations

from pathlib import Path
import re
import subprocess
from types import SimpleNamespace

import pytest

from app.config import Settings
from app.main import ConnectionGuard, _extract_client_ip


_REPO_ROOT = Path(__file__).resolve().parents[2]
_STRONG_SECRET = "staging-prod-hmac-secret-at-least-32-chars!"
_ISSUER_KEY = "staging-prod-issuer-key-24+chars!"
_FAKE_GEMINI_KEY = "AIzaSyTESTKEY0000000000000000000000"


class _FakeHeaders:
    def __init__(self, mapping: dict[str, str] | None = None) -> None:
        self._data = {k.lower(): v for k, v in (mapping or {}).items()}

    def get(self, key: str, default: str | None = None) -> str | None:
        return self._data.get(key.lower(), default)


def _fake_ws(
    *,
    headers: dict[str, str] | None = None,
    client_host: str | None = "169.254.169.126",
) -> object:
    client = SimpleNamespace(host=client_host) if client_host is not None else None
    return SimpleNamespace(headers=_FakeHeaders(headers), client=client)


def _parse_cloudrun_defaults(script_text: str) -> dict[str, str]:
    defaults: dict[str, str] = {}
    for match in re.finditer(
        r'^([A-Z0-9_]+)="\$\{\1:-([^}]*)\}"', script_text, flags=re.MULTILINE
    ):
        defaults[match.group(1)] = match.group(2)
    return defaults


def _parse_set_env_vars_keys(script_text: str) -> set[str]:
    keys: set[str] = set()
    for match in re.finditer(r'--set-env-vars="([^"]+)"', script_text):
        for entry in match.group(1).split(","):
            key, sep, _ = entry.partition("=")
            if sep and key.strip():
                keys.add(key.strip())
    return keys


# ---------------------------------------------------------------------------
# 1. Proxy-header IP extraction & ConnectionGuard rate-limit isolation
# ---------------------------------------------------------------------------


def test_extract_client_ip_honors_xff_when_trusted() -> None:
    ws = _fake_ws(
        headers={"X-Forwarded-For": "203.0.113.10, 10.0.0.2, 169.254.1.1"},
        client_host="10.0.0.1",
    )
    assert _extract_client_ip(ws, trust_proxy_headers=True) == "203.0.113.10"  # type: ignore[arg-type]

    ws_ipv6 = _fake_ws(
        headers={"X-Forwarded-For": "2001:db8::1, 10.0.0.2"},
        client_host="10.0.0.1",
    )
    assert _extract_client_ip(ws_ipv6, trust_proxy_headers=True) == "2001:db8::1"  # type: ignore[arg-type]


def test_extract_client_ip_ignores_xff_when_untrusted() -> None:
    ws = _fake_ws(
        headers={"X-Forwarded-For": "203.0.113.10, 10.0.0.2"},
        client_host="10.0.0.99",
    )
    assert _extract_client_ip(ws, trust_proxy_headers=False) == "10.0.0.99"  # type: ignore[arg-type]


def test_extract_client_ip_falls_back_on_invalid_or_missing_xff() -> None:
    ws_invalid = _fake_ws(
        headers={"X-Forwarded-For": "not-an-ip, 203.0.113.10"},
        client_host="10.0.0.5",
    )
    assert _extract_client_ip(ws_invalid, trust_proxy_headers=True) == "10.0.0.5"  # type: ignore[arg-type]

    ws_oversized = _fake_ws(
        headers={"X-Forwarded-For": "1" * 65},
        client_host="10.0.0.6",
    )
    assert _extract_client_ip(ws_oversized, trust_proxy_headers=True) == "10.0.0.6"  # type: ignore[arg-type]

    ws_none = _fake_ws(headers={}, client_host=None)
    assert _extract_client_ip(ws_none, trust_proxy_headers=True) == "unknown"  # type: ignore[arg-type]


def test_extract_client_ip_strips_control_chars() -> None:
    ws = _fake_ws(
        headers={"X-Forwarded-For": " 203.0.113.42\r\n, 10.0.0.1"},
        client_host="10.0.0.1",
    )
    assert _extract_client_ip(ws, trust_proxy_headers=True) == "203.0.113.42"  # type: ignore[arg-type]


@pytest.mark.asyncio
async def test_connection_guard_isolates_rate_limits_across_forwarded_ips() -> None:
    cfg = Settings(
        _env_file=None,
        SAATHI_AGENT_MODE="deterministic",
        MAX_CONN_PER_IP_PER_MIN=2,
        MAX_CONCURRENT_SESSIONS=10,
    )
    guard = ConnectionGuard(cfg)

    ws_client_a = _fake_ws(
        headers={"X-Forwarded-For": "198.51.100.1, 10.0.0.1"},
        client_host="169.254.169.126",
    )
    ws_client_b = _fake_ws(
        headers={"X-Forwarded-For": "198.51.100.2, 10.0.0.1"},
        client_host="169.254.169.126",
    )

    ip_a = _extract_client_ip(ws_client_a, trust_proxy_headers=True)  # type: ignore[arg-type]
    ip_b = _extract_client_ip(ws_client_b, trust_proxy_headers=True)  # type: ignore[arg-type]
    assert ip_a != ip_b

    assert await guard.try_acquire(ip_a) == (True, None)
    assert await guard.try_acquire(ip_a) == (True, None)
    assert await guard.try_acquire(ip_a) == (False, "rate_limited")

    # Distinct forwarded client behind the same proxy IP must not be throttled.
    assert await guard.try_acquire(ip_b) == (True, None)
    assert await guard.try_acquire(ip_b) == (True, None)
    assert await guard.try_acquire(ip_b) == (False, "rate_limited")


# ---------------------------------------------------------------------------
# 2. Dockerfile checks
# ---------------------------------------------------------------------------


def test_dockerfile_cloudrun_flags_and_auto_mode_default() -> None:
    dockerfile = (_REPO_ROOT / "Dockerfile").read_text(encoding="utf-8")
    for required in (
        "--proxy-headers",
        "--forwarded-allow-ips='*'",
        "--ws-ping-interval 30",
        "--ws-ping-timeout 20",
        "ALLOW_AUTO_MODE=false",
    ):
        assert required in dockerfile, f"Missing {required!r} in Dockerfile"


# ---------------------------------------------------------------------------
# 3. deploy/cloudrun.sh checks
# ---------------------------------------------------------------------------


def test_cloudrun_script_syntax_and_security_defaults() -> None:
    script_path = _REPO_ROOT / "deploy" / "cloudrun.sh"
    res = subprocess.run(
        ["bash", "-n", str(script_path)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 0, f"bash -n failed: {res.stderr}"

    text = script_path.read_text(encoding="utf-8")
    defaults = _parse_cloudrun_defaults(text)

    assert defaults.get("ALLOW_AUTO_MODE") == "false"
    assert defaults.get("GEMINI_LIVE_MODEL") == "gemini-live-1"
    assert defaults.get("PRIMARY_AGENT_MODEL") == "gemini-helium"
    assert defaults.get("MAX_CONCURRENT_SESSIONS") == "20"
    assert defaults.get("MAX_LIVE_SESSIONS_PER_DAY") == "50"
    assert "CLOUD_RUN_SERVICE_ACCOUNT" in defaults
    assert defaults.get("CLOUD_RUN_SERVICE_ACCOUNT") == ""
    assert defaults.get("ENABLE_SESSION_RESUMPTION") == "true"
    assert defaults.get("TRUST_PROXY_HEADERS") == "true"
    assert "TOKEN_ISSUER_SECRET_NAME" in defaults

    # Provisions and mounts SAATHI_TOKEN_ISSUER_KEY when AUTH_REQUIRED=true.
    assert 'ensure_secret "${TOKEN_ISSUER_SECRET_NAME}"' in text
    assert 'SAATHI_TOKEN_ISSUER_KEY=${TOKEN_ISSUER_SECRET_NAME}:latest' in text

    # Grants Secret Manager accessor role to runtime service account (or default compute SA).
    assert "resolve_runtime_sa()" in text
    assert "grant_secret_access()" in text
    assert 'grant_secret_access "${name}"' in text
    assert "-compute@developer.gserviceaccount.com" in text
    assert "gcloud projects describe" in text
    assert "roles/secretmanager.secretAccessor" in text
    assert "gcloud secrets add-iam-policy-binding" in text

    # Cloud Run session/runtime flags required across deploy functions.
    for flag in (
        "--session-affinity",
        "--cpu-boost",
        "--min-instances=",
        "--max-instances=",
        "--memory=",
        "--cpu=",
        '${CLOUD_RUN_SERVICE_ACCOUNT:+--service-account="${CLOUD_RUN_SERVICE_ACCOUNT}"}',
    ):
        assert flag in text, f"Missing {flag!r} in deploy/cloudrun.sh"
        assert text.count(flag) >= 3, (
            f"Expected {flag!r} in deploy_gemini_live, deploy_deterministic, and deploy_canary"
        )

    # All three deploy functions emit model & quota env vars explicitly.
    set_env_blocks = re.findall(r'--set-env-vars="([^"]+)"', text)
    assert len(set_env_blocks) == 3
    for block in set_env_blocks:
        for key in (
            "PRIMARY_AGENT_MODEL=${PRIMARY_AGENT_MODEL}",
            "MAX_CONCURRENT_SESSIONS=${MAX_CONCURRENT_SESSIONS}",
            "MAX_LIVE_SESSIONS_PER_DAY=${MAX_LIVE_SESSIONS_PER_DAY}",
        ):
            assert key in block, f"Missing {key!r} in --set-env-vars block: {block}"


def _run_validate_deploy_env(**env_overrides: str) -> subprocess.CompletedProcess[str]:
    script_path = _REPO_ROOT / "deploy" / "cloudrun.sh"
    script_text = script_path.read_text(encoding="utf-8")
    # Load definitions without executing the trailing CLI dispatch `case` block.
    prefix = script_text.split('\ncase "${1:-}" in\n', 1)[0]
    cmd = f"{prefix}\nvalidate_deploy_env\n"
    import os

    env = dict(os.environ)
    env.update(env_overrides)
    return subprocess.run(
        ["bash", "-c", cmd],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def test_validate_deploy_env_rejects_placeholder_origin_in_production() -> None:
    res = _run_validate_deploy_env(
        SAATHI_ENV="production",
        AUTH_REQUIRED="true",
        ALLOWED_ORIGINS="https://YOUR_DOMAIN",
        SAATHI_AGENT_MODE="gemini_live",
        CONCURRENCY="5",
    )
    assert res.returncode == 1
    assert "ALLOWED_ORIGINS" in res.stderr
    assert "https://YOUR_DOMAIN" in res.stderr


def test_validate_deploy_env_warns_placeholder_in_staging_and_high_live_concurrency() -> None:
    res_staging = _run_validate_deploy_env(
        SAATHI_ENV="staging",
        AUTH_REQUIRED="true",
        ALLOWED_ORIGINS="https://YOUR_DOMAIN",
        SAATHI_AGENT_MODE="gemini_live",
        CONCURRENCY="15",
    )
    assert res_staging.returncode == 0
    assert "Warning: ALLOWED_ORIGINS" in res_staging.stderr
    assert "CONCURRENCY=15" in res_staging.stderr
    assert "5 concurrent sessions" in res_staging.stderr
    assert "100 concurrent" in res_staging.stderr

    res_low = _run_validate_deploy_env(
        SAATHI_ENV="production",
        AUTH_REQUIRED="true",
        ALLOWED_ORIGINS="https://saathi.example.com",
        SAATHI_AGENT_MODE="gemini_live",
        CONCURRENCY="5",
    )
    assert res_low.returncode == 0
    assert "CONCURRENCY=" not in res_low.stderr

    res_det = _run_validate_deploy_env(
        SAATHI_ENV="production",
        AUTH_REQUIRED="true",
        ALLOWED_ORIGINS="https://saathi.example.com",
        SAATHI_AGENT_MODE="deterministic",
        CONCURRENCY="15",
    )
    assert res_det.returncode == 0
    assert "CONCURRENCY=" not in res_det.stderr


@pytest.mark.parametrize("env_name", ["staging", "production"])
def test_settings_with_cloudrun_emitted_env_vars_pass_validation(env_name: str) -> None:
    script_text = (_REPO_ROOT / "deploy" / "cloudrun.sh").read_text(encoding="utf-8")
    defaults = _parse_cloudrun_defaults(script_text)
    emitted_keys = _parse_set_env_vars_keys(script_text)

    expected_keys = {
        "SAATHI_ENV",
        "ALLOW_AUTO_MODE",
        "AUTH_REQUIRED",
        "GEMINI_LIVE_MODEL",
        "PRIMARY_AGENT_MODEL",
        "MAX_CONCURRENT_SESSIONS",
        "MAX_LIVE_SESSIONS_PER_DAY",
        "SAATHI_AGENT_MODE",
        "ALLOW_FIXTURE_MODE",
        "ALLOWED_ORIGINS",
        "ENABLE_SESSION_RESUMPTION",
        "TRUST_PROXY_HEADERS",
    }
    assert expected_keys.issubset(emitted_keys)

    cfg = Settings(
        _env_file=None,
        SAATHI_ENV=env_name,
        ALLOW_AUTO_MODE=defaults["ALLOW_AUTO_MODE"],
        AUTH_REQUIRED="true",
        AUTH_SECRET=_STRONG_SECRET,
        SAATHI_TOKEN_ISSUER_KEY=_ISSUER_KEY,
        GEMINI_API_KEY=_FAKE_GEMINI_KEY,
        GEMINI_LIVE_MODEL=defaults["GEMINI_LIVE_MODEL"],
        PRIMARY_AGENT_MODEL=defaults["PRIMARY_AGENT_MODEL"],
        MAX_CONCURRENT_SESSIONS=defaults["MAX_CONCURRENT_SESSIONS"],
        MAX_LIVE_SESSIONS_PER_DAY=defaults["MAX_LIVE_SESSIONS_PER_DAY"],
        SAATHI_AGENT_MODE="gemini_live",
        ALLOW_FIXTURE_MODE="false",
        ALLOWED_ORIGINS="https://saathi.example.com",
        ENABLE_SESSION_RESUMPTION=defaults["ENABLE_SESSION_RESUMPTION"],
        TRUST_PROXY_HEADERS=defaults["TRUST_PROXY_HEADERS"],
    )
    cfg.validate_deployment_config()
    assert cfg.gemini_live_model == "gemini-live-1"
    assert cfg.primary_agent_model == "gemini-helium"
    assert cfg.max_concurrent_sessions == 20
    assert cfg.max_live_sessions_per_day == 50
    assert cfg.allow_auto_mode is False
    assert cfg.enable_session_resumption is True
    assert cfg.trust_proxy_headers is True


# ---------------------------------------------------------------------------
# 4. .env.example checks
# ---------------------------------------------------------------------------


def test_env_example_contains_expected_gemini_live_and_proxy_defaults() -> None:
    env_example = (_REPO_ROOT / ".env.example").read_text(encoding="utf-8")
    lines = {line.strip() for line in env_example.splitlines() if line.strip() and not line.strip().startswith("#")}
    assert "GEMINI_LIVE_MODEL=gemini-live-1" in lines
    assert "ENABLE_SESSION_RESUMPTION=true" in lines
    assert "TRUST_PROXY_HEADERS=true" in lines
