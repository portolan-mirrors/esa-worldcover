# ESA WorldCover 10 m: Portolan mirror

The build tools and the tracked metadata of a [Portolan](https://www.portolan-sdi.org/)
catalog of [ESA WorldCover](https://registry.opendata.aws/esa-worldcover-vito/),
the European Space Agency's global 10 m land cover map in 11 classes, 2020 (v100)
and 2021 (v200).

- Published catalog: <https://data.source.coop/portolan-mirrors/esa-worldcover/catalog.json>
  ([data browser](https://browser.portolan-sdi.org/#/external/data.source.coop/portolan-mirrors/esa-worldcover/catalog.json),
  [Source Cooperative](https://source.coop/portolan-mirrors/esa-worldcover))
- Source: `s3://esa-worldcover` (eu-central-1, public, anonymous reads)
- Tracking issue: [portolan-data#104](https://github.com/portolan-sdi/portolan-data/issues/104)
- Contact: nissim@radiant.earth

## What it publishes

One collection per release (`worldcover-2020-v100`, `worldcover-2021-v200`).
Each has one STAC item per 3 x 3 degree tile, grouped in subcatalogs by ESA's
60 x 60 degree macrotiles. Each item links this mirror's byte-for-byte copy of
ESA's COG, at `<collection>/data/<tile file>` in the bucket, with its size and
sha256; the asset's `alternate` entries name ESA's original (HTTPS and S3).
ESA's bucket answers range requests but sends no CORS headers, so a browser
cannot read the tiles there; data.source.coop does send them. The copies (about
248 GB) are made by `tools/publish_data.py`, which checks each tile against the
size and sha256 in the state and the bucket's ETag against its MD5. Each
collection also has:

- `items.parquet`: the stac-geoparquet index of its items;
- `overview.tif`: a 1/120 degree (about 1 km) global overview COG, built from
  the tiles' own internal overviews with mode resampling, written as 8-bit
  RGBA in ESA's colours (alpha 0 for nodata). It is about 45 MB per release,
  for maps of large areas;
- the class legend (`classification:classes`), a MapLibre style, a thumbnail,
  the citation (`sci:doi`, `sci:citation`, `cite-as`), and ESA's manuals and
  support files (PDFs, QML, tile grid, VRT, mosaicJSON), still linked in place
  in ESA's bucket.

The Sentinel-1 and Sentinel-2 composites (`s3://esa-worldcover-s1`, `-s2`) and
the InputQuality layer are out of scope.

## Build

Prerequisites: Python 3.12, the GDAL command-line tools (`gdalwarp`, used for
thumbnails; `apt install gdal-bin`), and Node.js for the STAC validator. The
validator versions are the ones CI installs.

```bash
uv venv -p 3.12 .venv
uv pip install -p .venv -r requirements.txt 'rashid>=0.5.2,<0.6.0'
npm install --global stac-node-validator@2.0.0
source .venv/bin/activate                 # puts rashid on PATH for the gates
unset AWS_PROFILE                         # ESA's bucket is read anonymously
python tools/sync.py                      # list, hash, overview, thumbnail, build
python tests/run_all.py                   # gates on the full tree
DOCS_BASE=catalog python tests/test_doc_queries.py
python tools/validate_cogs.py             # rio cogeo validate on a tile sample
```

A first run reads every tile once to hash it (about 248 GB from eu-central-1, at
no cost to the reader, about 35 minutes at 16 parallel reads). To rebuild the
tree from the published state instead, with no hashing:
`.venv/bin/python tools/build_catalog.py --from-published`. That replaces
`work/state/` with the published state, which is authoritative.

| Tool | Does |
|---|---|
| `tools/upstream.py` | Lists releases and tiles anonymously, hashes new or changed tiles and docs, keeps the release state |
| `tools/make_overview.py` | Builds a release's global overview COG |
| `tools/make_thumbnail.py` | Renders a release's framed thumbnail over Esri World Light Gray |
| `tools/build_catalog.py` | Writes every STAC object, index, README, agent guide and style |
| `tools/sync.py` | Runs the above for the releases that changed |
| `tools/compare_published.py` | Compares every tracked catalog file with its published copy (sync verify, docs check) |
| `tools/preflight.py` | Refuses a publish of an unbuilt tree, a placeholder root, or a local file that does not match its metadata (publish.py runs it first) |
| `tools/publish_data.py` | Copies every tile the states list that the bucket lacks, or holds unproven, to `<collection>/data/`, checking size, sha256 and MD5 (`--verify` compares only) |
| `tools/publish.py`, `tools/publish_state.py` | Upload the catalog, then the states the index lists |
| `tools/validate_cogs.py` | Runs `rio cogeo validate` on a seeded sample of tiles per release |

## How this mirror stays current

`.github/workflows/sync.yml` runs every Monday with no agent or person in the
loop. ESA has released one map a year, and the AWS registry lists the update
frequency as yearly, so a weekly check catches a new release within a week.

1. It downloads the state the published catalog was built from
   (`sync/<collection>.json` in the bucket: each tile's size, ETag and sha256).
2. It lists the releases in `s3://esa-worldcover` (each `v<NNN>/<YYYY>/map/`
   prefix) and their tiles, anonymously, in a few list calls.
3. A release whose tiles and docs match its state on size and ETag is left
   alone. When no release changed, the run stops there and publishes nothing.
4. A changed or new release has only its new or changed tiles hashed. The job
   checks that the tiles' legend still matches the catalog's classes, then
   rebuilds the release's overview and thumbnail and regenerates the tree.
5. The job gates the tree with the same tests as CI, copies the new or
   changed tiles to the bucket (`tools/publish_data.py`), and publishes the catalog.
   It publishes the state last, so a failed run is retried the next week. A
   second job commits the tracked files that changed, on top of the current
   main. A third job, on every run, checks that the tree rebuilt from the
   published state equals main and runs the documented queries. A fourth
   opens an issue on failure (and closes it after a clean run), and leaves a
   notice when a run published a change. A new release then needs its
   citation and accuracy added to `tools/releases.json`.

Credentials come from the org's OIDC role
(`arn:aws:iam::939788573396:role/source-coop-portolan-mirrors`). The
repository stores no secret. `publish.yml` publishes main after every push
to it, once `tools/publish_data.py --verify` shows every tile copy in place. `docs-check.yml` runs the documented queries weekly and compares the
publication with main.

GitHub disables a scheduled workflow after 60 days without repository
activity. A quiet upstream can let the schedule lapse, so check the Actions
tab when ESA announces a release.

## License

The code in this repository is under the [LICENSE](LICENSE). The data is ESA's,
under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
