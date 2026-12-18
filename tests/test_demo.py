"""Demo behaviour: memory, projections, the three sessions, and the API surface.

The numbers asserted here are the numbers the UI shows, so a change in the planner
cannot silently change the story the judge is told.
"""

from __future__ import annotations

import asyncio

import pytest
from fastapi.testclient import TestClient

from engine.projection import add_months, month_label, months_between, months_to_target
from server.app import app
from server.knowledge import KnowledgeBase
from server.memory import LocalMemory


@pytest.fixture()
def client():
    with TestClient(app) as c:
        c.post("/api/demo/reset")
        yield c
        c.post("/api/demo/reset")


# ------------------------------------------------------------------ memory


def test_memory_supersedes_by_key_and_keeps_history():
    mem = LocalMemory()
    first = mem.add(
        key="income.net", text="Take-home pay KRW 3,200,000.", kind="fact",
        agent="budget-agent", session=1, turn="intake",
    )
    second = mem.add(
        key="income.net", text="Take-home pay KRW 4,200,000.", kind="fact",
        agent="budget-agent", session=2, turn="life_event",
    )
    assert second.supersedes == first.id
    assert first.status == "superseded"
    assert first.superseded_by == second.id
    assert mem.by_key("income.net").text.startswith("Take-home pay KRW 4,200,000")
    # recall returns the current fact only
    hits = mem.search("take-home income", limit=5)
    assert [h["id"] for h in hits] == [second.id]


def test_memory_search_scores_and_orders():
    mem = LocalMemory()
    mem.add(key="goal.wedding", text="Wedding fund KRW 20,000,000, principal loss not allowed.", kind="goal", agent="savings-agent", session=1, turn="intake")
    mem.add(key="debt.jeonse", text="Jeonse loan KRW 80,000,000 at 3.50% floating.", kind="fact", agent="debt-agent", session=1, turn="intake")
    hits = mem.search("wedding principal", limit=5)
    assert hits[0]["kind"] == "goal"
    assert 0 < hits[0]["score"] <= 1
    assert all(h["id"] != "mem_kim_0002" for h in hits)


def test_memory_promote_marks_shared():
    mem = LocalMemory()
    item = mem.add(key="learning.rate_buffer", text="Buffer absorbs a rate step.", kind="learning", agent="critic-agent", session=3, turn="what_if")
    assert mem.promote(item.id).shared is True


def test_unknown_memory_kind_is_rejected():
    mem = LocalMemory()
    with pytest.raises(ValueError):
        mem.add(key="x", text="x", kind="vibes", agent="a", session=1, turn="t")


class _BrokenMeko:
    """A key is configured but Meko refuses — the demo must keep working."""

    async def memory_add(self, *a, **kw):
        raise RuntimeError("401 invalid token")

    async def memory_search(self, *a, **kw):
        raise RuntimeError("401 invalid token")


def test_memory_service_degrades_to_local_when_meko_fails():
    asyncio.run(_degraded_memory_case())


async def _degraded_memory_case() -> None:
    from server.memory import MemoryService

    svc = MemoryService(api_key="mko_tkn_fake", meko=_BrokenMeko())
    svc.bind("gieok-household-kim")
    item = await svc.remember(
        key="goal.wedding",
        text="Wedding fund KRW 20,000,000, no principal loss.",
        kind="goal",
        agent="savings-agent",
        session=1,
        turn="intake",
    )
    # One dropped Meko call falls back for that write but does not give up on Meko.
    assert item.source == "local"
    assert svc.degraded is False
    assert svc.describe()["label"] == "Meko memory"
    # Two in a row is a pattern: now the badge tells the truth and recall is local.
    await svc.remember(
        key="goal.emergency",
        text="Emergency fund target KRW 9,000,000.",
        kind="goal",
        agent="budget-agent",
        session=1,
        turn="intake",
    )
    assert svc.degraded is True
    assert svc.describe()["label"] == "Local fallback memory"
    hits = await svc.recall("wedding principal", limit=3)
    assert hits and hits[0]["id"] == item.id


# -------------------------------------------------------------- projections


