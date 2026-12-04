"""Autonomous task executor (extracted from the deploy heredoc — loop-01).

This is the process the MacWorker spawns per claimed task. It builds a prompt,
runs an authenticated coding-agent CLI inside a mandatory OpenShell sandbox in
the task's git worktree, then derives **honest,
deterministic** evidence from real git state (or, for non-repo work, records the
agent's output as an *unverified* operator_result — never a fabricated pass).

Previously this lived as ~500 lines of Python inside a bash heredoc in
``deploy/deploy-mac-fleet.sh`` — untestable and prone to drift. It now lives
here as an importable, unit-tested module; the deploy writes only a 2-line shim
that calls :func:`main`.

Three capabilities beyond the original:

* **Telemetry path** — every run emits executor-scoped observations
  (``layer="executor"``, ``executor.*``) to the hub so the autonomous loop is
  visible distinctly from the per-command audit trail.
* **Memory feed (deployment gets smarter over time)** — before running, the
  executor *recalls* prior "deployment lessons" for the project and injects
  them into the agent prompt; after running, it *records* a structured
  ``deployment_learning`` memory from the outcome, so recall improves with
  every task the fleet completes.
* **Automatic task sizing** — before running the agent, the executor inspects
  the task title and description for "plan" signals (conjunctions of verbs,
  numbered steps, multi-phase language, excessive scope).  When signals are
  found the agent receives an explicit instruction to call ``add_child_tasks``
  via the MAC API and write evidence_type=plan_decomposed, which causes the
  parent to block on its children.  A post-run hook (``maybe_auto_decompose``)
  also reads the agent's output for a ``plan_steps`` JSON block and auto-posts
  child tasks when the agent explicitly declares them.

All hub I/O is best-effort and gated on hub env (URL + token): absent those,
the executor still runs and writes evidence — it just doesn't emit telemetry,
recall, or record. The HTTP seam (:func:`_hub_post` / :func:`_hub_get`) and the
agent runner are injectable so the logic is testable without a live hub.

Optional OpenShell sandboxing (sandbox-01): the agent already runs ``--yolo``
(Hermes' own approval prompts bypassed). When ``MAC_OPENSHELL_SANDBOX`` is set,
:func:`_maybe_wrap_openshell` launches that invocation as a confined child of an
OpenShell sandbox, which then enforces *all* guardrails (filesystem, syscall,
and deny-by-default network egress) from a declarative policy. Default OFF —
the wrap is a pure argv transform, so behavior is unchanged unless enabled. See
``docs/openshell-sandbox.md``.
"""

from __future__ import annotations

import ctypes
import hashlib
import json
import os
import re as _re
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional

from mac import relay_observability
from mac.atomic_file import atomic_write_text
from mac.agent_command import PROMPT_SENTINEL
from mac.models import (
    REPORT_REPOSITORY_ACCESS_SCHEMA,
    REPORT_REPOSITORY_READ_ONLY_MODE,
    metadata_declares_read_only_report_repository,
    metadata_declares_report_deliverable,
)
from mac.repository_access_env import read_only_repository_content_digest
from mac.requirement_coverage import evaluate_requirement_coverage
from mac.semantic_acceptance import evaluate_acceptance
from mac.fleet_learning import (
    REPOSITORY_ACCESS_RECORD_TYPE,
    parse_repository_access_learning,
    repository_host,
    task_repository_remote,
)
from mac.evidence_validators import verifier_test_item_problems
from mac.infrastructure_failure import git_transport_failure
from mac.gitops import (
    CanonicalFreshnessResult,
    agent_pull_request,
    canonical_sync_selection_base,
    check_canonical_freshness,
    guarded_push,
    resolve_canonical_publication_target,
    sync_worktree_with_canonical,
)
from mac.openshell_runtime import (
    SANDBOX_BASE_PATH as _SANDBOX_BASE_PATH,
    openshell_required_for_local_agent as _openshell_required_for_local_agent,
    truthy as _truthy,
)
from mac.env_config import (
    env_bool,
    env_str,
    resolve_env_chain,
)
from mac.review_failure_classifier import (
    FinalizerRefusalKind,
    classify_finalizer_refusal,
)
from mac.repository_recovery import RepositoryRecoveryError

PRESERVED_EXECUTOR_WORKTREE_FILENAME = "preserved-executor-worktree.json"
PRESERVED_EXECUTOR_EVIDENCE_FILENAME = "executor-evidence-preserved.json"
BREAK_GLASS_AUTHORIZATION_SCHEMA = "mac.break_glass_authorization.v1"
REPOSITORY_WIP_BUNDLE_SCHEMA = "mac.repository_wip_bundle.v1"
REPOSITORY_WIP_MANIFEST_FILENAME = "repository-wip.json"


class PreservationMissing(RuntimeError):
    """Raised when preserved executor recovery state is absent or unusable."""


@dataclass(frozen=True)
class PreservedExecutorState:
    """Recovery payload saved before a new-file finalizer refusal overwrites evidence."""

    snapshot_path: Path
    evidence_path: Path
    worktree_path: Path
    base_sha: str
    task_branch: str
    untracked_files: List[str]
    staged_new_files: List[str]
    status_porcelain: List[str]
    timestamp: str
    evidence_type: str
    summary: str
    executor_evidence: Dict[str, Any]


