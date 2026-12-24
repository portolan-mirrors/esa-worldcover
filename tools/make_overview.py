"""Build the global overview COG of one WorldCover release from its tiles.

Each 3 x 3 degree tile is read at 360 x 360 pixels (1/120 degree, about
0.93 km at the equator) with ``mode`` resampling. GDAL serves that read from
the tile's own 1125 px internal overview, so a release costs about one ranged
read per tile rather than the 124 GB of full-resolution pixels. The blocks go
into one EPSG:4326 grid of class codes that spans the release's tiles. That
grid is written as an 8-bit RGBA DEFLATE COG: ESA's colour table expanded to
red, green and blue, alpha 0 where the map has no data, nearest-neighbour
internal overviews (a per-band mode could mix two classes' colours), and the
band statistics embedded. It is a picture for maps; the class codes are in
the tiles.

    python tools/make_overview.py --state work/state/worldcover-2021-v200.json \
        --out work/publish/worldcover-2021-v200/overview.tif
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import rasterio
from rasterio.enums import ColorInterp, Resampling
from rasterio.transform import from_origin

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_catalog import CLASSES  # noqa: E402
from upstream import HTTPS, TILE_RE, WORKERS, write_json  # noqa: E402

KNOWN_CODES = {c[0] for c in CLASSES}


def legend_codes(tags: dict) -> set[int]:
    """The class codes a tile's ``legend`` tag lists ("10  Tree cover" lines)."""
    return {int(line.split()[0]) for line in tags.get("legend", "").splitlines()
            if line.strip()}

PX = 360            # pixels per 3 degree tile in the overview
RES = 3 / PX        # 1/120 degree
GDAL_ENV = {
    "GDAL_DISABLE_READDIR_ON_OPEN": "EMPTY_DIR",
    "CPL_VSIL_CURL_ALLOWED_EXTENSIONS": ".tif",
    "GDAL_HTTP_MAX_RETRY": "5",
    "GDAL_HTTP_RETRY_DELAY": "2",
    "VSI_CACHE": "FALSE",
}


def tile_origin(tile: str) -> tuple[int, int]:
    """Lower-left corner (lon, lat) of a tile name such as N00E009."""
    lat = int(tile[1:3]) * (1 if tile[0] == "N" else -1)
    lon = int(tile[4:7]) * (1 if tile[3] == "E" else -1)
    return lon, lat


def write_rgba(grid: np.ndarray, colormap: dict, west: float, north: float, out: Path,
               tags: dict) -> np.ndarray:
    """Write a class-code grid as an RGBA COG in the given colour table, with
    each band's statistics embedded (GDAL's STATISTICS_* metadata). Returns
    the class histogram it computed them from."""
    lut = np.zeros((256, 4), np.uint8)
    for code, rgba in colormap.items():
        lut[code] = rgba
    lut[0] = 0              # nodata: transparent
    lut[1:, 3] = 255        # every class opaque, whatever alpha the table holds
    rgba = np.moveaxis(lut[grid], -1, 0)
    out.parent.mkdir(parents=True, exist_ok=True)
    profile = {
        "driver": "COG", "width": grid.shape[1], "height": grid.shape[0], "count": 4,
        "dtype": "uint8", "crs": "EPSG:4326",
        "transform": from_origin(west, north, RES, RES),
        "compress": "DEFLATE", "level": 9, "blocksize": 512, "photometric": "RGB",
        "overview_resampling": "nearest", "bigtiff": "NO",
    }
    with rasterio.open(out, "w", **profile) as dst:
        dst.colorinterp = [ColorInterp.red, ColorInterp.green, ColorInterp.blue,
                           ColorInterp.alpha]
        dst.write(rgba)
        dst.update_tags(**tags)
        counts = class_histogram(grid)
        for band, stats in enumerate(rgba_statistics(counts, lut), start=1):
            dst.update_tags(band, **stats)
    return counts


def class_histogram(grid: np.ndarray, rows: int = 512) -> np.ndarray:
    """Pixel count of each code 0..255, accumulated over row slices so that
    bincount's integer copy stays small (a whole grid would be about 6 GB)."""
    counts = np.zeros(256, np.int64)
    for start in range(0, grid.shape[0], rows):
        counts += np.bincount(grid[start:start + rows].ravel(), minlength=256)
    return counts


