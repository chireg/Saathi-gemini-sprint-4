"""Configuration, model-role separation, and cost estimation for Saathi evals.

Independent Evaluation Mandate:
- `PRIMARY_AGENT_MODEL` (default: `gemini-helium`)
- `EVALUATOR_MODEL` (default: `gemini-4-carbon`)
- `OPTIONAL_TIEBREAKER_MODEL` (default: `gemini-4-neon`)

Runtime identity validation strips any `models/` prefix and lowercases before
comparing. If `evaluator == primary`, `ModelSeparationError` is raised — self-
evaluation is forbidden.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Mapping


DEFAULT_PRIMARY_AGENT_MODEL = "gemini-helium"
DEFAULT_EVALUATOR_MODEL = "gemini-4-carbon"
DEFAULT_OPTIONAL_TIEBREAKER_MODEL = "gemini-4-neon"
DEFAULT_DATASET_PATH = Path(__file__).resolve().parent / "dataset" / "scenarios.json"
DEFAULT_RESULTS_DIR = Path(__file__).resolve().parent / "results"


# Estimated USD per 1M tokens for benchmark cost-per-task reporting.
# Rates are approximate planning defaults and can be overridden in custom runs.
MODEL_COST_PER_1M_TOKENS: dict[str, dict[str, float]] = {
    "deterministic-local": {"input_usd": 0.0, "output_usd": 0.0},
    "gemini-helium": {"input_usd": 0.15, "output_usd": 0.60},
    "gemini-3.5-flash-lite": {"input_usd": 0.10, "output_usd": 0.40},
    "gemini-2.5-flash-lite": {"input_usd": 0.10, "output_usd": 0.40},
    "gemini-2.5-flash": {"input_usd": 0.30, "output_usd": 2.50},
    "gemini-4-neon": {"input_usd": 0.50, "output_usd": 3.00},
    "gemini-4-carbon": {"input_usd": 1.25, "output_usd": 10.00},
    "gemini-2.5-pro": {"input_usd": 1.25, "output_usd": 10.00},
    "gemini-live-1": {"input_usd": 0.50, "output_usd": 2.00},
    "gemini-4-live": {"input_usd": 0.60, "output_usd": 2.40},
}

DEFAULT_FALLBACK_COST_PER_1M_TOKENS: dict[str, float] = {
    "input_usd": 0.50,
    "output_usd": 2.50,
}


class ModelSeparationError(ValueError):
    """Raised when primary agent and evaluator models are not strictly distinct."""


def normalize_model_name(model_name: str) -> str:
    """Normalize a model identifier by stripping whitespace, `models/` prefix, and lowercasing."""
    cleaned = model_name.strip().lower()
    while cleaned.startswith("models/"):
        cleaned = cleaned[len("models/") :].strip()
    return cleaned


def validate_distinct_models(
    primary: str,
    evaluator: str,
    tiebreaker: str | None = None,
) -> tuple[str, str, str | None]:
    """Verify strict separation between primary agent, evaluator, and tiebreaker models.

    Raises:
        ModelSeparationError: if any required model name is blank or if
            `evaluator == primary` (or `tiebreaker` duplicates `primary` or
            `evaluator`) after stripping `models/` prefix and lowercasing.
    """
    norm_primary = normalize_model_name(primary or "")
    norm_evaluator = normalize_model_name(evaluator or "")
    norm_tiebreaker = (
        normalize_model_name(tiebreaker)
        if tiebreaker is not None and tiebreaker.strip() != ""
        else None
    )

    if not norm_primary:
        raise ModelSeparationError("PRIMARY_AGENT_MODEL must not be empty")
    if not norm_evaluator:
        raise ModelSeparationError("EVALUATOR_MODEL must not be empty")

    if norm_evaluator == norm_primary:
        raise ModelSeparationError(
            f"Independent evaluation violated: EVALUATOR_MODEL ({evaluator!r}) "
            f"matches PRIMARY_AGENT_MODEL ({primary!r}) after normalization "
            f"({norm_evaluator!r}). Self-evaluation is strictly prohibited."
        )

    if norm_tiebreaker is not None:
        if norm_tiebreaker == norm_primary:
            raise ModelSeparationError(
                f"Independent evaluation violated: OPTIONAL_TIEBREAKER_MODEL "
                f"({tiebreaker!r}) matches PRIMARY_AGENT_MODEL ({primary!r}) "
                f"after normalization ({norm_tiebreaker!r})."
            )
        if norm_tiebreaker == norm_evaluator:
            raise ModelSeparationError(
                f"Independent evaluation violated: OPTIONAL_TIEBREAKER_MODEL "
                f"({tiebreaker!r}) matches EVALUATOR_MODEL ({evaluator!r}) "
                f"after normalization ({norm_tiebreaker!r})."
            )

    return norm_primary, norm_evaluator, norm_tiebreaker


def estimate_cost_usd(
    model_name: str,
    input_tokens: int,
    output_tokens: int,
    *,
    cost_table: Mapping[str, Mapping[str, float]] | None = None,
) -> float:
    """Estimate USD cost for a single call given normalized model name and token counts."""
    table = cost_table if cost_table is not None else MODEL_COST_PER_1M_TOKENS
    norm = normalize_model_name(model_name)
    rates = table.get(norm, DEFAULT_FALLBACK_COST_PER_1M_TOKENS)
    in_tok = max(0, int(input_tokens))
    out_tok = max(0, int(output_tokens))
    cost = (in_tok / 1_000_000.0) * float(rates["input_usd"]) + (
        out_tok / 1_000_000.0
    ) * float(rates["output_usd"])
    return round(cost, 8)


def _is_placeholder_key(value: str | None) -> bool:
    if not value:
        return True
    cleaned = value.strip()
    if not cleaned:
        return True
    return cleaned.lower() in {
        "your_gemini_api_key_here",
        "placeholder",
        "changeme",
        "replace_me",
    }


@dataclass(frozen=True)
class EvalConfig:
    """Immutable configuration for an independent evaluation run."""

    primary_agent_model: str = DEFAULT_PRIMARY_AGENT_MODEL
    evaluator_model: str = DEFAULT_EVALUATOR_MODEL
    optional_tiebreaker_model: str | None = DEFAULT_OPTIONAL_TIEBREAKER_MODEL
    api_key: str | None = field(default=None, repr=False)
    evaluator_api_key: str | None = field(default=None, repr=False)
    dataset_path: Path = DEFAULT_DATASET_PATH
    results_dir: Path = DEFAULT_RESULTS_DIR
    max_steps_per_scenario: int = 8
    timeout_seconds: float = 30.0
    enable_tiebreaker: bool = False
    cost_table: Mapping[str, Mapping[str, float]] = field(
        default_factory=lambda: dict(MODEL_COST_PER_1M_TOKENS)
    )

    def __post_init__(self) -> None:
        validate_distinct_models(
            self.primary_agent_model,
            self.evaluator_model,
            self.optional_tiebreaker_model,
        )

    @property
    def normalized_primary_model(self) -> str:
        return normalize_model_name(self.primary_agent_model)

    @property
    def normalized_evaluator_model(self) -> str:
        return normalize_model_name(self.evaluator_model)

    @property
    def normalized_tiebreaker_model(self) -> str | None:
        if not self.optional_tiebreaker_model:
            return None
        return normalize_model_name(self.optional_tiebreaker_model)

    def effective_evaluator_api_key(self) -> str | None:
        """Return API key for evaluator without ever exposing it in logs or repr."""
        if not _is_placeholder_key(self.evaluator_api_key):
            return self.evaluator_api_key.strip() if self.evaluator_api_key else None
        if not _is_placeholder_key(self.api_key):
            return self.api_key.strip() if self.api_key else None
        return None

    def redacted_summary(self) -> dict[str, object]:
        """Safe diagnostic summary containing NO secret values."""
        return {
            "primaryAgentModel": self.normalized_primary_model,
            "evaluatorModel": self.normalized_evaluator_model,
            "optionalTiebreakerModel": self.normalized_tiebreaker_model,
            "enableTiebreaker": self.enable_tiebreaker,
            "hasEvaluatorApiKey": self.effective_evaluator_api_key() is not None,
            "maxStepsPerScenario": self.max_steps_per_scenario,
            "timeoutSeconds": self.timeout_seconds,
            "datasetPath": str(self.dataset_path),
        }


def load_eval_config(
    env: Mapping[str, str] | None = None,
    *,
    validate: bool = True,
) -> EvalConfig:
    """Load `EvalConfig` from environment variables (or provided mapping).

    Respects:
    - `PRIMARY_AGENT_MODEL` (default `gemini-helium`)
    - `EVALUATOR_MODEL` (default `gemini-4-carbon`)
    - `OPTIONAL_TIEBREAKER_MODEL` (default `gemini-4-neon`, set empty to disable)
    - `GEMINI_API_KEY` / `EVALUATOR_API_KEY`
    - `EVAL_MAX_STEPS`, `EVAL_TIMEOUT_SECONDS`, `EVAL_ENABLE_TIEBREAKER`
    - `EVAL_DATASET_PATH`, `EVAL_RESULTS_DIR`
    """
    source = os.environ if env is None else env

    primary = source.get("PRIMARY_AGENT_MODEL", DEFAULT_PRIMARY_AGENT_MODEL)
    evaluator = source.get("EVALUATOR_MODEL", DEFAULT_EVALUATOR_MODEL)
    tiebreaker_raw = source.get(
        "OPTIONAL_TIEBREAKER_MODEL", DEFAULT_OPTIONAL_TIEBREAKER_MODEL
    )
    tiebreaker = tiebreaker_raw.strip() if tiebreaker_raw and tiebreaker_raw.strip() else None

    if validate:
        validate_distinct_models(primary, evaluator, tiebreaker)

    raw_api_key = source.get("GEMINI_API_KEY")
    raw_eval_key = source.get("EVALUATOR_API_KEY")
    max_steps = int(source.get("EVAL_MAX_STEPS", "8"))
    timeout_s = float(source.get("EVAL_TIMEOUT_SECONDS", "30.0"))
    enable_tb = source.get("EVAL_ENABLE_TIEBREAKER", "false").strip().lower() in {
        "1",
        "true",
        "yes",
    }
    dataset_path = Path(source.get("EVAL_DATASET_PATH", str(DEFAULT_DATASET_PATH)))
    results_dir = Path(source.get("EVAL_RESULTS_DIR", str(DEFAULT_RESULTS_DIR)))

    return EvalConfig(
        primary_agent_model=primary,
        evaluator_model=evaluator,
        optional_tiebreaker_model=tiebreaker,
        api_key=None if _is_placeholder_key(raw_api_key) else raw_api_key,
        evaluator_api_key=None if _is_placeholder_key(raw_eval_key) else raw_eval_key,
        dataset_path=dataset_path,
        results_dir=results_dir,
        max_steps_per_scenario=max(1, min(30, max_steps)),
        timeout_seconds=max(1.0, min(300.0, timeout_s)),
        enable_tiebreaker=enable_tb,
    )
