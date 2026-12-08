"""Smoke-test a deployed Schema Proof: page, API, safety guard, MCP tools, and one real public page.

python scripts/smoke_test.py https://schema-proof.onrender.com
"""

from __future__ import annotations

import json
import sys
import time

import requests

MCP_HEADERS = {
    "Content-Type": "application/json",
    "Accept": "application/json, text/event-stream",
    "mcp-protocol-version": "2025-06-18",
}
REAL_PAGE = "https://www.allbirds.com/products/mens-tree-runner"


def main(base: str) -> int:
    base = base.rstrip("/")
    failures = 0

    def check(name: str, ok: bool, detail: str = "") -> None:
        nonlocal failures
        failures += not ok
        print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f"  ({detail})" if detail else ""), flush=True)

    health = None
    for _ in range(8):  # a free instance may be asleep; give it time to wake
        try:
            health = requests.get(f"{base}/healthz", timeout=60)
            if health.ok:
                break
        except requests.RequestException:
            pass
        time.sleep(10)
    check(
        "health",
        bool(health is not None and health.ok and health.json().get("ok")),
        health.text[:80] if health is not None else "no response",
    )
    if health is None or not health.ok:
        return 1

    page = requests.get(base, timeout=30)
    check("page", page.ok and "Is your structured data actually on the page?" in page.text)

    ex = requests.get(f"{base}/api/example", timeout=30).json()
    r = requests.post(f"{base}/api/check", json={k: ex[k] for k in ("url", "html", "jsonld")}, timeout=60)
    summary = r.json().get("summary", {}) if r.ok else {}
    check("api check (example)", summary.get("unsupported") == 4, str(summary or r.text[:120]))

    r = requests.post(f"{base}/api/check", json={"url": "http://169.254.169.254/latest/meta-data"}, timeout=30)
    check(
        "blocks cloud metadata address", r.status_code == 422 and "private" in r.json().get("error", ""), r.text[:100]
    )

    r = requests.post(f"{base}/api/check", json={"url": REAL_PAGE}, timeout=90)
    if r.ok:
        s = r.json()["summary"]
        check("real page audit", s["values_checked"] > 0, f"{REAL_PAGE}: {s}")
    else:
        # A site blocking the fetch is the site's choice, not a bug: report it, don't fail on it.
        print(f"NOTE  real page audit skipped ({r.status_code}: {r.json().get('error', '')[:120]})")

    init = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": "2025-06-18",
            "capabilities": {},
            "clientInfo": {"name": "smoke", "version": "1"},
        },
    }
    r = requests.post(f"{base}/mcp", json=init, headers=MCP_HEADERS, timeout=30)
    check("mcp initialize", r.ok and "result" in r.json(), r.text[:120])

    r = requests.post(
        f"{base}/mcp", json={"jsonrpc": "2.0", "id": 2, "method": "tools/list"}, headers=MCP_HEADERS, timeout=30
    )
    names = sorted(t["name"] for t in r.json().get("result", {}).get("tools", [])) if r.ok else []
    check("mcp tools/list", names == ["audit_page", "check_jsonld"], str(names or r.text[:120]))

    call = {
        "jsonrpc": "2.0",
        "id": 3,
        "method": "tools/call",
        "params": {"name": "check_jsonld", "arguments": {"jsonld": ex["jsonld"], "html": ex["html"]}},
    }
    r = requests.post(f"{base}/mcp", json=call, headers=MCP_HEADERS, timeout=60)
    found = json.loads(r.json()["result"]["content"][0]["text"]).get("values_not_on_page", []) if r.ok else []
    check("mcp tools/call check_jsonld", len(found) == 4, f"{len(found)} values not on page")

    print(f"\n{'All checks passed.' if not failures else f'{failures} check(s) failed.'}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1] if len(sys.argv) > 1 else "https://schema-proof.onrender.com"))
