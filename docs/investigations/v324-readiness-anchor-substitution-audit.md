# Independent audit: v324 readiness trust anchor

**Verdict: NEEDS_REVISION.** The reviewed readiness summarizer now verifies that three named source files match hashes declared by its readiness receipt. That closes accidental byte drift, but the receipt and hashes share one mutable trust boundary.

## Executable finding

`tools/v324-readiness-anchor-audit/prove_substitution.py` copies the exact reviewed summarizer, replaces all three evidence files with trivial attacker-controlled JSON, rewrites the receipt hashes to match those bytes, and preserves its self-declared PASS booleans. The unchanged summarizer exits zero and emits `HOLD_READY`.

This is a trust-anchor substitution, not a hash collision. The summarizer proves internal consistency of a supplied bundle; it does not prove that the supplied receipt or evidence identities are canonical.

## Required repair

1. Pin the readiness-receipt digest outside the reviewed bundle, or require an independently signed append-only attestation over it.
2. Resolve canonical evidence identities from that external trust root rather than from filenames supplied by the receipt.
3. Fail closed when the trusted receipt digest or any transitively bound source digest differs.
4. Retain the current tamper test and add this self-consistent whole-bundle substitution as a negative regression.

No training, inference, scoring, corpus mutation, held-out access, or operator-hold change occurred.
