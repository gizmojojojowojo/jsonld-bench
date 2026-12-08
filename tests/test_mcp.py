import json

import anyio

from jsonld_bench.mcp_server import server

from .conftest import FIXTURES


def call(name, args):
    async def go():
        result = await server.call_tool(name, args)
        return json.loads(result.content[0].text)

    return anyio.run(go)


def test_tools_are_listed_read_only():
    tools = anyio.run(server.list_tools)
    assert {t.name: t.annotations.read_only_hint for t in tools} == {"check_jsonld": True, "audit_page": True}


def test_check_jsonld_reports_problems_compactly():
    html = (FIXTURES / "html" / "fx-hs-plumber.html").read_text()
    jsonld = (FIXTURES / "mock_replies" / "sloppy" / "fx-hs-plumber.txt").read_text()
    r = call("check_jsonld", {"jsonld": jsonld, "html": html})
    assert r["invalid_types"] == ["PlumbingService"]
    assert {p["path"] for p in r["values_not_on_page"]} >= {"geo.latitude", "telephone", "aggregateRating.ratingValue"}
    assert "values" not in r and "markup" not in r  # compact for agents


def test_errors_come_back_as_messages():
    assert "empty" in call("check_jsonld", {"jsonld": "  "})["error"]
    assert "private or local" in call("audit_page", {"url": "http://10.0.0.1/"})["error"]
