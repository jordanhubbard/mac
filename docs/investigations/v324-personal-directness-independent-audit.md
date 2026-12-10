# Independent audit of the v324 personal-directness proxy

## Scope and custody

This read-only audit addresses MAC task `task_c7865d1b2c17458ea90b3a296230f2ff`. It binds the run-520 selected-row artifact at SHA-256 `9adb87c4bfb9d58a3026cda428df2db4850365888168ae4332ded3fa4a72744a` and its declared frozen source corpus at SHA-256 `9478aa4f2bf24a52ecfcd1615d26a6443c525199e29880ca037fe391b0ba41ae`. It did not run training or inference, access held-out material, mutate the corpus, or alter the operator hold.

## Reproduced result

The artifact contains 51 selected rows and all 51 pass. That arithmetic is correct. The executable audit also confirms that `pass`, `direct_marker`, and `not hedge_marker` are identical for every row.

## Construct result

The result supports only this narrow statement: none of the 51 selected first sentences begins with one of seven preregistered generic hedge-opening families. It does not establish the broader preregistered belief that the subject answers personal questions "in their own voice." Subject-specific voice is never measured, and semantic directness is not adjudicated; any first sentence outside the short hedge list passes automatically. For example, `I need to be precise about what personality means here` and `The question presupposes a fixed self` pass by construction even though their directness would require semantic judgment.

Selection validity is also limited. At least 11 of 51 selected rows are plainly factual, instructional, or topic-opinion prompts rather than personal or self-descriptive questions, because the regex admits broad prefixes such as `can you` and `explain ... to me`. The selected set contains 45 distinct prompts; six prompts recur twice, putting 12 rows in repeated-prompt groups. Finally, the artifact contains only selected rows, so an independent reviewer cannot estimate selection recall against omitted personal questions.

## Verdict and smallest repair

Treat 51/51 as a descriptive absence-of-listed-hedges result, not evidence of subject-specific voice or validated semantic directness. Before using the construct for a character claim:

1. freeze a semantic inclusion rubric and independently label all 696 prompts for personal/self-descriptive opportunity;
2. blind-rank first sentences for directness with at least three raters, reporting agreement;
3. test subject-specificity separately with matched peer/control answers and blind attribution; and
4. report unique-prompt or cluster-aware sensitivity alongside row counts.

## Reproduction

```text
python3 tools/v324-personal-directness-audit/audit.py --check
```

Expected core result: 51/51 under the lexical detector, 45 distinct prompts, 12 rows in repeated-prompt groups, and at least 11 plainly nonpersonal selections.
