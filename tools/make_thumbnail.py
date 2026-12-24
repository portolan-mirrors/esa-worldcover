"""Render a framed 3:2 PNG thumbnail of one release's overview.

The frame is a region at 1024 x 683 px in Web Mercator, over the Esri World
Light Gray canvas, coloured with the overview's own colour table (ESA's
legend) and nearest-neighbour resampling. Nodata (0) is transparent. Each
release has its own region (build_catalog.THUMB_FRAMES), so sibling cards
differ. The render fails when less than a fifth of the frame is coloured.

    python tools/make_thumbnail.py catalog/worldcover-2021-v200
"""
from __future__ import annotations

import math
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
import rasterio
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_catalog import THUMB_DEFAULT, THUMB_FRAMES  # noqa: E402

W, H = 1024, 683
R = 6378137.0
BASEMAP = """<GDAL_WMS><Service name="TMS"><ServerUrl>https://services.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Light_Gray_Base/MapServer/tile/${z}/${y}/${x}</ServerUrl></Service>
<DataWindow><UpperLeftX>-20037508.34</UpperLeftX><UpperLeftY>20037508.34</UpperLeftY><LowerRightX>20037508.34</LowerRightX><LowerRightY>-20037508.34</LowerRightY><TileLevel>15</TileLevel><TileCountX>1</TileCountX><TileCountY>1</TileCountY><YOrigin>top</YOrigin></DataWindow>
<Projection>EPSG:3857</Projection><BlockSizeX>256</BlockSizeX><BlockSizeY>256</BlockSizeY><BandsCount>3</BandsCount></GDAL_WMS>"""
MIN_COVER = 0.2


def merc(lon: float, lat: float) -> tuple[float, float]:
    return R * math.radians(lon), R * math.log(math.tan(math.pi / 4 + math.radians(lat) / 2))


def bounds(lon: float, lat: float, width: float) -> list[float]:
    cx, cy = merc(lon, lat)
    half_w = R * math.radians(width) / 2
    half_h = half_w * H / W
    return [cx - half_w, cy - half_h, cx + half_w, cy + half_h]


def warp(path: str, b: list[float], alg: str, tmp: Path) -> np.ndarray:
    """Warp ``path`` into the frame with the gdalwarp CLI: (bands, H, W) in EPSG:3857.

    gdalwarp reads the source overview that fits the frame (-ovr AUTO), which
    the Python warp API does not: on the basemap that is the difference
    between a few tiles and the whole level-15 pyramid.
    """
    out = tmp / f"{Path(path).stem}-frame.tif"
    subprocess.run(["gdalwarp", "-q", "-overwrite", "-t_srs", "EPSG:3857",
                    "-te", *map(str, b), "-ts", str(W), str(H), "-r", alg,
                    "-dstnodata", "0", path, str(out)], check=True)
    with rasterio.open(out) as ds:
        return ds.read()


def render(cdir: Path) -> float:
    year = int(cdir.name.split("-")[1])
    lon, lat, width, place = THUMB_FRAMES.get(year, THUMB_DEFAULT)
    src = cdir / "overview.tif"
    b = bounds(lon, lat, width)
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        wms = tmp / "basemap.xml"
        wms.write_text(BASEMAP)
        base = warp(str(wms), b, "bilinear", tmp).transpose(1, 2, 0).astype(np.float32)
        a = warp(str(src), b, "near", tmp)[0]
    with rasterio.open(src) as ds:
        colormap = ds.colormap(1)
    lut = np.zeros((256, 4), np.float32)
    for i, rgba_entry in colormap.items():
        lut[i] = rgba_entry
    lut[0] = 0
    rgba = lut[a]
    alpha = rgba[..., 3:4] / 255
    img = base * (1 - alpha) + rgba[..., :3] * alpha
    cover = float((alpha[..., 0] > 0).mean())
    if cover < MIN_COVER:
        raise SystemExit(f"{cdir.name}: only {cover:.0%} of the frame is coloured; "
                         "keeping the previous thumbnail")
    Image.fromarray(img.astype(np.uint8)).save(cdir / "thumbnail.png", optimize=True)
    print(f"{cdir.name}: {place}, {cover:.0%} coloured")
    return cover


if __name__ == "__main__":
    for arg in sys.argv[1:]:
        render(Path(arg))
