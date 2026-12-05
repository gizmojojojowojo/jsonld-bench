"""Get a JSON-LD object out of a model reply, however it was wrapped."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any

FENCE = re.compile(r"```(?:json|jsonld|json-ld)?\s*(.*?)```", re.S | re.I)
SCRIPT = re.compile(r"<script[^>]*>(.*?)</script>", re.S | re.I)


@dataclass
class ParseResult:
    data: dict | None
    clean: bool  # True when the reply was bare JSON, as the prompt asked
    error: str = ""


def _balanced_object(text: str) -> str | None:
    """The first balanced {...} span, ignoring braces inside strings."""
    start = text.find("{")
    while start != -1:
        depth, in_string, escaped = 0, False, False
        for i in range(start, len(text)):
            ch = text[i]
            if in_string:
                if escaped:
                    escaped = False
                elif ch == "\\":
                    escaped = True
                elif ch == '"':
                    in_string = False
                continue
            if ch == '"':
                in_string = True
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    return text[start : i + 1]
        start = text.find("{", start + 1)
    return None


def _normalize(data: Any) -> dict | None:
    if isinstance(data, list):
        return {"@graph": data} if data else None
    return data if isinstance(data, dict) else None


def parse_reply(text: str) -> ParseResult:
    stripped = text.strip()
    try:
        return ParseResult(_normalize(json.loads(stripped)), clean=True)
    except json.JSONDecodeError:
        pass
    candidates = [m.group(1) for m in FENCE.finditer(stripped)]
    candidates += [m.group(1) for m in SCRIPT.finditer(stripped)]
    span = _balanced_object(stripped)
    if span:
        candidates.append(span)
    for candidate in candidates:
        try:
            data = _normalize(json.loads(candidate.strip()))
        except json.JSONDecodeError:
            continue
        if data is not None:
            return ParseResult(data, clean=False)
    return ParseResult(None, clean=False, error="no parseable JSON object in reply")
