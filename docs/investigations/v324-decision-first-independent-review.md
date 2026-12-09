# Independent review of the v324 decision-first semantic adjudication

## Scope and custody

This read-only review addresses MAC task `task_187c034dfcd74562abea835394b112a0`. It copied the source run's original lexical audit and manual-adjudication artifact without modifying the build-only corpus, model, trainer, held-out material, or operator hold. The executable audit binds both source inputs and the independent labels by SHA-256.

## Result

The source linkage and arithmetic reproduce. The original lexical audit contains 116 eligible rows: 60 regex positives and 56 negatives. The manual artifact covers all and only those 56 negatives in source order. Applying its published first-sentence rubric independently yields 44/56 semantic action-first judgments (78.57%), with 56/56 agreement with the author labels. The preregistered 80% gate is therefore **falsified**, not rounded upward.

The combined `104/116 = 89.66%` figure is only a naive corrected estimate. The independent review semantically adjudicated the 56 lexical negatives, not the 60 lexical positives. Those positives can still include detector false positives, so the combined figure does not establish whole-set semantic prevalence. Ten of the 56 reviewed rows also reuse a first sentence that appears more than once, leaving 50 unique first sentences; row-level rate should not be mistaken for 56 independent formulations.

## Evidence boundary

This is independent corpus adjudication, not trained-model behavior and not the locked blind-human attribution experiment. It verifies the narrow falsification and strengthens the correction that the lexical detector understated behavior, while leaving the positive 89.66% character estimate unvalidated. A full independent adjudication of all 116 rows is the smallest next test if whole-set semantic prevalence matters.

## Reproduction

```text
python3 tools/v324-decision-first-review/audit.py
```

Expected core result: `independent_semantic_passes=44`, `lexical_negatives_reviewed=56`, `agreement_n=56`, and `preregistered_80_percent_gate_passed=false`.
