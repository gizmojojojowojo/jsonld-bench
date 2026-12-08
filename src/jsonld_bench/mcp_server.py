"""MCP server: lets AI agents check schema.org JSON-LD against the page it describes.

Run locally over stdio (for Claude Desktop, Claude Code, Cursor, ...):

    jsonld-bench-mcp

The web app also serves the same tools over streamable HTTP at /mcp, so the hosted
version can be added to Claude as a custom connector.
"""

from __future__ import annotations

import anyio
from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

from .checker import CheckError, check_markup
from .fetching import FetchError

INSTRUCTIONS = """Checks schema.org JSON-LD against the web page it describes.
Use check_jsonld before publishing markup you generated: it reports every value that can't be
found on the page (a likely hallucination), invalid schema.org types or properties, and missing
fields Google asks for. Use audit_page to check a live page's existing markup."""

READ_ONLY = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=True)

server = MCPServer(name="jsonld-bench", title="Schema markup checker", instructions=INSTRUCTIONS)


def _compact(result: dict) -> dict:
    """What an agent needs to act on: problems first, no full value list or echo of the markup."""
    problems = [
        {"path": v["path"], "value": v["value"], "why": v["note"] or "not on page"}
        for v in result["values"]
        if v["status"] == "unsupported"
    ]
    validity = result["validity"]
    return {
        "mode": result["mode"],
        "page": {"url": result["page"]["url"], "title": result["page"]["title"]},
        "warning": result["warning"],
        "summary": result["summary"],
        "values_not_on_page": problems,
        "invalid_types": validity["unknown_types"],
        "invalid_properties": validity["unknown_properties"],
        "properties_on_wrong_type": validity["misplaced_properties"],
        "detected_category": validity["category"],
        "main_type": validity["main_type"],
        "required_fields_missing": validity["required_missing"],
        "disagreements_with_site_markup": (result["agreement"] or {}).get("disagreements", []),
    }


async def _run(**kwargs) -> dict:
    try:
        # Fetching and parsing are blocking; keep the event loop free.
        result = await anyio.to_thread.run_sync(lambda: check_markup(**kwargs))
    except (CheckError, FetchError) as exc:
        return {"error": str(exc)}
    return _compact(result)


@server.tool(
    title="Check JSON-LD against a page",
    description=(
        "Check schema.org JSON-LD against the page it describes. Give the markup plus either the page URL "
        "(it will be fetched) or the page's HTML. Returns every value not found on the page, invalid "
        "schema.org types/properties, missing required fields, and disagreements with the site's own markup. "
        "category: 'product', 'local_business', or omit to detect it."
    ),
    annotations=READ_ONLY,
)
async def check_jsonld(
    jsonld: str, url: str | None = None, html: str | None = None, category: str | None = None
) -> dict:
    if not jsonld.strip():
        return {"error": "jsonld is empty. To check a page's own markup, use audit_page."}
    return await _run(jsonld=jsonld, url=url, html=html, category=category)


@server.tool(
    title="Audit a page's own JSON-LD",
    description=(
        "Fetch a public web page and check the JSON-LD it already publishes against its visible text: values "
        "the page doesn't show, invalid schema.org vocabulary, and missing required fields."
    ),
    annotations=READ_ONLY,
)
async def audit_page(url: str, category: str | None = None) -> dict:
    return await _run(url=url, category=category)


def main() -> None:
    server.run("stdio")


if __name__ == "__main__":
    main()
