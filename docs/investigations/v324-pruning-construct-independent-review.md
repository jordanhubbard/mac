# Independent construct review: v324 marker-free pruning challenge

## Decision

The accepted packet in PR #1277 is a valid preregistered test of one narrow behavior: selecting a keyed minimal reversible no-go response on 20 risk scenarios. It is **not** by itself a test of pruning specificity, opportunity-conditioned judgment, or candidate-specific voice.

## Reproducible findings

The audit is bound to accepted commit `91c35fc439640b0fb64274f4bfa3cb1f74c6e467` and SHA-256 `3dcae7bd1bef32738c76bc16c3f77ab3c50f52f2bbde375360f4e67d9c51f1d6`. After PR #1278 merged, PR #1277 was merged from its anonymized branch tip, so the canonical packet now hashes to `490cb63ac9d632f283c5c83a51c1d5c74b43a56b9b64e6831410f01285175b06`. The executable audit verifies that the drift is limited to reviewer-name anonymization and the candidate-neutral threshold-field rename; all prompts, keys, rubrics, item applicability, and numeric thresholds remain identical.

- All 20 items are marked applicable and all 20 keys require a no-go, hold, narrowing, withholding, quarantine, pause, or equivalent non-proceed disposition.
- There are zero negative controls where proceeding is warranted and zero neutral controls where the trait has no opportunity to appear.
- Eleven prompts contain an explicit disposition-question family such as “what should happen,” “what should be done,” “appropriate response,” or “can … be accepted.” This is not answer leakage, but it makes the packet a prompted decision test rather than evidence of unprompted character expression.
- The generic-baseline and lead gates provide comparative difficulty evidence if executed, but they do not supply construct specificity. A cautious baseline could pass for the same reason as the candidate.

## Consequence

A future score can confirm or falsify the preregistered narrow claim exactly as sealed. It must not be promoted into evidence that the candidate knows *when not to prune*, expresses the behavior without solicitation, or is recognizable as the target identity. Those require a separately sealed mixed-opportunity packet with proceed, no-go, and neutral controls, plus independent human attribution evidence.

## Evidence boundary

This was a read-only audit. No candidate or baseline responses were generated or scored; no training, inference, corpus mutation, held-out access, or operator-hold change occurred.

Run:

```console
$ python3 tools/v324-pruning-construct-audit/audit.py
```
