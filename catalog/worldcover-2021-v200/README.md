# ESA WorldCover 10 m 2021 (v200)

[Open in data browser](https://browser.portolan-sdi.org/#/external/data.source.coop/portolan-mirrors/esa-worldcover/worldcover-2021-v200/collection.json) · [Source repository](https://github.com/portolan-mirrors/esa-worldcover) · [Report a problem](https://github.com/portolan-mirrors/esa-worldcover/issues) · [Hosting repository](https://source.coop/portolan-mirrors/esa-worldcover)

ESA WorldCover is a global land cover map at 10 m resolution, in 11 classes, made from Copernicus Sentinel-1 radar and Sentinel-2 optical data. This collection is the map for 2021 (1 January to 31 December), made with algorithm v200 and released on 28 October 2022. It was produced by the ESA WorldCover consortium, led by [VITO](https://vito.be), for the European Space Agency. ESA publishes it as 2,651 cloud-optimized GeoTIFF tiles of 3 x 3 degrees in the public `s3://esa-worldcover` bucket on AWS (124.0 GB). Each tile holds one band of class codes, covering the land observed by Sentinel-2, except Antarctica.

This mirror catalogs every tile as a STAC item and holds a byte-for-byte copy of it, because ESA's bucket sends no CORS headers and so a browser cannot read it there. It adds an item index, a 1 km global overview for maps, and this documentation. Read the [agent guide](AGENTS.md) before you query.

**Do not difference this map against [ESA WorldCover 10 m 2020 (v100)](../worldcover-2020-v100/README.md) to find change.** ESA: "most changes between both maps are due to changes in the used algorithms" ([PUM v2.0, section 2.2, page 10](https://esa-worldcover.s3.eu-central-1.amazonaws.com/v200/2021/docs/WorldCover_PUM_V2.0.pdf#page=10)).

## What is here

| Asset | What it is |
|---|---|
| `map` on each item | This mirror's copy of ESA's COG for one tile, served with CORS, with its size and sha256; `alternate` names ESA's original |
| [`items.parquet`](https://data.source.coop/portolan-mirrors/esa-worldcover/worldcover-2021-v200/items.parquet) | stac-geoparquet index, one row per tile |
| [`overview.tif`](https://data.source.coop/portolan-mirrors/esa-worldcover/worldcover-2021-v200/overview.tif) | Global overview COG at 1/120 degree (about 1 km), RGBA in ESA's colours, built by this mirror |
| `styles/default.json` | MapLibre style of the overview, in ESA's colours |
| `pum`, `pvr`, `tile-grid` | ESA's manuals and support files, linked in place |

The items sit in 18 subcatalogs, one per ESA macrotile of 60 x 60 degrees (the grouping of ESA's bulk downloads), each split into blocks of 12 x 12 degrees so that no folder lists more than 16 tiles. The macrotile of a tile is `worldcover:macrotile` in the index.

## Legend

| Code | Class | Colour |
|---:|---|---|
| 10 | Tree cover | `#006400` |
| 20 | Shrubland | `#ffbb22` |
| 30 | Grassland | `#ffff4c` |
| 40 | Cropland | `#f096ff` |
| 50 | Built-up | `#fa0000` |
| 60 | Bare / sparse vegetation | `#b4b4b4` |
| 70 | Snow and ice | `#f0f0f0` |
| 80 | Permanent water bodies | `#0064c8` |
| 90 | Herbaceous wetland | `#0096a0` |
| 95 | Mangroves | `#00cf75` |
| 100 | Moss and lichen | `#fae6a0` |
| 0 | No data | transparent |

ESA's definition of each class is in the [catalog README](../README.md#legend); the codes and colours are the same in every release. The colours are the colour table in each tile, and `classification:classes` carries the same codes.

## Quickstart

Find the tile that covers a point, then read the class there. This Python reads one pixel of a tile with rasterio:

```python
import duckdb, rasterio
con = duckdb.connect()
con.sql("INSTALL spatial; LOAD spatial;")
href = con.execute("""
    SELECT assets.map.href
    FROM read_parquet('https://data.source.coop/portolan-mirrors/esa-worldcover/worldcover-2021-v200/items.parquet')
    WHERE ST_Intersects(geometry, ST_Point(4.35, 50.85))  -- central Brussels
""").fetchone()[0]
# Unsigned, so a stale AWS profile or keys in the environment cannot break the read.
with rasterio.Env(aws_unsigned=True, AWS_NO_SIGN_REQUEST='YES'), rasterio.open(href) as src:
    code = next(src.sample([(4.35, 50.85)]))[0]
print(href.rsplit('/', 1)[-1], code)
```

The result is a class code from the legend; 50 (built-up) in central Brussels.

## Accuracy

Global overall accuracy 76.7 ± 0.5%, from ESA's independent validation. The [Product User Manual, page 24](https://esa-worldcover.s3.eu-central-1.amazonaws.com/v200/2021/docs/WorldCover_PUM_V2.0.pdf#page=24): "The validation results showed that the global overall accuracy of the WorldCover 2021 v200 product is 76.7±0.5. In terms of class-specific accuracies at the global scale, grassland, cropland, bare/sparse vegetation, and permanent water classes have slightly higher accuracies for the WorldCover 2021 v200 compared to the WorldCover 2020 v100; Built-up, herbaceous wetlands, and lichen/moss classes have seen a significant increase in the accuracies."

Overall accuracy (%) by continent, from ESA's PUM v2.0, Table 4:

| Region | Overall accuracy (%) |
|---|---:|
| Global | 76.7 ± 0.5 |
| Africa | 76.5 ± 1.3 |
| Europe | 77.9 ± 1.0 |
| Eurasia | 72.5 ± 1.3 |
| Asia | 82.1 ± 1.0 |
| Oceania | 72.5 ± 1.3 |
| North America | 74.6 ± 1.2 |
| South America | 77.9 ± 1.1 |

Where ESA's validation found the errors (quoted):

- "The lower accuracy for Oceania could be due to high shrubland vs grassland and trees vs grassland confusions in the open woodlands of Australia. Similarly, high shrubland vs trees and grassland vs trees confusions in Siberian temperate tundra regions could explain the lower overall accuracy in Eurasia." ([PVR v2.0, section 3.1, page 16](https://esa-worldcover.s3.eu-central-1.amazonaws.com/v200/2021/docs/WorldCover_PVR_V2.0.pdf#page=16))
- Midland, Texas, USA (Figure 7-1): "In this area, although slightly better compared to v100, v200 underestimates shrubland areas in the natural parks and open spaces." ([PVR v2.0, section 3.2, page 17](https://esa-worldcover.s3.eu-central-1.amazonaws.com/v200/2021/docs/WorldCover_PVR_V2.0.pdf#page=17))

Overall accuracy covers all classes together, and one class can be far less accurate: in Europe, the 2021 v200 map's shrubland has a user's accuracy of 36.4 ± 8.0% ([PVR v2.0, Table A2.2, page 27](https://esa-worldcover.s3.eu-central-1.amazonaws.com/v200/2021/docs/WorldCover_PVR_V2.0.pdf#page=27)). For one class in one region, use the confusion matrices per continent in the release's validation report. A latitude-weighted pixel count gives the mapped area of a class, not an area corrected for classification errors.

## Uses

Suited to:

- what ESA's validation shows this map capturing: Mato Grosso, Brazil (Figure 8-1): "In Figure 8-1, forest clearings in Mato Grosso, Brazil are correctly depicted" ([PVR v2.0, section 3.2 (Figure 8), page 19](https://esa-worldcover.s3.eu-central-1.amazonaws.com/v200/2021/docs/WorldCover_PVR_V2.0.pdf#page=19));
- what ESA's validation shows this map capturing: Sua Pan, Botswana (Figure 8-4): "areas that were continuously flooded in 2021 were mapped correctly as water in the WorldCover 2021 v200, while the rest was mapped as bare/sparse vegetation since the flooding was temporary." ([PVR v2.0, section 3.2 (Figure 8), page 19](https://esa-worldcover.s3.eu-central-1.amazonaws.com/v200/2021/docs/WorldCover_PVR_V2.0.pdf#page=19));
- the mapped area of a class in a region, with pixel counts weighted by latitude (see the [catalog guide](../AGENTS.md#crs-and-what-it-costs-you)), read against the accuracy above;
- a land cover basemap for one year, at 10 m from the tiles or 1 km from the overview.

Not suited to:

- change detection between releases: ESA, "the WorldCover v100 for 2020 and v200 for 2021 cannot be compared to identify changes in land cover" ([PVR v2.0, section 5, page 23](https://esa-worldcover.s3.eu-central-1.amazonaws.com/v200/2021/docs/WorldCover_PVR_V2.0.pdf#page=23));
- areas from unweighted pixel counts, or from the overview;
- analysis of ESA's web map service images: ESA says they "are not suitable for analysis as the data are represented only as RGB images" ([Product User Manual, section 5.3.1, page 20](https://esa-worldcover.s3.eu-central-1.amazonaws.com/v200/2021/docs/WorldCover_PUM_V2.0.pdf#page=20)).

## Known limitations

ESA lists these in the [Product User Manual](https://esa-worldcover.s3.eu-central-1.amazonaws.com/v200/2021/docs/WorldCover_PUM_V2.0.pdf), section 4 (quoted):

- Cloud artefacts in areas with a high cloud cover % (see e.g. 7.38°E; 1.58°N): Despite the use of Sentinel-1, cloud artefacts might still appear in areas with persistent cloud cover. ([Product User Manual, page 17](https://esa-worldcover.s3.eu-central-1.amazonaws.com/v200/2021/docs/WorldCover_PUM_V2.0.pdf#page=17))
- Hard borders (see e.g. 31.40°E, 13.20°N): In areas with a high confusion between land cover classes, Sentinel-2 orbit borders or block borders might be visible due to sensitivity of the model inference to the different amount of observations/input signal between neighbouring areas. ([Product User Manual, page 17](https://esa-worldcover.s3.eu-central-1.amazonaws.com/v200/2021/docs/WorldCover_PUM_V2.0.pdf#page=17))
- Water on glaciers/ice sheets/mountain shadows (e.g. 73.28°W, 49.89°S): Some areas in the ablation zone of glaciers & mountain shadows are sometimes misclassified as water bodies. ([Product User Manual, page 17](https://esa-worldcover.s3.eu-central-1.amazonaws.com/v200/2021/docs/WorldCover_PUM_V2.0.pdf#page=17))
- Agriculture vs wetland confusion (e.g. 56.73°W, 27.28°S): Due to the high spectral similarity between (irrigated) agriculture and herbaceous wetland, sometimes misclassifications happen between those classes ([Product User Manual, page 18](https://esa-worldcover.s3.eu-central-1.amazonaws.com/v200/2021/docs/WorldCover_PUM_V2.0.pdf#page=18))

Limits of this release in this mirror: only the Map layer is cataloged. The InputQuality layer the PUM describes is not in the bucket: `v200/2021/inputquality/` holds one tile (S51W066). The [catalog README](../README.md#limits-of-this-mirror) lists the limits every release shares (what the overview is not for).

## Provenance

Source: `s3://esa-worldcover/v200/2021/map/` (eu-central-1), listed anonymously, last changed upstream 2022-10-26. How the items, checksums and the overview are made, and how they stay current: [catalog README](../README.md#how-this-mirror-is-built).

## License and citation

[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). ESA: "The WorldCover product is provided free of charge, without restriction of use." For a published map, ESA asks for this attribution: "© ESA WorldCover project 2021 / Contains modified Copernicus Sentinel data (2021) processed by ESA WorldCover consortium" ([Product User Manual, page 19](https://esa-worldcover.s3.eu-central-1.amazonaws.com/v200/2021/docs/WorldCover_PUM_V2.0.pdf#page=19), sections 5.1 and 5.2).

Cite the data as: Zanaga, D., Van De Kerchove, R., Daems, D., De Keersmaecker, W., Brockmann, C., Kirches, G., Wevers, J., Cartus, O., Santoro, M., Fritz, S., Lesiv, M., Herold, M., Tsendbazar, N.E., Xu, P., Ramoino, F., Arino, O., 2022. ESA WorldCover 10 m 2021 v200. doi:10.5281/zenodo.7254221. [doi:10.5281/zenodo.7254221](https://doi.org/10.5281/zenodo.7254221)
