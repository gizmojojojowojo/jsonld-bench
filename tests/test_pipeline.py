"""End to end on the fixture pages with the two canned demo models (no network, no keys)."""

import json

from jsonld_bench.cli import main
from jsonld_bench.providers import CachedProvider, MockProvider

from .conftest import FIXTURES, ROOT


def test_demo_pipeline(tmp_path):
    pages, runs, out, cache = tmp_path / "pages", tmp_path / "runs", tmp_path / "out", tmp_path / "cache"
    models = str(ROOT / "config" / "models.demo.yaml")
    assert (
        main(["fetch", "--manifest", str(FIXTURES / "fixtures.yaml"), "--pages-dir", str(pages), "--raw-dir", ""]) == 0
    )
    assert len(list(pages.glob("*.json"))) == 4
    assert (
        main(["run", "--models", models, "--pages-dir", str(pages), "--runs-dir", str(runs), "--cache-dir", str(cache)])
        == 0
    )
    assert (
        main(["report", "--models", models, "--pages-dir", str(pages), "--runs-dir", str(runs), "--out", str(out)]) == 0
    )

    summary = json.loads((out / "summary.json").read_text())["summary"]
    careful, sloppy = summary["demo-careful"], summary["demo-sloppy"]
    assert careful["hallucination_rate"] == 0
    assert careful["category_match_rate"] == 1 and careful["vocab_valid_rate"] == 1
    assert careful["agreement_rate"] == 1
    assert sloppy["hallucination_rate"] > 0.25
    assert sloppy["pages_with_hallucination"] == 1
    assert sloppy["clean_json_rate"] < 1  # one reply wrapped in a code fence
    assert sloppy["category_match_rate"] == 0.75  # "PlumbingService" is not a schema.org type

    report = (out / "REPORT.md").read_text()
    assert "PlumbingService" in report and "geo.latitude" in report


def test_cache_prevents_repeat_calls(tmp_path):
    class CountingMock(MockProvider):
        calls = 0

        def complete(self, system, user, *, page_id):
            CountingMock.calls += 1
            return super().complete(system, user, page_id=page_id)

    inner = CountingMock("m", FIXTURES / "mock_replies" / "careful")
    provider = CachedProvider(inner, tmp_path)
    first = provider.complete("s", "u", page_id="fx-ec-kettle")
    second = provider.complete("s", "u", page_id="fx-ec-kettle")
    assert CountingMock.calls == 1 and not first.cached and second.cached and first.text == second.text


def test_run_exits_nonzero_when_every_call_fails(tmp_path):
    pages, runs = tmp_path / "pages", tmp_path / "runs"
    assert (
        main(["fetch", "--manifest", str(FIXTURES / "fixtures.yaml"), "--pages-dir", str(pages), "--raw-dir", ""]) == 0
    )
    (tmp_path / "config").mkdir()
    models = tmp_path / "config" / "models.yaml"
    models.write_text("models:\n  - {name: broken, provider: mock, responses_dir: " + str(tmp_path / "none") + "}\n")
    code = main(
        [
            "run",
            "--models",
            str(models),
            "--pages-dir",
            str(pages),
            "--runs-dir",
            str(runs),
            "--cache-dir",
            str(tmp_path / "cache"),
        ]
    )
    assert code == 1
