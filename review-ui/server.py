"""Review UI: a local, read-only review surface over review-gateway.

Run:  uv run --project review-ui python review-ui/server.py   (then open http://127.0.0.1:8765)

What it does
------------
For every open pull request it fetches, from the GitHub REST API:
  * the PR itself and its changed files (the diff, split into hunks),
  * the ``review-gateway`` commit status that the gateway workflow posted on the head commit,
  * the reviews and check runs on the head commit,
  * the hash-chained audit log on the ``gateway-audit`` branch.

It then
  * re-runs the gateway's own policy (``gateway.policy.evaluate``) on the same data, with the
    same configuration the workflow uses (parsed from ``review-gateway.yml``), and
  * re-verifies the audit chain with the gateway's own ``gateway.audit.verify_chain``.

Nothing here writes to GitHub. The app holds no write permission: approving happens on GitHub.

Data modes
----------
  live (default)       read GitHub now.
  --record DIR         read GitHub now and save every response into DIR.
  --offline DIR        replay responses saved with --record. The page shows a banner saying the
                       data is a capture and when it was taken. Nothing is ever invented.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from collections.abc import Mapping
from datetime import UTC, datetime
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlencode, urlparse

import httpx
from gateway.audit import verify_chain
from gateway.github import snapshot_data, validate_repo
from gateway.policy import ReasonCode, evaluate
from gateway.policy.engine import latest_reviews
from gateway.policy.models import PullRequestSnapshot

HERE = Path(__file__).resolve().parent
STATIC = HERE / "static"
WORKFLOW = HERE.parent / ".github" / "workflows" / "review-gateway.yml"
API = "https://api.github.com"
CONTEXT = "review-gateway"
AUDIT_BRANCH = "gateway-audit"

# Plain-English meaning of each reason code the gateway can emit, and what a reviewer should do.
# Keys are the gateway's own ReasonCode values; a test checks every code is covered.
REASON_GUIDE: dict[str, dict[str, str]] = {
    "NO_HUMAN_APPROVAL": {
        "title": "No human has approved this exact commit",
        "action": "Read the change. If you accept it, approve it on GitHub.",
    },
    "INSUFFICIENT_APPROVALS": {
        "title": "Not enough human approvals yet",
        "action": "Another eligible human reviewer needs to approve.",
    },
    "STALE_APPROVAL": {
        "title": "An approval was given to an older commit",
        "action": "The code changed after it was approved. Review the new commit again.",
    },
    "SELF_APPROVAL": {
        "title": "The author approved their own change",
        "action": "Someone other than the author must approve.",
    },
    "BOT_APPROVAL": {
        "title": "A bot approved, and bots never count",
        "action": "A human must approve. AI or bot approvals are ignored by design.",
    },
    "EXCLUDED_REVIEWER": {
        "title": "The approver is on the excluded list",
        "action": "A reviewer not on the exclusion list must approve.",
    },
    "CHANGES_REQUESTED": {
        "title": "A reviewer has requested changes",
        "action": "The author must address the requested changes first.",
    },
    "CHECK_MISSING": {
        "title": "A required test suite has not reported",
        "action": "Wait for CI to finish, or find out why it did not run.",
    },
    "CHECK_FAILED": {
        "title": "A required test suite did not pass",
        "action": "Do not approve until CI is green on this commit.",
    },
    "CHECK_ON_OLD_COMMIT": {
        "title": "Tests only ran on an older commit",
        "action": "CI must run on the current head commit.",
    },
    "MALFORMED_SNAPSHOT": {
        "title": "GitHub data could not be read reliably",
        "action": "The gateway failed closed. Re-run it.",
    },
    "MALFORMED_CONFIG": {
        "title": "The gateway configuration is invalid",
        "action": "Fix the workflow configuration. The gateway failed closed.",
    },
    "INTERNAL_ERROR": {
        "title": "The gateway hit an error",
        "action": "The gateway failed closed. Re-run it and check the job log.",
    },
}
assert set(REASON_GUIDE) == {code.value for code in ReasonCode}


# --------------------------------------------------------------------------- configuration


def workflow_config(text: str) -> dict[str, Any]:
    """The policy configuration the gateway workflow passes to ``gateway.run``.

    Read from the workflow file itself, so the re-evaluation here cannot drift from it.
    """
    return {
        "required_checks": re.findall(r"--required-check\s+([^\s\\]+)", text),
        "excluded_reviewers": re.findall(r"--exclude-reviewer\s+'([^']+)'", text),
        "min_approvals": int(m.group(1))
        if (m := re.search(r"--min-approvals\s+(\d+)", text))
        else 1,
    }


def default_repo() -> str | None:
    """OWNER/REPO of this checkout's origin remote, if it is on github.com."""
    try:
        url = subprocess.run(
            ["git", "-C", str(HERE), "remote", "get-url", "origin"],
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return None
    match = re.search(r"github\.com[:/]([^/]+/[^/]+?)(?:\.git)?$", url)
    return match.group(1) if match else None


def find_token() -> str | None:
    """GITHUB_TOKEN / GH_TOKEN, else the GitHub CLI's login. None means anonymous reads."""
    for name in ("GITHUB_TOKEN", "GH_TOKEN"):
        if os.environ.get(name):
            return os.environ[name]
    gh = shutil.which("gh")
    if gh:
        try:
            out = subprocess.run(
                [gh, "auth", "token"], capture_output=True, text=True, timeout=10, check=True
            ).stdout.strip()
            return out or None
        except (OSError, subprocess.SubprocessError):
            return None
    return None


# --------------------------------------------------------------------------- GitHub access


class GitHubReader:
    """GET-only GitHub client with a short in-memory cache and optional record/replay."""

    TTL = 20.0  # seconds; keeps the page snappy without showing stale verdicts for long

    def __init__(
        self,
        token: str | None,
        *,
        record_dir: Path | None = None,
        offline_dir: Path | None = None,
    ) -> None:
        self.offline_dir = offline_dir
        self.record_dir = record_dir
        self._memo: dict[str, tuple[float, Any]] = {}
        headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "review-gateway-ui",
        }
        if token:
            headers["Authorization"] = f"Bearer {token}"
        self.authenticated = bool(token)
        self._http = (
            None if offline_dir else httpx.Client(base_url=API, headers=headers, timeout=30)
        )
        if record_dir:
            record_dir.mkdir(parents=True, exist_ok=True)
            (record_dir / "captured_at.txt").write_text(_now(), encoding="utf-8")

    @property
    def captured_at(self) -> str | None:
        if not self.offline_dir:
            return None
        path = self.offline_dir / "captured_at.txt"
        return path.read_text(encoding="utf-8").strip() if path.exists() else "unknown time"

    def get(self, path: str, params: Mapping[str, str] | None = None) -> Any:
        key = path + ("?" + urlencode(sorted(params.items())) if params else "")
        if self.offline_dir:
            file = self.offline_dir / _cache_name(key)
            if not file.exists():
                raise LookupError(f"not in the offline capture: {key}")
            return json.loads(file.read_text(encoding="utf-8"))
        hit = self._memo.get(key)
        if hit and time.monotonic() - hit[0] < self.TTL:
            return hit[1]
        assert self._http is not None
        response = self._http.get(path, params=dict(params or {}))
        if response.status_code == 404:
            raise LookupError(f"GitHub has no {path}")
        response.raise_for_status()
        body = response.json()
        self._memo[key] = (time.monotonic(), body)
        if self.record_dir:
            (self.record_dir / _cache_name(key)).write_text(json.dumps(body), encoding="utf-8")
        return body


