"""Command line: fetch → run → report (or `all`)."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .dataset import build_documents, load_documents, load_manifest
from .report import score_runs, write_report
from .run import load_models, run_model


def _split(value: str | None) -> list[str] | None:
    return [v.strip() for v in value.split(",") if v.strip()] if value else None


def cmd_fetch(args: argparse.Namespace) -> int:
    specs = load_manifest(Path(args.manifest))
    if args.only:
        wanted = set(_split(args.only) or [])
        specs = [s for s in specs if s.id in wanted]
    width = max((len(s.id) for s in specs), default=10)
    total = len(specs)
    done = 0

    def show(page_id: str, status: str) -> None:
        nonlocal done
        done += 1
        print(f"[{done:>{len(str(total))}}/{total}] {page_id:<{width}}  {status}", flush=True)

    statuses = build_documents(
        specs,
        Path(args.pages_dir),
        raw_dir=Path(args.raw_dir) if args.raw_dir else None,
        force=args.force,
        delay_s=args.delay,
        timeout=args.timeout,
        on_status=show,
    )
    ok = sum(1 for _, s in statuses if s in ("ok", "cached"))
    print(f"\n{ok}/{len(statuses)} pages ready in {args.pages_dir}")
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    models_path = Path(args.models)
    models = load_models(models_path, _split(args.only_models))
    docs = load_documents(Path(args.pages_dir))
    if args.limit:
        docs = docs[: args.limit]
    if not docs:
        print(f"no page documents in {args.pages_dir}; run `jsonld-bench fetch` first", file=sys.stderr)
        return 1
    failed: list[str] = []
    for spec in models:
        counts = run_model(
            spec,
            docs,
            Path(args.runs_dir),
            Path(args.cache_dir),
            offline=args.offline,
            workers=args.workers,
            base_dir=models_path.parent.parent,
        )
        print(f"{spec['name']:<28} new={counts['ok']} cached={counts['cached']} errors={counts['error']}")
        if counts["first_error"]:
            print(f"  first error: {counts['first_error'][:300]}", file=sys.stderr)
        if counts["error"] and not counts["ok"] and not counts["cached"]:
            failed.append(spec["name"])
    if failed:
        # Exit non-zero so CI shows a red failure instead of a misleading green check.
        print(f"every call failed for: {', '.join(failed)}", file=sys.stderr)
        return 1
    return 0


def cmd_report(args: argparse.Namespace) -> int:
    models = load_models(Path(args.models))
    docs = {d["id"]: d for d in load_documents(Path(args.pages_dir))}
    rows = score_runs(Path(args.runs_dir), docs, models)
    if not rows:
        print(f"no runs found in {args.runs_dir}; run `jsonld-bench run` first", file=sys.stderr)
        return 1
    path = write_report(rows, Path(args.out), args.label)
    print(f"wrote {path}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="jsonld-bench", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    def common(p: argparse.ArgumentParser) -> None:
        p.add_argument("--pages-dir", default="data/pages", help="extracted page documents")
        p.add_argument("--runs-dir", default="results/runs", help="stored model replies")
        p.add_argument("--models", default="config/models.yaml")

    p = sub.add_parser("fetch", help="download and extract the pages in a manifest")
    p.add_argument("--manifest", default="data/pages.yaml")
    p.add_argument("--pages-dir", default="data/pages")
    p.add_argument("--raw-dir", default="data/raw", help="keep raw HTML here ('' to skip)")
    p.add_argument("--only", help="comma-separated page ids")
    p.add_argument("--force", action="store_true", help="re-download pages that already exist")
    p.add_argument("--delay", type=float, default=1.0, help="seconds between downloads")
    p.add_argument("--timeout", type=float, default=20.0, help="seconds to wait for each page")
    p.set_defaults(func=cmd_fetch)

    p = sub.add_parser("run", help="ask each model for JSON-LD for each page")
    common(p)
    p.add_argument("--only-models", help="comma-separated model names (overrides 'enabled')")
    p.add_argument("--cache-dir", default=".cache/completions")
    p.add_argument("--offline", action="store_true", help="only use cached replies; never call an API")
    p.add_argument("--limit", type=int, help="only the first N pages (cheap smoke test)")
    p.add_argument("--workers", type=int, default=4)
    p.set_defaults(func=cmd_run)

    p = sub.add_parser("report", help="score stored replies and write REPORT.md")
    common(p)
    p.add_argument("--out", default="results")
    p.add_argument("--label", default="real pages")
    p.set_defaults(func=cmd_report)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
