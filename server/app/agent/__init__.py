"""Saathi generic, app-agnostic agent runtime package."""

from app.agent.auto_planner import ActionHistoryItem, AutoPlanStep, AutoStepPlanner
from app.agent.grounding import (
    build_privacy_pause_step,
    detect_sensitive_screen,
    ground_and_validate_step,
    is_caution_element,
    sanitize_observation,
    sanitize_ui_text,
)
from app.agent.memory import CompletedStepRecord, FailedAttempt, TaskMemory
from app.agent.models import (
    AgentSafetyClassification,
    AgentStepResponse,
    RecommendedAction,
    RoutingDecision,
    RoutingLevel,
    StepResult,
)
from app.agent.router import (
    AdaptiveRouter,
    COMPAT_L3_MODELS,
    CloudStepCallable,
    DEFAULT_L0_MODEL,
    DEFAULT_L1_MODEL,
    DEFAULT_L2_MODEL,
    DEFAULT_L3_MODEL,
)
from app.agent.runtime import GenericAgentRuntime
from app.agent.screen_diff import (
    ScreenDiff,
    build_compact_screen_summary,
    compute_screen_diff,
    compute_screen_hash,
)

__all__ = [
    "ActionHistoryItem",
    "AdaptiveRouter",
    "AgentSafetyClassification",
    "AgentStepResponse",
    "AutoPlanStep",
    "AutoStepPlanner",
    "COMPAT_L3_MODELS",
    "CloudStepCallable",
    "CompletedStepRecord",
    "DEFAULT_L0_MODEL",
    "DEFAULT_L1_MODEL",
    "DEFAULT_L2_MODEL",
    "DEFAULT_L3_MODEL",
    "FailedAttempt",
    "GenericAgentRuntime",
    "RecommendedAction",
    "RoutingDecision",
    "RoutingLevel",
    "ScreenDiff",
    "StepResult",
    "TaskMemory",
    "build_compact_screen_summary",
    "build_privacy_pause_step",
    "compute_screen_diff",
    "compute_screen_hash",
    "detect_sensitive_screen",
    "ground_and_validate_step",
    "is_caution_element",
    "sanitize_observation",
    "sanitize_ui_text",
]
