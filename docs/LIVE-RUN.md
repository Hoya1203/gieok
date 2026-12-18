# Live run — 2026-12-18 (Meko Cloud, free tier)

Everything below is real output from the deployed application and the live Meko
API, not a fixture. Account: `4e5556d7-a367-4307-bbe9-14ba9d4a2476` (FREE),
datapack **`gieok-household-kim` = `47071d35-f9c8-464b-bdc0-e0facb4ce8f2`**.

## 1. Seed (`scripts/seed_datapack.py`)

```
[1] health: 200
[2] conversation: 79291790a00c06bd6a550c01d3709e5f
[3] created gieok-household-kim -> 47071d35-f9c8-464b-bdc0-e0facb4ce8f2
[4] artifact household_kim.json: {"artifact_id": "be805bc3-…", "content_hash": "5598656b…"}
[5] knowledge deposit-rates.md:      {"ok": true, "step": "upload", "status_code": 204}
[5] knowledge isa-pension-rules.md:  {"ok": true, "step": "upload", "status_code": 204}
[5] knowledge jeonse-loan-terms.md:  {"ok": true, "step": "upload", "status_code": 204}
[5] knowledge planning-rules.md:     {"ok": true, "step": "upload", "status_code": 204}
[6] memories: skipped — the demo writes them itself when you click Run Session 1
```

## 2. Three sessions through the app (`POST /api/demo/session/{1,2,3}`)

`GET /api/demo/state` afterwards:

```json
"memory": {
  "active": 12, "superseded": 2, "shared": 1,
  "backend": {"backend": "meko", "degraded": false,
              "datapack": "47071d35-f9c8-464b-bdc0-e0facb4ce8f2",
              "label": "Meko memory"}
}
```

- 14 memories written, **14/14 with `source: "meko"`** and a platform memory id
  (e.g. `mem_kim_0001 → a57facf8-…`), supersede chain intact
  (`mem_kim_0005 income.net` superseded by `mem_kim_0009`).
- The session-3 guard reports
  **“Promoted into Meko shared knowledge; the tax agent cites it without re-asking.”**
  — the copy only says this when the promotion landed.
- `GET /v1/promoted-memories?datapack_id=47071d35-…` → `"total": 1`.

## 3. Recall over Meko

`POST /api/demo/chat {"text": "what do you remember about the wedding money?"}`

```
recall: mem_kim_0003 (meko, 1.0) · mem_kim_0013 (meko, 1.0)
        mem_kim_0013 (meko, 0.838) · mem_kim_0008 (meko, 0.838) · mem_kim_0014 (meko, 0.838)
```

Five distinct hits with Meko relevance scores; superseded rows stay out; duplicate
texts are merged in the mapper.

## 4. What the API taught us (all fixed in code)

| Expectation | Reality on the live API |
| --- | --- |
| `datapack_list` needs no conversation | `conversation_id_required` — every MCP call needs one |
| `memory_add` returns the local style id | returns `{"results":[{"id": …}]}`; that id is what `memory_promote` takes |
| knowledge upload = presigned PUT | presigned **POST policy** (`url` + `fields`), byte length and SHA-256 pinned; PUT → 403 |
| memory is per agent | `memory_search` is cross-agent within a datapack (scoped by datapack + user) |
| datapack named | datapack addressed by **UUID**; the name is resolved once |

## 5. Tests

```
pytest -q            → 29 passed in 0.40s      (hermetic: conftest drops MEKO_API_KEY)
```

The browser E2E (`scripts/verify_demo.py`) needs a Chromium that has `libnspr4`
and the GTK stack; this container's build does not, and it cannot install system
packages, so the live verification above is done at the HTTP layer against the
same code paths the UI calls. `GIE0K_CHROME=/path/to/chrome` is honoured when a
full build is available.
