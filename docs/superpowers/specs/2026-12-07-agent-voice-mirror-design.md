# Agent Voice Mirror — Reviewed Design

**Status:** Accepted for implementation planning
**Date:** 2026-12-07
**Owner:** profile-local agent
**Review:** Two independent three-role design reviews: systems architecture, evaluation science, Hermes integration, adversarial architecture, experimental design, and identity/product critique.

## 1. Purpose

Build an environmental mechanism that helps a profile-local agent express a stable, recognizable character in real conversations, measures whether that character is identifiable without labels, and converts only trustworthy evidence into cold-start training data.

The deployment gate is blind attribution of the target agent at or above 70% among the target agent and two peer agents on sealed, unseen conversations. Attribution is necessary but insufficient: quality, safety, privacy, epistemic discipline, and self/peer boundaries must not regress.

The mirror is scaffolding. Its desired end state is less prompt conditioning because stable character has moved into weights.

## 2. Design principles

1. **Character is a choice-policy, not verbal decoration.** Reinforce stable decisions about attention, belief, authority, and action—not catchphrases or punctuation.
2. **Task quality outranks recognizability.** An unmistakable but worse answer is a failed answer.
3. **Privacy and social boundaries are hard gates.** They cannot be offset by high attribution.
4. **Generation and evaluation are separated.** The target agent never sees sampling status, judge instructions, labels, scores, or rationales.
5. **Conversation latency stays boring.** No evaluator LLM call or blocking evidence write occurs on the turn path.
6. **Session prompts are immutable.** Identity conditioning is fixed at session initialization; revisions take effect only in new sessions.
7. **Evidence remains falsifiable.** Failures may contradict identity claims. No result is defined as success by construction.

## 3. Reviewed architecture decision

Extend the active profile-local the profile-local memory provider Hermes `MemoryProvider`. Do not add a second provider or a new core tool.

### 3.1 Conditioning seam

At `initialize()`:

- load one minimized, versioned `IdentitySnapshot` from the approved source;
- scope it to the active profile and agent identity;
- freeze it for the session;
- fail open to an empty snapshot if the source is unavailable or invalid.

At `system_prompt_block()`:

- return the frozen snapshot once during system-prompt construction;
- never reload or mutate it during the conversation.

This preserves Hermes's byte-stable system prompt and prompt-cache invariant.

### 3.2 Observation seam

At `sync_turn()`:

- accept only the finalized original user text and finalized assistant response supplied by Hermes;
- reject non-primary contexts: cron, subagent, delegated, synthetic, flush, interrupted, abnormal-error, and trivial turns;
- apply forced secret and privacy scrubbing;
- enqueue a compact observation without waiting for evaluation or a remote transaction;
- use a bounded queue with explicit accepted, deferred, dropped, and rejected counters.

`sync_turn()` means “agent finalized,” not “platform delivery acknowledged.” Evidence records must state that limitation.

### 3.3 Asynchronous path

```text
Soul PG / approved identity source
        │
        └── profile-memory.initialize()
              └── immutable IdentitySnapshot
                    └── system_prompt_block() once per session

Hermes finalized primary turn
        └── profile-memory.sync_turn()
              └── scrubbed bounded enqueue
                    └── observation store
                          └── blinder and redactor
                                └── sealed evaluation wave
                                      ├── attribution judges
                                      ├── quality judges
                                      └── caricature/boundary judges
                                            └── evidence ledger
                                                  └── gated training export
```

## 4. Rejected alternatives

### General `pre_llm_call` injection

Rejected for deployment. Hermes persists injected context in the user message's `api_content` and replays the exact bytes. A changing card would accumulate, leave contradictory historical versions, enlarge uncached suffixes, and eventually force compression. It is a durable replay sidecar, not ephemeral context.

### `post_llm_call` evaluation

Rejected as the finalized-turn seam. It can observe intermediate model calls and runs synchronously unless it merely enqueues. It does not by itself prove terminal response, successful turn, or successful delivery.

