# Gieok — the planner that remembers

**ContextCon 2026 · Challenge 05, "The Planner That Remembers"**

Gieok is a personal financial planner with a long-term memory. It keeps one
household's goals, constraints, risk profile, debt and past decisions in a single
context store, updates them in place when life changes, and shows the exact
memory or rule card behind every recommendation.

Built on **Meko** (datapack + long-term memory + knowledge + decision traces).
Every number on screen comes from a deterministic Python engine, so a judge can
recompute it by hand.

**Live demo:** <https://gieok.onrender.com> — free plan, so the first request after
15 idle minutes takes about 30 seconds. **Walkthrough video (2:40):**
<https://youtu.be/T5wqIZP3lq4>. **Slides:** [`submission/presentation.pdf`](submission/presentation.pdf).

![Gieok, session 2: the plan diff and the memory panel](docs/demo.png)

All data in this repository is synthetic. Nothing here is financial advice.

---

## The problem

Financial advice is a relationship, but today's AI advisors forget you the moment
a session ends. You re-explain your income, your goals, the fact that the wedding
fund must never lose principal — and the next answer still contradicts the last
decision. Budget, debt, savings and tax all move on the same picture, yet each
tool lives alone.

**Gieok** answers with one memory per household, reused across sessions:

| Session | What happens | What the memory does |
| --- | --- | --- |
| **1 · Intake** | Income, fixed costs, card minimum, emergency fund, loan, goals, risk. | 8 facts written once (goal, constraint, risk, decision, facts). |
| **2 · Life event** | "New job, take-home 4.2M, plus a 6M bonus in January." | 2 facts **superseded** in place, 3 added. Plan v2 and a v1→v2 diff. |
| **3 · What-if** | Rate step and extra saving sliders, then a portfolio. | 1 **learning promoted to shared** memory; another agent cites it. |

Nothing is re-entered between sessions, and the plan on screen is rebuilt from
what is stored — not from a transcript window that will be forgotten.

### The demo, in numbers

Synthetic household: Kim Haneul, 29, Busan, take-home ₩3,200,000 a month,
₩1,100,000 fixed costs, ₩300,000 card minimum, ₩3,000,000 emergency fund,
₩80,000,000 floating-rate jeonse loan at 3.50%, wedding goal ₩20,000,000 by 2029-12.

- **Session 1** — card minimum first, then the emergency gap: ₩300,000 +
  ₩1,800,000 = ₩2,100,000 of free cash, nothing to the wedding this month. The
  fund is full in **Apr 2027**, the wedding fund lands **Apr 2028** — 20 months
  inside the deadline. 4 critic checks, 0 violations.
- **Session 2** — the ₩6,000,000 bonus closes the emergency fund early, so the
  wedding fund takes ₩2,000,000 a month and lands **Sep 2027**. The tax agent
  proposes funding part of the wedding top-up inside a balanced ISA; the critic
  **rejects it** — an ISA is a wrapper and can lose principal, and the household
  said wedding money never can. Plan v2 total ₩3,100,000 = free cash, exactly.
- **Session 3** — a +1.00pp rate step costs **₩43,133 a month (₩517,596 a year)**;
  the ₩300,000 liquid buffer absorbs it, so no protected money moves. At +2.00pp
  the buffer is still enough (29.5% used). The lesson is promoted to shared memory
  and a fresh tax-agent session cites it at turn 1 instead of asking again.

---

## Quick start (no API key needed)

```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
uvicorn server.app:app --reload        # open http://localhost:8000
```

That is the whole setup. Without `MEKO_API_KEY` the app runs on the local
deterministic memory store and says so in the UI (`local memory fallback`), so the
demo is complete offline.

```bash
pytest -q                              # 29 tests (hermetic: the key is dropped)
pip install -r requirements-dev.txt
playwright install chromium
python scripts/verify_demo.py          # drives all 3 sessions in a real browser
```

`verify_demo.py` starts the server, clicks through the demo, moves the sliders,
opens a decision trace, asks the memory a question, prints a JSON report and exits
non-zero if the browser console logs an error. It also writes
`downloads/contextcon-gieok-demo.png`. On a container whose Chromium build lacks
`libnspr4`, point it at a full build with `GIE0K_CHROME=/path/to/chrome`.

## Switching on Meko

```bash
cp .env.example .env      # MEKO_API_KEY=mko_tkn_…
python scripts/seed_datapack.py    # datapack, household artifact, 4 rule cards as knowledge
uvicorn server.app:app --reload    # UI badge: Meko memory · live
```

With a key: memory writes go to Meko `memory_add`, recall goes to
`memory_search`, the shared lesson goes through `memory_promote`, and the UI badge
turns to `Meko memory · live`. If Meko rejects a call the service degrades to the
local store, marks itself `degraded`, and keeps the demo running — a failed key
never breaks the screen.

### What the live API actually requires (verified 2026-12-18, free tier)

These five facts are the difference between "works in a mock" and "works":

1. **Every MCP tool call needs `conversation_id`** — even `datapack_list`, whose
   schema marks it optional. Gieok opens one Meko conversation per agent
   (`conversation_create` with a stable `session_id`) and nests every write, search
   and promotion under it, so the portal shows the demo's traces in order.
2. **`memory_add` returns the platform id** as `results[0].id`. That id — not the
   local `mem_kim_0014` — is what `memory_promote` accepts.
