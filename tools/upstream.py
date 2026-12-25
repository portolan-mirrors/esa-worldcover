"""Read the ESA WorldCover bucket: releases, tile listings and tile checksums.

The bucket is s3://esa-worldcover in eu-central-1. It is public and not
requester-pays, so every call here is anonymous (UNSIGNED). A release is a
``v<NNN>/<YYYY>/map/`` prefix that holds ``*_Map.tif`` tiles.

The tile state of one release is a JSON file: for each tile key, its size,
ETag, LastModified and sha256. The ETags are multipart (``<md5>-<parts>``),
so they are not digests of the bytes. The sha256 comes from one streamed read
of the tile and is reused for as long as the size and ETag stay the same.

    python tools/upstream.py releases
    python tools/upstream.py state --release v200/2021 --state work/state/x.json
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

BUCKET = "esa-worldcover"
REGION = "eu-central-1"
HTTPS = f"https://{BUCKET}.s3.{REGION}.amazonaws.com"
TILE_RE = re.compile(
    r"^ESA_WorldCover_10m_(?P<year>\d{4})_(?P<version>v\d{3})_"
    r"(?P<tile>[NS]\d{2}[EW]\d{3})_Map\.tif$")
WORKERS = 16


def s3():
    import boto3
    from botocore import UNSIGNED
    from botocore.config import Config
    return boto3.client("s3", region_name=REGION,
                        config=Config(signature_version=UNSIGNED,
                                      retries={"max_attempts": 10, "mode": "standard"}))


def prefixes(client, prefix: str) -> list[str]:
    out = []
    for page in client.get_paginator("list_objects_v2").paginate(
            Bucket=BUCKET, Prefix=prefix, Delimiter="/"):
        out += [p["Prefix"] for p in page.get("CommonPrefixes", [])]
    return out


def releases(client=None) -> list[dict]:
    """Every ``v<NNN>/<YYYY>/`` prefix with a ``map/`` folder, oldest first."""
    client = client or s3()
    found = []
    for vp in prefixes(client, ""):
        m = re.fullmatch(r"(v\d{3})/", vp)
        if not m:
            continue
        for yp in prefixes(client, vp):
            ym = re.fullmatch(r"v\d{3}/(\d{4})/", yp)
            if ym and f"{yp}map/" in prefixes(client, yp):
                found.append({"version": m.group(1), "year": int(ym.group(1)),
                              "prefix": f"{yp}map/"})
    return sorted(found, key=lambda r: (r["year"], r["version"]))


def listing(release: str, client=None) -> dict[str, dict]:
    """Map tile key to size, ETag and LastModified for one release."""
    client = client or s3()
    out = {}
    for page in client.get_paginator("list_objects_v2").paginate(
            Bucket=BUCKET, Prefix=f"{release}/map/"):
        for obj in page.get("Contents", []):
            name = obj["Key"].rsplit("/", 1)[-1]
            if not TILE_RE.match(name):
                continue
            out[obj["Key"]] = {
                "size": obj["Size"],
                "etag": obj["ETag"].strip('"'),
                "last_modified": obj["LastModified"].strftime("%Y-%m-%dT%H:%M:%SZ"),
            }
    return out


def sha256_of(key: str, expected_size: int) -> str:
    """Stream one tile over HTTPS and return its sha256 hex digest."""
    for attempt in range(5):
        try:
            digest, n = hashlib.sha256(), 0
            with urllib.request.urlopen(f"{HTTPS}/{key}", timeout=120) as resp:
                while chunk := resp.read(1 << 20):
                    digest.update(chunk)
                    n += len(chunk)
            if n != expected_size:
                raise OSError(f"{key}: read {n} bytes, listing says {expected_size}")
            return digest.hexdigest()
        except OSError as exc:
            if attempt == 4:
                raise
            print(f"  retry {key}: {exc}", file=sys.stderr, flush=True)
            time.sleep(2 ** attempt)
    raise AssertionError("unreachable")


def update_state(release: str, state_path: Path, hash_missing: bool = True,
                 docs: list[str] | None = None) -> dict:
    """Refresh one release's state file from a new listing.

    Keeps the sha256 of a tile whose size and ETag did not change, hashes new
    or changed tiles, and drops tiles the listing no longer has. Returns a
    summary of what changed.
    """
    prior = json.loads(state_path.read_text()) if state_path.exists() else {}
    old = prior.get("tiles", {})
    new = listing(release)
    if not new:
        raise SystemExit(f"{release}: the listing holds no tiles")
    todo = []
    for key, meta in new.items():
        prev = old.get(key)
        if prev and prev["size"] == meta["size"] and prev["etag"] == meta["etag"] \
                and prev.get("sha256"):
            meta["sha256"] = prev["sha256"]
            # The MD5 tools/publish_data.py measured when it copied the tile.
            if prev.get("md5"):
                meta["md5"] = prev["md5"]
        else:
            todo.append(key)
    summary = {"release": release, "tiles": len(new),
               "added": sorted(k for k in new if k not in old),
               "changed": sorted(k for k in todo if k in old),
               "removed": sorted(k for k in old if k not in new)}
    if todo and hash_missing:
        print(f"{release}: hashing {len(todo)} tiles "
              f"({sum(new[k]['size'] for k in todo) / 1e9:.1f} GB)", flush=True)
        done = 0
        with ThreadPoolExecutor(WORKERS) as pool:
            futs = {pool.submit(sha256_of, k, new[k]["size"]): k for k in todo}
            for fut in as_completed(futs):
                new[futs[fut]]["sha256"] = fut.result()
                done += 1
                if done % 100 == 0 or done == len(todo):
                    print(f"  {done}/{len(todo)}", flush=True)
    old_docs, new_docs = prior.get("docs", {}), {}
    client = s3()
    for key in docs or []:
        head = client.head_object(Bucket=BUCKET, Key=key)
        meta = {"size": head["ContentLength"], "etag": head["ETag"].strip('"'),
                "last_modified": head["LastModified"].strftime("%Y-%m-%dT%H:%M:%SZ")}
        prev = old_docs.get(key)
        if prev and prev["size"] == meta["size"] and prev["etag"] == meta["etag"] \
                and prev.get("sha256"):
            meta["sha256"] = prev["sha256"]
        elif hash_missing:
            meta["sha256"] = sha256_of(key, meta["size"])
        new_docs[key] = meta
    summary["docs_changed"] = sorted(k for k in new_docs if old_docs.get(k) != new_docs[k]) \
        + sorted(k for k in old_docs if k not in new_docs)
    tiles_changed = bool(summary["added"] or summary["changed"] or summary["removed"])
    changed = tiles_changed or bool(summary["docs_changed"])
    synced = prior.get("synced") if prior.get("synced") and not changed else \
        time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    summary["tiles_changed"] = tiles_changed
    summary["any_change"] = changed
    state = dict(prior, release=release, synced=synced,
                 tiles=dict(sorted(new.items())), docs=dict(sorted(new_docs.items())))
    # What still has to be rebuilt from this state. tools/sync.py clears it
    # only after the rebuild succeeded, so an interrupted run is finished by
    # the next one without --force and without rehashing.
    pending = set(prior.get("pending", []))
    if tiles_changed:
        # The overview was built from the previous tiles; make_overview.py
        # writes a new one into the state. A doc-only change keeps it.
        state.pop("overview", None)
        pending |= {"rasters", "catalog"}
    elif changed:
        pending.add("catalog")
    if pending:
        state["pending"] = sorted(pending)
    write_json(state_path, state)
    return summary


def write_json(path: Path, data: dict) -> None:
    """Write ``data`` atomically, keys sorted, so reruns give identical bytes."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=0, sort_keys=True) + "\n")
    tmp.replace(path)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("releases")
    st = sub.add_parser("state")
    st.add_argument("--release", required=True, help="e.g. v200/2021")
    st.add_argument("--state", required=True, type=Path)
    st.add_argument("--no-hash", action="store_true")
    st.add_argument("--docs", nargs="*", default=[], help="extra keys to checksum")
    args = ap.parse_args()
    if args.cmd == "releases":
        print(json.dumps(releases(), indent=1))
    else:
        s = update_state(args.release, args.state, not args.no_hash, args.docs)
        print(json.dumps({k: (len(v) if isinstance(v, list) else v)
                          for k, v in s.items()}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
