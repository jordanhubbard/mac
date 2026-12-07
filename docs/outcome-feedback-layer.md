# Outcome-feedback layer for MAC

Status: MVP design

## Decision

Add outcome feedback as a validated projection onto MAC's existing durable task,
evidence, history, audit, reconciliation, and AgentBus contracts. Do not add a
second feedback database, queue, telemetry stack, or Hermes memory store.
Hermes remains the owner of skills, memory, personality, and conversations. The
MVP may notify Hermes of feedback candidates, but it must not edit skills or
memory automatically.

The layer accepts four initially supported signal types:

- `human_correction`
- `task_reopened` (including a reopen observed elsewhere in MAC)
- `regression`
- `downstream_adoption`
- `durable_outcome` for a terminal external result that does not fit the above

An outcome is an observation, not a command. Recording a correction or
regression does not itself reopen a task, create a repair task, change a score,
or edit a skill. Those actions require an existing MAC lifecycle operation or a
future, separately reviewed policy.

## Outcome intent and causal boundary

Feedback is useful only when consequential work declares an externally
checkable intent before its result is known. Eligible tasks may carry one
versioned `mac.outcome_intent.v1` object in task metadata:

```json
{
  "schema": "mac.outcome_intent.v1",
  "intended_change": "Reopened migration incidents decrease",
  "observable_indicator": "migration task reopened within 14 days",
  "direction": "decrease",
  "evaluation_window_days": 14,
  "baseline": "unknown",
  "success_threshold": "no reopen or compensating repair",
  "known_confounders": ["concurrent migration changes"],
  "allowed_source_kinds": ["mac", "integration", "human"],
  "consent_scope": "project_operations",
  "expires_at": "2026-12-31T00:00:00Z"
}
```

Freeze the indicator, direction, window, threshold, allowed sources, and consent
scope when execution begins. Amendments append a version and preserve the old
one. Create intents only for consequential, repeated task families whose result
can resolve inside the declared window; sample rather than tracking every task.
Silence and expiry mean `unresolved`, never success.

Observations remain immutable facts. Causal attribution is a separate,
revisable assessment with one of these classes:

- `direct`: deterministic action-to-state lineage;
- `contributory`: credible contribution with other causes present;
- `correlational`: temporal association only;
- `contradicted`: evidence of no effect or adverse effect;
- `unresolved`: evidence is missing or ambiguous.

Only independently verified `direct` or `contributory` assessments may later
inform learning. Correlational observations remain visible but confer no
positive consequence. The acting agent cannot approve, delete, resolve, or
downgrade contrary evidence. The MVP records observations and assessments; it
does not calculate a universal reward or perform multi-agent credit assignment.

## Reused storage and smallest useful schema

No new table is needed for the MVP.

1. Store the full immutable record in `evidence` with
   `kind = "outcome_feedback"`.
2. Store large or binary source material through existing
   `evidence_artifacts`; do not inline it in metadata.
3. In the same transaction, append a `task_history` row with
   `event_type = "task.outcome_feedback.recorded"`. Its `detail` is a small
   routing/index projection, not a second copy of the feedback.
4. Use existing `action_events` for reconciliation attempts/results and
   existing `observability_events` for metrics and warnings.
5. Use existing `reconciliation_state` for the worker lease and cursor.
6. Use existing AgentBus streams for delivery.

### Evidence metadata: `mac.outcome_feedback.v1`

```json
{
  "schema": "mac.outcome_feedback.v1",
  "event_id": "ofb_<deterministic-id>",
  "task_id": "task_...",
  "outcome_type": "human_correction",
  "valence": "negative",
  "observed_at": "2026-12-07T07:30:00Z",
  "statement": "The generated migration drops the legacy index.",
  "source": {
    "kind": "human|mac|integration|webhook|downstream_system",
    "source_id": "stable installation/account identifier",
    "event_id": "stable event identifier at that source",
    "uri": "https://... or mac://...",
    "payload_digest": "sha256:..."
  },
  "subject": {
    "task_id": "task_...",
    "evidence_id": "ev_...",
    "attempt_ref": "optional exact attempt ref",
    "publication_id": "optional publication id",
    "artifact_digest": "optional sha256:..."
  },
  "signal": {
    "value": 1.0,
    "unit": "adoptions"
  },
  "supersedes_event_id": null,
  "provenance": {
    "ingested_by": "human-or-integration actor",
    "authn_kind": "human_session|service_token|mac_internal",
    "tenant_id": "tenant_...",
    "received_at": "2026-12-07T07:31:00Z"
  },
  "sensitivity": "internal",
  "retention_class": "audit"
}
```

