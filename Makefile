.PHONY: install lint test cov api ui demo compare mcp docker
PY ?= python

install:
	$(PY) -m pip install -e ".[dev]"

lint:
	ruff check src tests scripts ui

test:
	pytest

cov:
	pytest --cov --cov-report=term-missing

api:
	uvicorn fintrust.api.main:app --reload --port 8000

ui:
	streamlit run ui/streamlit_app.py --server.port 8501

demo:
	$(PY) scripts/run_demo.py

compare:
	$(PY) scripts/compare_frameworks.py

mcp:
	$(PY) -m fintrust.mcp.server

docker:
	docker compose up --build
