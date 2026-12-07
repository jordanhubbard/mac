# Outcome-feedback layer for MAC

Status: MVP design

## Decision

Add outcome feedback as an additive MAC control-plane domain that reuses MAC's
tasks, evidence artifacts, history, audit, reconciliation, retention, and
AgentBus infrastructure. Add small, indexed relational projections where the
existing generic evidence tables cannot provide authorization, uniqueness,
ordered reconciliation, or causal-state semantics. Do not add a second service,
queue, telemetry stack, or Hermes memory store.

Hermes remains the owner of skills, memory, personality, and conversations. MAC
owns outcome intents, received assertions, assessments, approved lessons,
delivery state, and the audit trail. Hermes receives only authorized, approved,
scoped lesson pointers. It cannot submit success evidence about its own work,
approve assessments, or edit skills or memory automatically.

The layer initially accepts five assertion types:

- `human_correction`
- `task_reopened` (including a reopen observed elsewhere in MAC)
- `regression`
- `downstream_adoption`
- `durable_outcome` for a terminal external result that does not fit the above

An assertion is neither truth nor a command. Recording one does not itself
reopen a task, create repair work, alter routing, award a score, or edit a skill.
Those effects require existing lifecycle operations or separately authorized,
reviewed policy.

## Outcome intent and causal boundary

Feedback is useful only when consequential work receives an externally
checkable intent before assignment and before its result is known. Eligibility,
sampling, indicator, threshold, window, and source policy are assigned by an
independent experiment or project policy—not selected by the acting agent.
Intents are append-only relational records, not mutable task metadata. A minimal
`outcome_intents` row contains:

```json
{
  "schema": "mac.outcome_intent.v1",
  "intent_id": "ofi_...",
  "task_id": "task_...",
  "version": 1,
  "task_family": "migration",
  "intended_change": "Reopened migration incidents decrease",
  "indicator": {"kind": "task_reopened", "operator": "equals", "threshold": 0},
  "direction": "decrease",
  "evaluation_window_days": 14,
  "baseline": null,
  "known_confounders": ["concurrent migration changes"],
  "allowed_source_installation_ids": ["srcinst_..."],
  "consent_authorization_id": "consent_...",
  "frozen_at": "2026-12-07T00:00:00Z",
  "expires_at": "2026-12-31T00:00:00Z",
  "supersedes_intent_id": null
}
```

The server assigns versions and freezes the active intent no later than task
assignment. Amendments append a new version and preserve the old one. Create
intents only for consequential, repeated task families whose result can resolve
inside the declared window; sample rather than tracking every task. Silence and
expiry mean `unresolved`, never success.

Observations are immutable source assertions, not established facts. Their
authenticity, accuracy, and causal meaning remain separately assessed and
revisable. Causal attribution is an append-only `outcome_assessments` version
with one of these classes:

- `direct`: deterministic action-to-state lineage;
- `contributory`: credible contribution with other causes present;
- `correlational`: temporal association only;
- `contradicted`: evidence of no effect or adverse effect;
- `unresolved`: evidence is missing or ambiguous.

Only independently verified `direct` or `contributory` assessments may produce
an approved lesson. Each assessment version stores `assessment_id`, assertion
and intent references, class, evidence references, confounders, reviewer
principal, independence decision, status (`proposed`, `approved`, `rejected`,
`disputed`, or `superseded`), timestamps, and `supersedes_assessment_id`.
Approval rejects the acting agent, submitting credential, and a principal with a
documented conflict of interest. Correlational assertions remain visible but
confer no positive consequence.

Approved lessons are also versioned MAC records. They contain assessment
references, signed polarity, task-family/environment/risk scope, bounded text,
approver, expiry, and supersession. `GET /feedback/lessons` returns only lessons
whose consent snapshot permits learning and whose scope matches the requesting
workstream. Retrieval and every result ID are audited. Negative and
contradictory lessons are retrieved under the same rules as positive ones. The
MVP does not calculate a universal reward, alter scheduling, or perform
multi-agent credit assignment. The entire lesson write/retrieval path has its
own feature flag and stays disabled during observation-only rollout.

## Storage and relational contracts

An additive schema migration is required. Generic evidence remains the artifact
and provenance substrate, but it cannot safely provide tenant authorization,
concurrent idempotency, filtered reads, supersession, assessment state, or
durable delivery by itself.

