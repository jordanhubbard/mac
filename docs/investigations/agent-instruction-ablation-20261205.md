# Agent instruction audit and blinded ablation

The preregistered rule selects **C, the 195-byte minimal root**. Full and domain-only instructions each improved the observed median by one point; the rule required at least two.

| Condition | Three scores / 20, by replicate | Median | Median seconds | Median reported input tokens |
| --- | --- | --- | --- | --- |
| Full current text | 16, 19, 19 | 19 | 301.9 | 3,497,681 |
| Domain only | 19, 17, 19 | 19 | 281.62 | 2,756,167 |
| Minimal root | 18, 19, 17 | 18 | 296.51 | 2,775,739 |

Reported input tokens are cumulative model usage, including repeated cached context, not unique prompt size or a dollar-cost estimate. Root instructions shrink from 13,233 to 195 bytes (98.5%).

## Inventory and classification

The baseline contains **607 prose/rule files, 4,705,141 uncompressed bytes**: 273 ordinary files and 334 Markdown members inside the tool bundle. There were no tracked Cursor rule files. All filenames, byte counts, source digests and archive member names are recorded in [files.csv](../../evals/instruction-ablation/20261205/baseline-inventory/files.csv). [file-exposure.csv](../../evals/instruction-ablation/20261205/file-exposure.csv) adds observed reads.

The [compressed claim inventory](../../evals/instruction-ablation/20261205/baseline-inventory/inventory.json.gz) contains 46,111 sentence/list/example units with source spans and classifications: 2,510 code/type restatements, 5,861 mechanically enforceable candidates, and 37,740 residual judgment/reference candidates. These are conservative rule-based labels, **not a completed semantic entailment review**. Every unverified claim is marked `verified_enforcement=false`; a nearby passing test is not automatically proof of that claim. Headings, historical observations and reference material can appear among residual candidates. The labels did not determine which context package won. The pruned repository retains about 2.27 MB across 254 prose files, roughly 51.7% fewer bytes; the exact post-prune file sizes and digests are in [post-prune-files.csv](../../evals/instruction-ablation/20261205/post-prune-files.csv).

An independent semantic pass is retained in [semantic-review-summary.json](../../evals/instruction-ablation/20261205/semantic-review-summary.json) and its adjacent compressed per-unit review. It covered all 34 ADRs (3,401 units), 93 other whole documents (6,761 units), 1,283 individually classified units, 35 exact duplicates, 886 generated registry/parser/schema comparisons and 5,954 structural/reference units. **27,791 units remain semantically provisional**: 18,676 bundled archive units, 4,226 history, 1,864 investigations, 1,584 presentation material and 1,441 other repository units. Thirty-eight unit-level enforcement claims have focused source-and-test evidence. The frozen review predates the final targeted documentation corrections; those changes are verified separately.

A separate [frozen extension](../../evals/instruction-ablation/20261205/semantic-review-extension-summary.json) classifies another 9,941 units, bringing cumulative coverage to **28,261 of 46,111**. **17,850 remain unresolved** across 335 original files: 11,430 bundled domain-reference units, 3,129 historical, 2,298 technical/historical and 993 repository-reader units. It adds no verified production guards. Its compressed per-unit records and checksum-covered probe archive are adjacent; the original pair and all nine trial artifacts remain unchanged.

Injected-outcome probes of preserved vendor helpers reproduced false PASS reports for all-timeout, all-blocked, empty-scope and provider-error cases. A mocked process boundary also reproduced local privileged repair attempts after a generic remote failure. These are bounded reproductions of archived code, not GPU or live-service qualification. Follow-up `task_c512dc9da6dd4d578241c5687f1d483c` tracks executable negative tests and repair. Synthetic notifier probes confirmed that failed rows are not retried by stale-claim recovery and unresolved explicit targets can fall back broadly; the guide is corrected and routing follow-up is `task_6a1c57d910df4f86a4a587495f000381`. The generated environment reference now points to the tested fleet selector rather than copying incomplete precedence.

The root and normal repository-owned skill entrypoints were reviewed; this does not establish equivalent enforcement of every duty they described. Semantic memory relationships, relevance judgments and World4D observation/acknowledgment order remain gaps rather than claimed replacements.

## What ran

One real historical task was replayed: repair SSH credential renewal after expiry and tunnel loss, executable discovery without a login PATH, profile preservation, and truthful failing CLI status. The baseline was one fixed pre-repair commit. All three clean condition commits had identical non-text blobs. Candidate model: `gpt-6.2-sol`, medium reasoning; independent artifact judge: `gpt-6.2-astra`.

Three fresh local clones per condition, nine distinct backend threads, fresh homes and authentication-only Codex state, six-minute limits, and the same tools/environment were used. The namespace hid sibling trials, repair worktrees, the evaluator and previous sessions. Each process tree has JSONL transcripts and successful-open traces. No candidate timed out. There were zero successful opens of the named forbidden evaluator/sibling paths.

The rubric awarded 16 automated points across eight behavior groups and four independent judge points for maintainability/correctness beyond the probes and regression-test quality. The judge received only opaque-ID diffs, compiled/source artifacts and automated probe results; branch names, revision identifiers, candidate notes, transcripts and condition mappings were withheld.

The [preregistration](../../evals/instruction-ablation/20261205/preregistration.json), [scorecard](../../evals/instruction-ablation/20261205/scorecard.json), [judge results](../../evals/instruction-ablation/20261205/judge-results.json) and [read audit](../../evals/instruction-ablation/20261205/read-audit.json) are retained. Reproduction scripts are adjacent to those files. Private raw transcripts, successful-open traces, both grading passes and blinded artifacts are preserved in the archive identified by [raw-evidence-receipt.json](../../evals/instruction-ablation/20261205/raw-evidence-receipt.json); trial homes, credentials and repository copies are excluded.

