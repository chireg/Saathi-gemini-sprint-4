"""Strict Pydantic v2 data models for Saathi's generic agent runtime."""

from __future__ import annotations

from enum import IntEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


RecommendedAction = Literal[
    "tap",
    "scroll_down",
    "scroll_up",
    "navigate_back",
    "type_locally",
    "wait",
    "clarify",
    "pause_privacy",
    "complete",
]

AgentSafetyClassification = Literal[
    "safe",
    "caution_confirm",
    "blocked_sensitive",
]


class RoutingLevel(IntEnum):
    """Adaptive routing tiers (0..3)."""

    L0_LOCAL = 0
    L1_FAST_CLOUD = 1
    L2_ADVANCED_CLOUD = 2
    L3_SKYLIVE = 3


class AgentStepResponse(BaseModel):
    """Structured single-step guidance output produced by any routing level."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    current_goal: str = Field(min_length=1, max_length=400)
    screen_interpretation: str = Field(min_length=1, max_length=400)
    recommended_action: RecommendedAction
    target_element_id: str | None = None
    supporting_evidence: list[str] = Field(default_factory=list, max_length=20)
    expected_next_state: str = Field(min_length=1, max_length=320)
    verification_criteria: str = Field(min_length=1, max_length=320)
    clarification_needed: bool = False
    clarification_question: str | None = None
    spoken_instruction: str = Field(min_length=1, max_length=400)
    safety_classification: AgentSafetyClassification = "safe"


class RoutingDecision(BaseModel):
    """Decision metadata explaining which routing tier and model were selected."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    level: RoutingLevel
    reason: str = Field(min_length=1, max_length=240)
    estimated_cost_usd: float = Field(ge=0.0)
    model_id: str = Field(min_length=1, max_length=128)


class StepResult(BaseModel):
    """Validated, grounded guidance result returned by GenericAgentRuntime."""

    model_config = ConfigDict(extra="forbid")

    step: AgentStepResponse
    routing: RoutingDecision
    latency_ms: float = Field(ge=0.0)
    estimated_cost_usd: float = Field(ge=0.0)
    routing_level: int = Field(ge=0, le=3)
    grounded: bool
    grounding_error: str | None = None
    safety_overridden: bool = False
    prompt_injection_detected: bool = False
    flagged_injection_ids: list[str] = Field(default_factory=list)
    is_duplicate_screen: bool = False
    screen_hash: str
    screen_version: int = Field(ge=0)
    guidance_rev: int = Field(ge=0)
    verified_complete: bool = False
    replan_triggered: bool = False
    cache_hit: bool = False
