"""Score stored replies and write the leaderboard (REPORT.md) and machine-readable results."""

from __future__ import annotations

import json
import statistics
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

from .checks.vocab import vocab_source
from .prompt import PROMPT_VERSION
from .scoring import score_reply


def _cost(record: dict, prices: dict | None) -> float | None:
    if not prices or record.get("input_tokens") is None or record.get("output_tokens") is None:
        return None
    return (record["input_tokens"] * prices["input"] + record["output_tokens"] * prices["output"]) / 1_000_000


def score_runs(runs_dir: Path, docs: dict[str, dict], models: list[dict]) -> list[dict]:
    prices = {m["name"]: m.get("price_per_mtok") for m in models}
    rows = []
    for model_dir in sorted(p for p in runs_dir.iterdir() if p.is_dir()):
        if prices and model_dir.name not in prices:
            continue
        for path in sorted(model_dir.glob("*.json")):
            record = json.loads(path.read_text(encoding="utf-8"))
            doc = docs.get(record["page_id"])
            if doc is None:
                continue  # page removed from the dataset since this run
            base = {"model": record["model"], "error": record.get("error")}
            if record.get("reply") is None:
                rows.append({**base, "page_id": doc["id"], "vertical": doc["vertical"], "parsed": False})
                continue
            row = score_reply(record["reply"], doc)
            row.update(base)
            row["cost_usd"] = _cost(record, prices.get(record["model"]))
            row["latency_s"] = record.get("latency_s")
            rows.append(row)
    return rows


def _mean(values: list[float]) -> float | None:
    return sum(values) / len(values) if values else None


def summarize(rows: list[dict]) -> dict:
    """Aggregate metrics for a group of scored rows."""
    attempted = [r for r in rows if not r.get("error")]
    parsed = [r for r in attempted if r.get("parsed")]
    checked = sum(r.get("values_checked", 0) for r in parsed)
    unsupported = sum(r.get("values_unsupported", 0) for r in parsed)
    compared = sum(r.get("agreement_compared", 0) for r in parsed)
    agreed = sum(r.get("agreement_agreed", 0) for r in parsed)
    costs = [r["cost_usd"] for r in attempted if r.get("cost_usd") is not None]
    latencies = [r["latency_s"] for r in attempted if r.get("latency_s")]
    n = len(attempted) or 1
    return {
        "pages": len(rows),
        "errors": len(rows) - len(attempted),
        "parse_rate": len(parsed) / n,
        "clean_json_rate": sum(r["clean_json"] for r in parsed) / n,
        "vocab_valid_rate": sum(r["vocab_valid"] for r in parsed) / n,
        "category_match_rate": sum(r["category_match"] for r in parsed) / n,
        "required_coverage": _mean([r["required_coverage"] for r in parsed]),
        "values_per_page": checked / len(parsed) if parsed else None,
        "hallucination_rate": unsupported / checked if checked else None,
        "pages_with_hallucination": sum(r["values_unsupported"] > 0 for r in parsed) / n,
        "agreement_rate": agreed / compared if compared else None,
        "agreement_fields": compared,
        "cost_per_page_usd": _mean(costs),
        "total_cost_usd": sum(costs) if costs else None,
        "median_latency_s": statistics.median(latencies) if latencies else None,
    }


def _pct(v: float | None) -> str:
    return "n/a" if v is None else f"{v:.0%}"


def _num(v: float | None, fmt: str = "{:.1f}") -> str:
    return "n/a" if v is None else fmt.format(v)


def _money(v: float | None) -> str:
    if v is None:
        return "n/a"
    return f"${v:.4f}" if v < 0.1 else f"${v:.2f}"


def _vertical_cell(stats: dict) -> str:
    return f"{_pct(stats['hallucination_rate'])} / {_pct(stats['category_match_rate'])}"


def _table(headers: list[str], rows: list[list[str]]) -> str:
    lines = ["| " + " | ".join(headers) + " |", "|" + "|".join("---" for _ in headers) + "|"]
    lines += ["| " + " | ".join(r) + " |" for r in rows]
    return "\n".join(lines)


def _short(value: object, limit: int = 60) -> str:
    text = json.dumps(value, ensure_ascii=False) if not isinstance(value, str) else value
    text = text.replace("|", "\\|").replace("\n", " ")
    return text if len(text) <= limit else text[: limit - 1] + "…"


