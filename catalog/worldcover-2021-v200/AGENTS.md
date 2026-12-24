# Agent guide: ESA WorldCover 10 m 2021 (v200)

ESA's statements are quoted with their source. The rest describes the tiles as this mirror read them, and how this mirror catalogs them.

## Shape of the data

- One item per 3 x 3 degree tile. The item id is ESA's tile name, such as `N00E009`: the latitude and longitude of the tile's south-west corner. It is also `worldcover:tile`. The same tile name in another release covers the same area.
- The tile file is `assets.map.href`, ESA's COG over HTTPS. `assets.map.alternate.s3.href` is the same file as `s3://` (anonymous reads: use `--no-sign-request` or `AWS_NO_SIGN_REQUEST=YES`).
- One band, uint8 class codes (see the README legend or `classification:classes`). 0 is nodata.
- Query `items.parquet` (stac-geoparquet, one row per tile) rather than crawling the item JSON or the macrotile subcatalogs.

## CRS and what it costs you

- EPSG:4326, pixels of 1/12000 degree. A pixel is about 9.3 m north to south everywhere, but its east-west size shrinks with the cosine of latitude (about 4.6 m at 60 degrees). A pixel count is not an area: weight each row by its cosine, or reproject to an equal-area CRS first.
- A tile is 36000 x 36000 pixels. Read a window or an overview level, not the whole array (1.3 GB per tile as uint8).

## Quirks

- ESA's bucket sends no CORS headers: browser JavaScript cannot fetch the tiles. Use `overview.tif`, which this mirror serves with CORS, for web maps.
- The tiles carry six internal overview levels, down to 562 x 562 pixels. GDAL picks the matching level on a decimated read, so a low-resolution read of a whole tile does not fetch the full-resolution pixels.
- Open ocean is nodata (0). Coastal sea pixels inside a tile can be class 80, permanent water bodies.
- `datetime` is null; `start_datetime` and `end_datetime` span the map year.
- Do not difference this release against `worldcover-2020-v100` to find change: the README quotes ESA's warning that most differences come from the algorithm.

## Recipes

Tiles per macrotile, from the index:

```sql
SELECT "worldcover:macrotile" AS macrotile, count(*) AS tiles,
       round(sum(assets.map."file:size") / 1e9, 1) AS gb
FROM read_parquet('https://data.source.coop/portolan-mirrors/esa-worldcover/worldcover-2021-v200/items.parquet')
GROUP BY 1 ORDER BY 1;
```

Tiles that intersect a bounding box (here the Netherlands), with their URLs:

```sql
INSTALL spatial; LOAD spatial;
SELECT id, assets.map.href AS href
FROM read_parquet('https://data.source.coop/portolan-mirrors/esa-worldcover/worldcover-2021-v200/items.parquet')
WHERE ST_Intersects(geometry, ST_MakeEnvelope(3.3, 50.7, 7.3, 53.6))
ORDER BY id;
```

Class shares of tile N51E003 (the Netherlands and Belgium) from its coarsest internal overview, without reading the full-resolution pixels:

```python
import numpy as np, rasterio
from rasterio.enums import Resampling
href = 'https://esa-worldcover.s3.eu-central-1.amazonaws.com/v200/2021/map/ESA_WorldCover_10m_2021_v200_N51E003_Map.tif'
with rasterio.open(href) as src:
    a = src.read(1, out_shape=(562, 562), resampling=Resampling.nearest)
codes, counts = np.unique(a[a > 0], return_counts=True)
print({int(c): round(100 * n / counts.sum(), 1) for c, n in zip(codes, counts)})
```

A window at full resolution (central Amsterdam, 0.02 x 0.02 degrees, about 1.4 km east to west and 2.2 km north to south, so 240 x 240 pixels):

```python
import rasterio
from rasterio.windows import from_bounds
href = 'https://esa-worldcover.s3.eu-central-1.amazonaws.com/v200/2021/map/ESA_WorldCover_10m_2021_v200_N51E003_Map.tif'
with rasterio.open(href) as src:
    w = from_bounds(4.88, 52.36, 4.9, 52.38, src.transform)
    print(src.read(1, window=w).shape)
```

## Related collections

- [`worldcover-2020-v100`](../worldcover-2020-v100/AGENTS.md): ESA WorldCover 10 m 2020 (v100), the same tile grid and legend, a different algorithm.

## Provenance

Built by `tools/build_catalog.py` from the anonymous bucket listing and one sha256 pass over each tile (`tools/upstream.py`); the overview by `tools/make_overview.py`. The state each build used (listing, digests) is published at `https://data.source.coop/portolan-mirrors/esa-worldcover/sync/worldcover-2021-v200.json`.
