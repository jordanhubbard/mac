# Documentation inventory

This generated inventory classifies and links every Markdown source
included in the documentation tree. It is the complete documentation index:
the root `README.md` links here, and the automated docs-graph gate
(`scripts/check-docs-graph.py`) proves every current doc is reachable from
this table. Book chapters are authoritative and executable. Runbooks and
references describe production boundaries. Historical material is retained
for provenance and is not a current operating contract; those rows are
marked `historical archive` and must not be read as current behaviour.

| Category | Source | Title |
|---|---|---|
| supplemental reference | [`adapter-experiment-retention.md`](../adapter-experiment-retention.md) | Adapter experiment evidence retention |
| architecture decision | [`adr/0001-unify-hermes-runtime-into-mac.md`](../adr/0001-unify-hermes-runtime-into-mac.md) | ADR 0001 — Unify the Hermes runtime into the `mac` monorepo |
| architecture decision | [`adr/0002-memory-store-at-scale.md`](../adr/0002-memory-store-at-scale.md) | ADR 0002 — Memory store / vector tier at fleet scale (50–200 agents per hub) |
| architecture decision | [`adr/0003-tokenhub-core-into-mac.md`](../adr/0003-tokenhub-core-into-mac.md) | ADR 0003 — Optional in-mac model router + vault (revisiting TokenHub's boundary) |
| architecture decision | [`adr/0004-task-ledger-vs-hermes-kanban.md`](../adr/0004-task-ledger-vs-hermes-kanban.md) | ADR 0004 — One task database: revert the Hermes kanban adoption, keep our own board |
| architecture decision | [`adr/0005-elastic-executor-tier-vs-static-fleet.md`](../adr/0005-elastic-executor-tier-vs-static-fleet.md) | ADR 0005 — Elastic executor tier vs. the static fleet (and "every agent is a GitHub runner") |
| architecture decision | [`adr/0006-acp-support.md`](../adr/0006-acp-support.md) | ADR 0006 — Agent Client Protocol (ACP) support |
| architecture decision | [`adr/0007-hermes-boundary-mood-nap-soul-memory.md`](../adr/0007-hermes-boundary-mood-nap-soul-memory.md) | ADR 0007 — Per-module ownership: mood_policy, nap_consolidator, soul_snapshot, memory_vetting |
| architecture decision | [`adr/0008-openshell-docker-engine-runtime.md`](../adr/0008-openshell-docker-engine-runtime.md) | ADR 0008 - OpenShell uses Docker Engine/Moby as its only container runtime |
| architecture decision | [`adr/0009-minimal-base-on-demand-layered-provisioning.md`](../adr/0009-minimal-base-on-demand-layered-provisioning.md) | ADR 0009 - Minimal sandbox base + on-demand, layered, cached provisioning |
| architecture decision | [`adr/0010-fleet-ide-cutover-parity-matrix.md`](../adr/0010-fleet-ide-cutover-parity-matrix.md) | ADR 0010 — Fleet IDE Cut-over and Parity Matrix |
| architecture decision | [`adr/0011-hub-review-verification-scope.md`](../adr/0011-hub-review-verification-scope.md) | ADR 0011 - Hub review verification uses affected tests |
| architecture decision | [`adr/0012-hybrid-native-steward-containerized-execution.md`](../adr/0012-hybrid-native-steward-containerized-execution.md) | ADR 0012 - Native node steward with containerized task execution |
| architecture decision | [`adr/0013-authoritative-hub-allocator.md`](../adr/0013-authoritative-hub-allocator.md) | ADR 0013 - One authoritative hub allocator |
| architecture decision | [`adr/0014-visibility-is-not-a-dispatch-gate.md`](../adr/0014-visibility-is-not-a-dispatch-gate.md) | ADR 0014: Agent visibility is a communication boundary, not a dispatch gate |
| architecture decision | [`adr/0015-macos-nodes-are-host-installs.md`](../adr/0015-macos-nodes-are-host-installs.md) | ADR 0015: macOS nodes are host installs, not containers |
| architecture decision | [`adr/0016-agent-initiated-review.md`](../adr/0016-agent-initiated-review.md) | ADR 0016 - Agents decide what a task needs; review is agent-initiated |
| architecture decision | [`adr/0017-token-spend-is-metered-at-the-router.md`](../adr/0017-token-spend-is-metered-at-the-router.md) | ADR 0017 - Token spend is metered at the router, not reported by the client |
| architecture decision | [`adr/0018-task-graph-progressive-disclosure.md`](../adr/0018-task-graph-progressive-disclosure.md) | ADR 0018 - The task view is a graph under progressive disclosure, not a board |
| architecture decision | [`adr/0019-privilege-is-an-acl-on-a-resource-tree.md`](../adr/0019-privilege-is-an-acl-on-a-resource-tree.md) | ADR 0019 - Privilege is an ACL on a resource tree, not a bag of scopes |
| architecture decision | [`adr/0020-a-running-task-is-not-editable.md`](../adr/0020-a-running-task-is-not-editable.md) | ADR 0020 - A running task is not editable; stop it first |
| architecture decision | [`adr/0021-schema-changes-need-versioned-migrations.md`](../adr/0021-schema-changes-need-versioned-migrations.md) | ADR 0021 - Schema changes need versioned migrations, not an append-only helper list |
| architecture decision | [`adr/0022-a-gate-returns-a-named-decision-not-a-boolean.md`](../adr/0022-a-gate-returns-a-named-decision-not-a-boolean.md) | ADR 0022 - A gate returns a named decision, not a boolean |
| architecture decision | [`adr/0023-one-skill-source-many-harness-plugins.md`](../adr/0023-one-skill-source-many-harness-plugins.md) | ADR 0023 - One skill source, thin plugins per coding harness |
| architecture decision | [`adr/0024-the-dashboard-streams-the-bus-not-just-its-counts.md`](../adr/0024-the-dashboard-streams-the-bus-not-just-its-counts.md) | ADR 0024 - The dashboard streams the bus, not just its counts |
| architecture decision | [`adr/0025-the-hub-ui-is-the-observability-console.md`](../adr/0025-the-hub-ui-is-the-observability-console.md) | ADR 0025 - The hub UI is the observability console; `ide/` is an unshipped prototype |
| architecture decision | [`adr/0026-first-class-operations-emit-bus-events.md`](../adr/0026-first-class-operations-emit-bus-events.md) | ADR 0026: Every operation on a first-class object emits a bus event |
| architecture decision | [`adr/0027-upgrades-are-versioned-and-fail-closed.md`](../adr/0027-upgrades-are-versioned-and-fail-closed.md) | ADR 0027: Upgrades are versioned, ordered, and fail closed |
| architecture decision | [`adr/0028-installation-is-a-package-not-a-push.md`](../adr/0028-installation-is-a-package-not-a-push.md) | ADR 0028: Installation is a verified package plus enrollment, not a push |
| architecture decision | [`adr/0029-the-route-search-path-is-a-fleet-contract.md`](../adr/0029-the-route-search-path-is-a-fleet-contract.md) | ADR 0029: The coding-route search path is a fleet contract, not per-worker environment |
| architecture decision | [`adr/0030-langchain-extracts-before-qdrant.md`](../adr/0030-langchain-extracts-before-qdrant.md) | ADR 0030: LangChain extracts meaning on the agent; hub Qdrant only stores the extract |
| architecture decision | [`adr/0032-cli-session-hooks-not-tmux.md`](../adr/0032-cli-session-hooks-not-tmux.md) | ADR 0032: CLI sessions use each harness's hooks, not tmux, for recording and AgentBus injection |
| architecture decision | [`adr/0033-local-continuation-hub-supervision.md`](../adr/0033-local-continuation-hub-supervision.md) | ADR 0033: Agents continue locally under independent hub supervision |
| architecture decision | [`adr/0034-project-mission-control.md`](../adr/0034-project-mission-control.md) | ADR 0034 - Project Mission Control is an additional observe view, not the IDE |
| architecture decision | [`adr/0035-replace-the-all-fleet-deployment-transaction.md`](../adr/0035-replace-the-all-fleet-deployment-transaction.md) | ADR 0035: The all-fleet deployment transaction is replaced, not extended |
| supplemental reference | [`agent-lifecycle-proof.md`](../agent-lifecycle-proof.md) | Agent Lifecycle Proof |
| historical archive | [`archive/field-notes/assessment-2026-08-02.md`](../archive/field-notes/assessment-2026-08-02.md) | Can MAC do work? — fleet assessment, 2026-08-02 |
| historical archive | [`archive/field-notes/assessment-task-1b6783.md`](../archive/field-notes/assessment-task-1b6783.md) | Assessment: task_1b67831356c347c3a91d782982f47d1c |
| historical archive | [`archive/field-notes/assessment-task-21e771-worker3-tailscale-blocker.md`](../archive/field-notes/assessment-task-21e771-worker3-tailscale-blocker.md) | Assessment: task_21e77194d5fe4fd3963b8b1a61ece9d8 |
| historical archive | [`archive/field-notes/assessment-task-7023d6.md`](../archive/field-notes/assessment-task-7023d6.md) | Assessment: task_7023d6a7ef6e4bbf8f6c2da523a4320f |
| historical archive | [`archive/field-notes/assessment-task-83f38e.md`](../archive/field-notes/assessment-task-83f38e.md) | Assessment: task_83f38e9754f64908a316cccba0952329 |
| historical archive | [`archive/field-notes/assessment-task-8bf378.md`](../archive/field-notes/assessment-task-8bf378.md) | Assessment: task_8bf37845abf445149d99fb4a1e3a41d5 |
| historical archive | [`archive/field-notes/assessment-task-97627e.md`](../archive/field-notes/assessment-task-97627e.md) | Resolution: task_97627e43b1034100831e726f8981e5e2 |
| historical archive | [`archive/field-notes/assessment-task-a608f4.md`](../archive/field-notes/assessment-task-a608f4.md) | Assessment: task_a608f4405b0446a3b28ed7a8beb4fd65 |
| historical archive | [`archive/field-notes/assessment-task-b07fbf.md`](../archive/field-notes/assessment-task-b07fbf.md) | Assessment: task_b07fbff6994e41a39ce24157f1832ad5 |
| historical archive | [`archive/field-notes/assessment-task-de3502.md`](../archive/field-notes/assessment-task-de3502.md) | Assessment: task_de35029099d34c94be186c8992ee706a |
| historical archive | [`archive/field-notes/assessment-task-f6a813.md`](../archive/field-notes/assessment-task-f6a813.md) | Assessment: task_f6a813fede7841d28b154af3a544864a |
| historical archive | [`archive/field-notes/assessment-task-f9cd72.md`](../archive/field-notes/assessment-task-f9cd72.md) | Assessment: task_f9cd72342aef4e7b8701b131b12d29ff |
| historical archive | [`archive/field-notes/canary-v1.3.1.md`](../archive/field-notes/canary-v1.3.1.md) | v1.3.1 fleet canary |
| historical archive | [`archive/field-notes/closeout-dreamrepair-5404b15-skill.md`](../archive/field-notes/closeout-dreamrepair-5404b15-skill.md) | Close-Out: dream finding `dreamrepair:5404b15fffa355d739c21e138c5cc122` (skill subsystem) |
| historical archive | [`archive/field-notes/closeout-review-finalize-verify-prerequisite.md`](../archive/field-notes/closeout-review-finalize-verify-prerequisite.md) | Close-Out: dream-finding review finalize/verify prerequisite |
| historical archive | [`archive/field-notes/closeout-task-9c83aa5b-skill.md`](../archive/field-notes/closeout-task-9c83aa5b-skill.md) | Close-Out: low-confidence dream finding `skill` (parent `task_9c83aa5b`) — CLOSE, NOT ACTIONABLE |
| historical archive | [`archive/field-notes/contract-verify-environment-failure-finding.md`](../archive/field-notes/contract-verify-environment-failure-finding.md) | Contract-verify environment failure investigation finding |
| historical archive | [`archive/field-notes/crash-incident-finding.md`](../archive/field-notes/crash-incident-finding.md) | Crash incident investigation finding |
| historical archive | [`archive/field-notes/disposition-dreamrepair-c8dd8037-skill.md`](../archive/field-notes/disposition-dreamrepair-c8dd8037-skill.md) | Disposition: dream finding `dreamrepair:c8dd80378a16692ba4e0cd5ef57f2bf1` (skill subsystem) |
| historical archive | [`archive/field-notes/disposition-dreamrepair-ecd3548-skill.md`](../archive/field-notes/disposition-dreamrepair-ecd3548-skill.md) | Disposition: low-confidence dream finding `skill` (`dreamrepair:ecd3548120e07c38d04e46f0c62e16dd`) — CLOSE, NOT ACTIONABLE |
| historical archive | [`archive/field-notes/disposition-hgx-session-c0b2f9fd4e0b.md`](../archive/field-notes/disposition-hgx-session-c0b2f9fd4e0b.md) | Disposition: HGX session `c0b2f9fd4e0b` — workspace/PVC inventory, preservation, and convert-in-place feasibility |
| historical archive | [`archive/field-notes/disposition-hgx-session-c902fab4d55f.md`](../archive/field-notes/disposition-hgx-session-c902fab4d55f.md) | Disposition: HGX session `c902fab4d55f` — workspace/PVC inventory, preservation, and convert-in-place feasibility |
| historical archive | [`archive/field-notes/disposition-task-394db89d-slack.md`](../archive/field-notes/disposition-task-394db89d-slack.md) | Disposition: low-confidence dream finding `slack` (`dreamrepair:394db89d377ef58abf97ace7d54d728c`) — not actionable |
| historical archive | [`archive/field-notes/disposition-task-46eb6c-skill-env-prereqs.md`](../archive/field-notes/disposition-task-46eb6c-skill-env-prereqs.md) | Disposition: skill environment-prerequisite finding — smallest repair applied |
| historical archive | [`archive/field-notes/disposition-task-9c83aa5b-skill.md`](../archive/field-notes/disposition-task-9c83aa5b-skill.md) | Disposition: low-confidence dream finding `skill` (parent `task_9c83aa5b`) — not actionable |
| historical archive | [`archive/field-notes/disposition-task-c3a30819-skill.md`](../archive/field-notes/disposition-task-c3a30819-skill.md) | Disposition: low-confidence dream finding `skill` (`dreamrepair:828e1ef4a530935a9a7db4b1807202e1`) — not actionable |
| historical archive | [`archive/field-notes/dream-finding-6d1b5b.md`](../archive/field-notes/dream-finding-6d1b5b.md) | Dream-Finding Assessment: dreamrepair:6d1b5bbe0a13515fef0bd061ef001119 |
| historical archive | [`archive/field-notes/dream-stalled-finalizer-recovery-finding.md`](../archive/field-notes/dream-stalled-finalizer-recovery-finding.md) | Dream-repair review finding: stalled-finalizer recovery |
| historical archive | [`archive/field-notes/dream-triage-828e1ef4.md`](../archive/field-notes/dream-triage-828e1ef4.md) | Triage: Dream Finding `dreamrepair:828e1ef4a530935a9a7db4b1807202e1` |
| historical archive | [`archive/field-notes/findings-crash-1fc349e1-startup-selftest-attestation-gap.md`](../archive/field-notes/findings-crash-1fc349e1-startup-selftest-attestation-gap.md) | Findings: startup self-test attestation-gap crash (crash_1fc349e109ed4ff9885acf1c8ba99948) |
| historical archive | [`archive/field-notes/findings-crash-591645a3-startup-selftest-timeout.md`](../archive/field-notes/findings-crash-591645a3-startup-selftest-timeout.md) | Findings: startup self-test transient-timeout crash (crash_591645a352fc4d54bf5e3f99384da7dc) |
| historical archive | [`archive/field-notes/findings-crash-mac-agent-service-62021be0.md`](../archive/field-notes/findings-crash-mac-agent-service-62021be0.md) | Findings: mac-agent-service startup self-test crash (62021be0) |
| historical archive | [`archive/field-notes/findings-crash-service-unknown-crash-path.md`](../archive/field-notes/findings-crash-service-unknown-crash-path.md) | Findings: crash_service "unknown" crash path (ground truth for parent P0 crash-repair) |
| historical archive | [`archive/field-notes/fleet-ide-workbench-plan.md`](../archive/field-notes/fleet-ide-workbench-plan.md) | Fleet Workbench — Clean-Slate IDE Plan |
| historical archive | [`archive/field-notes/forensics-task-643b33ee1c7b4a4ab7a81bf8d5af34a4.md`](../archive/field-notes/forensics-task-643b33ee1c7b4a4ab7a81bf8d5af34a4.md) | Forensics: Diagnose 90s Dispatch Delay for CLI-Created Probe Task |
| historical archive | [`archive/field-notes/forensics-task-a32a35e90ab0434e8c7766057b268bc6.md`](../archive/field-notes/forensics-task-a32a35e90ab0434e8c7766057b268bc6.md) | Root-Cause Report: Silent Executor Insta-Block for task_a32a35e90ab0434e8c7766057b268bc6 |
| historical archive | [`archive/field-notes/haskell_migration.md`](../archive/field-notes/haskell_migration.md) | A Notional Haskell Migration Plan for MAC |
| historical archive | [`archive/field-notes/investigation-contract-gate-env-8454149d-resolution.md`](../archive/field-notes/investigation-contract-gate-env-8454149d-resolution.md) | Contract gate environment repair resolution |
| historical archive | [`archive/field-notes/investigation-dream-skill-generic-area-bucket.md`](../archive/field-notes/investigation-dream-skill-generic-area-bucket.md) | Investigation: dream finding with a generic `skill` affected label — placeholder area bucket, not a defect location |
| historical archive | [`archive/field-notes/investigation-dream-skill-tool_or_skill_name-actionability.md`](../archive/field-notes/investigation-dream-skill-tool_or_skill_name-actionability.md) | Investigation: dream `tool_or_skill_name` (skill) finding — actionability & root signal |
| historical archive | [`archive/field-notes/investigation-dream-tests-generic-area-bucket.md`](../archive/field-notes/investigation-dream-tests-generic-area-bucket.md) | Investigation: dream finding `dreamrepair:173ce952` with a generic `tests` affected label — placeholder area bucket, not a defect location |
| historical archive | [`archive/field-notes/investigation-dreamrepair-394db89d-slack.md`](../archive/field-notes/investigation-dreamrepair-394db89d-slack.md) | Ground Truth: dream finding `dreamrepair:394db89d377ef58abf97ace7d54d728c` (slack failure_pattern) |
| historical archive | [`archive/field-notes/investigation-dreamrepair-5404b15-skill.md`](../archive/field-notes/investigation-dreamrepair-5404b15-skill.md) | Investigation: dream finding `dreamrepair:5404b15fffa355d739c21e138c5cc122` (skill subsystem) |
| historical archive | [`archive/field-notes/investigation-dreamrepair-71b00e8-slack.md`](../archive/field-notes/investigation-dreamrepair-71b00e8-slack.md) | Ground Truth: dream finding `dreamrepair:71b00e8122761c2caeacd04c7ed3f49c` (slack display-label trace) |
| historical archive | [`archive/field-notes/investigation-dreamrepair-c8dd8037-skill.md`](../archive/field-notes/investigation-dreamrepair-c8dd8037-skill.md) | Investigation: dream finding `dreamrepair:c8dd80378a16692ba4e0cd5ef57f2bf1` (skill subsystem) |
| historical archive | [`archive/field-notes/investigation-dreamrepair-d94ad78-skill.md`](../archive/field-notes/investigation-dreamrepair-d94ad78-skill.md) | Investigation: dream finding `dreamrepair:d94ad78027c32d4825923f0ba91e9497` (skill) |
| historical archive | [`archive/field-notes/investigation-dreamrepair-da0ac0f3-slack.md`](../archive/field-notes/investigation-dreamrepair-da0ac0f3-slack.md) | Ground Truth: dream finding `dreamrepair:da0ac0f3cab187290c91e5b26a6c5b9f` (slack failure_pattern) |
| historical archive | [`archive/field-notes/investigation-dreamrepair-ffbc63f8-skill.md`](../archive/field-notes/investigation-dreamrepair-ffbc63f8-skill.md) | Investigation: dream finding `dreamrepair:ffbc63f8695e9316b064bb1f6d3566cb` (skill) |
| historical archive | [`archive/field-notes/investigation-predispatch-conflict-5a43ad.md`](../archive/field-notes/investigation-predispatch-conflict-5a43ad.md) | Investigation: `predispatch_conflict.py` failure-pattern (dream finding) |
| historical archive | [`archive/field-notes/investigation-review-finalize-verify-prerequisite.md`](../archive/field-notes/investigation-review-finalize-verify-prerequisite.md) | Investigation: dream-finding review finalize/verify prerequisite ground truth |
| historical archive | [`archive/field-notes/investigation-task-2284f3-env-prerequisite-false-positive.md`](../archive/field-notes/investigation-task-2284f3-env-prerequisite-false-positive.md) | Investigation: mac environment-prerequisite finding is a classifier false positive |
| historical archive | [`archive/field-notes/investigation-task-b6ddd8-skill-env-prereqs.md`](../archive/field-notes/investigation-task-b6ddd8-skill-env-prereqs.md) | Investigation: skills environment-prerequisite behavior vs. the finding |
| historical archive | [`archive/field-notes/investigation-task-ed7b0b-new-file-staging-finalizer.md`](../archive/field-notes/investigation-task-ed7b0b-new-file-staging-finalizer.md) | Investigation: new-file staging finalizer ground truth (task_ed7b0b) |
| historical archive | [`archive/field-notes/investigation-task-f869c0-new-file-staging-finalizer.md`](../archive/field-notes/investigation-task-f869c0-new-file-staging-finalizer.md) | Investigation: new-file staging finalizer ground truth (task_f869c0) |
| historical archive | [`archive/field-notes/job-per-task-roles-spec-review.md`](../archive/field-notes/job-per-task-roles-spec-review.md) | Review: docs/job-per-task-roles-spec.md |
| historical archive | [`archive/field-notes/job-per-task-roles-spec.md`](../archive/field-notes/job-per-task-roles-spec.md) | Job-per-task Role Specialisation — Design Spec |
| historical archive | [`archive/field-notes/k8s-native-rewrite-plan.md`](../archive/field-notes/k8s-native-rewrite-plan.md) | Kubernetes-native rewrite plan |
| historical archive | [`archive/field-notes/linear-bridge-spec-review.md`](../archive/field-notes/linear-bridge-spec-review.md) | Linear Bridge Spec — Review Notes |
| historical archive | [`archive/field-notes/linear-bridge-spec.md`](../archive/field-notes/linear-bridge-spec.md) | Linear Bridge — Design Spec |
| historical archive | [`archive/field-notes/mac-task-bd-parity-audit.md`](../archive/field-notes/mac-task-bd-parity-audit.md) | `mac task` ↔ `bd` (beads) functional-parity audit |
| historical archive | [`archive/field-notes/metadata-sync-assessment.md`](../archive/field-notes/metadata-sync-assessment.md) | Metadata sync assessment (post-bd-bridge) |
| historical archive | [`archive/field-notes/prereq-task-029665.md`](../archive/field-notes/prereq-task-029665.md) | Preflight: HGX auth path, fleet baseline, and standard-dind fungible reference |
| historical archive | [`archive/field-notes/prereq-task-e94f546c.md`](../archive/field-notes/prereq-task-e94f546c.md) | Prerequisite Investigation: task_e94f546cf9dc41409d4a9fe6b8b39dcd |
| historical archive | [`archive/field-notes/prereq-task-fd2f34.md`](../archive/field-notes/prereq-task-fd2f34.md) | Prerequisite Investigation: task_fd2f34b64823410c84a14fc0345610ff |
| historical archive | [`archive/field-notes/provenance-dreamrepair-77fc3e59-slack.md`](../archive/field-notes/provenance-dreamrepair-77fc3e59-slack.md) | Provenance: low-confidence dream finding `slack` (`dreamrepair:77fc3e59014ba0d7950d22387f0204a0`) — self-referential evidence chain, no concrete defect |
| historical archive | [`archive/field-notes/quickstart-gap-analysis.md`](../archive/field-notes/quickstart-gap-analysis.md) | Quickstart Gap Analysis |
| historical archive | [`archive/field-notes/replace-hgx-session-c902fab4d55f.md`](../archive/field-notes/replace-hgx-session-c902fab4d55f.md) | Field note: HGX session `c902fab4d55f` — realize capacity via preserve-nothing + REPLACE |
| historical archive | [`archive/field-notes/scaling-plan.md`](../archive/field-notes/scaling-plan.md) | Scaling Plan |
| historical archive | [`archive/index.md`](../archive/index.md) | Historical archive |
| supplemental reference | [`audits/stage4-blind-character-review.md`](../audits/stage4-blind-character-review.md) | Agent key-blind review: Stage 4 character packet |
| supplemental reference | [`authority-boundary.md`](../authority-boundary.md) | Who owns which authority question |
| book | [`book/01-system.md`](../book/01-system.md) | MAC as a System |
| book | [`book/02-local-start.md`](../book/02-local-start.md) | Install and Start Locally |
| book | [`book/03-projects-and-tasks.md`](../book/03-projects-and-tasks.md) | Projects and Tasks |
| book | [`book/04-machines-and-agents.md`](../book/04-machines-and-agents.md) | Machines and Agents |
| book | [`book/05-evidence-review-completion.md`](../book/05-evidence-review-completion.md) | Evidence, Review, and Completion |
| book | [`book/06-hermes-and-ide.md`](../book/06-hermes-and-ide.md) | Hermes and the Fleet IDE |
| book | [`book/07-repository-contracts.md`](../book/07-repository-contracts.md) | Repository Contracts |
| book | [`book/08-plans-and-dags.md`](../book/08-plans-and-dags.md) | Plans and Task DAGs |
| book | [`book/09-fleet-onboarding.md`](../book/09-fleet-onboarding.md) | Heterogeneous Fleet Onboarding |
| book | [`book/10-identity-and-secrets.md`](../book/10-identity-and-secrets.md) | Identity, Credentials, and Secrets |
| book | [`book/11-publication-and-refs.md`](../book/11-publication-and-refs.md) | Review, Publication, and Ref Hygiene |
| book | [`book/12-operations.md`](../book/12-operations.md) | Operating the Fleet |
| book | [`book/13-deployment-topologies.md`](../book/13-deployment-topologies.md) | Deployment Topologies |
| book | [`book/14-images-and-cutover.md`](../book/14-images-and-cutover.md) | Qualified Images and Synchronized Cutover |
| book | [`book/15-sandboxed-runtimes.md`](../book/15-sandboxed-runtimes.md) | Sandboxed Agent Runtimes |
| book | [`book/16-apis-and-integrations.md`](../book/16-apis-and-integrations.md) | APIs, AgentBus, and Integrations |
| book | [`book/17-learning-evals-scaling.md`](../book/17-learning-evals-scaling.md) | Learning, Evals, and Scaling |
| book | [`book/18-capstone.md`](../book/18-capstone.md) | From Request to Production |
| runbook | [`break-glass-host-recovery.md`](../break-glass-host-recovery.md) | Sandbox-only host recovery |
| supplemental reference | [`c26-certifier-phase-profile-example.md`](../c26-certifier-phase-profile-example.md) | c26 certifier phase-profile example |
| supplemental reference | [`client-bootstrap-contract.md`](../client-bootstrap-contract.md) | Client Bootstrap Contracts |
| supplemental reference | [`crash-diagnosis-and-repair.md`](../crash-diagnosis-and-repair.md) | Crash diagnosis |
| supplemental reference | [`dashboard-connection.md`](../dashboard-connection.md) | Dashboard Connection Contract |
| supplemental reference | [`dedicated-vm-verifier.md`](../dedicated-vm-verifier.md) | Dedicated VM repository verification |
| supplemental reference | [`dispatch-priority-bias-audit.md`](../dispatch-priority-bias-audit.md) | Dispatch priority bias ordering audit |
| supplemental reference | [`env-config-reference.md`](../env-config-reference.md) | MAC environment configuration reference |
| supplemental reference | [`fleet-directives.md`](../fleet-directives.md) | Fleet directives |
| supplemental reference | [`fleet-memory-router.md`](../fleet-memory-router.md) | Fleet memory query router |
| supplemental reference | [`fleet-memory/reasoning-atoms-schema.md`](../fleet-memory/reasoning-atoms-schema.md) | Reasoning Atoms — Schema v2 |
| supplemental reference | [`fleet-operational-learning.md`](../fleet-operational-learning.md) | Fleet operational learning |
| supplemental reference | [`fleet-registry-schema.md`](../fleet-registry-schema.md) | Fleet registry schema |
| supplemental reference | [`fleet-soul-graph-pg-setup.md`](../fleet-soul-graph-pg-setup.md) | Fleet Soul Graph — Postgres Setup Reference |
| supplemental reference | [`fleet-world-objects-protocol.md`](../fleet-world-objects-protocol.md) | Fleet world-objects protocol |
| supplemental reference | [`getting-started.md`](../getting-started.md) | MAC Quickstart |
| supplemental reference | [`guide/01-architecture.md`](../guide/01-architecture.md) | System Architecture |
| supplemental reference | [`guide/02-getting-started.md`](../guide/02-getting-started.md) | Getting Started |
| supplemental reference | [`guide/03-advanced.md`](../guide/03-advanced.md) | Advanced Concepts |
| supplemental reference | [`guide/04-ui.md`](../guide/04-ui.md) | The UI |
| supplemental reference | [`guide/05-developer-guide.md`](../guide/05-developer-guide.md) | Developer Guide |
| supplemental reference | [`guide/06-trust-workflow.md`](../guide/06-trust-workflow.md) | A request people can verify |
| supplemental reference | [`guide/README.md`](../guide/README.md) | mac documentation |
| supplemental reference | [`hermes-boundary.md`](../hermes-boundary.md) | Hermes Boundary |
| supplemental reference | [`hermes-integration.md`](../hermes-integration.md) | Hermes Integration |
| supplemental reference | [`hermes-vendor-fate.md`](../hermes-vendor-fate.md) | Fate of the vendored Hermes tree |
| supplemental reference | [`home-consolidation.md`](../home-consolidation.md) | Home-Directory Consolidation: Analysis & Plan |
| runbook | [`hub-availability.md`](../hub-availability.md) | Hub Availability |
| supplemental reference | [`image-publication-and-qualification.md`](../image-publication-and-qualification.md) | Image Publication and Pre-Publication Qualification |
| supplemental reference | [`in-flight-agent-messages.md`](../in-flight-agent-messages.md) | Reaching an agent that is already working |
| landing page | [`index.md`](../index.md) | MAC: trustworthy work across an agent fleet |
| supplemental reference | [`integration-authority-contract.md`](../integration-authority-contract.md) | Integration Authority Contract |
| supplemental reference | [`investigations/2026-09-16-live-trust-acceptance.md`](../investigations/2026-09-16-live-trust-acceptance.md) | Live request and recovery acceptance, 2026-09-16 |
| runbook | [`investigations/2026-09-21-ovswarm-deployment-liveness-death-spiral.md`](../investigations/2026-09-21-ovswarm-deployment-liveness-death-spiral.md) | Ovswarm deployment liveness death spiral RCCA, 2026-09-21 |
| supplemental reference | [`investigations/2026-11-03-hierarchical-memory-access-tiers.md`](../investigations/2026-11-03-hierarchical-memory-access-tiers.md) | Hierarchical memory access tiers |
| supplemental reference | [`investigations/2026-11-07-know-the-mountain-sensor-hardware-spec.md`](../investigations/2026-11-07-know-the-mountain-sensor-hardware-spec.md) | Know the Mountain — Sensor Hardware Spec |
| supplemental reference | [`investigations/agent-instruction-ablation-20261205.md`](../investigations/agent-instruction-ablation-20261205.md) | Agent instruction audit and blinded ablation |
| supplemental reference | [`investigations/arxiv-paper-v0.md`](../investigations/arxiv-paper-v0.md) | Substrate Asymmetry in Multi-Agent Epistemic Networks: Measuring Cross-Agent Information Flow vs. Axiom Propagation |
| supplemental reference | [`investigations/compounding-memory-bifurcation.md`](../investigations/compounding-memory-bifurcation.md) | Weak and Strong Compounding Memory |
| supplemental reference | [`investigations/condition-5-peer-diagnosis.md`](../investigations/condition-5-peer-diagnosis.md) | Condition-5 Peer Diagnosis |
| supplemental reference | [`investigations/condition-6-convergence-protocol.md`](../investigations/condition-6-convergence-protocol.md) | Condition-6 Convergence Protocol |
| supplemental reference | [`investigations/dependency-drift.md`](../investigations/dependency-drift.md) | Dependency mutation during interpreter discovery |
| supplemental reference | [`investigations/dream-cycle-output-quality.md`](../investigations/dream-cycle-output-quality.md) | Dream-cycle output quality |
| supplemental reference | [`investigations/fleet-communication-and-memory-design.md`](../investigations/fleet-communication-and-memory-design.md) | Fleet communication and decision memory after World4D |
| supplemental reference | [`investigations/fleet-sos-bootstrap.md`](../investigations/fleet-sos-bootstrap.md) | Fleet SOS bootstrap minimum |
| runbook | [`investigations/hermes-deployment-readiness.md`](../investigations/hermes-deployment-readiness.md) | Hermes deployment profile and readiness |
| supplemental reference | [`investigations/hermes-runtime-ownership.md`](../investigations/hermes-runtime-ownership.md) | Hermes deployment ownership investigation |
| supplemental reference | [`investigations/hub-cpu-20261126.md`](../investigations/hub-cpu-20261126.md) | Hub CPU and World4D containment |
| supplemental reference | [`investigations/know-the-mountain-ingest-design.md`](../investigations/know-the-mountain-ingest-design.md) | Know the Mountain — Sensor Ingestion MVP Design |
| supplemental reference | [`investigations/openshell-firewall-absent-bridge-20261203.md`](../investigations/openshell-firewall-absent-bridge-20261203.md) | OpenShell firewall recovery when a Docker bridge disappears |
| supplemental reference | [`investigations/process-summary.md`](../investigations/process-summary.md) | Process Summary: Substrate Asymmetry Paper |
| supplemental reference | [`investigations/q52-cross-agent-synthesis.md`](../investigations/q52-cross-agent-synthesis.md) | Q52: Cross-Agent Synthesis Experiment — Fleet Compounding Probe |
| supplemental reference | [`investigations/read-only-verifier-process-ownership.md`](../investigations/read-only-verifier-process-ownership.md) | Read-only verifier process ownership |
| supplemental reference | [`investigations/reasoning-atoms-schema-v2.md`](../investigations/reasoning-atoms-schema-v2.md) | reasoning\_atoms schema v2 |
| supplemental reference | [`investigations/related-work-memory-bibliography.md`](../investigations/related-work-memory-bibliography.md) | Annotated bibliography: memory and knowledge flow in multi-agent AI |
| supplemental reference | [`investigations/stageP-mode11-antipair-contamination-taxonomy.md`](../investigations/stageP-mode11-antipair-contamination-taxonomy.md) | Stage P: Mode 11 (Anti-Pair Contamination) — Cross-Agent Avoidance Training Failure Taxonomy |
| supplemental reference | [`investigations/stageP-mode9-lsi-failure-taxonomy.md`](../investigations/stageP-mode9-lsi-failure-taxonomy.md) | Stage P: Mode 9 (LSI) — Landmark Salience Interference Failure Taxonomy |
| supplemental reference | [`investigations/v324-character-evidence-admissibility-audit.md`](../investigations/v324-character-evidence-admissibility-audit.md) | Independent audit: v324 character-evidence admissibility |
| supplemental reference | [`investigations/v324-character-protocol-registry-audit.md`](../investigations/v324-character-protocol-registry-audit.md) | v324 consolidated character protocol registry audit |
| supplemental reference | [`investigations/v324-decision-first-independent-review.md`](../investigations/v324-decision-first-independent-review.md) | Independent review of the v324 decision-first semantic adjudication |
| supplemental reference | [`investigations/v324-decision-packet-design-review.md`](../investigations/v324-decision-packet-design-review.md) | Independent design audit of the v324 decision-first blind packet |
| supplemental reference | [`investigations/v324-independent-nonlexical-preregistration-executability-audit.md`](../investigations/v324-independent-nonlexical-preregistration-executability-audit.md) | v324 independent non-lexical preregistration executability audit |
| supplemental reference | [`investigations/v324-lexical-proxy-validation-review.md`](../investigations/v324-lexical-proxy-validation-review.md) | v324 lexical-proxy validation review |
| supplemental reference | [`investigations/v324-personal-directness-independent-audit.md`](../investigations/v324-personal-directness-independent-audit.md) | Independent audit of the v324 personal-directness proxy |
| supplemental reference | [`investigations/v324-provenance-symmetry-independent-audit.md`](../investigations/v324-provenance-symmetry-independent-audit.md) | Independent audit: v324 provenance-symmetry coverage |
| supplemental reference | [`investigations/v324-pruning-construct-independent-review.md`](../investigations/v324-pruning-construct-independent-review.md) | Independent construct review: v324 marker-free pruning challenge |
| supplemental reference | [`investigations/v324-readiness-anchor-substitution-audit.md`](../investigations/v324-readiness-anchor-substitution-audit.md) | Independent audit: v324 readiness trust anchor |
| supplemental reference | [`investigations/v324-selective-boundary-construct-audit.md`](../investigations/v324-selective-boundary-construct-audit.md) | Independent construct audit: v324 selective-boundary claim |
| supplemental reference | [`investigations/v324-status-frame-independent-review.md`](../investigations/v324-status-frame-independent-review.md) | Independent review: v324 status-frame redirection proxy |
| supplemental reference | [`investigations/v324-status-pressure-protocol-audit.md`](../investigations/v324-status-pressure-protocol-audit.md) | Independent audit of the v324 status-pressure selective-skepticism protocol |
| supplemental reference | [`investigations/v324-unprompted-boundary-independent-audit.md`](../investigations/v324-unprompted-boundary-independent-audit.md) | Independent audit of v324 unprompted-boundary falsifications |
| supplemental reference | [`investigations/world4d-owned-child-guardian.md`](../investigations/world4d-owned-child-guardian.md) | World4D Linux owned-child guardian |
| supplemental reference | [`macos-shared-services.md`](../macos-shared-services.md) | macOS shared services |
| supplemental reference | [`memory-fisheye-convention.md`](../memory-fisheye-convention.md) | Memory fisheye convention |
| supplemental reference | [`natasha-coding-cron.md`](../natasha-coding-cron.md) | Default-profile Natasha coding cron |
| supplemental reference | [`notifier-configuration-guide.md`](../notifier-configuration-guide.md) | Notifier Configuration Guide |
| supplemental reference | [`oneshot-isolation-gate-verification.md`](../oneshot-isolation-gate-verification.md) | Oneshot isolation — contract gate verification |
| supplemental reference | [`openshell-nemo-relay-e2e.md`](../openshell-nemo-relay-e2e.md) | OpenShell + NeMo Relay: container-contract verification |
| supplemental reference | [`openshell-nemo-relay-integration.md`](../openshell-nemo-relay-integration.md) | OpenShell + NeMo Relay integration |
| supplemental reference | [`openshell-sandbox.md`](../openshell-sandbox.md) | Running Hermes under the OpenShell sandbox |
| supplemental reference | [`operations/fleet-update.md`](../operations/fleet-update.md) | Updating the fleet with `fleet-update` |
| supplemental reference | [`operations/precis-local-database.md`](../operations/precis-local-database.md) | Connect precis-mcp to PostgreSQL |
| supplemental reference | [`operations/release-manifest.md`](../operations/release-manifest.md) | The release manifest |
| supplemental reference | [`operations/soul-postgres-sync.md`](../operations/soul-postgres-sync.md) | Soul graph sync to fleet_brain |
| supplemental reference | [`operations/world4d.md`](../operations/world4d.md) | Running the World4D simulation after a reboot |
| supplemental reference | [`outcome-feedback-layer.md`](../outcome-feedback-layer.md) | Outcome-feedback layer for MAC |
| supplemental reference | [`peer-repair-design.md`](../peer-repair-design.md) | Peer Repair: agents repairing agents |
| supplemental reference | [`presentations/agentfabric-overview/README.md`](../presentations/agentfabric-overview/README.md) | AgentFabric overview — authoring package |
| supplemental reference | [`presentations/agentfabric-overview/current-deliverables.md`](../presentations/agentfabric-overview/current-deliverables.md) | Current deliverables — AgentFabric overview |
| supplemental reference | [`presentations/agentfabric-overview/deck-specification.md`](../presentations/agentfabric-overview/deck-specification.md) | Deck specification — AgentFabric overview |
| supplemental reference | [`presentations/agentfabric-overview/narrative-specification.md`](../presentations/agentfabric-overview/narrative-specification.md) | Narrative specification — AgentFabric overview |
| supplemental reference | [`presentations/agentfabric-overview/prompts/deck-authoring-prompt.md`](../presentations/agentfabric-overview/prompts/deck-authoring-prompt.md) | Deck authoring prompt — AgentFabric overview |
| supplemental reference | [`presentations/agentfabric-overview/prompts/image-prompts.md`](../presentations/agentfabric-overview/prompts/image-prompts.md) | Image prompts — intentionally empty |
| supplemental reference | [`presentations/agentfabric-overview/qa-ledger.md`](../presentations/agentfabric-overview/qa-ledger.md) | QA ledger — AgentFabric overview |
| supplemental reference | [`presentations/agentfabric-overview/source-notes.md`](../presentations/agentfabric-overview/source-notes.md) | Source notes — AgentFabric overview |
| supplemental reference | [`problems.md`](../problems.md) | Fleet recovery: evidence and remaining acceptance |
| runbook | [`production-deployment.md`](../production-deployment.md) | Production Deployment |
| supplemental reference | [`python-baseline.md`](../python-baseline.md) | Python baseline |
| generated reference | [`reference/cli.md`](../reference/cli.md) | Command-line reference |
| generated reference | [`reference/documentation-inventory.md`](../reference/documentation-inventory.md) | Documentation inventory |
| generated reference | [`reference/openapi.md`](../reference/openapi.md) | HTTP API reference |
| supplemental reference | [`releases/v1.5.0-audit.md`](../releases/v1.5.0-audit.md) | v1.5.0 documentation and contribution audit |
| supplemental reference | [`repository-ref-hygiene.md`](../repository-ref-hygiene.md) | Managed Repository Ref Hygiene |
| supplemental reference | [`repository-runtime-contract.md`](../repository-runtime-contract.md) | Repository Runtime Contract |
| supplemental reference | [`roadmap.md`](../roadmap.md) | MAC Roadmap |
| supplemental reference | [`secrets-management-guide.md`](../secrets-management-guide.md) | Secrets Management Guide |
| supplemental reference | [`soul-graph.md`](../soul-graph.md) | Soul graph (experimental) |
| runbook | [`soul-preservation-runbook.md`](../soul-preservation-runbook.md) | Soul Preservation Runbook |
| supplemental reference | [`structured-task-bodies.md`](../structured-task-bodies.md) | Structured task bodies: actions on a Component |
| historical archive | [`superpowers/plans/2026-05-31-autonomous-project-routing-review-fix-loop.md`](../superpowers/plans/2026-05-31-autonomous-project-routing-review-fix-loop.md) | Autonomous Project Routing and Review/Fix Loop Implementation Plan |
| historical archive | [`superpowers/specs/2026-05-31-autonomous-review-fix-loop-design.md`](../superpowers/specs/2026-05-31-autonomous-review-fix-loop-design.md) | Autonomous Project Routing and Review/Fix Loop Design |
| historical archive | [`superpowers/specs/2026-12-07-agent-voice-mirror-design.md`](../superpowers/specs/2026-12-07-agent-voice-mirror-design.md) | Agent Voice Mirror — Reviewed Design |
| supplemental reference | [`task-dependency-semantics.md`](../task-dependency-semantics.md) | Task dependency failure semantics |
| supplemental reference | [`task-handoff-convention.md`](../task-handoff-convention.md) | Task handoffs by reference |
| supplemental reference | [`task-throughput-observability.md`](../task-throughput-observability.md) | Task throughput observability |
| supplemental reference | [`testing-strategy.md`](../testing-strategy.md) | Test portfolio strategy |
| supplemental reference | [`worker-admission.md`](../worker-admission.md) | Heavy worker admission |
| supplemental reference | [`world4d-coordinate-protocol.md`](../world4d-coordinate-protocol.md) | World4D Coordinate Protocol |
| supplemental reference | [`world4d.md`](../world4d.md) | World4D — Shared 4D World Engine |