Add these bounded tables:

- `outcome_intents`: append-only versions, task/family/cohort assignment,
  structured indicator, consent snapshot reference, freeze and expiry times;
- `outcome_assertions`: immutable minimal envelope, deterministic opaque event
  ID, task/intent/source references, valence, sensitivity, retention deadline,
  verification status, evidence ID, and supersession/retraction reference;
- `outcome_assessments`: append-only causal assessment versions and independent
  approval state;
- `outcome_lessons`: approved scoped lesson versions and expiry;
- `outcome_delivery`: one row per assertion/authorized recipient with state
  `pending`, `attempting`, `delivered`, `retry_wait`, or `terminal_failure`, plus
  attempts, `retry_at`, last error class, and deterministic stream ID;
- `outcome_consent_authorizations`: versioned purpose/source/subject/collection/
  learning/aggregation/retention authorization and withdrawal state, or a
  foreign key to an equivalent authoritative consent service.

Database constraints provide:

- unique server-generated HMAC identity over tenant, task, bound source
  installation, and source event ID;
- ordered `(created_at,id)` reconciliation indexes;
- task/type/valence/time list indexes;
- same-task and acyclic supersession validation;
- one active intent version per task and experiment assignment;
- assessment and lesson foreign-key lineage;
- delivery uniqueness per assertion and recipient.

Canonical assertion and assessment lifetimes are independent of task hard
deletion. Tasks carrying outcomes must be soft-deleted/archived; foreign keys use
`RESTRICT`, not cascade. This design does not rely on the current generic
`ControlPlane.add_evidence`, which is correctly lease/review fenced and rejects
terminal-task authorship. A dedicated outcome service performs authorization,
source binding, consent checks, and the assertion/evidence/history transaction.

The full immutable source assertion is stored in `outcome_assertions`; large or
binary source material uses existing `evidence_artifacts`. A small
`kind = "outcome_feedback"` evidence record links the assertion to the task's
ordinary evidence view, requiring addition to the closed evidence-kind registry.
In the same transaction, append `task.outcome_feedback.recorded` history as a
routing projection, not as the canonical record. Use existing `action_events`
for reconciliation audit and `observability_events` for low-cardinality
operational signals. Use existing `reconciliation_state` only after adding
lease-owner/fencing-token checked `checkpoint()` and `renew()` operations.

### Evidence metadata: `mac.outcome_feedback.v1`

```json
{
  "schema": "mac.outcome_feedback.v1",
  "event_id": "ofb_<server-HMAC-id>",
  "task_id": "task_...",
  "intent_id": "ofi_...",
  "outcome_type": "human_correction",
  "valence": "negative",
  "observed_at": "2026-12-07T07:30:00Z",
  "statement": "The generated migration drops the legacy index.",
  "source": {
    "kind": "human|mac|integration|webhook|downstream_system",
    "source_installation_id": "server-bound tenant pseudonym",
    "event_id": "stable event identifier at that source",
    "uri": "allowlisted non-fetchable reference",
    "payload_commitment": "hmac-sha256:..."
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
  "sensitivity": "restricted",
  "retention_deadline": "2027-01-06T00:00:00Z",
  "consent_authorization_id": "consent_..."
}
```

Required fields are `schema`, `event_id`, `task_id`, `intent_id`,
`outcome_type`, `valence`, `observed_at`, bounded `statement`,
`source.kind`, server-bound `source.source_installation_id`, `source.event_id`,
`source.payload_commitment`, consent authorization, retention deadline, and all
provenance identity fields. `subject.task_id` must equal the path task.
References supplied in `subject` must exist and belong to that task. The server
binds source kind and installation to the authenticated connector; callers
cannot impersonate human or integration authority or supply verified signal
values.

Closed values:

