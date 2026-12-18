"""Gieok API — FastAPI shell around Meko and the deterministic planner.

Run: uvicorn server.app:app --reload  (then open http://localhost:8000)

Keys stay server-side; /api/health never echoes them.
The demo works with no MEKO_API_KEY: the memory layer falls back to the local
deterministic store and says so in every response.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from engine.plan import (
    allocate_monthly,
    debt_payoff,
    emergency_fund_months,
    rate_shock,
    required_saving_for_goal,
)
from server.demo import DISCLAIMER, GieokDemo
from server.meko import MekoError, MekoMCP, MekoREST
from server.memory import MemoryService

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"

try:  # optional: lets `cp .env.example .env` actually work
    from dotenv import load_dotenv

    load_dotenv(ROOT / ".env")
except ImportError:  # pragma: no cover - python-dotenv is in requirements
    pass

app = FastAPI(title="Gieok", version="0.3", description="The planner that remembers")
app.mount("/static", StaticFiles(directory=WEB), name="static")

_memory = MemoryService(api_key=os.getenv("MEKO_API_KEY", ""))
_demo = GieokDemo(_memory)


def _key() -> str:
    return os.getenv("MEKO_API_KEY", "")


# --------------------------------------------------------------------- pages


@app.get("/", include_in_schema=False)
async def index() -> FileResponse:
    return FileResponse(WEB / "index.html")


@app.get("/favicon.svg", include_in_schema=False)
async def favicon() -> FileResponse:
    return FileResponse(WEB / "favicon.svg")


# -------------------------------------------------------------------- health


@app.get("/api/health")
async def health(probe: bool = False) -> dict[str, Any]:
    """Service reachability + memory backend. No secrets echoed.

    The unauthenticated Meko probe costs a network round-trip, so it only runs when
    a key is configured or `?probe=true` is passed. Without a key the demo is fully
    local and does not need the network at all.
    """
    out: dict[str, Any] = {
        "service": "ok",
        "version": app.version,
        "memory": _memory.describe(),
        "demo_session": _demo.state.session,
        "disclaimer": DISCLAIMER,
    }
    if not _key():
        out["meko"] = {
            "configured": False,
            "probe": "skipped",
            "note": "MEKO_API_KEY not set — local memory fallback is active.",
        }
        return out

    rest = MekoREST(_key())
    if probe:
        out["meko_unauthenticated"] = await rest.health()
    out["meko"] = {
        "configured": True,
        "datapack": _memory.datapack_id or "unresolved (seed or first write resolves it)",
        "label": _memory.describe()["label"],
    }
    return out


# ---------------------------------------------------------------- demo routes


@app.get("/api/demo/state")
async def demo_state() -> dict[str, Any]:
    return _demo.snapshot()


class ChatIn(BaseModel):
    text: str = Field(min_length=1, max_length=600)


@app.post("/api/demo/chat")
async def demo_chat(body: ChatIn) -> dict[str, Any]:
    return await _demo.chat(body.text)


class WhatIfIn(BaseModel):
    rate_delta: float = Field(default=0.01, ge=0, le=0.03)
    extra_saving: int = Field(default=200_000, ge=0, le=500_000)


@app.post("/api/demo/whatif")
async def demo_whatif(body: WhatIfIn) -> dict[str, Any]:
    numbers = _demo.whatif_numbers(rate_delta=body.rate_delta, extra_saving=body.extra_saving)
    _demo.state.whatif = numbers
    return {
        "ok": True,
        "whatif": numbers,
        "plan": _demo.plan_v3(numbers, body.rate_delta),
        "portfolio": _demo.portfolio_v3(numbers),
        "disclaimer": DISCLAIMER,
    }


@app.post("/api/demo/session/{number}")
async def demo_session(number: int) -> dict[str, Any]:
    if number == 1:
        return await _demo.run_intake()
    if number == 2:
        return await _demo.run_life_event()
    if number == 3:
        return await _demo.run_whatif()
    raise HTTPException(status_code=404, detail="session must be 1, 2 or 3")


@app.post("/api/demo/reset")
async def demo_reset() -> dict[str, Any]:
    return {"ok": True, "state": _demo.reset()}


@app.get("/api/demo/trace/{trace_id}")
async def demo_trace(trace_id: str) -> JSONResponse:
    trace = _demo.state.traces.get(trace_id)
    if trace is None:
        raise HTTPException(status_code=404, detail="unknown trace id")
    return JSONResponse(trace)


# ------------------------------------------------- existing planner endpoints


class AllocationIn(BaseModel):
    net_income_krw: int = Field(gt=0)
    fixed_cost_krw: int = Field(ge=0)
    card_minimum_krw: int = Field(ge=0, default=0)
    emergency_krw: int = Field(ge=0, default=0)
    monthly_expense_krw: int = Field(gt=0)
    emergency_target_months: float = Field(gt=0, default=6)
    high_interest_balance_krw: int = Field(ge=0, default=0)
    high_interest_rate: float = Field(ge=0, default=0)
    goal_target_krw: int = Field(ge=0, default=0)
    goal_months_left: int = Field(gt=0, default=36)


@app.post("/api/plan/allocate")
async def plan_allocate(body: AllocationIn) -> dict[str, Any]:
    try:
        alloc = allocate_monthly(**body.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {
        "allocation": alloc.__dict__,
        "emergency_months": emergency_fund_months(body.emergency_krw, body.monthly_expense_krw),
        "goal_monthly_needed": required_saving_for_goal(
            target_krw=body.goal_target_krw, months_left=body.goal_months_left
        ),
        "disclaimer": DISCLAIMER,
    }


class DebtIn(BaseModel):
    balance_krw: int = Field(gt=0)
    annual_rate: float = Field(ge=0)
    monthly_payment_krw: int = Field(gt=0)
    shock_delta: float = Field(default=0.01, ge=0)


@app.post("/api/plan/debt")
async def plan_debt(body: DebtIn) -> dict[str, Any]:
    payoff = debt_payoff(body.balance_krw, body.annual_rate, body.monthly_payment_krw)
    months = payoff.get("months") or 12
    shock = rate_shock(
        balance_krw=body.balance_krw,
        annual_rate=body.annual_rate,
        delta=body.shock_delta,
        remaining_months=months,
    )
    return {"payoff": payoff, "rate_shock": shock, "disclaimer": DISCLAIMER}


class MemoryIn(BaseModel):
    text: str = Field(min_length=3)
    datapack_id: str
    agent_id: str | None = None


@app.post("/api/memory")
async def add_memory(body: MemoryIn) -> dict[str, Any]:
    if not _key():
        raise HTTPException(status_code=503, detail="MEKO_API_KEY not set")
    mcp = MekoMCP(_key())
    try:
        conv = await mcp.conversation_for(agent_id="gieok_api", title="Gieok · API")
        res = await mcp.memory_add(
            body.text,
            body.datapack_id,
            agent_id=body.agent_id or "gieok_planner",
            conversation_id=conv,
        )
    except MekoError as exc:
        raise HTTPException(status_code=502, detail=str(exc)[:300]) from exc
    return {"saved": True, "meko": res}


class SearchIn(BaseModel):
    query: str = Field(min_length=2)
    datapack_id: str
    limit: int = Field(default=8, ge=1, le=20)
    mode: str = Field(default="context", pattern="^(context|memory)$")


@app.post("/api/search")
async def search(body: SearchIn) -> dict[str, Any]:
    if not _key():
        raise HTTPException(status_code=503, detail="MEKO_API_KEY not set")
    mcp = MekoMCP(_key())
    try:
        conv = await mcp.conversation_for(agent_id="gieok_api", title="Gieok · API")
        if body.mode == "memory":
            res = await mcp.memory_search(
                body.query, body.datapack_id, limit=body.limit, conversation_id=conv
            )
        else:
            res = await mcp.call_tool(
                "context_search",
                {
                    "query": body.query,
                    "datapack_id": body.datapack_id,
                    "limit": body.limit,
                    "conversation_id": conv,
                },
            )
    except MekoError as exc:
        raise HTTPException(status_code=502, detail=str(exc)[:300]) from exc
    return {"mode": body.mode, "meko": res}
