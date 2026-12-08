"""Walk JSON-LD: find typed nodes and the leaf values inside them."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

from .vocab import strip_prefix


@dataclass
class Node:
    path: str
    types: list[str]
    data: dict


@dataclass
class Leaf:
    path: str  # e.g. "@graph[0].offers.price"
    key: str  # the property the value sits under, e.g. "price"
    value: Any
    parent_types: list[str]


def node_types(node: dict) -> list[str]:
    raw = node.get("@type", [])
    if isinstance(raw, str):
        raw = [raw]
    return [strip_prefix(t) for t in raw if isinstance(t, str)]


def iter_nodes(data: Any, path: str = "$") -> Iterator[Node]:
    if isinstance(data, dict):
        if "@type" in data:
            yield Node(path, node_types(data), data)
        for key, value in data.items():
            if key == "@context":
                continue
            yield from iter_nodes(value, f"{path}.{key}" if path != "$" else key)
    elif isinstance(data, list):
        for i, item in enumerate(data):
            yield from iter_nodes(item, f"{path}[{i}]")


def iter_leaves(data: Any, path: str = "", key: str = "", parent_types: list[str] | None = None) -> Iterator[Leaf]:
    parent_types = parent_types or []
    if isinstance(data, dict):
        types = node_types(data) or parent_types
        for k, v in data.items():
            if k.startswith("@") and k != "@graph":  # @type, @id, @context are structure, but
                continue  # @graph holds the entities themselves
            yield from iter_leaves(v, f"{path}.{k}" if path else k, k, types)
    elif isinstance(data, list):
        for i, item in enumerate(data):
            yield from iter_leaves(item, f"{path}[{i}]", key, parent_types)
    elif data is not None and data != "":
        yield Leaf(path, key, data, parent_types)


def get_values(node: dict, dotted: str) -> list[Any]:
    """All values at a dotted path, flattening lists along the way ('offers.price')."""
    current: list[Any] = [node]
    for part in dotted.split("."):
        nxt: list[Any] = []
        for item in current:
            items = item if isinstance(item, list) else [item]
            for it in items:
                if isinstance(it, dict) and part in it:
                    val = it[part]
                    nxt.extend(val if isinstance(val, list) else [val])
        current = nxt
    return [v for v in current if v not in (None, "", [], {})]
