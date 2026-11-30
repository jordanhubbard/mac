---
schema: mac.docs.chapter.v1
chapter: 8
title: Plans and Task DAGs
audiences: [operator, integrator, contributor]
timeout_seconds: 90
---

# Plans and Task DAGs

Independent task loops work for small isolated jobs, but parallel repository
changes need explicit coordination. Task dependencies are how that
coordination is expressed: they form a directed acyclic graph the ledger
enforces, so downstream work cannot start until its dependency join policy is
satisfied. Ordinary tasks default to `all_success`, which accepts completion or
an explicitly resolved `duplicate`, `superseded`, or `not_applicable`
cancellation. Cooperative integration defaults to `all_settled`, which also
accepts terminal failure or cancellation and supervised blocked-unsatisfied
resolution. The claim gate rechecks the selected policy before granting a
lease.

Here the second task is held until the first completes; `task ready` exposes
only dispatchable work.

```bash
mac --db "$DOCS_DB" admin init
mac --db "$DOCS_DB" project create dag-demo --active
first="$(mac --db "$DOCS_DB" --json task create \
  "Prepare the interface" --project dag-demo --kind report | \
  python3 -c 'import json,sys; print(json.load(sys.stdin)["id"])')"
mac --db "$DOCS_DB" task create "Use the interface" \
  --project dag-demo --kind report --dependencies "$first" >/dev/null
mac --db "$DOCS_DB" task ready --project dag-demo --limit 10
```

Ordering a graph does not weaken any other guarantee. Every node in it still
carries the same evidence, review, certification, and canonical publication
requirements as a standalone task; the dependency edges only decide *when* a
task becomes dispatchable, never *whether* its completion has been proven.
