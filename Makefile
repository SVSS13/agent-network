PYTHON := $(shell command -v python3.13 || command -v python3.12 || command -v python3)
VENV_BIN := .venv/bin
COMPOSE := $(shell docker compose version >/dev/null 2>&1 && echo "docker compose" || echo "docker-compose")

.PHONY: setup up down seed api worker agents web eval review-labels heldout eval-heldout bench test check-env route-all

setup:
	$(PYTHON) -m venv .venv
	$(VENV_BIN)/pip install --upgrade pip
	if [ -f requirements.txt ]; then \
		$(VENV_BIN)/pip install -r requirements.txt; \
	else \
		$(VENV_BIN)/pip install fastapi "uvicorn[standard]" pydantic pydantic-settings sqlalchemy "psycopg[binary]" pgvector redis httpx google-genai rapidfuzz pyyaml numpy pytest pytest-asyncio && $(VENV_BIN)/pip freeze > requirements.txt; \
	fi
	if [ -f frontend/package.json ]; then cd frontend && npm install; fi

up:
	$(COMPOSE) up -d

down:
	$(COMPOSE) down

seed:
	$(VENV_BIN)/python scripts/seed.py

api:
	$(VENV_BIN)/uvicorn app.main:app --reload --port 8000

worker:
	$(VENV_BIN)/python -m app.workers.fanout

agents:
	$(VENV_BIN)/python scripts/simulated_agents.py

web:
	cd frontend && npm run dev

eval:
	$(VENV_BIN)/python scripts/eval.py

review-labels:
	$(VENV_BIN)/python scripts/review_labels.py

heldout:
	$(VENV_BIN)/python scripts/create_heldout.py

eval-heldout:
	$(VENV_BIN)/python scripts/eval_heldout.py

bench:
	$(VENV_BIN)/python scripts/bench_retrieval.py

test:
	$(VENV_BIN)/pytest

route-all:
	$(VENV_BIN)/python scripts/route_all.py

check-env:
	$(VENV_BIN)/python scripts/check_env.py
