"""schema.org vocabulary lookups, backed by the bundled compact vocabulary file."""

from __future__ import annotations

import json
from functools import cache, lru_cache
from importlib import resources

SCHEMA_PREFIXES = ("https://schema.org/", "http://schema.org/", "schema:")


def strip_prefix(value: str) -> str:
    for prefix in SCHEMA_PREFIXES:
        if value.startswith(prefix):
            return value[len(prefix) :]
    return value


@lru_cache(maxsize=1)
def _vocab() -> dict:
    data = resources.files("jsonld_bench").joinpath("data/schemaorg_vocab.json").read_text(encoding="utf-8")
    vocab = json.loads(data)
    vocab["properties_set"] = set(vocab["properties"])
    return vocab


def vocab_source() -> str:
    return _vocab()["source"]


def is_type(label: str) -> bool:
    return strip_prefix(label) in _vocab()["types"]


def is_property(name: str) -> bool:
    return strip_prefix(name) in _vocab()["properties_set"]


def enum_type_of(value: str) -> str | None:
    """'InStock' or 'https://schema.org/InStock' -> 'ItemAvailability'."""
    return _vocab()["enum_members"].get(strip_prefix(value))


@cache
def ancestors(label: str) -> frozenset[str]:
    """The type itself plus every supertype."""
    types = _vocab()["types"]
    label = strip_prefix(label)
    if label not in types:
        return frozenset()
    seen = {label}
    stack = list(types[label]["parents"])
    while stack:
        parent = stack.pop()
        if parent in seen or parent not in types:
            continue
        seen.add(parent)
        stack.extend(types[parent]["parents"])
    return frozenset(seen)


@cache
def allowed_properties(label: str) -> frozenset[str]:
    types = _vocab()["types"]
    props: set[str] = set()
    for t in ancestors(label):
        props.update(types[t]["props"])
    return frozenset(props)


def is_a(label: str, root: str) -> bool:
    return root in ancestors(label)
