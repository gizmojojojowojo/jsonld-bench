import socket

import pytest
import requests

from jsonld_bench import fetching
from jsonld_bench.fetching import FetchError, safe_fetch


def resolve_to(ip):
    return lambda host, port, **kw: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, port))]


@pytest.mark.parametrize(
    "url,message",
    [
        ("ftp://example.com/x", "Only http"),
        ("https://user:pw@example.com/", "username or password"),
        ("https://example.com:8080/", "standard web ports"),
        ("http://127.0.0.1/", "private or local"),
        ("http://169.254.169.254/latest/meta-data", "private or local"),
        ("http://10.0.0.5/", "private or local"),
        ("http://[::1]/", "private or local"),
    ],
)
def test_rejected_urls(url, message):
    with pytest.raises(FetchError, match=message):
        safe_fetch(url)


def test_hostname_resolving_to_private_ip_is_rejected(monkeypatch):
    monkeypatch.setattr(fetching.socket, "getaddrinfo", resolve_to("192.168.1.10"))
    with pytest.raises(FetchError, match="private or local"):
        safe_fetch("https://sneaky.example/")


class FakeResponse:
    def __init__(self, status, headers=None, body=b""):
        self.status_code, self.headers, self._body = status, headers or {}, body
        self.encoding = "utf-8"
        self.apparent_encoding = "utf-8"

    @property
    def is_redirect(self):
        return self.status_code in (301, 302, 303, 307, 308)

    def iter_content(self, chunk_size):
        for i in range(0, len(self._body), chunk_size):
            yield self._body[i : i + chunk_size]

    def close(self):
        pass


def test_redirect_to_private_address_is_blocked(monkeypatch):
    def fake_getaddrinfo(host, port, **kw):
        ip = "93.184.216.34" if host == "public.example" else "127.0.0.1"
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, port))]

    monkeypatch.setattr(fetching.socket, "getaddrinfo", fake_getaddrinfo)
    monkeypatch.setattr(
        requests.Session,
        "get",
        lambda self, url, **kw: FakeResponse(302, {"location": "http://internal.example/admin"}),
    )
    with pytest.raises(FetchError, match="private or local"):
        safe_fetch("https://public.example/")


def test_follows_redirect_and_returns_final_url(monkeypatch):
    monkeypatch.setattr(fetching.socket, "getaddrinfo", resolve_to("93.184.216.34"))
    responses = iter(
        [FakeResponse(301, {"location": "/new"}), FakeResponse(200, {"content-type": "text/html"}, b"<html>hi</html>")]
    )
    monkeypatch.setattr(requests.Session, "get", lambda self, url, **kw: next(responses))
    html, final = safe_fetch("public.example/old")
    assert html == "<html>hi</html>" and final == "https://public.example/new"


@pytest.mark.parametrize(
    "response,message",
    [
        (FakeResponse(403), "refused the request"),
        (FakeResponse(404), "HTTP 404"),
        (FakeResponse(200, {"content-type": "application/pdf"}), "not a web page"),
        (FakeResponse(200, {"content-type": "text/html"}, b"x" * (fetching.MAX_BYTES + 1)), "larger than 10 MB"),
    ],
)
def test_bad_responses(monkeypatch, response, message):
    monkeypatch.setattr(fetching.socket, "getaddrinfo", resolve_to("93.184.216.34"))
    monkeypatch.setattr(requests.Session, "get", lambda self, url, **kw: response)
    with pytest.raises(FetchError, match=message):
        safe_fetch("https://public.example/")
