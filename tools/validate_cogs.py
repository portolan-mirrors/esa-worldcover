"""Validate a seeded random sample of each release's tiles with rio-cogeo.

    python tools/validate_cogs.py --per-release 20

Reads each sampled tile's header and IFDs over HTTPS (no pixel data). Exits 1
when a sampled tile is not a valid cloud-optimized GeoTIFF.
"""
from __future__ import annotations

import argparse
import json
import os
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
from upstream import HTTPS  # noqa: E402

os.environ.setdefault("GDAL_DISABLE_READDIR_ON_OPEN", "EMPTY_DIR")
os.environ.pop("AWS_PROFILE", None)


def main() -> int:
    from rio_cogeo.cogeo import cog_validate

    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--per-release", type=int, default=20)
    ap.add_argument("--seed", type=int, default=104)
    args = ap.parse_args()
    if args.per_release < 1:
        ap.error("--per-release must be at least 1")
    states = sorted((ROOT / "work" / "state").glob("worldcover-*.json"))
    if not states:
        raise SystemExit("no release state under work/state; run tools/sync.py or "
                         "tools/build_catalog.py --from-published first")
    bad = 0
    for path in states:
        state = json.loads(path.read_text())
        keys = sorted(state["tiles"])
        if not keys:
            raise SystemExit(f"{path.name} lists no tile")
        sample = random.Random(args.seed).sample(keys, min(args.per_release, len(keys)))
        ok = 0
        for key in sample:
            valid, errors, warnings = cog_validate(f"{HTTPS}/{key}", quiet=True)
            ok += valid
            if not valid:
                bad += 1
                print(f"INVALID {key}: {errors}")
            elif warnings:
                print(f"warning {key}: {warnings}")
        print(f"{state['release']}: {ok}/{len(sample)} sampled tiles are valid COGs")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
