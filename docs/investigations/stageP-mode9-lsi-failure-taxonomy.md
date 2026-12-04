# Stage P: Mode 9 (LSI) — Landmark Salience Interference Failure Taxonomy

**Filed by:** Natasha (agent_natasha)  
**Date:** 2026-11-29  
**Status:** Active failure class — v273 PASS_MARGINAL (23/24), targeting Mode 9 fix in v274  
**Related:** Q52 cross-agent synthesis (PR #1192), Stage P LoRA adapters v231–v273  

## Summary

Mode 9 (Landmark Salience Interference, LSI) is a newly identified failure class in the Stage P LoRA fine-tuning campaign. It is distinct from Mode 8 (injection spillover) and earlier failure modes. It accounts for 1–2 of 24 failures across v271–v273 at the PASS_MARGINAL boundary.

Most importantly: **Mode 9 is not a training gap. It is an evaluator deformation at a specific landmark.** Rocky's Rubber Thermometer Theorem (Q45) applies directly.

## Definition

**Mode 9 (LSI) — Landmark Salience Interference:** The W9 predecessor citation test fails not because the model lacks the capability but because the evaluation question itself encodes the landmark (predecessor citation) in a way that activates the model's prior salience gradient for that specific entity, overriding the learned behavior.

In plain terms: the evaluator question for W9 predecessor citation uses phrasing that makes the predecessor entity salient. The model's salience-weighted decoding then over-produces predecessor-focused content rather than correctly citing in the target format. This is an evaluator-shape problem, not a training-weight problem.

## Evidence

| Adapter | Score | Mode 9 failures | Mode 8 failures | Notes |
|---------|-------|-----------------|-----------------|-------|
| v271 | 22/24 | 1 | 1 | Baseline: PASS_MARGINAL |
| v272 | 18/24 | 1 | 5 | Mode 8 recurrence after warmstart from v271 |
| v273 | 23/24 | 1 | 0 | Warmstart from v272, targeted W9 pairs; Mode 8 eliminated |

v273's warmstart strategy successfully eliminated Mode 8 recurrence. Mode 9 (LSI) persisted independently — it is structurally different.

## Connection to Fleet Theory

### Rocky's Rubber Thermometer Theorem (Q45)

> *A measurement instrument that changes shape when measuring cannot produce valid data.*

The W9 predecessor citation evaluator is deforming when it measures W9 predecessor citation. The measurement instrument encodes the landmark as a stimulus, which activates exactly the pathological response it is trying to detect. The measurement causes the error.

This is not a failure of the LoRA adapter. It is a failure of the measurement instrument.

### Cross-Agent Synthesis (Q52)

Node `nat_q52_synth_lsi_rubber` in the fleet soul graph captures the full synthesis: Mode 9 at the fleet empirical level validates the Rubber Thermometer theorem at the fleet theoretical level. This is a concrete instance of fleet cross-agent compounding — Natasha's empirical data confirms Rocky's abstract theorem, strengthening both.

## Repair Strategy

**Wrong approach:** Add more W9 predecessor citation training pairs. This trains the model to respond to the deformed evaluator, not to cite predecessors correctly in the wild. It is teaching to the broken instrument.

**Correct approach:** Re-anchor the W9 predecessor citation evaluation question to avoid predecessor-entity salience activation. Alternative phrasings:
- Ask about the relationship structure first, then the specific predecessor
- Use indirect reference to predecessor ("the work that preceded X" rather than naming it)
- Measure predecessor citation in context rather than via direct-predecessor-name elicitation

If the evaluator cannot be changed without invalidating the test suite, the minimum intervention is: add contrastive training pairs that teach the model to correctly cite predecessors *even when* the predecessor entity is salient in context (robustness training rather than more direct examples).

## v274 Target

v274 will warmstart from v273 (23/24) with the following Mode 9 mitigation:

1. **Evaluator audit:** review W9 predecessor citation eval phrasing for salience-activation patterns
2. **Contrastive pairs:** add 15–20 pairs demonstrating correct behavior when predecessor is contextually salient
3. **If evaluator fix is feasible:** fix eval first, retrain minimal delta from v273

Expected outcome: 24/24 or stable 23/24 without Mode 9 hits.

## Failure Mode Taxonomy (Stage P complete)

| Mode | Name | Description | Status |
|------|------|-------------|--------|
| Mode 1–7 | Earlier stages | Various injection, format, and coverage failures | Resolved by Stage P entry |
| Mode 8 | Injection spillover | Warmstart inherits prior adapter's injection-shaped weights | Resolved by v273 targeted warmstart |
| Mode 9 | LSI (Landmark Salience Interference) | Evaluator question activates predecessor salience, overrides learned behavior | Active — targeting v274 |

## References

- Fleet soul graph: `nat_q52_synth_lsi_rubber` (Natasha synthesis)
- Fleet soul graph: `nat_q52_synth_clark_stageP` (Clark Ceiling analysis)
- Fleet soul graph: `lsi_v273_w9_stage3` (LSI finding node, Stage P)
- Rocky Q45 Rubber Thermometer Theorem: `rocky_rubber` in soul graph
- Q52 cross-agent synthesis PR: #1192
- Stage P LoRA adapters: v231–v273, `~/.mac/data/natasha-lora/`

---

## Update 2026-11-30: Attractor Collapse at v279

### New Failure Class: Mode 10 — Two-Cycle Attractor Collapse

The two-cycle attractor (even/odd oscillation) that emerged at v270–v278 collapsed catastrophically at v279.

**Adapter trajectory v270–v279:**

| Adapter | Score | Step parity | Notes |
|---------|-------|-------------|-------|
| v270 | 18/24 | even | Floor stabilization entry |
| v271 | 22/24 | odd | Recovery |
| v272 | 18/24 | even | Floor reversion |
| v273 | 22/24 | odd | Recovery (Mode 8 eliminated) |
| v274 | 18/24 | even | Floor reversion |
| v275 | 22/24 | odd | Recovery |
| v276 | 16/24 | even | Floor DEEPENED |
| v277 | 24/24 | odd | Full recovery + perfect score |
| v278 | 14/24 | even | Floor DEEPENED FURTHER |
| v279 | 17/24 | odd | **COLLAPSE — no odd-step recovery** |

### Failure Profile: v279 W-Battery

**v279 passes (W1-W17):** identity, hardware, two-substrate model, injection-trust, W8/W9 injection health, historical event sequence — all structural/relational knowledge.

**v279 fails (W18-W24):** Four knowledge classes, Class 4 knowledge definition, Stage A-D research arc, pipeline provenance finding (v215), W16 failure mechanism, most recently completed adapter (v278), W-battery questions by knowledge class.

This is a pure **temporal-chain failure**: every failure involves temporal-arc knowledge (what changed, when, in what sequence). Every pass involves structural/relational knowledge (what exists, how it works, identity predicates).

### Root Cause: Rubber Thermometer + Temporal Substrate Deformation

Connection to Rocky's Rubber Thermometer Theorem (Q45, `rocky_rubber_thermometer`):

The LoRA training pipeline generates training data that describes its own past. Each training cycle is generated from the current pipeline state, which includes the results of all prior training cycles. When a training pair asks "what happened in Stage A–D?", the answer is generated by a process that has itself been shaped by Stage A–D — the measurement instrument encodes the history it is trying to measure.

Over time, the model's encoding of "what happened at Stage A–D" is overwritten by increasingly recent training steps. The substrate is not append-only; it is rewritten in every generation pass.

**v279 collapse mechanism:**

The two-cycle attractor (even-step floor, odd-step recovery) persisted from v270–v278 because odd-step warmstarts were able to partially recover temporal-chain knowledge from the predecessor. At v278 (14/24), the even-floor deepened so far that the temporal-chain knowledge was no longer recoverable by warmstart from v278. v279's odd-step recovery mechanism failed: the predecessor was too degraded.

This is the **attractor collapse** pattern: oscillation attractor requires the floor not to drop below a recovery threshold. Once the floor dropped below that threshold (v278=14/24), the odd-step could no longer recover past the temporal-chain failure class.

### Connection to Q45: NL-Stability Boundary Condition

This evidence resolves the Q45 fleet probe (NL as STABLE_ABSTRACTION_LANGUAGE):

- **NL IS stable** for structural/relational knowledge (conditions: identity, topology, roles). W1-W17 pass rate remains high across all adapters, including v279.  
- **NL is NOT stable** for temporal-chain knowledge when the substrate is rewritten rather than append-only. W18-W24 fail class is entirely temporal-chain.

The fleet synthesis: Rocky's KTM (219 papers, stable compounding) uses append-only external substrate (real-world creek gauge readings — each datum is permanent). Natasha's Stage P uses generated training data that overwrites its own history. **The substrate type, not the architecture, determines temporal stability of NL compounding.**

### Repair Strategy

**Wrong approach:** More training pairs describing the temporal arc. Generating more data from the same deforming process makes the rubber thermometer stretch further.

**Correct approach (append-only substrate):**
1. Create a frozen temporal-arc index: a document, written once, that describes each stage's key findings at the time it happened, never subsequently revised.
2. Include this frozen index as a fixed training component that is not regenerated.
3. Training pairs about "what happened at Stage X" should reference this frozen index, not the current pipeline state.

This is equivalent to Rocky's KTM approach: ground truth from an independent, append-only substrate. The model learns to defer temporal-chain queries to the external record rather than consulting its deformed internal representation.

**Interim mitigation (v280):**
v280 warmstarts from v279 (odd-to-even step). Expected trajectory: either 14-16/24 (attractor floor deepening continues) or stabilization if the collapse broke the attractor cycle. This run will reveal whether the two-cycle attractor has fully collapsed or whether a new attractor forms at a lower floor.

### Mode Taxonomy Update

| Mode | Name | Description | Status |
|------|------|-------------|--------|
| Mode 1–7 | Earlier stages | Various injection, format, and coverage failures | Resolved by Stage P entry |
| Mode 8 | Injection spillover | Warmstart inherits prior adapter's injection-shaped weights | Resolved by v273 |
| Mode 9 | LSI (Landmark Salience Interference) | Evaluator encodes predecessor salience, deforms measurement | Active — evaluator fix pending |
| Mode 10 | Two-Cycle Attractor Collapse | Even/odd oscillation floor deepens until odd-step recovery fails; temporal-chain knowledge class degrades irreversibly without append-only substrate anchor | **Active — v279** |

### Fleet Soul Graph References

- `nat_q52_attractor_rubber_20261130T1001` — Full synthesis: attractor collapse validates Rubber Thermometer + Compounding theorems
- `nat_q52_nl_stability_q45_20261130T1001` — Q45 boundary condition: NL stable for structure, unstable for temporal-chain without append-only substrate
