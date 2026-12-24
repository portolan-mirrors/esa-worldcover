#!/usr/bin/env python3
"""The generated tree is complete: every collection has its stac-geoparquet
index, one row per item, and every tile in the release state has an item.

Run after tools/build_catalog.py (CI builds the tree from the published state
first). Fails when a collection has no items.parquet, when the parquet lacks
a stac-geoparquet column, or when the counts of tiles, item files, subcatalog
item links and parquet rows disagree.
"""
import json
import re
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
    # grouping puts them. Compare the id sets, not only the counts: a
    # missing tile replaced by another id, or one item linked twice while
    # another is orphaned, keeps the counts equal.
    item_files = sorted(p for p in cdir.rglob("*.json")
                        if p.stem == p.parent.name and p.parent != cdir)
    file_ids = [p.stem for p in item_files]
    link_targets = []
    for sub in cdir.rglob("catalog.json"):
        for link in json.loads(sub.read_text())["links"]:
            if link["rel"] == "item":
                link_targets.append((sub.parent / link["href"]).resolve())
    linked_ids = [p.stem for p in link_targets]
    state_path = STATE / f"{cid}.json"
    if not state_path.exists():
        failures.append(f"{cid}: no release state at {state_path}; build the tree first")
        continue
    pairs = [(re.search(r"_([NS]\d{2}[EW]\d{3})_Map\.tif$", k).group(1), m.get("sha256"))
             for k, m in json.loads(state_path.read_text())["tiles"].items()]
    state_ids = sorted(t for t, _ in pairs)  # kept as a list: duplicates fail below
    digests = dict(pairs)
    # Every item's own id must be its folder's tile, and its map checksum
    # the state's digest of that tile.
    item_ids = []
    for path in item_files:
        item = json.loads(path.read_text())
        item_ids.append(item["id"])
        if item["id"] != path.stem:
            failures.append(f"{cid}: {path.name} holds the item {item['id']}")
        m = item["assets"]["map"]
        # ESA's tiles are one band of class codes: the map asset must say so.
        if m.get("nodata") != 0 or not m.get("classification:classes") or "bands" in m:
            failures.append(f"{cid}: {path.stem} map asset lost its nodata or classes")
        checksum = item["assets"]["map"].get("file:checksum")
        if not digests.get(path.stem) or checksum != "1220" + digests[path.stem]:
            failures.append(f"{cid}: {path.stem} map checksum is not the state's sha256")
    ids = table.column("id").to_pylist()
    sets = {"tiles in state": state_ids, "item files": file_ids, "item ids": item_ids,
            "item links": linked_ids, "parquet rows": ids}
    counts = {k: len(v) for k, v in sets.items()}
    for name, values in sets.items():
        if len(values) != len(set(values)):
            failures.append(f"{cid}: duplicate ids among the {name}")
        if set(values) != set(state_ids):
            failures.append(f"{cid}: {name} differ from the tiles in state: "
                            f"missing {sorted(set(state_ids) - set(values))[:5]}, "
                            f"unexpected {sorted(set(values) - set(state_ids))[:5]}")
    if sorted(set(link_targets)) != sorted(set(p.resolve() for p in item_files)):
        failures.append(f"{cid}: the item links do not resolve to exactly the item files")
    # A parquet row has no folder of its own: its links must be absolute.
    for links in table.column("links").to_pylist()[:50]:
        if any("://" not in link["href"] for link in links):
            failures.append(f"{cid}: items.parquet holds a relative link")
            break
    # A local overview (CI builds without one) must be the display COG that
    # portolan check's data pass accepts: RGBA, statistics on every band.
    ov = cdir / "overview.tif"
    if ov.exists():
        import rasterio
        from rasterio.enums import ColorInterp
        with rasterio.open(ov) as src:
            if src.count != 4 or src.colorinterp[3] != ColorInterp.alpha:
                failures.append(f"{cid}: overview.tif is not RGBA")
            for band in range(1, src.count + 1):
                tags = src.tags(band)
                if not all(f"STATISTICS_{k}" in tags for k in ("MINIMUM", "MAXIMUM", "MEAN",
                                                                 "STDDEV")):
                    failures.append(f"{cid}: overview band {band} has no embedded statistics")
    print(f"ok  {cid}: {counts}")

if failures:
    print("\n".join(f"FAIL {f}" for f in failures))
    sys.exit(1)
print("generated tree complete")
