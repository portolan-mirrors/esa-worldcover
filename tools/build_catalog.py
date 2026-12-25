"""Generate the whole catalog tree from the release states.

Inputs, all small and all reproducible:

* ``work/state/<collection>.json``: one per release, from tools/upstream.py
  (tile listing, sha256 of each tile and doc, the overview's size and digest).
  ``--from-published`` downloads them from the bucket's ``sync/`` folder first.
* ``tools/releases.json``: citation, accuracy and limitations per release,
  quoted from ESA's manuals.
* ``catalog/<collection>/thumbnail.png`` when tools/make_thumbnail.py has
  rendered it.

Outputs under ``catalog/``: the root catalog, one collection per release, one
subcatalog per ESA 60 x 60 degree macrotile, one item per tile, each
collection's ``items.parquet`` (stac-geoparquet), README.md, AGENTS.md and
style. Item JSON, subcatalogs and parquet are git-ignored: they are generated
here and published, never committed. Running it twice gives identical bytes.

    python tools/build_catalog.py               # from work/state
    python tools/build_catalog.py --from-published
"""
from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import math
import re
import shutil
import tempfile
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
from upstream import BUCKET, HTTPS, TILE_RE, write_json  # noqa: E402

CATALOG = ROOT / "catalog"
STATE = ROOT / "work" / "state"
PUBLIC = "https://data.source.coop/portolan-mirrors/esa-worldcover"
REPO = "https://github.com/portolan-mirrors/esa-worldcover"
HOSTING = "https://source.coop/portolan-mirrors/esa-worldcover"
BROWSER = "https://browser.portolan-sdi.org/#/external/"
AWS_REGISTRY = "https://registry.opendata.aws/esa-worldcover-vito/"
DATA_ACCESS = "https://esa-worldcover.org/en/data-access"
LICENSE_URL = "https://creativecommons.org/licenses/by/4.0/"
CONTACT = "nissim@radiant.earth"
PORTOLAN_SCHEMA = "https://schemas.portolan-sdi.org/portolan/v0.3.0/schema.json"
EXT = {
    "classification": "https://stac-extensions.github.io/classification/v2.0.0/schema.json",
    "file": "https://stac-extensions.github.io/file/v2.1.0/schema.json",
    "proj": "https://stac-extensions.github.io/projection/v2.0.0/schema.json",
    "raster": "https://stac-extensions.github.io/raster/v2.0.0/schema.json",
    "alternate": "https://stac-extensions.github.io/alternate-assets/v1.2.0/schema.json",
    "sci": "https://stac-extensions.github.io/scientific/v1.0.0/schema.json",
    "item_assets": "https://stac-extensions.github.io/item-assets/v1.0.0/schema.json",
    "contacts": "https://stac-extensions.github.io/contacts/v1.0.0/schema.json",
}
COG = "image/tiff; application=geotiff; profile=cloud-optimized"
TILE_PX = 36000
PIXEL = 1 / 12000

# The Map legend. Codes, names and RGB colours are the PUM's Table 3 (they
# match the colour table in every tile and ESA's QML legend); each
# definition is the first sentence of the PUM's definition of the class.
CLASSES = [
    (10, "tree_cover", "Tree cover", "006400",
     "Any geographic area dominated by trees with a cover of 10% or more."),
    (20, "shrubland", "Shrubland", "ffbb22",
     "Any geographic area dominated by natural shrubs having a cover of 10% or more."),
    (30, "grassland", "Grassland", "ffff4c",
     "Any geographic area dominated by natural herbaceous plants with a cover of 10% or more."),
    (40, "cropland", "Cropland", "f096ff",
     "Land covered with annual cropland that is sowed/planted and harvestable at least once "
     "within the 12 months after the sowing/planting date."),
    (50, "built_up", "Built-up", "fa0000",
     "Land covered by buildings, roads and other man-made structures such as railroads."),
    (60, "bare_sparse_vegetation", "Bare / sparse vegetation", "b4b4b4",
     "Lands with exposed soil, sand, or rocks and never has more than 10% vegetated cover "
     "during any time of the year."),
    (70, "snow_and_ice", "Snow and ice", "f0f0f0",
     "Any geographic area covered by snow or glaciers persistently."),
    (80, "permanent_water_bodies", "Permanent water bodies", "0064c8",
     "Any geographic area covered for most of the year (more than 9 months) by water bodies: "
     "lakes, reservoirs, and rivers."),
    (90, "herbaceous_wetland", "Herbaceous wetland", "0096a0",
     "Land dominated by natural herbaceous vegetation (cover of 10% or more) that is "
     "permanently or regularly flooded by fresh, brackish or salt water."),
    (95, "mangroves", "Mangroves", "00cf75",
     "Taxonomically diverse, salt-tolerant tree and other plant species which thrive in "
     "intertidal zones of sheltered tropical shores, \"overwash\" islands, and estuaries."),
    (100, "moss_and_lichen", "Moss and lichen", "fae6a0",
     "Land covered with lichens and/or mosses."),
]
NODATA_CLASS = {"value": 0, "name": "no_data", "title": "No data", "nodata": True,
                "description": "Outside the mapped area. The tiles declare 0 as nodata, and "
                               "their colour table makes it transparent."}


def classification_classes(with_nodata: bool = True) -> list[dict]:
    out = [{"value": v, "name": n, "title": t, "color_hint": c.upper(), "description": d}
           for v, n, t, c, d in CLASSES]
    return out + [dict(NODATA_CLASS)] if with_nodata else out


# ---------------------------------------------------------------- helpers

def coll_id(release: str) -> str:
    version, year = release.split("/")
    return f"worldcover-{year}-{version}"


def hosted(key: str) -> str:
    """The public URL of this mirror's byte-for-byte copy of an ESA tile.

    ESA's bucket sends no CORS headers, so tools/publish_data.py copies each
    tile to <collection>/data/<file name> and the items point there.
    """
    release = "/".join(key.split("/")[:2])
    return f"{PUBLIC}/{coll_id(release)}/data/{key.rsplit('/', 1)[-1]}"


def multihash(sha256_hex: str) -> str:
    return "1220" + sha256_hex


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def browser(rel_json: str) -> str:
    return BROWSER + f"{PUBLIC}/{rel_json}".removeprefix("https://")


def nav_links(rel_json: str) -> list[dict]:
    return [
        {"rel": "alternate", "href": browser(rel_json), "type": "text/html",
         "title": "Open in the data browser"},
        {"rel": "vcs", "href": REPO, "type": "text/html", "title": "Source repository"},
        {"rel": "issues", "href": f"{REPO}/issues", "type": "text/html",
         "title": "Report a problem"},
        {"rel": "about", "href": HOSTING, "type": "text/html",
         "title": "Hosting repository on Source Cooperative"},
    ]


def nav_line(rel_json: str) -> str:
    return (f"[Open in data browser]({browser(rel_json)}) · [Source repository]({REPO}) · "
            f"[Report a problem]({REPO}/issues) · [Hosting repository]({HOSTING})")


def doc_links(readme: str = "README", agents: str = "Agent guide") -> list[dict]:
    return [
        {"rel": "describedby", "href": "./README.md", "type": "text/markdown", "title": readme},
        {"rel": "agents", "href": "./AGENTS.md", "type": "text/markdown", "title": agents},
    ]


def tile_origin(tile: str) -> tuple[int, int]:
    lat = int(tile[1:3]) * (1 if tile[0] == "N" else -1)
    lon = int(tile[4:7]) * (1 if tile[3] == "E" else -1)
    return lon, lat


