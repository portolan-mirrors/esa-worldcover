#!/usr/bin/env python3
"""Offline check of the overview writer (tools/make_overview.write_rgba).

A tiny class grid with nodata goes in; the COG that comes out must be uint8
RGBA with the right band interpretation, ESA's colours, alpha 0 exactly where
the map has no data, and statistics that GDAL would compute (colour bands
over mapped pixels only, alpha over all).

Run: python3 tests/test_overview.py
"""
import sys
import tempfile
from pathlib import Path

import numpy as np
import rasterio
from rasterio.enums import ColorInterp

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
from make_overview import class_histogram, write_rgba  # noqa: E402

failures = []


def check(cond, msg):
    print(("ok   " if cond else "FAIL ") + msg)
    if not cond:
        failures.append(msg)


grid = np.array([[0, 10, 20], [20, 20, 0]], np.uint8)
colormap = {10: (0, 100, 0, 255), 20: (255, 187, 34, 255)}
with tempfile.TemporaryDirectory() as tmp:
    out = Path(tmp) / "ov.tif"
    write_rgba(grid, colormap, 0.0, 1.0, out, tags={"source": "test"})
    with rasterio.open(out) as src:
        check(src.count == 4 and all(d == "uint8" for d in src.dtypes), "four uint8 bands")
        check(list(src.colorinterp) == [ColorInterp.red, ColorInterp.green, ColorInterp.blue,
                                        ColorInterp.alpha], "red, green, blue, alpha")
        a = src.read()
        stats = [src.tags(b) for b in range(1, 5)]
check(tuple(a[:, 0, 1]) == (0, 100, 0, 255) and tuple(a[:, 0, 2]) == (255, 187, 34, 255),
      "class pixels carry ESA's colours, opaque")
check(list(a[3].ravel()) == [0, 255, 255, 255, 255, 0], "alpha is 0 exactly where there is no data")
red = np.array([0, 255, 255, 255], float)  # the mapped pixels' red values
check(abs(float(stats[0]["STATISTICS_MEAN"]) - red.mean()) < 1e-4
      and abs(float(stats[0]["STATISTICS_STDDEV"]) - red.std()) < 1e-4
      and stats[0]["STATISTICS_MINIMUM"] == "0" and stats[0]["STATISTICS_MAXIMUM"] == "255",
      "red statistics count mapped pixels only")
check(abs(float(stats[0]["STATISTICS_VALID_PERCENT"]) - 100 * 4 / 6) < 1e-3,
      "the valid percent is the share of mapped pixels")
check(abs(float(stats[3]["STATISTICS_MEAN"]) - 255 * 4 / 6) < 1e-4
      and stats[3]["STATISTICS_VALID_PERCENT"] == "100.0000",
      "alpha statistics count every pixel")

big = np.random.default_rng(104).choice(np.array([0, 10, 20, 80], np.uint8), size=(1300, 7))
check(np.array_equal(class_histogram(big, rows=512), np.bincount(big.ravel(), minlength=256)),
      "the sliced histogram equals a whole-grid count")

if failures:
    sys.exit(1)
print("overview writer ok")
