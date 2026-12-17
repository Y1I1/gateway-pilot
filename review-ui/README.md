# Review desk (review-ui)

A local, read-only review surface over review-gateway. Each open pull request becomes a short
deck of cards a reviewer steps through:

1. **Overview**: what is being asked, who wrote it (human or bot/AI agent), how big it is.
2. **Change cards**: one card per diff hunk, so a change is read in small pieces.
3. **Tests**: the CI results on the exact head commit, required suites marked.
4. **Gateway verdict**: the `review-gateway` status GitHub is enforcing, each reason code in
   plain English with what to do about it, and a re-check using the gateway's own policy code.
5. **Audit trail**: this PR's entries in the hash-chained log on `gateway-audit`, with the
   whole chain re-verified using the gateway's own `verify_chain`.
6. **Your decision**: a reviewer checklist and a link to approve on GitHub.

## Where the data comes from

Everything is read from the GitHub REST API at request time. Nothing is generated or invented:

| Card | Source |
|---|---|
| Overview, changes | `GET /pulls/{n}`, `GET /pulls/{n}/files` |
| Tests | `GET /commits/{head}/check-runs` |
| Verdict | `GET /commits/{head}/statuses` (context `review-gateway`), plus `gateway.policy.evaluate` re-run on `pulls`, `reviews` and `check-runs` |
| Audit | `gateway-audit` branch, `audit/*.jsonl`, checked with `gateway.audit.verify_chain` |

The policy configuration (required checks, excluded reviewers, minimum approvals) is parsed from
`.github/workflows/review-gateway.yml`, so the re-check uses exactly what the workflow uses.

**Read-only by design.** The app never writes to GitHub and needs no write permission. Approval
happens on GitHub, so the gateway re-runs and records the decision as it would for any review.

## Run it

Needs [uv](https://docs.astral.sh/uv/) and a clone of this repository.

```sh
uv run --project review-ui python review-ui/server.py
```

Then open <http://127.0.0.1:8765>. It serves on localhost only.

A token is optional (this repository is public). If `GITHUB_TOKEN`/`GH_TOKEN` is set, or the
GitHub CLI is logged in, it is used for higher rate limits; it only ever makes GET requests.

### Offline capture for a demo without wifi

```sh
uv run --project review-ui python review-ui/server.py --record review-ui/captures/demo
#   open the page and click through every PR and the audit log, then stop the server
uv run --project review-ui python review-ui/server.py --offline review-ui/captures/demo
```

`--offline` replays only the GitHub responses that were recorded. The page shows an amber
banner with the capture time, and anything not recorded shows an error rather than made-up data.

## Tests

```sh
cd review-ui && uv run --group dev pytest
```