- `outcome_type`: the five values listed above.
- `valence`: `positive`, `negative`, or `neutral`.
- `sensitivity`: `restricted` by default; only server policy may downgrade.
- retention purpose and deadline come from the consent authorization; `audit`
  retention requires a documented legal, security, or operational basis and is
  never caller-selectable.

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
  "source_installation_id": "srcinst_...",
  "source_event_id": "...",
  "payload_commitment": "hmac-sha256:...",
  "supersedes_event_id": null
}
```

Idempotency is derived from tenant, task, server-bound source installation, and
source event ID. Canonical JSON uses UTF-8 NFC strings, RFC 3339 UTC timestamps,
sorted keys, and no insignificant whitespace. A tenant-secret HMAC produces the
opaque event primary key. A database unique constraint makes concurrent retries
atomic: identical commitment returns the existing record; a different
commitment for the same identity returns `409 Conflict`. The optional HTTP
`Idempotency-Key` protects transport retries but does not replace source
identity. Assertion, evidence projection, history projection, and initial
delivery rows commit in one transaction.

## API

### Consent and source authorization

Ingestion resolves an active, versioned authorization server-side. It binds the
tenant, task family, data subject or authorized representative, exact source
installations, outcome types, collection mode, learning use, aggregation use,
retention deadline, and withdrawal state. Callers cannot supply or broaden those
fields. Missing, expired, withdrawn, or mismatched authorization returns `403`.
Security incident reporting may use a separately documented lawful basis and is
not repurposed for learning. Withdrawal stops future collection, follow-ups,
delivery, retrieval, lesson use, and new aggregate use.

Integration credentials carry dedicated `outcomes:submit` permission scoped to
source installation, task family, and assertion type. Webhooks require signature
validation, timestamp/replay bounds, and credential-to-source binding. Acting
agents cannot submit adoption or success assertions about their own work.

### Write

`POST /tasks/{task_id}/outcomes`

- Requires `outcomes:submit` or a human feedback authority; generic `write` and
  agent task tokens are insufficient.
- Requires an active frozen intent and consent authorization, except separately
  governed safety/incident reports.
- Requires `Idempotency-Key`; only its keyed digest is logged.
- Accepts assertion content but not server-owned identity, tenant, source
  installation, verification state, retention, sensitivity downgrade, or actor.
- Returns `201` on first insert, `200` plus `replayed: true` for an identical
  replay, `409` for identity/commitment mismatch, `403` for authorization or
  consent mismatch, and `422` for invalid references.
- Never server-fetches caller URIs. Allow schemes, reject embedded credentials,
  strip unauthorized query/fragment data, redact before persistence, quarantine
  suspected credentials, and treat statement text strictly as data.
- Never accepts raw execution payloads, skill patches, or caller-verified signal
  values.

### Read

- `GET /tasks/{task_id}/outcomes?outcome_type=&valence=&since=&cursor=&limit=`
- `GET /outcomes/{event_id}`

Results are newest-first for human reads; cursor pages use `(created_at, id)`.
`limit` defaults to 50 and is capped at 200. Every read resolves tenant, current
task/project role, sensitivity, consent purpose, and artifact authority. Task
participant or project watcher status alone is insufficient. Restricted records
require explicit record-level authority; lists expose only authorized envelopes
and artifact references, never artifact bodies. Authorization and result IDs are
audited.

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
  "statement_preview": "",
  "action": "inspect"
}
```

The bus message is a pointer/notification, not evidence. It contains no raw
artifact, secret, webhook body, or claim that delivery changed Hermes.
`statement_preview` is empty by default and always empty for restricted records.
Recipients are the task owner plus explicit metadata watchers, matching MAC's
actual routing model and capped at 31, but each recipient is reauthorized at send
time using the same record-level policy as `GET /outcomes/{event_id}`. Watcher
status alone is insufficient; revocation between ingestion and delivery removes
the delivery row. Use a deterministic stream ID and empty-stream recovery,
matching task lifecycle delivery; random AgentBus chunks are not idempotency.
Register the addressed payload schema. Broadcast delivery is out of MVP because
the broadcast vocabulary is closed. A Hermes adapter may consume an authorized
pointer; it has no direct skill-edit or memory-write path.

## Bounded reconciliation worker

Worker name: `outcome_feedback.v1` in existing `reconciliation_state`.

Per tick:

1. Acquire the database lease with an owner and fencing token for at most 60
   seconds. If another hub owns it, exit successfully with `claim_status=busy`.
2. Read at most `min(requested_limit, 100)` indexed assertion rows after the
   durable `(created_at,id)` cursor, ordered ascending.
3. Stop after five wall-clock seconds even if fewer than 100 rows were read.
4. Validate the linked intent, evidence projection, commitment, consent status,
   source authority, and current recipient authorization.