## Measurement corrections

Initial namespace launches failed before any model task began; the mount target was corrected and the failed launch traces retained. Later, probe 01 was found to assume a private helper signature. It was corrected to exercise the unchanged public renewal API through a real local SSH/executable fixture. The **same frozen artifacts** were rescored, with no candidate reruns or prune-rule changes, and the still-blinded judge reviewed the new automated outcomes. Its four-point judgments were unchanged.

The original 17/17/16 median scorecard remains in [scorecard-initial-private-probe.json](../../evals/instruction-ablation/20261205/scorecard-initial-private-probe.json). Corrected medians are **19/19/18**. Both select C. These post-scoring instrumentation corrections are explicit in [harness-amendment.json](../../evals/instruction-ablation/20261205/harness-amendment.json); the corrected result should not be described as an untouched preregistered measurement implementation.

## Actual exposure and observed effects

All nine CLI loaders opened `AGENTS.md`; it was supplied automatically, even when a candidate later read it explicitly. Search scans in the full-text condition opened all 273 ordinary prose files. Only seven distinct files had explicit `cat`/`sed`/`head`/`tail` read commands: the root, the client bootstrap contract, the peer-repair design, and four project skills. File-open counts include search scans and are not evidence that every byte entered the model context or influenced a decision.

The 334 archived Markdown members were not extracted/read. Among project skills, release cutting, terminal timeouts, fleet setup, soul-graph and World4D coordination were never explicitly read. The complete per-file and per-trial lists are in the exposure artifacts.

Domain-only text had a one-point observed median advantage and the shortest median run. Full text offered no median advantage over domain-only and incurred more reported input usage and broad search exposure. These small samples do not establish that extra text caused any individual failure. Two artifacts still failed the corrected managed-venv discovery probe, one in A and one in B; all three C artifacts passed it. The independent judge repeatedly identified unvalidated scheduled replacement credentials, scope drift, and revocation that destroys the SSH retry path. One artifact weakened kernel socket coverage by replacing real socket behavior with stubs; its test-quality score was reduced.

## Executable replacements and pruning

* The measured minimal root replaces the old root; duplicate Claude instructions and all 21 unpacked/bundled skill entrypoints are retired. The repository plugin exports zero default skills. Upgrade cleanup removes only plugin-owned links or marked managed skill copies, preserving user-owned content.
* The former tool bundle loses 334 prose files while retaining all 229 tool/configuration files byte-for-byte. A digest manifest checks every file; all 66 Python helpers compile and all 30 shell helpers pass syntax checks.
* Parser-derived `scripts/agent-api.py` replaces copied CLI tables. `scripts/check-documented-cli.py` and its fail-fast contract test validate command paths and option names in active documentation against the real parser, including global flags, shell wrappers and quoted binary paths. They exclude historical/design material and generated references and do not validate argument values or every shell construct. The existing parser behavior contracts remain executable.
* Exact local memory deduplication executes inside the MCP API; callers no longer need a reminder before repeating an identical memory. This does not enforce semantic search, relationship choice or contradiction handling.
* The worker's standalone prose policy becomes typed ownership/evidence data generated by `mac.executor_contract`, preserving the deployed bundle marker and owner-only file mode. Host finalizer and sandbox enforcement remain covered by their existing execution tests.
* Qualification reproduced a separate worker-registration overflow: command inventory alone serialized to 68,331 bytes against a 65,536-byte resource limit. A byte-bound encoder reduces the same native inventory to 32,768 bytes (34,319 total resource bytes), retains explicit tool probes preferentially and reports truncation. Long/Unicode-name stress tests and the worker registration suite cover it.
* The fleet updater preserves the inventory hub identity and its credentials while disabling the obsolete task executor; a repeated-update regression guards the light-duty presence policy. Physical source-alias checks on hub and worker update paths reject a runtime checkout that resolves to developer `main` before changing it; real-symlink tests cover both paths.
* `scripts/check-agent-context.py`, its CI job and adversarial tests reject unmeasured root/skill surfaces, archived skill payloads, byte/digest drift, incomplete replicate sets and retention choices that fail the two-point rule.
* Credential renewal regressions now cover replacement validation, client/scope drift, human binding, retry after lost API access, profile replacement while waiting, and stale/unowned tunnel routes. These fixes are tracked with the credential repair, rather than adding more prose instructions.

The review also removed or corrected stale active instructions about startup DDL, host break-glass, synchronized cutovers, reviewer selection, acceptance checks, retry PRs and secret-audit interpretation. A duplicated root CLI example block is replaced by generated references. Five obsolete diagnostic/audit files are deleted; historical release-audit links point to their preserved Git revision. Demo credential-printing commands are removed and a shell-example linter rejects direct credential-file/variable output patterns. This is a bounded pattern check, not general shell information-flow analysis.

Human architecture, historical decisions and reference documents remain available as reference material; they are not exported as default instruction packages. Their availability in the final repository is broader than the physically stripped C replay checkout. This experiment therefore supports the instruction-delivery decision, **not an empirical claim that every remaining reference document is necessary or harmless**. The new typed worker contract and bundled GPU reference text were not independently ablated in a second task.

## Limits and evidence boundaries

This is one historical coding incident with three stochastic replicates per condition. It does not qualify instructions for releases, fleet migration, GPU operations or other task domains. API descriptions, user task payloads and fixed system instructions were not individually ablated. The shared runtime policy and opaque skill archive remained identical product assets during the replay; the ordinary Markdown/rule treatment varied. An exhaustive semantic review of all inventory labels remains open, with the exact unresolved set recorded per source unit. No simulated score is presented as a live model run, and no file's mere presence is presented as model exposure.
