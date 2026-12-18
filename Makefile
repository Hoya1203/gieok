.PHONY: install install-dev test dev health seed seed-dry verify compile reset

PORT ?= 8000

install:
	pip install -r requirements.txt

install-dev:
	pip install -r requirements-dev.txt
	playwright install chromium

test:
	python -m pytest -q

dev:
	uvicorn server.app:app --reload --port $(PORT)

health:
	curl -s localhost:$(PORT)/api/health

seed:
	python scripts/seed_datapack.py

seed-dry:
	python scripts/seed_datapack.py --dry-run

verify:
	python scripts/verify_demo.py --keep-assets

compile:
	python -m compileall -q server engine scripts

reset:
	curl -s -X POST localhost:$(PORT)/api/demo/reset > /dev/null && echo "demo reset"
