"""Load a page manifest, download (or read) each page, and store extracted page documents."""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

import requests
import yaml

from .extract import extract

USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0 Safari/537.36 jsonld-bench/0.1"
)
CATEGORIES = {"product", "local_business"}
BLOCKING_STATUS = {401, 403, 429}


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
    timeout: float = 20.0,
    on_status: Callable[[str, str], None] | None = None,
) -> list[tuple[str, str]]:
    """Fetch/extract every page; returns (page_id, status) pairs.

    ``on_status`` is called as each page finishes, so the CLI can show progress. Once a
    site times out or refuses a request (401/403/429), its remaining pages are skipped
    instead of waiting on each one.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    if raw_dir:
        raw_dir.mkdir(parents=True, exist_ok=True)
    statuses: list[tuple[str, str]] = []
    blocked_hosts: dict[str, str] = {}

    def record(page_id: str, status: str) -> None:
        statuses.append((page_id, status))
        if on_status:
            on_status(page_id, status)

    for spec in specs:
        target = out_dir / f"{spec.id}.json"
        if target.exists() and not force:
            record(spec.id, "cached")
            continue
        host = urlsplit(spec.url).netloc.lower()
        if not spec.html_file and host in blocked_hosts:
            record(spec.id, f"skipped: {host} {blocked_hosts[host]} earlier")
            continue
        try:
            if spec.html_file:
                html = spec.html_file.read_text(encoding="utf-8")
            else:
                html = fetch_html(spec.url, timeout=timeout)
                time.sleep(delay_s)  # be polite to the sites
        except requests.Timeout as exc:
            blocked_hosts[host] = "timed out"
            record(spec.id, f"failed: {type(exc).__name__} after {timeout:.0f}s")
            continue
        except requests.HTTPError as exc:
            code = exc.response.status_code if exc.response is not None else 0
            if code in BLOCKING_STATUS:
                blocked_hosts[host] = f"returned {code}"
            record(spec.id, f"failed: HTTP {code}" + (" (bot protection)" if code in BLOCKING_STATUS else ""))
            continue
        except Exception as exc:  # DNS failures, connection resets, etc.
            record(spec.id, f"failed: {type(exc).__name__}: {str(exc)[:120]}")
            continue
        if raw_dir:
            (raw_dir / f"{spec.id}.html").write_text(html, encoding="utf-8")
        doc = extract(html, spec.url, max_chars=max_chars)
        if len(doc["text"]) < 200:
            record(spec.id, "failed: almost no visible text (JS-only page or bot wall)")
            continue
        doc.update({"id": spec.id, "vertical": spec.vertical, "category": spec.category})
        target.write_text(json.dumps(doc, indent=2, ensure_ascii=False), encoding="utf-8")
        record(spec.id, "ok")
    return statuses


def load_documents(pages_dir: Path) -> list[dict]:
    return [json.loads(p.read_text(encoding="utf-8")) for p in sorted(pages_dir.glob("*.json"))]
