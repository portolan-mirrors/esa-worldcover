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
import json
import sys
from pathlib import Path

import publish

STATE = Path(__file__).resolve().parent.parent / "work" / "state"


def state_files(state_dir: Path = STATE) -> list[Path]:
    """The files to upload: the states releases.json lists, then the index.

    Every listed state must exist, name the release it is listed for, and
    carry no pending rebuild. A state the index does not list is not
    uploaded. Raises SystemExit before any upload otherwise.
    """
    index_path = state_dir / "releases.json"
    if not index_path.exists():
        sys.exit(f"missing {index_path}; run tools/build_catalog.py first")
    releases = json.loads(index_path.read_text()).get("releases")
    if not releases:
        sys.exit(f"{index_path} lists no release")
    files = []
    for rel in releases:
        version, year = rel.split("/")
        path = state_dir / f"worldcover-{year}-{version}.json"
        if not path.exists():
            sys.exit(f"{index_path} lists {rel}, but {path.name} is missing")
        state = json.loads(path.read_text())
        if state.get("release") != rel:
            sys.exit(f"{path.name} describes {state.get('release')!r}, not {rel!r}")
        if state.get("pending"):
            sys.exit(f"{path.name} still waits for {state['pending']}; finish the sync first")
        files.append(path)
    # releases.json goes last, so a reader never finds a release listed
    # whose state has not been uploaded yet.
    return files + [index_path]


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
    files = state_files()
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
