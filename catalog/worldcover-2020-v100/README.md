# ESA WorldCover 10 m 2020 (v100)

[Open in data browser](https://browser.portolan-sdi.org/#/external/data.source.coop/portolan-mirrors/esa-worldcover/worldcover-2020-v100/collection.json) · [Source repository](https://github.com/portolan-mirrors/esa-worldcover) · [Report a problem](https://github.com/portolan-mirrors/esa-worldcover/issues) · [Hosting repository](https://source.coop/portolan-mirrors/esa-worldcover)

ESA WorldCover is a global land cover map at 10 m resolution, in 11 classes, made from Copernicus Sentinel-1 radar and Sentinel-2 optical data. This collection is the map for 2020 (1 January to 31 December), made with algorithm v100 and released in October 2021. It was produced by the ESA WorldCover consortium, led by [VITO](https://vito.be), for the European Space Agency. ESA publishes it as 2,651 cloud-optimized GeoTIFF tiles of 3 x 3 degrees in the public `s3://esa-worldcover` bucket on AWS (123.7 GB). Each tile holds one band of class codes, covering the land observed by Sentinel-2, except Antarctica.

This mirror catalogs every tile as a STAC item and links it in place: no tile is copied. It adds an item index, a 1 km global overview for maps, and this documentation. Read the [agent guide](AGENTS.md) before you query.

## Do not compare releases as a change map

ESA's [PUM v2.0, section 2.2, page 10](https://esa-worldcover.s3.eu-central-1.amazonaws.com/v200/2021/docs/WorldCover_PUM_V2.0.pdf#page=10): "Since the WorldCover maps for 2020 and 2021 were generated with different algorithm versions (v100 and v200, respectively), changes between the maps should be treated with caution, as they include both changes in real land cover and changes due to the used algorithms ... In fact, most changes between both maps are due to changes in the used algorithms." The other release in this catalog: [ESA WorldCover 10 m 2021 (v200)](../worldcover-2021-v200/README.md).

## What is here

| Asset | What it is |
|---|---|
| `map` on each item | ESA's COG for one tile, linked in place, with its size and sha256 |
| [`items.parquet`](https://data.source.coop/portolan-mirrors/esa-worldcover/worldcover-2020-v100/items.parquet) | stac-geoparquet index, one row per tile |
| [`overview.tif`](https://data.source.coop/portolan-mirrors/esa-worldcover/worldcover-2020-v100/overview.tif) | Global overview COG at 1/120 degree (about 1 km), built by this mirror, served with CORS |
| `styles/default.json` | MapLibre style of the overview, in ESA's colours |
| `pum`, `pvr`, `legend-qml`, `tile-grid`, `vrt`, `mosaicjson` | ESA's manuals and support files, linked in place |

The items sit in 18 subcatalogs, one per ESA macrotile of 60 x 60 degrees (the grouping of ESA's bulk downloads), each split into blocks of 12 x 12 degrees so that no folder lists more than 16 tiles. The macrotile of a tile is `worldcover:macrotile` in the index.

## Legend

| Code | Class | Colour | Definition ([PUM v2.0, Table 3, page 15](https://esa-worldcover.s3.eu-central-1.amazonaws.com/v200/2021/docs/WorldCover_PUM_V2.0.pdf#page=15)) |
|---:|---|---|---|
| 10 | Tree cover | `#006400` | Any geographic area dominated by trees with a cover of 10% or more. |
| 20 | Shrubland | `#ffbb22` | Any geographic area dominated by natural shrubs having a cover of 10% or more. |
| 30 | Grassland | `#ffff4c` | Any geographic area dominated by natural herbaceous plants with a cover of 10% or more. |
| 40 | Cropland | `#f096ff` | Land covered with annual cropland that is sowed/planted and harvestable at least once within the 12 months after the sowing/planting date. |
| 50 | Built-up | `#fa0000` | Land covered by buildings, roads and other man-made structures such as railroads. |
| 60 | Bare / sparse vegetation | `#b4b4b4` | Lands with exposed soil, sand, or rocks and never has more than 10% vegetated cover during any time of the year. |
| 70 | Snow and ice | `#f0f0f0` | Any geographic area covered by snow or glaciers persistently. |
| 80 | Permanent water bodies | `#0064c8` | Any geographic area covered for most of the year (more than 9 months) by water bodies: lakes, reservoirs, and rivers. |
| 90 | Herbaceous wetland | `#0096a0` | Land dominated by natural herbaceous vegetation (cover of 10% or more) that is permanently or regularly flooded by fresh, brackish or salt water. |
| 95 | Mangroves | `#00cf75` | Taxonomically diverse, salt-tolerant tree and other plant species which thrive in intertidal zones of sheltered tropical shores, "overwash" islands, and estuaries. |
| 100 | Moss and lichen | `#fae6a0` | Land covered with lichens and/or mosses. |
| 0 | No data | transparent | Outside the mapped area (tile nodata value). |

The colours are ESA's: the colour table in each tile and the QGIS legend in ESA's `docs/` folder. The collection's `classification:classes` carries the same codes.

## Quickstart

Find the tile that covers a point, then read the class there. This Python reads one pixel of a linked tile with rasterio:

```python
import duckdb, rasterio
con = duckdb.connect()
con.sql("INSTALL spatial; LOAD spatial;")
href = con.execute("""
    SELECT assets.map.href
    FROM read_parquet('https://data.source.coop/portolan-mirrors/esa-worldcover/worldcover-2020-v100/items.parquet')
    WHERE ST_Intersects(geometry, ST_Point(4.35, 50.85))  -- central Brussels
""").fetchone()[0]
with rasterio.open(href) as src:
    code = next(src.sample([(4.35, 50.85)]))[0]
print(href.rsplit('/', 1)[-1], code)
```

The result is a class code from the legend; 50 (built-up) in central Brussels.

## Accuracy

Global overall accuracy 74.4 ± 0.1%, from ESA's independent validation. The [Product User Manual, page 21](https://esa-worldcover.s3.eu-central-1.amazonaws.com/v100/2020/docs/WorldCover_PUM_V1.0.pdf#page=21): "The validation results showed that the overall accuracy of the WorldCover product is 74.4 ±0.1% for 2020. In terms of land cover types, tree cover and snow/ice, cropland, water body, and bare/sparse vegetation classes had high accuracies, while shrubs, herbaceous wetland, and moss/lichen classes were mapped with lower accuracies."

Overall accuracy (%) by continent, from ESA's PUM v1.0, Table 3:

| Region | Overall accuracy (%) |
|---|---:|
| Global | 74.4 ± 0.1 |
| Africa | 73.6 ± 0.2 |
| Europe | 76.8 ± 0.2 |
| Eurasia | 70.2 ± 0.2 |
| Asia | 80.7 ± 0.1 |
| Oceania | 67.5 ± 0.2 |
| North America | 72.2 ± 0.2 |
| South America | 76.1 ± 0.2 |

Where ESA's validation found the errors (quoted):

- "The lower accuracy for Oceania could be due to high shrubland and grassland confusions in the open shrublands of Australia." ([PUM v1.0, section 6, page 21](https://esa-worldcover.s3.eu-central-1.amazonaws.com/v100/2020/docs/WorldCover_PUM_V1.0.pdf#page=21))
- Midland, Texas, USA (Figure 7-1): "WorldCover v100 previously overestimated cropland in the suburban areas significantly." ([PVR v2.0, section 3.2, on this release, page 17](https://esa-worldcover.s3.eu-central-1.amazonaws.com/v200/2021/docs/WorldCover_PVR_V2.0.pdf#page=17))
- Khangai mountains, Mongolia (Figure 7-5): "This high altitude region (> 2000m above sea level) had an overestimation of lichen/moss class in the WorldCover 2020 v100." ([PVR v2.0, section 3.2, on this release, page 19](https://esa-worldcover.s3.eu-central-1.amazonaws.com/v200/2021/docs/WorldCover_PVR_V2.0.pdf#page=19))

Overall accuracy covers all classes together, and one class can be far less accurate: in Europe, the 2021 v200 map's shrubland has a user's accuracy of 36.4 ± 8.0% ([PVR v2.0, Table A2.2, page 27](https://esa-worldcover.s3.eu-central-1.amazonaws.com/v200/2021/docs/WorldCover_PVR_V2.0.pdf#page=27)). For one class in one region, use the confusion matrices per continent in the release's validation report. A latitude-weighted pixel count gives the mapped area of a class, not an area corrected for classification errors.

## Uses

Suited to:

- the mapped area of a class in a region, with pixel counts weighted by latitude (see the [agent guide](AGENTS.md)), read against the accuracy above;
- a land cover basemap for one year, at 10 m from the tiles or 1 km from the overview.

Not suited to:

- change detection between releases: ESA, "the WorldCover v100 for 2020 and v200 for 2021 cannot be compared to identify changes in land cover" ([PVR v2.0, section 5, page 23](https://esa-worldcover.s3.eu-central-1.amazonaws.com/v200/2021/docs/WorldCover_PVR_V2.0.pdf#page=23));
- areas from unweighted pixel counts, or from the overview;
- analysis of ESA's web map service images: ESA says they "are not suitable for analysis as the data are represented only as RGB images" ([Product User Manual, section 5.3.1, page 18](https://esa-worldcover.s3.eu-central-1.amazonaws.com/v100/2020/docs/WorldCover_PUM_V1.0.pdf#page=18)).

## Known limitations

ESA lists these in the [Product User Manual](https://esa-worldcover.s3.eu-central-1.amazonaws.com/v100/2020/docs/WorldCover_PUM_V1.0.pdf), section 4 (quoted):

- Cloud artefacts in areas with a high cloud cover % (see e.g. 7.38°E; 1.58°N): Despite the use of Sentinel-1, cloud artefacts might still appear in areas with persistent cloud cover. ([Product User Manual, page 15](https://esa-worldcover.s3.eu-central-1.amazonaws.com/v100/2020/docs/WorldCover_PUM_V1.0.pdf#page=15))
- Hard borders (see e.g. 63°W, 23°S): In areas with a high confusion between land cover classes, Sentinel-2 orbit borders or block borders might be visible due to sensitivity of the model inference to the different amount of observations/input signal between neighbouring areas. ([Product User Manual, page 15](https://esa-worldcover.s3.eu-central-1.amazonaws.com/v100/2020/docs/WorldCover_PUM_V1.0.pdf#page=15))
- Water on glaciers/ice sheets (e.g. 73,28°W, 49.89°S): Some areas in the ablation zone of glaciers are sometimes misclassified as water bodies. ([Product User Manual, page 15](https://esa-worldcover.s3.eu-central-1.amazonaws.com/v100/2020/docs/WorldCover_PUM_V1.0.pdf#page=15))
- Irrigated agriculture vs wetland confusion (e.g. 116.30°C, 29.05°N): Due to the high spectral similarity between irrigated agriculture and herbaceous wetland, sometimes misclassifications happen between those classes ([Product User Manual, page 16](https://esa-worldcover.s3.eu-central-1.amazonaws.com/v100/2020/docs/WorldCover_PUM_V1.0.pdf#page=16))
- Lichen artefact (e.g. 94.65°E; 50.20°N): A moss/lichen artefact is visible in west-mongolia ([Product User Manual, page 16](https://esa-worldcover.s3.eu-central-1.amazonaws.com/v100/2020/docs/WorldCover_PUM_V1.0.pdf#page=16))

Limits of this mirror:

- ESA's bucket sends no CORS headers, so a web page cannot read the tiles. GDAL, rasterio, QGIS and other desktop or server tools can. The overview is hosted here with CORS for browsers.
- The overview is a 1 km mode resample of each tile's internal 1125 px overview, not of the 10 m pixels, so an overview pixel need not hold the majority class of the 10 m pixels under it. Classes that cover small patches, such as built-up and mangroves, can shrink or disappear in it. Do not compute areas from it.
- Only the Map layer is cataloged. The InputQuality layer that the PUM describes is not in the bucket for this release (the v200 `inputquality/` folder holds one tile). The Sentinel-1 and Sentinel-2 composites in `s3://esa-worldcover-s1` and `s3://esa-worldcover-s2` are out of scope.

## Provenance

Source: `s3://esa-worldcover/v100/2020/map/` (eu-central-1), listed anonymously. Each item's `file:checksum` is the sha256 of one full read of the tile: most of the bucket's ETags are multipart (`<md5>-<parts>`), so an ETag is not a digest of the file. The geometry and `proj:transform` come from the tile name and ESA's grid (1/12000 degree pixels, 36000 x 36000 per tile). The collection's `updated` is the time of the last sync that found a change, and `worldcover:source_updated` is the newest LastModified in ESA's listing. A weekly job keeps the catalog current; see the [repository](https://github.com/portolan-mirrors/esa-worldcover#how-this-mirror-stays-current).

## License and citation

[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). ESA: "The WorldCover product is provided free of charge, without restriction of use." For a published map, ESA asks for this attribution: "© ESA WorldCover project 2020 / Contains modified Copernicus Sentinel data (2020) processed by ESA WorldCover consortium" ([Product User Manual, page 17](https://esa-worldcover.s3.eu-central-1.amazonaws.com/v100/2020/docs/WorldCover_PUM_V1.0.pdf#page=17), sections 5.1 and 5.2).

Cite the data as: Zanaga, D., Van De Kerchove, R., De Keersmaecker, W., Souverijns, N., Brockmann, C., Quast, R., Wevers, J., Grosu, A., Paccini, A., Vergnaud, S., Cartus, O., Santoro, M., Fritz, S., Georgieva, I., Lesiv, M., Carter, S., Herold, M., Li, Linlin, Tsendbazar, N.E., Ramoino, F., Arino, O., 2021. ESA WorldCover 10 m 2020 v100. doi:10.5281/zenodo.5571936. [doi:10.5281/zenodo.5571936](https://doi.org/10.5281/zenodo.5571936)
