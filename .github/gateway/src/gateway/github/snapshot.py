from collections.abc import Callable, Mapping
from typing import Any

from gateway.policy import PullRequestSnapshot


def snapshot_data(pull_request: object, reviews: object, check_runs: object) -> dict[str, Any]:
    """Map REST payloads onto PullRequestSnapshot fields without validating.

    Never raises: anything missing or of the wrong shape becomes None, so that
    ``evaluate()`` rejects it with MALFORMED_SNAPSHOT instead of crashing.
    """
    return {
        "number": _dig(pull_request, "number"),
        "author_login": _dig(pull_request, "user", "login"),
        "head_sha": _dig(pull_request, "head", "sha"),
        "base_ref": _dig(pull_request, "base", "ref"),
        # PENDING reviews are unsubmitted drafts, visible only to their author's token.
        "reviews": _map(reviews, _review, skip=lambda r: _dig(r, "state") == "PENDING"),
        "checks": _map(check_runs, _check),
    }


def to_snapshot(pull_request: object, reviews: object, check_runs: object) -> PullRequestSnapshot:
    """Validated snapshot; raises pydantic.ValidationError on malformed data."""
    return PullRequestSnapshot.model_validate(snapshot_data(pull_request, reviews, check_runs))


def _review(review: object) -> dict[str, Any]:
    return {
        "user_login": _dig(review, "user", "login"),
        "user_type": _dig(review, "user", "type"),
        "state": _dig(review, "state"),
        "commit_id": _dig(review, "commit_id"),
        "submitted_at": _dig(review, "submitted_at"),
    }


def _check(run: object) -> dict[str, Any]:
    return {
        "name": _dig(run, "name"),
        "head_sha": _dig(run, "head_sha"),
        "conclusion": _dig(run, "conclusion"),
    }


def _map(
    items: object,
    convert: Callable[[object], dict[str, Any]],
    *,
    skip: Callable[[object], bool] = lambda _: False,
) -> list[Any] | None:
    if not isinstance(items, list):
        return None
    return [
        convert(item) if isinstance(item, Mapping) else None for item in items if not skip(item)
    ]


def _dig(value: object, *keys: str) -> Any:
    for key in keys:
        if not isinstance(value, Mapping):
            return None
        value = value.get(key)
    return value
