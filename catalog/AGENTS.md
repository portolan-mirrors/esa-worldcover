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

Tiles per macrotile and the gigabytes they hold, in every release:

```sql
SELECT collection, "worldcover:macrotile" AS macrotile, count(*) AS tiles,
       round(sum(assets.map."file:size") / 1e9, 1) AS gb
FROM read_parquet([
    'https://data.source.coop/portolan-mirrors/esa-worldcover/worldcover-2020-v100/items.parquet',
    'https://data.source.coop/portolan-mirrors/esa-worldcover/worldcover-2021-v200/items.parquet'
])
GROUP BY 1, 2 ORDER BY 1, 2;
```

Each collection's README has a quickstart that reads a pixel, and its agent guide the recipes for windows, overviews and bounding boxes: [worldcover-2020-v100](worldcover-2020-v100/AGENTS.md), [worldcover-2021-v200](worldcover-2021-v200/AGENTS.md).

## Shape of the data, in every release

- One item per 3 x 3 degree tile. The item id is ESA's tile name, such as `N00E009`: the latitude and longitude of the tile's south-west corner.
- The tile file is `assets.map.href`, ESA's COG over HTTPS. `assets.map.alternate.s3.href` is the same file as `s3://` (anonymous reads: use `--no-sign-request` or `AWS_NO_SIGN_REQUEST=YES`).
- One band, uint8 class codes (see a collection README's legend or `classification:classes`). 0 is nodata.
- A tile is 36000 x 36000 pixels (1.3 GB as uint8). Read a window or an overview level: the tiles carry six internal overview levels, down to 562 x 562 pixels, and GDAL picks the matching level on a decimated read.
- `datetime` is null; `start_datetime` and `end_datetime` span the map year.

## CRS and what it costs you

EPSG:4326, pixels of 1/12000 degree. A pixel is about 9.3 m north to south everywhere, but its east-west size shrinks with the cosine of latitude (about 4.6 m at 60 degrees). A pixel count is not an area: weight each row by its cosine, or reproject to an equal-area CRS first.

## Join keys

The item `id` (also `worldcover:tile`) is ESA's tile name, such as `N00E009`. The same name covers the same 3 x 3 degrees in every release, so it joins releases tile to tile. Pixel grids are identical too (1/12000 degree, 36000 x 36000 per tile). The class codes (10 to 100, 0 is nodata) are the same in every release.

## Quirks that produce silently wrong answers

- The releases use different algorithms. ESA: "most changes between both maps are due to changes in the used algorithms" ([PUM v2.0, section 2.2, page 10](https://esa-worldcover.s3.eu-central-1.amazonaws.com/v200/2021/docs/WorldCover_PUM_V2.0.pdf#page=10)). A pixel difference between releases is not a change map.
- ESA's bucket sends no CORS headers, so browser code cannot read the tiles. GDAL and rasterio can. The overviews here are served with CORS.
- Open ocean is nodata (0). Coastal sea pixels inside a tile can be class 80, permanent water bodies.
- The overview is a mode resample at about 1 km. Do not measure areas from it.

## Structure

Structural links are relative. The root carries an absolute `self` link. Each collection's `related` links point at the other releases. Rows of `items.parquet` carry absolute links, since a row has no folder to resolve a relative one against.
