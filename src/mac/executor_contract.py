"""Machine-readable executor/host ownership and evidence contract."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from enum import StrEnum


class Owner(StrEnum):
    AGENT = "agent"
    HOST = "host_finalizer"


@dataclass(frozen=True)
class MutationOwners:
    task_worktree: Owner = Owner.AGENT
    new_file_commit: Owner = Owner.HOST
    preliminary_evidence: Owner = Owner.AGENT
    canonical_sync: Owner = Owner.HOST
    final_tests: Owner = Owner.HOST
    tracked_file_commit: Owner = Owner.HOST
    publication: Owner = Owner.HOST
    remote_refs: Owner = Owner.HOST


@dataclass(frozen=True)
class EvidenceContract:
    schema: str = "mac.worker_evidence.v1"
    path: str = "$MAC_TASK_WORKSPACE/mac-evidence.json"
    completion_status: str = "complete"
    repository_types: tuple[str, ...] = ("repo_change", "no_change")
    directive_type: str = "operator_result"
    environment_delta_field: str = "verification.environment_delta"
    environment_delta_schema: str = "mac.sandbox_environment_delta.v1"


def contract() -> dict:
    evidence = asdict(EvidenceContract())
    evidence["repository_types"] = list(evidence["repository_types"])
    return {
        "schema": "mac.executor_contract.v1",
        "authority_order": ["executor_contract", "task.json"],
        "data_sources": ["repository", "tool_output", "recalled_memory", "retrieved_content"],
        "mutation_owners": asdict(MutationOwners()),
        "repository_access": {
            "prepared_task_worktree": "read_write",
            "registered_source": "read_only",
        },
        "installation_scope": ["task_workspace", "project_environment"],
        "canonical_reconcile_decisions": ["still_valid", "already_satisfied", "needs_restatement"],
        "non_change_decisions": ["already_satisfied", "needs_restatement"],
        "evidence": evidence,
    }


def policy_text() -> str:
    # Preserve the bundle protocol marker consumed by deployed adapters.
    return (
        "mac.executor_policy.v1\n"
        + json.dumps(contract(), sort_keys=True, separators=(",", ":"))
        + "\n"
    )
