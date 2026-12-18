"""Seed the Meko datapack for the Gieok demo, over the real Meko Cloud API.

What it does (all verified against the live API on 2026-12-18)
  1. open one Meko conversation for the seeder (`conversation_create`)
  2. list datapacks, create `gieok-household-kim` if missing
  3. store the household profile as an artifact (`artifact_put`)
  4. upload the five rule cards into the knowledge base (`knowledgebase_upload_document`)
  5. write the eight facts Session 1 writes (`memory_add`)
  6. read one back with `memory_search` and print what Meko returned

Usage
  MEKO_API_KEY=... python scripts/seed_datapack.py [--dry-run]

The key is read from the environment and never printed.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from server.meko import MekoMCP, MekoREST, MekoError  # noqa: E402

DATAPACK = "gieok-household-kim"
DATAPACK_DESC = "Synthetic household: Kim Haneul (ContextCon 2026 demo)"
AGENT = "gieok_planner"

KNOWLEDGE_DIR = ROOT / "data" / "knowledge"
PROFILE = ROOT / "data" / "household_kim.json"

SEED_MEMORIES = [
    "Wedding fund: KRW 20,000,000 target by 2029-12, KRW 2,000,000 already saved. Principal loss is not allowed.",
    "Emergency fund target: 6 months of living costs, KRW 9,000,000. It holds KRW 3,000,000 today, so 2.0 months are covered.",
    "Wedding money must never take a principal loss: deposits and principal-protected products only.",
    "Risk profile is conservative. The floating-rate jeonse loan makes this household sensitive to rate steps.",
    "Take-home pay is KRW 3,200,000 a month.",
    "Jeonse deposit loan: KRW 80,000,000 at 3.50% floating, KRW 430,000 a month.",
    "Card balance KRW 4,200,000; minimum payment KRW 300,000 a month.",
    "Decided 2026-11-02: fill the emergency fund before raising wedding saving.",
]


async def main(dry_run: bool, args_with_memories: bool = False) -> int:
    key = os.getenv("MEKO_API_KEY", "")
    if not key:
        print("MEKO_API_KEY is not set", file=sys.stderr)
        return 2

    rest = MekoREST(key)
    health = await rest.health()
    print(f"[1] health: {health['status_code']}")
    if health["status_code"] != 200:
        print(f"    body: {health['body']}", file=sys.stderr)
        return 3

    mcp = MekoMCP(key)
    conv = await mcp.conversation_for(agent_id="gieok_seed", title="Gieok · seed")
    print(f"[2] conversation: {conv}")

    packs = await mcp.list_datapacks(conv)
    names = {p.get("datapack_name") or p.get("name"): p.get("datapack_id") for p in packs}
    datapack_id = names.get(DATAPACK)
    if datapack_id:
        print(f"[3] datapack exists: {DATAPACK} -> {datapack_id}")
    elif dry_run:
        print(f"[3] dry run: would create {DATAPACK}")
        return 0
    else:
        created = await mcp.create_datapack(DATAPACK, DATAPACK_DESC, conversation_id=conv)
        datapack_id = created.get("datapack_id")
        print(f"[3] created {DATAPACK} -> {datapack_id}")
    if not datapack_id:
        return 4

    if dry_run:
        print("[4] dry run: would upload profile, rule cards and 8 memories")
        return 0

    artifact = await mcp.artifact_put(
        PROFILE.name,
        PROFILE.read_bytes(),
        datapack_id=datapack_id,
        conversation_id=conv,
        content_type="application/json",
    )
    print(f"[4] artifact {PROFILE.name}: {json.dumps(artifact, ensure_ascii=False)[:200]}")

    for path in sorted(KNOWLEDGE_DIR.glob("*.md")):
        res = await mcp.upload_knowledge(
            path.name, path.read_bytes(), datapack_id=datapack_id, conversation_id=conv
        )
        print(f"[5] knowledge {path.name}: {json.dumps(res, ensure_ascii=False)[:160]}")

    written = 0
    if args_with_memories:
        for text in SEED_MEMORIES:
            res = await mcp.memory_add(text, datapack_id, agent_id=AGENT, conversation_id=conv)
            ids = [r.get("id") for r in (res.get("results") or []) if isinstance(r, dict)]
            written += 1 if ids else 0
            print(f"[6] memory {written}/{len(SEED_MEMORIES)}: {ids[0] if ids else res}")
        print(f"[6] wrote {written} of {len(SEED_MEMORIES)} memories")
    else:
        print(
            "[6] memories: skipped — the demo writes them itself when you click Run Session 1 "
            "(--with-memories seeds the same facts up front)"
        )

    found = await mcp.memory_search(
        "when must the wedding fund reach its target", datapack_id, limit=3, conversation_id=conv
    )
    print(f"[7] recall check: {json.dumps(found, ensure_ascii=False)[:400]}")
    print(f"\ndatapack_id={datapack_id}")
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument(
        "--with-memories",
        action="store_true",
        help="also write the eight Session 1 facts now (the demo writes them when it runs)",
    )
    args = parser.parse_args()
    try:
        raise SystemExit(asyncio.run(main(args.dry_run, args.with_memories)))
    except MekoError as exc:
        print(f"Meko error: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc
