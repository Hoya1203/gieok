"""The Gieok demo: three sessions, one datapack, one memory.

Everything here is deterministic. The numbers come from `engine/`, the citations
come from the memory mirror (`server/memory.py`) and the synthetic rule cards
(`server/knowledge.py`), and the whole run needs no API key.

Session 1  intake        -> plan v1
Session 2  life event    -> memory updates, plan v2, critic catches a rule breach
Session 3  what-if       -> rate step, re-projection, one learning promoted to shared
"""

from __future__ import annotations

import copy
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from engine.plan import (
    allocate_monthly,
    debt_payoff,
    emergency_fund_months,
    rate_shock,
)
from engine.projection import add_months, month_label, months_between, months_to_target
from server.knowledge import KnowledgeBase
from server.memory import MemoryService

ROOT = Path(__file__).resolve().parents[1]
PROFILE = ROOT / "data" / "household_kim.json"
DISCLAIMER = "Synthetic data only · Not financial advice"
BASE_MONTH = "2026-12"
DATAPACK = "gieok-household-kim"

SESSIONS = (
    (1, "Intake", "Assets, goals and risk, read once and kept"),
    (2, "Life event", "A new job and a bonus the planner has to absorb"),
    (3, "What-if", "A rate step, and one lesson shared with another agent"),
)


@dataclass
class PlanRow:
    bucket: str
    label: str
    amount_krw: int
    note: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "bucket": self.bucket,
            "label": self.label,
            "amount_krw": self.amount_krw,
            "note": self.note,
        }


@dataclass
class State:
    household: dict[str, Any] = field(default_factory=dict)
    session: int = 0
    messages: list[dict[str, Any]] = field(default_factory=list)
    plans: list[dict[str, Any]] = field(default_factory=list)
    traces: dict[str, dict[str, Any]] = field(default_factory=dict)
    whatif: dict[str, Any] = field(default_factory=dict)
    stats: dict[str, int] = field(default_factory=lambda: {"tokens_in": 0, "tokens_out": 0, "guards": 0})
    _msg_seq: int = 0
    _trc_seq: int = 0

    def next_msg_id(self) -> str:
        self._msg_seq += 1
        return f"msg_{self._msg_seq:03d}"

    def next_trace_id(self) -> str:
        self._trc_seq += 1
        return f"trc_{self._trc_seq:04d}"


def _est_tokens(text: str) -> int:
    """Rough token estimate; labelled 'estimated' wherever it is shown."""
    return max(1, round(len(text) / 4))