def test_projection_helpers():
    assert months_to_target(current_krw=3_000_000, monthly_krw=1_800_000, target_krw=9_000_000) == 4
    assert months_to_target(current_krw=9_000_000, monthly_krw=1_800_000, target_krw=9_000_000) == 0
    assert months_to_target(current_krw=0, monthly_krw=0, target_krw=100) is None
    assert add_months("2026-12", 4) == "2027-04"
    assert add_months("2026-12", 16) == "2028-04"
    assert add_months("2026-12", -1) == "2026-11"
    assert month_label("2027-09") == "Sep 2027"
    assert months_between("2028-04", "2029-12") == 20


# ---------------------------------------------------------------- knowledge


def test_knowledge_base_finds_the_wedding_rule_card():
    kb = KnowledgeBase()
    assert kb.count >= 4
    hits = kb.search("wedding fund principal loss", limit=2)
    assert hits and hits[0]["id"].startswith("kb_")
    assert "principal" in hits[0]["excerpt"].lower()


# -------------------------------------------------------------------- api


def test_state_without_key_uses_local_memory(client):
    state = client.get("/api/demo/state").json()
    assert state["backend"]["backend"] == "local"
    assert state["session"] == 0
    assert state["next_action"]["session"] == 1
    assert state["memory"]["active"] == 0
    assert state["disclaimer"].startswith("Synthetic data")


def test_health_never_probes_meko_without_a_key(client):
    body = client.get("/api/health").json()
    assert body["service"] == "ok"
    assert body["memory"]["backend"] == "local"
    assert body["meko"]["probe"] == "skipped"
    assert "meko_token" not in str(body).lower()


def test_session_one_builds_plan_v1_and_writes_eight_facts(client):
    res = client.post("/api/demo/session/1").json()
    state = res["state"]
    assert state["session"] == 1
    plan = [b for b in state["messages"][-1]["blocks"] if b["type"] == "plan"][0]["plan"]
    assert plan["version"] == "v1"
    amounts = {r["bucket"]: r["amount_krw"] for r in plan["rows"]}
    assert amounts == {"card": 300_000, "emergency": 1_800_000, "wedding": 0, "buffer": 0}
    assert plan["total_krw"] == 2_100_000
    assert plan["steady"]["total_krw"] == 2_100_000
    timeline = {t["label"]: t["value"] for t in plan["timeline"]}
    assert timeline["Emergency fund, 6 months"] == "Apr 2027"
    assert timeline["Wedding fund, ₩20,000,000"] == "Apr 2028"
    assert timeline["Margin"] == "20 months early"
    assert state["memory"]["active"] == 8
    assert state["stats"]["traces"] == 1


def test_session_two_supersedes_income_and_catches_the_isa_breach(client):
    client.post("/api/demo/session/1")
    state = client.post("/api/demo/session/2").json()["state"]
    assert state["session"] == 2
    msg = state["messages"][-1]
    plan = [b for b in msg["blocks"] if b["type"] == "plan"][0]["plan"]
    assert plan["version"] == "v2"
    assert plan["total_krw"] == 3_100_000 == plan["free_krw"]
    diff = [b for b in msg["blocks"] if b["type"] == "diff"][0]["diff"]
    assert {r["label"]: r["delta_krw"] for r in diff["rows"]}["Emergency fund"] == -1_800_000
    guards = [b for b in msg["blocks"] if b["type"] == "guards"][0]
    caught = [g for g in guards["items"] if g["status"] == "caught"]
    assert caught and "ISA" in caught[0]["detail"]
    assert state["memory"]["superseded"] == 2
    income = [m for m in state["memory"]["items"] if m["key"] == "income.net"]
    assert len(income) == 2 and income[0]["status"] == "superseded"
    assert state["household"]["net_income_krw"] == 4_200_000
    assert state["household"]["emergency_months"] == 6.0


def test_session_three_prices_the_rate_step_and_promotes_a_learning(client):
    client.post("/api/demo/session/1")
    client.post("/api/demo/session/2")
    state = client.post("/api/demo/session/3").json()["state"]
    assert state["session"] == 3
    w = state["whatif"]
    assert w["payment_delta_krw"] == 43_133
    assert w["annual_delta_krw"] == 517_596
    assert w["buffer_ok"] is True
    assert w["eta"] == "2027-09"
    assert state["memory"]["shared"] == 1
    msg = state["messages"][-1]
    reuse = [b for b in msg["blocks"] if b["type"] == "reuse"][0]["reuse"]
    assert reuse["agent"] == "tax-agent"
    assert reuse["memory_id"] in [m["id"] for m in state["memory"]["items"] if m["shared"]]


