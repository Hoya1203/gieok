# Architecture (one page)

Gieok is a thin, auditable layer between a household and Meko: the model never
does arithmetic, and the memory is never a transcript window.

```
 Browser (web/index.html + app.js, no build step)
   │  fetch JSON, no key in the client
   ▼
 FastAPI (server/app.py)
   ├─ server/demo.py      session state machine: intake → life event → what-if
   │     · engine/plan.py        allocation, amortisation, rate shock   (pure)
   │     · engine/projection.py  month arithmetic for the timeline      (pure)
   │     · server/knowledge.py   rule-card keyword index (offline)
   │     └─ server/memory.py     supersede-by-key store + Meko write-through
   ▼
 Meko Cloud
   datapack gieok-household-kim
     memory_add / memory_search   (facts, decisions, shared learnings)
     knowledge base               (5 synthetic rule cards)
     artifacts                    (household profile, plan versions)
```

## One turn, step by step

1. **Read the situation.** The orchestrator loads the household profile and the
   active memory (`memory_search` against Meko, or the local index with no key).
2. **Decide deterministically.** Skill agents propose; `engine/plan.py` computes.
   Every figure is a pure function of inputs, so the judge can re-derive it.
3. **Check the constraints.** The critic agent compares the proposal with the
   stored constraints (e.g. *wedding money must never lose principal*). In session
   2 it rejects the tax agent's ISA proposal instead of shipping it.
4. **Write what changed.** New facts are written with the same **key** as the fact
   they replace; the old row becomes `superseded`, the new one carries
   `supersedes`. Nothing is deleted, so the UI can show the chain.
5. **Emit a trace.** `{recommendation, because[], trace_id, tokens, guards}` is
   stored and returned. The UI renders `because[]` as clickable citations that
   highlight the matching row in the memory panel.

## Why Meko, element by element

| Meko element | Use in Gieok |
| --- | --- |
| **Datapack** | One household = one workspace. All agents, sessions, artifacts and traces share that boundary; a second household is a second datapack, not a filter. |
| **Memory** | Goals, constraints, risk, decisions, events. Stable keys make "update" mean supersede; `learning` items can be promoted to **shared** so another agent reuses them (session 3). |
| **Knowledge base** | Synthetic rule cards (allocation order, deposit rates, ISA/pension limits, loan terms). Every rule-based citation points at one. |
| **Decision traces** | One per turn, with the citations and the critic's verdict. `GET /api/demo/trace/trc_0002` is the raw record. |
| **Artifacts** | The household profile and each plan version, so "what did we decide three months ago" is a version, not a memory. |

## Failure modes handled on purpose

- **No API key** → local deterministic memory, labelled in the UI; the demo is
  still complete.
- **Meko rejects a write** → mark `degraded`, keep the local record, keep going.
- **A rule breach** → the critic catches it and the plan changes; the breach is
  shown, not hidden.
- **An impossible goal** → the engine returns the shortfall and the plan says what
  would have to change, instead of inventing a return.

## What a production version adds

Separate specialist agent processes (each with its own `context_search`), an LLM
narrative layer behind `track_token_usage`, per-household datapack provisioning,
and the baseline-vs-Meko token measurement that the architecture note describes.
