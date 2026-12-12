from collections.abc import Mapping, Sequence
from typing import Any

from pydantic import BaseModel, ValidationError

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


def evaluate(
    snapshot: PullRequestSnapshot | Mapping[str, Any],
    config: GatewayConfig | Mapping[str, Any],
) -> Decision:
    """Decide whether a pull request may merge. Never raises; fails closed.

    ``passed`` is True exactly when ``reasons`` is empty.
    """
    try:
        return _evaluate(snapshot, config)
    except Exception as exc:
        return _decide(
            [
                Reason(
                    code=ReasonCode.INTERNAL_ERROR,
                    message=f"Policy evaluation failed unexpectedly ({type(exc).__name__}).",
                )
            ]
        )


def _evaluate(snapshot: object, config: object) -> Decision:
    reasons: list[Reason] = []
    pr = _validate(PullRequestSnapshot, snapshot, ReasonCode.MALFORMED_SNAPSHOT, reasons)
    cfg = _validate(GatewayConfig, config, ReasonCode.MALFORMED_CONFIG, reasons)
    if pr is None or cfg is None:
        return _decide(reasons)

    latest = latest_reviews(pr.reviews)
    reasons.extend(changes_requested_reasons(latest))
    reasons.extend(approval_reasons(latest, pr, cfg))
    reasons.extend(check_reasons(pr.checks, pr.head_sha, cfg.required_checks))
    return _decide(reasons)


def _validate[M: BaseModel](
    model: type[M], data: object, code: ReasonCode, reasons: list[Reason]
) -> M | None:
    try:
        return model.model_validate(data)
    except ValidationError as exc:
        problems = "; ".join(
            f"{'.'.join(str(part) for part in error['loc']) or '<root>'}: {error['msg']}"
            for error in exc.errors()
        )
        reasons.append(Reason(code=code, message=f"{model.__name__} is invalid: {problems}"))
        return None


def _decide(reasons: list[Reason]) -> Decision:
    return Decision(passed=not reasons, reasons=reasons)


def latest_reviews(reviews: Sequence[Review]) -> list[Review]:
    """Each reviewer's latest non-COMMENTED review, ordered by login.

    Ties on ``submitted_at`` go to the review that appears later in the input.
    """
    chronological = sorted(enumerate(reviews), key=lambda item: (item[1].submitted_at, item[0]))
    latest: dict[str, Review] = {}
    for _, review in chronological:
        if review.state is not ReviewState.COMMENTED:
            latest[review.user_login.casefold()] = review
    return [latest[login] for login in sorted(latest)]


def changes_requested_reasons(latest: Sequence[Review]) -> list[Reason]:
    return [
        Reason(
            code=ReasonCode.CHANGES_REQUESTED,
            message=f"{review.user_login} requested changes (review on {review.commit_id[:7]}).",
        )
        for review in latest
        if review.state is ReviewState.CHANGES_REQUESTED
    ]


def approval_reasons(
    latest: Sequence[Review], pr: PullRequestSnapshot, cfg: GatewayConfig
) -> list[Reason]:
    """Empty if enough approvals qualify; else a summary followed by why others did not."""
    qualifying = 0
    disqualified: list[Reason] = []
    for review in latest:
        if review.state is not ReviewState.APPROVED:
            continue
        problem = _disqualification(review, pr, cfg)
        if problem is None:
            qualifying += 1
        else:
            disqualified.append(problem)

    if qualifying >= cfg.min_approvals:
        return []
    head = pr.head_sha[:7]
    if qualifying == 0:
        summary = Reason(
            code=ReasonCode.NO_HUMAN_APPROVAL,
            message=f"No qualifying human approval on {head}; {cfg.min_approvals} required.",
        )
    else:
        summary = Reason(
            code=ReasonCode.INSUFFICIENT_APPROVALS,
            message=f"{qualifying} of {cfg.min_approvals} required human approvals on {head}.",
        )
    return [summary, *disqualified]


def _disqualification(review: Review, pr: PullRequestSnapshot, cfg: GatewayConfig) -> Reason | None:
    login = review.user_login
    if login.casefold() == pr.author_login.casefold():
        return Reason(
            code=ReasonCode.SELF_APPROVAL,
            message=f"Approval by {login} ignored: the author cannot approve their own PR.",
        )
    if review.user_type == "Bot":
        return Reason(
            code=ReasonCode.BOT_APPROVAL,
            message=f"Approval by {login} ignored: reviewer is a bot.",
        )
    if login_matches(login, cfg.excluded_reviewers):
        return Reason(
            code=ReasonCode.EXCLUDED_REVIEWER,
            message=f"Approval by {login} ignored: reviewer matches excluded_reviewers.",
        )
    if review.commit_id != pr.head_sha:
        return Reason(
            code=ReasonCode.STALE_APPROVAL,
            message=(
                f"Approval by {login} ignored: it is for {review.commit_id[:7]}, "
                f"head is {pr.head_sha[:7]}."
            ),
        )
    return None


def check_reasons(
    checks: Sequence[CheckRun], head_sha: str, required: Sequence[str]
) -> list[Reason]:
    """One reason per required check (in config order) that has no successful run on head.

    Every run of a check on head must succeed: runs carry no ordering, so a failure
    cannot be assumed to have been superseded.
    """
    head = head_sha[:7]
    reasons: list[Reason] = []
    for name in dict.fromkeys(required):
        runs = [run for run in checks if run.name == name]
        on_head = [run for run in runs if run.head_sha == head_sha]
        if on_head:
            unsuccessful = sorted(
                {
                    run.conclusion or "not completed"
                    for run in on_head
                    if run.conclusion != "success"
                }
            )
            if unsuccessful:
                reasons.append(
                    Reason(
                        code=ReasonCode.CHECK_FAILED,
                        message=f"Required check '{name}' on {head}: {', '.join(unsuccessful)}.",
                    )
                )
        elif runs:
            reasons.append(
                Reason(
                    code=ReasonCode.CHECK_ON_OLD_COMMIT,
                    message=f"Required check '{name}' only ran on older commits, not {head}.",
                )
            )
        else:
            reasons.append(
                Reason(
                    code=ReasonCode.CHECK_MISSING,
                    message=f"Required check '{name}' has not reported.",
                )
            )
    return reasons