def build_report(rows: list[dict], dataset_label: str) -> tuple[str, dict]:
    by_model: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        by_model[r["model"]].append(r)
    summary = {m: summarize(rs) for m, rs in by_model.items()}
    order = sorted(
        summary, key=lambda m: (summary[m]["hallucination_rate"] is None, summary[m]["hallucination_rate"] or 0)
    )

    verticals = sorted({r["vertical"] for r in rows})
    by_vertical = {m: {v: summarize([r for r in by_model[m] if r["vertical"] == v]) for v in verticals} for m in order}

    md = [f"# JSON-LD faithfulness benchmark: results ({dataset_label})", ""]
    md.append(
        f"_Generated {date.today().isoformat()} · prompt {PROMPT_VERSION} · {vocab_source()} · "
        f"{len({r['page_id'] for r in rows})} pages_"
    )
    md += [
        "",
        "## Leaderboard",
        "",
        "Sorted by hallucination rate (lower is better). A hallucinated value is one that cannot be "
        "traced to the page text the model was given.",
        "",
    ]
    md.append(
        _table(
            [
                "Model",
                "Hallucination rate",
                "Pages with ≥1 hallucination",
                "Right type",
                "Valid vocab",
                "Required fields",
                "Values / page",
                "Agrees with site markup",
                "Cost / page",
                "Median latency",
            ],
            [
                [
                    m,
                    _pct(s["hallucination_rate"]),
                    _pct(s["pages_with_hallucination"]),
                    _pct(s["category_match_rate"]),
                    _pct(s["vocab_valid_rate"]),
                    _pct(s["required_coverage"]),
                    _num(s["values_per_page"]),
                    f"{_pct(s['agreement_rate'])} (n={s['agreement_fields']})",
                    _money(s["cost_per_page_usd"]),
                    _num(s["median_latency_s"], "{:.1f}s"),
                ]
                for m, s in ((m, summary[m]) for m in order)
            ],
        )
    )

    md += ["", "## By vertical", ""]
    md.append(
        _table(
            ["Model"] + [f"{v}: hallucination / right type" for v in verticals],
            [[m] + [_vertical_cell(by_vertical[m][v]) for v in verticals] for m in order],
        )
    )

    kinds = Counter()
    per_model_kind: dict[str, Counter] = {m: Counter() for m in order}
    for r in rows:
        for u in r.get("unsupported", []):
            kinds[u["kind"]] += 1
            per_model_kind[r["model"]][u["kind"]] += 1
    if kinds:
        top_kinds = [k for k, _ in kinds.most_common(8)]
        md += ["", "## What gets made up", "", "Unsupported values by kind of field:", ""]
        md.append(_table(["Model"] + top_kinds, [[m] + [str(per_model_kind[m][k]) for k in top_kinds] for m in order]))

        md += ["", "## Examples of unsupported values", ""]
        examples = [(r["model"], r["page_id"], u) for r in rows for u in r.get("unsupported", [])]
        md.append(
            _table(
                ["Model", "Page", "Field", "Value", "Why"],
                [[m, p, f"`{u['path']}`", _short(u["value"]), u["note"]] for m, p, u in examples[:25]],
            )
        )

    disagreements = [(r["model"], r["page_id"], d) for r in rows for d in r.get("disagreements", [])]
    if disagreements:
        md += [
            "",
            "## Disagreements with the site's own markup",
            "",
            "The site's markup is not ground truth (it can be stale or hold data the page doesn't show), "
            "so these are leads to read, not automatic errors.",
            "",
        ]
        md.append(
            _table(
                ["Model", "Page", "Field", "Model said", "Site markup says"],
                [[m, p, d["field"], _short(d["model"]), _short(d["site"])] for m, p, d in disagreements[:15]],
            )
        )

    invalid = Counter(t for r in rows for t in r.get("unknown_types", []))
    if invalid:
        md += [
            "",
            "## Types that don't exist in schema.org",
            "",
            ", ".join(f"`{t}` ×{n}" for t, n in invalid.most_common(15)),
        ]

    failures = [
        (r["model"], r["page_id"], r.get("error") or r.get("parse_error"))
        for r in rows
        if r.get("error") or not r.get("parsed")
    ]
    if failures:
        md += ["", "## Failed calls or unparseable replies", ""]
        md += [f"- {m} / {p}: {_short(e or 'unparseable', 140)}" for m, p, e in failures[:20]]

    md += ["", "---", "See the README for how each metric is computed and what it does not measure.", ""]
    return "\n".join(md), {"summary": summary, "by_vertical": by_vertical}


def write_report(rows: list[dict], out_dir: Path, dataset_label: str) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    markdown, data = build_report(rows, dataset_label)
    (out_dir / "REPORT.md").write_text(markdown, encoding="utf-8")
    (out_dir / "summary.json").write_text(json.dumps(data, indent=2), encoding="utf-8")
    with (out_dir / "scores.jsonl").open("w", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps({k: v for k, v in r.items() if k != "leaf_checks"}, ensure_ascii=False) + "\n")
    return out_dir / "REPORT.md"
