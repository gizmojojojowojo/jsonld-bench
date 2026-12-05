"""Load a page manifest, download (or read) each page, and store extracted page documents."""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from pathlib import Path

import requests
import yaml

from .extract import extract

USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0 Safari/537.36 jsonld-bench/0.1"
)
CATEGORIES = {"product", "local_business"}


@dataclass
class PageSpec:
    id: str
    url: str
    vertical: str
    category: str
    html_file: Path | None = None  # read from disk instead of downloading (fixtures)


def load_manifest(path: Path) -> list[PageSpec]:
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    specs = []
    seen = set()
    for entry in raw["pages"]:
        if entry["id"] in seen:
            raise ValueError(f"duplicate page id {entry['id']} in {path}")
        if entry["category"] not in CATEGORIES:
            raise ValueError(f"{entry['id']}: category must be one of {sorted(CATEGORIES)}")
        seen.add(entry["id"])
        html_file = (path.parent / entry["html_file"]) if entry.get("html_file") else None
        specs.append(PageSpec(entry["id"], entry["url"], entry["vertical"], entry["category"], html_file))
    return specs


def fetch_html(url: str, timeout: float = 30.0) -> str:
    response = requests.get(
        url,
        headers={"User-Agent": USER_AGENT, "Accept-Language": "en-US,en;q=0.9"},
        timeout=timeout,
    )
    response.raise_for_status()
    response.encoding = response.encoding or response.apparent_encoding
    return response.text


def build_documents(
    specs: list[PageSpec],
    out_dir: Path,
    *,
    raw_dir: Path | None = None,
    force: bool = False,
    delay_s: float = 1.0,
    max_chars: int = 15000,
) -> list[tuple[str, str]]:
    """Fetch/extract every page; returns (page_id, status) pairs."""
    out_dir.mkdir(parents=True, exist_ok=True)
    if raw_dir:
        raw_dir.mkdir(parents=True, exist_ok=True)
    statuses = []
    for spec in specs:
        target = out_dir / f"{spec.id}.json"
        if target.exists() and not force:
            statuses.append((spec.id, "cached"))
            continue
        try:
            if spec.html_file:
                html = spec.html_file.read_text(encoding="utf-8")
            else:
                html = fetch_html(spec.url)
                time.sleep(delay_s)  # be polite to the sites
        except Exception as exc:  # network errors, 403s from bot protection, etc.
            statuses.append((spec.id, f"failed: {type(exc).__name__}: {str(exc)[:120]}"))
            continue
        if raw_dir:
            (raw_dir / f"{spec.id}.html").write_text(html, encoding="utf-8")
        doc = extract(html, spec.url, max_chars=max_chars)
        if len(doc["text"]) < 200:
            statuses.append((spec.id, "failed: almost no visible text (JS-only page or bot wall)"))
            continue
        doc.update({"id": spec.id, "vertical": spec.vertical, "category": spec.category})
        target.write_text(json.dumps(doc, indent=2, ensure_ascii=False), encoding="utf-8")
        statuses.append((spec.id, "ok"))
    return statuses


def load_documents(pages_dir: Path) -> list[dict]:
    return [json.loads(p.read_text(encoding="utf-8")) for p in sorted(pages_dir.glob("*.json"))]
