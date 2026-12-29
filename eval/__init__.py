"""Independent AI Evaluation Harness & Generalization Benchmark for Saathi.

Enforces strict separation between the primary guidance model under test
(`PRIMARY_AGENT_MODEL`) and the independent evaluator model (`EVALUATOR_MODEL`).
Never silently falls back to self-evaluation.
"""

from eval.config import (
    DEFAULT_EVALUATOR_MODEL,
    DEFAULT_OPTIONAL_TIEBREAKER_MODEL,
    DEFAULT_PRIMARY_AGENT_MODEL,
    MODEL_COST_PER_1M_TOKENS,
    EvalConfig,
    ModelSeparationError,
    estimate_cost_usd,
    load_eval_config,
    normalize_model_name,
    validate_distinct_models,
)

__all__ = [
    "DEFAULT_EVALUATOR_MODEL",
    "DEFAULT_OPTIONAL_TIEBREAKER_MODEL",
    "DEFAULT_PRIMARY_AGENT_MODEL",
    "MODEL_COST_PER_1M_TOKENS",
    "EvalConfig",
    "ModelSeparationError",
    "estimate_cost_usd",
    "load_eval_config",
    "normalize_model_name",
    "validate_distinct_models",
]
