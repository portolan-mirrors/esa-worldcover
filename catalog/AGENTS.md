# Agent guide: ESA WorldCover 10 m

ESA's statements are quoted with their source. The rest describes the tiles as this mirror read them, and how this mirror catalogs them.
The root is <https://data.source.coop/portolan-mirrors/esa-worldcover/catalog.json>.

## What this catalog holds

One collection per WorldCover release, with the id `worldcover-<year>-<version>`: `worldcover-2020-v100`, `worldcover-2021-v200`. Each collection has:

- one item per 3 x 3 degree tile, whose `map` asset links ESA's COG in place (`s3://esa-worldcover`, eu-central-1), with its size and sha256;
- `items.parquet`, the stac-geoparquet index of those items;
- `overview.tif`, a 1/120 degree global overview built by this mirror.

The items sit in subcatalogs: ESA's 60 x 60 degree macrotiles, each split into 12 x 12 degree blocks. They only group items: query `items.parquet` instead of crawling them.

## How to read it

List the releases from the root:

```python
import json, urllib.request
root = json.load(urllib.request.urlopen("https://data.source.coop/portolan-mirrors/esa-worldcover/catalog.json"))
print([l["href"] for l in root["links"] if l["rel"] == "child"])
```

Find the tile of a point in every release, with DuckDB. HTTPS has no directory listing, so name each release's index:

```sql
INSTALL spatial; LOAD spatial;
SELECT collection, id, assets.map.href AS href
FROM read_parquet([
    'https://data.source.coop/portolan-mirrors/esa-worldcover/worldcover-2020-v100/items.parquet',
    'https://data.source.coop/portolan-mirrors/esa-worldcover/worldcover-2021-v200/items.parquet'
])
WHERE ST_Intersects(geometry, ST_Point(-58.38, -34.6))  -- Buenos Aires
ORDER BY collection;
```

Each collection's [README](worldcover-2021-v200/README.md) has a quickstart that reads a pixel, and its [agent guide](worldcover-2021-v200/AGENTS.md) the recipes for windows, overviews and bounding boxes.

## Join keys

The item `id` (also `worldcover:tile`) is ESA's tile name, such as `N00E009`. The same name covers the same 3 x 3 degrees in every release, so it joins releases tile to tile. Pixel grids are identical too (1/12000 degree, 36000 x 36000 per tile). The class codes (10 to 100, 0 is nodata) are the same in every release.

## Quirks that produce silently wrong answers

- The releases use different algorithms. ESA: "most changes between both maps are due to changes in the used algorithms" ([PUM v2.0, section 2.2, page 10](https://esa-worldcover.s3.eu-central-1.amazonaws.com/v200/2021/docs/WorldCover_PUM_V2.0.pdf#page=10)). A pixel difference between releases is not a change map.
- EPSG:4326 pixels shrink east to west with latitude. Counting pixels is not measuring area.
- ESA's bucket sends no CORS headers, so browser code cannot read the tiles. GDAL and rasterio can. The overviews here are served with CORS.
- The overview is a mode resample at about 1 km. Do not measure areas from it.

## Structure

Structural links are relative. The root carries an absolute `self` link. Each collection's `related` links point at the other releases. Rows of `items.parquet` carry absolute links, since a row has no folder to resolve a relative one against.
