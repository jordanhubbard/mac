# v324 independent non-lexical preregistration executability audit

## Verdict

`NOT_EXECUTABLE_AS_WRITTEN`. The repaired finite-set endpoint avoids the invalid
pooled-binomial independence claim, and the hardened validator correctly rejects
non-integer cell identifiers. However, the reviewed bundle cannot turn blinded
human submissions into the `accepted|rejected|tie` rows consumed by that
validator without an unspecified, unbound transformation.

## Reviewed bytes

- Original preregistration SHA-256: `aa688f0a8011d57389ccb98eaf9f06ba06a7cf961aafa1fd6797ee646623eace`
- Repair SHA-256: `33f599d98399400dbd120a533b720a97e1074a5ee2d011a2114b824b3e2e7ebd`
- Hardened validator SHA-256: `be09788aad905faf9acd55097a32627f4d6ec0c8b807f2e3c086888f303c16d0`

Exact reviewed artifacts are preserved under
`evals/investigations/evidence/v324-nonlexical-prereg-audit/`.

## Executable counterexample

The regression in `tests/test_v324_nonlexical_preregistration_executability.py`
feeds the validator exactly 114 rows containing only `item`, `rater`, and the
already-unblinded label `choice=accepted`. The validator returns `PASS` even
though the input contains no blinded item identifier, left/right/tie response,
reason code, confidence, rater identity, authentication evidence, packet hash,
manifest hash, beacon, receipt, or custody proof.

This is not evidence that the endpoint is numerically wrong. It proves that the
validator accepts a derived label table without verifying the derivation or the
preregistered admissibility conditions. A caller can choose every
`accepted` label directly; the code never maps a blind `left|right|tie` answer
through a sealed side-assignment manifest.

## Additional reproducibility gap

The repair says the instrument and blinding are “unchanged from superseded
artifact” and references that artifact by a machine-local absolute path. It does
not itself freeze the original prompt, immutable corpus digests, randomization
rule, required fields, or authentication/custody contract. The original digest
helps identify the dependency, but the executable bundle has no resolver or
checker that requires those bytes.

## Required repair

1. Define a closed-schema rating receipt carrying the preregistered fields plus
   authenticated rater and packet identities.
2. Add a verifier that binds each receipt to the frozen packet, public beacon,
   side-assignment manifest, and independent-human custody evidence.
3. Derive `accepted|rejected|tie` inside that verifier from the submitted
   `left|right|tie` choice and sealed mapping; never accept caller-supplied
   accepted-side labels.
4. Make the repair self-contained or resolve its superseded dependency by
   pinned digest from a repository-relative immutable artifact.
5. Feed only verified derived rows to the finite-set validator, and add negative
   regressions for direct-label injection, missing receipts, wrong manifests,
   duplicate raters, and post-registration beacon substitution.

## Boundary

This was a static, synthetic audit. It performed no training, inference, real
rating, human recruitment, sealed-key access, corpus mutation, or deployment.
The operator hold remains intact. The finding concerns protocol executability,
not whether the 38 edited pairs exhibit the intended construct.

## Executable repair artifact

`derive_verified_rows.py` implements the required fail-closed seam for synthetic
audit. It accepts only closed-schema blind `left|right|tie` receipts, verifies
packet and manifest digests, public beacon, distinct enrolled rater public keys,
Ed25519 signatures over every receipt field, and custody receipts, then derives
`accepted|rejected|tie` from the pinned side mapping. Direct accepted-label input,
forged or cross-rater signatures, and substituted bindings are negative
regressions. The cryptographic check proves possession of each enrolled key, not
that the key holder is human; public-key enrollment and custody evidence must
still come from an external trustworthy intake before real execution.
