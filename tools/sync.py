"""Detect upstream changes and rebuild what changed.

One run:

1. Load the release states the published catalog was built from (from the
   bucket's ``sync/`` folder with ``--from-published``, as CI does, or from
   ``work/state/``).
2. List the releases in s3://esa-worldcover (``v<NNN>/<YYYY>/map/``) and each
   release's tiles: about 5,300 objects in a few list calls, anonymous.
3. Compare each listing with its state on size and ETag. Hash only new or
   changed tiles and docs. A release with no change is not rebuilt.
4. For each changed or new release: check the tile legend still matches the
   catalog's classes, rebuild its overview and thumbnail.
5. Rebuild the catalog tree (cheap and deterministic), so the gates and the
   publish see the whole tree.

It writes ``changed=true|false`` to ``$GITHUB_OUTPUT`` and a summary to
``work/sync/summary.json``. It never uploads: tools/publish.py and
tools/publish_state.py do that, in that order.

    python tools/sync.py                    # local state, detect and rebuild
    python tools/sync.py --from-published   # CI
    python tools/sync.py --force            # rebuild every release
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import build_catalog  # noqa: E402
import upstream  # noqa: E402

STATE = build_catalog.STATE
SUMMARY = ROOT / "work" / "sync" / "summary.json"
PY = sys.executable


def fetch_published() -> None:
    """Copy the published states into work/state; a first run finds none."""
    STATE.mkdir(parents=True, exist_ok=True)
    base = f"{build_catalog.PUBLIC}/sync"
    try:
        index = json.loads(urllib.request.urlopen(f"{base}/releases.json", timeout=60).read())
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            print("no published state: every release is new")
            return
        raise
    for rel in index["releases"]:
        data = urllib.request.urlopen(f"{base}/{build_catalog.coll_id(rel)}.json",
                                      timeout=120).read()
        (STATE / f"{build_catalog.coll_id(rel)}.json").write_bytes(data)


def check_legend(release: str, state: dict) -> None:
    """Stop when a release's tiles describe classes the catalog does not know."""
    import rasterio
    key = next(iter(state["tiles"]))
    with rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR"), \
            rasterio.open(f"/vsicurl/{upstream.HTTPS}/{key}") as src:
        legend = src.tags().get("legend", "")
    codes = {int(line.split()[0]) for line in legend.strip().splitlines() if line.strip()}
    known = {c[0] for c in build_catalog.CLASSES}
    if codes != known:
        raise SystemExit(f"{release}: the tile legend lists codes {sorted(codes)}, the catalog "
                         f"knows {sorted(known)}. Update CLASSES in tools/build_catalog.py "
                         "and the styles, then rerun with --force.")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--from-published", action="store_true")
    ap.add_argument("--force", action="store_true", help="rebuild every release")
    args = ap.parse_args()

    if args.from_published:
        fetch_published()
    facts = json.loads((ROOT / "tools" / "releases.json").read_text())
    found = upstream.releases()
    if not found:
        raise SystemExit("the bucket listing shows no release; refusing to continue")
    summaries, rebuild = [], []
    for r in found:
        key = f"{r['version']}/{r['year']}"
        path = STATE / f"{build_catalog.coll_id(key)}.json"
        is_new = not path.exists()
        docs = [d["key"] for d in facts.get(key, {}).get("docs", [])]
        s = upstream.update_state(key, path, docs=docs)
        state = json.loads(path.read_text())
        s.update(new_release=is_new, known=key in facts)
        if args.force or s["any_change"] or "overview" not in state:
            check_legend(key, state)
            rebuild.append(key)
        summaries.append({k: (len(v) if isinstance(v, list) else v) for k, v in s.items()})
        print(json.dumps(summaries[-1]), flush=True)

    published = {p.stem for p in STATE.glob("worldcover-*.json")}
    gone = sorted(published - {build_catalog.coll_id(f"{r['version']}/{r['year']}")
                               for r in found})
    if gone:
        # A release ESA removes stays in the catalog at its last state.
        print(f"releases no longer in the bucket, kept as published: {gone}")

    for key in rebuild:
        cid = build_catalog.coll_id(key)
        cdir = build_catalog.CATALOG / cid
        subprocess.run([PY, str(ROOT / "tools" / "make_overview.py"),
                        "--state", str(STATE / f"{cid}.json"),
                        "--out", str(cdir / "overview.tif")], check=True)
        subprocess.run([PY, str(ROOT / "tools" / "make_thumbnail.py"), str(cdir)], check=True)

    changed = bool(rebuild)
    if changed:
        build_catalog.build()
    SUMMARY.parent.mkdir(parents=True, exist_ok=True)
    SUMMARY.write_text(json.dumps({"changed": changed, "rebuilt": rebuild,
                                   "releases": summaries, "removed_releases": gone,
                                   "unknown_releases": [s["release"] for s in summaries
                                                        if not s["known"]]}, indent=1))
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a") as out:
            out.write(f"changed={'true' if changed else 'false'}\n")
    print(f"changed={changed} rebuilt={rebuild}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
