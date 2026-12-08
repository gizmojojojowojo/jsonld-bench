"""Check one piece of JSON-LD against one page: the engine behind the web app and the MCP server.

Two modes:

* **compare**: you supply JSON-LD (say, written by an LLM or a plugin) and the page it describes.
  Every value is checked against the page's visible text, and against the site's own markup if
  it has any.
* **audit**: you supply only the page. The page's own JSON-LD is checked against its visible
  text, which is how search engines expect structured data to work.
"""

from __future__ import annotations

from dataclasses import asdict

from .checks.agreement import check_agreement
from .checks.faithfulness import SourceIndex, check_faithfulness
from .checks.validity import check_validity, detect_category
from .extract import extract, model_input
from .fetching import safe_fetch
from .parse import parse_reply

MAX_HTML_CHARS = 10_000_000
MAX_JSONLD_CHARS = 200_000
PLACEHOLDER_URL = "https://page.invalid/"
CATEGORIES = {"product", "local_business"}


class CheckError(ValueError):
    """Bad input; the message is safe to show to the user."""


def _merge_blocks(blocks: list) -> dict:
    graph: list = []
    for block in blocks:
        if isinstance(block, dict) and isinstance(block.get("@graph"), list):
            graph.extend(block["@graph"])
        elif isinstance(block, list):
            graph.extend(block)
        else:
            graph.append(block)
    if len(graph) == 1 and isinstance(graph[0], dict):
        return graph[0]
    return {"@context": "https://schema.org", "@graph": graph}


def check_markup(
    *,
    html: str | None = None,
    url: str | None = None,
    jsonld: str | dict | list | None = None,
    category: str | None = None,
) -> dict:
    """Check JSON-LD against a page. Give ``html`` (pasted) or ``url`` (fetched), or both.

    ``jsonld`` may be text (a raw object, a fenced block or a <script> tag) or parsed JSON.
    Leave it empty to audit the page's own markup. ``category`` is 'product',
    'local_business', or None to detect it from the markup.
    """
    if category is not None and category not in CATEGORIES:
        raise CheckError(f"category must be one of {sorted(CATEGORIES)} or empty")
    if not html and not url:
        raise CheckError("Give a page URL or paste the page's HTML.")
    if html and len(html) > MAX_HTML_CHARS:
        raise CheckError("That HTML is larger than 10 MB, which is too big to check here.")
    if html is None:
        html, url = safe_fetch(url or "")
    page_url = (url or "").strip() or PLACEHOLDER_URL
    if "://" not in page_url:
        page_url = "https://" + page_url

    doc = extract(html, page_url)
    own_markup = doc["reference_jsonld"]

    if isinstance(jsonld, (dict, list)):
        data = _merge_blocks([jsonld])
        mode = "compare"
    elif jsonld and jsonld.strip():
        if len(jsonld) > MAX_JSONLD_CHARS:
            raise CheckError("That JSON-LD is larger than 200 KB, which is too big to check here.")
        parsed = parse_reply(jsonld)
        if parsed.data is None:
            raise CheckError("Couldn't read that JSON-LD. Check that it's valid JSON: matching braces and quotes.")
        data = parsed.data
        mode = "compare"
    else:
        if not own_markup:
            raise CheckError(
                "This page doesn't publish any JSON-LD. Paste the markup you want to check in the JSON-LD box."
            )
        data = _merge_blocks(own_markup)
        mode = "audit"

    if len(doc["text"]) < 200:
        warning = (
            "Very little visible text came through. The page may build its content with JavaScript, so values "
            "may show as not found. Pasting the HTML from your browser's developer tools can help."
        )
    else:
        warning = None

    detected = category or detect_category(data)
    validity = check_validity(data, detected)
    source = SourceIndex.build(model_input(doc), doc["url"], doc.get("images", []))
    faithfulness = check_faithfulness(data, source)
    agreement = check_agreement(data, own_markup, detected) if (mode == "compare" and detected) else None

    values = [asdict(c) for c in faithfulness.checks]
    unsupported = faithfulness.count("unsupported")
    issues = (
        unsupported
        + len(validity.unknown_types)
        + len(validity.unknown_properties)
        + len(validity.misplaced_properties)
        + (len(validity.required_missing) if detected else 0)
    )
    return {
        "mode": mode,
        "page": {
            "url": doc["url"],
            "title": doc["title"],
            "text_chars": len(doc["text"]),
            "text_truncated": doc["text_truncated"],
            "has_own_markup": bool(own_markup),
        },
        "warning": warning,
        "summary": {
            "values_checked": faithfulness.checked,
            "supported": faithfulness.count("supported"),
            "inferred": faithfulness.count("inferred"),
            "unsupported": unsupported,
            "exempt": faithfulness.count("exempt"),
            "unsupported_rate": round(faithfulness.hallucination_rate, 4),
            "issues": issues,
        },
        "validity": {
            "category": detected,
            "main_type": validity.main_type,
            "has_context": validity.has_context,
            "unknown_types": validity.unknown_types,
            "unknown_properties": validity.unknown_properties,
            "misplaced_properties": validity.misplaced_properties,
            "required_present": validity.required_present if detected else [],
            "required_missing": validity.required_missing if detected else [],
            "recommended_present": validity.recommended_present if detected else [],
        },
        "values": values,
        "agreement": None
        if agreement is None
        else {
            "site_has_markup": agreement.has_reference,
            "compared": agreement.compared,
            "agreed": agreement.agreed,
            "disagreements": agreement.disagreements,
        },
        "markup": data,
    }
