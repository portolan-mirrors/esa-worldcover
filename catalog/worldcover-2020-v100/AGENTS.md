# Agent guide: ESA WorldCover 10 m 2020 (v100)

Read the [catalog guide](../AGENTS.md) first: it covers the tile ids, the assets, the CRS and the quirks every release shares. This guide covers what is particular to the 2020 map. ESA's statements are quoted with their source.

## This release

- 2,651 tiles, 123.7 GB, under `s3://esa-worldcover/v100/2020/map/`. The map year is 2020; the algorithm is v100, released in October 2021.
- Join key: the item `id`, ESA's tile name, which names the same 3 x 3 degrees in `worldcover-2021-v200`. The CRS is EPSG:4326 at 1/12000 degree.
- The bucket has no InputQuality layer for 2020: `v100/2020/` holds only `map/`, `docs/`, the grid files, the VRT and the MosaicJSON.
- ESA's files for this release, as collection assets: `pum` (Product User Manual v1.0 (ESA, PDF)); `pvr` (Product Validation Report v1.1 (ESA, PDF)); `legend-qml` (QGIS colour legend (ESA, QML)); `tile-grid` (Tile grid of the 2020 map (ESA, GeoJSON)); `vrt` (GDAL virtual mosaic of all map tiles (ESA, VRT)); `mosaicjson` (MosaicJSON of all map tiles (ESA, gzip)).

## Accuracy at a glance

Global overall accuracy 74.4 ± 0.1%; by continent from 67.5% (Oceania) to 80.7% (Asia) (PUM v1.0, Table 3). The [README](README.md#accuracy) has the table and ESA's notes on where the errors are; filter results in the weaker regions with care.

## Recipes

Tiles that intersect a bounding box (here central Kenya), with their URLs:

```sql
INSTALL spatial; LOAD spatial;
SELECT id, assets.map.href AS href
FROM read_parquet('https://data.source.coop/portolan-mirrors/esa-worldcover/worldcover-2020-v100/items.parquet')
WHERE ST_Intersects(geometry, ST_MakeEnvelope(36.0, -2.0, 38.0, 0.5))
ORDER BY id;
```

Class shares of tile S03E036 (Nairobi and the Kenyan highlands) from its coarsest internal overview (562 x 562 pixels), without reading the full-resolution pixels. Shares of pixels, not of area:

```python
import numpy as np, rasterio
from rasterio.enums import Resampling
href = 'https://data.source.coop/portolan-mirrors/esa-worldcover/worldcover-2020-v100/data/ESA_WorldCover_10m_2020_v100_S03E036_Map.tif'
with rasterio.Env(aws_unsigned=True, AWS_NO_SIGN_REQUEST='YES'), rasterio.open(href) as src:
    a = src.read(1, out_shape=(562, 562), resampling=Resampling.nearest)
codes, counts = np.unique(a[a > 0], return_counts=True)
print({int(c): round(100 * n / counts.sum(), 1) for c, n in zip(codes, counts)})
```

A window at full resolution (central Nairobi, 0.02 x 0.02 degrees, about 2.2 km east to west and 2.2 km north to south, so 240 x 240 pixels):

```python
import rasterio
from rasterio.windows import from_bounds
href = 'https://data.source.coop/portolan-mirrors/esa-worldcover/worldcover-2020-v100/data/ESA_WorldCover_10m_2020_v100_S03E036_Map.tif'
with rasterio.Env(aws_unsigned=True, AWS_NO_SIGN_REQUEST='YES'), rasterio.open(href) as src:
    w = from_bounds(36.81, -1.3, 36.83, -1.28, src.transform)
    print(src.read(1, window=w).shape)
```

ESA's GDAL virtual mosaic (`vrt`) reads across tile edges as one raster. It names ESA's own tiles as `/vsis3/` paths, not this mirror's copies, so GDAL needs anonymous S3 access in ESA's bucket's region, and a browser cannot use it. This window straddles the equator, the edge between tiles S03E036 and N00E036, north of Nairobi:

```python
import numpy as np, rasterio
from rasterio.windows import from_bounds
with rasterio.Env(aws_unsigned=True, AWS_NO_SIGN_REQUEST='YES', AWS_REGION='eu-central-1'):
    with rasterio.open('https://esa-worldcover.s3.eu-central-1.amazonaws.com/v100/2020/ESA_WorldCover_10m_2020_v100_Map_AWS.vrt') as src:
        a = src.read(1, window=from_bounds(36.8, -0.02, 36.84, 0.02, src.transform))
print(a.shape, np.unique(a).tolist())
```

## Related collections

- [`worldcover-2021-v200`](../worldcover-2021-v200/AGENTS.md): ESA WorldCover 10 m 2021 (v200), the same tile grid and legend, a different algorithm.

## Provenance

The state this build used (the v100/2020 listing and a sha256 of every tile) is published at `https://data.source.coop/portolan-mirrors/esa-worldcover/sync/worldcover-2020-v100.json`.
