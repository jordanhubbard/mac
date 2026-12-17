"""Read-only control-plane health diagnostics (``mac admin diagnostics``).

A small registry of checks an operator runs to spot fleet / database health
problems without mutating anything. Each check inspects the ControlPlane
read-only and returns :class:`Finding` records. New checks register by
decorating a function with :func:`register`, which appends to :data:`CHECKS` —
that list is the single integration point this module exposes, so independently
authored checks compose into one ``mac admin diagnostics`` report.

The framework is intentionally dependency-light and import-safe: registering a
check has no side effects beyond appending to the registry, and a check that
raises is isolated (reported as an ``error`` finding) rather than aborting the
rest of the run.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Sequence

from mac.allocator import UNSATISFIABLE, classify_requirement_eligibility

#: Allowed finding severities, ascending.
SEVERITIES = ("ok", "warn", "error")

#: Name of the check that reports the authoritative backend identity. It always
#: runs (even under a subset selection) and feeds the report's ``data_source``.
DATA_SOURCE_CHECK = "data-source-identity"

CheckFn = Callable[[Any], List["Finding"]]


@dataclass(frozen=True)
class Finding:
    """One result emitted by a diagnostic check."""

    check: str
    severity: str
    summary: str
    detail: Dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.severity not in SEVERITIES:
            raise ValueError(
                "invalid severity %r (expected one of %r)" % (self.severity, SEVERITIES)
            )

    def as_dict(self) -> Dict[str, Any]:
        return {
            "check": self.check,
            "severity": self.severity,
            "summary": self.summary,
            "detail": dict(self.detail),
        }


@dataclass(frozen=True)
class Diagnostic:
    """A named, read-only health check over the ControlPlane."""

    name: str
    description: str
    run: CheckFn


#: The shared diagnostic registry. New checks append here via :func:`register`;
#: this is the integration point parallel contributions converge on.
CHECKS: List[Diagnostic] = []


def register(name: str, description: str) -> Callable[[CheckFn], CheckFn]:
    """Decorator: register ``fn`` as a diagnostic named ``name``.

    Raises on a duplicate name so two checks cannot silently shadow each other —
    a clear signal when independently authored checks collide on the registry.
    """

    def decorate(fn: CheckFn) -> CheckFn:
        if any(d.name == name for d in CHECKS):
            raise ValueError("duplicate diagnostic name: %s" % name)
        CHECKS.append(Diagnostic(name=name, description=description, run=fn))
        return fn

    return decorate


def _recent_rows(
    control_plane: Any,
    sql: str,
    params: Sequence[Any] = (),
    *,
    limit: int = 10,
) -> tuple[int, List[Dict[str, Any]]]:
    """Run ``sql`` and return ``(total_count, first ``limit`` rows as dicts)``.

    The full result is counted so callers can compare against a threshold, but
    only the first ``limit`` rows are materialized as plain dicts (sqlite3.Row
    converted) for inclusion in a Finding's detail. ``params`` is forwarded to
    the query, so callers keep ordering / filtering in their SQL.
    """
    rows = control_plane.store.query_all(sql, tuple(params))
    recent = [dict(row) for row in rows[:limit]]
    return len(rows), recent


def _threshold_finding(
    check: str,
    count: int,
    threshold: int,
    recent: List[Dict[str, Any]],
    noun: str,
) -> Finding:
    """Build the uniform ok/warn Finding for a "count vs. threshold" check.

    ``ok`` when ``count <= threshold`` (summary ``"%d <noun> (threshold %d)"``,
    detail ``{count, threshold}``); otherwise ``warn`` (summary
    ``"%d <noun> exceed threshold %d"``, detail ``{count, threshold, recent}``).
    """
    if count <= threshold:
        return Finding(
            check,
            "ok",
            "%d %s (threshold %d)" % (count, noun, threshold),
            {"count": count, "threshold": threshold},
        )
    return Finding(
        check,
        "warn",
        "%d %s exceed threshold %d" % (count, noun, threshold),
        {"count": count, "threshold": threshold, "recent": recent},
    )


def run_diagnostics(control_plane: Any, names: Optional[Sequence[str]] = None) -> List[Finding]:
    """Run all registered checks (or just ``names``) and collect their findings.

    A check that raises is isolated into a single ``error`` finding so one
    broken check never aborts the rest of the report.
    """
    selected = set(names) if names else None
    findings: List[Finding] = []
    for diag in CHECKS:
        if selected is not None and diag.name not in selected:
            continue
        try:
            findings.extend(diag.run(control_plane))
        except Exception as exc:  # noqa: BLE001 - a broken check must not abort the rest
            findings.append(Finding(diag.name, "error", "check raised: %s" % exc))
    return findings


def summarize(findings: Sequence[Finding]) -> Dict[str, Any]:
    """A JSON-able report: severity counts, overall ok flag, and the findings."""
    counts = {severity: 0 for severity in SEVERITIES}
    for finding in findings:
        counts[finding.severity] = counts.get(finding.severity, 0) + 1
    report = {
        "schema": "mac.diagnostics.report.v1",
        "checks": sorted(diag.name for diag in CHECKS),
        "counts": counts,
        "ok": counts["error"] == 0,
        "findings": [finding.as_dict() for finding in findings],
    }
    for finding in findings:
        if finding.check == DATA_SOURCE_CHECK:
            # Surface the authoritative backend identity as a top-level,
            # machine-readable block so consumers (and the hub client, which
            # augments it with the hub URL) do not have to scan findings.
            report["data_source"] = dict(finding.detail)
            break
    return report


# ---------------------------------------------------------------------------
# Registered checks. New diagnostics append a @register block below; keep each
# check in its own block so parallel additions integrate through CHECKS with
# minimal, well-scoped merge resolution.
# ---------------------------------------------------------------------------


@register("database-reachable", "the control-plane database answers a trivial query")
def _database_reachable(control_plane: Any) -> List[Finding]:
    control_plane.store.query_one("SELECT 1")
    return [Finding("database-reachable", "ok", "database answered SELECT 1")]


@register("stale-agents", "agents whose last_seen_at is older than the staleness threshold")
def _stale_agents(control_plane: Any, threshold_seconds: int = 3600) -> List[Finding]:
    from datetime import timedelta

    from mac.models import parse_time, utcnow

    # ISO-8601 UTC strings sort chronologically, so a lexicographic cutoff
    # comparison is equivalent to a chronological one. utcnow() returns the
    # canonical ISO string; parse it, subtract the threshold, re-render in the
    # same timespec so the comparison stays apples-to-apples.
    cutoff = (parse_time(utcnow()) - timedelta(seconds=threshold_seconds)).isoformat(
        timespec="microseconds"
    )
    rows = control_plane.store.query_all(
        "SELECT id, name, last_seen_at FROM agents "
        "WHERE status != 'offline' AND deleted_at IS NULL "
        "AND last_seen_at IS NOT NULL AND last_seen_at < ?",
        (cutoff,),
    )
    if not rows:
        return [
            Finding(
                "stale-agents",
                "ok",
                "no stale agents",
                {"threshold_seconds": threshold_seconds, "cutoff": cutoff},
            )
        ]
    stale = [
        {"id": row["id"], "name": row["name"], "last_seen_at": row["last_seen_at"]} for row in rows
    ]
    return [
        Finding(
            "stale-agents",
            "warn",
            "%d stale agent(s) (last seen before %s)" % (len(stale), cutoff),
            {
                "threshold_seconds": threshold_seconds,
                "cutoff": cutoff,
                "count": len(stale),
                "agents": stale,
            },
        )
    ]


@register(
    "expired-active-leases",
    "leases still marked active whose expiry is in the past",
)
def _expired_active_leases(control_plane: Any) -> List[Finding]:
    from mac.models import utcnow

    now = utcnow()
    rows = control_plane.store.query_all(
        "SELECT id, task_id, agent_id FROM leases "
        "WHERE status = 'active' AND expires_at < ? "
        "ORDER BY expires_at",
        (now,),
    )
    if not rows:
        return [Finding("expired-active-leases", "ok", "no expired active leases")]
    offenders = [
        {"id": row["id"], "task_id": row["task_id"], "agent_id": row["agent_id"]} for row in rows
    ]
    return [
        Finding(
            "expired-active-leases",
            "warn",
            "%d active lease(s) past expiry" % len(offenders),
            {"lease_ids": [o["id"] for o in offenders], "leases": offenders},
        )
    ]


#: How long before a client credential lapses that "credential-expiry" starts
#: warning. Credentials are issued for 30 days by default, so a week gives an
#: operator several working days to renew before the credential severs their
#: access. An already-expired credential is an error, not a warning: whatever
#: used it has been locked out since that instant.
CREDENTIAL_EXPIRY_WARN_SECONDS = 7 * 24 * 60 * 60


@register(
    "credential-expiry",
    "client credentials that have lapsed or are about to",
)
def _credential_expiry(
    control_plane: Any, warn_within_seconds: int = CREDENTIAL_EXPIRY_WARN_SECONDS
) -> List[Finding]:
    """Report credential expiry before it severs the fleet's control path.

    Nothing else watches this. `expired-active-leases` covers task leases;
    client credentials had no check at all, so on 2026-09-23 the hub-admin
    credential lapsed mid-session with no warning, and a listing showed three
    principals already dead and a fleet-upgrade principal due to expire inside
    26 hours -- none of it reported anywhere.

    This is a fallback, not the fix: a system that only *warns* before
    severing itself still severs itself. Automatic renegotiation before expiry
    is the actual remedy (docs/peer-repair-design.md, §7.3).
    """
    from datetime import datetime, timezone

    from mac.client_principals import ClientPrincipalStore, default_registry_path

    path = default_registry_path()
    if not path.exists():
        return [Finding("credential-expiry", "ok", "no client-principal registry on this host")]
    try:
        registry = ClientPrincipalStore(path).read()
    except Exception as exc:  # noqa: BLE001 - an unreadable registry is a finding, not a crash
        return [
            Finding(
                "credential-expiry",
                "warn",
                "client-principal registry could not be read: %s" % exc,
                {"registry_path": str(path)},
            )
        ]

    now = datetime.now(timezone.utc)
    expired: List[Dict[str, Any]] = []
    expiring: List[Dict[str, Any]] = []
    clients = registry.get("clients") or {}
    for record in clients.values() if isinstance(clients, dict) else []:
        if not isinstance(record, dict) or record.get("revoked_at"):
            continue
        raw = str(record.get("expires_at") or "")
        try:
            expires_at = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError:
            continue
        remaining = (expires_at - now).total_seconds()
        entry = {
            "client_id": record.get("id"),
            "expires_at": raw,
            "remaining_seconds": int(remaining),
        }
        if remaining <= 0:
            expired.append(entry)
        elif remaining <= warn_within_seconds:
            expiring.append(entry)

    if not expired and not expiring:
        return [Finding("credential-expiry", "ok", "no client credential is near expiry")]

    detail: Dict[str, Any] = {
        "warn_within_seconds": warn_within_seconds,
        "remediation": "renew with `mac admin client renew <client_id>`",
    }
    if expired:
        detail["expired"] = sorted(expired, key=lambda e: e["remaining_seconds"])
    if expiring:
        detail["expiring"] = sorted(expiring, key=lambda e: e["remaining_seconds"])
    if expired:
        return [
            Finding(
                "credential-expiry",
                "warn",
                "%d client credential(s) have expired%s"
                % (
                    len(expired),
                    "; %d more expire within %d day(s)"
                    % (len(expiring), warn_within_seconds // 86400)
                    if expiring
                    else "",
                ),
                detail,
            )
        ]
    return [
        Finding(
            "credential-expiry",
            "warn",
            "%d client credential(s) expire within %d day(s)"
            % (len(expiring), warn_within_seconds // 86400),
            detail,
        )
    ]


#: How many ``state='failed'`` tasks are tolerated before "failed-tasks" warns.
#: Default 0 so any failed task surfaces a warning; raise it to suppress a known
#: baseline of historical failures.
FAILED_TASKS_THRESHOLD = 0


@register("failed-tasks", "tasks stuck in the 'failed' state exceed the tolerated threshold")
def _failed_tasks(control_plane: Any, threshold: int = FAILED_TASKS_THRESHOLD) -> List[Finding]:
    count, recent = _recent_rows(
        control_plane,
        "SELECT id, title, project FROM tasks WHERE state = 'failed' ORDER BY created_at DESC",
    )
    return [_threshold_finding("failed-tasks", count, threshold, recent, "failed task(s)")]


#: How many permanently-undispatchable tasks are tolerated before
#: "unsatisfiable-requirements" warns. Default 0: one is already a stall.
UNSATISFIABLE_CAPABILITIES_THRESHOLD = 0


@register(
    "unsatisfiable-requirements",
    "dispatch-ready tasks no registered agent can ever satisfy",
)
def _unsatisfiable_requirements(
    control_plane: Any, threshold: int = UNSATISFIABLE_CAPABILITIES_THRESHOLD
) -> List[Finding]:
    """Find work that is ready, wanted, and can never be dispatched.

    A task whose requirements nothing in the fleet meets is not blocked -- it
    is ready, and the allocator rejects every candidate forever. Nothing else
    surfaces that: the task is created without complaint, `mac task ready`
    lists it, and the fleet sits idle next to it.

    The verdict comes from `classify_requirement_eligibility`, which is built
    on the same `evaluate_pair` the dispatcher uses. That matters twice over.
    This check used to compare `required_capabilities` against the fleet by
    hand -- one of the five requirement dimensions -- so a task demanding
    hardware, resources, a role, or an execution boundary that nothing could
    provide looked perfectly fine right up until it never ran. And a
    hand-rolled copy of the matching rules can disagree with the real ones;
    sharing the predicate means this can only ever report what dispatch would
    actually decide.

    Busy is not the same as incapable, so an agent rejected only for being
    offline, held, unhealthy, or full still counts as capable. A fleet that is
    merely saturated must never be reported as one that cannot do the work.
    """
    projects = {record.name: record for record in control_plane.list_project_records()}
    agents = list(control_plane.list_agents())
    agent_ids_by_name: Dict[str, List[str]] = {}
    for agent in agents:
        agent_ids_by_name.setdefault(agent.name, []).append(agent.id)
    lifecycle = control_plane.dispatch
    agent_snapshots = [lifecycle._v2_snapshot_agent(agent) for agent in agents]

    offenders = []
    unmet_counts: Dict[str, int] = {}
    for task in control_plane.list_tasks("open"):
        # Dependency and work-package readiness cost a control-plane query
        # each, and the verdict neutralises both anyway (they answer "is this
        # ready?", not "can the fleet run it?"). Supplying them keeps the scan
        # to one pass over open tasks instead of three queries per task, with
        # no change to the answer. Break-glass is deliberately NOT overridden:
        # it pins the task to one agent, which does change the verdict.
        snapshot = lifecycle._v2_snapshot_task(
            task,
            projects=projects,
            agent_ids_by_name=agent_ids_by_name,
            dependencies_satisfied_override=True,
        )
        verdict = classify_requirement_eligibility(snapshot, agent_snapshots)
        # NO_AGENTS means an empty fleet, which is an operator state rather
        # than a broken task; the idle-fleet checks own that.
        if verdict.verdict != UNSATISFIABLE:
            continue
        offenders.append(
            {
                "id": task.id,
                "title": task.title,
                "project": task.project,
                "unmet": dict(verdict.unmet_requirements),
                "considered_agent_count": len(verdict.considered_agent_ids),
            }
        )
        for code in verdict.unmet_requirements:
            unmet_counts[code] = unmet_counts.get(code, 0) + 1

    count = len(offenders)
    severity = "ok" if count <= threshold else "warn"
    # An EXCLUSION is not an unmet requirement, and conflating them sends the
    # operator to the wrong repair. "no agent can satisfy" reads as "teach an
    # agent this capability"; the actual fix for an exclusion is to clear it.
    # Measured on 2026-08-08: the one agent able to run task_b23269b4 had both
    # required capabilities and was barred, while every other agent lacked
    # them -- so the honest summary names both, and names the excluded case
    # first because it is the one nobody would guess.
    excluded = sum(
        1 for item in offenders if any(code.endswith(":excluded") for code in item["unmet"])
    )
    if severity == "ok":
        summary = "every open task's requirements can be met by some registered agent"
    elif excluded:
        summary = (
            "%d open task(s) cannot be dispatched; %d of them have a capable "
            "agent that is EXCLUDED from the task (clear the exclusion, do not "
            "add capabilities). Blockers: %s" % (count, excluded, ", ".join(sorted(unmet_counts)))
        )
    else:
        summary = "%d open task(s) state requirements no agent can satisfy: %s" % (
            count,
            ", ".join(sorted(unmet_counts)),
        )
    return [
        Finding(
            check="unsatisfiable-requirements",
            severity=severity,
            summary=summary,
            detail={
                "count": count,
                "threshold": threshold,
                "unmet_requirements": unmet_counts,
                "agent_count": len(agents),
                "tasks": offenders[:20],
            },
        )
    ]


#: How many stranded replacement chains are tolerated before "stranded-replacements" warns.
#: Default 0 so any stranded chain surfaces a warning.
STRANDED_REPLACEMENTS_THRESHOLD = 0


@register(
    "stranded-replacements",
    "terminal tasks whose replacement_task_id chain ends without a live or completed successor",
)
def _stranded_replacements(
    control_plane: Any, threshold: int = STRANDED_REPLACEMENTS_THRESHOLD
) -> List[Finding]:
    """Find terminal tasks whose replacement chain is stranded.

    A replacement chain is stranded when a cancelled or failed task's
    ``repository_ref_lifecycle.replacement_task_id`` pointer ultimately leads to
    another terminal task with no live or completed successor.  Stranded chains
    block ref-lifecycle progress indefinitely and should be repaired by creating
    a new successor task.
    """
    from mac.repository_hygiene import walk_replacement_chain

    rows = control_plane.store.query_all(
        "SELECT id, title, project, state "
        "FROM tasks "
        "WHERE state IN ('failed', 'cancelled') "
        "  AND json_extract(metadata, '$.repository_ref_lifecycle.replacement_task_id') IS NOT NULL "
        "ORDER BY updated_at DESC"
    )

    def _get_task(task_id: str) -> Optional[Dict[str, Any]]:
        row = control_plane.store.query_one("SELECT * FROM tasks WHERE id = ?", (task_id,))
        if row is None:
            return None
        import json as _json

        metadata = row["metadata"]
        if isinstance(metadata, str):
            try:
                metadata = _json.loads(metadata)
            except Exception:
                metadata = {}
        return {"state": row["state"], "metadata": metadata}

    stranded: List[Dict[str, Any]] = []
    for row in rows:
        result = walk_replacement_chain(row["id"], _get_task)
        if result.status == "stranded":
            stranded.append(
                {
                    "id": row["id"],
                    "title": row["title"],
                    "project": row["project"],
                    "state": row["state"],
                    "chain": result.chain,
                    "remediation": result.remediation,
                }
            )

    count = len(stranded)
    recent = stranded[:10]
    return [
        _threshold_finding(
            "stranded-replacements", count, threshold, recent, "stranded replacement chain(s)"
        )
    ]


def backend_identity(control_plane: Any) -> Dict[str, Any]:
    """Return the authoritative backend identity for ``control_plane``.

    Prefers the store's own :meth:`backend_identity` (SQLite / Postgres) and
    falls back to a best-effort description for stores that predate it. Always
    marks the result ``authoritative`` so a consumer can tell a durable hub
    authority apart from an incidental client-side database.
    """
    store = getattr(control_plane, "store", None)
    identify = getattr(store, "backend_identity", None)
    if callable(identify):
        identity = dict(identify())
    else:
        path = getattr(store, "path", None)
        identity = {
            "backend": type(store).__name__ if store is not None else "unknown",
            "location": path,
            "in_memory": path == ":memory:",
        }
    identity.setdefault("authoritative", True)
    return identity


@register(
    "data-source-identity",
    "identifies the authoritative backend the checks ran against (backend type + location)",
)
def _data_source_identity(control_plane: Any) -> List[Finding]:
    """Report which authoritative backend served this diagnostics run.

    This is the anti-"accidental local database" guard: it names the backend
    family (``sqlite`` / ``postgres``) and a redacted, non-secret locator so an
    operator can confirm a report ran against the intended hub authority rather
    than a stray ``~/.mac/mac.db``.  ``run_diagnostics`` always includes this
    check even when a subset is requested, and :func:`summarize` promotes its
    detail to the report's top-level ``data_source`` block.

    An in-memory store is reported as ``warn`` because it is ephemeral and never
    the durable fleet authority; a durable file/DSN backend is ``ok``.
    """
    identity = backend_identity(control_plane)
    backend = identity.get("backend", "unknown")
    location = identity.get("location")
    if identity.get("in_memory"):
        return [
            Finding(
                "data-source-identity",
                "warn",
                "authority is an ephemeral in-memory %s store" % backend,
                identity,
            )
        ]
    return [
        Finding(
            "data-source-identity",
            "ok",
            "authority backend %s (%s)" % (backend, location),
            identity,
        )
    ]


#: How long a task may dwell in one non-terminal lifecycle stage before the
#: "lifecycle-stage-dwell" check warns. Ten minutes is the outer bound of the
#: basic-cycle SLO; ``mac task throughput`` opens a warning episode at five
#: minutes and promotes it to critical at this threshold.
LIFECYCLE_STAGE_DWELL_THRESHOLD_SECONDS = 10 * 60


#: How long an approved-but-undeliverable task may sit before
#: "reviewing-publication-parked" warns. Review -> publish is immediate when a
#: target resolves, so anything still parked after an hour is not mid-flight;
#: the margin only exists so a deferred publication barrier clearing normally
#: is not reported as a stall.
REVIEWING_PARKED_THRESHOLD_SECONDS = 60 * 60


@register(
    "reviewing-publication-parked",
    "approved tasks with no publication destination, which can never complete",
)
def _reviewing_publication_parked(
    control_plane: Any,
    threshold_seconds: int = REVIEWING_PARKED_THRESHOLD_SECONDS,
) -> List[Finding]:
    """Report approved work that nothing will ever move to COMPLETED.

    Approved work reaches ``COMPLETED`` only in ``publish_task``, which needs a
    resolved publication target. A task with none parks, and until this check
    existed nothing downstream of that decision said so: four tasks sat approved
    and undeliverable from 2026-08-01 to 2026-08-05 and surfaced only because an
    operator happened to ask what was executing (task_ce6c8ea3).

    ``lifecycle-stage-dwell`` does not cover this, despite overlapping on the
    surface. Measured against the live hub on 2026-08-06 it emitted a single
    warning reading "492 task(s) dwelling in one stage past 600 seconds", of
    which it lists ten. A parked task is somewhere in that number. The
    difference this check draws is not slow versus fast but *temporary versus
    permanent*: everything reported here has been established to have no
    destination at all, so the count is small by construction and every entry
    needs an operator decision rather than patience.

    A parked task is recoverable — set ``metadata.publication_target``, a
    project target, or a fleet default — so this warns and never mutates.
    """
    parked = control_plane.parked_reviewing_tasks(min_age_seconds=float(threshold_seconds))
    if not parked:
        return [
            Finding(
                "reviewing-publication-parked",
                "ok",
                "no approved task is parked without a publication destination",
                {"threshold_seconds": threshold_seconds},
            )
        ]
    return [
        Finding(
            "reviewing-publication-parked",
            "warn",
            "%d approved task(s) have no publication destination and cannot complete" % len(parked),
            {
                "threshold_seconds": threshold_seconds,
                "count": len(parked),
                "tasks": parked[:10],
                "remedy": (
                    "set metadata.publication_target on the task, a "
                    "publication_target on its project, or cancel it"
                ),
            },
        )
    ]


@register(
    "lifecycle-stage-dwell",
    "non-terminal tasks that have dwelled in one lifecycle stage past the threshold",
)
def _lifecycle_stage_dwell(
    control_plane: Any,
    threshold_seconds: int = LIFECYCLE_STAGE_DWELL_THRESHOLD_SECONDS,
) -> List[Finding]:
    """Flag tasks stuck in a single non-terminal stage for too long.

    Prefer the transition-derived open ``task_flow_spans`` row. It is not reset
    by lease renewals, memory writes, or other noisy task updates. Older tasks
    not yet materialized fall back to ``tasks.updated_at`` until the next
    ``mac task throughput`` bounded backfill. Terminal stages are excluded.
    """
    from datetime import timedelta

    from mac.models import TERMINAL_TASK_STATES, parse_time, utcnow

    now_iso = utcnow()
    cutoff = (parse_time(now_iso) - timedelta(seconds=threshold_seconds)).isoformat(
        timespec="microseconds"
    )
    placeholders = ", ".join("?" for _ in TERMINAL_TASK_STATES)
    terminal = tuple(sorted(TERMINAL_TASK_STATES))
    rows = control_plane.store.query_all(
        "SELECT t.id, t.title, t.project, t.state, "
        "COALESCE(s.stage, t.state) AS stage, "
        "COALESCE(s.started_at, t.updated_at) AS stage_started_at "
        "FROM tasks t LEFT JOIN task_flow_spans s "
        "ON s.task_id = t.id AND s.ended_at IS NULL "
        "WHERE t.state NOT IN (%s) "
        "AND COALESCE(s.started_at, t.updated_at) IS NOT NULL "
        "AND COALESCE(s.started_at, t.updated_at) < ? "
        "ORDER BY COALESCE(s.started_at, t.updated_at)" % placeholders,
        (*terminal, cutoff),
    )
    if not rows:
        return [
            Finding(
                "lifecycle-stage-dwell",
                "ok",
                "no task dwelling in a stage past threshold",
                {"threshold_seconds": threshold_seconds, "cutoff": cutoff},
            )
        ]
    now = parse_time(now_iso)
    stuck: List[Dict[str, Any]] = []
    for row in rows:
        try:
            dwell = (now - parse_time(row["stage_started_at"])).total_seconds()
        except Exception:
            dwell = None
        stuck.append(
            {
                "id": row["id"],
                "title": row["title"],
                "project": row["project"],
                "task_state": row["state"],
                "stage": row["stage"],
                "since": row["stage_started_at"],
                "dwell_seconds": dwell,
            }
        )
    return [
        Finding(
            "lifecycle-stage-dwell",
            "warn",
            "%d task(s) dwelling in one stage past %d seconds" % (len(stuck), threshold_seconds),
            {
                "threshold_seconds": threshold_seconds,
                "cutoff": cutoff,
                "count": len(stuck),
                "tasks": stuck[:10],
            },
        )
    ]


#: The exact hold-reason prefix the deleted deploy-mac-fleet.sh stamped
#: (hold_reason="mac admin fleet roll-forward repair retained after
#: ${deploy_ts}") on an agent it could not cleanly finish deploying. Every
#: other dispatch_hold reason in the fleet is an intentional, indefinite
#: operator/interactive hold (e.g. "Interactive Cursor session; executing
#: only task_X") and must never be matched here -- releasing one of those
#: would open an isolated interactive session to arbitrary dispatch.
ROLL_FORWARD_REPAIR_HOLD_PREFIX = "mac admin fleet roll-forward repair retained after "

#: How long a roll-forward-repair hold may persist before it is presumed
#: abandoned rather than owned by a still-running deploy. Deploys observed in
#: this fleet complete (or fail back to this hold) within ~15-20 minutes, so
#: one hour is a conservative multiple, not a tight guess.
STALE_DISPATCH_HOLD_THRESHOLD_SECONDS = 3600

#: How long an agent may sit in status='draining' before it is presumed stuck
#: rather than mid-deploy. A deploy's own drain window is bounded by
#: MAC_PHASE1_TOTAL_TIMEOUT_SECONDS (default 600s / 10 minutes); 30 minutes
#: gives real deploys generous headroom without leaving a genuinely stuck
#: agent unreported for hours.
STUCK_DRAINING_THRESHOLD_SECONDS = 1800


@register(
    "stale-dispatch-hold",
    "agents held under an abandoned deploy's roll-forward-repair hold",
)
def _stale_dispatch_hold(
    control_plane: Any, threshold_seconds: int = STALE_DISPATCH_HOLD_THRESHOLD_SECONDS
) -> List[Finding]:
    from datetime import timedelta

    from mac.models import parse_time, utcnow

    cutoff = (parse_time(utcnow()) - timedelta(seconds=threshold_seconds)).isoformat(
        timespec="microseconds"
    )
    rows = control_plane.store.query_all(
        "SELECT id, name, dispatch_hold_reason, dispatch_hold_at FROM agents "
        "WHERE dispatch_hold = 1 AND deleted_at IS NULL "
        "AND dispatch_hold_reason LIKE ? AND dispatch_hold_at < ? "
        "ORDER BY dispatch_hold_at",
        (ROLL_FORWARD_REPAIR_HOLD_PREFIX + "%", cutoff),
    )
    if not rows:
        return [
            Finding(
                "stale-dispatch-hold",
                "ok",
                "no stale roll-forward-repair holds",
                {"threshold_seconds": threshold_seconds, "cutoff": cutoff},
            )
        ]
    held = [
        {
            "id": row["id"],
            "name": row["name"],
            "dispatch_hold_reason": row["dispatch_hold_reason"],
            "dispatch_hold_at": row["dispatch_hold_at"],
        }
        for row in rows
    ]
    return [
        Finding(
            "stale-dispatch-hold",
            "warn",
            "%d agent(s) held under an abandoned roll-forward-repair hold" % len(held),
            {
                "threshold_seconds": threshold_seconds,
                "cutoff": cutoff,
                "count": len(held),
                "agents": held,
            },
        )
    ]


@register(
    "stuck-draining",
    "agents left in status='draining' well past a deploy's own drain window",
)
def _stuck_draining(
    control_plane: Any, threshold_seconds: int = STUCK_DRAINING_THRESHOLD_SECONDS
) -> List[Finding]:
    from datetime import timedelta

    from mac.models import parse_time, utcnow

    cutoff = (parse_time(utcnow()) - timedelta(seconds=threshold_seconds)).isoformat(
        timespec="microseconds"
    )
    rows = control_plane.store.query_all(
        "SELECT id, name, status, health_status, updated_at FROM agents "
        "WHERE status = 'draining' AND deleted_at IS NULL AND updated_at < ? "
        "ORDER BY updated_at",
        (cutoff,),
    )
    if not rows:
        return [
            Finding(
                "stuck-draining",
                "ok",
                "no agent stuck draining",
                {"threshold_seconds": threshold_seconds, "cutoff": cutoff},
            )
        ]
    stuck = [
        {
            "id": row["id"],
            "name": row["name"],
            "health_status": row["health_status"],
            "updated_at": row["updated_at"],
        }
        for row in rows
    ]
    return [
        Finding(
            "stuck-draining",
            "warn",
            "%d agent(s) stuck draining past %d seconds" % (len(stuck), threshold_seconds),
            {
                "threshold_seconds": threshold_seconds,
                "cutoff": cutoff,
                "count": len(stuck),
                "agents": stuck,
            },
        )
    ]
