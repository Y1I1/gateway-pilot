"""The audit log on an orphan git branch, written with plumbing so no checkout is touched."""

import base64
import json
import os
import random
import subprocess  # nosec B404
import tempfile
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from gateway.audit.chain import (
    LOG_FILE,
    AuditError,
    ChainReport,
    DecisionEntry,
    append_records,
    find_rewrite,
    verify_chain,
)

AUTHOR = {
    "GIT_AUTHOR_NAME": "github-actions[bot]",
    "GIT_AUTHOR_EMAIL": "41898282+github-actions[bot]@users.noreply.github.com",
    "GIT_COMMITTER_NAME": "github-actions[bot]",
    "GIT_COMMITTER_EMAIL": "41898282+github-actions[bot]@users.noreply.github.com",
}


@dataclass(frozen=True)
class AppendResult:
    commit: str | None
    attempts: int
    records: list[dict[str, Any]]


def auth_env(token: str | None, server_url: str) -> dict[str, str]:
    """Git config (via environment, so the token never appears in process arguments) that
    authenticates HTTPS git operations against ``server_url`` the way actions/checkout does."""
    if not token:
        return {}
    basic = base64.b64encode(f"x-access-token:{token}".encode()).decode()
    return {
        "GIT_CONFIG_COUNT": "1",
        "GIT_CONFIG_KEY_0": f"http.{server_url.rstrip('/')}/.extraheader",
        "GIT_CONFIG_VALUE_0": f"AUTHORIZATION: basic {basic}",
    }