def macrotile(tile: str) -> str:
    """ESA's 60 x 60 degree macrotile name for a 3 x 3 degree tile.

    The names follow the bulk zips in v200/2021/macrotiles/: latitude bands
    S90 (90S-30S), S30 (30S-30N), N30 (30N-90N), and longitude blocks of 60
    degrees from 180W, each named by its south-west corner.
    """
    lon, lat = tile_origin(tile)
    band = -90 + ((lat + 90) // 60) * 60
    block = -180 + ((lon + 180) // 60) * 60
    ns = f"N{band:02d}" if band >= 0 else f"S{-band:02d}"
    ew = f"E{block:03d}" if block >= 0 else f"W{-block:03d}"
    return ns + ew


def fmt_int(n: int) -> str:
    return f"{n:,}"


def write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text.rstrip() + "\n")


def dump(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")


# ---------------------------------------------------------------- release facts

class Release:
    def __init__(self, state: dict, facts: dict):
        self.key = state["release"]
        self.version, year = self.key.split("/")
        self.year = int(year)
        self.id = coll_id(self.key)
        self.state = state
        self.facts = facts
        self.known = bool(facts)
        self.tiles = {}
        for key, meta in state["tiles"].items():
            m = TILE_RE.match(key.rsplit("/", 1)[-1])
            self.tiles[m.group("tile")] = dict(meta, key=key)
        self.synced = state["synced"]
        self.source_updated = max(t["last_modified"] for t in self.tiles.values())
        self.start = f"{self.year}-01-01T00:00:00Z"
        self.end = f"{self.year}-12-31T23:59:59Z"
        lons = [tile_origin(t)[0] for t in self.tiles]
        lats = [tile_origin(t)[1] for t in self.tiles]
        self.bbox = [min(lons), min(lats), max(lons) + 3, max(lats) + 3]
        self.title = f"ESA WorldCover 10 m {self.year} ({self.version})"
        self.macros = sorted({macrotile(t) for t in self.tiles},
                             key=lambda m: (-int(m[1:3]) * (1 if m[0] == "N" else -1), m))
        self.total_bytes = sum(t["size"] for t in self.tiles.values())

    @property
    def attribution(self) -> str:
        return (f"© ESA WorldCover project {self.year} / Contains modified Copernicus "
                f"Sentinel data ({self.year}) processed by ESA WorldCover consortium")


# ---------------------------------------------------------------- items

def item_for(rel: Release, tile: str, macro: str, blk: str) -> dict:
    meta = rel.tiles[tile]
    lon, lat = tile_origin(tile)
    west, south, east, north = lon, lat, lon + 3, lat + 3
    asset = {
        "href": hosted(meta["key"]),
        "type": COG,
        "roles": ["data"],
        "title": f"Land cover map, tile {tile} (ESA COG, copied byte for byte)",
        "description": (f"ESA's WorldCover {rel.year} {rel.version} map of tile {tile}: one band "
                        "of land cover class codes at 1/12000 degree, 36000 x 36000 pixels. "
                        "This mirror's byte-for-byte copy of ESA's COG, served with CORS; the "
                        "alternates are ESA's original. The class codes are in "
                        "classification:classes; 0 is nodata."),
        "file:size": meta["size"],
        "file:checksum": multihash(meta["sha256"]),
        "alternate:name": "HTTPS (this mirror, CORS)",
        "alternate": {"esa-https": {"href": f"{HTTPS}/{meta['key']}",
                                    "alternate:name": "ESA original, HTTPS (no CORS)"},
                      "s3": {"href": f"s3://{BUCKET}/{meta['key']}",
                             "alternate:name": "ESA original, S3 (anonymous, eu-central-1)"}},
        "data_type": "uint8",
        "nodata": 0,
        "raster:sampling": "area",
        "classification:classes": classification_classes(),
    }
    depth = "../../../../"
    return {
        "type": "Feature",
        "stac_version": "1.1.0",
        "stac_extensions": [PORTOLAN_SCHEMA, EXT["proj"], EXT["file"], EXT["raster"],
                            EXT["classification"], EXT["alternate"]],
        "id": tile,
        "collection": rel.id,
        "bbox": [west, south, east, north],
        "geometry": {"type": "Polygon", "coordinates": [[
            [west, south], [east, south], [east, north], [west, north], [west, south]]]},
        "properties": {
            "title": f"WorldCover {rel.year} {rel.version}, tile {tile}",
            "datetime": None,
            "start_datetime": rel.start,
            "end_datetime": rel.end,
            "proj:code": "EPSG:4326",
            "proj:shape": [TILE_PX, TILE_PX],
            "proj:transform": [PIXEL, 0, west, 0, -PIXEL, north],
            "worldcover:tile": tile,
            "worldcover:macrotile": macro,
            "worldcover:version": rel.version,
            "worldcover:source_updated": meta["last_modified"],
        },
        "links": [
            {"rel": "root", "href": depth + "catalog.json", "type": "application/json",
             "title": "ESA WorldCover"},
            {"rel": "parent", "href": "../catalog.json", "type": "application/json",
             "title": f"Block {blk}"},
            {"rel": "collection", "href": "../../../collection.json", "type": "application/json",
             "title": rel.title},
            {"rel": "license", "href": LICENSE_URL, "type": "text/html",
             "title": "Creative Commons Attribution 4.0 International"},
        ],
        "assets": {"map": asset},
    }


# ---------------------------------------------------------------- collection

def overview_asset(rel: Release) -> dict | None:
    ov = rel.state.get("overview")
    if not ov:
        return None
    w, s, e, n = ov["bbox"]
    h, wd = ov["shape"]
    return {
        "href": "./overview.tif",
        "type": COG,
        "roles": ["overview", "visual"],
        "title": "Global overview, 1/120 degree (about 1 km), built by this mirror",
        "description": (
            "Every tile read at 360 x 360 pixels with mode resampling, from the tile's own "
            "internal overviews, mosaicked into one grid and written as 8-bit RGBA in ESA's "
            "colours (alpha 0 where there is no data). A picture for maps of large areas and "
            "for browsers. Its pixels are colours, "
            "not class codes: use the tiles for analysis. Built by `tools/make_overview.py`."),
        "file:size": ov["size"],
        "file:checksum": multihash(ov["sha256"]),
        "start_datetime": rel.start,
        "end_datetime": rel.end,
        "proj:code": "EPSG:4326",
        "proj:shape": [h, wd],
        "proj:transform": [(e - w) / wd, 0, w, 0, -(n - s) / h, n],
        "data_type": "uint8",
        "raster:sampling": "area",
        "bands": [{"name": n, "description": d} for n, d in (
            ("red", "Red of the class colour"), ("green", "Green of the class colour"),
            ("blue", "Blue of the class colour"),
            ("alpha", "255 where the map has a class, 0 where it has no data"))],
    }


def collection_for(rel: Release, siblings: list[Release], thumb: Path) -> dict:
    f = rel.facts
    desc = (
        f"The [ESA WorldCover]({AWS_REGISTRY}) 10 m global land cover map for {rel.year}, "
        f"made with algorithm {rel.version} from Sentinel-1 and Sentinel-2 data, in 11 classes. "
        f"One item per 3 x 3 degree tile, grouped in ESA's 60 x 60 degree macrotiles. "
        "Each item links this mirror's byte-for-byte copy of ESA's cloud-optimized GeoTIFF "
        f"from the public `s3://{BUCKET}` bucket, served with CORS. `items.parquet` indexes every tile, and "
        "`overview.tif` is a 1 km global overview for maps. Read the "
        "[agent guide](AGENTS.md) before you query.")
    if len(siblings) > 1:
        desc += (" ESA warns that maps made with different algorithm versions are not a "
                 "change product; see the README.")
    assets = {
        "items": {
            "href": "./items.parquet",
            "type": "application/vnd.apache.parquet",
            "roles": ["collection-mirror"],
            "title": "Item index (stac-geoparquet)",
            "description": "Every item of this collection, one row per tile. Query this "
                           "rather than crawling the item JSON.",
        },
    }
    ov = overview_asset(rel)
    if ov:
        assets["overview"] = ov
    assets["style"] = {
        "href": "./styles/default.json",
        "type": "application/vnd.mapbox.style+json",
        "roles": ["style", "default"],
        "title": "Land cover classes in ESA's colours",
        "description": "MapLibre style over the global overview COG (cog:// protocol), "
                       "in the colours of ESA's legend; nodata is transparent.",
    }
    if thumb.exists():
        assets["thumbnail"] = {
            "href": "./thumbnail.png", "type": "image/png", "roles": ["thumbnail"],
            "title": "Thumbnail",
            "description": f"{THUMB_FRAMES.get(rel.year, THUMB_DEFAULT)[3]}: the global "
                           "overview over Esri World Light Gray. Rendered by "
                           "tools/make_thumbnail.py.",
            "file:size": thumb.stat().st_size,
            "file:checksum": multihash(sha256_file(thumb)),
        }
    for doc in f.get("docs", []):
        meta = rel.state.get("docs", {}).get(doc["key"])
        if not meta:
            continue
        assets[doc["id"]] = {
            "href": f"{HTTPS}/{doc['key']}", "type": doc["type"], "roles": doc["roles"],
            "title": doc["title"], "description": doc["description"],
            "file:size": meta["size"],
            "file:checksum": multihash(meta["sha256"]),
        }
    links = [
        {"rel": "root", "href": "../catalog.json", "type": "application/json",
         "title": "ESA WorldCover"},
        {"rel": "parent", "href": "../catalog.json", "type": "application/json",
         "title": "ESA WorldCover"},
        *doc_links("Collection README", "Collection agent guide"),
        {"rel": "license", "href": LICENSE_URL, "type": "text/html",
         "title": "Creative Commons Attribution 4.0 International"},
        {"rel": "via", "href": AWS_REGISTRY, "type": "text/html",
         "title": "ESA WorldCover on the Registry of Open Data on AWS"},
        {"rel": "via", "href": f"{HTTPS}/?list-type=2&prefix={rel.key}/map/",
         "type": "application/xml",
         "title": f"Listing of the {rel.key}/map/ folder in s3://{BUCKET} (S3 ListObjectsV2, "
                  "first 1,000 keys)"},
    ]
    if f.get("doi"):
        links.append({"rel": "cite-as", "href": f"https://doi.org/{f['doi']}",
                      "type": "text/html", "title": f"{rel.title} on Zenodo"})
    for m in rel.macros:
        n = sum(1 for t in rel.tiles if macrotile(t) == m)
        links.append({"rel": "child", "href": f"./{m.lower()}/catalog.json",
                      "type": "application/json", "title": f"Macrotile {m} ({n} tiles)"})
    for s in siblings:
        if s.id != rel.id:
            links.append({"rel": "related", "href": f"../{s.id}/collection.json",
                          "type": "application/json",
                          "title": f"{s.title}, a different algorithm version"})
    links += nav_links(f"{rel.id}/collection.json")
    coll = {
        "type": "Collection",
        "stac_version": "1.1.0",
        "stac_extensions": [PORTOLAN_SCHEMA, EXT["item_assets"], EXT["classification"],
                            EXT["file"], EXT["proj"], EXT["raster"], EXT["sci"],
                            EXT["contacts"]],
        "id": rel.id,
        "title": rel.title,
        "description": desc,
        "keywords": ["land cover", "land use", "WorldCover", "ESA", "Sentinel-1",
                     "Sentinel-2", "Copernicus", "10 m", "global", str(rel.year), rel.version,
                     "AWS Open Data"],
        "license": "CC-BY-4.0",
        "providers": [
            {"name": "European Space Agency (ESA)", "roles": ["licensor"],
             "url": "https://esa-worldcover.org",
             "description": "Funded the WorldCover project, part of ESA's 5th Earth "
                            "Observation Envelope Programme (EOEP-5), and licenses the maps."},
            {"name": "ESA WorldCover consortium, led by VITO", "roles": ["producer", "processor"],
             "url": "https://vito.be",
             "description": "Produced and validated the maps, and manages the "
                            "s3://esa-worldcover bucket on AWS."},
            {"name": "Portolan Mirrors", "roles": ["host"], "url": HOSTING, "email": CONTACT,
             "description": "Maintains this mirror's STAC items, item index, overview and "
                            "documentation, and the byte-for-byte copies of ESA's tiles."},
        ],
        "contacts": [{"name": "Portolan Mirrors", "organization": "Portolan Mirrors",
                      "roles": ["maintainer"], "emails": [{"value": CONTACT}]}],
        "extent": {"spatial": {"bbox": [rel.bbox]},
                   "temporal": {"interval": [[rel.start, rel.end]]}},
        "updated": rel.synced,
        "worldcover:source_updated": rel.source_updated,
        "worldcover:version": rel.version,
        "summaries": {
            "worldcover:version": [rel.version],
            "proj:code": ["EPSG:4326"],
            "classification:classes": classification_classes(),
        },
        "item_assets": {"map": {
            "type": COG, "roles": ["data"], "title": "Land cover map (ESA COG, copied byte for byte)",
            "data_type": "uint8", "nodata": 0,
            "classification:classes": classification_classes()}},
        "links": links,
        "assets": assets,
    }
    if f.get("doi"):
        coll["sci:doi"] = f["doi"]
        coll["sci:citation"] = f["citation"]
    return coll


def style_for(rel: Release) -> dict:
    return {
        "version": 8,
        "name": f"{rel.title}: land cover classes",
        "metadata": {"portolan:description": (
            "Land cover classes from the global overview COG, in the colours of ESA's legend "
            "(the overview's RGBA pixels). Nodata is transparent. Needs "
            "maplibre-cog-protocol for cog:// sources.")},
        "sources": {
            "basemap": {"type": "raster", "tileSize": 256,
                        "attribution": "Esri, HERE, Garmin, (c) OpenStreetMap contributors",
                        "tiles": ["https://services.arcgisonline.com/ArcGIS/rest/services/"
                                  "Canvas/World_Light_Gray_Base/MapServer/tile/{z}/{y}/{x}"]},
            "worldcover": {"type": "raster", "tileSize": 256,
                           "url": f"cog://{PUBLIC}/{rel.id}/overview.tif",
                           "attribution": rel.attribution},
        },
        "layers": [
            {"id": "basemap", "type": "raster", "source": "basemap"},
            {"id": "worldcover", "type": "raster", "source": "worldcover",
             "paint": {"raster-resampling": "nearest"}},
        ],
    }


# Thumbnail frames: (centre lon, centre lat, width in degrees of longitude, place).
# Different places per release, so sibling cards differ.
THUMB_FRAMES = {
    2020: (89.6, 23.2, 6.5, "The Ganges delta and the Sundarbans, Bangladesh and India"),
    2021: (10.6, 45.7, 6.0, "The Po valley and the Alps, Italy"),
}
THUMB_DEFAULT = (10.0, 50.0, 14.0, "Central Europe")


# ---------------------------------------------------------------- docs

# Places the recipes use when the release has their tiles: (tile, lon, lat,
# place). The point's class was read from both releases before it was
# written down (50, built-up), and tests/test_doc_queries.py reruns it.
def quote_line(e: dict) -> str:
    """A quoted ESA statement with its place and a link to its PDF page."""
    link = f"[{e['where']}, page {e['page']}]({HTTPS}/{e['key']}#page={e['page']})"
    place = f"{e['context']}: " if e.get("context") else ""
    return f"{place}\"{e['quote']}\" ({link})"


RELEASE_WARNING = ("the WorldCover v100 for 2020 and v200 for 2021 cannot be compared to identify "
                   "changes in land cover")
# Places the recipes use, per release, when the release has their tiles:
# (tile, lon, lat, place[, class code]). Each release gets its own places, so
# its guide shows something the other's does not. The point classes were read
# from the tiles before they were written down (50, built-up, in both), and
# tests/test_doc_queries.py reruns every recipe.
PLACES = {
    "v200/2021": {
        "point": ("N48E003", 4.35, 50.85, "central Brussels", 50),
        "window": ("N51E003", 4.89, 52.37, "central Amsterdam"),
        "shares": ("N51E003", "the Netherlands and Belgium"),
        "bbox": ("N51E003", (3.3, 50.7, 7.3, 53.6), "the Netherlands"),
    },
    "v100/2020": {
        "point": ("S03E036", 36.82, -1.29, "central Nairobi", 50),
        "window": ("S03E036", 36.82, -1.29, "central Nairobi"),
        "shares": ("S03E036", "Nairobi and the Kenyan highlands"),
        "bbox": ("S03E036", (36.0, -2.0, 38.0, 0.5), "central Kenya"),
    },
}
DEFAULT_PLACES = PLACES["v200/2021"]
# The root guide's point, looked up in every release at once.
SHARED_POINT = ("S36W060", -58.38, -34.60, "Buenos Aires")


def examples(rel: Release) -> dict:
    """The tiles and places the docs' recipes use, falling back to a tile the
    release has (the middle one in name order) when a preferred tile is
    missing, so a release without them still builds."""
    fallback = sorted(rel.tiles)[len(rel.tiles) // 2]
    flon, flat = tile_origin(fallback)
    centre = (flon + 1.5, flat + 1.5)
    places = PLACES.get(rel.key, DEFAULT_PLACES)
    POINT, WINDOW, SHARES, BBOX = (places[k] for k in ("point", "window", "shares", "bbox"))
    ex = {}
    if POINT[0] in rel.tiles:
        ex["point"] = {"lon": POINT[1], "lat": POINT[2], "place": POINT[3], "code": POINT[4]}
    else:
        ex["point"] = {"lon": centre[0], "lat": centre[1],
                       "place": f"the centre of tile {fallback}", "code": None}
    tile, lon, lat, place = WINDOW if WINDOW[0] in rel.tiles else \
        (fallback, *centre, f"the centre of tile {fallback}")
    ex["window"] = {"tile": tile, "key": rel.tiles[tile]["key"], "place": place,
                    "bounds": (round(lon - 0.01, 2), round(lat - 0.01, 2),
                               round(lon + 0.01, 2), round(lat + 0.01, 2)), "lat": lat}
    tile, place = SHARES if SHARES[0] in rel.tiles else (fallback, f"tile {fallback}")
    ex["shares"] = {"tile": tile, "key": rel.tiles[tile]["key"], "place": place}
    box, place = (BBOX[1], BBOX[2]) if BBOX[0] in rel.tiles else \
        ((flon + 0.5, flat + 0.5, flon + 2.5, flat + 2.5), f"inside tile {fallback}")
    ex["bbox"] = {"box": box, "place": place}
    return ex


def shared_point(rels: list[Release]) -> tuple[float, float, str]:
    """A point whose tile every release has, for the cross-release query:
    Buenos Aires when every release covers it, else the centre of the first
    tile all releases share."""
    common = set.intersection(*(set(r.tiles) for r in rels))
    if SHARED_POINT[0] in common:
        return SHARED_POINT[1:]
    if not common:
        raise SystemExit("the releases share no tile; the root guide needs a shared point")
    tile = sorted(common)[0]
    lon, lat = tile_origin(tile)
    return lon + 1.5, lat + 1.5, f"the centre of tile {tile}"

def legend_table(definitions: bool = True) -> str:
    """The legend. With definitions (the root README, once), ESA's cited
    definition of each class; without, codes, names and colours only."""
    if definitions:
        rows = ["| Code | Class | Colour | Definition ([PUM v2.0, Table 3, page 15]"
                f"({HTTPS}/v200/2021/docs/WorldCover_PUM_V2.0.pdf#page=15)) |",
                "|---:|---|---|---|"]
        rows += [f"| {v} | {t} | `#{c}` | {d} |" for v, _, t, c, d in CLASSES]
        rows.append("| 0 | No data | transparent | Outside the mapped area (tile nodata "
                    "value). |")
    else:
        rows = ["| Code | Class | Colour |", "|---:|---|---|"]
        rows += [f"| {v} | {t} | `#{c}` |" for v, _, t, c, d in CLASSES]
        rows.append("| 0 | No data | transparent |")
    return "\n".join(rows)


def items_url(rel: Release) -> str:
    return f"{PUBLIC}/{rel.id}/items.parquet"


def collection_readme(rel: Release, siblings: list[Release]) -> str:
    f = rel.facts
    n = len(rel.tiles)
    other = [s for s in siblings if s.id != rel.id]
    pum = next((d for d in f.get("docs", []) if d["id"] == "pum"), None)
    pt = examples(rel)["point"]
    pum_link = f"[Product User Manual]({HTTPS}/{pum['key']})" if pum else \
        f"manuals on [ESA's data access page]({DATA_ACCESS})"

    def pum_page(page) -> str:
        if not (pum and page):
            return pum_link
        return f"[Product User Manual, page {page}]({HTTPS}/{pum['key']}#page={page})"

    doc_ids = [d["id"] for d in f.get("docs", []) if d["key"] in rel.state.get("docs", {})]
    lines = [
        f"# {rel.title}",
        "",
        nav_line(f"{rel.id}/collection.json"),
        "",
        f"ESA WorldCover is a global land cover map at 10 m resolution, in 11 classes, made "
        f"from Copernicus Sentinel-1 radar and Sentinel-2 optical data. This collection is the "
        f"map for {rel.year} (1 January to 31 December), made with algorithm {rel.version}"
        + (f" and released {f['released']}" if f.get("released") else "")
        + ". It was produced by the ESA WorldCover consortium, led by "
        "[VITO](https://vito.be), for the European Space Agency. ESA publishes it as "
        f"{fmt_int(n)} cloud-optimized GeoTIFF tiles of 3 x 3 degrees in the public "
        f"`s3://{BUCKET}` bucket on AWS ({rel.total_bytes / 1e9:.1f} GB). Each tile holds "
        "one band of class codes, covering the land observed by Sentinel-2, except Antarctica.",
        "",
        "This mirror catalogs every tile as a STAC item and holds a byte-for-byte copy of it, "
        "because ESA's bucket sends no CORS headers and so a browser cannot read it there. "
        "It adds an item index, a 1 km global overview for maps, and this "
        "documentation. Read the [agent guide](AGENTS.md) before you query.",
        "",
    ]
    if other:
        lines += [
            "**Do not difference this map against "
            + ", ".join(f"[{s.title}](../{s.id}/README.md)" for s in other)
            + " to find change.** ESA: \"most changes between both maps are due to changes in "
            f"the used algorithms\" ([PUM v2.0, section 2.2, page 10]({HTTPS}/v200/2021/docs/"
            "WorldCover_PUM_V2.0.pdf#page=10)).",
            "",
        ]
    lines += [
        "## What is here",
        "",
        "| Asset | What it is |",
        "|---|---|",
        "| `map` on each item | This mirror's copy of ESA's COG for one tile, served with CORS, "
        "with its size and sha256; `alternate` names ESA's original |",
        "| [`items.parquet`](" + items_url(rel) + ") | stac-geoparquet index, one row per "
        "tile |",
        f"| [`overview.tif`]({PUBLIC}/{rel.id}/overview.tif) | Global overview COG at 1/120 "
        "degree (about 1 km), RGBA in ESA's colours, built by this mirror |",
        "| `styles/default.json` | MapLibre style of the overview, in ESA's colours |",
    ] + ([f"| {', '.join(f'`{i}`' for i in doc_ids)} | ESA's manuals and support files, "
          "linked in place |"] if doc_ids else []) + [
        "",
        f"The items sit in {len(rel.macros)} subcatalogs, one per ESA macrotile of 60 x 60 "
        "degrees (the grouping of ESA's bulk downloads), each split into blocks of 12 x 12 "
        "degrees so that no folder lists more than 16 tiles. The macrotile of a tile is "
        "`worldcover:macrotile` in the index.",
        "",
        "## Legend",
        "",
        legend_table(definitions=False),
        "",
        "ESA's definition of each class is in the [catalog README](../README.md#legend); the "
        "codes and colours are the same in every release. The colours are the colour table "
        "in each tile, and `classification:classes` carries the same codes.",
        "",
        "## Quickstart",
        "",
        "Find the tile that covers a point, then read the class there. This Python reads one "
        "pixel of a tile with rasterio:",
        "",
        "```python",
        "import duckdb, rasterio",
        "con = duckdb.connect()",
        "con.sql(\"INSTALL spatial; LOAD spatial;\")",
        "href = con.execute(\"\"\"",
        "    SELECT assets.map.href",
        f"    FROM read_parquet('{items_url(rel)}')",
        f"    WHERE ST_Intersects(geometry, ST_Point({pt['lon']}, {pt['lat']}))  -- {pt['place']}",
        "\"\"\").fetchone()[0]",
        "# Unsigned, so a stale AWS profile or keys in the environment cannot break the read.",
        "with rasterio.Env(aws_unsigned=True, AWS_NO_SIGN_REQUEST='YES'), rasterio.open(href) as src:",
        f"    code = next(src.sample([({pt['lon']}, {pt['lat']})]))[0]",
        "print(href.rsplit('/', 1)[-1], code)",
        "```",
        "",
        "The result is a class code from the legend"
        + (f"; {pt['code']} ({next(c[2] for c in CLASSES if c[0] == pt['code']).lower()}) in "
           f"{pt['place']}." if pt["code"] else "."),
        "",
        "## Accuracy",
        "",
        f"Global overall accuracy {f['accuracy']}, from ESA's independent validation. "
        f"The {pum_page(f.get('accuracy_page'))}: \"{f['accuracy_quote']}\"" if f.get("accuracy") else
        "ESA has not published an accuracy for this release in a form this mirror reads. See "
        f"[ESA's data access page]({DATA_ACCESS}).",
        "",
    ]
    cont = f.get("continental_accuracy")
    if cont:
        lines += [f"Overall accuracy (%) by continent, from ESA's {cont['source']}:", "",
                  "| Region | Overall accuracy (%) |", "|---|---:|"]
        lines += [f"| {r} | {a} |" for r, a in cont["rows"]]
        lines += [""]
    if f.get("biases"):
        lines += ["Where ESA's validation found the errors (quoted):", ""]
        lines += [f"- {quote_line(b)}" for b in f["biases"]]
        lines += [""]
    if f.get("accuracy"):
        lines += [
            "Overall accuracy covers all classes together, and one class can be far less "
            "accurate: in Europe, the 2021 v200 map's shrubland has a user's accuracy of "
            f"36.4 ± 8.0% ([PVR v2.0, Table A2.2, page 27]"
            f"({HTTPS}/v200/2021/docs/WorldCover_PVR_V2.0.pdf#page=27)). "
            "For one class in one region, use the confusion matrices per continent in the "
            "release's validation report. A latitude-weighted pixel count gives the mapped area "
            "of a class, not an area corrected for classification errors.", ""]
    lines += ["## Uses", ""]
    lines += ["Suited to:", ""]
    if f.get("uses"):
        lines += [f"- what ESA's validation shows this map capturing: {quote_line(u)};"
                  for u in f["uses"]]
    lines += [
        "- the mapped area of a class in a region, with pixel counts weighted by latitude (see "
        "the [catalog guide](../AGENTS.md#crs-and-what-it-costs-you))"
        + (", read against the accuracy above;" if f.get("accuracy") else ";"),
        "- a land cover basemap for one year, at 10 m from the tiles or 1 km from the overview.",
        "",
        "Not suited to:",
        "",
        f"- change detection between releases: ESA, \"{RELEASE_WARNING}\" "
        f"([PVR v2.0, section 5, page 23]({HTTPS}/v200/2021/docs/WorldCover_PVR_V2.0.pdf#page=23));",
        "- areas from unweighted pixel counts, or from the overview"
        + (";" if pum and f.get("pum_wms_page") else "."),
    ]
    if pum and f.get("pum_wms_page"):
        page = f["pum_wms_page"]
        lines += [
            "- analysis of ESA's web map service images: ESA says they \"are not suitable for "
            "analysis as the data are represented only as RGB images\" ([Product User Manual, "
            f"section 5.3.1, page {page}]({HTTPS}/{pum['key']}#page={page}))."]
    lines += [
        "",
        "## Known limitations",
        "",
    ]
    if f.get("limitations"):
        lines += [f"ESA lists these in the {pum_link}, section 4 (quoted):", ""]
        # Every limitation is listed; one without a page is listed unlinked.
        pages = f.get("limitations_pages") or []
        for n, x in enumerate(f["limitations"]):
            pg = pages[n] if n < len(pages) else None
            lines.append(f"- {x}" + (f" ({pum_page(pg)})" if pg else ""))
    else:
        lines += [f"See ESA's {pum_link}." if not pum else f"See the {pum_link}."]
    lines += [
        "",
        "Limits of this release in this mirror: only the Map layer is cataloged. "
        + (f.get("inputquality", "") + " " if f.get("inputquality") else "")
        + "The [catalog README](../README.md#limits-of-this-mirror) lists the limits every "
        "release shares (what the overview is not for).",
        "",
        "## Provenance",
        "",
        f"Source: `s3://{BUCKET}/{rel.key}/map/` (eu-central-1), listed anonymously, last "
        f"changed upstream {rel.source_updated[:10]}. How the items, checksums and the overview "
        "are made, and how they stay current: [catalog README](../README.md#how-this-mirror-is-built).",
        "",
        "## License and citation",
        "",
        "[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). ESA: \"The WorldCover "
        "product is provided free of charge, without restriction of use.\" For a published "
        f"map, ESA asks for this attribution: \"{rel.attribution}\""
        + (f" ({pum_page(f['license_page'])}, sections 5.1 and 5.2)." if f.get("license_page")
           else "."),
        "",
    ]
    if f.get("citation"):
        lines += [f"Cite the data as: {f['citation']} "
                  f"[doi:{f['doi']}](https://doi.org/{f['doi']})", ""]
    return "\n".join(lines)


def collection_agents(rel: Release, siblings: list[Release]) -> str:
    """The release's own guide. What every release shares (tile ids, assets,
    CRS, quirks) is in the root guide, once."""
    url = items_url(rel)
    f = rel.facts
    other = [s for s in siblings if s.id != rel.id]
    ex = examples(rel)
    km_ew = 0.02 * 111.32 * math.cos(math.radians(ex["window"]["lat"]))
    size = sum(t["size"] for t in rel.tiles.values())
    docs = [d for d in f.get("docs", []) if d["key"] in rel.state.get("docs", {})]
    vrt = next((d for d in docs if d["id"] == "vrt"), None)
    # The VRT recipe reads across the edge of these two tiles: only when both exist.
    if not {"S03E036", "N00E036"} <= set(rel.tiles):
        vrt = None
    lines = [
        f"# Agent guide: {rel.title}",
        "",
        "Read the [catalog guide](../AGENTS.md) first: it covers the tile ids, the assets, the "
        "CRS and the quirks every release shares. This guide covers what is particular to "
        f"the {rel.year} map. ESA's statements are quoted with their source.",
        "",
        "## This release",
        "",
        f"- {len(rel.tiles):,} tiles, {size / 1e9:.1f} GB, under `s3://{BUCKET}/{rel.key}/map/`. "
        f"The map year is {rel.year}; the algorithm is {rel.version}"
        + (f", released {f['released']}." if f.get("released") else "."),
        "- Join key: the item `id`, ESA's tile name"
        + (", which names the same 3 x 3 degrees in " + ", ".join(f"`{s.id}`" for s in other)
           if other else "") + ". The CRS is EPSG:4326 at 1/12000 degree.",
    ]
    if f.get("inputquality"):
        lines.append(f"- {f['inputquality']}")
    if docs:
        lines.append("- ESA's files for this release, as collection assets: "
                     + "; ".join(f"`{d['id']}` ({d['title']})" for d in docs) + ".")
    cont = f.get("continental_accuracy")
    if cont:
        rows = [(r, float(a.split()[0])) for r, a in cont["rows"] if r != "Global"]
        low, high = min(v for _, v in rows), max(v for _, v in rows)
        # Every region tied at an extreme is named.
        lo = (" and ".join(r for r, v in rows if v == low), low)
        hi = (" and ".join(r for r, v in rows if v == high), high)
        lines += [
            "",
            "## Accuracy at a glance",
            "",
            f"Global overall accuracy {f['accuracy']}; by continent from {lo[1]}% ({lo[0]}) "
            f"to {hi[1]}% ({hi[0]}) ({cont['source']}). The [README](README.md#accuracy) "
            "has the table and ESA's notes on where the errors are; filter results in the "
            "weaker regions with care.",
        ]
    lines += ["", "## Recipes", ""]
    lines += [
        f"Tiles that intersect a bounding box (here {ex['bbox']['place']}), with their URLs:",
        "",
        "```sql",
        "INSTALL spatial; LOAD spatial;",
        "SELECT id, assets.map.href AS href",
        f"FROM read_parquet('{url}')",
        "WHERE ST_Intersects(geometry, ST_MakeEnvelope({}, {}, {}, {}))".format(
            *ex["bbox"]["box"]),
        "ORDER BY id;",
        "```",
        "",
        f"Class shares of tile {ex['shares']['tile']} ({ex['shares']['place']}) from its "
        "coarsest internal overview (562 x 562 pixels), without reading the full-resolution "
        "pixels. Shares of pixels, not of area:",
        "",
        "```python",
        "import numpy as np, rasterio",
        "from rasterio.enums import Resampling",
        f"href = '{hosted(ex['shares']['key'])}'",
        "with rasterio.Env(aws_unsigned=True, AWS_NO_SIGN_REQUEST='YES'), rasterio.open(href) as src:",
        "    a = src.read(1, out_shape=(562, 562), resampling=Resampling.nearest)",
        "codes, counts = np.unique(a[a > 0], return_counts=True)",
        "print({int(c): round(100 * n / counts.sum(), 1) for c, n in zip(codes, counts)})",
        "```",
        "",
        f"A window at full resolution ({ex['window']['place']}, 0.02 x 0.02 degrees, about "
        f"{km_ew:.1f} km east to west and 2.2 km north to south, so 240 x 240 pixels):",
        "",
        "```python",
        "import rasterio",
        "from rasterio.windows import from_bounds",
        f"href = '{hosted(ex['window']['key'])}'",
        "with rasterio.Env(aws_unsigned=True, AWS_NO_SIGN_REQUEST='YES'), rasterio.open(href) as src:",
        f"    w = from_bounds({', '.join(str(v) for v in ex['window']['bounds'])}, src.transform)",
        "    print(src.read(1, window=w).shape)",
        "```",
    ]
    if vrt:
        lines += [
            "",
            f"ESA's GDAL virtual mosaic (`{vrt['id']}`) reads across tile edges as one raster. "
            "It names ESA's own tiles as `/vsis3/` paths, not this mirror's copies, so GDAL "
            "needs anonymous S3 access in ESA's bucket's region, and a browser cannot use it. This window straddles the equator, the edge between tiles "
            "S03E036 and N00E036, north of Nairobi:",
            "",
            "```python",
            "import numpy as np, rasterio",
            "from rasterio.windows import from_bounds",
            "with rasterio.Env(aws_unsigned=True, AWS_NO_SIGN_REQUEST='YES', AWS_REGION='eu-central-1'):",
            f"    with rasterio.open('{HTTPS}/{vrt['key']}') as src:",
            "        a = src.read(1, window=from_bounds(36.8, -0.02, 36.84, 0.02, src.transform))",
            "print(a.shape, np.unique(a).tolist())",
            "```",
        ]
    lines += ["", "## Related collections", ""]
    if other:
        lines += [f"- [`{s.id}`](../{s.id}/AGENTS.md): {s.title}, the same tile grid and "
                  "legend, a different algorithm." for s in other]
    lines += [
        "",
        "## Provenance",
        "",
        f"The state this build used (the {rel.key} listing and a sha256 of every tile) is "
        f"published at `{PUBLIC}/sync/{rel.id}.json`.",
    ]
    return "\n".join(lines)


def corner_name(lon: int, lat: int) -> str:
    """ESA-style name of a south-west corner: N30E000, S90W180."""
    ns = f"N{lat:02d}" if lat >= 0 else f"S{-lat:02d}"
    ew = f"E{lon:03d}" if lon >= 0 else f"W{-lon:03d}"
    return ns + ew


def block(tile: str) -> str:
    """The 12 x 12 degree block of a tile inside its macrotile.

    Each macrotile is split into blocks of 4 x 4 tiles, so no catalog lists 20
    or more items (PORTO-CORE-078). Named by the south-west corner, like
    ESA's tiles and macrotiles.
    """
    lon, lat = tile_origin(tile)
    return corner_name(-180 + ((lon + 180) // 12) * 12, -90 + ((lat + 90) // 12) * 12)


def span(name: str, size: int) -> str:
    lon, lat = tile_origin(name)
    return f"longitude {lon} to {lon + size}, latitude {lat} to {lat + size}"


def group_docs(rel: Release, path: list[str], tiles: list[str]) -> tuple[str, str]:
    """README and AGENTS.md of a macrotile (path [macro]) or block ([macro, block])."""
    macro = path[0]
    rel_json = "/".join([rel.id, *(p.lower() for p in path), "catalog.json"])
    up = "../" * len(path)
    if len(path) == 1:
        title = f"{rel.title}, macrotile {macro}"
        what = (f"The {fmt_int(len(tiles))} tiles of the {rel.year} map in ESA's 60 x 60 degree "
                f"macrotile {macro} ({span(macro, 60)}), in blocks of 12 x 12 degrees.")
        where = f"\"worldcover:macrotile\" = '{macro}'"
    else:
        b = path[1]
        lon, lat = tile_origin(b)
        title = f"{rel.title}, block {b}"
        what = (f"The {fmt_int(len(tiles))} tiles of the {rel.year} map in the 12 x 12 degree "
                f"block {b} ({span(b, 12)}) of ESA's macrotile {macro}.")
        where = (f"bbox.xmin >= {lon} AND bbox.xmax <= {lon + 12} "
                 f"AND bbox.ymin >= {lat} AND bbox.ymax <= {lat + 12}")
    readme = "\n".join([
        f"# {title}",
        "",
        nav_line(rel_json),
        "",
        f"{what} This subcatalog only groups items. See the "
        f"[collection README]({up}README.md) for the data, the legend and the license, and "
        "this folder's [agent guide](AGENTS.md) before you query.",
    ])
    agents = "\n".join([
        f"# Agent guide: {title}",
        "",
        "Do not crawl this folder to query tiles. Read the collection's "
        f"[agent guide]({up}AGENTS.md), and filter the index:",
        "",
        "```sql",
        "SELECT id, assets.map.href AS href",
        f"FROM read_parquet('{items_url(rel)}')",
        f"WHERE {where}",
        "ORDER BY id;",
        "```",
    ])
    return readme, agents


def group_catalog(rel: Release, path: list[str], tiles: list[str],
                  children: list[tuple[str, int]] | None = None) -> dict:
    """A macrotile catalog (children: its blocks) or a block catalog (its items)."""
    up = "../" * len(path)
    name = path[-1]
    size = 60 if len(path) == 1 else 12
    kind = "macrotile" if len(path) == 1 else "block"
    if children is not None:
        members = [{"rel": "child", "href": f"./{c.lower()}/catalog.json",
                    "type": "application/json", "title": f"Block {c} ({n} tiles)"}
                   for c, n in children]
    else:
        members = [{"rel": "item", "href": f"./{t}/{t}.json", "type": "application/geo+json",
                    "title": t} for t in tiles]
    parent = ("../collection.json", rel.title) if len(path) == 1 else \
        ("../catalog.json", f"{rel.title}, macrotile {path[0]}")
    return {
        "type": "Catalog",
        "stac_version": "1.1.0",
        "stac_extensions": [PORTOLAN_SCHEMA],
        "id": "-".join([rel.id, *(p.lower() for p in path)]),
        "title": f"{rel.title}, {kind} {name}",
        "description": (f"The {len(tiles)} tiles of the {rel.year} map in the {size} x {size} "
                        f"degree {kind} {name} ({span(name, size)}). Read the "
                        "[agent guide](AGENTS.md) before you query."),
        "updated": rel.synced,
        "links": [
            {"rel": "root", "href": up + "../catalog.json", "type": "application/json",
             "title": "ESA WorldCover"},
            {"rel": "parent", "href": parent[0], "type": "application/json",
             "title": parent[1]},
            *doc_links(),
            *members,
            *nav_links("/".join([rel.id, *(p.lower() for p in path), "catalog.json"])),
        ],
    }


def root_readme(rels: list[Release]) -> str:
    rows = ["| Collection | Year | Algorithm | Tiles | Docs |", "|---|---:|---|---:|---|"]
    for r in rels:
        rows.append(f"| [{r.title}]({browser(r.id + '/collection.json')}) | {r.year} | "
                    f"{r.version} | {fmt_int(len(r.tiles))} | [README]({r.id}/README.md) · "
                    f"[agent guide]({r.id}/AGENTS.md) |")
    return "\n".join([
        "# ESA WorldCover 10 m",
        "",
        nav_line("catalog.json"),
        "",
        "[ESA WorldCover](" + AWS_REGISTRY + ") is the European Space Agency's global land "
        "cover map at 10 m resolution, in 11 classes, made from Copernicus Sentinel-1 and "
        "Sentinel-2 data by the WorldCover consortium led by VITO. This catalog is a Portolan "
        "mirror of it: one collection per release, each with one STAC item per 3 x 3 degree "
        f"tile linking a byte-for-byte copy of ESA's cloud-optimized GeoTIFF from `s3://{BUCKET}`, a "
        "stac-geoparquet index of the items, a 1 km global overview for maps, the class legend "
        "and the citation. The tiles are copied because ESA's bucket sends no CORS headers.",
        "",
        *rows,
        "",
        "The releases use different algorithms, and ESA warns that differences between them "
        "are mostly algorithm changes, not land cover change; each collection README quotes "
        "the warning. Read the [agent guide](AGENTS.md) before you query.",
        "",
        "## Legend",
        "",
        "The same 11 classes, codes and colours in every release (0 is nodata):",
        "",
        legend_table(),
        "",
        "## License",
        "",
        "[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), from ESA. Each collection "
        "README gives the attribution and the citation ESA asks for.",
        "",
        "## Limits of this mirror",
        "",
        "- The tiles are copies, checked against the sha256 of ESA's file. A tile ESA replaces "
        "is copied again by the weekly sync. ESA's own manuals, VRT and mosaic files stay in "
        "ESA's bucket, which sends no CORS headers, and the VRT and mosaic name ESA's tiles.",
        "- Each overview is a 1 km mode resample of each tile's internal 1125 px overview, "
        "not of the 10 m pixels, so an overview pixel need not hold the majority class of "
        "the 10 m pixels under it. Classes that cover small patches, such as built-up and "
        "mangroves, can shrink or disappear in it. Do not compute areas from it.",
        "- Only the Map layer is cataloged. The Sentinel-1 and Sentinel-2 composites in "
        "`s3://esa-worldcover-s1` and `s3://esa-worldcover-s2` are out of scope.",
        "",
        "## How this mirror is built",
        "",
        "Each release's tiles are listed anonymously from `s3://" + BUCKET + "` "
        "(eu-central-1). Each item's `file:checksum` is the sha256 of one full read of the "
        "tile: most of the bucket's ETags are multipart (`<md5>-<parts>`), so an ETag is not "
        "a digest of the file. The geometry and `proj:transform` come from the tile name and "
        "ESA's grid (1/12000 degree pixels, 36000 x 36000 per tile). A collection's "
        "`updated` is the time of the last sync that found a change, and "
        "`worldcover:source_updated` is the newest LastModified in ESA's listing.",
        "",
        "## Maintenance",
        "",
        "Built and kept current by the scripts in the [source repository](" + REPO + "): a "
        "weekly job lists ESA's bucket and republishes a release only when its tiles or "
        "documents changed, or when a new release appears. Contact: "
        f"[{CONTACT}](mailto:{CONTACT}).",
    ])


def root_agents(rels: list[Release]) -> str:
    ids = [r.id for r in rels]
    urls = ",\n    ".join(f"'{items_url(r)}'" for r in rels)
    plon, plat, place = shared_point(rels)
    return "\n".join([
        "# Agent guide: ESA WorldCover 10 m",
        "",
        "ESA's statements are quoted with their source. The rest describes the tiles as this "
        "mirror read them, and how this mirror catalogs them.",
        f"The root is <{PUBLIC}/catalog.json>.",
        "",
        "## What this catalog holds",
        "",
        "One collection per WorldCover release, with the id `worldcover-<year>-<version>`: "
        + ", ".join(f"`{i}`" for i in ids) + ". Each collection has:",
        "",
        "- one item per 3 x 3 degree tile, whose `map` asset links this mirror's "
        f"byte-for-byte copy of ESA's COG (from `s3://{BUCKET}`, eu-central-1), with its "
        "size and sha256;",
        "- `items.parquet`, the stac-geoparquet index of those items;",
        "- `overview.tif`, a 1/120 degree global overview built by this mirror.",
        "",
        "The items sit in subcatalogs: ESA's 60 x 60 degree macrotiles, each split into "
        "12 x 12 degree blocks. They only group items: query `items.parquet` instead of "
        "crawling them.",
        "",
        "## How to read it",
        "",
        "List the releases from the root:",
        "",
        "```python",
        "import json, urllib.request",
        f"root = json.load(urllib.request.urlopen(\"{PUBLIC}/catalog.json\"))",
        "print([l[\"href\"] for l in root[\"links\"] if l[\"rel\"] == \"child\"])",
        "```",
        "",
        "Find the tile of a point in every release, with DuckDB. HTTPS has no directory "
        "listing, so name each release's index:",
        "",
        "```sql",
        "INSTALL spatial; LOAD spatial;",
        "SELECT collection, id, assets.map.href AS href",
        f"FROM read_parquet([\n    {urls}\n])",
        f"WHERE ST_Intersects(geometry, ST_Point({plon}, {plat}))  -- {place}",
        "ORDER BY collection;",
        "```",
        "",
        "Tiles per macrotile and the gigabytes they hold, in every release:",
        "",
        "```sql",
        "SELECT collection, \"worldcover:macrotile\" AS macrotile, count(*) AS tiles,",
        "       round(sum(assets.map.\"file:size\") / 1e9, 1) AS gb",
        f"FROM read_parquet([\n    {urls}\n])",
        "GROUP BY 1, 2 ORDER BY 1, 2;",
        "```",
        "",
        "Each collection's README has a quickstart that reads a pixel, and its agent guide "
        "the recipes for windows, overviews and bounding boxes: "
        + ", ".join(f"[{r.id}]({r.id}/AGENTS.md)" for r in rels) + ".",
        "",
        "## Shape of the data, in every release",
        "",
        "- One item per 3 x 3 degree tile. The item id is ESA's tile name, such as `N00E009`: "
        "the latitude and longitude of the tile's south-west corner.",
        "- The tile file is `assets.map.href`, this mirror's copy of ESA's COG over HTTPS, "
        "with CORS. `assets.map.alternate.esa-https.href` and `assets.map.alternate.s3.href` "
        "are ESA's original (no CORS; for `s3://`, anonymous reads: use "
        "`--no-sign-request` or `AWS_NO_SIGN_REQUEST=YES`).",
        "- One band, uint8 class codes (see a collection README's legend or "
        "`classification:classes`). 0 is nodata.",
        "- A tile is 36000 x 36000 pixels (1.3 GB as uint8). Read a window or an overview "
        "level: the tiles carry six internal overview levels, down to 562 x 562 pixels, and "
        "GDAL picks the matching level on a decimated read.",
        "- `datetime` is null; `start_datetime` and `end_datetime` span the map year.",
        "",
        "## CRS and what it costs you",
        "",
        "EPSG:4326, pixels of 1/12000 degree. A pixel is about 9.3 m north to south "
        "everywhere, but its east-west size shrinks with the cosine of latitude (about 4.6 m "
        "at 60 degrees). A pixel count is not an area: weight each row by its cosine, or "
        "reproject to an equal-area CRS first.",
        "",
        "## Join keys",
        "",
        "The item `id` (also `worldcover:tile`) is ESA's tile name, such as `N00E009`. The "
        "same name covers the same 3 x 3 degrees in every release, so it joins releases tile "
        "to tile. Pixel grids are identical too (1/12000 degree, 36000 x 36000 per tile). The "
        "class codes (10 to 100, 0 is nodata) are the same in every release.",
        "",
        "## Quirks that produce silently wrong answers",
        "",
        "- The releases use different algorithms. ESA: \"most changes between both maps are "
        f"due to changes in the used algorithms\" ([PUM v2.0, section 2.2, page 10]({HTTPS}/v200/2021/docs/WorldCover_PUM_V2.0.pdf#page=10)). A pixel "
        "difference between releases is not a change map.",
        "- Open ocean is nodata (0). Coastal sea pixels inside a tile can be class 80, "
        "permanent water bodies.",
        "- The overview is a mode resample at about 1 km. Do not measure areas from it.",
        "",
        "## Structure",
        "",
        "Structural links are relative. The root carries an absolute `self` link. Each "
        "collection's `related` links point at the other releases. Rows of `items.parquet` "
        "carry absolute links, since a row has no folder to resolve a relative one against.",
    ])


def root_catalog(rels: list[Release]) -> dict:
    return {
        "type": "Catalog",
        "stac_version": "1.1.0",
        "stac_extensions": [PORTOLAN_SCHEMA],
        "id": "esa-worldcover",
        "title": "ESA WorldCover 10 m",
        "description": (
            "A Portolan mirror of [ESA WorldCover](" + AWS_REGISTRY + "), the European Space "
            "Agency's global 10 m land cover map from Sentinel-1 and Sentinel-2, in 11 classes. "
            "One collection per release; each catalogs this mirror's byte-for-byte copies of "
            "ESA's cloud-optimized GeoTIFF tiles, which browsers can read, with an item index "
            "and a 1 km global overview. Read the "
            "[agent guide](AGENTS.md) before you query."),
        "updated": max(r.synced for r in rels),
        "links": [
            {"rel": "root", "href": "./catalog.json", "type": "application/json",
             "title": "ESA WorldCover"},
            {"rel": "self", "href": f"{PUBLIC}/catalog.json", "type": "application/json"},
            *doc_links("Catalog README", "Catalog agent guide"),
            {"rel": "icon", "href": "./_assets/logo.png", "type": "image/png",
             "title": "ESA WorldCover"} if (CATALOG / "_assets" / "logo.png").exists() else None,
            *[{"rel": "child", "href": f"./{r.id}/collection.json", "type": "application/json",
               "title": r.title} for r in rels],
            *nav_links("catalog.json"),
        ],
    }


# ---------------------------------------------------------------- build

# Whole seconds only, as upstream.py writes them: the generator picks the
# latest time by string order, which is chronological only in one format.
UTC_TIME = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z")


def is_utc_time(value) -> bool:
    if not (isinstance(value, str) and UTC_TIME.fullmatch(value)):
        return False
    try:
        datetime.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return False
    return True


def is_size(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def is_coord(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) \
        and math.isfinite(value)


def is_etag(value) -> bool:
    return isinstance(value, str) and bool(value.strip())


def is_sha256(value) -> bool:
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value) is not None


def state_problems(state, release: str) -> list[str]:
    """What keeps ``state`` from being the buildable state of ``release``.

    Checks the fields the generator reads; check_buildable() then builds
    every object from the state to catch anything this misses.
    """
    if not isinstance(state, dict):
        return ["is not a JSON object"]
    version, year = release.split("/")
    out = []
    if state.get("release") != release:
        out.append(f"describes {state.get('release')!r}, not {release!r}")
    if not is_utc_time(state.get("synced")):
        out.append("has no valid synced time")
    tiles = state.get("tiles")
    if not isinstance(tiles, dict) or not tiles:
        return out + ["lists no tile"]
    seen = set()
    for key, meta in tiles.items():
        m = TILE_RE.match(key.rsplit("/", 1)[-1]) if isinstance(key, str) else None
        if not (m and key == f"{release}/map/{m.group(0)}"
                and m.group("year") == year and m.group("version") == version):
            out.append(f"has a tile key {key!r} that is not a {release} map tile")
        elif m.group("tile") in seen:
            out.append(f"lists the tile {m.group('tile')} twice")
        elif not (isinstance(meta, dict) and is_size(meta.get("size"))
                  and is_etag(meta.get("etag"))
                  and is_utc_time(meta.get("last_modified")) and is_sha256(meta.get("sha256"))):
            out.append(f"has incomplete metadata for {key}")
        if m:
            seen.add(m.group("tile"))
        if len(out) > 5:
            return out
    docs = state.get("docs", {})
    if not isinstance(docs, dict):
        out.append("has a docs record that is not an object")
    else:
        for key, meta in docs.items():
            if not (isinstance(meta, dict) and is_size(meta.get("size"))
                    and is_etag(meta.get("etag")) and is_utc_time(meta.get("last_modified"))
                    and is_sha256(meta.get("sha256"))):
                out.append(f"has incomplete metadata for the doc {key}")
    ov = state.get("overview")
    if "overview" in state and not (
            isinstance(ov, dict) and is_size(ov.get("size")) and is_sha256(ov.get("sha256"))
            and isinstance(ov.get("bbox"), list) and len(ov["bbox"]) == 4
            and all(is_coord(v) for v in ov["bbox"])
            and isinstance(ov.get("shape"), list) and len(ov["shape"]) == 2
            and all(is_size(v) for v in ov["shape"])
            and isinstance(ov.get("classes"), dict) and is_utc_time(ov.get("synced"))):
        out.append("has an incomplete overview record")
    if "pending" in state:
        out.append(f"still waits for {state['pending']!r}; a published state has no pending work")
    return out


def check_buildable(states: list[dict]) -> None:
    """Build every object of the catalog in memory from ``states``, writing
    nothing, so a state the generator cannot use is refused before it
    replaces the local baseline."""
    facts = json.loads((ROOT / "tools" / "releases.json").read_text())
    rels = sorted((Release(s, facts.get(s["release"], {})) for s in states),
                  key=lambda r: (r.year, r.key))
    for rel in rels:
        for macro in rel.macros:
            mtiles = sorted(t for t in rel.tiles if macrotile(t) == macro)
            group_catalog(rel, [macro], mtiles, [(block(t), 1) for t in mtiles])
            group_docs(rel, [macro], mtiles)
            for t in mtiles:
                item_for(rel, t, macro, block(t))
        overview_asset(rel)
        style_for(rel)
        collection_readme(rel, rels)
        collection_agents(rel, rels)
        collection_for(rel, rels, CATALOG / rel.id / "thumbnail.png")
    root_catalog(rels)
    root_readme(rels)
    root_agents(rels)


def download_published(missing_ok: bool = False) -> list[str]:
    """Replace work/state with the state the published catalog was built from.

    The published releases.json is authoritative: local state files are
    removed first, so a release staged locally but never published cannot
    leak into a build from the publication, and a sync treats it as new.
    Returns the published releases; with ``missing_ok`` an unpublished
    catalog (no releases.json yet) gives an empty baseline.
    """
    # Everything is fetched and checked in memory first, so a failed or
    # partial download leaves the previous local baseline untouched.
    try:
        index = json.loads(urllib.request.urlopen(f"{PUBLIC}/sync/releases.json",
                                                  timeout=60).read())
    except urllib.error.HTTPError as exc:
        if not (exc.code == 404 and missing_ok):
            raise
        index = None
    else:
        releases = index.get("releases") if isinstance(index, dict) else None
        if not (isinstance(releases, list) and releases
                and all(isinstance(r, str) and re.fullmatch(r"v\d+/\d{4}", r) for r in releases)):
            raise SystemExit("the published sync/releases.json is not a list of releases; "
                             "the local state is unchanged")
    fetched = {}
    for rel in (index or {}).get("releases", []):
        data = urllib.request.urlopen(f"{PUBLIC}/sync/{coll_id(rel)}.json", timeout=120).read()
        # Parsed once; what is staged is this object, written back as plain
        # UTF-8 JSON, so the readers see exactly what was checked.
        state = json.loads(data.decode("utf-8"))
        problems = state_problems(state, rel)
        if problems:
            raise SystemExit(f"sync/{coll_id(rel)}.json {'; '.join(problems)}; "
                             "the local state is unchanged")
        fetched[f"{coll_id(rel)}.json"] = state
    if fetched:
        try:
            check_buildable(list(fetched.values()))
        except Exception as exc:  # noqa: BLE001 - any failure refuses the download
            raise SystemExit(f"the published state cannot be built ({exc!r}); "
                             "the local state is unchanged") from exc
    # The whole generation is written to a staging folder, then swapped in
    # with two renames. If the run stops between them, work/state is absent
    # and load_states() refuses to build until the download is repeated; the
    # previous generation is then still in a work/state.old-* folder.
    # The folders are this call's own (mkdtemp), so nothing else is removed.
    STATE.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix="state.new-", dir=STATE.parent))
    for name, state in fetched.items():
        (staging / name).write_text(json.dumps(state, indent=1, sort_keys=True) + "\n",
                                    encoding="utf-8")
    if index is not None:
        (staging / "releases.json").write_text(json.dumps(index, indent=1, sort_keys=True) + "\n")
    old = None
    if STATE.exists():
        old = Path(tempfile.mkdtemp(prefix="state.old-", dir=STATE.parent)) / "state"
        STATE.rename(old)
    staging.rename(STATE)
    if old is not None:
        shutil.rmtree(old.parent)
    return list(index["releases"]) if index else []


def load_states(from_published: bool) -> list[dict]:
    if from_published:
        download_published()
    states = [json.loads(p.read_text()) for p in sorted(STATE.glob("worldcover-*.json"))]
    if not states:
        raise SystemExit(f"no release state under {STATE}; run tools/sync.py or "
                         "--from-published first")
    # Every release the last build listed must still have its state: a
    # partial state folder must not quietly drop a release from the catalog.
    # A sync may add a release before the build lists it.
    index = STATE / "releases.json"
    if index.exists():
        have = {s["release"] for s in states}
        lost = [r for r in json.loads(index.read_text())["releases"] if r not in have]
        if lost:
            raise SystemExit(f"{STATE} lacks the state of {lost}, which releases.json lists; "
                             "rerun with --from-published")
    return sorted(states, key=lambda s: (s["release"].split("/")[1], s["release"]))


def absolute_links(item: dict, rel_path: str) -> dict:
    """A copy of ``item`` for items.parquet: every link absolute, plus self.

    The item JSON keeps relative links, which resolve from its own folder.
    A parquet row has no folder, so a relative link in it would resolve
    against the index's location instead.
    """
    base = f"{PUBLIC}/{rel_path}"
    row = dict(item)
    row["links"] = [{"rel": "self", "href": base, "type": "application/geo+json"}] + [
        dict(link, href=urllib.parse.urljoin(base, link["href"])) for link in item["links"]]
    return row


def build(from_published: bool = False) -> list[Release]:
    import rustac

    facts = json.loads((ROOT / "tools" / "releases.json").read_text())
    rels = [Release(s, facts.get(s["release"], {})) for s in load_states(from_published)]
    for rel in rels:
        missing = [t for t, m in rel.tiles.items() if not m.get("sha256")]
        if missing:
            raise SystemExit(f"{rel.id}: {len(missing)} tiles have no sha256; run tools/sync.py")
        docs = [d["key"] for d in rel.facts.get("docs", [])
                if d["key"] in rel.state.get("docs", {})
                and not rel.state["docs"][d["key"]].get("sha256")]
        if docs:
            raise SystemExit(f"{rel.id}: docs without sha256 {docs}; run tools/sync.py "
                             "(without --no-hash)")
        cdir = CATALOG / rel.id
        # Generated subtrees are rebuilt from scratch, so a tile ESA removed
        # leaves no stale item behind.
        for sub in cdir.glob("[ns][0-9][0-9][ew][0-9][0-9][0-9]"):
            shutil.rmtree(sub)
        items = []
        for macro in rel.macros:
            mtiles = sorted(t for t in rel.tiles if macrotile(t) == macro)
            blocks = sorted({block(t) for t in mtiles},
                            key=lambda b: (-tile_origin(b)[1], tile_origin(b)[0]))
            mdir = cdir / macro.lower()
            counts = [(b, sum(1 for t in mtiles if block(t) == b)) for b in blocks]
            dump(mdir / "catalog.json", group_catalog(rel, [macro], mtiles, counts))
            for name, text in zip(("README.md", "AGENTS.md"), group_docs(rel, [macro], mtiles)):
                write_text(mdir / name, text)
            for b in blocks:
                tiles = [t for t in mtiles if block(t) == b]
                bdir = mdir / b.lower()
                dump(bdir / "catalog.json", group_catalog(rel, [macro, b], tiles))
                for name, text in zip(("README.md", "AGENTS.md"),
                                      group_docs(rel, [macro, b], tiles)):
                    write_text(bdir / name, text)
                for t in tiles:
                    item = item_for(rel, t, macro, b)
                    dump(bdir / t / f"{t}.json", item)
                    items.append(absolute_links(item, "/".join(
                        [rel.id, macro.lower(), b.lower(), t, f"{t}.json"])))
        if len(items) != len(rel.tiles):
            raise SystemExit(f"{rel.id}: {len(items)} items for {len(rel.tiles)} tiles")
        rustac.write_sync(str(cdir / "items.parquet"), items)
        dump(cdir / "styles" / "default.json", style_for(rel))
        write_text(cdir / "README.md", collection_readme(rel, rels))
        write_text(cdir / "AGENTS.md", collection_agents(rel, rels))
        coll = collection_for(rel, rels, cdir / "thumbnail.png")
        pq = cdir / "items.parquet"
        coll["assets"]["items"].update({"file:size": pq.stat().st_size,
                                        "file:checksum": multihash(sha256_file(pq))})
        style = cdir / "styles" / "default.json"
        coll["assets"]["style"].update({"file:size": style.stat().st_size,
                                        "file:checksum": multihash(sha256_file(style))})
        dump(cdir / "collection.json", coll)
        print(f"{rel.id}: {len(items)} items in {len(rel.macros)} macrotiles", flush=True)
    # A release directory with no state (staged locally, never published)
    # must not stay in the tree, where the publisher would upload it.
    for stale in sorted(set(CATALOG.glob("worldcover-*")) - {CATALOG / r.id for r in rels}):
        print(f"removing {stale.name}: not a release of this build")
        shutil.rmtree(stale)
    root = root_catalog(rels)
    root["links"] = [link for link in root["links"] if link]
    dump(CATALOG / "catalog.json", root)
    write_text(CATALOG / "README.md", root_readme(rels))
    write_text(CATALOG / "AGENTS.md", root_agents(rels))
    write_json(STATE / "releases.json", {"releases": [r.key for r in rels]})
    return rels


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--from-published", action="store_true",
                    help="download the release states from the bucket's sync/ folder first")
    args = ap.parse_args()
    build(args.from_published)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