def rgba_statistics(class_counts: np.ndarray, lut: np.ndarray) -> list[dict]:
    """GDAL STATISTICS_* metadata of each RGBA band, from a class histogram.

    Red, green and blue are counted over the mapped pixels only (alpha 255),
    as GDAL does for a band with a mask; the alpha band over every pixel. The
    histogram keeps memory to 256 counts instead of full-grid float copies.
    """
    counts = class_counts.astype(np.float64)
    total = counts.sum()
    valid = counts.copy()
    valid[0] = 0
    out = []
    for band in range(4):
        weights = counts if band == 3 else valid
        values = lut[:, band].astype(np.float64)
        n = weights.sum()
        present = weights > 0
        mean = float((weights * values).sum() / n) if n else 0.0
        std = float(np.sqrt((weights * (values - mean) ** 2).sum() / n)) if n else 0.0
        out.append({
            "STATISTICS_MINIMUM": f"{values[present].min():g}" if n else "0",
            "STATISTICS_MAXIMUM": f"{values[present].max():g}" if n else "0",
            "STATISTICS_MEAN": f"{mean:.6f}",
            "STATISTICS_STDDEV": f"{std:.6f}",
            "STATISTICS_VALID_PERCENT": f"{100 * n / total:.4f}" if total else "0",
        })
    return out


def build(state: Path, out: Path) -> dict:
    tiles = json.loads(state.read_text())["tiles"]
    names = {k: TILE_RE.match(k.rsplit("/", 1)[-1]).group("tile") for k in tiles}
    origins = {k: tile_origin(t) for k, t in names.items()}
    west = min(o[0] for o in origins.values())
    south = min(o[1] for o in origins.values())
    east = max(o[0] for o in origins.values()) + 3
    north = max(o[1] for o in origins.values()) + 3
    width, height = (east - west) * PX // 3, (north - south) * PX // 3
    grid = np.zeros((height, width), dtype=np.uint8)
    first = next(iter(tiles))

    def read(key: str):
        with rasterio.Env(**GDAL_ENV):
            with rasterio.open(f"/vsicurl/{HTTPS}/{key}") as src:
                # Every tile is read here, so every tile's legend is checked:
                # a tile describing other classes stops the build before the
                # catalog publishes the old classification for it.
                codes = legend_codes(src.tags())
                if codes != KNOWN_CODES:
                    raise SystemExit(f"{key}: legend lists codes {sorted(codes)}, the catalog "
                                     f"knows {sorted(KNOWN_CODES)}; update CLASSES in "
                                     "tools/build_catalog.py and the styles")
                return key, src.read(1, out_shape=(PX, PX), resampling=Resampling.mode)

    with rasterio.Env(**GDAL_ENV), rasterio.open(f"/vsicurl/{HTTPS}/{first}") as src:
        colormap = src.colormap(1)
        tags = src.tags()
    done = 0
    with ThreadPoolExecutor(WORKERS) as pool:
        for key, block in pool.map(read, tiles):
            lon, lat = origins[key]
            col = (lon - west) * PX // 3
            row = (north - lat - 3) * PX // 3
            grid[row:row + PX, col:col + PX] = block
            done += 1
            if done % 250 == 0 or done == len(tiles):
                print(f"  {done}/{len(tiles)} tiles read", flush=True)

    counts = write_rgba(grid, colormap, west, north, out, tags={
        "source": f"{HTTPS}/{Path(first).parent}/",
        "legend": tags.get("legend", ""),
        "resampling": "mode from each tile's internal overview",
        "copyright": tags.get("copyright", "")})
    return {"bbox": [west, south, east, north], "shape": [height, width],
            "classes": {int(v): int(c) for v, c in enumerate(counts) if c}}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--state", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    info = build(args.state, args.out)
    digest = hashlib.sha256()
    with args.out.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    info.update(size=args.out.stat().st_size, sha256=digest.hexdigest())
    # Record the overview in the release state, so a build without the file
    # (CI) can still describe it, and the sync knows it matches the tiles.
    state = json.loads(args.state.read_text())
    state["overview"] = dict(info, synced=state.get("synced"))
    write_json(args.state, state)
    print(json.dumps(info))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