class GitAuditStore:
    def __init__(
        self,
        repo_dir: Path,
        *,
        remote: str = "origin",
        branch: str = "gateway-audit",
        retries: int = 5,
        backoff: float = 0.5,
        sleep: Callable[[float], None] = time.sleep,
        env: Mapping[str, str] | None = None,
    ) -> None:
        self._repo = repo_dir
        self._remote = remote
        self._branch = branch
        self._tracking = f"refs/remotes/{remote}/{branch}"
        self._retries = retries
        self._backoff = backoff
        self._sleep = sleep
        self._env = dict(env or {})

    def append(self, entries: Sequence[DecisionEntry]) -> AppendResult:
        """Fetch, append, push; on a rejected push start over, at most ``retries`` more times."""
        if not entries:
            return AppendResult(None, 0, [])
        attempts = self._retries + 1
        for attempt in range(1, attempts + 1):
            parent = self._fetch()
            files = self._read_files(parent) if parent else {}
            changed, records = append_records(files, entries)
            commit = self._commit(parent, changed, f"audit: {len(records)} record(s)")
            if self._push(commit):
                return AppendResult(commit, attempt, records)
            if attempt < attempts:
                self._sleep(self._delay(attempt))
        raise AuditError(f"push to {self._branch} rejected {attempts} times")

    def verify(self) -> ChainReport:
        tip = self._fetch()
        if tip is None:
            return ChainReport(0, "", f"branch {self._branch} not found on {self._remote}")
        report = verify_chain(self._read_files(tip))
        if report.ok:
            rewrite = self._first_rewrite(tip)
            if rewrite is not None:
                return replace(report, problem=rewrite)
        return report

    def records(self) -> list[dict[str, Any]]:
        tip = self._fetch()
        if tip is None:
            raise AuditError(f"branch {self._branch} not found on {self._remote}")
        files = self._read_files(tip)
        return [
            json.loads(line)
            for path in sorted(p for p in files if LOG_FILE.match(p))
            for line in files[path].splitlines()
        ]

    def _fetch(self) -> str | None:
        listed = self._git("ls-remote", "--heads", self._remote, f"refs/heads/{self._branch}")
        if not listed.strip():
            return None
        self._git(
            "fetch", "--quiet", "--no-tags", self._remote,
            f"+refs/heads/{self._branch}:{self._tracking}",
        )  # fmt: skip
        return self._git("rev-parse", self._tracking).strip()

    def _read_files(self, commit: str) -> dict[str, bytes]:
        names = self._git("ls-tree", "-r", "--name-only", "-z", commit).split("\0")
        return {
            name: self._run("show", f"{commit}:{name}").stdout
            for name in names
            if LOG_FILE.match(name)
        }

    def _commit(self, parent: str | None, changed: Mapping[str, bytes], message: str) -> str:
        with tempfile.TemporaryDirectory() as tmp:
            index = {"GIT_INDEX_FILE": str(Path(tmp) / "index")}
            if parent:
                self._git("read-tree", parent, env=index)
            else:
                self._git("read-tree", "--empty", env=index)
            for path, content in changed.items():
                blob = self._git("hash-object", "-w", "--no-filters", "--stdin", stdin=content)
                self._git(
                    "update-index", "--add", "--cacheinfo", f"100644,{blob.strip()},{path}",
                    env=index,
                )  # fmt: skip
            tree = self._git("write-tree", env=index).strip()
        parents = ["-p", parent] if parent else []
        return self._git(
            "commit-tree", tree, *parents, "--no-gpg-sign", "-m", message, env=AUTHOR
        ).strip()

    def _push(self, commit: str) -> bool:
        """True if pushed, False if the remote rejected the update (someone else won)."""
        result = self._run(
            "push", "--porcelain", self._remote, f"{commit}:refs/heads/{self._branch}",
            check=False,
        )  # fmt: skip
        if result.returncode == 0:
            return True
        if any(line.startswith("!") for line in result.stdout.decode().splitlines()):
            return False
        raise AuditError(f"git push failed: {result.stderr.decode().strip()}")

    def _first_rewrite(self, tip: str) -> str | None:
        """Earliest commit on the branch that changed or removed an existing log line."""
        log = self._git(
            "log", "--first-parent", "--diff-merges=first-parent", "--no-renames", "--reverse",
            "--format=commit %H %P", "--numstat", tip, "--", "audit/",
        )  # fmt: skip
        suspects: list[tuple[str, str]] = []
        commit, parent = "", ""
        for line in log.splitlines():
            if line.startswith("commit "):
                commit, _, parents = line[len("commit ") :].partition(" ")
                parent = parents.split(" ")[0]
            elif line and parent:
                deleted, path = line.split("\t")[1:3]
                if deleted != "0" and LOG_FILE.match(path):
                    suspects.append((commit, parent))
        for commit, parent in suspects:
            where = find_rewrite(self._read_files(parent), self._read_files(commit))
            if where is not None:
                return (
                    f"commit {commit[:7]} changed or removed {where}"
                    " (the log must only ever be appended to)"
                )
        return None

    def _delay(self, attempt: int) -> float:
        # Jitter only spreads retries out; it has no security role.
        jitter = random.uniform(0.5, 1.0)  # nosec B311
        return float(min(self._backoff * 2 ** (attempt - 1), 4.0) * jitter)

    def _git(
        self, *args: str, stdin: bytes | None = None, env: Mapping[str, str] | None = None
    ) -> str:
        return self._run(*args, stdin=stdin, env=env).stdout.decode()

    def _run(
        self,
        *args: str,
        stdin: bytes | None = None,
        env: Mapping[str, str] | None = None,
        check: bool = True,
    ) -> subprocess.CompletedProcess[bytes]:
        # git from PATH with an argument list and no shell; arguments are never interpolated.
        result = subprocess.run(  # nosec B603 B607
            ["git", *args],
            cwd=self._repo,
            input=stdin,
            capture_output=True,
            check=False,
            env={
                **os.environ,
                "LC_ALL": "C",
                "GIT_TERMINAL_PROMPT": "0",
                **self._env,
                **(env or {}),
            },
        )
        if check and result.returncode != 0:
            raise AuditError(f"git {args[0]} failed: {result.stderr.decode().strip()}")
        return result
