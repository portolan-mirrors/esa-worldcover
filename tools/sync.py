"""Detect upstream changes and rebuild what changed.

One run:

1. Load the release states the published catalog was built from (from the
   bucket's ``sync/`` folder with ``--from-published``, as CI does, or from
   ``work/state/``).
2. List the releases in s3://esa-worldcover (``v<NNN>/<YYYY>/map/``) and each
   release's tiles: about 5,300 objects in a few list calls, anonymous.
3. Compare each listing with its state on size and ETag. Hash only new or
   changed tiles and docs. A release with no change is not rebuilt.
4. For each release whose tiles changed, or that is new: rebuild its
   overview (which checks every tile's legend against the catalog's classes)
   and its thumbnail.
5. When anything changed, rebuild the catalog tree (cheap and
   deterministic), so the gates and the publish see the whole tree.

What a release still needs is kept in its state as ``pending`` until the
rebuild succeeded, so a run that failed half way is finished by the next one.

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
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import build_catalog  # noqa: E402
import upstream  # noqa: E402

STATE = build_catalog.STATE
SUMMARY = ROOT / "work" / "sync" / "summary.json"
PY = sys.executable


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--from-published", action="store_true")
    ap.add_argument("--force", action="store_true", help="rebuild every release")
    args = ap.parse_args()

    if args.from_published:
        published = build_catalog.download_published(missing_ok=True)
        print(f"published baseline: {published or 'none, every release is new'}")
    facts = json.loads((ROOT / "tools" / "releases.json").read_text())
    found = upstream.releases()
    if not found:
        raise SystemExit("the bucket listing shows no release; refusing to continue")
    summaries, todo = [], {}
    for r in found:
        key = f"{r['version']}/{r['year']}"
        path = STATE / f"{build_catalog.coll_id(key)}.json"
        is_new = not path.exists()
        docs = [d["key"] for d in facts.get(key, {}).get("docs", [])]
        s = upstream.update_state(key, path, docs=docs)
        state = json.loads(path.read_text())
        pending = set(state.get("pending", []))
        if args.force:
            pending |= {"rasters", "catalog"}
        if "overview" not in state:
            pending |= {"rasters", "catalog"}
        if pending:
            todo[key] = pending
            # Written down before any work, so a forced or overview-less
            # rebuild that fails half way is still pending on the next run.
            if sorted(pending) != state.get("pending"):
                state["pending"] = sorted(pending)
                upstream.write_json(path, state)
        s.update(new_release=is_new, known=key in facts, pending=sorted(pending))
        summaries.append({k: (len(v) if isinstance(v, list) and k != "pending" else v)
                          for k, v in s.items()})
        print(json.dumps(summaries[-1]), flush=True)

    published = {p.stem for p in STATE.glob("worldcover-*.json")}
    gone = sorted(published - {build_catalog.coll_id(f"{r['version']}/{r['year']}")
                               for r in found})
    if gone:
        # A release ESA removes stays in the catalog at its last state.
        print(f"releases no longer in the bucket, kept as published: {gone}")

    for key, pending in todo.items():
        if "rasters" not in pending:
            continue
        cid = build_catalog.coll_id(key)
        cdir = build_catalog.CATALOG / cid
        subprocess.run([PY, str(ROOT / "tools" / "make_overview.py"),
                        "--state", str(STATE / f"{cid}.json"),
                        "--out", str(cdir / "overview.tif")], check=True)
        subprocess.run([PY, str(ROOT / "tools" / "make_thumbnail.py"), str(cdir)], check=True)

    changed = bool(todo)
    if changed:
        build_catalog.build()
        # Only now is the rebuild complete: clear what each release waited for.
        for key in todo:
            path = STATE / f"{build_catalog.coll_id(key)}.json"
            state = json.loads(path.read_text())
            state.pop("pending", None)
            upstream.write_json(path, state)
    SUMMARY.parent.mkdir(parents=True, exist_ok=True)
    SUMMARY.write_text(json.dumps({"changed": changed, "rebuilt": sorted(todo),
                                   "releases": summaries, "removed_releases": gone,
                                   "unknown_releases": [s["release"] for s in summaries
                                                        if not s["known"]]}, indent=1))
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a") as out:
            out.write(f"changed={'true' if changed else 'false'}\n")
    print(f"changed={changed} rebuilt={sorted(todo)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
