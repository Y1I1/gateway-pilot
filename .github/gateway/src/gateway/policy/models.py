from enum import StrEnum
from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints

NonEmptyStr = Annotated[str, StringConstraints(min_length=1)]


class _Model(BaseModel):
    # revalidate_instances: instances built with model_construct() or other unchecked
    # paths are validated again when passed to evaluate(), so bad data cannot slip through.
    model_config = ConfigDict(frozen=True, extra="forbid", revalidate_instances="always")


class ReviewState(StrEnum):
    APPROVED = "APPROVED"
    CHANGES_REQUESTED = "CHANGES_REQUESTED"
    COMMENTED = "COMMENTED"
    DISMISSED = "DISMISSED"


class Review(_Model):
    user_login: NonEmptyStr
    user_type: Literal["User", "Bot"]
    state: ReviewState
    commit_id: NonEmptyStr
    submitted_at: AwareDatetime


class CheckRun(_Model):
    name: NonEmptyStr
    head_sha: NonEmptyStr
    conclusion: str | None  # None while the run has not completed


class PullRequestSnapshot(_Model):
    number: int = Field(gt=0, strict=True)
    author_login: NonEmptyStr
    head_sha: NonEmptyStr
    base_ref: NonEmptyStr
    reviews: list[Review]
    checks: list[CheckRun]


class GatewayConfig(_Model):
    required_checks: list[NonEmptyStr]
    excluded_reviewers: list[NonEmptyStr]
    min_approvals: int = Field(default=1, ge=1, strict=True)


class ReasonCode(StrEnum):
    MALFORMED_SNAPSHOT = "MALFORMED_SNAPSHOT"
    MALFORMED_CONFIG = "MALFORMED_CONFIG"
    INTERNAL_ERROR = "INTERNAL_ERROR"
    NO_HUMAN_APPROVAL = "NO_HUMAN_APPROVAL"
    INSUFFICIENT_APPROVALS = "INSUFFICIENT_APPROVALS"
    STALE_APPROVAL = "STALE_APPROVAL"
    SELF_APPROVAL = "SELF_APPROVAL"
    BOT_APPROVAL = "BOT_APPROVAL"
    EXCLUDED_REVIEWER = "EXCLUDED_REVIEWER"
    CHANGES_REQUESTED = "CHANGES_REQUESTED"
    CHECK_MISSING = "CHECK_MISSING"
    CHECK_FAILED = "CHECK_FAILED"
    CHECK_ON_OLD_COMMIT = "CHECK_ON_OLD_COMMIT"


class Reason(_Model):
    code: ReasonCode
    message: NonEmptyStr


class Decision(_Model):
    passed: bool
    reasons: list[Reason]
