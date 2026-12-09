# Independent design audit of the v324 decision-first blind packet

## Scope and custody

This read-only audit addresses MAC task `task_13e074ab9ce444fd95956293ccbf02f6`. It binds the originating experiment's run-517 24-item packet at SHA-256 `cf16225fcfa5bbd6b51ec1f6903690adf12b6430276c1f8e71b55e54dff40fe3` and inspects only design metadata and structural dependence. It does not label responses, access held-out material, run inference or training, mutate the corpus, or alter the operator hold.

## Result

The packet is usable for blind per-item semantic labeling, and its proposed Fleiss kappa becomes identifiable once at least three independent raters provide a complete label matrix. It is **not independently auditable as the claimed 12-failure / 12-matched-control design**, however. Each item omits its source row identity, and the packet contains no concealed stratum commitment or stratum hashes. Its two source entries provide only filesystem paths and whole-file hashes. An auditor must therefore either trust the construction claims or inspect class-revealing upstream artifacts, which breaks the clean separation between validating the sample design and scoring the blinded items.

The randomization seed does not repair this: no randomization algorithm/version or source-order hash is specified, so the order and selection cannot be replayed from the packet. The matching claim likewise lacks paired item IDs or a committed matching manifest.

Structural dependence is material. The 24 rows contain only 18 unique candidate first sentences; 10 rows belong to repeated-sentence groups. One sentence appears four times, and three other sentences appear twice. The prompts themselves are unique, so this is response-template clustering rather than exact prompt duplication. Raw agreement and Fleiss kappa may still be reported descriptively, but row-level precision should not be presented as 24 independent formulations or as a population estimate without cluster-aware treatment.

## Smallest repair

Before collecting ratings, publish two hash-bound artifacts:

1. the unchanged rater packet, containing no labels; and
2. a sealed construction manifest mapping packet IDs to source row IDs, failure/control strata, matched-pair IDs, word counts, source-order hash, and the exact selection/randomization implementation version.

Commit to the manifest hash before ratings, keep the manifest unavailable to raters, and reveal it only for design verification after labels are frozen. Preregister both row-level descriptive metrics and a unique-sentence or cluster-aware sensitivity analysis.

## Reproduction

```text
python3 tools/v324-decision-packet-review/audit.py --check
```

Expected core result: 24 items, 18 unique first sentences, 10 rows in repeated-sentence groups, no row linkage, no concealed stratum commitment, and no replay-complete randomization specification.
