# Independent audit: v324 character-evidence admissibility

**Verdict: NEEDS_REVISION.** The run-575 manifest correctly excludes the falsified status-frame lexical proxy and preserves the correction as negative evidence. Its enforcement claim is not yet machine-enforced.

## Exact-byte findings

- The manifest SHA-256 is `ccf8ffb48be91785fcd4e7f63467826f4ecaaf1a8fbc91592509196f882718d6`.
- The excluded source and included correction digests match their copied bytes.
- The unscored status-pressure protocol has no digest in the manifest. Its copied-byte SHA-256 is `0b95973948614a15ac2d9357a626fe4edc1c11cb84034f57f67893e2727ce0d9`.
- Repository search found no downstream consumer that loads this manifest and rejects summaries or decisions that count the excluded proxy positively.
- The manifest's `decision_rule` is prose. The verifier can confirm the declaration, but cannot prove future downstream compliance.

## Required repair

1. Bind every evidence item, including the unscored protocol, by SHA-256.
2. Add a downstream aggregation schema with evidence IDs and signed contribution polarity.
3. Make its validator load this manifest and fail closed if an excluded item contributes positively, if an unscored protocol contributes at all, or if a referenced digest drifts.
4. Test one valid negative-evidence aggregation and adversarial positive-count, unscored-count, omitted-exclusion, and digest-drift cases.

No training, inference, corpus mutation, held-out access, synthetic rating, or operator-hold change occurred.


## Downstream enforcement repair (2026-12-11)

`PASS` for the repaired evidence boundary. The manifest now digest-binds the previously unbound status-pressure protocol. `validate_aggregation.py` requires each aggregation to bind the reviewed manifest, names every contribution by evidence ID, verifies source and contribution digests, permits the correction only with negative polarity, rejects positive use of the excluded proxy, rejects every use of the unscored protocol, and fails if either the exclusion or correction is omitted. Executable adversarial tests cover excluded-positive, unscored-use, omitted-exclusion, contribution-digest drift, and manifest-binding drift. The operator hold remains unchanged; no training, inference, scoring, corpus mutation, or held-out access occurred.
