#!/usr/bin/env python3
"""Copy ESA's WorldCover tiles to this mirror's bucket, byte for byte.

ESA's bucket (s3://esa-worldcover, eu-central-1) answers range requests but
sends no CORS headers, so a browser cannot read the tiles there. Every tile of
every release state is therefore copied to

    <write_prefix>/<collection>/data/<tile file name>

(``hosted_key``), and the items point at the copies; ESA's HTTPS and S3 URLs
stay as the asset's ``alternate`` entries and the collection's ``via`` links.

A tile is copied when the bucket has no object at its key, or when the state
has no MD5 for the tile yet, or when the object's size or ETag differs from the
state's size and MD5. Each copy is read from ESA's bucket (anonymous), checked
against the size and the sha256 the state records (the item's file:checksum),
and against ESA's ETag when that is a plain MD5; then uploaded in one
PutObject with Content-MD5 and accepted only when the returned ETag is that
MD5. The MD5 goes into the state, so later runs compare on it without reading
the tile again. Nothing is deleted.

Run it after tools/sync.py and before tools/publish.py, then
tools/publish_state.py (which publishes the MD5s with the state):

    python tools/publish_data.py               # dry run: count what would be copied
    python tools/publish_data.py --confirm     # copy
    python tools/publish_data.py --verify      # compare every object with the state; no copy
    python tools/publish_data.py --via-proxy --confirm   # from the VM, through data.source.coop
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import publish  # noqa: E402
import upstream  # noqa: E402
from build_catalog import coll_id  # noqa: E402

STATE = ROOT / "work" / "state"
COG = "image/tiff; application=geotiff; profile=cloud-optimized"
WORKERS = 12
ATTEMPTS = 6


def hosted_key(collection: str, tile_key: str) -> str:
    """The key, under the write prefix, of the copy of one ESA tile."""
    name = tile_key.rsplit("/", 1)[-1]
    if not upstream.TILE_RE.match(name):
        raise ValueError(f"{tile_key} is not a WorldCover map tile")
    return f"{collection}/data/{name}"


def states() -> dict[str, dict]:
    """Every release state the catalog is built from, by collection id.

    The releases are the ones work/state/releases.json lists, which is the
    index tools/build_catalog.py writes and tools/publish_state.py publishes:
    a release with no facts in tools/releases.json yet is still built and
    published, so its tiles are copied too. A listed state that is missing
    stops the run.
    """
    index_path = STATE / "releases.json"
    if not index_path.exists():
        raise SystemExit(f"no {index_path}; run tools/sync.py or tools/build_catalog.py first")
    out = {}
    for release in json.loads(index_path.read_text())["releases"]:
        path = STATE / f"{coll_id(release)}.json"
        if not path.exists():
            raise SystemExit(f"{index_path} lists {release}, but {path} is missing")
        out[path.stem] = json.loads(path.read_text())
    if not out:
        raise SystemExit(f"{index_path} lists no release")
    return out


def todo(sts: dict[str, dict], index: dict[str, tuple[int, str]], prefix: str) -> list[tuple]:
    """(collection, tile key, meta) for each tile whose copy is missing or unproven."""
    out = []
    for cid, state in sts.items():
        for key, meta in state["tiles"].items():
            dest = f"{prefix}/{hosted_key(cid, key)}"
            if not meta.get("md5") or index.get(dest) != (meta["size"], meta["md5"]):
                out.append((cid, key, meta))
    return out


def listing(client, bucket: str, prefix: str, collections) -> dict[str, tuple[int, str]]:
    """Size and ETag of every copied object. A failed listing stops the run."""
    index = {}
    pages = client.get_paginator("list_objects_v2")
    for cid in collections:
        for page in pages.paginate(Bucket=bucket, Prefix=f"{prefix}/{cid}/data/"):
            for obj in page.get("Contents", []):
                index[obj["Key"]] = (int(obj["Size"]), obj["ETag"].strip('"'))
    return index


def read_tile(src, key: str) -> bytes:
    for i in range(ATTEMPTS):
        try:
            return src.get_object(Bucket=upstream.BUCKET, Key=key)["Body"].read()
        except Exception:
            if i == ATTEMPTS - 1:
                raise
            time.sleep(2 ** i)
    raise AssertionError


def copy_one(src, dst, bucket: str, dest: str, key: str, meta: dict) -> str:
    """Copy one tile and return its MD5."""
    body = read_tile(src, key)
    if len(body) != meta["size"]:
        raise ValueError(f"{key}: {len(body)} bytes, state says {meta['size']}")
    sha = hashlib.sha256(body).hexdigest()
    if sha != meta["sha256"]:
        raise ValueError(f"{key}: sha256 {sha}, state says {meta['sha256']}")
    digest = hashlib.md5(body)  # noqa: S324 - the S3 ETag, not a security use
    md5 = digest.hexdigest()
    if "-" not in meta["etag"] and meta["etag"] != md5:
        raise ValueError(f"{key}: MD5 {md5}, ESA's ETag is {meta['etag']}")
    if meta.get("md5") and meta["md5"] != md5:
        raise ValueError(f"{key}: MD5 {md5}, state says {meta['md5']}")
    for i in range(ATTEMPTS):
        try:
            resp = dst.put_object(Bucket=bucket, Key=dest, Body=body, ContentType=COG,
                                  ContentMD5=base64.b64encode(digest.digest()).decode())
            break
        except Exception as e:
            if i == ATTEMPTS - 1 or not publish.is_transient(e):
                raise
            time.sleep(2 ** i)
    etag = resp.get("ETag", "").strip('"')
    if etag != md5:
        raise ValueError(f"{dest}: bucket ETag {etag!r}, expected {md5}")
    return md5


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--confirm", action="store_true", help="actually copy")
    ap.add_argument("--verify", action="store_true", help="compare only, exit 1 on any mismatch")
    ap.add_argument("--via-proxy", action="store_true",
                    help="address the bucket through data.source.coop (see tools/publish.py)")
    ap.add_argument("--workers", type=int, default=WORKERS)
    a = ap.parse_args()
    config = publish.load_config()
    if a.via_proxy:
        config = publish.via_proxy(config)
    bucket, prefix = publish.split_s3_uri(config["write_prefix"])
    session = publish.aws_session(config)
    sts = states()
    index = listing(publish.s3_client(session, config), bucket, prefix, sts)
    need = todo(sts, index, prefix)
    tiles = sum(len(s["tiles"]) for s in sts.values())
    print(f"{tiles} tiles in {len(sts)} releases, {tiles - len(need)} copied and matching, "
          f"{len(need)} to copy ({sum(m['size'] for _, _, m in need) / 1e9:.2f} GB) "
          f"to s3://{bucket}/{prefix}/")
    if a.verify:
        for cid, key, _ in need[:20]:
            print(f"  missing or unproven: {cid} {key}", file=sys.stderr)
        return 1 if need else 0
    if not a.confirm:
        print("dry run. re-run with --confirm to copy.")
        return 0
    local = threading.local()
    lock = threading.Lock()

    def job(item: tuple) -> None:
        cid, key, meta = item
        if not hasattr(local, "dst"):
            with lock:
                local.src, local.dst = upstream.s3(), publish.s3_client(session, config)
        md5 = copy_one(local.src, local.dst, bucket, f"{prefix}/{hosted_key(cid, key)}", key, meta)
        with lock:
            meta["md5"] = md5

    def save() -> None:
        with lock:
            for cid, state in sts.items():
                upstream.write_json(STATE / f"{cid}.json", state)

    failed, done, t0, moved = [], 0, time.time(), 0
    try:
        with ThreadPoolExecutor(a.workers) as pool:
            futs = {pool.submit(job, it): it for it in need}
            for f in as_completed(futs):
                try:
                    f.result()
                    done += 1
                    moved += futs[f][2]["size"]
                except Exception as e:  # name every failure, keep copying the rest
                    failed.append(f"{futs[f][1]}: {e}")
                if (done + len(failed)) % 100 == 0:
                    save()
                    rate = moved / max(time.time() - t0, 1) / 1e6
                    print(f"  {done + len(failed)}/{len(need)}, {moved / 1e9:.1f} GB, "
                          f"{rate:.0f} MB/s", flush=True)
    finally:
        save()
    print(f"copied {done} tiles ({moved / 1e9:.2f} GB) in {time.time() - t0:.0f} s, "
          f"{len(failed)} failed")
    if failed:
        print("FAILED:\n  " + "\n  ".join(failed[:50]), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
