"""Evaluate a pull request and post the ``review-gateway`` commit status.

Usage: python -m gateway.run --repo OWNER/REPO --pr N [config options]

Exits 0 once a status has been posted, whether the decision passed or failed. Exits 1 only
when no status could be posted (missing token, unknown head commit, API rejected the status).
"""

import argparse
import os
import sys
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from gateway.audit import canonical_json, decision_entry
from gateway.github import GitHubClient, GitHubError, snapshot_data, validate_repo, validate_sha
from gateway.github.client import API_URL
from gateway.policy import Decision, PullRequestSnapshot, Reason, ReasonCode, evaluate

CONTEXT = "review-gateway"
DESCRIPTION_LIMIT = 140  # GitHub's limit for commit status descriptions
PASSED_DESCRIPTION = "All merge requirements met."


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    env = os.environ
    token = env.get("GITHUB_TOKEN")
    if not token:
        print("review-gateway: GITHUB_TOKEN is not set", file=sys.stderr)
        return 1

    config = {
        "required_checks": args.required_check,
        "excluded_reviewers": args.exclude_reviewer,
        "min_approvals": args.min_approvals,
    }
    posted = False
    with GitHubClient(token, base_url=env.get("GITHUB_API_URL") or API_URL) as client:
        head_sha, decision, snapshot = evaluate_pull_request(client, args.repo, args.pr, config)
        if args.audit_out is not None:
            audited = decision_entry(
                timestamp=datetime.now(UTC),
                repo=args.repo,
                pr=args.pr,
                head_sha=head_sha,
                decision=decision,
                snapshot=snapshot,
            )
            with args.audit_out.open("ab") as handle:
                handle.write(canonical_json(audited.model_dump(mode="json")) + b"\n")
        status_sha = args.status_sha or head_sha
        if status_sha is None:
            print("review-gateway: no commit to post the status on", file=sys.stderr)
        else:
            try:
                client.create_status(
                    args.repo,
                    status_sha,
                    state=_state(decision),
                    description=status_description(decision),
                    context=CONTEXT,
                    target_url=run_url(env),
                )
                posted = True
            except GitHubError as exc:
                print(f"review-gateway: could not post commit status: {exc}", file=sys.stderr)

    summary = render_summary(
        decision,
        repo=args.repo,
        pr=args.pr,
        head_sha=head_sha,
        status_sha=status_sha,
        posted=posted,
    )
    print(summary)
    summary_path = env.get("GITHUB_STEP_SUMMARY")
    if summary_path:
        with open(summary_path, "a", encoding="utf-8") as handle:
            handle.write(summary + "\n")
    return 0 if posted else 1


def evaluate_pull_request(
    client: GitHubClient, repo: str, number: int, config: Mapping[str, Any]
) -> tuple[str | None, Decision, PullRequestSnapshot | None]:
    """Fetch the PR and decide. Returns the head SHA (None if unknown), the decision, and the
    snapshot it was made on (None if the data could not be fetched or is malformed).

    API failures become a failing decision rather than an exception, so that a status can
    still be posted whenever the commit is known.
    """
    try:
        pull_request = client.pull_request(repo, number)
    except GitHubError as exc:
        failure = _failure(ReasonCode.INTERNAL_ERROR, f"Could not read GitHub data: {exc}")
        return None, failure, None

    head_sha = _head_sha(pull_request)
    if head_sha is None:
        failure = _failure(
            ReasonCode.MALFORMED_SNAPSHOT, f"Pull request #{number} has no valid head SHA."
        )
        return None, failure, None
    try:
        reviews = client.reviews(repo, number)
        check_runs = client.check_runs(repo, head_sha)
    except GitHubError as exc:
        failure = _failure(ReasonCode.INTERNAL_ERROR, f"Could not read GitHub data: {exc}")
        return head_sha, failure, None
    data = snapshot_data(pull_request, reviews, check_runs)
    try:
        snapshot: PullRequestSnapshot | None = PullRequestSnapshot.model_validate(data)
    except ValidationError:
        snapshot = None
    return head_sha, evaluate(data, config), snapshot


