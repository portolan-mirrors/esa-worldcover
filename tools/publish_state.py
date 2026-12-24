#!/usr/bin/env python3
"""Upload the release states the published catalog was built from.

Writes work/state/*.json to <write_prefix>/sync/, beside the catalog: one
state per release (tile listing, sha256 of every tile and doc, the overview's
digest) and releases.json, the list of releases. tools/sync.py compares the
next bucket listing with them, and tools/build_catalog.py --from-published
rebuilds the tree from them. Run it only after tools/publish.py --confirm
succeeded: the state must never get ahead of the published catalog, or the
next sync would see no change and skip a republish.

Run: .venv/bin/python tools/publish_state.py [--via-proxy] --confirm
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import publish

STATE = Path(__file__).resolve().parent.parent / "work" / "state"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--confirm", action="store_true", help="actually upload")
    parser.add_argument("--via-proxy", action="store_true",
                        help="write through data.source.coop (see publish.py)")
    args = parser.parse_args()
    config = publish.load_config()
    if args.via_proxy:
        config = publish.via_proxy(config)
    bucket, prefix = publish.split_s3_uri(config["write_prefix"])
    files = sorted(STATE.glob("*.json"))
    if not (STATE / "releases.json").exists():
        sys.exit(f"missing {STATE / 'releases.json'}; run tools/build_catalog.py first")
    # releases.json goes last, so a reader never finds a release listed
    # whose state has not been uploaded yet.
    files = [p for p in files if p.name != "releases.json"] + [STATE / "releases.json"]
    for path in files:
        print(f"  {'upload' if args.confirm else 'would upload'}  "
              f"s3://{bucket}/{prefix}/sync/{path.name}")
    if not args.confirm:
        print("dry run. re-run with --confirm to upload.")
        return 0
    client = publish.s3_client(publish.aws_session(config), config)
    for path in files:
        client.upload_file(str(path), bucket, f"{prefix}/sync/{path.name}",
                           ExtraArgs={"ContentType": "application/json"})
    print(f"uploaded {len(files)} state file(s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
