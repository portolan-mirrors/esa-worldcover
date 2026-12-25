#!/usr/bin/env python3
"""Offline checks of the change detection, the state upload, the publish
preflight and the generator's fallbacks.

No network: the bucket listing, the HEAD of a doc and the tile hash are
replaced by fakes. Covers: a first run hashes everything and marks the
release pending; an unchanged listing hashes nothing and keeps `synced`; a
changed ETag rehashes one tile; a removed tile is reported and dropped; the
overview record is dropped when tiles change and kept on a doc-only change;
--no-hash reads no doc; publish_state uploads exactly the indexed states;
the preflight refuses a placeholder root and a stale overview; a release
without the recipe tiles still builds its docs; parquet rows get absolute
links; the macrotile and block of a tile.
"""
import json

import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import build_catalog  # noqa: E402
import preflight  # noqa: E402
import publish_state  # noqa: E402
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
    etag = '"doc-etag"'

    def head_object(self, Bucket, Key):
        from datetime import datetime, timezone
        return {"ContentLength": 10, "ETag": self.etag,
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
    state["tiles"][key("N00E009")]["md5"] = "copied-md5"
    path.write_text(json.dumps(state))
    s = upstream.update_state("v200/2021", path, docs=["v200/2021/docs/x.pdf"])
    again = json.loads(path.read_text())
    check(not HASHED and not s["any_change"], "an unchanged listing hashes nothing")
    check(again["tiles"][key("N00E009")].get("md5") == "copied-md5",
          "an unchanged tile keeps the MD5 of its copy")
    check(again["synced"] == first["synced"], "an unchanged listing keeps synced")
    check("overview" in again, "an unchanged listing keeps the overview record")

    HASHED.clear()
    LISTING[key("N00E009")]["etag"] = "b"
    del LISTING[key("N51E003")]
    s = upstream.update_state("v200/2021", path, docs=["v200/2021/docs/x.pdf"])
    third = json.loads(path.read_text())
    check(HASHED == [key("N00E009")], "a changed ETag rehashes that tile only")
    check("md5" not in third["tiles"][key("N00E009")], "a changed tile loses the old copy's MD5")
    check(s["changed"] == [key("N00E009")] and s["removed"] == [key("N51E003")],
          "the summary names the changed and the removed tile")
    check(key("N51E003") not in third["tiles"], "a removed tile leaves the state")
    check("overview" not in third, "a tile change drops the stale overview record")
    check(third.get("pending") == ["catalog", "rasters"], "a tile change leaves rasters pending")

    # A doc-only change keeps the overview and asks for the catalog only.
    third.pop("pending")
    third["overview"] = {"size": 1}
    path.write_text(json.dumps(third))
    HASHED.clear()
    FakeS3.etag = '"doc-etag-2"'
    s = upstream.update_state("v200/2021", path, docs=["v200/2021/docs/x.pdf"])
    fourth = json.loads(path.read_text())
    check(s["docs_changed"] and not s["tiles_changed"], "a new doc ETag is a doc-only change")
    check("overview" in fourth and fourth.get("pending") == ["catalog"],
          "a doc-only change keeps the overview and leaves only the catalog pending")
    check(HASHED == ["v200/2021/docs/x.pdf"], "a doc-only change hashes the doc only")

    # --no-hash reads no object, documents included.
    HASHED.clear()
    FakeS3.etag = '"doc-etag-3"'
    upstream.update_state("v200/2021", path, hash_missing=False,
                          docs=["v200/2021/docs/x.pdf"])
    check(not HASHED, "--no-hash hashes no doc")
    HASHED.clear()
    upstream.update_state("v200/2021", path, docs=["v200/2021/docs/x.pdf"])
    check(HASHED == ["v200/2021/docs/x.pdf"], "a later hashing run fills the missing doc digest")

# publish_state uploads exactly the states releases.json lists.
with tempfile.TemporaryDirectory() as tmp:
    d = Path(tmp)
    (d / "releases.json").write_text(json.dumps({"releases": ["v200/2021"]}))
    (d / "worldcover-2021-v200.json").write_text(json.dumps({"release": "v200/2021"}))
    (d / "x.json").write_text("{}")
    names = [p.name for p in publish_state.state_files(d)]
    check(names == ["worldcover-2021-v200.json", "releases.json"],
          "publish_state uploads the indexed states, then the index, and nothing else")
    (d / "releases.json").write_text(json.dumps({"releases": ["v200/2021", "v300/2024"]}))
    try:
        publish_state.state_files(d)
        check(False, "publish_state refuses an index that lists a missing state")
    except SystemExit:
        check(True, "publish_state refuses an index that lists a missing state")
    (d / "releases.json").write_text(json.dumps({"releases": ["v200/2021"]}))
    (d / "worldcover-2021-v200.json").write_text(
        json.dumps({"release": "v200/2021", "pending": ["catalog"]}))
    try:
        publish_state.state_files(d)
        check(False, "publish_state refuses a state with a pending rebuild")
    except SystemExit:
        check(True, "publish_state refuses a state with a pending rebuild")

# The preflight refuses a placeholder root and a stale local overview.
with tempfile.TemporaryDirectory() as tmp:
    base = Path(tmp)
    (base / "catalog.json").write_text(json.dumps({"id": "example-catalog", "links": []}))
    found = preflight.problems(base)
    check(any("placeholder" in p for p in found), "the preflight refuses the template root")
    (base / "catalog.json").write_text(json.dumps(
        {"id": "esa-worldcover", "links": [{"rel": "child", "href": "./c/collection.json"}]}))
    (base / "c").mkdir()
    (base / "c" / "items.parquet").write_bytes(b"rows")
    (base / "c" / "overview.tif").write_bytes(b"old")
    (base / "c" / "collection.json").write_text(json.dumps({"id": "c", "assets": {
        "items": {"href": "./items.parquet", "file:size": 4,
                  "file:checksum": preflight.sha256_multihash(base / "c" / "items.parquet")},
        "overview": {"href": "./overview.tif", "file:size": 3, "file:checksum": "1220" + "0" * 64},
    }}))
    found = preflight.problems(base)
    check(len(found) == 1 and "overview.tif" in found[0], "the preflight refuses a stale overview")
    (base / "c" / "overview.tif").unlink()
    check(preflight.problems(base) == [], "a tree without a local overview passes the preflight")
    (base / "worldcover-2030-v900").mkdir()
    check(any("not a child" in p for p in preflight.problems(base)),
          "the preflight refuses a release directory the root does not link")
    (base / "worldcover-2030-v900").rmdir()
    coll = json.loads((base / "c" / "collection.json").read_text())
    del coll["assets"]["overview"]
    (base / "c" / "collection.json").write_text(json.dumps(coll))
    (base / "c" / "overview.tif").write_bytes(b"old")
    found = preflight.problems(base)
    check(any("no overview asset" in p for p in found)
          and any("does not point at it" in p for p in found),
          "the preflight refuses a collection without its overview, and an undeclared file")
    states = base / "state"
    states.mkdir()
    (states / "worldcover-2021-v200.json").write_text(json.dumps({"pending": ["rasters"]}))
    check(any("waits for" in p for p in preflight.problems(base, states)),
          "the preflight refuses a pending release state")

for tile, macro in {"N00E009": "S30E000", "N36E003": "N30E000", "S60W027": "S90W060",
                    "N81E048": "N30E000", "S57E177": "S90E120", "N27W180": "S30W180",
                    "S30W063": "S30W120"}.items():
    check(build_catalog.macrotile(tile) == macro, f"{tile} is in macrotile {macro}")

check(build_catalog.coll_id("v200/2021") == "worldcover-2021-v200", "collection id")
for tile, blk in {"N00E009": "S06E000", "N51E003": "N42E000", "S57E177": "S66E168",
                  "N81W066": "N78W072"}.items():
    check(build_catalog.block(tile) == blk, f"{tile} is in block {blk}")
    check(build_catalog.macrotile(blk) == build_catalog.macrotile(tile),
          f"block {blk} sits inside the macrotile of {tile}")

# A release without the tiles the recipes prefer still builds its docs.
fake = {"release": "v300/2024", "synced": "2026-01-01T00:00:00Z", "tiles": {
    f"v300/2024/map/ESA_WorldCover_10m_2024_v300_{t}_Map.tif":
        {"size": 1, "etag": "e", "last_modified": "2026-01-01T00:00:00Z", "sha256": "0" * 64}
    for t in ("S03E033", "S06E036")}}
rel = build_catalog.Release(fake, {})
readme = build_catalog.collection_readme(rel, [rel])
agents = build_catalog.collection_agents(rel, [rel])
coll = build_catalog.collection_for(rel, [rel], Path("/nonexistent/thumbnail.png"))
check("accuracy above" not in readme and "section 5.3.1" not in readme
      and "Table 4" not in readme,
      "an unknown release's README points at no accuracy or manual it does not have")
vrt_doc = {"key": "v300/2024/x.vrt", "id": "vrt", "type": "application/xml", "roles": ["metadata"],
           "title": "VRT", "description": "VRT"}
with_vrt = build_catalog.Release(dict(fake, docs={"v300/2024/x.vrt": {"size": 1, "etag": "e",
                                                                      "sha256": "0" * 64}}),
                                 {"docs": [vrt_doc]})
check("from_bounds(36.8, -0.02" not in build_catalog.collection_agents(with_vrt, [with_vrt]),
      "the VRT recipe is left out when its two tiles are missing")
partial = build_catalog.Release(fake, {"limitations": ["First limitation.", "Second limitation."],
                                      "limitations_pages": [3]})
text = build_catalog.collection_readme(partial, [partial])
check("First limitation." in text and "Second limitation." in text,
      "a limitation without a page is still listed")
check("`pum`" not in readme and "Product User Manual" not in readme,
      "an unknown release's README lists no document asset it does not have")
check("the centre of tile" in readme and "Brussels" not in readme,
      "a release without the Brussels tile gets a quickstart at a tile it has")
check("Amsterdam" not in agents and "S06E036" in agents or "S03E033" in agents,
      "a release without the Amsterdam tile gets recipes on a tile it has")
check("ST_MakeEnvelope(36.5, -5.5, 38.5, -3.5)" in agents or
      "ST_MakeEnvelope(33.5, -2.5, 35.5, -0.5)" in agents,
      "a release without the Netherlands gets a bounding box inside a tile it has")
check(build_catalog.shared_point([rel]) == (34.5, -1.5, "the centre of tile S03E033"),
      "the root guide's point falls back to a tile every release has")
check(coll["id"] == "worldcover-2024-v300" and "sci:doi" not in coll,
      "an unknown release builds a collection without a citation it does not have")

row = build_catalog.absolute_links(
    {"links": [{"rel": "root", "href": "../../../../catalog.json"},
               {"rel": "parent", "href": "../catalog.json"}]},
    "c/m/b/T/T.json")
hrefs = {link["rel"]: link["href"] for link in row["links"]}
check(hrefs["root"] == f"{build_catalog.PUBLIC}/catalog.json"
      and hrefs["parent"] == f"{build_catalog.PUBLIC}/c/m/b/catalog.json"
      and hrefs["self"] == f"{build_catalog.PUBLIC}/c/m/b/T/T.json",
      "parquet rows carry absolute links that resolve to the same objects")

# The preflight refuses any local asset that points at a folder.
with tempfile.TemporaryDirectory() as tmp:
    base = Path(tmp)
    (base / "catalog.json").write_text(json.dumps(
        {"id": "esa-worldcover", "links": [{"rel": "child", "href": "./c/collection.json"}]}))
    (base / "c" / "styles").mkdir(parents=True)
    (base / "c" / "collection.json").write_text(json.dumps({"id": "c", "assets": {
        "items": {"href": "https://example.org/items.parquet"},
        "overview": {"href": "https://example.org/overview.tif"},
        "pum": {"href": "./styles/"}, "pvr": {"href": "./missing/../styles/"}}}))
    found = preflight.problems(base)
    check(any("pum asset points at ./styles/" in p for p in found)
          and any("pvr asset points at" in p for p in found),
          "the preflight refuses a document asset that points at a folder, however spelled")

# A failed download keeps the previous baseline; a partial one is refused.
with tempfile.TemporaryDirectory() as tmp:
    import io
    import urllib.request
    saved = (build_catalog.STATE, urllib.request.urlopen)
    build_catalog.STATE = Path(tmp) / "state"
    build_catalog.STATE.mkdir()
    def buildable(rel, tile="N00E009", sha="0"):
        version, year = rel.split("/")
        key = f"{rel}/map/ESA_WorldCover_10m_{year}_{version}_{tile}_Map.tif"
        return {"release": rel, "synced": "2026-01-01T00:00:00Z", "tiles": {key: {
            "size": 1, "etag": "e", "last_modified": "2026-01-01T00:00:00Z",
            "sha256": sha * 64}}}

    old = buildable("v100/2020")
    (build_catalog.STATE / "worldcover-2020-v100.json").write_text(json.dumps(old))
    (build_catalog.STATE / "releases.json").write_text(json.dumps({"releases": ["v100/2020"]}))
    served = {"releases.json": {"releases": ["v100/2020", "v200/2021"]},
              "worldcover-2020-v100.json": buildable("v100/2020", sha="1")}

    def fake_urlopen(url, timeout=None):
        name = url.rsplit("/", 1)[-1]
        if name not in served:
            raise OSError(f"network down for {name}")
        return io.BytesIO(json.dumps(served[name]).encode())

    urllib.request.urlopen = fake_urlopen
    try:
        try:
            build_catalog.download_published()
            check(False, "a failed state download raises")
        except OSError:
            pass
        check(json.loads((build_catalog.STATE / "worldcover-2020-v100.json").read_text()) == old,
              "a failed download leaves the previous baseline untouched")
        good_index = served["releases.json"]
        for bad in (None, {"releases": []}, {"releases": ["../x"]}):
            served["releases.json"] = bad
            try:
                build_catalog.download_published(missing_ok=True)
                check(False, f"an index {bad!r} is refused")
            except SystemExit:
                pass
        check(json.loads((build_catalog.STATE / "worldcover-2020-v100.json").read_text()) == old,
              "a malformed index leaves the previous baseline untouched")
        served["releases.json"] = good_index
        for bad in ({"release": "v200/2021", "tiles": {}},
                    dict(buildable("v200/2021"), synced=None),
                    {"release": "v200/2021", "synced": "x", "tiles": {"v200/2021/map/x.tif": {}}},
                    dict(buildable("v200/2021"), overview={"size": 1}),
                    dict(buildable("v200/2021"), docs=None),
                    dict(buildable("v200/2021"), overview=None),
                    dict(buildable("v200/2021"), pending=None),
                    dict(buildable("v200/2021"), synced="2026-01-01T00:00:00.5Z"),
                    dict(buildable("v200/2021"), docs={"v200/2021/docs/x.pdf": {
                        "size": 1, "sha256": "0" * 64}}),
                    dict(buildable("v200/2021"), docs={"v200/2021/docs/x.pdf": {
                        "size": 1, "etag": "e", "sha256": "0" * 64,
                        "last_modified": "2026-01-01T00:00:00.000Z"}}),
                    dict(buildable("v200/2021"), overview={
                        "bbox": [False, -60, 180, 84], "shape": [10, 20], "classes": {},
                        "size": 1, "sha256": "0" * 64, "synced": "2026-01-01T00:00:00Z"}),
                    {**buildable("v200/2021"), "tiles": {
                        k: dict(v, sha256=int("1" * 64), last_modified="x", size=True)
                        for k, v in buildable("v200/2021")["tiles"].items()}},
                    {**buildable("v200/2021"), "tiles": {
                        "v200/2021/map/ESA_WorldCover_10m_2020_v100_N00E009_Map.tif":
                            next(iter(buildable("v200/2021")["tiles"].values()))}}):
            served["worldcover-2021-v200.json"] = bad
            try:
                build_catalog.download_published()
                check(False, f"a state {bad!r} is refused")
            except SystemExit:
                pass
        check(json.loads((build_catalog.STATE / "worldcover-2020-v100.json").read_text()) == old,
              "an unbuildable state leaves the previous baseline untouched")
        served["worldcover-2021-v200.json"] = buildable("v200/2021")
        check(build_catalog.download_published() == ["v100/2020", "v200/2021"]
              and len(list(build_catalog.STATE.glob("worldcover-*.json"))) == 2,
              "a complete download replaces the baseline")
        (build_catalog.STATE / "worldcover-2021-v200.json").unlink()
        try:
            build_catalog.load_states(False)
            check(False, "a partial state folder is refused")
        except SystemExit:
            check(True, "a partial state folder is refused")
    finally:
        build_catalog.STATE, urllib.request.urlopen = saved

# The tile copies: where they live, and when one is copied again.
import publish_data  # noqa: E402

k = key("N00E006")
check(build_catalog.hosted(k) == f"{build_catalog.PUBLIC}/worldcover-2021-v200/data/"
      "ESA_WorldCover_10m_2021_v200_N00E006_Map.tif", "an item points at the copy of its tile")
check(publish_data.hosted_key("worldcover-2021-v200", k)
      == "worldcover-2021-v200/data/ESA_WorldCover_10m_2021_v200_N00E006_Map.tif",
      "the copy tool writes where the items point")
try:
    publish_data.hosted_key("worldcover-2021-v200", "v200/2021/docs/WorldCover_PUM_V2.0.pdf")
    check(False, "a non-tile key is refused")
except ValueError:
    check(True, "a non-tile key is refused")
dest = "p/worldcover-2021-v200/data/ESA_WorldCover_10m_2021_v200_N00E006_Map.tif"
sts = {"worldcover-2021-v200": {"tiles": {k: {"size": 5, "etag": "e", "sha256": "s"}}}}
check(len(publish_data.todo(sts, {dest: (5, "m")}, "p")) == 1,
      "a tile with no recorded MD5 is copied again, even when an object is there")
sts["worldcover-2021-v200"]["tiles"][k]["md5"] = "m"
check(publish_data.todo(sts, {dest: (5, "m")}, "p") == [], "a proven copy is skipped")
check(len(publish_data.todo(sts, {dest: (5, "x")}, "p")) == 1, "a different ETag is copied again")
check(len(publish_data.todo(sts, {}, "p")) == 1, "a missing copy is copied")

# The releases copied are the ones the catalog index lists, facts or not.
with tempfile.TemporaryDirectory() as tmp:
    real_state = publish_data.STATE
    publish_data.STATE = Path(tmp)
    try:
        upstream.write_json(Path(tmp) / "releases.json", {"releases": ["v200/2021", "v300/2024"]})
        for cid in ("worldcover-2021-v200", "worldcover-2024-v300"):
            upstream.write_json(Path(tmp) / f"{cid}.json", {"release": cid, "tiles": {}})
        check(sorted(publish_data.states()) == ["worldcover-2021-v200", "worldcover-2024-v300"],
              "a release without facts in tools/releases.json is still copied")
        (Path(tmp) / "worldcover-2024-v300.json").unlink()
        try:
            publish_data.states()
            check(False, "a listed state that is missing stops the copy")
        except SystemExit:
            check(True, "a listed state that is missing stops the copy")
    finally:
        publish_data.STATE = real_state


# copy_one: nothing reaches the bucket unless every check passes.
import base64 as _b64
import hashlib as _hl


class FakeSrc:
    def __init__(self, body):
        self.body = body

    def get_object(self, Bucket, Key):
        import io
        return {"Body": io.BytesIO(self.body)}


class FakeDst:
    def __init__(self, etag=None):
        self.puts, self.etag = [], etag

    def put_object(self, **kw):
        self.puts.append(kw)
        return {"ETag": '"%s"' % (self.etag or _hl.md5(kw["Body"]).hexdigest())}


body = b"tile bytes"
md5 = _hl.md5(body).hexdigest()
good = {"size": len(body), "sha256": _hl.sha256(body).hexdigest(), "etag": "x-2"}
for bad, why in ((dict(good, size=99), "a wrong size"), (dict(good, sha256="0" * 64), "a wrong sha256"),
                 (dict(good, etag="0" * 32), "an ESA MD5 ETag that disagrees"),
                 (dict(good, md5="0" * 32), "a recorded MD5 that disagrees")):
    dst = FakeDst()
    try:
        publish_data.copy_one(FakeSrc(body), dst, "b", "k", "src", bad)
        check(False, f"{why} is refused")
    except ValueError:
        check(dst.puts == [], f"{why} is refused before any upload")
dst = FakeDst()
check(publish_data.copy_one(FakeSrc(body), dst, "b", "p/k", "src", good) == md5
      and len(dst.puts) == 1 and dst.puts[0]["Key"] == "p/k"
      and dst.puts[0]["ContentMD5"] == _b64.b64encode(_hl.md5(body).digest()).decode(),
      "a good copy is one upload with Content-MD5, and returns the MD5")
try:
    publish_data.copy_one(FakeSrc(body), FakeDst(etag="f" * 32), "b", "k", "src", good)
    check(False, "a wrong bucket ETag is refused")
except ValueError:
    check(True, "a wrong bucket ETag is refused")

if failures:
    sys.exit(1)
print("sync logic ok")
