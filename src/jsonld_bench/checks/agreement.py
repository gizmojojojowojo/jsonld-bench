"""Compare model output with the markup the site already publishes (when it has any).

The site's own JSON-LD is a *silver* label, not ground truth: it can be stale, and it can
contain data that is not visible on the page (SKUs, GTINs) which the model never saw. So this
only scores fields that both sides filled in, and reports disagreements for a human to read.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .faithfulness import _as_number, normalize_text
from .nodes import get_values, iter_nodes
from .validity import _main_node

KEY_FIELDS = {
    "product": {
        "name": ["name"],
        "price": ["offers.price", "offers.lowPrice", "offers.priceSpecification.price"],
        "priceCurrency": ["offers.priceCurrency", "offers.priceSpecification.priceCurrency"],
        "brand": ["brand.name", "brand"],
        "ratingValue": ["aggregateRating.ratingValue"],
        "reviewCount": ["aggregateRating.reviewCount", "aggregateRating.ratingCount"],
    },
    "local_business": {
        "name": ["name"],
        "telephone": ["telephone"],
        "streetAddress": ["address.streetAddress"],
        "postalCode": ["address.postalCode"],
        "addressLocality": ["address.addressLocality"],
    },
}


@dataclass
class AgreementResult:
    has_reference: bool
    compared: int = 0
    agreed: int = 0
    disagreements: list[dict] = field(default_factory=list)

    @property
    def rate(self) -> float | None:
        return self.agreed / self.compared if self.compared else None


def _first_scalar(node: dict, paths: list[str]) -> object | None:
    for path in paths:
        for value in get_values(node, path):
            if isinstance(value, (str, int, float)) and not isinstance(value, bool):
                return value
    return None


def _same(field_name: str, a: object, b: object) -> bool:
    if field_name in ("price", "ratingValue", "reviewCount"):
        na, nb = _as_number(a), _as_number(b)
        return na is not None and nb is not None and abs(na - nb) < 0.01
    if field_name == "telephone":
        return re.sub(r"\D", "", str(a))[-10:] == re.sub(r"\D", "", str(b))[-10:]
    na, nb = normalize_text(str(a)), normalize_text(str(b))
    return bool(na) and (na == nb or na in nb or nb in na)


def check_agreement(data: dict, reference_blocks: list, category: str) -> AgreementResult:
    reference_nodes = [n for block in reference_blocks for n in iter_nodes(block)]
    ref_main = _main_node(reference_nodes, category) if reference_nodes else None
    if ref_main is None:
        return AgreementResult(has_reference=False)
    model_main = _main_node(list(iter_nodes(data)), category)
    result = AgreementResult(has_reference=True)
    if model_main is None:
        return result
    for field_name, paths in KEY_FIELDS[category].items():
        ref_value = _first_scalar(ref_main.data, paths)
        model_value = _first_scalar(model_main.data, paths)
        if ref_value is None or model_value is None:
            continue
        result.compared += 1
        if _same(field_name, model_value, ref_value):
            result.agreed += 1
        else:
            result.disagreements.append({"field": field_name, "model": model_value, "site": ref_value})
    return result