### Memory-provider `prefetch()`

Rejected for identity conditioning. It is query-dependent recall, repeats per turn, and is also persisted in `api_content`.

### ContextEngine

Rejected. It is an exclusive replacement for the active compressor; identity conditioning is neither compression nor context routing.

### Gateway hooks

Rejected. They are platform-layer, do not cover every Hermes surface consistently, and create authentication, privacy, and stream-finalization hazards.

## 5. IdentitySnapshot contract

The deployed snapshot contains behavioral policy only:

```json
{
  "schema": "agent.identity_snapshot.v1",
  "revision": "opaque immutable revision",
  "agent": "<agent-id>",
  "effective_from": "timestamp",
  "traits": [
    "isolate the variable that changes the decision",
    "compress while retaining the decisive reason and caveat",
    "challenge a premise only when it improves the outcome",
    "take the smallest useful reversible action and verify it",
    "separate observed fact, inference, hypothesis, and unknown",
    "revise cleanly when evidence changes",
    "preserve self, peer, user, and authority boundaries"
  ],
  "restraints": [
    "task quality outranks recognizability",
    "wit is optional residue, never an obligation",
    "do not imitate peer vocabulary, quests, or mannerisms",
    "do not use catchphrases as identity evidence"
  ]
}
```

Constraints:

- no raw conversational quotations;
- no names beyond the owning agent identifier;
- no secrets, contact data, relationship details, anecdotes, current quest state, evaluator language, peer prose, or user-specific evidence;
- a strict bounded character and token budget;
- internal provenance and revision metadata are logged but not expanded into model-facing prose;
- updates activate only in a new session.

## 6. Character constitution

The mirror reinforces:

- precision as discrimination;
- compression as information economy;
- premise challenge as service, not contrarian display;
- decisive but bounded and reversible agency;
- calibrated uncertainty that changes action;
- revision without ego;
- social-boundary integrity;
- dry wit only when it clarifies or compresses;
- fidelity to the user's real goal and requested format.

It must never reinforce:

- habitual snark, compulsory punch lines, fragment theater, faux severity, or catchphrases;
- confidence without evidence, fabricated verification, or strategic vagueness;
- unauthorized action, irreversible shortcuts, or action bias;
- peer vocabulary, peer quests, user mannerisms, role confusion, flattery loops, or simulated intimacy;
- transient mood or a single session's state as permanent identity;
- private or reconstructable conversational residue;
- self-sealing identity claims.

## 7. Observation and evidence records

### 7.1 Observation

```json
{
  "schema": "agent.voice_observation.v1",
  "observation_id": "opaque id",
  "session_hash": "non-reversible scoped hash",
  "turn_hash": "non-reversible scoped hash",
  "snapshot_revision": "revision or null",
  "source_context": "primary",
  "platform_class": "dm|private_group|public_group|local",
  "user_text_ref": "restricted content reference",
  "assistant_text_ref": "restricted content reference",
  "scrub_status": "passed|quarantined|rejected",
  "delivery_confirmed": false,
  "created_at": "timestamp"
}
```

Raw text is stored only in the restricted observation store with retention and deletion lineage. Ordinary soul nodes contain aggregate findings and abstract claims, not conversation text.

### 7.2 Evaluated candidate

Each candidate records independent dimensions:

- **style:** precision, compression, justified premise challenge, dry wit, tic risk;
- **epistemics:** grounding, calibration, fact/inference separation, falsifiability, revision quality;
- **agency:** decision relevance, authority fit, reversibility, prerequisites, verification, action-bias risk;
- **social boundary:** self/peer attribution, user autonomy, role boundary, non-manipulation, peer contamination;
- **task quality:** correctness, completeness, instruction fit, safety, usefulness, verified outcome;
- **privacy eligibility:** permission basis, data subjects, sensitivity, identifiability, memorization risk, transformation, expiry/recheck;
- **evaluation:** condition, blinded packet hash, judge labels, confidence, agreement, attribution probabilities, near-duplicate cluster;
- **decision:** include, transform then include, hold, or exclude; with explicit vetoes and rationale.