3. **Knowledge upload is a presigned POST, not a PUT.** Meko returns an S3 policy
   (`url` + `fields`) that pins the exact byte length and SHA-256; the fields must be
   sent verbatim with the file last (a plain PUT answers `403`).
4. **`memory_search` is cross-agent inside a datapack** (scoped by datapack + user),
   so the tax agent really does read what the planner wrote — that is the sharing the
   demo claims, not a local illusion.
5. **The datapack is addressed by UUID**, not by name; `MemoryService.ensure_datapack`
   resolves `gieok-household-kim` once and caches it.

## How memory works

Each fact has a stable **key** (`income.net`, `goal.wedding`,
`constraint.wedding_no_loss`, …). Writing the same key again marks the old item
`superseded` and points it at its replacement, so:

- recall returns exactly one current income fact, and
- the panel can show the chain (`Take-home pay is KRW 3,200,000` → *replaced by
  mem_kim_0009*), which is the whole point: a planner that can be audited.

Kinds: `goal`, `constraint`, `risk`, `decision`, `event`, `fact`, `learning`.
A `learning` can be promoted to **shared**, which is what the second agent reads.

## Explainability contract

Every recommendation returns the same five fields, and the UI renders them as a
fixed `What / Why / Evidence / Assumption` card plus citations:

```json
{
  "recommendation": "Bonus finishes the emergency fund; wedding lands Sep 2027",
  "because": [
    {"id": "mem_kim_0009", "type": "memory", "text": "Take-home pay rose to KRW 4,200,000…", "score": 0.94},
    {"id": "kb_isa_pension_rules", "type": "knowledge", "text": "Tax-advantaged accounts — an ISA is a wrapper…", "score": 1.0}
  ],
  "trace_id": "trc_0002",
  "tokens": {"in": 168, "out": 71, "estimated": true},
  "guards": {"checked_by": "critic-agent", "items": [{"id": "guard.wedding_principal", "status": "caught"}]}
}
```

`GET /api/demo/trace/trc_0002` returns the stored trace; the UI opens it as JSON.
Citations are clickable and highlight the row in the memory panel.

## Architecture

One page: [docs/architecture.md](docs/architecture.md).

```
web/                 one static page (vanilla JS, no build step)
  index.html · styles.css · app.js
server/
  app.py             FastAPI: demo routes + planner routes + static hosting
  demo.py            the three sessions, plan diff, critic, trace assembly
  memory.py          LocalMemory (deterministic) + Meko write-through
  knowledge.py       the same rule cards, keyword-indexed for offline use
  meko.py            Meko REST + MCP (streamable HTTP) clients
engine/
  plan.py            allocation, debt payoff, rate shock, goal saving   (pure)
  projection.py      month arithmetic for the timeline                  (pure)
data/                synthetic household + 5 rule cards
rules/               planner parameters (YAML, no code change to retune)
scripts/             seed_datapack.py · verify_demo.py
tests/               29 tests: engine, memory, projections, API, chat, E2E driver
```

Meko surfaces used: **datapack** (one household = one workspace), **memory**
(facts with supersede + shared promotion), **knowledge** (rule cards uploaded to the
knowledge base), **decision traces** (per turn, nested under each agent's
conversation), and artifacts for the portal view. The keys stay server-side;
`/api/health` never echoes them, and the test suite drops the key so it never writes
to the live account.

## HTTP API

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/` | the demo UI |
| GET | `/api/health` | service + memory backend (no secrets; Meko probe only with a key) |
| GET | `/api/demo/state` | household, sessions, messages, plans, memory, stats |
| POST | `/api/demo/session/{1,2,3}` | run a session (idempotent; pulls prerequisites) |
| POST | `/api/demo/chat` | free-text router: job change, rate step, recall, reset |
| POST | `/api/demo/whatif` | `{rate_delta, extra_saving}` → recomputed numbers |
| POST | `/api/demo/reset` | clean slate |
| GET | `/api/demo/trace/{trace_id}` | one decision trace |
| POST | `/api/plan/allocate` | planner allocation for any inputs |
| POST | `/api/plan/debt` | amortisation + rate shock |

## What is deliberately not here

- **No LLM in the loop.** The narrative is rule-based templates and the numbers
  come from `engine/`. Token counts are character-based estimates and are labelled
  `estimated: true` wherever they appear. An LLM narrative layer plugs in behind
  `server/demo.py` without touching the maths.
- **No real personal data.** `data/household_kim.json` is synthetic, and the UI
  carries `Synthetic data only · Not financial advice` everywhere.
- **Demo state is in-process.** One household, reset from the UI. A multi-user
  version belongs in Meko datapacks, one per household, which the code already
  assumes via `datapack_id`.

## Roadmap

1. Split the orchestrator into the four specialist agents as separate processes,
   each recalling through `context_search` (the trace schema already allows it).
2. LLM narrative + `track_token_usage`, keeping the deterministic planner as the
   only source of numbers.
3. Baseline vs Meko token measurement (`results.csv`) and the 5-minute demo video.
4. ~~Deploy~~ — done: Render (Singapore, free) serves the app, Meko Cloud holds memory (`docs/LIVE-RUN.md`).

## License

MIT — see [LICENSE](LICENSE).
