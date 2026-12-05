"""Turn raw HTML into the page document a model sees.

Two things come out of a page:

* the *model input*: title, meta description, visible text and image URLs. The
  page's own JSON-LD and microdata are removed first, so a model cannot copy
  the site's markup; it has to read the page like a person would.
* the *reference markup*: whatever JSON-LD the site already publishes. It is
  never shown to the model; the report compares model output against it.
"""

from __future__ import annotations

import json
import re
from typing import Any
from urllib.parse import urljoin

from bs4 import BeautifulSoup

DROP_TAGS = ["script", "style", "noscript", "template", "svg", "iframe", "canvas", "head"]
BLOCK_TEXT_MIN = 2  # ignore single-character lines (icons, separators)


def _load_json_lenient(raw: str) -> Any | None:
    raw = raw.strip().strip(";")
    if not raw:
        return None
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        # Some sites put stray control characters or trailing commas in their markup.
        cleaned = re.sub(r"[\x00-\x1f]", " ", raw)
        cleaned = re.sub(r",\s*([}\]])", r"\1", cleaned)
        try:
            return json.loads(cleaned)
        except json.JSONDecodeError:
            return None


def reference_jsonld(soup: BeautifulSoup) -> list[Any]:
    """Every JSON-LD block the page publishes, parsed (unparseable blocks are skipped)."""
    blocks = []
    for tag in soup.find_all("script", attrs={"type": re.compile(r"ld\+json", re.I)}):
        data = _load_json_lenient(tag.string or tag.get_text() or "")
        if data is not None:
            blocks.append(data)
    return blocks


def _meta(soup: BeautifulSoup, *names: str) -> str:
    for name in names:
        tag = soup.find("meta", attrs={"property": name}) or soup.find("meta", attrs={"name": name})
        if tag and tag.get("content"):
            return " ".join(tag["content"].split())
    return ""


def _visible_text(soup: BeautifulSoup) -> str:
    lines: list[str] = []
    previous = None
    for raw_line in soup.get_text("\n").splitlines():
        line = " ".join(raw_line.split())
        if len(line) < BLOCK_TEXT_MIN or line == previous:
            continue
        lines.append(line)
        previous = line
    return "\n".join(lines)


def _image_urls(soup: BeautifulSoup, base_url: str, limit: int) -> list[str]:
    urls: list[str] = []
    og = _meta(soup, "og:image", "twitter:image")
    if og:
        urls.append(urljoin(base_url, og))
    for img in soup.find_all("img"):
        src = img.get("src") or img.get("data-src") or ""
        if not src or src.startswith("data:"):
            continue
        full = urljoin(base_url, src)
        if full not in urls:
            urls.append(full)
        if len(urls) >= limit:
            break
    return urls


def extract(html: str, url: str, *, max_chars: int = 15000, max_images: int = 10) -> dict:
    """Return the page document: model input fields plus reference markup."""
    soup = BeautifulSoup(html, "lxml")
    reference = reference_jsonld(soup)

    title = soup.title.get_text(" ", strip=True) if soup.title else ""
    description = _meta(soup, "description", "og:description")
    canonical_tag = soup.find("link", rel="canonical")
    canonical = urljoin(url, canonical_tag["href"]) if canonical_tag and canonical_tag.get("href") else url
    images = _image_urls(soup, url, max_images)

    for tag in soup.find_all(DROP_TAGS):
        tag.decompose()
    # Strip microdata/RDFa attributes too: they are invisible to readers.
    for tag in soup.find_all(True):
        for attr in ("itemprop", "itemscope", "itemtype", "property", "typeof", "content"):
            if attr in tag.attrs:
                del tag.attrs[attr]

    text = _visible_text(soup)
    truncated = len(text) > max_chars
    if truncated:
        text = text[:max_chars].rsplit("\n", 1)[0]

    return {
        "url": canonical,
        "title": title,
        "description": description,
        "text": text,
        "text_truncated": truncated,
        "images": images,
        "reference_jsonld": reference,
    }


def model_input(doc: dict) -> str:
    """The exact text shown to the model, and the text every value is checked against."""
    parts = [f"URL: {doc['url']}"]
    if doc.get("title"):
        parts.append(f"Title: {doc['title']}")
    if doc.get("description"):
        parts.append(f"Meta description: {doc['description']}")
    if doc.get("images"):
        parts.append("Images:\n" + "\n".join(f"- {u}" for u in doc["images"]))
    parts.append("Visible text:\n" + doc.get("text", ""))
    return "\n\n".join(parts)
