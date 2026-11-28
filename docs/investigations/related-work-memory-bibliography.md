# Annotated bibliography: memory and knowledge flow in multi-agent AI

**Soul tags:** `[paper, related-work, research]`

**Paper target:** *Substrate Asymmetry in Multi-Agent Epistemic Networks*

**Coverage:** arXiv `cs.AI` and `cs.MA`, 2024-2026

This bibliography supports Section 2 of the paper target. The survey searched
for combinations of *multi-agent memory*, *shared/collaborative memory*,
*knowledge propagation*, *persistent agent memory*, *temporal knowledge graph*,
and *splay tree*. It prioritizes work whose mechanism or evaluation bears on
cross-agent accessibility, persistence, retrieval promotion, provenance, or
warm-start bias. Category labels below report the paper's arXiv categories;
dates refer to the cited version.

## Multi-agent epistemic networks and knowledge propagation

### 1. Multi-Agent Transactive Memory (2026)

Kim, T. E., et al. *Multi-Agent Transactive Memory*. arXiv:2606.19911
[`cs.AI`, `cs.MA`].

**Relevance:** Introduces population-level storage in which producer agents
deposit trajectories and consumer agents retrieve them across instantiations.
It is the closest direct comparator for cross-agent reuse, while the target
paper measures concept import in a continuously operating epistemic network.

### 2. Collaborative Memory: Multi-User Memory Sharing in LLM Agents with Dynamic Access Control (2025)

Rezazadeh, A., et al. *Collaborative Memory: Multi-User Memory Sharing in LLM
Agents with Dynamic Access Control*. arXiv:2505.18279 [`cs.AI`].

**Relevance:** Models user-agent-resource access as a bipartite graph, making
information-flow asymmetry an explicit policy outcome. Substrate asymmetry is
the complementary case where equivalent effects emerge without a policy layer.

### 3. Governed Collaborative Memory as Artificial Selection in LLM-Based Multi-Agent Systems (2026)

Cuadros, D. F., et al. *Governed Collaborative Memory as Artificial Selection
in LLM-Based Multi-Agent Systems*. arXiv:2605.04264 [`cs.AI`, `cs.MA`].

**Relevance:** Treats shared-memory retention and rejection as an institutional
selection process. It supplies language for explaining how memories outside a
fleet's searchable substrate never enter the institutional selection pool.

### 4. Governed Shared Memory for Multi-Agent LLM Systems (2026)

Margalit, Y., et al. *Governed Shared Memory for Multi-Agent LLM Systems*.
arXiv:2606.24535 [`cs.AI`, `cs.MA`].

**Relevance:** Identifies leakage, stale propagation, contradiction persistence,
and provenance collapse in production shared memory. Its stale-propagation
failure is the dual of fresh knowledge failing to propagate when retrieval
substrates differ.

### 5. Multi-Agent Memory from a Computer Architecture Perspective: Visions and Challenges Ahead (2026)

Yu, Z., et al. *Multi-Agent Memory from a Computer Architecture Perspective:
Visions and Challenges Ahead*. arXiv:2603.10062 [`cs.AI`, `cs.MA`].

**Relevance:** Organizes multi-agent memory into I/O, cache, and memory layers
and highlights cache sharing and coherence as open protocol problems. That
taxonomy maps directly onto a shared soul graph, private stores, and the absent
bridge between them.

## Persistent memory and retrieval dynamics

### 6. A-MEM: Agentic Memory for LLM Agents (2025)

Xu, W., et al. *A-MEM: Agentic Memory for LLM Agents*. arXiv:2502.12110
[`cs.AI`].

**Relevance:** Builds a dynamically linked note network in which new memories
trigger contextual descriptions and updates to existing links. Its evolving
graph is a useful single-agent analogue for splay-like promotion, but it does
not test propagation across independently owned retrieval substrates.

### 7. Mem0: Building Production-Ready AI Agents with Scalable Long-Term Memory (2025)

Chhikara, P., et al. *Mem0: Building Production-Ready AI Agents with Scalable
Long-Term Memory*. arXiv:2504.19413 [`cs.AI`].

