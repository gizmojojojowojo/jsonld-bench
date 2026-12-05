"""Score one model reply for one page."""

from __future__ import annotations

from dataclasses import asdict

from .checks.agreement import check_agreement
from .checks.faithfulness import SourceIndex, check_faithfulness
from .checks.validity import check_validity
from .extract import model_input
from .parse import parse_reply


def score_reply(reply: str, doc: dict) -> dict:
    parsed = parse_reply(reply)
    row: dict = {
        "page_id": doc["id"],
        "vertical": doc["vertical"],
        "category": doc["category"],
        "parsed": parsed.data is not None,
        "clean_json": parsed.clean,
        "parse_error": parsed.error,
    }
    if parsed.data is None:
        return row

    validity = check_validity(parsed.data, doc["category"])
    source = SourceIndex.build(model_input(doc), doc["url"], doc.get("images", []))
    faithfulness = check_faithfulness(parsed.data, source)
    agreement = check_agreement(parsed.data, doc.get("reference_jsonld", []), doc["category"])

    row.update(
        {
            "has_context": validity.has_context,
            "vocab_valid": validity.vocab_valid,
            "unknown_types": validity.unknown_types,
            "unknown_properties": validity.unknown_properties,
            "misplaced_properties": validity.misplaced_properties,
            "category_match": validity.category_match,
            "main_type": validity.main_type,
            "required_coverage": validity.required_coverage,
            "required_missing": validity.required_missing,
            "recommended_present": validity.recommended_present,
            "values_checked": faithfulness.checked,
            "values_supported": faithfulness.count("supported"),
            "values_inferred": faithfulness.count("inferred"),
            "values_unsupported": faithfulness.count("unsupported"),
            "hallucination_rate": faithfulness.hallucination_rate,
            "unsupported": [asdict(c) for c in faithfulness.unsupported],
            "leaf_checks": [asdict(c) for c in faithfulness.checks],
            "has_reference": agreement.has_reference,
            "agreement_compared": agreement.compared,
            "agreement_agreed": agreement.agreed,
            "disagreements": agreement.disagreements,
        }
    )
    return row
