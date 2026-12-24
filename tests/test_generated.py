#!/usr/bin/env python3
"""The generated tree is complete: every collection has its stac-geoparquet
index, one row per item, and every tile in the release state has an item.

Run after tools/build_catalog.py (CI builds the tree from the published state
first). Fails when a collection has no items.parquet, when the parquet lacks
a stac-geoparquet column, or when the counts of tiles, item files, subcatalog
item links and parquet rows disagree.
"""
import json
import sys
from pathlib import Path

import pyarrow.parquet as pq

ROOT = Path(__file__).resolve().parent.parent
CATALOG = ROOT / "catalog"
STATE = ROOT / "work" / "state"
REQUIRED = {"id", "stac_version", "assets", "bbox", "geometry", "collection"}

failures = []
root = json.loads((CATALOG / "catalog.json").read_text())
children = [link["href"] for link in root["links"] if link["rel"] == "child"]
if not children:
    failures.append("the root catalog has no child collection")
for href in children:
    cpath = (CATALOG / href).resolve()
    cdir = cpath.parent
    coll = json.loads(cpath.read_text())
    cid = coll["id"]
    parquet = cdir / "items.parquet"
    if not parquet.exists():
        failures.append(f"{cid}: items.parquet is missing")
        continue
    if coll["assets"].get("items", {}).get("roles") != ["collection-mirror"]:
        failures.append(f"{cid}: no collection-mirror asset for items.parquet")
    table = pq.read_table(parquet)
    missing = REQUIRED - set(table.column_names)
    if missing:
        failures.append(f"{cid}: items.parquet lacks {sorted(missing)}")
    # Items sit at <subcatalogs...>/<id>/<id>.json, at whatever depth the
    # grouping puts them.
    item_files = sorted(p for p in cdir.rglob("*.json")
                        if p.stem == p.parent.name and p.parent != cdir)
    linked = 0
    for sub in cdir.rglob("catalog.json"):
        linked += sum(1 for link in json.loads(sub.read_text())["links"] if link["rel"] == "item")
    state_path = STATE / f"{cid}.json"
    tiles = len(json.loads(state_path.read_text())["tiles"]) if state_path.exists() else None
    counts = {"parquet rows": table.num_rows, "item files": len(item_files),
              "item links": linked}
    if tiles is not None:
        counts["tiles in state"] = tiles
    if len(set(counts.values())) != 1:
        failures.append(f"{cid}: counts disagree {counts}")
    ids = table.column("id").to_pylist()
    if len(ids) != len(set(ids)):
        failures.append(f"{cid}: duplicate item ids in items.parquet")
    for path in item_files[:: max(1, len(item_files) // 50)]:
        asset = json.loads(path.read_text())["assets"]["map"]
        if not str(asset.get("file:checksum", "")).startswith("1220"):
            failures.append(f"{path.relative_to(ROOT)}: map has no sha256 file:checksum")
    print(f"ok  {cid}: {counts}")

if failures:
    print("\n".join(f"FAIL {f}" for f in failures))
    sys.exit(1)
print("generated tree complete")