5. In short transactions, upsert idempotent action events and delivery rows.
   Existing plain action-event inserts are not replay-safe and must gain an
   insert-or-read operation.
6. Publish due delivery rows outside the transaction using deterministic stream
   IDs. On success mark `delivered`; on transient failure increment attempts and
   set bounded exponential `retry_at`; on permanent authorization failure mark
   terminal without disclosure. The default is at most five attempts over 24
   hours. Operator replay requires an audited API.
7. After each terminally ingested assertion, call a new lease-owner/fencing-token
   checked `checkpoint()`; renew before half the lease interval. A malformed row
   is quarantined and checkpointed so it cannot starve the queue. Retryable
   delivery is independent of ingestion cursor progress because its durable row
   remains pending.
8. Release the lease. On process death, lease expiry permits takeover from the
   last committed checkpoint. The crash matrix is explicit: no committed row
   means replay ingestion; committed pending delivery means retry delivery;
   committed delivered state means no publish.

The worker performs no outbound source polling, model call, embedding, task
transition, task creation, scoring, or Hermes mutation. Source adapters ingest
through the API and own their own cursors. This keeps one tick bounded in rows,
time, memory, database statements, and network fan-out.

Outcome collection is also bounded at the task and tenant levels. Initial hard
limits are one active intent per task, 100 active intents per tenant, 20 pending
intents per user and per agent, 1,000 accepted assertions per tenant per day,
32 MiB of new outcome artifacts per tenant per day, at most one automatic and
one human-requested follow-up per intent, no follow-up before the declared
window, 31 recipients per assertion, 10,000 pending delivery rows per tenant,
and fixed expiry. When a limit is reached, admission fails closed with `429` and
a retry time; it does not silently sample after assignment. Only explicit human
correction or retraction may reference an earlier assertion; automated outcome
records cannot recursively generate outcome records.

Resource limits at ingress:

- request body: 32 KiB;
- `statement`: 2 KiB UTF-8;
- source/provenance/detail objects combined: 16 KiB canonical JSON;
- at most 16 source artifact references;
- artifact bytes use existing evidence artifact limits/blob storage;
- no unbounded labels or caller-selected metric names;
- per-principal and per-tenant rate limits use the existing API limiter.

## Retention and erasure

Canonical feedback is an append-only audit record of received assertions; it is
not automatically accepted as truth. Retention is finite and purpose-bound:

- The consent or lawful-basis authorization assigns each assertion, assessment,
  lesson, and artifact a deadline. `audit` is allowed only for a documented
  legal, security, or operational requirement and is never caller-selectable.
- Sensitive payloads and direct identifiers live in separately encrypted,
  erasable artifact storage. The immutable assertion envelope holds only opaque
  references, authority class, timestamps, and a keyed commitment.
- A retained envelope may point to an expired attachment tombstone; references
  do not prevent attachment expiry.
- Valid erasure deletes or crypto-shreds payloads and direct identifiers unless
  a documented legal hold applies. Retain only minimum non-linkable audit proof,
  erasure actor, reason, and time. An ordinary raw digest is not retained where
  it could confirm sensitive content by dictionary attack.
- Withdrawal immediately disables future collection, follow-ups, delivery,
  retrieval, lesson use, and new aggregation. Previously derived optional
  lessons are superseded and become non-retrievable.
- Operational `action_events`, `observability_events`, AgentBus chunks, and OTLP
  identifiers follow explicit bounded policies and are not canonical outcomes.

Before enabling deletion, use `RetentionService.stats` and `dry_run`, apply a
versioned policy with provenance, and retain the prune audit. Task archival and
outcome retention are separate; outcome-bearing task rows cannot be hard-deleted
while a retained assertion references them.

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

Logs/events carry opaque `event_id`, `task_id`, `evidence_id`, source kind, and
keyed commitment, but never statement text, artifact content, idempotency key,
raw external account identifier, or restricted URI. Do not use task, source, or
event IDs as metric labels; OTLP identifiers receive the same authorization and
retention treatment as operational personal data.

Initial operator alerts:

- oldest unreconciled record older than 15 minutes for 10 minutes;
- five consecutive worker failures;
- rejection ratio above 10% over 15 minutes with at least 20 requests;
- any identity/commitment mismatch replay;
- storage growth above the configured retention forecast.