def test_sessions_are_idempotent_and_ordered(client):
    first = client.post("/api/demo/session/2").json()
    # session 2 pulls session 1 in first, then runs itself
    assert first["state"]["session"] == 2
    again = client.post("/api/demo/session/2").json()
    assert again.get("already") is True
    assert again["state"]["session"] == 2
    assert len(again["state"]["plans"]) == 2


def test_whatif_endpoint_recomputes_on_slider_input(client):
    client.post("/api/demo/session/1")
    client.post("/api/demo/session/2")
    hot = client.post("/api/demo/whatif", json={"rate_delta": 0.02, "extra_saving": 400_000}).json()["whatif"]
    assert hot["payment_delta_krw"] == 88_506
    assert hot["wedding_monthly_krw"] == 2_400_000
    assert hot["isa_monthly_krw"] == 100_000
    assert hot["buffer_use_pct"] == 29.5
    assert hot["months"] < 9
    # plan total never exceeds the 3,100,000 of free cash
    assert 300_000 + hot["wedding_monthly_krw"] + hot["isa_monthly_krw"] + 300_000 == 3_100_000


def test_chat_routes_free_text_to_the_next_session(client):
    state = client.post("/api/demo/chat", json={"text": "I changed jobs, take-home is 4.2M now"}).json()["state"]
    assert state["session"] == 2
    user = [m for m in state["messages"] if m["role"] == "user"]
    assert user and user[-1]["text"].startswith("I changed jobs")
    # the reply follows the user's line, not before it
    assert state["messages"].index(user[-1]) < len(state["messages"]) - 1


def test_chat_recall_answers_from_memory(client):
    client.post("/api/demo/session/1")
    state = client.post("/api/demo/chat", json={"text": "what do you remember about the wedding fund?"}).json()["state"]
    hits = [b for b in state["messages"][-1]["blocks"] if b["type"] == "recall"][0]["hits"]
    assert hits
    assert any("wedding" in h["text"].lower() for h in hits)


def test_repeated_request_still_gets_an_answer(client):
    client.post("/api/demo/session/1")
    client.post("/api/demo/session/2")
    client.post("/api/demo/session/3")
    state = client.post("/api/demo/chat", json={"text": "I changed jobs again"}).json()["state"]
    last = state["messages"][-1]
    assert last["role"] == "assistant"
    assert "already done" in last["blocks"][0]["text"]


def test_trace_endpoint_returns_explainability_schema(client):
    client.post("/api/demo/session/1")
    state = client.get("/api/demo/state").json()
    trace_id = state["messages"][-1]["trace_id"]
    trace = client.get(f"/api/demo/trace/{trace_id}").json()
    for field in ("recommendation", "because", "trace_id", "tokens", "guards"):
        assert field in trace
    assert trace["tokens"]["estimated"] is True
    assert trace["guards"]["checked_by"] == "critic-agent"
    assert all(b["type"] in ("memory", "knowledge") for b in trace["because"])
    assert client.get("/api/demo/trace/trc_nope").status_code == 404


def test_reset_clears_plans_and_memory(client):
    client.post("/api/demo/session/1")
    state = client.post("/api/demo/reset").json()["state"]
    assert state["session"] == 0
    assert state["plans"] == []
    assert state["memory"]["items"] == []


def test_index_and_static_assets_are_served(client):
    page = client.get("/")
    assert page.status_code == 200
    assert "Gieok" in page.text
    assert "Not financial advice" in page.text
    assert client.get("/static/styles.css").status_code == 200
    assert client.get("/static/app.js").status_code == 200
    assert client.get("/favicon.svg").status_code == 200


def test_plan_endpoints_still_work(client):
    res = client.post(
        "/api/plan/allocate",
        json={
            "net_income_krw": 3_200_000,
            "fixed_cost_krw": 1_100_000,
            "card_minimum_krw": 300_000,
            "emergency_krw": 3_000_000,
            "monthly_expense_krw": 1_500_000,
            "goal_target_krw": 18_000_000,
            "goal_months_left": 36,
        },
    )
    assert res.status_code == 200
    assert res.json()["allocation"]["emergency_topup"] == 1_800_000
    bad = client.post(
        "/api/plan/debt",
        json={"balance_krw": 0, "annual_rate": 0.04, "monthly_payment_krw": 1000},
    )
    assert bad.status_code == 422