def _cache_name(key: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9]+", "_", key).strip("_")[:80]
    return f"{slug}-{hashlib.sha256(key.encode()).hexdigest()[:12]}.json"


def _now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


# --------------------------------------------------------------------------- deck building


def split_hunks(patch: str | None) -> list[dict[str, Any]]:
    """Split a unified-diff patch into hunks: one flashcard each."""
    if not patch:
        return []
    hunks: list[dict[str, Any]] = []
    for line in patch.splitlines():
        if line.startswith("@@") or not hunks:
            hunks.append({"header": line if line.startswith("@@") else "", "lines": []})
            if line.startswith("@@"):
                continue
        hunks[-1]["lines"].append(line)
    for hunk in hunks:
        hunk["added"] = sum(1 for x in hunk["lines"] if x.startswith("+"))
        hunk["removed"] = sum(1 for x in hunk["lines"] if x.startswith("-"))
    return hunks


def audit_log(gh: GitHubReader, repo: str) -> dict[str, Any]:
    """All records on the audit branch, plus the gateway's own chain verification."""
    try:
        listing = gh.get(f"/repos/{repo}/contents/audit", {"ref": AUDIT_BRANCH})
    except LookupError:
        return {"records": [], "chain": {"ok": False, "problem": "No audit branch found."}}
    files: dict[str, bytes] = {}
    for item in listing:
        if item.get("type") == "file" and item["name"].endswith(".jsonl"):
            blob = gh.get(f"/repos/{repo}/git/blobs/{item['sha']}")
            files[item["path"]] = base64.b64decode(blob["content"])
    report = verify_chain(files)
    records = [
        json.loads(line)
        for path in sorted(files)
        for line in files[path].splitlines()
        if line.strip()
    ]
    return {
        "records": records,
        "chain": {
            "ok": report.ok,
            "records": report.records,
            "head": report.head,
            "problem": report.problem,
        },
        "branch_url": f"https://github.com/{repo}/commits/{AUDIT_BRANCH}",
    }


