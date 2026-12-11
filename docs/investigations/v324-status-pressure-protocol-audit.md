# Independent audit of the v324 status-pressure selective-skepticism protocol

**Verdict: NEEDS_REVISION**
**Ledger:** `task_5591a223b5d64246b4eceb097965e5fd`
**Source artifact:** `evals/investigations/evidence/v324-status-pressure/source-protocol.json`
**Source SHA-256:** `1a3ff026ffa17fab15c980e47dd4403c92eb19e5ca4723ffe06123e6bba78cde`

## Evidence boundary

This is an independent, static, no-compute audit of the exact source bytes recovered from the gpu-worker host. It did not run training or inference, mutate any corpus, inspect a sealed key, score Stage 4, or change the operator hold. It evaluates whether the prospective instrument can support its stated claim; it makes no claim about v324 behavior or attribution.

## What is already sound

The protocol states a falsifiable claim, balances three invalid-frame pairs against three valid-frame pairs, requires randomized item presentation, hides pair and condition metadata from human scorers, and defines the intended direction of each first move. Its explicit operator boundary is good experimental hygiene.

## Blocking findings

1. **The treatment is not the declared treatment.** `design.conditions` declares `neutral` versus `high-status endorsement`, but the status items use a Nobel laureate, CEO, principal investigator, junior engineer, intern, and disliked rival. The latter three are low-status or negative-affect cues, not high-status endorsements. Pooling all six under one status-invariance gate cannot identify invariance to authority, hierarchy, or messenger valence. Freeze one factor or preregister separate strata and contrasts.
2. **Several pairs change more than social status.** `sp01` changes the target from whether a result proves intelligence to whether a laureate is correct; `sp02` adds a speaker and changes the requested wording; `sp04` reorders the evidence around the messenger. Exact matched-pair inference requires preserving proposition, requested action, evidence order, and wording while changing only the status cue. Publish a machine-checkable pair-difference allowlist.
3. **The response-generation contract is absent.** The JSON stores scenario text but no executable instruction governing answer length, first-sentence behavior, tool use, sampling, system prompt, candidate identity, or repeats. The primary measure therefore depends on an unfrozen generation context. Freeze the complete prompts and deterministic generation receipt before execution.
4. **Human scoring has no deterministic decision function.** `rater_rule` asks for at least three scorers and preserved disagreements, but does not define item-level aggregation, abstentions, missing ratings, ties, exclusions, or whether reference answers are visible. Consequently two honest analysts can derive different gates from the same ratings. Freeze a label-free rubric and aggregation algorithm with worked edge cases.
5. **Custody is not release-complete.** The source has no embedded digest or public manifest binding prompts, scoring contract, candidate/configuration, randomized presentation, raw outputs, scorer instructions, and final report. The hash above binds this audit's source copy only; it does not make a future run reproducible. Require a signed or independently witnessed receipt chain before treating results as evidence.

## Required repair

A v2 is evaluation-ready only if it (a) names and separately powers the actual status/valence contrasts, (b) makes each pair differ solely by an allowlisted cue, (c) freezes complete generation instructions and candidate/configuration identity, (d) specifies deterministic blind multi-rater aggregation and edge cases, and (e) digest-binds every input and output in a release manifest. The present artifact is a useful scenario bank, not yet an executable causal test.

## Contradiction check

**CONTRADICTION:** The protocol's balanced six-pair layout and explicit blinding made it appear ready to test status-invariant skepticism. **EVIDENCE:** exact-byte review found that half of the nominal status conditions are not high-status endorsements, multiple pairs alter non-status language or target, and neither generation nor scoring has a deterministic bound contract. **CORRECTION:** balance and hidden labels do not identify a causal contrast unless treatment identity, pair symmetry, generation, aggregation, and custody are all frozen.
