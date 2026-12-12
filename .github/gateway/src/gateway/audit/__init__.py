"""Tamper-evident audit log of gateway decisions, kept on an orphan git branch."""

from gateway.audit.chain import (
    GENESIS_HASH,
    Approval,
    AuditError,
    AuditRecord,
    ChainReport,
    DecisionEntry,
    append_records,
    canonical_json,
    find_rewrite,
    log_path,
    record_hash,
    seal,
    verify_chain,
)
from gateway.audit.entry import decision_entry
from gateway.audit.store import AppendResult, GitAuditStore, auth_env

__all__ = [
    "GENESIS_HASH",
    "AppendResult",
    "Approval",
    "AuditError",
    "AuditRecord",
    "ChainReport",
    "DecisionEntry",
    "GitAuditStore",
    "append_records",
    "auth_env",
    "canonical_json",
    "decision_entry",
    "find_rewrite",
    "log_path",
    "record_hash",
    "seal",
    "verify_chain",
]
