"""Run every configured model over every page document and store the raw replies."""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import yaml

from .extract import model_input
from .prompt import PROMPT_VERSION, SYSTEM, build_user_message
from .providers import CachedProvider, ProviderError, make_provider


def load_models(path: Path, only: list[str] | None = None) -> list[dict]:
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    defaults = raw.get("defaults", {})
    models = []
    for spec in raw["models"]:
        merged = {**defaults, **spec}
        if only and merged["name"] not in only:
            continue
        if not only and merged.get("enabled", True) is False:
            continue
        models.append(merged)
    if only:
        missing = set(only) - {m["name"] for m in models}
        if missing:
            raise ValueError(f"unknown model name(s): {sorted(missing)}")
    return models


def run_model(
    spec: dict,
    docs: list[dict],
    runs_dir: Path,
    cache_dir: Path,
    *,
    offline: bool = False,
    workers: int = 4,
    base_dir: Path | None = None,
) -> dict:
    inner = make_provider(spec, base_dir=base_dir)
    model_key = f"{spec['provider']}:{spec.get('model', spec['name'])}:{PROMPT_VERSION}"
    provider = CachedProvider(inner, cache_dir, offline=offline, model_key=model_key)
    out_dir = runs_dir / spec["name"]
    out_dir.mkdir(parents=True, exist_ok=True)
    counts: dict = {"ok": 0, "cached": 0, "error": 0, "first_error": None}

    def one(doc: dict) -> dict:
        record = {"model": spec["name"], "page_id": doc["id"], "prompt_version": PROMPT_VERSION}
        try:
            completion = provider.complete(SYSTEM, build_user_message(model_input(doc)), page_id=doc["id"])
        except (ProviderError, OSError) as exc:
            record.update({"reply": None, "error": str(exc)})
            return record
        record.update(
            {
                "reply": completion.text,
                "input_tokens": completion.input_tokens,
                "output_tokens": completion.output_tokens,
                "latency_s": round(completion.latency_s, 3),
                "cached": completion.cached,
                "error": None,
            }
        )
        return record

    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        futures = [pool.submit(one, doc) for doc in docs]
        for future in as_completed(futures):
            record = future.result()
            (out_dir / f"{record['page_id']}.json").write_text(
                json.dumps(record, indent=2, ensure_ascii=False), encoding="utf-8"
            )
            if record["error"]:
                counts["error"] += 1
                counts["first_error"] = counts["first_error"] or record["error"]
            elif record.get("cached"):
                counts["cached"] += 1
            else:
                counts["ok"] += 1
    return counts
