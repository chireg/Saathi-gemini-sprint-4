"""Server configuration loaded via pydantic-settings.

GEMINI_API_KEY is strictly server-side and MUST NEVER be logged or returned
to clients.
"""

from __future__ import annotations

from functools import lru_cache
import secrets
from typing import Literal

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


AgentModeConfig = Literal["auto", "deterministic", "gemini_live", "fixture"]
SaathiEnv = Literal["local", "staging", "production"]


def _generate_ephemeral_secret() -> SecretStr:
    return SecretStr(secrets.token_urlsafe(32))


class Settings(BaseSettings):
    """Runtime settings for the Saathi server."""

    model_config = SettingsConfigDict(
        env_file=("../.env", ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    saathi_env: SaathiEnv = Field(default="local", alias="SAATHI_ENV")
    allow_auto_mode: bool = Field(default=True, alias="ALLOW_AUTO_MODE")
    gemini_api_key: SecretStr | None = Field(default=None, alias="GEMINI_API_KEY")
    gemini_live_model: str = Field(default="gemini-live-1", alias="GEMINI_LIVE_MODEL")
    primary_agent_model: str = Field(
        default="gemini-helium", alias="PRIMARY_AGENT_MODEL"
    )
    evaluator_model: str = Field(
        default="gemini-4-carbon", alias="EVALUATOR_MODEL"
    )
    optional_tiebreaker_model: str = Field(
        default="gemini-4-neon", alias="OPTIONAL_TIEBREAKER_MODEL"
    )
    saathi_agent_mode: AgentModeConfig = Field(
        default="deterministic", alias="SAATHI_AGENT_MODE"
    )
    allow_fixture_mode: bool = Field(default=False, alias="ALLOW_FIXTURE_MODE")
    allowed_origins: str = Field(
        default="http://localhost:8080,http://localhost:5173",
        alias="ALLOWED_ORIGINS",
    )
    auth_required: bool = Field(default=False, alias="AUTH_REQUIRED")
    auth_secret: SecretStr = Field(
        default_factory=_generate_ephemeral_secret, alias="AUTH_SECRET"
    )
    auth_secret_explicit: bool = Field(default=False, exclude=True)
    token_issuer_key: SecretStr | None = Field(
        default=None, alias="SAATHI_TOKEN_ISSUER_KEY"
    )
    auth_token_ttl_seconds: int = Field(
        default=1800, ge=60, le=86400, alias="AUTH_TOKEN_TTL_SECONDS"
    )
    auth_oidc_audience: str | None = Field(
        default=None, alias="AUTH_OIDC_AUDIENCE"
    )
    max_sessions_per_user: int = Field(
        default=1, ge=1, le=50, alias="MAX_SESSIONS_PER_USER"
    )
    per_user_rate_limit_per_min: int = Field(
        default=60, ge=1, le=10000, alias="PER_USER_RATE_LIMIT_PER_MIN"
    )
    default_voice_id: str = Field(default="Fola", alias="DEFAULT_VOICE_ID")
    graceful_shutdown_timeout_seconds: float = Field(
        default=5.0, ge=0.1, le=60.0, alias="GRACEFUL_SHUTDOWN_TIMEOUT_SECONDS"
    )
    heartbeat_interval_seconds: float = Field(
        default=30.0, ge=1.0, le=300.0, alias="HEARTBEAT_INTERVAL_SECONDS"
    )
    max_session_seconds: int = Field(default=900, ge=10, le=3600, alias="MAX_SESSION_SECONDS")
    idle_timeout_seconds: int = Field(default=120, ge=5, le=1800, alias="IDLE_TIMEOUT_SECONDS")
    max_concurrent_sessions: int = Field(
        default=20, ge=1, le=500, alias="MAX_CONCURRENT_SESSIONS"
    )
    max_conn_per_ip_per_min: int = Field(
        default=30, ge=1, le=600, alias="MAX_CONN_PER_IP_PER_MIN"
    )
    max_live_sessions_per_day: int = Field(
        default=50, ge=1, le=10000, alias="MAX_LIVE_SESSIONS_PER_DAY"
    )
    max_json_bytes: int = Field(default=32_768, ge=1024, le=131_072)
    max_audio_bytes: int = Field(default=65_536, ge=1024, le=262_144)
    highlight_timeout_seconds: float = Field(default=1.5, ge=0.05, le=10.0)
    guide_inactivity_seconds: float = Field(default=18.0, ge=0.05, le=120.0)
    enable_session_resumption: bool = Field(
        default=True, alias="ENABLE_SESSION_RESUMPTION"
    )
    trust_proxy_headers: bool = Field(
        default=True, alias="TRUST_PROXY_HEADERS"
    )
    enable_task_state_manager: bool = Field(
        default=True, alias="SAATHI_ENABLE_TASK_STATE_MANAGER"
    )
    enable_milestone_narration: bool = Field(
        default=True, alias="SAATHI_ENABLE_MILESTONE_NARRATION"
    )
    enable_shared_target_resolver: bool = Field(
        default=True, alias="SAATHI_ENABLE_SHARED_TARGET_RESOLVER"
    )
    enable_human_intervention_commands: bool = Field(
        default=True, alias="SAATHI_ENABLE_HUMAN_INTERVENTION_COMMANDS"
    )
    enable_versioned_audio_framing: bool = Field(
        default=True, alias="SAATHI_ENABLE_VERSIONED_AUDIO_FRAMING"
    )
    enable_time_bounded_audio: bool = Field(
        default=True, alias="SAATHI_ENABLE_TIME_BOUNDED_AUDIO"
    )
    enable_step_narration: bool = Field(
        default=True, alias="SAATHI_ENABLE_STEP_NARRATION"
    )
    queue_maxsize: int = Field(default=128, ge=4, le=1024)
    audio_queue_maxsize: int = Field(default=96, ge=4, le=256)
    host: str = Field(default="0.0.0.0")
    port: int = Field(default=8080, ge=1, le=65535)

    @model_validator(mode="before")
    @classmethod
    def _track_explicit_auth_secret(cls, data: object) -> object:
        if not isinstance(data, dict):
            return data
        raw_val: object = None
        for key, val in data.items():
            if isinstance(key, str) and key.lower() == "auth_secret":
                raw_val = val
                break
        if isinstance(raw_val, SecretStr):
            explicit = bool(raw_val.get_secret_value().strip())
        elif isinstance(raw_val, str):
            explicit = bool(raw_val.strip())
        else:
            explicit = False
        updated = dict(data)
        updated["auth_secret_explicit"] = explicit
        return updated

    @field_validator("auth_secret", mode="before")
    @classmethod
    def _ensure_non_empty_auth_secret(cls, value: object) -> object:
        if value is None:
            return _generate_ephemeral_secret()
        if isinstance(value, str) and not value.strip():
            return _generate_ephemeral_secret()
        if isinstance(value, SecretStr) and not value.get_secret_value().strip():
            return _generate_ephemeral_secret()
        return value

    @field_validator("auth_oidc_audience", mode="before")
    @classmethod
    def _normalize_auth_oidc_audience(cls, value: object) -> object:
        if isinstance(value, str):
            cleaned = value.strip()
            return cleaned or None
        return value

    def raw_auth_secret(self) -> str:
        return self.auth_secret.get_secret_value()

    def raw_token_issuer_key(self) -> str | None:
        if self.token_issuer_key is None:
            return None
        raw = self.token_issuer_key.get_secret_value().strip()
        return raw or None

    def validate_deployment_config(self) -> None:
        """Fail fast on insecure or incomplete staging/production settings."""
        if self.saathi_env not in ("staging", "production"):
            return

        if self.allow_fixture_mode:
            raise ValueError(
                f"ALLOW_FIXTURE_MODE must be false in {self.saathi_env}."
            )

        if self.saathi_env == "production" and not self.auth_required:
            raise ValueError("AUTH_REQUIRED must be true in production.")

        if self.auth_required:
            if not self.auth_secret_explicit:
                raise ValueError(
                    f"AUTH_SECRET must be explicitly configured in {self.saathi_env} when AUTH_REQUIRED=true."
                )
            if len(self.raw_auth_secret().strip()) < 32:
                raise ValueError(
                    f"AUTH_SECRET must be at least 32 characters in {self.saathi_env}."
                )
            issuer_key = self.raw_token_issuer_key()
            if not issuer_key:
                raise ValueError(
                    f"SAATHI_TOKEN_ISSUER_KEY must be explicitly configured in {self.saathi_env} when AUTH_REQUIRED=true."
                )
            if len(issuer_key) < 24:
                raise ValueError(
                    f"SAATHI_TOKEN_ISSUER_KEY must be at least 24 characters in {self.saathi_env}."
                )

        if (
            self.saathi_agent_mode == "gemini_live"
            and not self.has_real_gemini_key()
        ):
            raise ValueError(
                f"GEMINI_API_KEY must be configured in {self.saathi_env} when SAATHI_AGENT_MODE=gemini_live."
            )

        origins = self.get_allowed_origins()
        if not origins:
            raise ValueError(
                f"ALLOWED_ORIGINS must not be empty in {self.saathi_env}."
            )
        if "*" in origins:
            raise ValueError(
                f"ALLOWED_ORIGINS must not contain '*' in {self.saathi_env}."
            )
        if self.saathi_env == "production":
            for origin in origins:
                lowered = origin.lower()
                if "localhost" in lowered or "127.0.0.1" in lowered:
                    raise ValueError(
                        "ALLOWED_ORIGINS must not contain localhost or 127.0.0.1 in production."
                    )

    def get_allowed_origins(self) -> set[str]:
        return {
            origin.strip().rstrip("/")
            for origin in self.allowed_origins.split(",")
            if origin.strip()
        }

    def has_real_gemini_key(self) -> bool:
        if self.gemini_api_key is None:
            return False
        raw = self.gemini_api_key.get_secret_value().strip()
        if not raw:
            return False
        placeholders = {
            "your_gemini_api_key_here",
            "placeholder",
            "changeme",
            "replace_me",
        }
        return raw.lower() not in placeholders

    def raw_gemini_api_key(self) -> str | None:
        if not self.has_real_gemini_key() or self.gemini_api_key is None:
            return None
        return self.gemini_api_key.get_secret_value().strip()

    def resolve_mode(
        self, requested: Literal["auto", "deterministic", "gemini_live"] = "auto"
    ) -> Literal["gemini_live", "deterministic", "fixture"]:
        """Resolve effective agent mode safely without ever exposing secrets."""
        if self.saathi_agent_mode == "fixture":
            if not self.allow_fixture_mode:
                return "deterministic"
            return "fixture"

        if requested == "deterministic":
            return "deterministic"
        if requested == "gemini_live":
            if self.has_real_gemini_key():
                return "gemini_live"
            return "deterministic"

        # requested == "auto"
        if self.saathi_agent_mode == "gemini_live" and self.has_real_gemini_key():
            return "gemini_live"
        if self.saathi_agent_mode == "auto" and self.has_real_gemini_key():
            return "gemini_live"
        return "deterministic"

    def redacted_summary(self) -> dict[str, object]:
        """Safe diagnostic summary containing NO secret values."""
        return {
            "saathiEnv": self.saathi_env,
            "allowAutoMode": self.allow_auto_mode,
            "geminiLiveModel": self.gemini_live_model,
            "primaryAgentModel": self.primary_agent_model,
            "evaluatorModel": self.evaluator_model,
            "optionalTiebreakerModel": self.optional_tiebreaker_model,
            "configuredMode": self.saathi_agent_mode,
            "geminiKeyConfigured": self.has_real_gemini_key(),
            "allowFixtureMode": self.allow_fixture_mode,
            "authRequired": self.auth_required,
            "authBootstrapEnabled": bool(self.auth_oidc_audience),
            "authTokenTtlSeconds": self.auth_token_ttl_seconds,
            "defaultVoiceId": self.default_voice_id,
            "maxSessionsPerUser": self.max_sessions_per_user,
            "perUserRateLimitPerMin": self.per_user_rate_limit_per_min,
            "maxConcurrentSessions": self.max_concurrent_sessions,
            "maxLiveSessionsPerDay": self.max_live_sessions_per_day,
            "enableSessionResumption": self.enable_session_resumption,
            "trustProxyHeaders": self.trust_proxy_headers,
            "enableTaskStateManager": self.enable_task_state_manager,
            "enableMilestoneNarration": self.enable_milestone_narration,
            "enableSharedTargetResolver": self.enable_shared_target_resolver,
            "enableHumanInterventionCommands": self.enable_human_intervention_commands,
            "enableVersionedAudioFraming": self.enable_versioned_audio_framing,
            "enableTimeBoundedAudio": self.enable_time_bounded_audio,
            "enableStepNarration": self.enable_step_narration,
        }


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
