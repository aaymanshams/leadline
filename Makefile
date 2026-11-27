PY ?= .venv/bin/python

.PHONY: install test qa qa-live up down load latency run

install:            ## local virtualenv + deps
	python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt

run:                ## API locally on :8000 (SQLite, mock LLM unless LLM_MODE=claude)
	.venv/bin/uvicorn app.main:app --reload --port 8000

test:               ## unit + API tests
	$(PY) -m pytest -q

qa:                 ## 41 scripted conversations, offline mock LLM (free, CI)
	$(PY) -m qa.run --mode mock --min-success 0.95

qa-live:            ## same scenarios against Claude + LLM judge (needs ANTHROPIC_API_KEY)
	$(PY) -m qa.run --mode claude

up:                 ## Postgres+pgvector, mock CRM, API
	docker compose up --build -d

down:
	docker compose down

load:               ## 2-minute headless load test against :8000, CSVs in loadtest/results/
	mkdir -p loadtest/results && .venv/bin/locust -f loadtest/locustfile.py --host http://localhost:8000 \
	  --headless -u 50 -r 10 -t 2m --csv loadtest/results/run --only-summary

latency:            ## p50/p95 per stage from the turns table (last 60 min)
	$(PY) -m scripts.latency_report --minutes 60