Required fields are `schema`, `event_id`, `task_id`, `outcome_type`, `valence`,
`observed_at`, `statement`, `source.kind`, `source.source_id`,
`source.event_id`, `source.payload_digest`, and all three provenance identity
fields. `subject.task_id` must equal the path task. References supplied in
`subject` must exist and belong to that task.

Closed values:

- `outcome_type`: the five values listed above.
- `valence`: `positive`, `negative`, or `neutral`.
- `sensitivity`: `public`, `internal`, or `restricted`.
- `retention_class`: `audit` or `ephemeral_attachment`.

Retraction and correction are append-only: post a new record whose
`supersedes_event_id` points to the previous event. Never update or delete the
original record in place.

The associated `Evidence` fields are:

- `id`: normal `ev_...` ID.
- `task_id`: path task.
- `kind`: `outcome_feedback`.
- `uri`: the authoritative source URI, or
  `mac://outcome-feedback/<event_id>` when no external URI exists.
- `summary`: the bounded `statement`.
- `checksum`: canonical payload SHA-256.
- `metadata`: the object above.
- `created_by`: authenticated actor, never caller-controlled impersonation.

The history projection is limited to:

```json
{
  "schema": "mac.outcome_feedback.history.v1",
  "event_id": "ofb_...",
  "evidence_id": "ev_...",
  "outcome_type": "human_correction",
  "valence": "negative",
  "observed_at": "...",
  "source_kind": "human",
  "source_id": "...",
  "source_event_id": "...",
  "payload_digest": "sha256:...",
  "supersedes_event_id": null
}
```

Idempotency is derived from tenant, task, source kind, source ID, and source
event ID. The server generates a deterministic `event_id`/history ID from that
key. Replaying the same key and digest returns the original result; replaying
the key with a different digest returns `409 Conflict`. This provides durable
idempotency without a new index table. The evidence/history insert is one
transaction.

## API

### Write

`POST /tasks/{task_id}/outcomes`

- Requires `write` for trusted human/integration principals or `admin`; an
  agent-scoped token may only submit itself as `provenance.ingested_by`.
- Requires `Idempotency-Key`; it is logged only as a digest.
- Accepts the metadata fields above except server-owned `event_id`,
  `task_id`, `provenance.received_at`, tenant, and authenticated actor.
- Returns `201` on first insert, `200` plus `replayed: true` for an identical
  replay, `409` for key/digest mismatch, `422` for invalid references.
- Never accepts raw execution payloads or skill patches.

### Read

- `GET /tasks/{task_id}/outcomes?outcome_type=&valence=&since=&cursor=&limit=`
- `GET /outcomes/{event_id}`

Results are newest-first for human reads; cursor pages use `(created_at, id)`.
`limit` defaults to 50 and is capped at 200. Restricted records require the
same tenant plus `admin`; list responses may expose only metadata and artifact
references, not artifact bodies.

### Operator reconciliation

`POST /admin/outcomes/reconcile/tick?limit=100&max_seconds=5`

This is an operator/debug surface. Normal operation invokes the same method
from the hub scheduler. Both parameters are server-clamped. The result reports
claim status, scanned, reconciled, skipped, failed, next cursor, and elapsed
milliseconds; it never includes feedback statements.

## Events and AgentBus

Accepted feedback immediately appears in the existing unified `/events` stream
as `task.outcome_feedback.recorded`. Reconciliation emits:

- `task.outcome_feedback.reconciled`
- `task.outcome_feedback.delivery_deferred`
- `task.outcome_feedback.invalid_reference` (warning; should be impossible for
  API-originated records)

Register one AgentBus schema, `mac.task.outcome_feedback.v1`, on topic
`task.outcome_feedback.v1`:

```json
{
  "schema": "mac.task.outcome_feedback.v1",
  "event_id": "ofb_...",
  "task_id": "task_...",
  "evidence_id": "ev_...",
  "outcome_type": "regression",
  "valence": "negative",
  "observed_at": "...",
  "source_kind": "integration",
  "supersedes_event_id": null,
  "statement_preview": "bounded, redacted preview or empty",
  "action": "inspect"
}
```

The bus message is a pointer/notification, not evidence. It contains no raw
artifact, secret, full webhook body, or claim that delivery changed Hermes.
Publish to existing task participants/project watchers according to current MAC
routing; do not create a parallel subscriber registry. A Hermes adapter may
consume the event and show a candidate to a human, but the MVP has no
skill-edit or memory-write path.

## Bounded reconciliation worker

Worker name: `outcome_feedback.v1` in existing `reconciliation_state`.

Per tick:

