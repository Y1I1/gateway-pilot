from datetime import UTC, datetime

from gateway.audit.chain import Approval, DecisionEntry
from gateway.policy import Decision, PullRequestSnapshot, ReviewState
from gateway.policy.engine import latest_reviews


def decision_entry(
    *,
    timestamp: datetime,
    repo: str,
    pr: int,
    head_sha: str | None,
    decision: Decision,
    snapshot: PullRequestSnapshot | None,
) -> DecisionEntry:
    """Audit entry for a decision. ``approvals`` lists every reviewer whose latest review is
    APPROVED, with that review's commit, whether or not the policy counted it."""
    approvals = (
        []
        if snapshot is None
        else [
            Approval(reviewer=review.user_login, commit_id=review.commit_id)
            for review in latest_reviews(snapshot.reviews)
            if review.state is ReviewState.APPROVED
        ]
    )
    return DecisionEntry(
        timestamp=timestamp.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        repo=repo,
        pr=pr,
        head_sha=head_sha,
        passed=decision.passed,
        reason_codes=[reason.code.value for reason in decision.reasons],
        approvals=approvals,
    )