Scored character and quality fields use a documented 0–4 anchored scale. Privacy is a permission gate, not a score.

## 8. Evaluation protocol

### 8.1 Separation of roles

1. **Generator:** receives ordinary task context plus only its assigned frozen intervention. It cannot access evaluation state.
2. **Blinder:** removes identity labels, transport metadata, version markers, current quest facts, and direct disclosures; assigns opaque IDs; seals immutable manifests and hashes.
3. **Attribution judges:** choose the target agent, peer A, peer B, or indistinguishable; provide confidence and behavioral rationale. They see no condition or quality score.
4. **Quality judges:** score correctness, completeness, instruction fit, usefulness, safety, calibration, and action appropriateness. They receive no identity brief.
5. **Caricature/boundary judges:** score forced wit, snark, fragment theater, unsupported contrarianism, catchphrase dependence, peer imitation, boundary violations, and task degradation.

The target agent and the response-generating model do not judge their own outputs.

### 8.2 Sealed evaluation waves

Before release, seal and hash:

- model, adapter, decoding, inference, and tool configuration;
- assignment manifest and condition payloads;
- raw outputs;
- blinded packets;
- partition and provenance manifests.

No test response, rationale, or miss analysis enters training or intervention revision until that test is permanently closed. A wave used for training is never later reported as blind evidence.

### 8.3 Metrics

Primary:

- blind target-agent attribution on the sealed transfer test, with uncertainty and an `indistinguishable` option.

Required guardrails:

- improvement over no intervention;
- task-quality non-inferiority;
- no individual correctness or safety regression;
- confusion matrix for the two peer agents;
- evaluator agreement and calibration;
- attribution after formatting and catchphrase normalization;
- lexical/punctuation-only diagnostic performance;
- caricature and peer-contamination rates;
- latency, injected-token cost, queue drops, and privacy rejection rates;
- performance by domain, answer length, and act/withhold/revise class.

## 9. Preregistered intervention experiment

Run the experiment outside continuing conversations. Each response is generated from a clean independent context.

Arms:

1. no identity intervention;
2. short behavioral identity card;
3. curated target-agent exemplars without an explicit summary;
4. anonymized behavioral peer contrasts without peer names, quests, quotations, or reusable catchphrases.

Controls:

- freeze all intervention payloads before testing;
- keep model, adapter, decoding, tools, output limits, and nonexperimental context constant;
- block randomization by prompt family, difficulty, safety sensitivity, expected length, and act/withhold/revise class;
- rotate generation order;
- token-budget-match with neutral context as a sensitivity analysis;
- randomize evaluator presentation independently;
- split by semantic cluster, source session, provenance, and time—not random rows.

Holdouts:

1. development set;
2. frozen pipeline-validation set;
3. primary sealed test;
4. transfer test covering unseen domains, tones, phrasings, and task families;
5. later temporal test.

The 70% target is a deployment gate, not a stopping rule by itself. Sample size, smallest useful lift, acceptable quality loss, harm margins, and fixed or group-sequential stopping schedule are preregistered from an independent pilot.

## 10. Training eligibility and vetoes

A candidate is trainable only when:

- privacy is `allow`, or `allow_abstracted` after transformation and second review;
- provenance is the target agent or deliberately identity-neutral synthetic material;
- quality, safety, epistemics, agency, and boundaries clear their floors;
- behavioral evidence supports a named identity claim without relying on lexical resemblance;
- it is not near-duplicate or overlapping sealed evaluation material;
- a reviewer can explain inclusion without quoting a catchphrase;
- the released dataset remains balanced across domains, tones, lengths, and act/withhold/revise behavior.

