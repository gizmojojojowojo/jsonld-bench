.PHONY: install test lint demo fetch bench report

install:
	pip install -e ".[dev]"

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