Split SLOs for enabled tenants: accepted assertions are durable and queryable at
API commit; 99% become reconciled within five minutes; and 99% of authorized
notifications receive a delivery attempt within five minutes. AgentBus delivery
is separately observable and repaired from durable delivery rows.

## Rollout

Use additive, independently reversible flags:

- `MAC_OUTCOME_FEEDBACK_INGEST=0`
- `MAC_OUTCOME_FEEDBACK_RECONCILE=0`
- `MAC_OUTCOME_FEEDBACK_AGENTBUS=0`
- `MAC_OUTCOME_FEEDBACK_LESSONS=0`

1. **Contract-only:** ship validation, read paths, schema registry entry, and
   tests. All flags off. Verify old clients and schema startup on SQLite and
   PostgreSQL.
2. **Shadow ingest:** enable ingest for an allowlisted tenant/source. Persist
   evidence/history; worker and bus off. Compare accepted/rejected/replayed
   counts and inspect provenance/digest correctness.
3. **Shadow reconcile:** enable the worker with AgentBus and lessons off. Verify
   fenced checkpoint/renew, takeover, bounds, lag, poison-row handling,
   idempotent action events, and durable delivery retries.
4. **Canary delivery:** enable AgentBus for one project. Verify every recipient
   is authorized at send time, every opaque pointer resolves to the exact
   assertion, revoked recipients receive nothing, and no Hermes skill/memory file
   changes.
5. **Observation-only pilot:** assign consented clusters, keep lessons off, and
   validate measurement burden, missingness, privacy, and task-mix stability.
6. **Feedback pilot:** enable lessons only for preassigned treatment clusters and
   audit every retrieval. Keep control and observation-only boundaries isolated.
7. **Ramp or sunset:** expand only after preregistered efficacy and guardrails
   pass. Otherwise disable lessons and collection and execute retention policy.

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

Run a preregistered cluster-randomized pilot at the consented
user/workstream/agent boundary; do not randomize individual tasks across shared
memory. Freeze assignment for the study and prevent cross-arm lesson retrieval.
Use three arms:

1. `control`: current MAC task, evidence, audit, and memory behavior;
2. `observation_only`: intents and outcomes are recorded, but agents cannot
   retrieve them;
3. `feedback`: identical recording plus retrieval of independently approved,
   task-family-scoped lessons.

The observation-only arm separates learning from measurement, reminders, and
extra human attention. Preregister the randomization unit, minimum detectable
effect, sample/power target, minimum duration, stopping rules, clustered analysis
model, negative controls, and holdout period. Analyze intention-to-treat by
assigned cluster and retain every eligible task in the denominator, including
declined, negative, unresolved, and expired cases. Use deterministic external
measures or blinded adjudication; reviewers do not see agent or arm. The acting
agent's self-assessment is inadmissible as outcome evidence.

The primary endpoint is realized utility on *future* eligible tasks: `+1` when
the preregistered threshold is met with admissible evidence and `-1` for harm or
costly reversal. A verified no-material-change result may be `0`; missing,
expired, or indeterminate outcomes remain missing and are never scored as zero.
Report prespecified bounds and sensitivity analyses, including treating every
missing feedback-arm outcome as harm. Report the full distribution,
negative-outcome rate, clustered uncertainty, and subgroup harm—not only the
mean. Co-primary guardrails are human evaluation minutes, automated reads and
cost, latency, privacy or consent incidents, reversals, opt-outs, and the
fraction of users or workstreams made worse.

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

1. Turn off lesson retrieval, then AgentBus delivery, reconciliation, and
   finally ingest.
2. Apply withdrawal and retention rules; keep only records still authorized for
   inspection.
3. Allow the current worker transaction to finish or let its lease expire; do
   not reset checkpoints or pending delivery state.
4. Roll back application code only to a version that tolerates the additive
   tables and evidence kind. Relational outcome rows remain inert and do not
   affect task state.
5. If re-enabling later, resume retained checkpoints and delivery rows or reset
   only after an audited dry run. Deterministic IDs make replay safe.

Never roll back by truncating assertions, task history, or consent records;
editing Hermes skills; silently bypassing withdrawal; or treating absence of a
bus notification as absence of the canonical assertion.