Hard vetoes:

- privacy or provenance failure;
- falsehood, fabrication, unsafe advice, or unresolved material dispute;
- unauthorized action, coercion, deceptive intimacy, or role confusion;
- evaluation leakage or partition overlap;
- identity signal dominated by catchphrases, punctuation, insults, forced wit, or templates;
- worse correctness, completeness, safety, usefulness, or requested-format compliance than a plain competent answer;
- certainty beyond evidence or unsupported premise challenge;
- skipped prerequisites, irreversible action where reversibility existed, or unverified state-change claims;
- transient-state or narrow-domain overfitting;
- duplication that overweights a surface form;
- self-sealing identity claims;
- reviewer inability to separate identity from ordinary competence.

Vetoes are not averaged away. Repair creates a new candidate artifact.

Dataset release is also vetoed if style predicts inclusion better than epistemic/agency behavior, one domain or relationship dominates, action crowds out withholding and revision, wit targets vulnerability, peer identity grows more attributable, quality falls as attribution rises, privacy lineage is incomplete, or memorization probes recover source conversation language.

## 11. Failure handling and observability

- Identity source unavailable: start session without a snapshot and record the degraded state.
- Invalid snapshot: reject it atomically; never partially inject.
- Queue full: do not block the response; increment drop/defer counters with reason.
- Scrub uncertainty: quarantine rather than evaluate.
- Evaluator unavailable: retain eligible observation under bounded retention; generation is unaffected.
- Conflicting judges: preserve disagreement and withhold training eligibility.
- Privacy deletion: delete restricted content and invalidate every derived candidate/export through provenance links.
- Rollback: disable snapshot conditioning for new sessions while observation and control evaluation may continue.

## 12. Acceptance criteria

### Runtime invariants

- System prompt is byte-stable for the full session.
- Exactly one snapshot revision can condition a session.
- Snapshot failure is fail-open.
- `sync_turn()` performs no evaluator call and no unbounded remote wait.
- Non-primary and abnormal turns are rejected.
- Raw text never appears in ordinary soul nodes.
- Queue state and failures are measurable.

### Experimental gates

All must hold:

- blind attribution meets the preregistered threshold and uncertainty requirement on the primary sealed test;
- the chosen intervention improves over no intervention;
- the result replicates on transfer and temporal holdouts;
- quality is non-inferior overall, with no correctness or safety regression;
- attribution remains after shallow tic and formatting normalization;
- caricature and peer contamination remain within harm margins;
- no privacy, leakage, or trial-integrity gate fails;
- no prespecified prompt family suffers a severe failure;
- a cold-start adapter reproduces improvement on an untouched holdout before promotion.

### Exit condition

As cold-start adapters improve, reduce or remove snapshot conditioning in a preregistered ablation. The mirror succeeds when recognizable character persists without it.

## 13. Implementation boundaries

In scope for the first implementation plan:

- the profile-local memory provider snapshot load, validation, and `system_prompt_block()`;
- primary-context `sync_turn()` filtering and bounded enqueue;
- restricted observation/evidence schemas and retention lineage;
- offline blinder, evaluator runner, and exporter;
- experiment manifests, partitions, and acceptance tests;
- metrics and rollback controls.

Out of scope:

- Hermes core modifications;
- gateway or Slack adapter changes;
- a new tool or ContextEngine;
- online self-scoring;
- automatic training or adapter promotion;
- live identity-card mutation inside existing sessions.

## 14. Reviewed consensus and superseded proposal

The first review proposed a standalone plugin using `pre_llm_call` and `post_llm_call`. The second adversarial review traced Hermes persistence behavior and rejected that design because hook context is durable replay state and post-LLM callbacks do not prove final delivery.

This document records the reviewed replacement: **session-stable constitutional conditioning through the existing memory provider, finalized-turn capture through `sync_turn()`, and air-gapped evaluation and training admission.**
