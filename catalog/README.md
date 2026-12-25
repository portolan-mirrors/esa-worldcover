# ESA WorldCover 10 m

[Open in data browser](https://browser.portolan-sdi.org/#/external/data.source.coop/portolan-mirrors/esa-worldcover/catalog.json) · [Source repository](https://github.com/portolan-mirrors/esa-worldcover) · [Report a problem](https://github.com/portolan-mirrors/esa-worldcover/issues) · [Hosting repository](https://source.coop/portolan-mirrors/esa-worldcover)

[ESA WorldCover](https://registry.opendata.aws/esa-worldcover-vito/) is the European Space Agency's global land cover map at 10 m resolution, in 11 classes, made from Copernicus Sentinel-1 and Sentinel-2 data by the WorldCover consortium led by VITO. This catalog is a Portolan mirror of it: one collection per release, each with one STAC item per 3 x 3 degree tile linking a byte-for-byte copy of ESA's cloud-optimized GeoTIFF from `s3://esa-worldcover`, a stac-geoparquet index of the items, a 1 km global overview for maps, the class legend and the citation. The tiles are copied because ESA's bucket sends no CORS headers.

| Collection | Year | Algorithm | Tiles | Docs |
|---|---:|---|---:|---|
| [ESA WorldCover 10 m 2020 (v100)](https://browser.portolan-sdi.org/#/external/data.source.coop/portolan-mirrors/esa-worldcover/worldcover-2020-v100/collection.json) | 2020 | v100 | 2,651 | [README](worldcover-2020-v100/README.md) · [agent guide](worldcover-2020-v100/AGENTS.md) |
| [ESA WorldCover 10 m 2021 (v200)](https://browser.portolan-sdi.org/#/external/data.source.coop/portolan-mirrors/esa-worldcover/worldcover-2021-v200/collection.json) | 2021 | v200 | 2,651 | [README](worldcover-2021-v200/README.md) · [agent guide](worldcover-2021-v200/AGENTS.md) |

The releases use different algorithms, and ESA warns that differences between them are mostly algorithm changes, not land cover change; each collection README quotes the warning. Read the [agent guide](AGENTS.md) before you query.

## Legend

The same 11 classes, codes and colours in every release (0 is nodata):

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

## License

[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), from ESA. Each collection README gives the attribution and the citation ESA asks for.

## Limits of this mirror

- The tiles are copies, checked against the sha256 of ESA's file. A tile ESA replaces is copied again by the weekly sync. ESA's own manuals, VRT and mosaic files stay in ESA's bucket, which sends no CORS headers, and the VRT and mosaic name ESA's tiles.
- Each overview is a 1 km mode resample of each tile's internal 1125 px overview, not of the 10 m pixels, so an overview pixel need not hold the majority class of the 10 m pixels under it. Classes that cover small patches, such as built-up and mangroves, can shrink or disappear in it. Do not compute areas from it.
- Only the Map layer is cataloged. The Sentinel-1 and Sentinel-2 composites in `s3://esa-worldcover-s1` and `s3://esa-worldcover-s2` are out of scope.

## How this mirror is built

Each release's tiles are listed anonymously from `s3://esa-worldcover` (eu-central-1). Each item's `file:checksum` is the sha256 of one full read of the tile: most of the bucket's ETags are multipart (`<md5>-<parts>`), so an ETag is not a digest of the file. The geometry and `proj:transform` come from the tile name and ESA's grid (1/12000 degree pixels, 36000 x 36000 per tile). A collection's `updated` is the time of the last sync that found a change, and `worldcover:source_updated` is the newest LastModified in ESA's listing.

## Maintenance

Built and kept current by the scripts in the [source repository](https://github.com/portolan-mirrors/esa-worldcover): a weekly job lists ESA's bucket and republishes a release only when its tiles or documents changed, or when a new release appears. Contact: [nissim@radiant.earth](mailto:nissim@radiant.earth).
