#!/usr/bin/env python3
"""Offline checks of the change detection and the tile grouping.

No network: the bucket listing, the HEAD of a doc and the tile hash are
replaced by fakes. Covers: a first run hashes everything; an unchanged
listing hashes nothing and keeps `synced`; a changed ETag rehashes one tile
and moves `synced`; a removed tile is reported and dropped; the overview
record is dropped when tiles change; the macrotile of a tile.
"""
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import build_catalog  # noqa: E402
import upstream  # noqa: E402

failures = []


def check(cond, msg):
    print(("ok   " if cond else "FAIL ") + msg)
    if not cond:
        failures.append(msg)


def key(tile):
    return f"v200/2021/map/ESA_WorldCover_10m_2021_v200_{tile}_Map.tif"


LISTING = {}
HASHED = []


class FakeS3:
    def head_object(self, Bucket, Key):
        from datetime import datetime, timezone
        return {"ContentLength": 10, "ETag": '"doc-etag"',
                "LastModified": datetime(2022, 10, 26, tzinfo=timezone.utc)}


def fake_hash(k, size):
    HASHED.append(k)
    return f"sha-{k[-16:]}-{LISTING.get(k, {}).get('etag', 'doc')}"


upstream.listing = lambda release, client=None: json.loads(json.dumps(LISTING))
upstream.sha256_of = fake_hash
upstream.s3 = lambda: FakeS3()

with tempfile.TemporaryDirectory() as tmp:
    path = Path(tmp) / "state.json"
    for t in ("N00E009", "N51E003"):
        LISTING[key(t)] = {"size": 100, "etag": "a", "last_modified": "2022-10-26T12:00:00Z"}
    s = upstream.update_state("v200/2021", path, docs=["v200/2021/docs/x.pdf"])
    check(len(HASHED) == 3, "a first run hashes every tile and doc")
    check(s["any_change"], "a first run is a change")
    first = json.loads(path.read_text())
    check(first["tiles"][key("N00E009")]["sha256"].startswith("sha-"), "the sha256 is stored")

    HASHED.clear()
    state = json.loads(path.read_text())
    state["overview"] = {"size": 1}
    path.write_text(json.dumps(state))
    s = upstream.update_state("v200/2021", path, docs=["v200/2021/docs/x.pdf"])
    again = json.loads(path.read_text())
    check(not HASHED and not s["any_change"], "an unchanged listing hashes nothing")
    check(again["synced"] == first["synced"], "an unchanged listing keeps synced")
    check("overview" in again, "an unchanged listing keeps the overview record")

    HASHED.clear()
    LISTING[key("N00E009")]["etag"] = "b"
    del LISTING[key("N51E003")]
    s = upstream.update_state("v200/2021", path, docs=["v200/2021/docs/x.pdf"])
    third = json.loads(path.read_text())
    check(HASHED == [key("N00E009")], "a changed ETag rehashes that tile only")
    check(s["changed"] == [key("N00E009")] and s["removed"] == [key("N51E003")],
          "the summary names the changed and the removed tile")
    check(key("N51E003") not in third["tiles"], "a removed tile leaves the state")
    check("overview" not in third, "a tile change drops the stale overview record")

for tile, macro in {"N00E009": "S30E000", "N36E003": "N30E000", "S60W027": "S90W060",
                    "N81E048": "N30E000", "S57E177": "S90E120", "N27W180": "S30W180",
                    "S30W063": "S30W120"}.items():
    check(build_catalog.macrotile(tile) == macro, f"{tile} is in macrotile {macro}")

check(build_catalog.coll_id("v200/2021") == "worldcover-2021-v200", "collection id")

if failures:
    sys.exit(1)
print("sync logic ok")
