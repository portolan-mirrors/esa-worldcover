"""Refuse to publish a catalog tree that is not complete and self-consistent.

tools/publish.py calls ``problems()`` before any upload, dry run included:

* the root is the WorldCover catalog, not the template placeholder, and no
  ``TODO(setup)`` survives in the root documents;
* every ``worldcover-*`` directory is a child of the root, so a release
  staged locally but not in the build cannot be uploaded;
* no release state still waits for a rebuild (``pending``);
* every child collection declares its ``items`` and ``overview`` assets, has
  its generated ``items.parquet``, and its bytes match the declaration;
* a local overview, index or thumbnail without a declaration is refused;
* a local ``overview.tif`` or ``thumbnail.png`` matches the size and sha256
  its collection declares. A collection built from the published state has
  no local overview, which is fine: nothing is uploaded for it, and the
  published file is the one the state describes.

    python tools/preflight.py      # prints the problems, exits 1 if any
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CHECKED_ASSETS = ("items", "overview", "thumbnail", "style")
REQUIRED_ASSETS = ("items", "overview")
LOCAL_FILES = {"items": "items.parquet", "overview": "overview.tif",
               "thumbnail": "thumbnail.png", "style": "styles/default.json"}
PLACEHOLDER_IDS = {"example-catalog"}


def sha256_multihash(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return "1220" + digest.hexdigest()


def problems(base: Path, state_dir: Path | None = None) -> list[str]:
    out = []
    root_path = base / "catalog.json"
    if not root_path.exists():
        return [f"{root_path} is missing"]
    root = json.loads(root_path.read_text())
    if root.get("id") in PLACEHOLDER_IDS:
        out.append(f"the root catalog is the template placeholder {root['id']!r}")
    for name in ("catalog.json", "README.md", "AGENTS.md"):
        path = base / name
        if path.exists() and "TODO(setup)" in path.read_text():
            out.append(f"{name} still holds TODO(setup)")
    children = [link["href"] for link in root.get("links", []) if link.get("rel") == "child"]
    if not children:
        out.append("the root catalog has no child collection; build the tree first")
    linked = {(base / href).resolve().parent for href in children}
    for d in sorted(base.glob("worldcover-*")):
        if d.resolve() not in linked:
            out.append(f"{d.name} is not a child of the root; rebuild the tree")
    if state_dir is not None:
        for path in sorted(state_dir.glob("worldcover-*.json")):
            pending = json.loads(path.read_text()).get("pending")
            if pending:
                out.append(f"{path.name} still waits for {pending}; finish tools/sync.py")
    for href in children:
        cpath = (base / href).resolve()
        if not cpath.exists():
            out.append(f"child {href} is missing")
            continue
        coll = json.loads(cpath.read_text())
        assets = {}
        for key, asset in (coll.get("assets") or {}).items():
            if isinstance(asset, dict) and isinstance(asset.get("href"), str) \
                    and asset["href"].strip():
                assets[key] = asset
            else:
                out.append(f"{coll['id']}: the {key} asset has no usable href")
        # No local asset may point at a folder: it would publish a broken link.
        for key, asset in assets.items():
            if "://" not in asset["href"]:
                # Resolved, as in the checks below, so ./x/../styles/ is
                # seen as the folder it names.
                target = (cpath.parent / asset["href"]).resolve()
                if target.exists() and not target.is_file():
                    out.append(f"{coll['id']}: the {key} asset points at {asset['href']}, "
                               "which is not a file")
        for key in REQUIRED_ASSETS:
            if not (assets.get(key) or {}).get("href"):
                out.append(f"{coll['id']}: no {key} asset; finish tools/sync.py")
        # A generated file on disk is uploaded, so it must be the file its
        # asset names, with a checksum the loop below verifies.
        for key, name in LOCAL_FILES.items():
            local = cpath.parent / name
            asset = assets.get(key) or {}
            href = asset.get("href", "")
            if not local.exists():
                if key == "items":
                    out.append(f"{coll['id']}: {name} is missing; build the tree first")
                continue
            if "://" in href or (cpath.parent / href).resolve() != local.resolve():
                out.append(f"{coll['id']}: {name} is on disk but its {key} asset does not "
                           "point at it (stale?)")
            elif not asset.get("file:checksum"):
                out.append(f"{coll['id']}: the {key} asset has no file:checksum")
        for key in CHECKED_ASSETS:
            asset = assets.get(key)
            if not asset or "://" in asset["href"]:
                continue
            local = (cpath.parent / asset["href"]).resolve()
            if not local.exists():
                continue
            if not local.is_file():
                continue  # reported above
            size = local.stat().st_size
            if asset.get("file:size") not in (None, size):
                out.append(f"{coll['id']}: {asset['href']} is {size} bytes, the collection "
                           f"declares {asset['file:size']}")
            elif asset.get("file:checksum") and \
                    asset["file:checksum"] != sha256_multihash(local):
                out.append(f"{coll['id']}: {asset['href']} does not match the declared "
                           "file:checksum (a stale local copy?)")
    return out


def main() -> int:
    found = problems(ROOT / "catalog", ROOT / "work" / "state")
    for p in found:
        print(f"FAIL {p}")
    if not found:
        print("preflight ok")
    return 1 if found else 0


if __name__ == "__main__":
    raise SystemExit(main())
