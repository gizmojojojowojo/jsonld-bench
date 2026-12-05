"""Build the compact schema.org vocabulary file used by the validity checks.

Usage:
    git clone --depth 1 --filter=blob:none --sparse https://github.com/schemaorg/schemaorg /tmp/schemaorg
    cd /tmp/schemaorg && git sparse-checkout set --no-cone '/data/releases/<VERSION>/*-current-https-*.csv'
    python scripts/build_vocab.py /tmp/schemaorg/data/releases/<VERSION> src/jsonld_bench/data/schemaorg_vocab.json

The output stores, for every schema.org type, its direct parent types and only the
properties it declares itself (inherited ones are resolved at runtime), plus every
enumeration member (e.g. InStock -> ItemAvailability) and every property name.
"""

from __future__ import annotations

import csv
import json
import sys
from pathlib import Path


def _labels(cell: str) -> list[str]:
    return [p.strip().rsplit("/", 1)[-1] for p in cell.split(",") if p.strip()]


def build(release_dir: Path) -> dict:
    types_csv = next(release_dir.glob("*current-https-types.csv"))
    props_csv = next(release_dir.glob("*current-https-properties.csv"))

    all_props: dict[str, set[str]] = {}
    parents: dict[str, list[str]] = {}
    enum_members: dict[str, str] = {}

    for row in csv.DictReader(types_csv.open(encoding="utf-8")):
        label = row["label"]
        if row["enumerationtype"]:
            enum_members[label] = _labels(row["enumerationtype"])[0]
            continue
        parents[label] = _labels(row["subTypeOf"])
        all_props[label] = set(_labels(row["properties"]))

    # Keep only the properties each type adds on top of its parents.
    types: dict[str, dict] = {}
    for label, props in all_props.items():
        inherited: set[str] = set()
        for parent in parents[label]:
            inherited |= all_props.get(parent, set())
        types[label] = {"parents": parents[label], "props": sorted(props - inherited)}

    properties = sorted(row["label"] for row in csv.DictReader(props_csv.open(encoding="utf-8")))

    return {
        "source": f"schema.org release {release_dir.name}",
        "license": "CC BY-SA 3.0 (https://schema.org/docs/terms.html)",
        "types": types,
        "enum_members": enum_members,
        "properties": properties,
    }


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    vocab = build(Path(sys.argv[1]))
    out = Path(sys.argv[2])
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(vocab, separators=(",", ":")), encoding="utf-8")
    print(
        f"wrote {out}: {len(vocab['types'])} types, {len(vocab['properties'])} properties, "
        f"{len(vocab['enum_members'])} enumeration members"
    )
