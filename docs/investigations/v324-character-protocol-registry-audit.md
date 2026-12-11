# v324 consolidated character protocol registry audit

## Verdict

`NEEDS_REVISION` for canonical admission or future bundled execution. The exact-byte registry is internally consistent and all five named source hashes verify, but its validation and consolidation claims are not yet fail-closed.

## Evidence boundary

Source registry SHA-256: `efa0176ae8109a4a747423b2521bb501860c959abe7ff5472db62b7e2ae36d50`. This was a no-compute artifact audit. It did not run training, inference, synthetic ratings, human-gate substitution, or alter the operator hold.

## Blocking findings

1. No executable registry-v2 validator was supplied. The included script validates only `character_instrument_consolidation_v1.json`, not the purported canonical registry.
2. The registry PASS receipt names a file but carries no registry digest. It can remain PASS after the registry changes, so it is not evidence of the reviewed bytes.
3. The five-entry set is asserted to be canonical without a machine-checkable inventory or admission source. Hash-valid listed entries do not prove completeness.
4. The proposed shared generation batches are not executable: the paired instruments have different frozen prompt sets, and no unified prompt-to-gate mapping states which outputs can validly serve each distinct preregistration.

## Required repair

Ship a registry-specific validator that binds the registry digest, derives completeness from an explicit active-instrument inventory, checks one-to-one map/registry agreement, and validates an explicit prompt-to-gate execution manifest without changing any original threshold. Then issue a digest-bound validation receipt and seek independent re-review before any authorized generation.

## Corrective artifact re-review (2026-12-11)

`PARTIAL_REPAIR`. The corrective validator and its receipt are preserved under `evals/investigations/evidence/v324-character-registry/repair/`; the verifier reproduces the claimed PASS while keeping the operator hold sealed. This closes digest binding, map/registry equality, source-hash verification, and basic prompt/gate-presence checks.

Two original findings remain open. The validator treats the consolidation map as the completeness oracle, but that map and the registry are mutually defined five-item lists, so equality does not derive completeness from an independent active-instrument inventory. Its prompt-to-gate manifest records only prompt counts and a boolean `gate_present`; it does not identify prompt IDs, output IDs, or the exact gate each output serves. Therefore the artifacts are mechanically self-consistent but still not canonical-complete or execution-ready.