**Relevance:** Evaluates extraction, consolidation, and selective retrieval as
a practical long-term memory pipeline, including graph-structured variants.
Its results motivate separating memory availability from whether another
agent's normal tools can reach it.

### 8. HippoRAG: Neurobiologically Inspired Long-Term Memory for Large Language Models (2024)

Gutierrez, B. J., et al. *HippoRAG: Neurobiologically Inspired Long-Term Memory
for Large Language Models*. arXiv:2405.14831 [`cs.AI`].

**Relevance:** Combines a knowledge graph with personalized PageRank for
associative, multi-hop retrieval. Its graph activation offers a strong analogue
for access-driven promotion, while leaving cross-agent ownership and substrate
compatibility outside scope.

### 9. Zep: A Temporal Knowledge Graph Architecture for Agent Memory (2025)

Rasmussen, P., et al. *Zep: A Temporal Knowledge Graph Architecture for Agent
Memory*. arXiv:2501.13956 [`cs.AI`].

**Relevance:** Represents evolving facts and episodes in a temporal graph so
agents can retrieve current state without erasing history. Temporal validity
addresses stale memory inside one service; the target paper asks whether a
peer can query that service at all.

### 10. LongMemEval: Benchmarking Chat Assistants on Long-Term Interactive Memory (2024)

Wu, D., et al. *LongMemEval: Benchmarking Chat Assistants on Long-Term
Interactive Memory*. arXiv:2410.10813 [`cs.AI`].

**Relevance:** Separates information extraction, temporal reasoning, knowledge
updates, abstention, and long-range retrieval in persistent interactions. These
dimensions distinguish retrieval-quality errors from the structural zero
recall caused by an unreachable peer substrate.

### 11. LoCoMo: Evaluating Very Long-Term Conversational Memory of LLM Agents (2024)

Maharana, A., et al. *LoCoMo: Evaluating Very Long-Term Conversational Memory
of LLM Agents*. arXiv:2402.17753 [`cs.AI`].

**Relevance:** Provides long, temporally grounded conversations and tests
single-hop, multi-hop, temporal, and open-domain recall. It establishes the
evaluation tradition for persistent memory, but assumes one conversational
history rather than heterogeneous stores distributed across agents.

### 12. Memory for Autonomous LLM Agents: Mechanisms, Evaluation, and Emerging Frontiers (2026)

Du, P. *Memory for Autonomous LLM Agents: Mechanisms, Evaluation, and Emerging
Frontiers*. arXiv:2603.07670 [`cs.AI`].

**Relevance:** Surveys memory mechanisms through early 2026 and identifies
continual consolidation, causal retrieval, and multi-agent teamwork as open
problems. It positions substrate compatibility as a concrete systems-level
instance of the broader multi-agent retrieval gap.

## Splay-tree memory in AI systems: result and research gap

The category-and-keyword search found no 2024-2026 `cs.AI` or `cs.MA` paper
that uses a classical splay tree as persistent LLM-agent memory. Splay trees
originate with Sleator and Tarjan's self-adjusting search tree (JACM, 1985), in
which access rotates an item toward the root and gives amortized guarantees;
that data-structure result falls outside this survey's date and arXiv-category
window.

A-MEM, HippoRAG, and temporal knowledge-graph memories are therefore the
nearest mechanism-level comparators, not evidence of direct prior use. This
negative result is important: the target system's access-driven splay-DAG
should be described as an architectural adaptation, and claims about
warm-start bias should be tested empirically rather than attributed to an
established AI-memory literature on splay trees.

## Section 2 synthesis

The literature separates into three layers: persistent-memory systems optimize
what one retriever retains and recalls; collaborative-memory systems govern who
may see shared state; and architecture work specifies how memory layers should
cohere. The target paper occupies the gap between the latter two. It measures
an implicit, tool-level accessibility boundary in which knowledge can persist
correctly, remain semantically relevant, and still have zero probability of
cross-agent import because peers query a different substrate.
