# review-gateway

Python 3.12 project managed with [uv](https://docs.astral.sh/uv/).

```sh
uv sync
uv run pre-commit install
uv run pytest --cov
```

See `CLAUDE.md` for working rules and `DEVLOG.md` for the change history.

## What it does

`python -m gateway.run --repo OWNER/REPO --pr N` reads a pull request, its reviews and the latest check
runs on its head commit from the GitHub REST API, evaluates the merge policy (`gateway.policy`) and
posts a commit status with context **`review-gateway`** on the head commit: `success`, or `failure`
with the first reason as the description. Every reason is written to the Actions job summary, which the
status's *Details* link opens.

Options: `--required-check NAME` and `--exclude-reviewer PATTERN` (both repeatable), `--min-approvals N`
(default 1), `--status-sha SHA` (post on another commit; used for merge queues). `GITHUB_TOKEN` must be
set. The command exits 0 whenever a status was posted, pass or fail, and 1 only when it could not post one.

## Installing it on a repository

For the pilot (`OWNER/PILOT_REPO`), including rulesets, CODEOWNERS, the private-repo packaging
choice, the smoke test and every GitHub UI click path, see **[`docs/DEPLOY.md`](docs/DEPLOY.md)**
and run **`scripts/smoke_test.sh`**.

1. **Copy the workflow.** Copy `.github/workflows/review-gateway.yml` into the target repository's
   `.github/workflows/`.
2. **Fetch the gateway from this repository.** In this repository the workflow runs its own checkout.
   Elsewhere, replace the `actions/checkout` step so it checks out the gateway at a pinned commit:

   ```yaml
   - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1
     with:
       repository: Y1I1/review-gateway
       ref: <full commit SHA of review-gateway to run>
       token: ${{ secrets.REVIEW_GATEWAY_READ_TOKEN }}
       persist-credentials: false
   ```

   `Y1I1/review-gateway` is private, so `REVIEW_GATEWAY_READ_TOKEN` must be a fine-grained personal access
   token with **Contents: read** on that repository only (drop `token:` if the repository is made public).
   Pinning a SHA means a pull request in the target repository cannot change the gateway's code.

   Do this only in the `evaluate` job. The `audit` job pushes the log to the repository whose checkout
   it runs in, so there keep the target's own checkout, add the step above with
   `path: .review-gateway`, and replace `uv sync --locked --no-dev` / `uv run --no-sync` with
   `uv sync --locked --no-dev --project .review-gateway` / `uv run --no-sync --project .review-gateway`.
3. **Point it at the target's CI.** Set `workflow_run.workflows` to the `name:` of the target's CI
   workflow, and set the `--required-check` flags to the check names that must pass (for GitHub Actions,
   the job `name:`). Adjust `--exclude-reviewer` and `--min-approvals` if needed.
4. **Allow the actions.** If the organisation or repository restricts which actions may run, allow
   `actions/checkout` and `astral-sh/setup-uv`.
5. **Merge the workflow to the default branch.** `workflow_run` and `merge_group` only fire for workflows
   on the default branch, so until then the status is only refreshed by pull request and review events.
6. **Let it run once**, e.g. by opening a pull request. GitHub only offers a status check in the
   branch-protection picker after it has been reported in the last 7 days.

Do not rename the job to `review-gateway`. Branch protection matches required checks by name, and the
job's own check run always succeeds, so it would satisfy the requirement on its own.

Pull requests from forks are skipped on `pull_request` / `pull_request_review` events because their token
cannot post statuses; they are evaluated by the `workflow_run` trigger once CI finishes. A review on a
fork PR is therefore only reflected after the next CI run.

## Making it mandatory (branch protection)

Branch protection and rulesets on **private** repositories need GitHub Pro, Team or Enterprise; on GitHub
Free the API answers `403 Upgrade to GitHub Pro or make this repository public` (this repository
currently does). Without them the status is advisory only.

On the default branch (Settings → Branches → branch protection rule, or Settings → Rules → Rulesets):

| Setting | Value | Why |
| --- | --- | --- |
| Require a pull request before merging | on | Otherwise commits can bypass review entirely. |
| Require status checks to pass | on, add **`review-gateway`** | This is what makes the gateway mandatory. |
| Expected source for `review-gateway` | GitHub Actions | Statuses with the same name posted by people or other apps do not count. Not yet verified on this repository (see DEVLOG). |
| Require status checks: CI jobs (`lint`, `unit`, `integration`, `acceptance`) | on | The gateway checks them too; requiring them directly gives clearer feedback. |
| Do not allow bypassing the above settings (classic: *Include administrators*) | on | Otherwise admins can merge past a failing gateway. |
| Allow force pushes / deletions | off | Keeps protected history intact. |
| Require review from Code Owners, with `.github/workflows/` in `CODEOWNERS` | recommended | On `pull_request`, a PR runs its own copy of the workflow, so changes to it need a trusted reviewer. |

Leave *Required approvals* at 0 or 1 as you prefer: the gateway enforces its own approval rules (latest
review per reviewer, head commit only, no self/bot/excluded approvals).

**Merge queue.** If *Require merge queue* is on, the workflow also runs on `merge_group` and posts
`review-gateway` on the queue's temporary commit, so queued pull requests do not stall. The target's CI
workflow must trigger on `merge_group` as well, or its required checks will stall the queue instead.

**Audit branch.** Protect `gateway-audit` too: block force pushes and deletions. The log is hash-chained and
`verify` rejects any commit that changes an existing line, but a force push that rewrites the whole
branch consistently can only be prevented by the server.

## Audit log

Every decision the workflow makes is appended by its `audit` job (the only job with `contents: write`)
to the orphan branch `gateway-audit`, as one JSON line in `audit/YYYY-MM.jsonl`. Each record carries
`prev_hash` and `hash` = SHA-256 of the canonical JSON of the record without `hash`, so records form a
chain starting from 64 zeros. From a clone of the repository:

```sh
python -m gateway.audit verify --branch gateway-audit   # exit 0 OK, 1 broken (names the first bad record)
python -m gateway.audit export --since 2026-12-01 --format csv > decisions.csv
```
