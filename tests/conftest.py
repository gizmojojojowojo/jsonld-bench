from __future__ import annotations

from pathlib import Path

import pytest

from jsonld_bench.checks.faithfulness import SourceIndex
from jsonld_bench.dataset import load_manifest
from jsonld_bench.extract import extract, model_input

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "data" / "fixtures"


@pytest.fixture(scope="session")
def fixture_docs() -> dict[str, dict]:
    docs = {}
    for spec in load_manifest(FIXTURES / "fixtures.yaml"):
        doc = extract(spec.html_file.read_text(encoding="utf-8"), spec.url)
        doc.update({"id": spec.id, "vertical": spec.vertical, "category": spec.category})
        docs[spec.id] = doc
    return docs


def source_for(doc: dict) -> SourceIndex:
    return SourceIndex.build(model_input(doc), doc["url"], doc.get("images", []))


def make_source(text: str, url: str = "https://shop.example/p/1", images: list[str] | None = None) -> SourceIndex:
    return SourceIndex.build(text, url, images or [])
