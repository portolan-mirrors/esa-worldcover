# Agent guide: ESA WorldCover 10 m 2021 (v200)

Read the [catalog guide](../AGENTS.md) first: it covers the tile ids, the assets, the CRS and the quirks every release shares. This guide covers what is particular to the 2021 map. ESA's statements are quoted with their source.

## This release

- 2,651 tiles, 124.0 GB, under `s3://esa-worldcover/v200/2021/map/`. The map year is 2021; the algorithm is v200, released on 28 October 2022.
- Join key: the item `id`, ESA's tile name, which names the same 3 x 3 degrees in `worldcover-2020-v100`. The CRS is EPSG:4326 at 1/12000 degree.
- The InputQuality layer the PUM describes is not in the bucket: `v200/2021/inputquality/` holds one tile (S51W066).
- ESA's files for this release, as collection assets: `pum` (Product User Manual v2.0 (ESA, PDF)); `pvr` (Product Validation Report v2.0 (ESA, PDF)); `tile-grid` (Tile grid (ESA, GeoJSON)).

## Accuracy at a glance

Global overall accuracy 76.7 ± 0.5%; by continent from 72.5% (Eurasia and Oceania) to 82.1% (Asia) (PUM v2.0, Table 4). The [README](README.md#accuracy) has the table and ESA's notes on where the errors are; filter results in the weaker regions with care.

## Recipes

Tiles that intersect a bounding box (here the Netherlands), with their URLs:

```sql
INSTALL spatial; LOAD spatial;
SELECT id, assets.map.href AS href
FROM read_parquet('https://data.source.coop/portolan-mirrors/esa-worldcover/worldcover-2021-v200/items.parquet')
WHERE ST_Intersects(geometry, ST_MakeEnvelope(3.3, 50.7, 7.3, 53.6))
ORDER BY id;
```

Class shares of tile N51E003 (the Netherlands and Belgium) from its coarsest internal overview (562 x 562 pixels), without reading the full-resolution pixels. Shares of pixels, not of area:

```python
import numpy as np, rasterio
from rasterio.enums import Resampling
href = 'https://data.source.coop/portolan-mirrors/esa-worldcover/worldcover-2021-v200/data/ESA_WorldCover_10m_2021_v200_N51E003_Map.tif'
with rasterio.Env(aws_unsigned=True, AWS_NO_SIGN_REQUEST='YES'), rasterio.open(href) as src:
    a = src.read(1, out_shape=(562, 562), resampling=Resampling.nearest)
codes, counts = np.unique(a[a > 0], return_counts=True)
print({int(c): round(100 * n / counts.sum(), 1) for c, n in zip(codes, counts)})
```

A window at full resolution (central Amsterdam, 0.02 x 0.02 degrees, about 1.4 km east to west and 2.2 km north to south, so 240 x 240 pixels):

```python
import rasterio
from rasterio.windows import from_bounds
href = 'https://data.source.coop/portolan-mirrors/esa-worldcover/worldcover-2021-v200/data/ESA_WorldCover_10m_2021_v200_N51E003_Map.tif'
with rasterio.Env(aws_unsigned=True, AWS_NO_SIGN_REQUEST='YES'), rasterio.open(href) as src:
    w = from_bounds(4.88, 52.36, 4.9, 52.38, src.transform)
    print(src.read(1, window=w).shape)
```

## Related collections

- [`worldcover-2020-v100`](../worldcover-2020-v100/AGENTS.md): ESA WorldCover 10 m 2020 (v100), the same tile grid and legend, a different algorithm.

## Provenance

The state this build used (the v200/2021 listing and a sha256 of every tile) is published at `https://data.source.coop/portolan-mirrors/esa-worldcover/sync/worldcover-2021-v200.json`.
