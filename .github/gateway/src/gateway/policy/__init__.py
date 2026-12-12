"""Merge decision policy: pure functions over Pydantic models. No network, no file I/O."""

from gateway.policy.engine import evaluate
from gateway.policy.models import (
    CheckRun,
    Decision,
    GatewayConfig,
    PullRequestSnapshot,
    Reason,
    ReasonCode,
    Review,
    ReviewState,
)
from gateway.policy.patterns import login_matches

__all__ = [
    "CheckRun",
    "Decision",
    "GatewayConfig",
    "PullRequestSnapshot",
    "Reason",
    "ReasonCode",
    "Review",
    "ReviewState",
    "evaluate",
    "login_matches",
]