def status_description(decision: Decision) -> str:
    if decision.passed:
        return PASSED_DESCRIPTION
    text = decision.reasons[0].message if decision.reasons else "Merge requirements not met."
    if len(text) > DESCRIPTION_LIMIT:
        return text[: DESCRIPTION_LIMIT - 3] + "..."
    return text


def render_summary(
    decision: Decision,
    *,
    repo: str,
    pr: int,
    head_sha: str | None,
    status_sha: str | None,
    posted: bool,
) -> str:
    lines = [
        f"## review-gateway: {'PASSED' if decision.passed else 'FAILED'}",
        "",
        f"PR #{pr} in `{repo}`, head `{_short(head_sha)}`",
        "",
    ]
    if decision.passed:
        lines.append(PASSED_DESCRIPTION)
    else:
        lines += ["| # | Code | Reason |", "| --- | --- | --- |"]
        lines += [
            f"| {i} | `{reason.code.value}` | {_escape(reason.message)} |"
            for i, reason in enumerate(decision.reasons, start=1)
        ]
    lines.append("")
    if posted:
        lines.append(f"Commit status `{_state(decision)}` posted on `{_short(status_sha)}`.")
    else:
        lines.append("No commit status was posted.")
    return "\n".join(lines)


def run_url(env: Mapping[str, str]) -> str | None:
    """Link to the current Actions run, whose job summary lists every reason."""
    server = env.get("GITHUB_SERVER_URL")
    repository = env.get("GITHUB_REPOSITORY")
    run_id = env.get("GITHUB_RUN_ID")
    if not (server and repository and run_id):
        return None
    return f"{server}/{repository}/actions/runs/{run_id}"


def parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="python -m gateway.run",
        description="Evaluate a pull request and post the review-gateway commit status.",
    )
    parser.add_argument("--repo", required=True, type=_repo, metavar="OWNER/REPO")
    parser.add_argument("--pr", required=True, type=_positive_int, metavar="N")
    parser.add_argument(
        "--required-check",
        action="append",
        default=[],
        metavar="NAME",
        help="check run that must succeed on the head commit (repeatable)",
    )
    parser.add_argument(
        "--exclude-reviewer",
        action="append",
        default=[],
        metavar="PATTERN",
        help="login or glob ('*', '?') whose approvals never count (repeatable)",
    )
    parser.add_argument("--min-approvals", type=int, default=1, metavar="N")
    parser.add_argument(
        "--status-sha",
        type=_sha,
        metavar="SHA",
        help="post the status on this commit instead of the PR head (merge queue)",
    )
    parser.add_argument(
        "--audit-out",
        type=Path,
        metavar="FILE",
        help="append the decision as an audit entry (one JSON line) to FILE",
    )
    return parser.parse_args(argv)


def _repo(value: str) -> str:
    try:
        return validate_repo(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from exc


def _sha(value: str) -> str:
    try:
        return validate_sha(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from exc


def _positive_int(value: str) -> int:
    try:
        number = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"not an integer: {value!r}") from exc
    if number < 1:
        raise argparse.ArgumentTypeError(f"must be positive: {value!r}")
    return number


def _head_sha(pull_request: Mapping[str, Any]) -> str | None:
    head = pull_request.get("head")
    sha = head.get("sha") if isinstance(head, Mapping) else None
    if not isinstance(sha, str):
        return None
    try:
        return validate_sha(sha)
    except ValueError:
        return None


def _failure(code: ReasonCode, message: str) -> Decision:
    return Decision(passed=False, reasons=[Reason(code=code, message=message)])


def _state(decision: Decision) -> str:
    return "success" if decision.passed else "failure"


def _short(sha: str | None) -> str:
    return sha[:7] if sha else "unknown"


def _escape(text: str) -> str:
    return " ".join(text.replace("|", "\\|").split())


if __name__ == "__main__":
    sys.exit(main())
