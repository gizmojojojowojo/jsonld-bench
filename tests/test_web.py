import pytest
from starlette.testclient import TestClient

from jsonld_bench.web import app as web

MCP_HEADERS = {
    "Content-Type": "application/json",
    "Accept": "application/json, text/event-stream",
    "mcp-protocol-version": "2025-06-18",
}


@pytest.fixture()
def client(monkeypatch):
    monkeypatch.setattr(web, "limiter", web.RateLimiter(1000))
    with TestClient(web.create_app()) as c:
        yield c


def test_page_health_and_example(client):
    assert "Is your structured data actually on the page?" in client.get("/").text
    assert client.get("/healthz").json()["ok"] is True
    assert client.get("/api/example").json()["url"].startswith("https://")


def test_check_example(client):
    ex = client.get("/api/example").json()
    r = client.post("/api/check", json={"url": ex["url"], "html": ex["html"], "jsonld": ex["jsonld"]})
    assert r.status_code == 200 and r.json()["summary"]["unsupported"] == 4


def test_errors(client):
    assert client.post("/api/check", content=b"nope", headers={"content-type": "application/json"}).status_code == 400
    assert client.post("/api/check", json={"html": 5}).status_code == 400
    assert client.post("/api/check", json={}).json()["error"].startswith("Give a page URL")
    r = client.post("/api/check", json={"url": "http://127.0.0.1/"})
    assert r.status_code == 422 and r.json()["fetch_failed"] is True
    big = client.post(
        "/api/check",
        content=b"x",
        headers={"content-length": str(web.MAX_BODY_BYTES + 1), "content-type": "application/json"},
    )
    assert big.status_code == 413


def test_rate_limit(monkeypatch):
    monkeypatch.setattr(web, "limiter", web.RateLimiter(2))
    with TestClient(web.create_app()) as c:
        codes = [c.post("/api/check", json={}).status_code for _ in range(3)]
    assert codes == [400, 400, 429]


def test_mcp_over_http(client):
    init = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}},
    }
    assert client.post("/mcp", json=init, headers=MCP_HEADERS).status_code == 200
    tools = client.post("/mcp", json={"jsonrpc": "2.0", "id": 2, "method": "tools/list"}, headers=MCP_HEADERS).json()
    assert {t["name"] for t in tools["result"]["tools"]} == {"check_jsonld", "audit_page"}
    ex = client.get("/api/example").json()
    call = {
        "jsonrpc": "2.0",
        "id": 3,
        "method": "tools/call",
        "params": {"name": "check_jsonld", "arguments": {"jsonld": ex["jsonld"], "html": ex["html"]}},
    }
    text = client.post("/mcp", json=call, headers=MCP_HEADERS).json()["result"]["content"][0]["text"]
    assert '"values_not_on_page"' in text and "1234 E Main St" in text


def test_mcp_rejects_unknown_host(client):
    init = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}},
    }
    r = client.post("/mcp", json=init, headers={**MCP_HEADERS, "host": "evil.example"})
    assert r.status_code in (400, 403, 421)
