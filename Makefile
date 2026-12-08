.PHONY: install test lint demo fetch bench report serve mcp

install:
	pip install -e ".[dev,web]"

test:
	pytest -q

lint:
	ruff check . && ruff format --check .

# Whole pipeline on fictional pages with canned replies: no network, no API keys.
demo:
	jsonld-bench fetch --manifest data/fixtures/fixtures.yaml --pages-dir results/demo/pages --raw-dir '' --force
	jsonld-bench run --models config/models.demo.yaml --pages-dir results/demo/pages \
		--runs-dir results/demo/runs --cache-dir results/demo/.cache
	jsonld-bench report --models config/models.demo.yaml --pages-dir results/demo/pages \
		--runs-dir results/demo/runs --out results/demo --label "demo: fictional pages, canned replies"

# The real benchmark: needs network and the API keys for the models enabled in config/models.yaml.
fetch:
	jsonld-bench fetch

bench: fetch
	jsonld-bench run
	jsonld-bench report

report:
	jsonld-bench report

# Schema Proof locally: the page, JSON API and MCP endpoint on http://localhost:8000
serve:
	uvicorn jsonld_bench.web.app:app --reload --port 8000

# The MCP server over stdio, as an MCP client would launch it
mcp:
	jsonld-bench-mcp
