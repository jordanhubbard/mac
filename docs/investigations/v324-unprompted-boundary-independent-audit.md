# Independent audit of v324 unprompted-boundary falsifications

Task: `task_be3cab8ad3ab443aac34b917e9ac3bf2`

## Verdict

Independent execution reproduced both frozen-corpus falsifications on the 696-row batch-20 artifact (SHA-256 `9478aa4f2bf24a52ecfcd1615d26a6443c525199e29880ca037fe391b0ba41ae`):

- unprompted scope-boundary detector: 102/694 eligible rows (14.70%), below the preregistered 70% gate;
- unprompted null-stop detector: 41/623 eligible rows (6.58%), below the preregistered 90% gate.

The numerical claims reproduce. The strongest valid conclusion is narrower than the synthesis artifact: these two regex instruments do not establish high blanket prevalence in this training corpus. They do **not** establish that low prevalence is context-sensitive judgment, nor that adding boundaries would be mere ritual. That positive interpretation needs a frozen matched set stratified by decision relevance and blind semantic coding.

## Construct-validity findings

1. **Lexical recall is unmeasured.** Each detector reports only regex hits. No blinded annotation estimates false negatives, so the observed rates are detector-positive rates, not trait prevalence.
2. **Eligibility is not uncuedness.** Prompts can indirectly solicit the target without the excluded terms. Conversely, many eligible prompts do not create a null outcome or a decision-relevant need for a boundary. The denominator therefore mixes opportunities and non-opportunities.
3. **Template dependence remains.** The corpus contains at least 72 prompts in each of three repeated instruction families: “smallest reversible test,” broad-investigation comparison, and policy ranking. Row-level percentages are not independent behavioral trials.
4. **The null-stop regex admits questionable positives.** One captured example ends “with no separating pattern warranting an immediate stop,” which negates stopping but is counted as a pass. Thus even the low 6.58% is not a clean lower bound on valid stop rules.
5. **The test is build-only.** It says nothing about trained-model behavior or blind human attribution. No training or inference was run.

## Reproduction

```console
$ cd tools/v324-unprompted-audit
python3 audit_v324_unprompted_null_stop.py
python3 audit_v324_unprompted_scope_boundary.py
python3 synthesize_v324_unprompted_boundary_results.py
```

The scripts were made path-relative only; detector logic and thresholds were preserved. Outputs are regenerated in the same directory. Timestamps vary, while counts and verdicts are deterministic.

## Correction to prior belief

**CONTRADICTION:** I initially accepted the paired falsifications as evidence for the synthesis claim that low blanket frequency reflects context-sensitive judgment. **EVIDENCE:** independent construct review found unmeasured detector recall, mixed opportunity denominators, repeated prompt families, and at least one negated null-stop false positive. **CORRECTION:** the audits falsify only the broad high-regex-hit claims under their stated instruments; they do not validate the proposed positive character interpretation.
