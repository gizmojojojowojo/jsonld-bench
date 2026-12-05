"""Fetching behaviour: progress callbacks and skipping sites that block us."""

import requests

from jsonld_bench import dataset
from jsonld_bench.dataset import PageSpec, build_documents

PAGE = "<html><body>" + "".join(f"<p>Visible product detail number {i}.</p>" for i in range(20)) + "</body></html>"


def test_progress_and_blocked_host_skip(tmp_path, monkeypatch):
    calls = []

    def fake_fetch(url, timeout=20.0):
        calls.append(url)
        if "blocked.example" in url:
            response = requests.Response()
            response.status_code = 403
            raise requests.HTTPError("403 Forbidden", response=response)
        if "slow.example" in url:
            raise requests.ReadTimeout("read timed out")
        return PAGE

    monkeypatch.setattr(dataset, "fetch_html", fake_fetch)
    specs = [
        PageSpec("a1", "https://blocked.example/1", "ecommerce", "product"),
        PageSpec("a2", "https://blocked.example/2", "ecommerce", "product"),
        PageSpec("b1", "https://slow.example/1", "ecommerce", "product"),
        PageSpec("b2", "https://slow.example/2", "ecommerce", "product"),
        PageSpec("c1", "https://fine.example/1", "ecommerce", "product"),
    ]
    seen = []
    statuses = dict(build_documents(specs, tmp_path, delay_s=0, on_status=lambda i, s: seen.append(i)))

    assert seen == ["a1", "a2", "b1", "b2", "c1"]  # reported as each page finishes
    assert statuses["a1"] == "failed: HTTP 403 (bot protection)"
    assert statuses["a2"].startswith("skipped: blocked.example returned 403")
    assert statuses["b2"].startswith("skipped: slow.example timed out")
    assert statuses["c1"] == "ok"
    assert len(calls) == 3  # the two skipped pages were never requested