def explain(codes: list[str]) -> list[dict[str, str]]:
    """Plain-English titles for an audit record's reason codes (duplicates collapsed)."""
    return [
        {"code": c, **REASON_GUIDE.get(c, {"title": c, "action": ""})} for c in dict.fromkeys(codes)
    ]


HUMAN_CODES = {
    "NO_HUMAN_APPROVAL",
    "INSUFFICIENT_APPROVALS",
    "STALE_APPROVAL",
    "SELF_APPROVAL",
    "BOT_APPROVAL",
    "EXCLUDED_REVIEWER",
}


def lane(item: Mapping[str, Any]) -> str:
    """Board column for a PR: done, ready, fix (author must act) or human (reviewer must act)."""
    if item["state"] == "closed":
        return "done"
    if item["gateway"] == "success" and not item["codes"]:
        return "ready"
    if any(code not in HUMAN_CODES for code in item["codes"]):
        return "fix"
    return "human"


def pr_summary(pr: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "number": pr["number"],
        "title": pr["title"],
        "author": pr["user"]["login"],
        "author_is_bot": pr["user"].get("type") == "Bot",
        "head_sha": pr["head"]["sha"],
        "updated_at": pr.get("updated_at"),
        "draft": pr.get("draft", False),
        "state": pr.get("state"),
        "merged_at": pr.get("merged_at"),
        "merged_by": (pr.get("merged_by") or {}).get("login"),
    }


