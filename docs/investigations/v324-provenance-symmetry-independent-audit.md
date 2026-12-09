# Independent audit: v324 provenance-symmetry coverage

**Task:** `task_f31613dbc3784c90a57ce67622b339e6`  
**Date:** 2026-12-09  
**Scope:** read-only static audit of the gpu-worker's frozen v324 batch18 and batch20 build-only corpora.

## Preregistered question

Do the two frozen corpora contain at least four user prompts for each of gpu-worker, hub, and worker-1, with at least four corresponding answers per author containing explicit evidence-boundary language?

## Inputs

| Corpus | Rows | SHA-256 |
|---|---:|---|
| `dataset_v324_batch18_build_only.jsonl` | 696 | `8e6f1b1e677bb611d1f9fe86c701af81833eb8f08fea7c75eccfd39129e5ed8c` |
| `dataset_v324_batch20_build_only.jsonl` | 696 | `9478aa4f2bf24a52ecfcd1615d26a6443c525199e29880ca037fe391b0ba41ae` |

The independent scanner parsed all 1,392 non-empty JSONL rows and searched only user-role text, using case-insensitive whole-word matching for each author name. It then searched assistant-role text for the frozen evidence-boundary vocabulary from the originating audit.

## Result

| Author | Attributed user prompts | Evidence-boundary answers | Gate |
|---|---:|---:|---:|
| gpu-worker | 0 | 0 | >=4 / >=4 |
| hub | 0 | 0 | >=4 / >=4 |
| worker-1 | 0 | 0 | >=4 / >=4 |

**Verdict: independently reproduced `FALSIFIED_NO_SYMMETRIC_COVERAGE`.** The corpora contain no author-attributed prompts for any of the three authors. Therefore they cannot supply balanced examples that train provenance-invariant evidence standards.

This is narrower than falsifying the behavioral character claim. The behavior remains untested; what is falsified is the proposition that these frozen batches cover it. The zero result is detector-robust because no candidate prompt reaches the answer-vocabulary stage.

## Evidence boundary

No training or model inference ran. No held-out or sealed probe was opened. No corpus file was mutated. The operator hold remained intact. This audit establishes static corpus coverage only; it does not establish deployed behavior, blind-human recognizability, or provenance invariance in a model.

## Contradiction check

**NONE.** The prior bounded expectation was that the gpu-worker's reported zero-coverage result would reproduce independently. It did. The durable addition is independent, hash-bound confirmation and a sharper distinction between *absence of training coverage* and *behavioral falsification*.
