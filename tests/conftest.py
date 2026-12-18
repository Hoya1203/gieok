"""Tests are hermetic: they must never touch the live Meko account.

`server.app` builds its MemoryService at import time from `MEKO_API_KEY`. When a
developer exports a real key in the same shell, that would make every test write
memories into the demo datapack (and take two minutes instead of two seconds).
This conftest removes the key before the app is imported, so the suite always
runs the deterministic local path. The live Meko path is covered by
`scripts/verify_demo.py` (run it with the key yourself) and by
`scripts/seed_datapack.py`.
"""

import os

os.environ.pop("MEKO_API_KEY", None)
os.environ.pop("GIE0K_DATAPACK_ID", None)
