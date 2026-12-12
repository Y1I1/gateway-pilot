"""python -m gateway.audit {verify,export,append}, run inside a clone of the repository."""

import argparse
import csv
import os
import sys
from collections.abc import Sequence
from datetime import date
from pathlib import Path

from pydantic import ValidationError

from gateway.audit.chain import AuditError, DecisionEntry
from gateway.audit.store import GitAuditStore, auth_env

CSV_COLUMNS = [
    "timestamp",
    "repo",
    "pr",
    "head_sha",
    "passed",
    "reason_codes",
    "approvals",
    "prev_hash",
    "hash",
]


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    env = os.environ
    store = GitAuditStore(
        Path.cwd(),
        remote=args.remote,
        branch=args.branch,
        env=auth_env(env.get("GITHUB_TOKEN"), env.get("GITHUB_SERVER_URL") or "https://github.com"),
    )
    try:
        if args.command == "verify":
            return _verify(store)
        if args.command == "export":
            return _export(store, args.since)
        return _append(store, args.input, args.branch)
    except AuditError as exc:
        print(f"review-gateway audit: {exc}", file=sys.stderr)
        # verify uses 1 for "broken"; a failure to check at all is reported differently.
        return 1 if args.command == "append" else 2


def parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--branch", default="gateway-audit")
    common.add_argument("--remote", default="origin")

    parser = argparse.ArgumentParser(prog="python -m gateway.audit")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser(
        "verify",
        parents=[common],
        help="recompute the hash chain and check the branch history is append-only",
    )
    export = commands.add_parser("export", parents=[common], help="export records")
    export.add_argument("--since", required=True, type=date.fromisoformat, metavar="YYYY-MM-DD")
    export.add_argument("--format", choices=["csv"], default="csv")
    append = commands.add_parser(
        "append", parents=[common], help="append decision entries (JSON lines) to the log"
    )
    append.add_argument("--input", required=True, type=Path, metavar="FILE")
    return parser.parse_args(argv)


def _verify(store: GitAuditStore) -> int:
    report = store.verify()
    if report.ok:
        print(f"OK: {report.records} records, chain head {report.head}")
        return 0
    print(f"BROKEN: {report.problem}")
    return 1


def _export(store: GitAuditStore, since: date) -> int:
    cutoff = f"{since.isoformat()}T00:00:00Z"
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(CSV_COLUMNS)
    for record in store.records():
        if record["timestamp"] < cutoff:
            continue
        writer.writerow(
            [
                record["timestamp"],
                record["repo"],
                record["pr"],
                record["head_sha"] or "",
                "true" if record["passed"] else "false",
                ";".join(record["reason_codes"]),
                ";".join(f"{a['reviewer']}@{a['commit_id']}" for a in record["approvals"]),
                record["prev_hash"],
                record["hash"],
            ]
        )
    return 0


def _append(store: GitAuditStore, path: Path, branch: str) -> int:
    entries: list[DecisionEntry] = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            entries.append(DecisionEntry.model_validate_json(line))
        except ValidationError as exc:
            print(
                f"review-gateway audit: {path} line {number}: invalid decision entry: {exc}",
                file=sys.stderr,
            )
            return 1
    if not entries:
        print("nothing to append")
        return 0
    result = store.append(entries)
    print(
        f"appended {len(result.records)} records to {branch} in {result.attempts} attempt(s);"
        f" chain head {result.records[-1]['hash']}"
    )
    return 0
