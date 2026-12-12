"""Hash-chained audit records: format, appending and verification. Pure; no git, no I/O."""

import hashlib
import json
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError

GENESIS_HASH = "0" * 64
LOG_FILE = re.compile(r"^audit/\d{4}-\d{2}\.jsonl$")

NonEmptyStr = Annotated[str, StringConstraints(min_length=1)]
Timestamp = Annotated[str, StringConstraints(pattern=r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")]
Sha256Hex = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]


class AuditError(Exception):
    pass


class _Strict(BaseModel):
    model_config = ConfigDict(strict=True, frozen=True, extra="forbid")


class Approval(_Strict):
    reviewer: NonEmptyStr
    commit_id: NonEmptyStr


class DecisionEntry(_Strict):
    """One gateway decision, before it is chained."""

    timestamp: Timestamp  # UTC, second precision, e.g. 2026-12-12T19:04:05Z
    repo: NonEmptyStr
    pr: int = Field(gt=0)
    head_sha: str | None
    passed: bool
    reason_codes: list[str]
    approvals: list[Approval]


class AuditRecord(DecisionEntry):
    prev_hash: Sha256Hex
    hash: Sha256Hex


@dataclass(frozen=True)
class ChainReport:
    records: int
    head: str
    problem: str | None = None

    @property
    def ok(self) -> bool:
        return self.problem is None


def canonical_json(value: object) -> bytes:
    """Sorted keys, no whitespace, UTF-8 (non-ASCII unescaped)."""
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    ).encode("utf-8")


def record_hash(record: Mapping[str, Any]) -> str:
    """SHA-256 of the canonical JSON of ``record`` without its ``hash`` (``prev_hash`` included)."""
    body = {key: value for key, value in record.items() if key != "hash"}
    return hashlib.sha256(canonical_json(body)).hexdigest()


def seal(entry: DecisionEntry, prev_hash: str) -> dict[str, Any]:
    record = {**entry.model_dump(mode="json"), "prev_hash": prev_hash}
    record["hash"] = record_hash(record)
    return record


def log_path(timestamp: str, existing: Iterable[str]) -> str:
    """``audit/YYYY-MM.jsonl`` for the record's month, but never a file before the latest one,
    so that file order stays chain order even when a writer's clock lags."""
    path = f"audit/{timestamp[:7]}.jsonl"
    latest = max((p for p in existing if LOG_FILE.match(p)), default=None)
    return max(path, latest) if latest else path


def append_records(
    files: Mapping[str, bytes], entries: Sequence[DecisionEntry]
) -> tuple[dict[str, bytes], list[dict[str, Any]]]:
    """Chain ``entries`` onto the log in ``files``. Returns the changed files and the records."""
    current = {path: content for path, content in files.items() if LOG_FILE.match(path)}
    prev = _tail_hash(current)
    changed: dict[str, bytes] = {}
    records: list[dict[str, Any]] = []
    for entry in entries:
        path = log_path(entry.timestamp, current)
        record = seal(entry, prev)
        current[path] = changed[path] = current.get(path, b"") + canonical_json(record) + b"\n"
        prev = record["hash"]
        records.append(record)
    return changed, records


def verify_chain(files: Mapping[str, bytes]) -> ChainReport:
    """Check every record's hash and link, in file-name then line order.

    Cannot see a removed or re-hashed *last* record; use ``find_rewrite`` on history for that.
    """
    lines = _lines(files)
    prev = GENESIS_HASH
    for index, (path, number, raw) in enumerate(lines):
        where = f"{path} line {number} (record {index + 1} of {len(lines)})"
        try:
            record = json.loads(raw)
        except ValueError:
            return ChainReport(index, prev, f"{where}: not valid JSON")
        try:
            AuditRecord.model_validate(record)
        except ValidationError as exc:
            error = exc.errors()[0]
            field = ".".join(str(part) for part in error["loc"]) or "record"
            return ChainReport(
                index, prev, f"{where}: does not match the audit schema ({field}: {error['msg']})"
            )
        if record_hash(record) != record["hash"]:
            return ChainReport(index, prev, f"{where}: hash does not match the record's contents")
        if record["prev_hash"] != prev:
            return ChainReport(
                index,
                prev,
                f"{where}: prev_hash does not match the previous record's hash"
                " (a record was deleted, inserted or reordered)",
            )
        prev = record["hash"]
    return ChainReport(len(lines), prev)


def find_rewrite(before: Mapping[str, bytes], after: Mapping[str, bytes]) -> str | None:
    """First log line present in ``before`` that ``after`` no longer has unchanged, if any."""
    for path in sorted(p for p in before if LOG_FILE.match(p)):
        old = before[path].splitlines()
        new = after.get(path, b"").splitlines()
        for index, line in enumerate(old):
            if index >= len(new) or new[index] != line:
                return f"{path} line {index + 1}"
    return None


def _lines(files: Mapping[str, bytes]) -> list[tuple[str, int, bytes]]:
    return [
        (path, number, raw)
        for path in sorted(p for p in files if LOG_FILE.match(p))
        for number, raw in enumerate(files[path].splitlines(), start=1)
    ]


def _tail_hash(files: Mapping[str, bytes]) -> str:
    lines = _lines(files)
    if not lines:
        return GENESIS_HASH
    path, number, raw = lines[-1]
    try:
        value = json.loads(raw)["hash"]
    except (ValueError, TypeError, KeyError) as exc:
        raise AuditError(f"cannot append: {path} line {number} has no readable hash") from exc
    if not isinstance(value, str):
        raise AuditError(f"cannot append: {path} line {number} has no readable hash")
    return value