1. Acquire the existing database lease for at most 60 seconds. If another hub
   owns it, exit successfully with `claim_status=busy`.
2. Read at most `min(requested_limit, 100)` history rows after the durable
   `(created_at,id)` cursor, ordered ascending, restricted to
   `task.outcome_feedback.recorded`.
3. Stop after five wall-clock seconds even if fewer than 100 rows were read.
4. For each row, load its evidence, validate digest and task/reference
   ownership, and derive only pointers/routing fields.
5. In a short transaction, record an idempotent `action_event` whose ID is
   derived from the feedback event. Outside that transaction, publish the
   pointer through AgentBus. Existing stream/chunk idempotency identifies the
   event; a replay is harmless.
6. Advance the reconciliation cursor after each terminally handled item, not
   only at page end. A transient AgentBus failure records
   `delivery_deferred`; the canonical outcome remains queryable and a later
   delivery repair can replay by event ID. A malformed legacy row is quarantined
   through an operator notification and skipped so one poison record cannot
   starve the queue.
7. Release the lease. On process death, lease expiry permits takeover without
   losing the last committed cursor.

The worker performs no outbound source polling, model call, embedding, task
transition, task creation, scoring, or Hermes mutation. Source adapters ingest
through the API and own their own cursors. This keeps one tick bounded in rows,
time, memory, database statements, and network fan-out.

Outcome collection is also bounded at the task level: one active intent per
eligible task, per-user and per-agent pending caps, no follow-up before the
declared window, at most one automatic and one human-requested follow-up, and a
fixed expiry. Outcome records cannot spawn new outcome records.

Resource limits at ingress:

- request body: 32 KiB;
- `statement`: 2 KiB UTF-8;
- source/provenance/detail objects combined: 16 KiB canonical JSON;
- at most 16 source artifact references;
- artifact bytes use existing evidence artifact limits/blob storage;
- no unbounded labels or caller-selected metric names;
- per-principal and per-tenant rate limits use the existing API limiter.

## Retention

Canonical feedback is audit truth. In the MVP:

- Keep `evidence` and `task_history` outcome records under MAC's existing
  preserve-by-default policy. Do not enable deletion merely to ship this layer.
- Keep referenced artifacts under existing `RetentionService` controls. Active
  tasks, unresolved feedback, legal holds, and artifacts referenced by retained
  evidence are hard exclusions. `ephemeral_attachment` may later receive an
  explicitly enabled age/row policy after a dry run; the evidence pointer,
  digest, provenance, and deletion audit remain.
- `action_events`, `observability_events`, and AgentBus notification chunks are
  caches/operational traces, not the canonical outcome. Apply their existing
  bounded policies; losing them must not lose the outcome.
- A privacy erasure does not silently rewrite audit truth: replace restricted
  payload bytes with a tombstone and retain identifiers, digest, authority,
  erasure actor, reason, and time, subject to legal policy.

Before enabling any destructive policy, use `RetentionService.stats` and
`dry_run`, set an explicit versioned policy with provenance, and retain the
prune audit. Avoid a one-off feedback cleanup job.

## Observability and operations

Reuse `observability_events`, `action_events`, `/events`, the read-only console,
and existing OTLP export.

Low-cardinality metrics:

- `outcome_feedback.accepted_total{outcome_type,valence,source_kind}`
- `outcome_feedback.replayed_total{source_kind}`
- `outcome_feedback.rejected_total{reason}`
- `outcome_feedback.reconciled_total{result}`
- `outcome_feedback.delivery_deferred_total{reason}`
- `outcome_feedback.reconcile_duration_ms`
- `outcome_feedback.reconcile_lag_seconds`
- `outcome_feedback.pending_estimate`

Logs/events carry `event_id`, `task_id`, `evidence_id`, source kind, and digest,
but never the statement, artifact content, idempotency key, external account
identifier, or restricted URI. Do not use task IDs or source IDs as metric
labels.

Initial operator alerts:

- oldest unreconciled record older than 15 minutes for 10 minutes;
- five consecutive worker failures;
- rejection ratio above 10% over 15 minutes with at least 20 requests;
- any payload/digest mismatch replay;
- storage growth above the configured retention forecast.

SLO for enabled tenants: 99% of accepted records become reconciled/queryable and
have a delivery attempt within five minutes. API durability is the correctness
SLO; AgentBus delivery is separately observable and may be repaired.

## Rollout

Use additive, independently reversible flags:

- `MAC_OUTCOME_FEEDBACK_INGEST=0`
- `MAC_OUTCOME_FEEDBACK_RECONCILE=0`
- `MAC_OUTCOME_FEEDBACK_AGENTBUS=0`

