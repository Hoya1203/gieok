"""Seed the Meko datapacks and the initial memory for the Gieok demo.

What it does
  1. GET /health (no key) — prove the service is reachable
  2. Create datapacks `gieok-household-kim` and `gieok-household-lee` (409 = reuse)
  3. Save the household profile as an artifact and the rule cards as knowledge
  4. Try the initial memories (same facts Session 1 writes, so the portal and the
     demo UI agree)

Usage
  python scripts/seed_datapack.py [--dry-run]

Requires MEKO_API_KEY in the environment. Never prints the key.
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

from server.meko import MekoREST, MekoMCP, MekoError  # noqa: E402

DATAPACKS = {
    "gieok-household-kim": "Synthetic household: Kim Haneul (ContextCon demo)",
    "gieok-household-lee": "Synthetic household: Lee Doyun (shared-memory comparison)",
}

KNOWLEDGE_DIR = ROOT / "data" / "knowledge"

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


async def main(dry_run: bool) -> int:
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

    ids: dict[str, str] = {}
    existing = {d["datapack_name"]: d["datapack_id"] for d in await rest.list_datapacks(200)}
    for name, desc in DATAPACKS.items():
        if name in existing:
            ids[name] = existing[name]
            print(f"[2] reuse {name} -> {existing[name]}")
            continue
        if dry_run:
            print(f"[2] would create {name}")
            continue
        created = await rest.create_datapack(name, desc)
        ids[name] = created["datapack_id"]
        print(f"[2] created {name} -> {created['datapack_id']}")

    kim = ids.get("gieok-household-kim")
    if not kim or dry_run:
        print("[3] skipped (no datapack id / dry run)")
        return 0

    profile = json.loads((ROOT / "data" / "household_kim.json").read_text(encoding="utf-8"))
    art = await rest.put_artifact(
        kim, "household_kim.json", json.dumps(profile, ensure_ascii=False, indent=2).encode()
    )
    print(f"[3] artifact household_kim.json -> HTTP {art['status_code']}")

    for path in sorted(KNOWLEDGE_DIR.glob("*.md")):
        res = await rest.upload_document(kim, path.name, path.read_bytes(), "text/markdown")
        print(f"[4] knowledge {path.name} -> HTTP {res['status_code']}")

    mcp = MekoMCP(key)
    for text in SEED_MEMORIES:
        try:
            await mcp.memory_add(text, kim)
            print(f"[5] memory saved: {text[:32]}…")
        except MekoError as exc:
            print(f"[5] memory failed: {exc}", file=sys.stderr)
            break

    found = await mcp.memory_search("wedding principal constraint", kim, limit=3)
    print(f"[6] recall check: {json.dumps(found, ensure_ascii=False)[:400]}")
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    raise SystemExit(asyncio.run(main(args.dry_run)))