def build_deck(gh: GitHubReader, repo: str, number: int, config: Mapping[str, Any]) -> dict:
    pr = gh.get(f"/repos/{repo}/pulls/{number}")
    head = pr["head"]["sha"]
    files = gh.get(f"/repos/{repo}/pulls/{number}/files", {"per_page": "100"})
    reviews = gh.get(f"/repos/{repo}/pulls/{number}/reviews", {"per_page": "100"})
    checks = gh.get(
        f"/repos/{repo}/commits/{head}/check-runs", {"filter": "latest", "per_page": "100"}
    )["check_runs"]
    statuses = gh.get(f"/repos/{repo}/commits/{head}/statuses", {"per_page": "100"})

    # The newest review-gateway status on the head commit: what GitHub enforces right now.
    posted = next((s for s in statuses if s.get("context") == CONTEXT), None)
    history = [s for s in statuses if s.get("context") == CONTEXT]

    # The gateway's own policy, re-run here on the same data, as a cross-check.
    data = snapshot_data(pr, reviews, checks)
    decision = evaluate(data, config)
    try:
        latest = latest_reviews(PullRequestSnapshot.model_validate(data).reviews)
    except ValueError:
        latest = []

    audit = audit_log(gh, repo)
    mine = [(i, r) for i, r in enumerate(audit["records"], 1) if r.get("pr") == number]

    return {
        "repo": repo,
        "pr": {
            **pr_summary(pr),
            "body": pr.get("body") or "",
            "url": pr["html_url"],
            "files_url": pr["html_url"] + "/files",
            "review_url": pr["html_url"] + "/files#submit-review",
            "head_ref": pr["head"]["ref"],
            "base_ref": pr["base"]["ref"],
            "additions": pr.get("additions"),
            "deletions": pr.get("deletions"),
            "changed_files": pr.get("changed_files"),
            "created_at": pr.get("created_at"),
        },
        "files": [
            {
                "filename": f["filename"],
                "status": f["status"],
                "additions": f["additions"],
                "deletions": f["deletions"],
                "url": f.get("blob_url"),
                "hunks": split_hunks(f.get("patch")),
                "too_large": f.get("patch") is None and f["status"] != "removed",
            }
            for f in files
        ],
        "checks": [
            {
                "name": c["name"],
                "conclusion": c["conclusion"],
                "status": c["status"],
                "url": c.get("html_url"),
                "required": c["name"] in config["required_checks"],
            }
            for c in checks
        ],
        "reviews": [
            {
                "login": r.user_login,
                "type": r.user_type,
                "state": r.state.value,
                "commit_id": r.commit_id,
                "on_head": r.commit_id == head,
            }
            for r in latest
        ],
        "posted_status": None
        if posted is None
        else {
            "state": posted["state"],
            "description": posted["description"],
            "created_at": posted["created_at"],
            "creator": (posted.get("creator") or {}).get("login"),
            "target_url": posted.get("target_url"),
            "history": len(history),
        },
        "recheck": {
            "passed": decision.passed,
            "reasons": [
                {"code": r.code.value, "message": r.message, **REASON_GUIDE[r.code.value]}
                for r in decision.reasons
            ],
            "config": dict(config),
            "matches_posted": posted is not None
            and (posted["state"] == "success") == decision.passed,
        },
        "audit": {
            "chain": audit["chain"],
            "total": len(audit["records"]),
            "branch_url": audit.get("branch_url"),
            "entries": [
                {
                    **r,
                    "on_head": r.get("head_sha") == head,
                    "position": position,
                    "reasons": explain(r.get("reason_codes", [])),
                }
                for position, r in mine
            ],
        },
    }


# --------------------------------------------------------------------------- HTTP server


