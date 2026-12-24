# ESA WorldCover 10 m

[Open in data browser](https://browser.portolan-sdi.org/#/external/data.source.coop/portolan-mirrors/esa-worldcover/catalog.json) · [Source repository](https://github.com/portolan-mirrors/esa-worldcover) · [Report a problem](https://github.com/portolan-mirrors/esa-worldcover/issues) · [Hosting repository](https://source.coop/portolan-mirrors/esa-worldcover)

[ESA WorldCover](https://registry.opendata.aws/esa-worldcover-vito/) is the European Space Agency's global land cover map at 10 m resolution, in 11 classes, made from Copernicus Sentinel-1 and Sentinel-2 data by the WorldCover consortium led by VITO. This catalog is a Portolan mirror of it: one collection per release, each with one STAC item per 3 x 3 degree tile linking ESA's cloud-optimized GeoTIFF in place in `s3://esa-worldcover`, a stac-geoparquet index of the items, a 1 km global overview for maps, the class legend and the citation. No tile is copied.

| Collection | Year | Algorithm | Tiles | Docs |
|---|---:|---|---:|---|
| [ESA WorldCover 10 m 2020 (v100)](https://browser.portolan-sdi.org/#/external/data.source.coop/portolan-mirrors/esa-worldcover/worldcover-2020-v100/collection.json) | 2020 | v100 | 2,651 | [README](worldcover-2020-v100/README.md) · [agent guide](worldcover-2020-v100/AGENTS.md) |
| [ESA WorldCover 10 m 2021 (v200)](https://browser.portolan-sdi.org/#/external/data.source.coop/portolan-mirrors/esa-worldcover/worldcover-2021-v200/collection.json) | 2021 | v200 | 2,651 | [README](worldcover-2021-v200/README.md) · [agent guide](worldcover-2021-v200/AGENTS.md) |

The releases use different algorithms, and ESA warns that differences between them are mostly algorithm changes, not land cover change; each collection README quotes the warning. Read the [agent guide](AGENTS.md) before you query.

## License

[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), from ESA. Each collection README gives the attribution and the citation ESA asks for.

## Maintenance

Built and kept current by the scripts in the [source repository](https://github.com/portolan-mirrors/esa-worldcover): a weekly job lists ESA's bucket and republishes a release only when its tiles or documents changed, or when a new release appears. Contact: [nissim@radiant.earth](mailto:nissim@radiant.earth).
