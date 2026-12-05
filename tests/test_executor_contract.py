import json

from mac.executor_contract import EvidenceContract, MutationOwners, Owner, contract, policy_text


def test_worker_policy_materializes_typed_contract_without_prose_drift():
    marker, payload = policy_text().splitlines()
    assert marker == "mac.executor_policy.v1"
    result = json.loads(payload)
    assert result == contract()
    assert result["evidence"]["schema"] == EvidenceContract().schema
    assert result["evidence"]["environment_delta_field"] == "verification.environment_delta"
    assert result["mutation_owners"]["new_file_commit"] == Owner.HOST
    assert result["mutation_owners"]["canonical_sync"] == Owner.HOST
    assert MutationOwners().publication == Owner.HOST
    assert result["repository_access"] == {
        "prepared_task_worktree": "read_write",
        "registered_source": "read_only",
    }


def test_prompt_new_file_ownership_uses_the_execution_contract():
    from mac.executor_scope import NEW_FILE_COMMIT_RULE

    assert json.loads(NEW_FILE_COMMIT_RULE) == {"new_file_commit_owner": Owner.HOST}