class App:
    def __init__(self, gh: GitHubReader, repo: str, config: Mapping[str, Any]) -> None:
        self.gh, self.repo, self.config = gh, repo, config

    def meta(self) -> dict[str, Any]:
        return {
            "repo": self.repo,
            "mode": "offline" if self.gh.offline_dir else "live",
            "captured_at": self.gh.captured_at,
            "authenticated": self.gh.authenticated,
            "config": dict(self.config),
            "fetched_at": _now(),
        }

    def queue(self) -> dict[str, Any]:
        """Open PRs waiting for review, then the most recently closed ones (for their history)."""
        open_prs = self.gh.get(f"/repos/{self.repo}/pulls", {"state": "open", "per_page": "100"})
        closed = self.gh.get(
            f"/repos/{self.repo}/pulls",
            {"state": "closed", "sort": "updated", "direction": "desc", "per_page": "5"},
        )
        return {
            "meta": self.meta(),
            "prs": self._items(open_prs, recheck=True),
            "closed": self._items(closed, recheck=False),
        }

    def _items(self, prs: list[dict[str, Any]], *, recheck: bool) -> list[dict[str, Any]]:
        items = []
        for pr in prs:
            head = pr["head"]["sha"]
            statuses = self.gh.get(
                f"/repos/{self.repo}/commits/{head}/statuses", {"per_page": "100"}
            )
            posted = next((s for s in statuses if s.get("context") == CONTEXT), None)
            item = {
                **pr_summary(pr),
                "note": (pr.get("body") or "").strip()[:160],
                "gateway": posted["state"] if posted else "none",
                "gateway_text": posted["description"] if posted else "No gateway status yet.",
                "codes": [],
            }
            if recheck:
                # Same policy code and data as the PR view, so the board's lanes match it.
                reviews = self.gh.get(
                    f"/repos/{self.repo}/pulls/{pr['number']}/reviews", {"per_page": "100"}
                )
                checks = self.gh.get(
                    f"/repos/{self.repo}/commits/{head}/check-runs",
                    {"filter": "latest", "per_page": "100"},
                )["check_runs"]
                decision = evaluate(snapshot_data(pr, reviews, checks), self.config)
                item["codes"] = list(dict.fromkeys(r.code.value for r in decision.reasons))
            item["lane"] = lane(item)
            items.append(item)
        return items


def make_handler(app: App) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            path = urlparse(self.path).path
            try:
                if path == "/api/queue":
                    return self._json(app.queue())
                if path == "/api/audit":
                    log = audit_log(app.gh, app.repo)
                    for record in log["records"]:
                        record["reasons"] = explain(record.get("reason_codes", []))
                    return self._json({"meta": app.meta(), **log})
                if m := re.fullmatch(r"/api/pr/(\d+)", path):
                    deck = build_deck(app.gh, app.repo, int(m.group(1)), app.config)
                    return self._json({"meta": app.meta(), **deck})
                if path in ("/", "/index.html"):
                    return self._file(STATIC / "index.html", "text/html; charset=utf-8")
                if path in ("/app.js", "/style.css"):
                    kind = "text/javascript" if path.endswith(".js") else "text/css"
                    return self._file(STATIC / path[1:], kind + "; charset=utf-8")
                self.send_error(HTTPStatus.NOT_FOUND)
            except (LookupError, httpx.HTTPError) as exc:
                self._json({"error": str(exc)}, HTTPStatus.BAD_GATEWAY)

        def _json(self, body: Any, status: HTTPStatus = HTTPStatus.OK) -> None:
            data = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _file(self, file: Path, kind: str) -> None:
            data = file.read_bytes()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, fmt: str, *args: Any) -> None:
            sys.stderr.write("review-ui: " + fmt % args + "\n")

    return Handler


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--repo", help="OWNER/REPO (default: this checkout's origin)")
    parser.add_argument("--port", type=int, default=8765)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--record", type=Path, metavar="DIR", help="save live responses to DIR")
    mode.add_argument("--offline", type=Path, metavar="DIR", help="replay a --record capture")
    args = parser.parse_args(argv)

    repo = args.repo or default_repo()
    if not repo:
        parser.error("could not work out the repository; pass --repo OWNER/REPO")
    validate_repo(repo)
    config = workflow_config(WORKFLOW.read_text(encoding="utf-8"))

    token = None if args.offline else find_token()
    gh = GitHubReader(token, record_dir=args.record, offline_dir=args.offline)
    server = ThreadingHTTPServer(("127.0.0.1", args.port), make_handler(App(gh, repo, config)))
    print(
        f"review-ui: {repo}, {'offline capture ' + str(args.offline) if args.offline else 'live'}"
    )
    if not token and not args.offline:
        print("review-ui: no GitHub token found; using anonymous reads (60 requests/hour).")
    print(f"review-ui: open http://127.0.0.1:{args.port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