def load_preserved_executor_state(workspace: Path) -> PreservedExecutorState:
    """Load the executor state preserved by a new-file finalizer refusal.

    Recovery must fail closed when either artifact is missing; silently returning
    ``None`` would force callers to rediscover whether there is reusable verified
    work.
    """
    snapshot_path = workspace / PRESERVED_EXECUTOR_WORKTREE_FILENAME
    evidence_path = workspace / PRESERVED_EXECUTOR_EVIDENCE_FILENAME
    if not snapshot_path.exists():
        raise PreservationMissing("%s is missing" % snapshot_path.name)
    if not evidence_path.exists():
        raise PreservationMissing("%s is missing" % evidence_path.name)
    try:
        snapshot_raw = json.loads(snapshot_path.read_text(encoding="utf-8"))
        evidence_raw = json.loads(evidence_path.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        raise PreservationMissing("preserved executor state is not valid JSON") from exc
    if not isinstance(snapshot_raw, dict):
        raise PreservationMissing("%s must contain a JSON object" % snapshot_path.name)
    if not isinstance(evidence_raw, dict):
        raise PreservationMissing("%s must contain a JSON object" % evidence_path.name)
    return PreservedExecutorState(
        snapshot_path=snapshot_path,
        evidence_path=evidence_path,
        worktree_path=Path(str(snapshot_raw.get("worktree_path") or "")),
        base_sha=str(snapshot_raw.get("base_sha") or ""),
        task_branch=str(snapshot_raw.get("task_branch") or ""),
        untracked_files=_string_list(snapshot_raw.get("untracked_files")),
        staged_new_files=_string_list(snapshot_raw.get("staged_new_files")),
        status_porcelain=_string_list(snapshot_raw.get("status_porcelain")),
        timestamp=str(snapshot_raw.get("timestamp") or ""),
        evidence_type=str(snapshot_raw.get("evidence_type") or ""),
        summary=str(snapshot_raw.get("summary") or ""),
        executor_evidence=evidence_raw,
    )


NEW_FILE_RECOVERY_SCHEMA = "mac.new_file_recovery.v1"


def recover_from_new_file_refusal(
    task_workspace,
    task: Dict[str, Any],
    *,
    git_runner: Optional[Callable[..., Any]] = None,
    push_runner: Optional[Callable[[Any], Any]] = None,
) -> Dict[str, Any]:
    """Recover a task refused solely for leaving new files uncommitted.

    A new-file finalizer refusal preserves the verified worktree and the
    original executor evidence instead of dropping the agent's work. This
    service reconstitutes that work into a publishable commit:

    1. Load the preserved executor state (fails closed when it is unusable).
    2. Confirm — via :func:`classify_finalizer_refusal` on the preserved
       refusal manifest — that the refusal really was a new-file refusal.
    3. ``git add`` every preserved new file (untracked + staged-but-uncommitted).
    4. Commit them with provenance metadata (task id + recovery reason).
    5. Sync with canonical and attempt a guarded push through the existing
       gitops infrastructure.
    6. Return a structured ``mac.new_file_recovery.v1`` result.

    The ``git_runner`` and ``push_runner`` seams are injectable so the logic is
    unit-testable without a live git worktree or remote. ``git_runner`` defaults
    to :func:`_git` and is called as ``git_runner(args, cwd)``; ``push_runner``
    defaults to :func:`guarded_push` and is called as ``push_runner(target)``.

    Raises
    ------
    RepositoryRecoveryError
        When the preserved state is missing/unusable, the refusal was not a
        new-file refusal, no new files can be recovered, or the commit/push
        fails.
    """
    workspace = Path(task_workspace)
    run_git = git_runner if git_runner is not None else _git
    publisher = push_runner if push_runner is not None else guarded_push

    try:
        preserved = load_preserved_executor_state(workspace)
    except PreservationMissing as exc:
        raise RepositoryRecoveryError("preserved executor state is unusable: %s" % exc) from exc

    refusal_manifest = _read_executor_evidence_payload(workspace)
    repo_section = refusal_manifest.get("repo")
    if not isinstance(repo_section, dict):
        repo_section = {}
    checks_section = refusal_manifest.get("checks")
    if not isinstance(checks_section, list):
        checks_section = []
    refusal_kind = classify_finalizer_refusal(refusal_manifest, repo_section, checks_section)
    if refusal_kind not in (
        FinalizerRefusalKind.untracked_new_files,
        FinalizerRefusalKind.staged_new_files,
    ):
        raise RepositoryRecoveryError(
            "preserved refusal is not a new-file refusal: %s" % refusal_kind.value
        )

    worktree = preserved.worktree_path
    if not worktree or not worktree.is_dir():
        raise RepositoryRecoveryError("preserved worktree is missing: %s" % worktree)

    new_files = sorted(
        {
            path
            for path in (*preserved.untracked_files, *preserved.staged_new_files)
            if str(path).strip()
        }
    )
    if not new_files:
        raise RepositoryRecoveryError("preserved state lists no new files to recover")

    recovered_files: List[str] = []
    for path in new_files:
        added = run_git(["add", "--", path], worktree)
        if getattr(added, "returncode", 1) != 0:
            raise RepositoryRecoveryError("could not stage preserved new file: %s" % path)
        recovered_files.append(path)

    staged = run_git(["diff", "--cached", "--quiet"], worktree)
    if getattr(staged, "returncode", 0) != 1:
        raise RepositoryRecoveryError("recovery produced no staged repository change")

    task_id = str(
        task.get("id") or preserved.executor_evidence.get("task", {}).get("id") or ""
    ).strip()
    if not task_id:
        raise RepositoryRecoveryError("preserved task has no id")
    title = str(task.get("title") or task_id).strip()
    commit = run_git(
        [
            "-c",
            "user.email=mac-recovery@nvidia.com",
            "-c",
            "user.name=MAC recovery",
            "commit",
            "-m",
            "Recover MAC task %s: %s" % (task_id, title[:100]),
            "-m",
            "MAC-Recovery-Reason: new-file-finalizer-refusal\nMAC-Recovery-Kind: %s"
            % refusal_kind.value,
        ],
        worktree,
    )
    if getattr(commit, "returncode", 1) != 0:
        detail = (getattr(commit, "stderr", "") or getattr(commit, "stdout", "") or "").strip()
        raise RepositoryRecoveryError("recovery commit failed: %s" % detail)

    canonical_remote = _repository_publication_remote(task)
    canonical_branch = _repository_contract_canonical_branch(task)
    prepared_base_sha = preserved.base_sha or _repository_prepared_base(task)
    lease_id = _repository_lease_id(task)
    destination_branch = preserved.task_branch or _repository_task_branch(task)

    try:
        sync = sync_worktree_with_canonical(worktree, canonical_remote, canonical_branch)
        if str(sync.get("status") or "") not in {"fresh", "rebased"}:
            raise RepositoryRecoveryError(
                "recovery could not synchronize with canonical branch: %s"
                % (sync.get("reason") or sync.get("status"))
            )
        if not lease_id:
            raise RepositoryRecoveryError("repository context is missing repository_lease_id")
        target = resolve_canonical_publication_target(
            worktree=worktree,
            canonical_remote=canonical_remote,
            canonical_branch=canonical_branch,
            destination_branch=destination_branch,
            prepared_base_sha=prepared_base_sha,
            isolation_key="new-file-recovery-%s-%s" % (task_id, lease_id),
        )
        publication = publisher(target)
    except (OSError, ValueError) as exc:
        raise RepositoryRecoveryError(
            "guarded recovery push could not be prepared: %s" % exc
        ) from exc

    if not getattr(publication, "ok", False) or not getattr(publication, "remote_verified", False):
        raise RepositoryRecoveryError(
            "guarded recovery push failed: %s"
            % (getattr(publication, "error", "") or "unknown error")
        )

    return {
        "schema": NEW_FILE_RECOVERY_SCHEMA,
        "status": "complete",
        "task_id": task_id,
        "refusal_kind": refusal_kind.value,
        "recovered_files": recovered_files,
        "recovery_head_sha": getattr(publication, "head_sha", ""),
        "canonical_tip_sha": getattr(publication, "canonical_tip_sha", ""),
        "remote_ref": "refs/heads/%s" % destination_branch if destination_branch else "",
        "remote_verified": bool(getattr(publication, "remote_verified", False)),
        "error": None,
    }


# ---------------------------------------------------------------------------
# Small utilities, hub I/O seam, and plan-detection
# (Extracted to mac.executor_hub_io — re-exported here for backward compat)
# ---------------------------------------------------------------------------
from mac.bus_task_context import (  # noqa: E402
    already_published as bus_already_published,
    bus_context_from_task,
)
from mac.canonical_reconcile import (  # noqa: E402
    head_sha_matches,
    host_still_valid_reconcile,
    is_no_change_reconcile,
)
from mac.executor_hub_io import (  # noqa: E402,F401 - compatibility re-exports
    broadcast_event,
    utcnow,
    sha256_text,
    command_audit_id,
    redacted_arg,
    audit_safe_argv,
    safe_path_component,
    local_agent_id,
    _hub_env,
    _hub_post,
    _hub_post_json,
    _hub_get,
    _hub_put,
    _hub_post_child_tasks,
    _PLAN_TITLE_KEYWORDS,
    _NUMBERED_STEP_RE,
    _BULLET_RE,
    detect_plan_signals,
    _plan_detection_section,
)
from mac.executor_memory import (  # noqa: E402,F401 - compatibility re-exports
    DEPLOYMENT_LEARNING_PREFIX,
    _LESSON_PROMPT_BUDGET,
    _LESSON_STOPWORDS,
    _PLAN_LEARNING_SCHEMA,
    _append_lesson_with_budget,
    _format_learning_content,
    _format_plan_learning_content,
    _lesson_terms,
    _plan_family_terms,
    _string_list,
    _structured_lesson_content,
    _task_project,
    build_learning_record,
    build_plan_learning_record,
    build_telemetry_record,
    emit_telemetry,
    recall_deployment_lessons,
    recall_plan_lessons,
    recall_prior_attempt_lessons,
    record_deployment_learning,
    record_plan_outcome,
)
from mac.executor_scope import (  # noqa: E402,F401 - compatibility re-exports
    MAC_TASK_SUMMARY_BEGIN,
    MAC_TASK_SUMMARY_END,
    NEW_FILE_COMMIT_RULE,
    _SCOPE_LARGE_DESC_CHARS,
    _SCOPE_LARGE_DESC_WORDS,
    _SCOPE_LARGE_REPO_CMDS,
    _compute_scope_signals,
    _lessons_section,
    _nested_dict,
    build_planning_prompt,
    compute_scope_estimate,
    is_plan_decomposed_evidence,
    is_planning_phase,
    maybe_auto_decompose,
    maybe_preflight_scope_estimate,
    needs_scope_estimate,
    recall_scope_lessons,
    record_scope_estimate,
)
from mac.executor_prompt import (
    _run_captured,
    _repository_contract_canonical_branch,
    _repository_contract_canonical_remote,
    _repository_contract_test_command,
    _repository_contract_bootstrap,
    _repository_bootstrap_timeout,
    _repository_lease_id,
    _repository_prepared_base,
    _repository_publication_remote,
    _repository_task_branch,
    clip_process_text,
    task_evidence_type,
    task_is_repo_coupled,
)


def _git(args, cwd, *, timeout: Optional[float] = None):
    argv = ["git", *args]
    if timeout is None:
        return subprocess.run(argv, cwd=str(cwd), capture_output=True, text=True, check=False)
    return _run_captured(argv, Path(cwd), timeout)


def _repository_wip_bundle_limit() -> int:
    """Return the largest bundle that the worker can upload without truncation."""

    raw_per_artifact = os.environ.get("MAC_EVIDENCE_ARTIFACT_MAX_BYTES", "").strip()
    raw_total = os.environ.get("MAC_EVIDENCE_ARTIFACT_TOTAL_MAX_BYTES", "").strip()
    try:
        per_artifact = int(raw_per_artifact) if raw_per_artifact else 5 * 1024 * 1024
    except ValueError:
        per_artifact = 5 * 1024 * 1024
    try:
        total = int(raw_total) if raw_total else 50 * 1024 * 1024
    except ValueError:
        total = 50 * 1024 * 1024
    per_artifact = min(50 * 1024 * 1024, max(0, per_artifact))
    total = min(100 * 1024 * 1024, max(0, total))
    # Reserve half the total budget for the result, logs, and repository
    # context. A bundle larger than this cannot be called durable because the
    # worker evidence layer would truncate it.
    return min(per_artifact, total // 2)


def _write_repository_wip_manifest(workspace: Path, payload: Mapping[str, Any]) -> None:
    destination = workspace / REPOSITORY_WIP_MANIFEST_FILENAME
    descriptor, temporary_raw = tempfile.mkstemp(
        prefix=".%s." % REPOSITORY_WIP_MANIFEST_FILENAME,
        suffix=".tmp",
        dir=str(workspace),
    )
    temporary = Path(temporary_raw)
    try:
        os.fchmod(descriptor, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            json.dump(dict(payload), stream, indent=2, sort_keys=True)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, destination)
        _fsync_regular_file(destination)
        directory = os.open(workspace, os.O_RDONLY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        temporary.unlink(missing_ok=True)


def _fsync_regular_file(path: Path) -> None:
    flags = os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(path, flags)
    try:
        details = os.fstat(descriptor)
        if not stat.S_ISREG(details.st_mode) or details.st_nlink != 1:
            raise PreservationMissing("repository WIP artifact is not a single-link regular file")
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def preserve_repository_wip_bundle(
    task_workspace: Path,
    task: Mapping[str, Any],
) -> Dict[str, Any]:
    """Preserve repository WIP without changing the worktree, index, or HEAD.

    The OpenShell checkout has a sandbox-local ``.git`` directory which is
    deliberately excluded from harvest. A clean agent commit therefore becomes
    ordinary file changes in the authoritative host worktree. This function
    snapshots both that case and ordinary dirty WIP by building a commit through
    a temporary Git index, then writes a lease-bound incremental bundle whose
    prerequisite is recorded by the existing ``repository-worktree.json``.

    The bundle is verified and size-bounded before success is returned. Any
    failure raises so the caller can retain the OpenShell sandbox fail-closed.
    """

    workspace = Path(task_workspace).expanduser().resolve(strict=True)
    context_path = workspace / "repository-worktree.json"
    try:
        context = json.loads(context_path.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001 - caller retains the sandbox
        raise PreservationMissing("repository-worktree.json is missing or invalid") from exc
    if not isinstance(context, dict):
        raise PreservationMissing("repository-worktree.json must contain an object")

    worktree_raw = str(context.get("repository_worktree") or "").strip()
    if not worktree_raw:
        raise PreservationMissing("repository worktree path is missing")
    try:
        worktree = Path(worktree_raw).expanduser().resolve(strict=True)
        worktree.relative_to(workspace)
    except (OSError, ValueError) as exc:
        raise PreservationMissing("repository worktree is outside the task workspace") from exc

    def run_git(
        args: List[str],
        *,
        environment: Optional[Mapping[str, str]] = None,
        timeout: float = 120.0,
    ) -> subprocess.CompletedProcess[str]:
        env = dict(os.environ)
        # The task executor may itself run under Git plumbing environment
        # variables. Never let ambient routing redirect preservation away from
        # the host-authored worktree validated above.
        for name in (
            "GIT_ALTERNATE_OBJECT_DIRECTORIES",
            "GIT_CEILING_DIRECTORIES",
            "GIT_COMMON_DIR",
            "GIT_DIR",
            "GIT_DISCOVERY_ACROSS_FILESYSTEM",
            "GIT_GRAFT_FILE",
            "GIT_INDEX_FILE",
            "GIT_NAMESPACE",
            "GIT_OBJECT_DIRECTORY",
            "GIT_PREFIX",
            "GIT_REPLACE_REF_BASE",
            "GIT_SHALLOW_FILE",
            "GIT_WORK_TREE",
        ):
            env.pop(name, None)
        if environment is not None:
            env.update({str(key): str(value) for key, value in environment.items()})
        try:
            result = subprocess.run(
                [
                    "git",
                    "-c",
                    "core.fsmonitor=false",
                    "-c",
                    "core.hooksPath=/dev/null",
                    "-c",
                    "commit.gpgsign=false",
                    *args,
                ],
                cwd=str(worktree),
                capture_output=True,
                text=True,
                errors="surrogateescape",
                check=False,
                timeout=timeout,
                env=env,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise PreservationMissing(
                "repository WIP Git command failed to run: git %s" % " ".join(args[:2])
            ) from exc
        if result.returncode != 0:
            detail = (result.stderr or result.stdout or "").strip()
            raise PreservationMissing(
                "repository WIP Git command failed: git %s: %s"
                % (" ".join(args[:2]), detail[-500:])
            )
        return result

    head_sha = run_git(["rev-parse", "--verify", "HEAD^{commit}"]).stdout.strip()
    base_sha = str(
        context.get("repository_base_sha") or _repository_prepared_base(dict(task)) or ""
    ).strip()
    if not base_sha:
        raise PreservationMissing("repository prepared base SHA is missing")
    base_sha = run_git(["rev-parse", "--verify", "%s^{commit}" % base_sha]).stdout.strip()
    status = run_git(["status", "--porcelain=v1", "-z", "--untracked-files=all"]).stdout
    dirty = bool(status)

    task_id = str(task.get("id") or "").strip()
    if not task_id:
        raise PreservationMissing("task id is missing")
    lease_id = str(
        context.get("repository_lease_id") or _repository_lease_id(dict(task)) or ""
    ).strip()
    if not lease_id:
        raise PreservationMissing("repository lease id is missing")

    context_digest = "sha256:%s" % hashlib.sha256(context_path.read_bytes()).hexdigest()
    status_digest = (
        "sha256:%s" % hashlib.sha256(status.encode("utf-8", errors="surrogateescape")).hexdigest()
    )
    changed_file_count = len([item for item in status.split("\0") if item])
    if not dirty and head_sha == base_sha:
        result = {
            "schema": REPOSITORY_WIP_BUNDLE_SCHEMA,
            "status": "no_changes",
            "task_id": task_id,
            "lease_id": lease_id,
            "repository_context_sha256": context_digest,
            "base_sha": base_sha,
            "source_head_sha": head_sha,
            "salvage_head_sha": head_sha,
            "dirty": False,
            "changed_file_count": 0,
            "changed_file_digest": status_digest,
            "bundle_name": "",
            "bundle_sha256": "",
            "bundle_size_bytes": 0,
            "bundle_ref": "",
            "at": utcnow(),
        }
        _write_repository_wip_manifest(workspace, result)
        return result

    ancestor = run_git(["merge-base", "--is-ancestor", base_sha, head_sha])
    if ancestor.returncode != 0:
        # ``run_git`` already raises on non-zero, but keep the invariant
        # explicit for readers and injected test runners.
        raise PreservationMissing("repository prepared base is not an ancestor of HEAD")

    safe_task = safe_path_component(task_id) or "task"
    safe_lease = safe_path_component(lease_id) or "lease"
    temporary_index = workspace / (".repository-wip-%s-%d.index" % (safe_lease, os.getpid()))
    temporary_bundle = workspace / (".repository-wip-%s-%d.bundle.tmp" % (safe_lease, os.getpid()))
    salvage_head = head_sha
    bundle_ref = ""
    try:
        if dirty:
            index_environment = {
                "GIT_INDEX_FILE": str(temporary_index),
                "GIT_AUTHOR_NAME": "MAC WIP preservation",
                "GIT_AUTHOR_EMAIL": "mac-wip@invalid",
                "GIT_COMMITTER_NAME": "MAC WIP preservation",
                "GIT_COMMITTER_EMAIL": "mac-wip@invalid",
            }
            run_git(["read-tree", head_sha], environment=index_environment)
            run_git(["add", "-A", "--", "."], environment=index_environment)
            tree_sha = run_git(["write-tree"], environment=index_environment).stdout.strip()
            salvage_head = run_git(
                [
                    "commit-tree",
                    tree_sha,
                    "-p",
                    head_sha,
                    "-m",
                    "Preserve MAC task WIP %s" % task_id,
                ],
                environment=index_environment,
            ).stdout.strip()

        bundle_ref = "refs/mac/salvage/%s/%s/%s" % (
            safe_task,
            safe_lease,
            salvage_head[:12],
        )
        run_git(["check-ref-format", bundle_ref])
        run_git(["update-ref", bundle_ref, salvage_head])
        run_git(
            [
                "bundle",
                "create",
                str(temporary_bundle),
                bundle_ref,
                "^%s" % base_sha,
            ],
            timeout=300.0,
        )
        run_git(["bundle", "verify", str(temporary_bundle)], timeout=300.0)
        bundle_size = temporary_bundle.stat().st_size
        bundle_limit = _repository_wip_bundle_limit()
        if bundle_limit <= 0 or bundle_size > bundle_limit:
            raise PreservationMissing(
                "repository WIP bundle is %d bytes; durable artifact limit is %d"
                % (bundle_size, bundle_limit)
            )
        bundle_digest = "sha256:%s" % hashlib.sha256(temporary_bundle.read_bytes()).hexdigest()
        bundle_name = "repository-wip-%s-%s.bundle" % (
            safe_lease,
            salvage_head[:12],
        )
        bundle_path = workspace / bundle_name
        if bundle_path.exists() or bundle_path.is_symlink():
            details = bundle_path.lstat()
            if not stat.S_ISREG(details.st_mode) or details.st_nlink != 1:
                raise PreservationMissing(
                    "immutable repository WIP bundle path is not a single-link regular file"
                )
            existing_digest = "sha256:%s" % hashlib.sha256(bundle_path.read_bytes()).hexdigest()
            if existing_digest != bundle_digest:
                raise PreservationMissing(
                    "immutable repository WIP bundle name already exists with different content"
                )
            temporary_bundle.unlink(missing_ok=True)
        else:
            os.replace(temporary_bundle, bundle_path)
            bundle_path.chmod(0o400)
        _fsync_regular_file(bundle_path)

        result = {
            "schema": REPOSITORY_WIP_BUNDLE_SCHEMA,
            "status": "preserved",
            "task_id": task_id,
            "lease_id": lease_id,
            "repository_context_sha256": context_digest,
            "base_sha": base_sha,
            "source_head_sha": head_sha,
            "salvage_head_sha": salvage_head,
            "dirty": dirty,
            "changed_file_count": changed_file_count,
            "changed_file_digest": status_digest,
            "bundle_name": bundle_name,
            "bundle_sha256": bundle_digest,
            "bundle_size_bytes": bundle_size,
            "bundle_ref": bundle_ref,
            "at": utcnow(),
        }
        _write_repository_wip_manifest(workspace, result)
        return result
    finally:
        temporary_index.unlink(missing_ok=True)
        temporary_bundle.unlink(missing_ok=True)
        if bundle_ref:
            # The bundle, not a mutable local ref, is the durable recovery
            # object. Ref cleanup is best-effort because retaining the exact
            # immutable commit is safer than failing after the bundle exists.
            subprocess.run(
                ["git", "update-ref", "-d", bundle_ref],
                cwd=str(worktree),
                capture_output=True,
                text=True,
                check=False,
            )


def _split_porcelain_status(status_text: str) -> tuple[List[str], List[str], List[str]]:
    """Return ``(tracked_lines, untracked_paths, added_paths)`` from porcelain v1.

    This remains part of the preserved-refusal compatibility surface. New
    executions stage all repository changes at the authoritative host boundary.
    """
    tracked_lines: List[str] = []
    untracked_paths: List[str] = []
    added_paths: List[str] = []
    for line in str(status_text or "").splitlines():
        if not line:
            continue
        if line.startswith("?? "):
            untracked_paths.append(line[3:])
            continue
        tracked_lines.append(line)
        xy = line[:2]
        if ("A" in xy or "C" in xy) and "R" not in xy:
            added_paths.append(line[3:])
    return tracked_lines, untracked_paths, added_paths


def _untracked_finalize_message(untracked_paths: List[str]) -> str:
    return (
        "untracked files present at finalize time — agent must commit ALL new files "
        "before declaring done: %s" % ", ".join(untracked_paths)
    )


def _new_file_finalize_message(paths: List[str]) -> str:
    return (
        "new files staged at finalize time — agent must commit ALL new files "
        "before declaring done: %s" % ", ".join(paths)
    )


def _read_executor_evidence_payload(task_workspace: Path) -> Dict[str, Any]:
    evidence_path = task_workspace / "mac-evidence.json"
    if not evidence_path.exists():
        return {}
    try:
        loaded = json.loads(evidence_path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}
    return loaded if isinstance(loaded, dict) else {}


def _carry_requirement_coverage(
    manifest: Dict[str, Any], agent_evidence: Mapping[str, Any]
) -> None:
    """Carry the agent's requirement coverage mapping into finalizer evidence.

    The review maps a task statement's enumerated requirements to the change or
    a check. That mapping lives in the agent's pre-finalize mac-evidence.json,
    which the deterministic finalizer replaces; preserve it so a complete
    change can still prove coverage.
    """
    requirements = (
        agent_evidence.get("requirements") if isinstance(agent_evidence, Mapping) else None
    )
    if isinstance(requirements, list) and requirements:
        manifest["requirements"] = requirements


def _canonical_reconcile_from_evidence(evidence: Mapping[str, Any]) -> Dict[str, Any]:
    block = evidence.get("canonical_reconcile") if isinstance(evidence, Mapping) else None
    return dict(block) if isinstance(block, dict) else {}


def _stamp_canonical_reconcile(manifest: Dict[str, Any], block: Mapping[str, Any]) -> None:
    if block:
        manifest["canonical_reconcile"] = dict(block)


def _finalize_no_change_reconcile(
    task_workspace: Path,
    task: Dict[str, Any],
    worktree_path: Path,
    agent_evidence: Mapping[str, Any],
    *,
    task_id: Optional[str],
) -> bool:
    """Accept already_satisfied / needs_restatement without commit, push, or PR.

    Returns True when evidence was written and the caller must stop.
    """
    if not is_no_change_reconcile(agent_evidence):
        return False
    reconcile_block = _canonical_reconcile_from_evidence(agent_evidence)
    status = _git(["status", "--porcelain"], worktree_path)
    tracked_lines, untracked_paths, staged_new_paths = _split_porcelain_status(status.stdout)
    dirty = bool(tracked_lines or untracked_paths or staged_new_paths)
    head_sha = _git(["rev-parse", "HEAD"], worktree_path).stdout.strip()
    base_sha = _repository_prepared_base(task)
    branch = _git(["rev-parse", "--abbrev-ref", "HEAD"], worktree_path).stdout.strip() or "HEAD"
    reason = str(
        agent_evidence.get("reason")
        or agent_evidence.get("no_change_reason")
        or reconcile_block.get("reason")
        or ""
    ).strip()
    decision = str(reconcile_block.get("decision") or "").strip().lower()
    moved = bool(base_sha and head_sha and not head_sha_matches(head_sha, base_sha))
    if dirty or moved:
        problem = (
            "no_change canonical_reconcile requires a clean worktree at the prepared HEAD"
            if dirty
            else "no_change canonical_reconcile requires HEAD to match the prepared base"
        )
        manifest = {
            "schema": "mac.worker_evidence.v1",
            "status": "fail",
            "evidence_type": "no_change",
            "reason": reason or problem,
            "summary": problem,
            "problems": [problem],
            "canonical_reconcile": reconcile_block,
            "repo": {
                "head_sha": head_sha,
                "base_sha": base_sha,
                "pushed": False,
                "remote_ref": "refs/heads/" + branch if branch != "HEAD" else "",
                "dirty": dirty,
                "files_changed": [],
            },
            "push": {
                "returncode": 1,
                "status": "skipped",
                "reason": problem,
            },
            "checks": [
                {
                    "name": "canonical_head_matches_prepared_base",
                    "returncode": 1,
                    "status": "fail",
                    "stderr": problem,
                }
            ],
        }
        _carry_requirement_coverage(manifest, agent_evidence)
        (task_workspace / "mac-evidence.json").write_text(
            json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        emit_telemetry(
            "finalizer_completed",
            task_id=task_id,
            level="warning",
            all_ok=False,
            pushed=False,
            head_sha=head_sha,
        )
        return True
    if not reason:
        reason = "requested change is already present at canonical HEAD"
    stamped = dict(reconcile_block) if reconcile_block else {}
    stamped.setdefault("decision", decision)
    stamped.setdefault("head_sha", head_sha)
    stamped.setdefault("reason", reason)
    manifest = {
        "schema": "mac.worker_evidence.v1",
        "status": "complete",
        "evidence_type": "no_change",
        "reason": reason,
        "summary": reason,
        "canonical_reconcile": stamped,
        "repo": {
            "head_sha": head_sha,
            "base_sha": base_sha,
            "pushed": False,
            "remote_ref": "refs/heads/" + branch if branch != "HEAD" else "",
            "dirty": False,
            "files_changed": [],
        },
        "push": {
            "returncode": 0,
            "status": "skipped",
            "reason": "canonical_reconcile %s; no publication" % (decision or "no_change"),
        },
        "checks": [
            {
                "name": "canonical_head_matches_prepared_base",
                "returncode": 0,
                "status": "pass",
            }
        ],
    }
    _carry_requirement_coverage(manifest, agent_evidence)
    (task_workspace / "mac-evidence.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    emit_telemetry(
        "finalizer_completed",
        task_id=task_id,
        level="info",
        all_ok=True,
        pushed=False,
        head_sha=head_sha,
    )
    return True


def _preserve_executor_state_before_refusal(
    task_workspace: Path,
    task: Dict[str, Any],
    worktree_path: Path,
    *,
    branch: str,
    status_stdout: str,
    untracked_paths: List[str],
    staged_new_paths: List[str],
) -> None:
    executor_evidence = _read_executor_evidence_payload(task_workspace)
    (task_workspace / PRESERVED_EXECUTOR_EVIDENCE_FILENAME).write_text(
        json.dumps(executor_evidence, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    snapshot = {
        "schema": "mac.preserved_executor_worktree.v1",
        "timestamp": utcnow(),
        "worktree_path": str(worktree_path),
        "base_sha": _repository_prepared_base(task),
        "task_branch": _repository_task_branch(task, branch),
        "untracked_files": list(untracked_paths),
        "staged_new_files": list(staged_new_paths),
        "status_porcelain": [line for line in status_stdout.splitlines() if line],
        "evidence_type": str(executor_evidence.get("evidence_type") or ""),
        "summary": str(executor_evidence.get("summary") or ""),
    }
    (task_workspace / PRESERVED_EXECUTOR_WORKTREE_FILENAME).write_text(
        json.dumps(snapshot, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def _write_git_finalizer_refusal_manifest(
    task_workspace: Path,
    task: Dict[str, Any],
    worktree_path: Path,
    message: str,
    *,
    status_stdout: str,
    untracked_paths: List[str],
    staged_new_paths: List[str],
) -> None:
    head_sha = _git(["rev-parse", "HEAD"], worktree_path).stdout.strip()
    branch = _git(["rev-parse", "--abbrev-ref", "HEAD"], worktree_path).stdout.strip() or "HEAD"
    _preserve_executor_state_before_refusal(
        task_workspace,
        task,
        worktree_path,
        branch=branch,
        status_stdout=status_stdout,
        untracked_paths=untracked_paths,
        staged_new_paths=staged_new_paths,
    )
    # Determine the structured refusal kind from the paths provided so downstream
    # services can read the reason without re-parsing problems[].
    if untracked_paths:
        refusal_kind_value = FinalizerRefusalKind.untracked_new_files.value
    elif staged_new_paths:
        refusal_kind_value = FinalizerRefusalKind.staged_new_files.value
    else:
        refusal_kind_value = FinalizerRefusalKind.untracked_new_files.value
    manifest = {
        "schema": "mac.worker_evidence.v1",
        "status": "fail",
        "evidence_type": "repo_change",
        "finalizer_refusal_kind": refusal_kind_value,
        "preserved_worktree_snapshot": True,
        "summary": message,
        "problems": [message],
        "repo": {
            "head_sha": head_sha,
            "base_sha": _repository_prepared_base(task),
            "pushed": False,
            "remote_ref": "refs/heads/" + branch if branch != "HEAD" else "",
            "dirty": True,
            "files_changed": [],
            "status_porcelain": [line for line in status_stdout.splitlines() if line],
            "untracked_files": untracked_paths,
            "staged_new_files": staged_new_paths,
        },
        "tests": None,
        "push": {
            "returncode": 1,
            "status": "skipped",
            "reason": message,
        },
        "checks": [
            {
                "name": "git_finalizer",
                "returncode": 1,
                "status": "fail",
                "stderr": message,
            }
        ],
    }
    (task_workspace / "mac-evidence.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )


_FINALIZER_PHASE_DEFAULTS: Dict[str, float] = {
    "repository_snapshot": 60.0,
    "canonical_sync": 300.0,
    "cleanup": 120.0,
    "bootstrap": 1800.0,
    "contract_tests": 1800.0,
    "publication_preflight": 180.0,
    "guarded_push": 180.0,
    "evidence_writeback": 60.0,
    "deployment_learning": 60.0,
}


def _finalizer_phase_timeout(phase: str) -> float:
    env_key = "MAC_FINALIZER_%s_TIMEOUT" % phase.upper().replace("-", "_")
    raw = env_str(env_key)
    if raw:
        try:
            value = float(raw)
            if value > 0:
                return value
        except ValueError:
            pass
    if phase == "bootstrap":
        return _repository_bootstrap_timeout()
    if phase == "contract_tests":
        try:
            value = float(env_str("MAC_WORKER_REPOSITORY_TEST_TIMEOUT") or 7200.0)
            return value if value > 0 else 7200.0
        except ValueError:
            return 7200.0
    return _FINALIZER_PHASE_DEFAULTS.get(phase, 600.0)


class _FinalizerPhaseContext:
    """Persist and emit one bounded finalizer phase's lifecycle.

    The context supplies the budget to the operation it encloses; subprocess
    boundaries must use ``timeout`` so the limit is enforced where the process
    tree can be terminated safely.  ``finalizer-progress.json`` is written at
    phase start as well as completion, leaving a durable active-phase marker if
    the executor itself is killed.
    """

    def __init__(
        self,
        task_workspace: Path,
        task_id: Optional[str],
        phase: str,
        *,
        partial_evidence_fn: Optional[Callable[..., None]] = None,
    ) -> None:
        self.task_workspace = task_workspace
        self.task_id = task_id
        self.phase = phase
        self.timeout = _finalizer_phase_timeout(phase)
        self.partial_evidence_fn = partial_evidence_fn
        self.started_at = ""
        self._started = 0.0
        self.deadline = 0.0
        self._status = "pass"
        self._reason = ""

    @property
    def remaining(self) -> float:
        return max(0.001, self.deadline - time.monotonic())

    def _write_progress(self, status: str, **extra: Any) -> None:
        payload = {
            "schema": "mac.finalizer_progress.v1",
            "task_id": self.task_id,
            "phase": self.phase,
            "status": status,
            "started_at": self.started_at,
            "budget_seconds": self.timeout,
            **extra,
        }
        # A fixed "finalizer-progress.json.tmp" is shared by every phase context
        # writing into this workspace; overlapping phases splice each other and
        # the watcher reads a mixture. Unique temp name + fsync before/after the
        # rename (atomic_write_text) closes both the splice and the
        # rename-before-data crash window.
        path = self.task_workspace / "finalizer-progress.json"
        atomic_write_text(
            path,
            json.dumps(payload, indent=2, sort_keys=True) + "\n",
            mode=0o600,
        )

    def mark_failed(self, reason: str = "") -> None:
        self._status = "fail"
        self._reason = str(reason or "")

    def __enter__(self) -> "_FinalizerPhaseContext":
        self._started = time.monotonic()
        self.deadline = self._started + self.timeout
        self.started_at = utcnow()
        self._write_progress(
            "running",
            deadline_monotonic=self.deadline,
        )
        emit_telemetry(
            "finalizer_phase_started",
            task_id=self.task_id,
            phase=self.phase,
            budget_seconds=self.timeout,
        )
        return self

    def __exit__(self, exc_type: Any, exc_value: Any, _traceback: Any) -> bool:
        elapsed_ms = (time.monotonic() - self._started) * 1000.0
        timed_out = bool(
            exc_type is not None and issubclass(exc_type, (TimeoutError, subprocess.TimeoutExpired))
        )
        cancelled = bool(
            exc_type is not None and issubclass(exc_type, (KeyboardInterrupt, SystemExit))
        )
        if timed_out:
            status = "timeout"
        elif cancelled:
            status = "cancelled"
        elif exc_type is not None:
            status = "fail"
        else:
            status = self._status
        reason = self._reason or (str(exc_value) if exc_value is not None else "")
        self._write_progress(
            status,
            completed_at=utcnow(),
            elapsed_ms=elapsed_ms,
            reason=reason,
        )
        event = (
            "finalizer_phase_timeout"
            if timed_out
            else "finalizer_phase_cancelled"
            if cancelled
            else "finalizer_phase_completed"
        )
        emit_telemetry(
            event,
            task_id=self.task_id,
            level="warning" if status != "pass" else "info",
            phase=self.phase,
            status=status,
            budget_seconds=self.timeout,
            elapsed_ms=elapsed_ms,
            reason=reason,
        )
        if (timed_out or cancelled or exc_type is not None) and self.partial_evidence_fn:
            try:
                self.partial_evidence_fn(phase=self.phase, reason=status)
            except Exception:  # noqa: BLE001 - retain the original exception.
                pass
        return False


def _write_partial_finalizer_evidence(
    task_workspace: Path,
    task: Dict[str, Any],
    *,
    phase: str,
    reason: str,
    head_sha: str = "",
    base_sha: str = "",
    branch: str = "",
    files_changed: Optional[List[str]] = None,
    bootstrap: Optional[Dict[str, Any]] = None,
    tests: Optional[Dict[str, Any]] = None,
    canonical_reconcile: Optional[Mapping[str, Any]] = None,
) -> None:
    manifest: Dict[str, Any] = {
        "schema": "mac.worker_evidence.v1",
        "status": "fail",
        "partial": True,
        "evidence_type": "repo_change",
        "summary": "Deterministic finalizer interrupted during %s: %s" % (phase, reason),
        "finalizer_interrupted": {"phase": phase, "reason": reason},
        "repo": {
            "head_sha": head_sha,
            "base_sha": base_sha,
            "pushed": False,
            "remote_ref": "refs/heads/" + branch if branch and branch != "HEAD" else "",
            "dirty": True,
            "files_changed": list(files_changed or []),
        },
        "tests": [tests] if tests is not None else None,
        "push": {
            "returncode": 124 if reason == "timeout" else 1,
            "status": "skipped",
            "reason": "finalizer interrupted during %s: %s" % (phase, reason),
        },
        "checks": [
            {
                "name": "git_finalizer",
                "returncode": 124 if reason == "timeout" else 1,
                "status": "fail",
            }
        ],
    }
    if bootstrap is not None:
        manifest["bootstrap"] = bootstrap
    _stamp_canonical_reconcile(manifest, canonical_reconcile or {})
    (task_workspace / "mac-evidence.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )


def open_task_pull_request(
    task: Dict[str, Any],
    publication_target: Any,
    *,
    task_id: str,
    head_sha: str,
    base_sha: str,
) -> Dict[str, Any]:
    """Open this task's pull request — unless the bus already said it landed.

    The single place the finalizer opens a pull request, which is why the
    check lives here and not at the call site. An agent that hears
    ``git.merged`` for its own task and opens another pull request anyway is
    the failure that produced #405, #437, #442, #443 and #445-448: eight
    duplicates against work that was already in the trunk.

    The bus context was gathered by the worker before this task started and
    travels on the task record, so this decision costs no hub call and is
    reproducible from the evidence.

    Suppression is RECORDED, not silent: the manifest carries why no pull
    request exists and which merge it deferred to.
    """
    landed = bus_already_published(bus_context_from_task(task))
    if landed is not None:
        return {
            "opened": False,
            "reason": (
                "AgentBus reported this task's work already merged (pr #%s, "
                "tree %s); refusing to open a duplicate pull request"
                % (landed.get("pr_number"), str(landed.get("tree_sha") or "")[:12])
            ),
            "already_merged": landed,
        }
    outcome = agent_pull_request(
        publication_target,
        task_id=str(task_id),
        task_title=str(task.get("title") or ""),
        head_sha=head_sha,
        base_sha=base_sha,
    )
    if isinstance(outcome, dict) and outcome.get("opened"):
        # Announced by the process that opened it, with the fields a peer
        # needs to recognise it later.
        broadcast_event(
            "git.pr_opened",
            task_id=str(task_id),
            project=str(task.get("project") or ""),
            payload={
                "branch": str(outcome.get("head") or ""),
                "canonical_branch": str(outcome.get("base") or ""),
                "sha": head_sha,
                "pr_number": int(outcome.get("number") or 0),
                "url": str(outcome.get("url") or ""),
            },
        )
    return outcome if isinstance(outcome, dict) else {"opened": False}


@dataclass(frozen=True)
class _StaleHeadRebase:
    """Outcome of rebasing a verified head whose canonical tip moved on."""

    head_sha: str
    tests: Dict[str, Any]
    canonical_sync: Dict[str, Any]
    target: Any
    freshness: CanonicalFreshnessResult
    record: Dict[str, Any]


def _rebase_stale_head_and_reverify(
    task_workspace: Path,
    task: Dict[str, Any],
    task_id: Optional[str],
    worktree_path: Path,
    *,
    head_sha: str,
    tests: Dict[str, Any],
    canonical_sync: Dict[str, Any],
    target: Any,
    freshness: CanonicalFreshnessResult,
    isolation_key: str,
    partial_evidence_fn: Callable[..., None],
) -> _StaleHeadRebase:
    """Carry a verified head whose canonical tip moved on to the new tip.

    Another task landed while this one's verifier ran. A clean rebase is
    re-verified before it can replace the verified head: the evidence
    invariant is that ``tests.executed_head_sha == repo.head_sha`` is the head
    that is pushed and reviewed, so an unverified rebased head is never
    published. A conflict, a failing re-run, or anything else leaves the
    verified head in place (the caller publishes it marked ``stale_base`` and
    landing sends it back to rebase).
    """
    from mac.services import verify_unpublished_repository

    unchanged = _StaleHeadRebase(head_sha, tests, canonical_sync, target, freshness, {})
    record: Dict[str, Any] = {
        "schema": "mac.freshness_rebase.v1",
        "verified_head_sha": head_sha,
        "canonical_tip": freshness.canonical_tip_sha,
    }
    with _FinalizerPhaseContext(
        task_workspace,
        task_id,
        "canonical_sync",
        partial_evidence_fn=partial_evidence_fn,
    ) as phase:
        sync = sync_worktree_with_canonical(
            worktree_path,
            _repository_publication_remote(task),
            _repository_contract_canonical_branch(task),
            timeout=phase.remaining,
        )
        record["status"] = str(sync.get("status") or "")
        if sync.get("reason"):
            record["reason"] = str(sync.get("reason"))
        if sync.get("status") != "rebased":
            phase.mark_failed(str(sync.get("reason") or sync.get("status")))
    if sync.get("status") != "rebased":
        return replace(unchanged, record=record)
    rebased_head = _git(
        ["rev-parse", "HEAD"], worktree_path, timeout=_finalizer_phase_timeout("canonical_sync")
    ).stdout.strip()
    record["rebased_head_sha"] = rebased_head

    def restore(status: str, reason: str) -> _StaleHeadRebase:
        record["status"] = status
        record["reason"] = clip_process_text(reason)
        reset = _git(
            ["reset", "--hard", head_sha],
            worktree_path,
            timeout=_finalizer_phase_timeout("canonical_sync"),
        )
        if reset.returncode != 0:
            # HEAD stays on the unverified rebase; guarded_push then refuses
            # it because it is not the target's verified head.
            record["restore_error"] = clip_process_text(reset.stderr or reset.stdout)
        return replace(unchanged, record=record)

    with _FinalizerPhaseContext(
        task_workspace,
        task_id,
        "contract_tests",
        partial_evidence_fn=partial_evidence_fn,
    ) as phase:
        retest = verify_unpublished_repository(
            worktree_path,
            (_repository_contract_test_command(task) or "").strip(),
            str(_repository_contract_bootstrap(task).get("command") or ""),
            timeout_seconds=phase.remaining,
            selection_base_sha=canonical_sync_selection_base(sync, _repository_prepared_base(task)),
        )
        retest_problems = verifier_test_item_problems(retest, rebased_head)
        if retest_problems:
            phase.mark_failed("; ".join(retest_problems))
    if retest_problems:
        record["retest"] = {
            "status": retest.get("status"),
            "returncode": retest.get("returncode"),
            "stderr": clip_process_text(retest.get("stderr") or retest.get("stdout") or ""),
        }
        return restore("retest_failed", "; ".join(retest_problems))
    with _FinalizerPhaseContext(
        task_workspace,
        task_id,
        "publication_preflight",
        partial_evidence_fn=partial_evidence_fn,
    ) as phase:
        preflight_error = ""
        try:
            new_target = resolve_canonical_publication_target(
                worktree=worktree_path,
                canonical_remote=target.canonical_remote_url,
                canonical_branch=target.canonical_branch,
                destination_branch=target.destination_branch,
                prepared_base_sha=target.prepared_base_sha,
                isolation_key=isolation_key,
                timeout=phase.remaining,
            )
            new_freshness = check_canonical_freshness(new_target, timeout=phase.remaining)
        except (OSError, ValueError) as exc:
            phase.mark_failed(str(exc))
            new_target = None
            preflight_error = str(exc)
    if new_target is None:
        return restore("preflight_failed", preflight_error)
    record["status"] = "rebased_and_reverified"
    return _StaleHeadRebase(rebased_head, retest, sync, new_target, new_freshness, record)


def run_deterministic_git_finalizer(task_workspace: Path, task: Dict[str, Any]) -> None:
    """mac-jfns: deterministic repo_change evidence from REAL git state for
    tasks declaring publication_target=git://main."""
    metadata = task.get("metadata") or {}
    runtime = metadata.get("runtime") if isinstance(metadata.get("runtime"), dict) else {}
    # The hub projects the effective task/project/fleet intent into the trusted
    # assignment context. Fall back to the durable task key for older payloads.
    publication_target = (
        runtime.get("publication_target")
        if "publication_target" in runtime
        else metadata.get("publication_target")
    )
    if not isinstance(publication_target, str) or not publication_target.strip().startswith(
        "git://"
    ):
        return
    worktree = env_str("MAC_TASK_REPO_WORKTREE")
    if not worktree:
        rt = metadata.get("runtime") if isinstance(metadata.get("runtime"), dict) else {}
        worktree = str(rt.get("repository_worktree") or "").strip()
    worktree_path = Path(worktree).expanduser() if worktree else None
    if not worktree_path or not worktree_path.is_dir() or not (worktree_path / ".git").exists():
        return
    task_id = str(task.get("id") or "") or None
    emit_telemetry("finalizer_started", task_id=task_id)
    agent_evidence = _read_executor_evidence_payload(task_workspace)
    reconcile_block = _canonical_reconcile_from_evidence(agent_evidence)
    if _finalize_no_change_reconcile(
        task_workspace,
        task,
        worktree_path,
        agent_evidence,
        task_id=task_id,
    ):
        return
    progress: Dict[str, Any] = {
        "head_sha": "",
        "base_sha": _repository_prepared_base(task),
        "branch": "",
        "files_changed": [],
        "bootstrap": None,
        "tests": None,
    }

    def _partial_evidence(*, phase: str, reason: str) -> None:
        _write_partial_finalizer_evidence(
            task_workspace,
            task,
            phase=phase,
            reason=reason,
            head_sha=str(progress["head_sha"]),
            base_sha=str(progress["base_sha"]),
            branch=str(progress["branch"]),
            files_changed=list(progress["files_changed"]),
            bootstrap=progress["bootstrap"],
            tests=progress["tests"],
            canonical_reconcile=reconcile_block,
        )

    with _FinalizerPhaseContext(
        task_workspace,
        task_id,
        "repository_snapshot",
        partial_evidence_fn=_partial_evidence,
    ) as phase:
        status = _git(["status", "--porcelain"], worktree_path, timeout=phase.remaining)
        tracked_lines, untracked_paths, staged_new_paths = _split_porcelain_status(status.stdout)
        if tracked_lines or untracked_paths or staged_new_paths:
            add = _git(["add", "-A"], worktree_path, timeout=phase.remaining)
            if add.returncode != 0:
                phase.mark_failed(clip_process_text(add.stderr or add.stdout))
            commit_msg = "auto-commit: %s" % task.get("id", "unknown")
            commit = _git(
                [
                    "-c",
                    "user.email=mac-fleet@nvidia.com",
                    "-c",
                    "user.name=MAC fleet",
                    "commit",
                    "-m",
                    commit_msg,
                ],
                worktree_path,
                timeout=phase.remaining,
            )
            if commit.returncode != 0:
                phase.mark_failed(clip_process_text(commit.stderr or commit.stdout))
        head_sha = _git(
            ["rev-parse", "HEAD"], worktree_path, timeout=phase.remaining
        ).stdout.strip()
        branch = (
            _git(
                ["rev-parse", "--abbrev-ref", "HEAD"],
                worktree_path,
                timeout=phase.remaining,
            ).stdout.strip()
            or "HEAD"
        )
        progress["head_sha"] = head_sha
        progress["branch"] = branch
    # Rebase onto the advanced canonical tip BEFORE the contract test runs, so
    # the suite validates the projected published tree. Fleet agents race each
    # other to one canonical branch; a task that took an hour almost always
    # finds main moved, and without this it dies at the publication freshness
    # gate after all its work passed. Clean rebases only — a conflict aborts
    # and the existing gate reports its precise error.
    with _FinalizerPhaseContext(
        task_workspace,
        task_id,
        "canonical_sync",
        partial_evidence_fn=_partial_evidence,
    ) as phase:
        canonical_sync = sync_worktree_with_canonical(
            worktree_path,
            _repository_publication_remote(task),
            _repository_contract_canonical_branch(task),
            timeout=phase.remaining,
        )
        if canonical_sync.get("status") == "rebased":
            head_sha = _git(
                ["rev-parse", "HEAD"], worktree_path, timeout=phase.remaining
            ).stdout.strip()
            progress["head_sha"] = head_sha
        if canonical_sync.get("status") not in {"fresh", "rebased"}:
            phase.mark_failed(str(canonical_sync.get("reason") or canonical_sync.get("status")))
    # The executor host only handles source and evidence. Bootstrap and tests
    # run in a fresh Linux OpenShell verifier, including for native Mac agents.
    from mac.services import verify_unpublished_repository

    bootstrap = None
    test_cmd = (_repository_contract_test_command(task) or "").strip()
    with _FinalizerPhaseContext(
        task_workspace,
        task_id,
        "contract_tests",
        partial_evidence_fn=_partial_evidence,
    ) as phase:
        tests = verify_unpublished_repository(
            worktree_path,
            test_cmd,
            str(_repository_contract_bootstrap(task).get("command") or ""),
            timeout_seconds=phase.remaining,
            # Select against the canonical tip HEAD was just rebased onto, so
            # the scoped gate covers this task's change and only that. The
            # lease's prepared base would also pull in everything that landed
            # since, making the selection depend on how long the task ran.
            selection_base_sha=canonical_sync_selection_base(
                canonical_sync, _repository_prepared_base(task)
            ),
        )
        progress["tests"] = tests
        if tests.get("returncode") != 0:
            phase.mark_failed(
                clip_process_text(
                    tests.get("stderr") or tests.get("stdout") or "verification unavailable"
                )
            )
    bootstrap_ok = True  # The combined remote gate includes the bootstrap.
    # Only the verifier's own record of running the gate on this exact commit
    # counts; a result for another head (or one where nothing ran) does not.
    tests_ok = not verifier_test_item_problems(tests, head_sha)
    canonical_remote_raw = _repository_publication_remote(task)
    canonical_branch = _repository_contract_canonical_branch(task)
    prepared_base_sha = _repository_prepared_base(task)
    lease_id = _repository_lease_id(task)
    destination_branch = branch if branch != "HEAD" else ""
    runtime = (
        task.get("metadata", {}).get("runtime", {})
        if isinstance(task.get("metadata"), dict)
        else {}
    )
    continuation = runtime.get("repository_continuation", {}) if isinstance(runtime, dict) else {}
    if isinstance(continuation, dict) and continuation.get("status") in {
        "continued",
        "rebased",
        "conflict",
    }:
        owning_head = str(continuation.get("head_branch") or "").strip()
        if owning_head:
            destination_branch = owning_head
    isolation_key = "%s-%s" % (str(task.get("id") or "task"), lease_id)
    publication_target = None
    with _FinalizerPhaseContext(
        task_workspace,
        task_id,
        "publication_preflight",
        partial_evidence_fn=_partial_evidence,
    ) as phase:
        try:
            if not lease_id:
                raise ValueError("repository context is missing repository_lease_id")
            publication_target = resolve_canonical_publication_target(
                worktree=worktree_path,
                canonical_remote=canonical_remote_raw,
                canonical_branch=canonical_branch,
                destination_branch=destination_branch,
                prepared_base_sha=prepared_base_sha,
                isolation_key=isolation_key,
                timeout=phase.remaining,
            )
            freshness = check_canonical_freshness(publication_target, timeout=phase.remaining)
        except (OSError, ValueError) as exc:
            freshness = CanonicalFreshnessResult(
                False,
                publication_target,
                head_sha=head_sha,
                error=str(exc),
            )
        if not freshness.ok and not freshness.stale_base:
            phase.mark_failed(freshness.error)
    # The canonical tip moved on while the verifier ran (another task landed).
    # That is a stale base, not a reason to strand finished, tested work: try
    # a clean rebase + re-verify, and otherwise publish the verified head
    # marked stale_base below. Landing re-checks it against the tip and sends
    # it back to rebase (_LandingRebaseRequiredError); required checks re-run
    # on the pull request.
    freshness_rebase: Dict[str, Any] = {}
    if (
        freshness.stale_base
        and not freshness.ok
        and publication_target is not None
        and tests_ok
        and publication_target.task_head_sha == tests.get("executed_head_sha")
    ):
        moved = _rebase_stale_head_and_reverify(
            task_workspace,
            task,
            task_id,
            worktree_path,
            head_sha=head_sha,
            tests=tests,
            canonical_sync=canonical_sync,
            target=publication_target,
            freshness=freshness,
            isolation_key=isolation_key,
            partial_evidence_fn=_partial_evidence,
        )
        head_sha, tests, canonical_sync = moved.head_sha, moved.tests, moved.canonical_sync
        publication_target, freshness = moved.target, moved.freshness
        freshness_rebase = moved.record
        tests_ok = not verifier_test_item_problems(tests, head_sha)
        progress["head_sha"] = head_sha
        progress["tests"] = tests
    # A stale base is publishable (guarded_push still refuses rewritten
    # canonical history and the canonical branch as destination).
    freshness_error: Optional[str] = (
        None if freshness.ok or freshness.stale_base else freshness.error
    )
    # The task's own change is measured from where it left canonical history
    # (merge-base), so a moved tip never empties files_changed.
    base_sha = freshness.merge_base_sha or freshness.canonical_tip_sha or prepared_base_sha
    files_changed = list(freshness.files_changed)
    progress["base_sha"] = base_sha
    progress["files_changed"] = files_changed
    # Record the diff base (merge-base with the canonical tip) so the reviewer
    # can compute a non-empty base..head diff. Without base_sha the review
    # snapshot's files_changed is always [] (which the repo_change validator
    # rejects).
    final_status = _git(
        ["status", "--porcelain"],
        worktree_path,
        timeout=_finalizer_phase_timeout("publication_preflight"),
    ).stdout.strip()
    clean = not bool(final_status)
    freshness_ok = freshness_error is None
    pushed = False
    pull_request: Optional[dict] = None
    publication: Optional[CanonicalFreshnessResult] = None
    push_remote_display = freshness.target.remote_display if freshness.target is not None else ""
    # Landing order is rebase -> verify -> guarded_push, and nothing may move
    # HEAD in between: the commit pushed must be the commit verified.
    # guarded_push refuses any HEAD other than the target's task_head_sha, so
    # binding that to the verified head closes the chain.
    if (
        tests_ok
        and publication_target is not None
        and publication_target.task_head_sha != tests.get("executed_head_sha")
    ):
        tests_ok = False
        freshness_ok = False
        freshness_error = "verified head %s is not the head being pushed %s" % (
            str(tests.get("executed_head_sha") or "")[:12],
            publication_target.task_head_sha[:12],
        )
    if bootstrap_ok and tests_ok and clean and freshness_ok:
        assert publication_target is not None
        with _FinalizerPhaseContext(
            task_workspace,
            task_id,
            "guarded_push",
            partial_evidence_fn=_partial_evidence,
        ) as phase:
            publication = guarded_push(
                publication_target, allow_stale_base=True, timeout=phase.remaining
            )
            if not publication.ok or not publication.remote_verified:
                phase.mark_failed(publication.error)
        push_remote_display = (
            publication.target.remote_display
            if publication.target is not None
            else push_remote_display
        )
        pushed = publication.ok and publication.remote_verified
        if publication.merge_base_sha or publication.canonical_tip_sha:
            base_sha = publication.merge_base_sha or publication.canonical_tip_sha
        if publication.ok:
            files_changed = list(publication.files_changed)
        if not publication.ok:
            freshness_error = publication.error
            freshness_ok = False
        push_evidence = {
            "remote": push_remote_display,
            "returncode": int(publication.push_returncode or (0 if pushed else 1)),
            "status": "pass" if pushed else "fail",
            "stderr": clip_process_text(publication.push_stderr or publication.error),
        }
        if pushed and publication.stale_base:
            push_evidence["freshness"] = "stale_base"
            push_evidence["canonical_tip_sha"] = publication.canonical_tip_sha
        if pushed:
            # THE AGENT OPENS ITS OWN PULL REQUEST. The branch is on the
            # remote; the request to land it onto the task's canonical branch
            # (from the repository contract -- not assumed to be "main") is
            # this agent's to make. The hub records it and gates completion;
            # it no longer opens PRs. Never fatal: a repo with no forge is a
            # legitimate configuration, and the work is already pushed.
            pull_request = open_task_pull_request(
                task,
                publication.target or publication_target,
                task_id=str(task_id),
                head_sha=head_sha,
                base_sha=base_sha,
            )
    elif not clean:
        push_evidence = {
            "remote": push_remote_display,
            "returncode": 1,
            "status": "skipped",
            "reason": "worktree dirty after bootstrap/tests",
        }
    elif not freshness_ok:
        push_evidence = {
            "remote": push_remote_display,
            "returncode": 1,
            "status": "skipped",
            "reason": "canonical freshness check failed",
            "freshness_error": freshness_error,
        }
    else:
        push_evidence = {
            "remote": push_remote_display,
            "returncode": 1,
            "status": "skipped",
            "reason": "bootstrap/tests failed",
        }
    all_ok = pushed and bootstrap_ok and tests_ok and clean and freshness_ok
    # The network, not the work, stopped publication: name it in the manifest
    # so the hub retries the attempt instead of reading "no changed files" as
    # a broken contract (task_71cfdfd5: tests passed, then the canonical fetch
    # could not connect to github.com:443 for 136 s).
    infrastructure_failure: Optional[Dict[str, Any]] = None
    if not pushed:
        if publication is not None and not publication.ok:
            infrastructure_failure = git_transport_failure("guarded_push", publication.error)
        elif freshness_error is not None:
            infrastructure_failure = git_transport_failure("publication_preflight", freshness_error)
    integration_target = publication.target if publication is not None else publication_target
    integrated_on_canonical = bool(
        all_ok
        and integration_target is not None
        and integration_target.destination_branch == integration_target.canonical_branch
    )
    canonical_integration = {
        "schema": "mac.canonical_integration.v1",
        "status": "pass" if integrated_on_canonical else "fail",
        "canonical_ref": (
            "refs/heads/%s" % integration_target.canonical_branch
            if integration_target is not None
            else ""
        ),
        # guarded_push verifies the destination ref after push.  When that
        # destination is canonical, its verified SHA is the durable completion
        # proof rather than the pre-push freshness tip.
        "canonical_tip_sha": head_sha if integrated_on_canonical else "",
        "head_sha": head_sha,
        "remote_verified": bool(
            integrated_on_canonical and publication is not None and publication.remote_verified
        ),
    }
    manifest = {
        "schema": "mac.worker_evidence.v1",
        "status": "complete",
        "evidence_type": "repo_change",
        "summary": "Deterministic finalizer: commit+test+push for %s" % task.get("id"),
        "repo": {
            "head_sha": head_sha,
            "base_sha": base_sha,
            "pushed": pushed,
            "remote_ref": (
                "refs/heads/" + integration_target.destination_branch
                if integration_target is not None
                else ""
            ),
            "push_remote": push_remote_display,
            "dirty": bool(final_status),
            "files_changed": files_changed,
            "freshness": (publication or freshness).evidence(),
            "canonical_sync": canonical_sync,
            **({"freshness_rebase": freshness_rebase} if freshness_rebase else {}),
            **({"pull_request": pull_request} if pull_request else {}),
        },
        "canonical_integration": canonical_integration,
        # mac-wjy3: verification.tests is the CANONICAL list of test-result
        # objects. The strict evidence validator rejects a bare dict (treats it
        # as tests:null/missing), so a require_tests task whose finalizer ran the
        # suite once must still present a one-element LIST, not the raw dict.
        "tests": [tests] if tests is not None else None,
        "push": push_evidence,
        "checks": [
            {
                "name": "git_finalizer",
                "returncode": 0 if all_ok else 1,
                "status": "pass" if all_ok else "fail",
            }
        ],
    }
    _carry_requirement_coverage(manifest, agent_evidence)
    if freshness_error is not None:
        manifest["freshness_error"] = freshness_error
    if infrastructure_failure is not None:
        manifest["infrastructure_failure"] = infrastructure_failure
    if bootstrap is not None:
        manifest["bootstrap"] = bootstrap
    stamped = host_still_valid_reconcile(task, reconcile_block)
    _stamp_canonical_reconcile(manifest, stamped)
    with _FinalizerPhaseContext(
        task_workspace,
        task_id,
        "evidence_writeback",
        partial_evidence_fn=_partial_evidence,
    ) as phase:
        (task_workspace / "mac-evidence.json").write_text(
            json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        if not all_ok:
            phase.mark_failed(
                str(
                    push_evidence.get("reason") or push_evidence.get("stderr") or "finalizer failed"
                )
            )
    emit_telemetry(
        "finalizer_completed",
        task_id=task_id,
        level="info" if all_ok else "warning",
        all_ok=all_ok,
        pushed=pushed,
        head_sha=head_sha,
    )


def _sign_verdict(key: str, manifest: Dict[str, Any]) -> str:
    """HMAC-SHA256 → base64url; matches mac.services.sign_verification_manifest."""
    import base64 as _base64
    import hashlib as _hashlib
    import hmac as _hmac

    filtered = {k: v for k, v in manifest.items() if k != "signature"}
    blob = json.dumps(filtered, sort_keys=True, separators=(",", ":")).encode("utf-8")
    digest = _hmac.new(key.encode("ascii"), blob, _hashlib.sha256).digest()
    return "v1:" + _base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")


def _cooperative_integration_check(
    task: Dict[str, Any], worktree: Path
) -> Optional[Dict[str, Any]]:
    metadata = task.get("metadata") if isinstance(task, dict) else {}
    coordination = metadata.get("coordination") if isinstance(metadata, dict) else {}
    if not isinstance(coordination, dict) or coordination.get("phase") != "integration":
        return None
    outputs = coordination.get("child_outputs")
    required = []
    problems: List[str] = []
    for output in outputs if isinstance(outputs, list) else []:
        if not isinstance(output, dict):
            problems.append("cooperative integration contains a malformed child output")
            continue
        repo = output.get("repo") if isinstance(output.get("repo"), dict) else {}
        head_sha = str(repo.get("head_sha") or "").strip()
        evidence_id = str(output.get("executor_evidence_id") or "").strip()
        task_id = str(output.get("task_id") or "unknown").strip()
        status = str(output.get("status") or "").strip()
        if status != "ready" or not head_sha or not evidence_id:
            problems.append("cooperative child %s has no verifiable completed output" % task_id)
            continue
        required.append((evidence_id, head_sha))
    verified: List[str] = []
    if not required:
        problems.append("cooperative integration has no verifiable child commit inputs")
    for evidence_id, head_sha in required:
        exists = _git(["cat-file", "-e", "%s^{commit}" % head_sha], worktree)
        if exists.returncode != 0:
            problems.append("child evidence %s commit %s is missing" % (evidence_id, head_sha))
            continue
        ancestor = _git(["merge-base", "--is-ancestor", head_sha, "HEAD"], worktree)
        if ancestor.returncode != 0:
            problems.append(
                "child evidence %s commit %s is not an ancestor of the integrated HEAD"
                % (evidence_id, head_sha)
            )
            continue
        verified.append(evidence_id)
    return {
        "status": "pass" if not problems else "fail",
        "required_child_evidence_ids": [item[0] for item in required],
        "verified_child_evidence_ids": verified,
        "problems": problems,
    }


def run_deterministic_review_verdict(
    task_workspace: Path, task: Dict[str, Any], review_context: Dict[str, Any]
) -> None:
    """Finalize a semantic review with deterministic independent checks.

    The review agent owns the semantic verdict.  Deterministic checks may veto
    an approval, but they must never turn a semantic rejection into an
    approval.  This distinction is important for defects that are not captured
    by the repository's test suite (design errors, unsafe behavior, incomplete
    requirements, and similar review findings).
    """
    review_claim = review_context.get("review_claim")
    if not isinstance(review_claim, dict):
        review_claim = {}
    reviewer_agent_id = str(
        task.get("owner_agent_id")
        or review_context.get("reviewer_agent_id")
        or review_claim.get("reviewer_agent_id")
        or resolve_env_chain("MAC_WORKER_AGENT_ID", "MAC_AGENT_ID")
        or ""
    ).strip()
    attestation_key = env_str("MAC_ATTESTATION_KEY")
    if not reviewer_agent_id or not attestation_key:
        return
    executor_evidence_id = str(review_context.get("executor_evidence_id") or "").strip()
    review_id = str(review_context.get("review_id") or "").strip()
    if not executor_evidence_id or not review_id:
        return
    manifest_path = task_workspace / "mac-evidence.json"
    semantic_manifest: Dict[str, Any] = {}
    if manifest_path.exists():
        try:
            loaded = json.loads(manifest_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                semantic_manifest = loaded
        except Exception:
            semantic_manifest = {}

    semantic_verdict = str(semantic_manifest.get("verdict") or "").strip().lower()
    semantic_valid = (
        str(semantic_manifest.get("schema") or "").strip() == "mac.worker_evidence.v1"
        and str(semantic_manifest.get("status") or "").strip().lower() == "complete"
        and str(semantic_manifest.get("evidence_type") or "").strip().lower() == "review_verdict"
        and semantic_verdict in {"approved", "rejected"}
    )

    exec_ev_path = task_workspace / "executor-evidence.json"
    exec_ev: Dict[str, Any] = {}
    if exec_ev_path.exists():
        try:
            loaded = json.loads(exec_ev_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                exec_ev = loaded
        except Exception:
            exec_ev = {}
    exec_verification = (exec_ev.get("metadata") or {}).get("verification") or {}
    exec_repo = exec_verification.get("repo") or {}
    exec_access = exec_verification.get("repository_access") or {}
    exec_head = str(exec_repo.get("head_sha") or "").strip()
    repo_review = bool(exec_head)
    read_only_report_review = (
        metadata_declares_read_only_report_repository(task.get("metadata"))
        and isinstance(exec_access, dict)
        and exec_access.get("schema") == REPORT_REPOSITORY_ACCESS_SCHEMA
        and exec_access.get("mode") == REPORT_REPOSITORY_READ_ONLY_MODE
        and not repo_review
    )
    review_worktree = env_str("MAC_TASK_REPO_WORKTREE")
    tests = None
    bootstrap = None
    integration = None
    # Non-repository work has no checkout/test contract.  Its independent
    # check is the semantic review itself.  Repository work must additionally
    # prove the exact executor commit exists in the prepared review checkout
    # and pass bootstrap and tests.
    independent_pass = semantic_valid and not repo_review
    independent_problem = ""
    if read_only_report_review:
        independent_pass = False
        if review_worktree and Path(review_worktree).is_dir():
            review_worktree_path = Path(review_worktree)
            expected_head = str(exec_access.get("base_sha") or "").strip()
            expected_tree = str(exec_access.get("base_tree") or "").strip()
            expected_refs = str(exec_access.get("refs_digest") or "").strip()
            expected_content = str(exec_access.get("content_digest") or "").strip()
            status = _git(["status", "--porcelain"], review_worktree_path)
            checked_out = _git(["rev-parse", "HEAD"], review_worktree_path)
            tree = _git(["rev-parse", "HEAD^{tree}"], review_worktree_path)
            refs = _git(
                ["for-each-ref", "--format=%(refname) %(objectname)"],
                review_worktree_path,
            )
            remotes = _git(["remote"], review_worktree_path)
            observed_refs = (
                hashlib.sha256(refs.stdout.encode("utf-8")).hexdigest()
                if refs.returncode == 0
                else ""
            )
            invariant_ok = (
                status.returncode == 0
                and not status.stdout.strip()
                and checked_out.returncode == 0
                and checked_out.stdout.strip() == expected_head
                and tree.returncode == 0
                and tree.stdout.strip() == expected_tree
                and refs.returncode == 0
                and observed_refs == expected_refs
                and remotes.returncode == 0
                and not remotes.stdout.strip()
                and all((expected_head, expected_tree, expected_refs, expected_content))
            )
            if invariant_ok:
                cleaned = _git(["clean", "-fdx"], review_worktree_path)
                try:
                    observed_content = read_only_repository_content_digest(review_worktree_path)
                except OSError:
                    observed_content = ""
                invariant_ok = cleaned.returncode == 0 and observed_content == expected_content
            independent_pass = semantic_valid and invariant_ok
            if not independent_pass:
                independent_problem = (
                    "independent read-only review checkout did not match the "
                    "executor exact-base proof"
                )
        else:
            independent_problem = "exact read-only review checkout is unavailable"
    elif repo_review and review_worktree and Path(review_worktree).is_dir():
        review_worktree_path = Path(review_worktree)
        ck = _git(["cat-file", "-e", "%s^{commit}" % exec_head], review_worktree_path)
        checked_out = _git(["rev-parse", "HEAD"], review_worktree_path)
        checked_out_head = checked_out.stdout.strip() if checked_out.returncode == 0 else ""
        if ck.returncode == 0 and checked_out_head == exec_head:
            from mac.services import verify_unpublished_repository

            test_cmd = (_repository_contract_test_command(task) or "").strip()
            tests = verify_unpublished_repository(
                review_worktree_path,
                test_cmd,
                str(_repository_contract_bootstrap(task).get("command") or ""),
                allow_untracked=True,
                selection_base_sha=_repository_prepared_base(task),
            )
            integration = _cooperative_integration_check(task, review_worktree_path)
            integration_ok = integration is None or integration.get("status") == "pass"
            independent_pass = (
                tests.get("returncode") == 0 and tests.get("status") == "pass" and integration_ok
            )
            if not independent_pass:
                independent_problem = "independent bootstrap or tests failed"
        elif ck.returncode != 0:
            independent_problem = "executor commit is not present in the review checkout"
        else:
            independent_problem = "review checkout HEAD does not match the executor commit"
    elif repo_review:
        independent_problem = "exact review checkout is unavailable"

    acceptance = evaluate_acceptance(task.get("metadata"), exec_verification)
    acceptance_pass = acceptance.get("status") in {"pass", "not_required"}
    requirement_coverage = evaluate_requirement_coverage(
        task.get("description"), exec_verification, semantic_manifest
    )
    coverage_pass = requirement_coverage.get("status") in {"pass", "not_required"}
    semantic_pass = (
        semantic_valid and semantic_verdict == "approved" and acceptance_pass and coverage_pass
    )
    verdict = "approved" if semantic_pass and independent_pass else "rejected"
    digest_head = str(exec_access.get("base_sha") or "") if read_only_report_review else exec_head
    digest_input = ("%s|%s|%s" % (digest_head, exec_repo.get("remote_ref") or "", verdict)).encode(
        "utf-8"
    )
    import hashlib as _hashlib

    worktree_digest = "sha256:" + _hashlib.sha256(digest_input).hexdigest()
    repo_manifest = dict(exec_repo) if isinstance(exec_repo, dict) else {}
    manifest: Dict[str, Any] = {
        "schema": "mac.worker_evidence.v1",
        "status": "complete",
        "evidence_type": "review_verdict",
        "verdict": verdict,
        "semantic_verdict": semantic_verdict or "invalid",
        "review_status": {
            "structural": "pass" if independent_pass else "fail",
            "semantic": "pass" if semantic_pass else "fail",
        },
        "acceptance": acceptance,
        "requirement_coverage": requirement_coverage,
        "result": "review_completed",
        "returncode": 0,
        "review_id": review_id,
        "reviewed_evidence_id": executor_evidence_id,
        "worktree_digest": worktree_digest,
        "checks": [
            {
                "name": "semantic_review",
                "returncode": 0 if semantic_valid else 1,
                "status": "pass" if semantic_valid else "fail",
            },
            {
                "name": "task_acceptance",
                "returncode": 0 if acceptance_pass else 1,
                "status": "pass" if acceptance_pass else "fail",
            },
            {
                "name": "requirement_coverage",
                "returncode": 0 if coverage_pass else 1,
                "status": "pass" if coverage_pass else "fail",
            },
            *(
                [
                    {
                        "name": "cooperative_integration",
                        "returncode": 0 if integration.get("status") == "pass" else 1,
                        "status": integration.get("status"),
                    }
                ]
                if isinstance(integration, dict)
                else []
            ),
            {
                "name": "review_verdict_finalizer",
                "returncode": 0 if independent_pass else 1,
                "status": "pass" if independent_pass else "fail",
            },
        ],
        # mac-wjy3: canonical list shape (see run_deterministic_git_finalizer).
        "tests": [tests] if tests is not None else None,
        "signed_by": reviewer_agent_id,
    }
    if repo_manifest:
        manifest["repo"] = repo_manifest
    if read_only_report_review:
        manifest["repository_access"] = {
            **exec_access,
            "independent_review_verified": independent_pass,
        }
    for key in (
        "summary",
        "feedback",
        "findings",
        "llm",
        "llm_model",
        "opencode_model",
        "gateway_model",
    ):
        if key in semantic_manifest:
            manifest[key] = semantic_manifest[key]
    if verdict == "rejected" and not any(
        manifest.get(key) for key in ("feedback", "summary", "findings")
    ):
        if not semantic_valid:
            manifest["feedback"] = "review agent did not produce a valid semantic verdict"
        elif semantic_verdict == "rejected":
            manifest["feedback"] = "semantic reviewer rejected the executor result"
        elif not acceptance_pass:
            manifest["feedback"] = "task semantic acceptance failed: %s" % "; ".join(
                str(problem) for problem in acceptance.get("problems", [])
            )
        elif not coverage_pass:
            manifest["feedback"] = "task requirements not addressed: %s" % "; ".join(
                str(problem) for problem in requirement_coverage.get("problems", [])
            )
        else:
            manifest["feedback"] = independent_problem or "independent verification failed"
    elif verdict == "rejected" and independent_problem and semantic_verdict == "approved":
        existing = str(manifest.get("feedback") or "").strip()
        manifest["feedback"] = "; ".join(part for part in (existing, independent_problem) if part)
    if bootstrap is not None:
        manifest["bootstrap"] = bootstrap
    if integration is not None:
        manifest["integration"] = integration
    manifest["signature"] = _sign_verdict(attestation_key, manifest)
    manifest_path.write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )


def write_fallback_evidence_manifest(
    task_workspace: Path, task: Dict[str, Any], result, review_context
) -> None:
    """autonomy-loop fix (loop-01): the fallback must never fabricate *verified*
    completion. It records the agent's output as an UNVERIFIED operator_result
    (never a fake repo_change/test, no synthetic passing check), so a
    proof-requiring task with no real evidence fails the verification gate
    honestly instead of auto-publishing chatter."""
    if isinstance(review_context, dict):
        return
    if task_is_repo_coupled(task):
        return
    manifest_path = task_workspace / "mac-evidence.json"
    if manifest_path.exists():
        return
    stdout = (result.stdout or "").strip()
    stderr = (result.stderr or "").strip()
    result_text = stdout or stderr or ""
    summary = next((line.strip() for line in result_text.splitlines() if line.strip()), "")
    if len(summary) > 240:
        summary = summary[:237].rstrip() + "..."
    manifest = {
        "schema": "mac.worker_evidence.v1",
        "status": "complete",
        "evidence_type": "operator_result",
        "summary": summary,
        "operator_result": {
            "summary": summary,
            "result": result_text[-20000:],
        },
        "task": {"id": task.get("id"), "title": task.get("title"), "project": task.get("project")},
    }
    if result.returncode != 0:
        # A provider or harness can fail during teardown after emitting the
        # complete deliverable. Preserve that output only when the task's
        # deterministic, typed acceptance contract proves the exact result.
        # Generic prose and optional/advisory acceptance never qualify.
        from mac.semantic_acceptance import evaluate_acceptance

        acceptance = evaluate_acceptance(task.get("metadata"), manifest)
        if acceptance.get("required") is not True or acceptance.get("status") != "pass":
            return
        manifest["late_exit_candidate"] = {
            "schema": "mac.late_exit_candidate.v1",
            "original_returncode": result.returncode,
        }
    manifest_path.write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