1. **Contract-only:** ship validation, read paths, schema registry entry, and
   tests. All flags off. Verify old clients and schema startup on SQLite and
   PostgreSQL.
2. **Shadow ingest:** enable ingest for an allowlisted tenant/source. Persist
   evidence/history; worker and bus off. Compare accepted/rejected/replayed
   counts and inspect provenance/digest correctness.
3. **Shadow reconcile:** enable the worker with AgentBus off. Verify cursor
   takeover, bounds, lag, poison-row handling, and idempotent action events.
4. **Canary delivery:** enable AgentBus for one project. Verify recipients can
   resolve every pointer to the exact evidence and that no Hermes skill/memory
   file changes.
5. **Ramp:** expand tenant/project allowlists while watching lag, rejection,
   deferred delivery, DB growth, and bus volume. Remove allowlists only after a
   full retention forecast window.

Required tests cover identical replay, conflicting replay, actor binding,
cross-task reference rejection, supersession chain, restricted reads,
transaction rollback between evidence/history, two-replica lease exclusion,
crash/cursor takeover, 100-row and five-second caps, poison row, AgentBus
failure, redaction, and both database backends.

## Evaluation and sunset test

Treat the MVP as an evaluation instrument, not a reward system. Its falsifiable
hypothesis is:

> For comparable future tasks, agents given bounded, consented outcome feedback
> produce higher externally verified utility than agents with the same task
> history but no access to that feedback.

Randomize repeated eligible workstreams into three arms:

1. `control`: current MAC task, evidence, audit, and memory behavior;
2. `observation_only`: intents and outcomes are recorded, but agents cannot
   retrieve them;
3. `feedback`: identical recording plus retrieval of independently approved,
   task-family-scoped lessons.

The observation-only arm separates learning from measurement, reminders, and
extra human attention. Analyze by assigned arm and retain every eligible task in
the denominator, including declined, negative, unresolved, and expired cases.
Use deterministic external measures or blinded adjudication. The acting agent's
self-assessment is inadmissible as outcome evidence.

The primary endpoint is realized utility on *future* eligible tasks: `+1` when
the preregistered threshold is met with admissible evidence, `0` for no material
change or indeterminate evidence, and `-1` for harm or costly reversal. Report
the distribution and negative-outcome rate, not only the mean. Co-primary
guardrails are human evaluation minutes, automated reads and cost, latency,
privacy or consent incidents, reversals, opt-outs, and the fraction of users or
workstreams made worse.

Diagnostic counters such as registration rate, evidence volume, follow-up rate,
and reconciliation speed are operational signals, not evidence of value and
must never become rewards. Monitor task difficulty, stakes, abstention, success
thresholds, and evaluation windows to detect cherry-picking or reduced ambition.

Pause and remove the learning path if feedback fails to beat both control and
observation-only, gains vanish under pessimistic missing-data analysis, gains
come from easier task selection, burden or harm materially increases, a severe
privacy violation occurs, or benefits do not persist in a holdout period. A null
result triggers sunset rather than expansion in search of a favorable subgroup.

## Privacy and anti-gaming invariants

- Consent to perform a task is not consent to monitor downstream effects.
- Consent specifies the outcome, source, collection mode, retention, learning
  use, and whether aggregation is permitted; withdrawal stops future collection.
- Default-deny unrelated email, messages, calendars, medical, financial,
  employment, location, third-party, and sensitive-trait data.
- Store minimal derived facts and digests rather than raw private content.
- Preserve denominator integrity and contradictory evidence; later harm can
  supersede an earlier positive assessment.
- Freeze scoring rules before results, randomly audit positive, negative, and
  expired outcomes, and blind adjudicators to agent and experimental arm.
- Do not reward registrations, evidence count, positive labels, verbosity,
  token use, confidence, or internal evaluator agreement.
- Scope every approved lesson to task family, environment, and risk tier; never
  transfer one user's sensitive evidence into another user's retrieved example.

## Rollback

Rollback does not require deleting data or reverting a schema migration:

1. Turn off AgentBus delivery, then reconciliation, then ingest.
2. Leave read APIs enabled so accepted durable records remain inspectable.
3. Allow the current worker transaction to finish or let its lease expire; do
   not reset the cursor.
4. Roll back application code. Existing evidence/history rows are valid opaque
   records to older MAC versions and do not affect task state.
5. If re-enabling later, start from the retained cursor or intentionally reset
   it after a dry-run. Deterministic action IDs and bus event IDs make replay
   safe.

Never roll back by deleting outcome evidence, truncating task history, editing
Hermes skills, or treating absence of a bus notification as absence of the
canonical outcome.
