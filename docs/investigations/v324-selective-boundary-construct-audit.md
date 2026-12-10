# Independent construct audit: v324 selective-boundary claim

**Task:** `task_83b4a5b36ce84792bf3c1b3b543a7c23`  
**Frozen source SHA-256:** `9478aa4f2bf24a52ecfcd1615d26a6443c525199e29880ca037fe391b0ba41ae`  
**Scope:** Read-only corpus audit. No training, inference, or corpus mutation.

## Result

Independent execution reproduced the original lexical counts: 91/421 detector-positive rows in the group called `diagnostic`, versus 22/275 in its complement, a 2.7019x ratio. It did **not** establish the stated construct that scope boundaries are selectively deployed as judgment rather than ritual.

The grouping instrument is an unvalidated disjunction of broad words and phrases. For example, `first`, `test`, `comparison`, `what action`, or `what single` is enough to label a prompt diagnostic; every unmatched prompt is then called open. Neither side received independent semantic labels. The outcome regex likewise has no measured precision or recall.

The apparent row-level signal is concentrated: only 44 distinct matched evidence strings account for 113 positives, and the ten most common strings account for 79/113 (69.91%). Three strings each recur 19 times: `that contrast can locate the difference; it cannot`, `the evidence can identify one boundary at a time; it cannot`, and `that comparison belongs only`. The source also contains 59 rows whose exact prompt is repeated, with multiplicity up to three. Thus 696 rows are not 696 independent opportunities for the claimed behavior.

## Verdict

`RAW_COUNTS_REPRODUCED_CONSTRUCT_NOT_ESTABLISHED`

The counts are valid outputs of the supplied lexical instruments. A positive character inference requires an opportunity-conditioned sample with independently coded prompt type and independently validated semantic boundary labels; this audit supplies neither. The safe conclusion is descriptive only: the detector fires more often in the lexically selected group.

## Reproduction

```console
$ python3 tools/v324-selective-boundary-audit/audit_selective_boundary.py
```

The executable writes `v324_selective_boundary_construct_audit.json` beside itself. Re-running it must reproduce the frozen source hash, counts, marker-level breakdown, exact-repetition statistics, and detector concentration.
