"""Structural checks: is this real schema.org, and is it the right kind of markup for the page?"""

from __future__ import annotations

from dataclasses import dataclass, field

from . import vocab
from .nodes import Node, get_values, iter_nodes

CATEGORY_ROOTS = {"product": "Product", "local_business": "LocalBusiness"}

# Fields modeled on Google's rich-result documentation (merchant listings and local business).
# Each entry is (label, alternative dotted paths; any one present counts).
FIELDS = {
    "product": {
        "required": [
            ("name", ["name"]),
            ("image", ["image"]),
            ("offers.price", ["offers.price", "offers.lowPrice", "offers.priceSpecification.price"]),
            ("offers.priceCurrency", ["offers.priceCurrency", "offers.priceSpecification.priceCurrency"]),
        ],
        "recommended": [
            ("description", ["description"]),
            ("brand", ["brand"]),
            ("sku_or_gtin", ["sku", "gtin", "gtin8", "gtin12", "gtin13", "gtin14", "mpn"]),
            ("offers.availability", ["offers.availability"]),
            ("aggregateRating", ["aggregateRating"]),
        ],
    },
    "local_business": {
        "required": [
            ("name", ["name"]),
            ("address", ["address"]),
        ],
        "recommended": [
            ("telephone", ["telephone"]),
            ("url", ["url"]),
            ("openingHours", ["openingHoursSpecification", "openingHours"]),
            ("areaServed", ["areaServed"]),
            ("image", ["image", "logo"]),
            ("aggregateRating", ["aggregateRating"]),
        ],
    },
}


@dataclass
class ValidityResult:
    has_context: bool
    node_count: int
    unknown_types: list[str] = field(default_factory=list)
    unknown_properties: list[str] = field(default_factory=list)
    misplaced_properties: list[str] = field(default_factory=list)  # real property, wrong type
    category_match: bool = False
    main_type: str | None = None
    required_present: list[str] = field(default_factory=list)
    required_missing: list[str] = field(default_factory=list)
    recommended_present: list[str] = field(default_factory=list)

    @property
    def vocab_valid(self) -> bool:
        return not self.unknown_types and not self.unknown_properties

    @property
    def required_coverage(self) -> float:
        total = len(self.required_present) + len(self.required_missing)
        return len(self.required_present) / total if total else 0.0


def _has_context(data: dict) -> bool:
    ctx = data.get("@context")
    if ctx is None and isinstance(data.get("@graph"), list):
        ctx = next((n.get("@context") for n in data["@graph"] if isinstance(n, dict) and n.get("@context")), None)
    return "schema.org" in str(ctx or "")


def detect_category(data: dict) -> str | None:
    """'product' or 'local_business' from the markup's own types, else None."""
    nodes = list(iter_nodes(data))
    found = [(c, _main_node(nodes, c)) for c in CATEGORY_ROOTS]
    found = [(c, n) for c, n in found if n is not None]
    if not found:
        return None
    return min(found, key=lambda cn: (cn[1].path.count("."), cn[1].path.count("[")))[0]


def _main_node(nodes: list[Node], category: str) -> Node | None:
    root = CATEGORY_ROOTS[category]
    matches = [n for n in nodes if any(vocab.is_a(t, root) for t in n.types)]
    if not matches:
        return None
    # Prefer the shallowest match: the page's main entity, not a nested provider/brand.
    return min(matches, key=lambda n: (n.path.count("."), n.path.count("[")))


def check_validity(data: dict, category: str | None) -> ValidityResult:
    """``category=None`` checks the vocabulary only (no type match or required fields)."""
    nodes = list(iter_nodes(data))
    result = ValidityResult(has_context=_has_context(data), node_count=len(nodes))

    for node in nodes:
        known = [t for t in node.types if vocab.is_type(t)]
        result.unknown_types += [t for t in node.types if not vocab.is_type(t)]
        allowed = frozenset().union(*(vocab.allowed_properties(t) for t in known)) if known else None
        for key in node.data:
            if key.startswith("@"):
                continue
            if not vocab.is_property(key):
                result.unknown_properties.append(f"{'/'.join(node.types) or '?'}.{key}")
            elif allowed is not None and vocab.strip_prefix(key) not in allowed:
                result.misplaced_properties.append(f"{'/'.join(known)}.{key}")

    if category is None:
        return result
    main = _main_node(nodes, category)
    if main is not None:
        result.category_match = True
        result.main_type = "/".join(main.types)
        for label, paths in FIELDS[category]["required"]:
            present = any(get_values(main.data, p) for p in paths)
            (result.required_present if present else result.required_missing).append(label)
        for label, paths in FIELDS[category]["recommended"]:
            if any(get_values(main.data, p) for p in paths):
                result.recommended_present.append(label)
    else:
        result.required_missing = [label for label, _ in FIELDS[category]["required"]]
    return result