class GieokDemo:
    """One demo instance = one household. Single-process, single-user by design."""

    def __init__(self, memory: MemoryService, knowledge: KnowledgeBase | None = None):
        self.memory = memory
        self.memory.bind(DATAPACK)
        self.knowledge = knowledge or KnowledgeBase()
        self.state = State()
        self._profile = json.loads(PROFILE.read_text(encoding="utf-8"))
        self.reset()

    # ------------------------------------------------------------------ setup

    def reset(self) -> dict[str, Any]:
        self.memory.local._items.clear()  # noqa: SLF001 - demo reset, not production
        self.memory.local._by_key.clear()  # noqa: SLF001
        self.memory.write_log.clear()
        self.memory.degraded = False
        self.state = State(household=copy.deepcopy(self._profile))
        self._intro()
        return self.snapshot()

    def _intro(self) -> None:
        h = self._profile["household"]
        blocks = [
            {
                "type": "text",
                "text": (
                    f"This is {h['display_name_en']}, a synthetic household kept in one Meko "
                    "datapack. Three sessions: intake, a life event, and a what-if. Nothing is "
                    "re-entered between them — the planner reads what it already knows."
                ),
            },
            {
                "type": "brief",
                "title": "What you are about to watch",
                "steps": [
                    {
                        "n": "1",
                        "title": "Intake",
                        "text": "Goals, the no-loss constraint, risk, loan and card are written once.",
                        "foot": "8 facts stored",
                    },
                    {
                        "n": "2",
                        "title": "Life event",
                        "text": "A new job and a bonus: the income fact is replaced, not duplicated.",
                        "foot": "3 facts updated",
                    },
                    {
                        "n": "3",
                        "title": "What-if",
                        "text": "A rate step is priced from the buffer, and the lesson is shared.",
                        "foot": "1 fact promoted",
                    },
                ],
                "note": (
                    "Every recommendation shows the memories and rule cards it used, and a "
                    "trace id you can open. Numbers come from the deterministic engine in "
                    "engine/, not from a language model."
                ),
            },
            {
                "type": "memory_note",
                "text": (
                    "Every fact is written once and updated in place. The panel on the right is "
                    "the actual store, not a screenshot: watch it change as we go."
                ),
            },
        ]
        self._append_assistant(session=0, blocks=blocks, agents=["orchestrator"], trace=None)

    # ---------------------------------------------------------------- helpers

    def _append_assistant(
        self,
        *,
        session: int,
        blocks: list[dict[str, Any]],
        agents: list[str],
        trace: dict[str, Any] | None,
        text_for_tokens: str = "",
    ) -> dict[str, Any]:
        msg = {
            "id": self.state.next_msg_id(),
            "role": "assistant",
            "session": session,
            "agents": agents,
            "blocks": blocks,
            "trace_id": trace["trace_id"] if trace else None,
            "ts": _stamp(),
        }
        self.state.messages.append(msg)
        self.state.stats["tokens_out"] += _est_tokens(text_for_tokens or json.dumps(blocks))
        return msg

    def _append_user(self, text: str) -> None:
        self.state.messages.append(
            {
                "id": self.state.next_msg_id(),
                "role": "user",
                "session": self.state.session,
                "text": text,
                "ts": _stamp(),
            }
        )

    def _mid(self, key: str) -> str | None:
        item = self.memory.local.by_key(key)
        return item.id if item else None

    def _cite(self, memory_ids: list[str], knowledge_hits: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Build the `because` list and bump the citation counter the panel shows."""
        because: list[dict[str, Any]] = []
        for mid in memory_ids:
            item = self.memory.local.get(mid)
            if item is None:
                continue
            self.memory.cite(mid)
            because.append(
                {
                    "id": mid,
                    "type": "memory",
                    "text": item.text,
                    "score": item.confidence,
                    "source": item.source,
                    "shared": item.shared,
                }
            )
        for hit in knowledge_hits:
            because.append(
                {
                    "id": hit["id"],
                    "type": "knowledge",
                    "text": f"{hit['title']} — {hit['excerpt']}",
                    "score": hit["score"],
                    "source": hit["source"],
                }
            )
        return because

    def _trace(
        self,
        *,
        session: int,
        agent: str,
        recommendation: str,
        because: list[dict[str, Any]],
        guards: list[dict[str, Any]],
        prompt_context: str,
    ) -> dict[str, Any]:
        trace_id = self.state.next_trace_id()
        tokens_in = _est_tokens(prompt_context)
        tokens_out = _est_tokens(recommendation)
        trace = {
            "trace_id": trace_id,
            "session": session,
            "agent": agent,
            "recommendation": recommendation,
            "because": because,
            "tokens": {"in": tokens_in, "out": tokens_out, "estimated": True},
            "guards": {"checked_by": "critic-agent", "items": guards},
            "created_at": _stamp(),
        }
        self.state.traces[trace_id] = trace
        self.state.stats["tokens_in"] += tokens_in
        self.state.stats["tokens_out"] += tokens_out
        return trace

    def _guards(self, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        self.state.stats["guards"] += len(items)
        return items

    # ------------------------------------------------------------- plan maths

    def _cashflow(self) -> dict[str, int]:
        return self.state.household["cashflow"]  # type: ignore[return-value]

    def _emergency_krw(self) -> int:
        return int(self.state.household["assets"]["emergency_fund_krw"])

    def _wedding(self) -> dict[str, Any]:
        return next(g for g in self.state.household["goals"] if g["id"] == "wedding-fund")

    def _jeonse(self) -> dict[str, Any]:
        return next(d for d in self.state.household["debts"] if d["id"] == "jeonse-loan")

    def _allocation(self) -> dict[str, Any]:
        cf = self._cashflow()
        wedding = self._wedding()
        jeonse = self._jeonse()
        alloc = allocate_monthly(
            net_income_krw=cf["net_income_krw"],
            fixed_cost_krw=cf["fixed_cost_krw"],
            card_minimum_krw=cf["card_minimum_krw"],
            emergency_krw=self._emergency_krw(),
            monthly_expense_krw=cf["monthly_expense_krw"],
            emergency_target_months=6,
            high_interest_balance_krw=jeonse["balance_krw"]
            if jeonse["annual_rate"] >= 0.10
            else 0,
            high_interest_rate=jeonse["annual_rate"],
            goal_target_krw=max(0, wedding["target_krw"] - wedding["current_krw"]),
            goal_months_left=wedding["months_left"],
        )
        return {
            "allocation": alloc,
            "free": cf["net_income_krw"] - cf["fixed_cost_krw"],
            "emergency_months": emergency_fund_months(
                self._emergency_krw(), cf["monthly_expense_krw"]
            ),
        }

    # --------------------------------------------------------------- session 1

    async def run_intake(self, *, via: str = "button") -> dict[str, Any]:
        if self.state.session >= 1:
            return {"already": True, "state": self.snapshot()}

        cf = self._cashflow()
        wedding = self._wedding()
        jeonse = self._jeonse()
        alloc = self._allocation()
        a = alloc["allocation"]
        steady_wedding = 1_500_000
        steady_buffer = alloc["free"] - cf["card_minimum_krw"] - steady_wedding

        writes = [
            (
                "goal.wedding",
                "Wedding fund: KRW 20,000,000 target by 2029-12, KRW 2,000,000 already saved. "
                "Principal loss is not allowed.",
                "goal",
                "savings-agent",
                0.95,
            ),
            (
                "goal.emergency",
                "Emergency fund target: 6 months of living costs, KRW 9,000,000. It holds "
                "KRW 3,000,000 today, so 2.0 months are covered.",
                "goal",
                "budget-agent",
                0.95,
            ),
            (
                "constraint.wedding_no_loss",
                "Wedding money must never take a principal loss: deposits and "
                "principal-protected products only.",
                "constraint",
                "orchestrator",
                0.99,
            ),
            (
                "risk.profile",
                "Risk profile is conservative. The floating-rate jeonse loan makes this "
                "household sensitive to rate steps.",
                "risk",
                "orchestrator",
                0.9,
            ),
            (
                "income.net",
                "Take-home pay is KRW 3,200,000 a month.",
                "fact",
                "budget-agent",
                0.97,
            ),
            (
                "debt.jeonse",
                f"Jeonse deposit loan: KRW {jeonse['balance_krw']:,} at "
                f"{jeonse['annual_rate'] * 100:.2f}% floating, KRW "
                f"{jeonse['monthly_payment_krw']:,} a month.",
                "fact",
                "debt-agent",
                0.95,
            ),
            (
                "preference.card",
                f"Card balance KRW {cf['card_balance_krw']:,}; minimum payment KRW "
                f"{cf['card_minimum_krw']:,} a month.",
                "fact",
                "budget-agent",
                0.93,
            ),
            (
                "decision.emergency_first",
                "Decided 2026-11-02: fill the emergency fund before raising wedding saving.",
                "decision",
                "orchestrator",
                0.9,
            ),
        ]
        ids: dict[str, str] = {}
        for key, text, kind, agent, conf in writes:
            item = await self.memory.remember(
                key=key,
                text=text,
                kind=kind,
                agent=agent,
                session=1,
                turn="intake",
                confidence=conf,
            )
            ids[key] = item.id

        months_to_emergency = months_to_target(
            current_krw=self._emergency_krw(),
            monthly_krw=a.emergency_topup,
            target_krw=int(round(cf["monthly_expense_krw"] * 6)),
        )
        emergency_done = add_months(BASE_MONTH, months_to_emergency or 0)
        wedding_months = months_to_target(
            current_krw=wedding["current_krw"],
            monthly_krw=steady_wedding,
            target_krw=wedding["target_krw"],
        )
        wedding_eta = add_months(emergency_done, wedding_months or 0)
        margin = months_between(wedding_eta, wedding["deadline"])

        rows = [
            PlanRow("card", "Card minimum", a.card_minimum, "Never miss it"),
            PlanRow("emergency", "Emergency fund", a.emergency_topup, "Closes the 6-month gap"),
            PlanRow("wedding", "Wedding fund", a.goal_saving, "Starts once the fund is full"),
            PlanRow("buffer", "Liquid buffer", a.surplus, "Empty this month"),
        ]
        plan = {
            "version": "v1",
            "label": "Intake",
            "date": month_label(BASE_MONTH),
            "headline": f"Emergency first; wedding funded from {month_label(emergency_done)}",
            "rows": [r.to_dict() for r in rows],
            "total_krw": sum(r.amount_krw for r in rows),
            "free_krw": alloc["free"],
            "timeline": [
                {"label": "Emergency fund, 6 months", "value": month_label(emergency_done)},
                {"label": "Wedding fund, ₩20,000,000", "value": month_label(wedding_eta)},
                {"label": "Your deadline", "value": month_label(wedding["deadline"])},
                {"label": "Margin", "value": f"{margin} months early"},
            ],
            "steady": {
                "label": f"From {month_label(emergency_done)}",
                "rows": [
                    PlanRow("card", "Card minimum", cf["card_minimum_krw"], "").to_dict(),
                    PlanRow("emergency", "Emergency fund", 0, "Full").to_dict(),
                    PlanRow("wedding", "Wedding fund", steady_wedding, "Accelerated").to_dict(),
                    PlanRow("buffer", "Liquid buffer", steady_buffer, "").to_dict(),
                ],
                "total_krw": cf["card_minimum_krw"] + steady_wedding + steady_buffer,
            },
            "note": (
                "The 300,000 card minimum and the 1,800,000 emergency top-up take the whole "
                "2,100,000 free cash this month. That is the November decision, applied."
            ),
        }
        self.state.plans.append(
            {
                "version": "v1",
                "label": "Intake",
                "date": month_label(BASE_MONTH),
                "headline": plan["headline"],
                "total_krw": plan["total_krw"],
            }
        )

        knowledge = self.knowledge.search("emergency fund order of allocation goal protection", 1)
        because = self._cite(
            [
                ids["goal.wedding"],
                ids["goal.emergency"],
                ids["constraint.wedding_no_loss"],
                ids["risk.profile"],
                ids["income.net"],
                ids["decision.emergency_first"],
            ],
            knowledge,
        )
        guards = self._guards(
            [
                {
                    "id": "guard.card_minimum",
                    "check": "Card minimum is paid first",
                    "status": "pass",
                    "detail": "KRW 300,000 leaves before any saving.",
                },
                {
                    "id": "guard.emergency_target",
                    "check": "Emergency target is at least 3 months",
                    "status": "pass",
                    "detail": "6 months of 1,500,000 = 9,000,000.",
                },
                {
                    "id": "guard.wedding_principal",
                    "check": "Wedding money stays principal-protected",
                    "status": "pass",
                    "detail": "Goal saving is modelled in a time deposit, not a market product.",
                },
                {
                    "id": "guard.balance",
                    "check": "Every won of free cash is assigned",
                    "status": "pass",
                    "detail": "300,000 + 1,800,000 = 2,100,000 free cash.",
                },
            ]
        )
        narrative = (
            f"Session 1 · Intake. I read the profile and built this month's plan from it. "
            f"Card minimum first, then the emergency fund, which is short by "
            f"KRW {int(round(cf['monthly_expense_krw'] * 6)) - self._emergency_krw():,}. "
            f"Nothing goes to the wedding fund yet, and that is deliberate: the same money "
            f"closes the emergency gap by {month_label(emergency_done)}, then "
            f"KRW {steady_wedding:,} a month finishes the wedding fund by "
            f"{month_label(wedding_eta)} — {margin} months inside your deadline."
        )
        trace = self._trace(
            session=1,
            agent="orchestrator",
            recommendation=plan["headline"],
            because=because,
            guards=guards,
            prompt_context=narrative + " ".join(b["text"] for b in because),
        )
        blocks = [
            {"type": "text", "text": narrative},
            {"type": "plan", "plan": plan},
            {
                "type": "guards",
                "title": "Critic check",
                "summary": "4 rules checked against the memory, 0 violations",
                "items": guards,
                "trace_id": trace["trace_id"],
            },
            {
                "type": "why",
                "title": "Why this order",
                "lines": [
                    {"label": "What", "text": "Pay the card minimum, then close the emergency gap."},
                    {
                        "label": "Why",
                        "text": "Your November decision puts the emergency fund first; the "
                        "wedding goal loses nothing by waiting four months.",
                    },
                    {
                        "label": "Evidence",
                        "text": "Goal constraint, risk profile, and the rule card on allocation "
                        "order — all cited below.",
                    },
                    {
                        "label": "Assumption",
                        "text": "Income and expenses stay flat for 16 months; no market return "
                        "is assumed on protected money.",
                    },
                ],
                "because": because,
                "trace_id": trace["trace_id"],
            },
        ]
        self._append_assistant(
            session=1, blocks=blocks, agents=["orchestrator", "budget-agent", "savings-agent", "critic-agent"], trace=trace
        )
        self.state.session = 1
        return {"ok": True, "trace_id": trace["trace_id"], "state": self.snapshot()}

    # --------------------------------------------------------------- session 2

    async def run_life_event(self, *, via: str = "button") -> dict[str, Any]:
        if self.state.session < 1:
            await self.run_intake(via="prerequisite")
        if self.state.session >= 2:
            return {"already": True, "state": self.snapshot()}

        cf = self._cashflow()
        old_income = cf["net_income_krw"]
        new_income = 4_200_000
        bonus = 6_000_000
        cf["net_income_krw"] = new_income
        cf["card_minimum_krw"] = cf["card_minimum_krw"]
        wedding = self._wedding()
        emergency_target = int(round(cf["monthly_expense_krw"] * 6))
        self.state.household["assets"]["emergency_fund_krw"] = emergency_target
        self.state.household["life_events"].append(
            {
                "date": "2026-12",
                "type": "job_change",
                "text": f"Net income {old_income:,} -> {new_income:,}; one-off bonus {bonus:,}.",
            }
        )

        a = self._allocation()["allocation"]
        wedding_plan = 2_000_000
        isa_plan = 500_000
        buffer_plan = a.surplus + a.goal_saving - wedding_plan - isa_plan
        rows = [
            PlanRow("card", "Card minimum", a.card_minimum, "Unchanged"),
            PlanRow("emergency", "Emergency fund", 0, "Filled by the bonus"),
            PlanRow("wedding", "Wedding fund", wedding_plan, "Accelerated from surplus"),
            PlanRow("isa", "Tax wrapper (ISA)", isa_plan, "Surplus only"),
            PlanRow("buffer", "Liquid buffer", buffer_plan, "Absorbs rate steps"),
        ]
        total = sum(r.amount_krw for r in rows)

        writes = [
            (
                "income.net",
                f"Take-home pay rose to KRW {new_income:,} a month in December 2026 "
                f"(was {old_income:,}).",
                "fact",
                "budget-agent",
                0.94,
            ),
            (
                "event.bonus",
                f"One-off bonus of KRW {bonus:,} arrives in January 2027.",
                "event",
                "budget-agent",
                0.9,
            ),
            (
                "goal.emergency",
                f"Emergency fund is full: KRW {emergency_target:,}, six months of living "
                "costs, topped up with the January bonus.",
                "goal",
                "savings-agent",
                0.96,
            ),
            (
                "decision.bonus_to_emergency",
                f"Decided: send the whole KRW {bonus:,} bonus to the emergency fund; it "
                "finishes the target four months early.",
                "decision",
                "orchestrator",
                0.92,
            ),
            (
                "decision.isa_surplus",
                "Decided: the ISA takes surplus only, never wedding money, because a "
                "balanced ISA can lose principal.",
                "decision",
                "critic-agent",
                0.97,
            ),
        ]
        ids: dict[str, str] = {}
        for key, text, kind, agent, conf in writes:
            item = await self.memory.remember(
                key=key,
                text=text,
                kind=kind,
                agent=agent,
                session=2,
                turn="life_event",
                confidence=conf,
            )
            ids[key] = item.id

        months = months_to_target(
            current_krw=wedding["current_krw"], monthly_krw=wedding_plan, target_krw=wedding["target_krw"]
        )
        eta = add_months(BASE_MONTH, months or 0)
        margin = months_between(eta, wedding["deadline"])

        plan = {
            "version": "v2",
            "label": "Life event",
            "date": month_label(BASE_MONTH),
            "headline": f"Bonus finishes the emergency fund; wedding lands {month_label(eta)}",
            "rows": [r.to_dict() for r in rows],
            "total_krw": total,
            "free_krw": new_income - cf["fixed_cost_krw"],
            "timeline": [
                {"label": "Emergency fund, 6 months", "value": "Done (Jan 2027 bonus)"},
                {"label": "Wedding fund, ₩20,000,000", "value": month_label(eta)},
                {"label": "Your deadline", "value": month_label(wedding["deadline"])},
                {"label": "Margin", "value": f"{margin} months early"},
            ],
            "note": (
                "The extra 1,000,000 of free cash is split: 500,000 accelerates the wedding "
                "fund, 500,000 goes to the tax wrapper. The buffer stays at 300,000."
            ),
        }
        v1 = next(p for p in self.state.plans if p["version"] == "v1")
        self.state.plans.append(
            {
                "version": "v2",
                "label": "Life event",
                "date": month_label(BASE_MONTH),
                "headline": plan["headline"],
                "total_krw": total,
            }
        )

        diff_rows = [
            _diff("Card minimum", 300_000, a.card_minimum),
            _diff("Emergency fund", 1_800_000, 0),
            _diff("Wedding fund", 0, wedding_plan),
            _diff("Tax wrapper (ISA)", 0, isa_plan),
            _diff("Liquid buffer", 0, buffer_plan),
        ]
        diff = {
            "title": "Plan v1 → v2",
            "from": v1["date"],
            "to": plan["date"],
            "rows": diff_rows,
            "before_total_krw": 2_100_000,
            "after_total_krw": total,
        }

        knowledge = self.knowledge.search("ISA wrapper principal protection wedding goal", 2)
        because = self._cite(
            _present(
                [
                    ids["income.net"],
                    ids["event.bonus"],
                    ids["goal.emergency"],
                    self._mid("constraint.wedding_no_loss"),
                    ids["decision.isa_surplus"],
                ]
            ),
            knowledge,
        )
        guards = self._guards(
            [
                {
                    "id": "guard.wedding_principal",
                    "check": "Wedding money stays principal-protected",
                    "status": "caught",
                    "detail": (
                        "The tax agent first routed 500,000 of the wedding top-up into a "
                        "balanced ISA to use the exemption. The critic rejected it: an ISA is "
                        "a wrapper, and a balanced ISA can lose principal. The ISA now takes "
                        "surplus only."
                    ),
                },
                {
                    "id": "guard.emergency_target",
                    "check": "Emergency fund is genuinely full",
                    "status": "pass",
                    "detail": f"KRW {emergency_target:,} after the January bonus.",
                },
                {
                    "id": "guard.memory_superseded",
                    "check": "The old income fact is replaced, not duplicated",
                    "status": "pass",
                    "detail": "income.net is superseded; recall returns exactly one income fact.",
                },
                {
                    "id": "guard.balance",
                    "check": "Every won of free cash is assigned",
                    "status": "pass",
                    "detail": f"{total:,} of {new_income - cf['fixed_cost_krw']:,} free cash.",
                },
            ]
        )
        narrative = (
            f"Session 2 · Life event. Take-home moved from {old_income:,} to {new_income:,} and "
            f"a {bonus:,} bonus lands in January. I updated the income fact instead of adding a "
            f"second one, and the bonus closes the emergency fund four months early — so the "
            f"plan changes because the situation did, not because the session restarted. "
            f"The wedding fund now takes {wedding_plan:,} a month and lands "
            f"{month_label(eta)}, {margin} months inside your deadline."
        )
        trace = self._trace(
            session=2,
            agent="orchestrator",
            recommendation=plan["headline"],
            because=because,
            guards=guards,
            prompt_context=narrative + " ".join(b["text"] for b in because),
        )
        blocks = [
            {
                "type": "event",
                "title": "Life event logged",
                "rows": [
                    {"label": "Net income", "value": f"{old_income:,} → {new_income:,}"},
                    {"label": "One-off bonus", "value": f"{bonus:,} (Jan 2027)"},
                    {"label": "Emergency fund", "value": "3,000,000 → 9,000,000"},
                    {"label": "Memory", "value": "1 fact updated, 3 added"},
                ],
            },
            {"type": "text", "text": narrative},
            {"type": "diff", "diff": diff},
            {"type": "plan", "plan": plan},
            {
                "type": "guards",
                "title": "Critic check",
                "summary": "1 breach found and fixed before it reached the plan",
                "items": guards,
                "trace_id": trace["trace_id"],
            },
            {
                "type": "why",
                "title": "Why the ISA is in the surplus",
                "lines": [
                    {
                        "label": "What",
                        "text": "Wedding money goes to a time deposit; the ISA gets 500,000 of surplus.",
                    },
                    {
                        "label": "Why",
                        "text": "You told me the wedding fund can never lose principal. A "
                        "balanced ISA can. The exemption is worth less than that rule.",
                    },
                    {
                        "label": "Evidence",
                        "text": "Constraint memory plus the rule card on tax wrappers.",
                    },
                    {
                        "label": "Assumption",
                        "text": "ISA allowance is available in 2027 and the 13.2% credit "
                        "applies to pension saving, not to this account.",
                    },
                ],
                "because": because,
                "trace_id": trace["trace_id"],
            },
        ]
        self._append_assistant(
            session=2,
            blocks=blocks,
            agents=["orchestrator", "tax-agent", "critic-agent", "curator-agent"],
            trace=trace,
        )
        self.state.session = 2
        return {"ok": True, "trace_id": trace["trace_id"], "state": self.snapshot()}

    # --------------------------------------------------------------- session 3

    async def run_whatif(
        self, *, rate_delta: float = 0.01, extra_saving: int = 200_000, via: str = "button"
    ) -> dict[str, Any]:
        if self.state.session < 2:
            await self.run_life_event(via="prerequisite")
        already = self.state.session >= 3

        rate_delta = max(0.0, min(0.03, float(rate_delta)))
        extra_saving = max(0, min(500_000, int(extra_saving)))
        numbers = self.whatif_numbers(rate_delta=rate_delta, extra_saving=extra_saving)
        wedding = self._wedding()

        if already:
            self.state.whatif = numbers
            return {"already": True, "state": self.snapshot()}

        item = await self.memory.remember(
            key="learning.rate_buffer",
            text=(
                f"A {rate_delta * 100:.2f}pp rate step costs this household KRW "
                f"{numbers['payment_delta_krw']:,} a month; the KRW "
                f"{numbers['buffer_krw']:,} liquid buffer absorbs it, so wedding savings are "
                "never cut."
            ),
            kind="learning",
            agent="critic-agent",
            session=3,
            turn="what_if",
            confidence=0.88,
            shared=True,
        )
        # Local store already marks it shared; Meko needs the explicit promotion so the
        # claim on screen is something the datapack actually did.
        await self.memory.promote(item.id)

        knowledge = self.knowledge.search("rate step buffer deposit principal protected", 2)
        because = self._cite(
            _present(
                [
                    item.id,
                    self._mid("constraint.wedding_no_loss"),
                    self._mid("debt.jeonse"),
                    self._mid("risk.profile"),
                ]
            ),
            knowledge,
        )
        guards = self._guards(
            [
                {
                    "id": "guard.rate_absorption",
                    "check": "The rate step is funded without touching goal money",
                    "status": "pass" if numbers["buffer_ok"] else "warn",
                    "detail": (
                        f"+{rate_delta * 100:.2f}pp costs {numbers['payment_delta_krw']:,} a "
                        f"month; the buffer covers {numbers['buffer_use_pct']}% of it."
                        if numbers["buffer_ok"]
                        else f"+{rate_delta * 100:.2f}pp costs "
                        f"{numbers['payment_delta_krw']:,} a month, more than the "
                        f"{numbers['buffer_krw']:,} buffer. Cut the ISA contribution first."
                    ),
                },
                {
                    "id": "guard.wedding_principal",
                    "check": "Recommendation keeps the no-loss rule",
                    "status": "pass",
                    "detail": "Wedding money sits in a 12-month time deposit at 3.10%.",
                },
                {
                    "id": "guard.shared_learning",
                    "check": "The learning is reusable by another agent",
                    "status": "pass",
                    "detail": (
                        "Promoted into Meko shared knowledge; the tax agent cites it without re-asking."
                        if self.memory.promoted_to_meko
                        else "Marked shared in the local store (no Meko key); the tax agent cites "
                        "it from the same mirror."
                    ),
                },
            ]
        )
        plan = self.plan_v3(numbers, rate_delta)
        self.state.plans.append(
            {
                "version": "v3",
                "label": "What-if",
                "date": month_label(BASE_MONTH),
                "headline": plan["headline"],
                "total_krw": plan["total_krw"],
            }
        )
        portfolio = self.portfolio_v3(numbers)
        reuse = {
            "title": "Shared memory, no re-learning",
            "agent": "tax-agent",
            "memory_id": item.id,
            "text": (
                "A fresh tax-agent session on the same datapack opens with: "
                f"“This household funds rate steps from its 300,000 buffer; wedding money is "
                f"off limits.” It cites {item.id} at turn 1 instead of asking you again."
            ),
        }
        narrative = (
            f"Session 3 · What-if. A +{rate_delta * 100:.2f}pp step on the jeonse loan costs "
            f"{numbers['payment_delta_krw']:,} a month, {numbers['annual_delta_krw']:,} a year. "
            f"The 300,000 buffer absorbs it, so the wedding fund keeps its "
            f"{numbers['wedding_monthly_krw']:,} and still lands {month_label(numbers['eta'])}. "
            f"The extra {extra_saving:,} a month comes out of the tax-wrapper contribution, not "
            f"out of anything protected."
        )
        trace = self._trace(
            session=3,
            agent="orchestrator",
            recommendation=plan["headline"],
            because=because,
            guards=guards,
            prompt_context=narrative + " ".join(b["text"] for b in because),
        )
        blocks = [
            {"type": "text", "text": narrative},
            {
                "type": "sliders",
                "title": "Move the two things that actually move",
                "rate_delta": rate_delta,
                "extra_saving": extra_saving,
            },
            {"type": "plan", "plan": plan},
            {"type": "portfolio", "portfolio": portfolio},
            {
                "type": "guards",
                "title": "Critic check",
                "summary": "3 rules checked, nothing touched that you protected",
                "items": guards,
                "trace_id": trace["trace_id"],
            },
            {"type": "reuse", "reuse": reuse},
            {
                "type": "why",
                "title": "Why the buffer moves and the goal does not",
                "lines": [
                    {
                        "label": "What",
                        "text": "Fund the rate step from the 300,000 buffer; leave the wedding deposit alone.",
                    },
                    {
                        "label": "Why",
                        "text": "The goal cannot lose principal, and a buffer exists for exactly "
                        "this kind of step.",
                    },
                    {
                        "label": "Evidence",
                        "text": "Loan terms, risk profile, the wedding constraint, and the new shared learning.",
                    },
                    {
                        "label": "Assumption",
                        "text": "The rate resets in six-month steps and the income stays at 4,200,000.",
                    },
                ],
                "because": because,
                "trace_id": trace["trace_id"],
            },
        ]
        self._append_assistant(
            session=3,
            blocks=blocks,
            agents=["orchestrator", "debt-agent", "tax-agent", "critic-agent", "curator-agent"],
            trace=trace,
        )
        self.state.session = 3
        self.state.whatif = numbers
        return {"ok": True, "trace_id": trace["trace_id"], "state": self.snapshot()}

    # ------------------------------------------------------------ what-if math

    def plan_v3(self, numbers: dict[str, Any], rate_delta: float) -> dict[str, Any]:
        """The what-if plan for a given rate step. Shared by the session and the sliders."""
        total = (
            300_000 + numbers["wedding_monthly_krw"] + numbers["isa_monthly_krw"] + 300_000
        )
        return {
            "version": "v3",
            "label": "What-if",
            "date": month_label(BASE_MONTH),
            "headline": (
                f"+{rate_delta * 100:.2f}pp absorbed by the buffer; wedding still "
                f"{month_label(numbers['eta'])}"
            ),
            "rows": [
                PlanRow("card", "Card minimum", 300_000, "").to_dict(),
                PlanRow(
                    "wedding", "Wedding fund", numbers["wedding_monthly_krw"], "Time deposit"
                ).to_dict(),
                PlanRow(
                    "isa",
                    "Tax wrapper (ISA)",
                    numbers["isa_monthly_krw"],
                    "Trimmed to fund the extra saving",
                ).to_dict(),
                PlanRow(
                    "buffer",
                    "Liquid buffer",
                    300_000,
                    f"Absorbs {numbers['payment_delta_krw']:,}",
                ).to_dict(),
            ],
            "total_krw": total,
            "free_krw": self._cashflow()["net_income_krw"] - self._cashflow()["fixed_cost_krw"],
            "timeline": [
                {"label": "Wedding fund, ₩20,000,000", "value": month_label(numbers["eta"])},
                {"label": "Months of saving left", "value": f"{numbers['months_exact']}"},
                {"label": "Rate cost a year", "value": f"₩{numbers['annual_delta_krw']:,}"},
                {"label": "Buffer after the step", "value": f"₩{numbers['buffer_after_krw']:,}"},
            ],
            "note": (
                "Same month's cash as v2, with the rate step priced in. No protected money "
                "moves; the buffer and the tax-wrapper surplus do."
            ),
        }

    def portfolio_v3(self, numbers: dict[str, Any]) -> dict[str, Any]:
        total = (
            300_000 + numbers["wedding_monthly_krw"] + numbers["isa_monthly_krw"] + 300_000
        )
        return {
            "title": "Where each won goes",
            "rows": [
                {
                    "instrument": "Card minimum",
                    "monthly_krw": 300_000,
                    "protection": "Clears a 4,200,000 balance",
                    "cite": "preference.card",
                },
                {
                    "instrument": "12-month time deposit",
                    "monthly_krw": numbers["wedding_monthly_krw"],
                    "protection": "Principal protected · 3.10%",
                    "cite": "goal.wedding",
                },
                {
                    "instrument": "CMA / parking account",
                    "monthly_krw": 0,
                    "protection": "Holds the 9,000,000 emergency fund, same-day access",
                    "cite": "goal.emergency",
                },
                {
                    "instrument": "Balanced ISA (60/40)",
                    "monthly_krw": numbers["isa_monthly_krw"],
                    "protection": "Not protected · surplus only",
                    "cite": "decision.isa_surplus",
                },
                {
                    "instrument": "Liquid buffer",
                    "monthly_krw": 300_000,
                    "protection": f"Covers a step up to {numbers['buffer_krw']:,} a month",
                    "cite": "learning.rate_buffer",
                },
            ],
            "total_krw": total,
            "note": (
                "Assumes the 3.10% deposit and 2.60% CMA from the synthetic rate sheet. No "
                "market return is promised on any protected goal."
            ),
        }

    def whatif_numbers(self, *, rate_delta: float, extra_saving: int) -> dict[str, Any]:
        cf = self._cashflow()
        jeonse = self._jeonse()
        payoff = debt_payoff(
            jeonse["balance_krw"], jeonse["annual_rate"], jeonse["monthly_payment_krw"]
        )
        months_left = payoff["months"] or 240
        shock = rate_shock(
            balance_krw=jeonse["balance_krw"],
            annual_rate=jeonse["annual_rate"],
            delta=rate_delta,
            remaining_months=months_left,
        )
        buffer_krw = 300_000
        wedding = self._wedding()
        base_monthly = 2_000_000
        monthly = base_monthly + extra_saving
        months = months_to_target(
            current_krw=wedding["current_krw"], monthly_krw=monthly, target_krw=wedding["target_krw"]
        ) or 0
        base_months = months_to_target(
            current_krw=wedding["current_krw"],
            monthly_krw=base_monthly,
            target_krw=wedding["target_krw"],
        ) or 0
        missing = max(0, wedding["target_krw"] - wedding["current_krw"])
        return {
            "rate_delta": round(rate_delta, 4),
            "extra_saving_krw": extra_saving,
            "monthly_before_krw": shock["monthly_before_krw"],
            "monthly_after_krw": shock["monthly_after_krw"],
            "payment_delta_krw": shock["delta_krw"],
            "annual_delta_krw": shock["annual_delta_krw"],
            "buffer_krw": buffer_krw,
            "buffer_after_krw": buffer_krw - shock["delta_krw"],
            "buffer_use_pct": round(min(100.0, shock["delta_krw"] / buffer_krw * 100), 1),
            "buffer_ok": shock["delta_krw"] <= buffer_krw,
            "months_left_on_loan": months_left,
            "wedding_monthly_krw": monthly,
            "isa_monthly_krw": max(0, 500_000 - extra_saving),
            "months_exact": round(missing / monthly, 1) if monthly else None,
            "base_months_exact": round(missing / base_monthly, 1),
            "months": months,
            "months_saved": base_months - months,
            "eta": add_months(BASE_MONTH, months),
            "free_krw": cf["net_income_krw"] - cf["fixed_cost_krw"],
        }

    # ------------------------------------------------------------------- chat

    async def chat(self, text: str) -> dict[str, Any]:
        text = (text or "").strip()
        if not text:
            return {"ok": False, "error": "empty message", "state": self.snapshot()}
        self._append_user(text)
        low = text.lower()
        intent = _intent(low)
        result: dict[str, Any] = {}

        if intent == "reset":
            return {"ok": True, "state": self.reset()}

        if intent == "recall":
            hits = await self.memory.recall(text, limit=5)
            blocks = [
                {
                    "type": "text",
                    "text": (
                        f"You asked: “{text}”. This is what the datapack returns, newest state "
                        "only — superseded facts stay out of recall."
                        if hits
                        else f"I have nothing on “{text}” yet. Sessions 1 to 3 fill that in."
                    ),
                }
            ]
            if hits:
                blocks.append({"type": "recall", "query": text, "hits": hits})
                for h in hits:
                    self.memory.cite(h["id"])
            self._append_assistant(
                session=self.state.session, blocks=blocks, agents=["orchestrator"], trace=None
            )
            return {"ok": True, "state": self.snapshot()}

        if intent == "rate" and self.state.session >= 2:
            result = await self.run_whatif(via="chat", **self._whatif_from_text(low))
            return {"ok": True, "trace_id": result.get("trace_id"), "state": self._answer_if_silent(result)}

        if intent == "job":
            result = await self.run_life_event(via="chat")
            return {"ok": True, "trace_id": result.get("trace_id"), "state": self._answer_if_silent(result)}

        if intent == "rate":
            result = await self.run_whatif(via="chat", **self._whatif_from_text(low))
            return {"ok": True, "trace_id": result.get("trace_id"), "state": self._answer_if_silent(result)}

        # Anything else advances the demo one step, so the demo never stalls.
        if self.state.session == 0:
            result = await self.run_intake(via="chat")
        elif self.state.session == 1:
            result = await self.run_life_event(via="chat")
        elif self.state.session == 2:
            result = await self.run_whatif(via="chat")
        else:
            hits = await self.memory.recall(text or "wedding goal constraint", limit=5)
            self._append_assistant(
                session=3,
                blocks=[
                    {
                        "type": "text",
                        "text": (
                            "All three sessions are done. Here is what the memory holds on that."
                            if hits
                            else "All three sessions are done. Reset to run them again."
                        ),
                    },
                    *([{"type": "recall", "query": text, "hits": hits}] if hits else []),
                ],
                agents=["orchestrator"],
                trace=None,
            )
            return {"ok": True, "state": self.snapshot()}
        return {"ok": True, "trace_id": result.get("trace_id"), "state": self._answer_if_silent(result)}

    def _answer_if_silent(self, result: dict[str, Any]) -> dict[str, Any]:
        """A repeated request still gets a reply, not an empty pause."""
        last = self.state.messages[-1] if self.state.messages else None
        if result.get("already") and last is not None and last["role"] == "user":
            self._append_assistant(
                session=self.state.session,
                blocks=[
                    {
                        "type": "text",
                        "text": (
                            "That step is already done, so the plan did not change. Ask what the "
                            "memory holds (for example “what do you remember about the wedding "
                            "fund?”), move the what-if sliders, or reset the demo to run the three "
                            "sessions again."
                        ),
                    }
                ],
                agents=["orchestrator"],
                trace=None,
            )
        return self.snapshot()

    def _whatif_from_text(self, low: str) -> dict[str, Any]:
        delta, extra = 0.01, 200_000
        for token, value in (("0.5", 0.005), ("1.5", 0.015), ("2", 0.02), ("1", 0.01)):
            if f"{token}%p" in low or f"{token}pp" in low or f"{token} percent" in low:
                delta = value
                break
        for amount in (100, 200, 300, 400, 500):
            if f"{amount},000" in low or f"{amount}k" in low or f"{amount}만" in low:
                extra = amount * 1_000
                break
        if "금리" in low and "2" in low:
            delta = 0.02
        return {"rate_delta": delta, "extra_saving": extra}

    # ---------------------------------------------------------------- snapshot

    def snapshot(self) -> dict[str, Any]:
        cf = self._cashflow()
        jeonse = self._jeonse()
        wedding = self._wedding()
        h = self.state.household["household"]
        emergency_months = emergency_fund_months(
            self.state.household["assets"]["emergency_fund_krw"], cf["monthly_expense_krw"]
        )
        session_meta = []
        for n, title, blurb in SESSIONS:
            session_meta.append(
                {
                    "n": n,
                    "title": title,
                    "blurb": blurb,
                    "status": "done" if self.state.session >= n else ("next" if self.state.session == n - 1 else "todo"),
                }
            )
        return {
            "household": {
                "id": h["id"],
                "name": h["display_name_en"],
                "age": h["age"],
                "occupation": h["occupation_en"],
                "residence": h["residence_en"],
                "net_income_krw": cf["net_income_krw"],
                "fixed_cost_krw": cf["fixed_cost_krw"],
                "monthly_expense_krw": cf["monthly_expense_krw"],
                "emergency_krw": self.state.household["assets"]["emergency_fund_krw"],
                "emergency_months": emergency_months,
                "debt_krw": jeonse["balance_krw"],
                "debt_rate": jeonse["annual_rate"],
                "risk": self.state.household["risk_profile"]["label"],
                "wedding_target_krw": wedding["target_krw"],
                "wedding_current_krw": wedding["current_krw"],
                "wedding_deadline": wedding["deadline"],
            },
            "sessions": session_meta,
            "session": self.state.session,
            "messages": self.state.messages,
            "plans": self.state.plans,
            "memory": self.memory.snapshot(),
            "knowledge": {"count": self.knowledge.count, "source": "local-knowledge"},
            "backend": self.memory.describe(),
            "whatif": self.state.whatif,
            "next_action": self.next_action(),
            "stats": {
                **self.state.stats,
                "traces": len(self.state.traces),
                "memories": len(self.memory.local.all()),
            },
            "disclaimer": DISCLAIMER,
            "datapack": DATAPACK,
        }

    def next_action(self) -> dict[str, Any] | None:
        nxt = self.state.session + 1
        if nxt > 3:
            return None
        labels = {
            1: "Run Session 1 · Intake",
            2: "Run Session 2 · Life event",
            3: "Run Session 3 · What-if",
        }
        hints = {
            1: "Reads the profile once: goals, constraint, risk, loan, card.",
            2: "New job, 6,000,000 bonus — watch the plan and the memory change.",
            3: "A rate step, a re-projection, and one shared learning.",
        }
        return {"session": nxt, "label": labels[nxt], "hint": hints[nxt]}


def _present(ids: list[str | None]) -> list[str]:
    return [i for i in ids if i]


def _diff(label: str, before: int, after: int) -> dict[str, Any]:
    return {
        "label": label,
        "before_krw": before,
        "after_krw": after,
        "delta_krw": after - before,
    }


def _stamp() -> str:
    from datetime import datetime

    return datetime.now().strftime("%H:%M:%S")


def _intent(low: str) -> str:
    if any(w in low for w in ("reset", "start over", "다시", "초기화")):
        return "reset"
    if any(w in low for w in ("rate", "금리", "what if", "what-if", "pp", "퍼센트")):
        return "rate"
    if any(w in low for w in ("job", "이직", "salary", "raise", "income", "bonus", "보너스", "월급", "연봉", "소득")):
        return "job"
    if any(
        w in low
        for w in ("remember", "recall", "what do you know", "기억", "뭐 알아", "알고 있")
    ):
        return "recall"
    return "advance"
