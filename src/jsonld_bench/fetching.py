"""Fetch a public web page safely on behalf of a stranger (web app and MCP server).

A server that downloads any URL it's given can be pointed at itself or its cloud
network (server-side request forgery). Every hop of a redirect chain is checked:
only http(s), only standard ports, and only hosts that resolve to public addresses.
Downloads are capped in size and time.
"""

from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urljoin, urlsplit

import requests

from .dataset import USER_AGENT

MAX_BYTES = 10_000_000  # big stores embed megabytes of scripts and data
TIMEOUT_S = 15
MAX_REDIRECTS = 5
ALLOWED_PORTS = {None, 80, 443}


class FetchError(Exception):
    """A page could not be fetched; the message is safe to show to the user."""


def _check_url(url: str) -> None:
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https"):
        raise FetchError("Only http:// and https:// URLs can be checked.")
    if not parts.hostname:
        raise FetchError("That doesn't look like a full URL. Include the domain, like https://example.com/page.")
    if parts.username or parts.password:
        raise FetchError("URLs with a username or password can't be checked.")
    try:
        port = parts.port
    except ValueError as exc:
        raise FetchError("That URL has an invalid port.") from exc
    if port not in ALLOWED_PORTS:
        raise FetchError("Only standard web ports (80 and 443) can be checked.")
    try:
        infos = socket.getaddrinfo(parts.hostname, port or 443, proto=socket.IPPROTO_TCP)
    except socket.gaierror as exc:
        raise FetchError(f"Couldn't find the site {parts.hostname}. Check the address.") from exc
    for info in infos:
        address = ipaddress.ip_address(info[4][0])
        if not address.is_global or address.is_multicast:
            raise FetchError("That address points to a private or local network, so it can't be checked.")


def safe_fetch(url: str) -> tuple[str, str]:
    """Return (html, final_url). Raises FetchError with a user-facing message."""
    url = url.strip()
    if "://" not in url:
        url = "https://" + url
    session = requests.Session()
    headers = {"User-Agent": USER_AGENT, "Accept": "text/html,application/xhtml+xml", "Accept-Language": "en-US,en"}
    for _ in range(MAX_REDIRECTS + 1):
        _check_url(url)
        try:
            response = session.get(url, headers=headers, timeout=TIMEOUT_S, stream=True, allow_redirects=False)
        except requests.Timeout as exc:
            raise FetchError(
                f"The site didn't answer within {TIMEOUT_S} seconds. Paste the page's HTML instead."
            ) from exc
        except requests.RequestException as exc:
            raise FetchError("Couldn't connect to that site. Check the address, or paste the page's HTML.") from exc
        if response.is_redirect or response.status_code in (301, 302, 303, 307, 308):
            location = response.headers.get("location")
            response.close()
            if not location:
                raise FetchError("The site sent a redirect without a destination.")
            url = urljoin(url, location)
            continue
        if response.status_code in (401, 403, 429):
            raise FetchError(
                f"The site refused the request (HTTP {response.status_code}). Many large retailers block automated "
                "downloads. Paste the page's HTML instead: in your browser, View Source, select all, copy."
            )
        if response.status_code >= 400:
            raise FetchError(f"The site returned HTTP {response.status_code} for that page.")
        content_type = response.headers.get("content-type", "")
        if content_type and "html" not in content_type and "xml" not in content_type:
            raise FetchError(f"That URL returns {content_type.split(';')[0]}, not a web page.")
        chunks, size = [], 0
        for chunk in response.iter_content(chunk_size=65536):
            size += len(chunk)
            if size > MAX_BYTES:
                response.close()
                raise FetchError("That page is larger than 10 MB, which is too big to check here.")
            chunks.append(chunk)
        encoding = response.encoding or response.apparent_encoding or "utf-8"
        return b"".join(chunks).decode(encoding, errors="replace"), url
    raise FetchError("The site redirected too many times.")
