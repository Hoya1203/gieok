# Deploying Gieok (one page, one free service)

Gieok is a FastAPI server that also serves the static UI, so it needs a host that
runs a process — Cloudflare Pages alone cannot do it.

## Render, free plan

1. Open <https://dashboard.render.com/blueprints> → **New Blueprint Instance** →
   pick `Hoya1203/gieok`. `render.yaml` already describes the service (Python
   3.12, `uvicorn server.app:app`, health check at `/api/health`).
2. In the service's **Environment**, add `MEKO_API_KEY` (Meko Cloud → Settings →
   API Keys). Leave `GIE0K_DATAPACK` as is.
3. First deploy takes ~3 minutes on the free plan; the service sleeps after 15
   minutes idle, so open the URL a minute before the demo (a cold start costs ~30s).

Verify after deploy:

```bash
curl -s https://<service>.onrender.com/api/health
# {"service":"ok", ... "memory":{"backend":"meko","datapack":"<uuid>"} ...}
```

## What the judge needs to see

- `/` — the demo UI. Click **Run Session 1 → 2 → 3**; the memory panel on the
  right is what Meko returns, not a mock.
- The badge at the top says `Meko memory · live` when the key is set. If it says
  `local memory fallback`, the key is missing on the host (the demo still works —
  it just runs on the deterministic local store).

## Notes

- Free plan limits: one instance, 512 MB, sleeps when idle. That is enough for a
  judge clicking through three sessions.
- Nothing here writes files; the only state is the Meko datapack.
