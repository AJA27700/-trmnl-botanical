#!/usr/bin/env python3
"""Plant of the Day for TRMNL.

Picks today's plant from plants.json, then builds everything the TRMNL
plugin needs into an output folder (default: site/):

  today.json            merge variables TRMNL polls
  img/photo_*.png       1-bit dithered photo, sized exactly for each layout
  img/map_*.png         world heatmap of GBIF occurrence records
  img/legend.png        heatmap legend swatches
  index.html            quick browser preview of the images and data

Data: GBIF (taxonomy, occurrence density tiles, country counts),
iNaturalist (photo, with Wikipedia as fallback). No API keys needed.
"""
from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import math
import os
import random
import re
import sys
import time
from io import BytesIO
from pathlib import Path
from zoneinfo import ZoneInfo

import mapbox_vector_tile
import numpy as np
import requests
from PIL import Image, ImageDraw, ImageFilter, ImageOps

ROOT = Path(__file__).resolve().parent
TZ = ZoneInfo(os.environ.get("PLANT_TZ", "America/New_York"))
EPOCH = dt.date(2026, 1, 1)
SHUFFLE_SEED = "plant-of-the-day"
LOST_SPECIES_DAYS = {(4, 22), (11, 30)}  # Earth Day; Remembrance Day for Lost Species
IUCN = {"EX": "Extinct", "EW": "Extinct in the Wild", "CR": "Critically Endangered", "EN": "Endangered",
        "VU": "Vulnerable", "NT": "Near Threatened", "LC": "Least Concern", "DD": "Data Deficient"}

# Pixel sizes match the boxes in trmnl/*.liquid exactly, so TRMNL never
# rescales a dithered image (rescaling 1-bit art causes moire).
PHOTO_SIZES = {"photo_square": (164, 164), "photo_small": (136, 136)}
# The main-view photo is 220px wide; its height flexes with the chosen photo so
# landscape shots aren't zoomed into a thin strip and portrait ones fill the column.
TALL_W, TALL_H = 280, 311  # main-view photo: fills the left column exactly
MAP_SIZES = {"map_large": (480, 192), "map_medium": (360, 144), "map_small": (340, 136)}
# Licenses that allow a cropped, dithered copy to be published (no ND, no all-rights-reserved)
OK_LICENSES = {"cc0", "pd", "cc-by", "cc-by-sa", "cc-by-nc", "cc-by-nc-sa"}
LAT_TOP, LAT_BOTTOM = 84.0, -60.0  # crop Antarctica; plate carree, 2.5:1

session = requests.Session()
session.headers["User-Agent"] = "trmnl-plant-of-the-day/1.0 (personal e-ink display)"


def get(url: str, *, params: dict | None = None, tries: int = 3, timeout: int = 45) -> requests.Response:
    for attempt in range(tries):
        try:
            r = session.get(url, params=params, timeout=timeout)
            if r.status_code == 429 or r.status_code >= 500:
                raise requests.HTTPError(f"{r.status_code} from {url}")
            r.raise_for_status()
            return r
        except requests.RequestException:
            if attempt == tries - 1:
                raise
            time.sleep(2 * (attempt + 1))
    raise RuntimeError("unreachable")


# ---------------------------------------------------------------- selection
def load_plants() -> list[dict]:
    return json.loads((ROOT / "plants.json").read_text(encoding="utf-8"))


def pick_plant(plants: list[dict], day: dt.date, override: str | None = None) -> dict:
    if override:
        o = override.strip().lower()
        for p in plants:
            if o in (p["common"].lower(), p["scientific"].lower()):
                return p
        if o.isdigit():
            return plants[int(o) % len(plants)]
        sys.exit(f"No plant matches override {override!r}")
    lost = [p for p in plants if p.get("extinct")]
    if lost and (day.month, day.day) in LOST_SPECIES_DAYS:
        # Twice a year, an extinct (or extinct-in-the-wild) plant, cycling through the list
        n = sum(1 for d in range((day - EPOCH).days) if ((EPOCH + dt.timedelta(d)).month, (EPOCH + dt.timedelta(d)).day) in LOST_SPECIES_DAYS)
        return lost[n % len(lost)]
    plants = [p for p in plants if not p.get("extinct")]
    order = list(range(len(plants)))
    random.Random(SHUFFLE_SEED).shuffle(order)  # mixes flowers, trees, crops...
    return plants[order[(day - EPOCH).days % len(plants)]]


# ---------------------------------------------------------------- GBIF
def gbif_match(name: str) -> dict:
    m = get("https://api.gbif.org/v1/species/match",
            params={"name": name, "kingdom": "Plantae"}).json()
    key = m.get("acceptedUsageKey") or m.get("usageKey")
    if not key or m.get("matchType") in ("NONE", "HIGHERRANK") or m.get("kingdom") != "Plantae":
        raise LookupError(f"GBIF has no plant match for {name!r}: {m.get('matchType')}")
    return {"key": key, "family": m.get("family") or "", "rank": m.get("rank", "")}


def gbif_points(taxon_key: int) -> list[tuple[float, float, int]]:
    """Occurrence counts per ~0.35 deg pixel from GBIF's two zoom-0 EPSG:4326 vector tiles."""
    pts: list[tuple[float, float, int]] = []
    for tx in (0, 1):  # x=0 covers lon -180..0, x=1 covers 0..180
        r = get(f"https://api.gbif.org/v2/map/occurrence/density/0/{tx}/0.mvt",
                params={"srs": "EPSG:4326", "taxonKey": taxon_key}, timeout=90)
        layers = mapbox_vector_tile.decode(r.content)  # y axis points up after decode
        layer = layers.get("occurrence")
        if not layer:
            continue
        ext = float(layer.get("extent", 4096))
        for f in layer["features"]:
            g = f["geometry"]
            coords = [g["coordinates"]] if g["type"] == "Point" else g["coordinates"]
            for px, py in coords:
                if not (0 <= px < ext and 0 <= py < ext):
                    continue  # tile buffer: same points appear in the neighbouring tile
                lon = -180 + tx * 180 + (px + 0.5) / ext * 180
                lat = -90 + (py + 0.5) / ext * 180
                pts.append((lon, lat, int(f["properties"].get("total", 1))))
    return pts


def gbif_country_stats(taxon_key: int) -> tuple[int, list[str]]:
    d = get("https://api.gbif.org/v1/occurrence/search",
            params={"taxonKey": taxon_key, "facet": "country", "facetLimit": 5, "limit": 0}).json()
    names = json.loads((ROOT / "data" / "countries.json").read_text(encoding="utf-8"))
    facets = d.get("facets") or [{}]
    top = [names[c["name"]] for c in facets[0].get("counts", []) if c["name"] in names][:3]  # skips ZZ (unknown)
    return int(d.get("count", 0)), top


def iucn_status(taxon_key: int, taxon: dict | None) -> str:
    """Global IUCN Red List code from GBIF, else iNaturalist's global IUCN entry; 'NE' if none."""
    try:
        code = get(f"https://api.gbif.org/v1/species/{taxon_key}/iucnRedListCategory").json().get("code")
        if code in IUCN:
            return code
    except Exception as e:
        print(f"  GBIF IUCN lookup failed: {e}", file=sys.stderr)
    for c in (taxon or {}).get("conservation_statuses") or []:
        if "IUCN" in (c.get("authority") or "") and not c.get("place") and (c.get("status") or "").upper() in IUCN:
            return c["status"].upper()
    return "NE"


# ---------------------------------------------------------------- photo
def norm(name: str) -> str:
    return " ".join(name.lower().replace("\u00d7", " ").replace("subsp.", " ").split())


def tall_fit(aspect: float) -> tuple[int, float]:
    """Main-view photo height (fixed) and the share of a photo of this aspect kept after cropping."""
    slot = TALL_W / TALL_H
    return TALL_H, min(aspect, slot) / max(aspect, slot)


def choose_photo(photos: list[dict]) -> dict | None:
    """Use iNaturalist's community-chosen default photo (it shows the plant best) unless it is
    unusable or would lose more than about a quarter to cropping; then take the best-fitting of the top few."""
    usable = []
    for rank, ph in enumerate(photos[:8]):
        dims = ph.get("original_dimensions") or {}
        if ph.get("license_code") in OK_LICENSES and dims.get("width") and dims.get("height"):
            usable.append((rank, ph, tall_fit(dims["width"] / dims["height"])[1]))
    if not usable:
        return None
    if usable[0][2] >= 0.6:
        return usable[0][1]
    return max(usable[:5], key=lambda u: u[2] - 0.04 * u[0])[1]


def find_photo(scientific: str, inat_name: str | None = None, pinned: int | None = None) -> tuple[Image.Image, str, dict | None]:
    """Photo + credit (+ the iNaturalist taxon record, reused for the description fallback)."""
    try:
        q = inat_name or scientific
        res = get("https://api.inaturalist.org/v1/taxa",
                  params={"q": q, "is_active": "true", "per_page": 10}).json()["results"]
        for t in (t for t in res if norm(t.get("name", "")) == norm(q)):
            taxon = get(f"https://api.inaturalist.org/v1/taxa/{t['id']}").json()["results"][0]
            photos = [tp["photo"] for tp in taxon.get("taxon_photos") or []] or [t.get("default_photo") or {}]
            ph = next((p for p in photos if p.get("id") == pinned), None) or choose_photo(photos)
            if ph:
                url = ph.get("large_url") or ph["url"].replace("/square.", "/large.")
                img = ImageOps.exif_transpose(Image.open(BytesIO(get(url).content)))
                return img, short_credit(ph.get("attribution", ""), "iNaturalist"), taxon
    except Exception as e:  # fall through to Wikipedia
        print(f"  iNaturalist photo failed: {e}", file=sys.stderr)
    s = get("https://en.wikipedia.org/api/rest_v1/page/summary/" + scientific.replace(" ", "_")).json()
    src = (s.get("originalimage") or s.get("thumbnail") or {}).get("source")
    if not src:
        raise LookupError(f"No photo found for {scientific}")
    return ImageOps.exif_transpose(Image.open(BytesIO(get(src).content))), "Photo: Wikimedia Commons", None


def auto_description(taxon: dict | None, limit: int = 120) -> str:
    """Fallback for catalog entries without a 'description': trimmed Wikipedia lead via iNaturalist."""
    if not taxon:
        return ""
    text = re.sub(r"<[^>]+>", "", taxon.get("wikipedia_summary") or "")
    while re.search(r"\([^()]*\)", text):
        text = re.sub(r"\s*\([^()]*\)", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    out = ""
    for sentence in re.split(r"(?<=[.!?])\s+(?=[A-Z])", text):
        if len(out) + len(sentence) + 1 > limit:
            break
        out = f"{out} {sentence}".strip()
    if not out and text:  # first sentence alone is too long: cut at a clause boundary
        cut = text[:limit]
        out = cut[: max(cut.rfind(", "), cut.rfind("; "), limit // 2)].rstrip(",; ") + "."
    return out


def short_credit(attribution: str, source: str) -> str:
    a = re.sub(r",?\s*uploaded by .*$", "", attribution)
    a = re.sub(r",?\s*(some|all|no) rights reserved", "", a)
    a = a.replace("(c)", "©").strip(" ,")
    a = re.sub(r"\s*\((CC[^)]*|CC0)\)", r" · \1", a)
    return f"{a} · {source}" if a else source


def dither_photo(img: Image.Image, size: tuple[int, int]) -> Image.Image:
    img = ImageOps.exif_transpose(img).convert("RGB")
    img = ImageOps.fit(img, size, Image.Resampling.LANCZOS, centering=(0.5, 0.42))
    g = ImageOps.autocontrast(img.convert("L"), cutoff=1.5)
    g = g.point(lambda v: 255 * (v / 255) ** 0.85)     # lift shadows; e-ink reads dark
    g = g.filter(ImageFilter.UnsharpMask(radius=1.5, percent=110, threshold=3))
    return atkinson(g)


def atkinson(g: Image.Image) -> Image.Image:
    """Atkinson dithering: spreads only 3/4 of the error, so photos stay crisp and
    high-contrast on 1-bit e-ink instead of turning into grey noise."""
    a = np.asarray(g, dtype=np.float32).copy()
    h, w = a.shape
    for y in range(h):
        row = a[y]
        for x in range(w):
            old = row[x]
            new = 255.0 if old >= 128 else 0.0
            err = (old - new) / 8
            row[x] = new
            if x + 1 < w: row[x + 1] += err
            if x + 2 < w: row[x + 2] += err
            if y + 1 < h:
                nxt = a[y + 1]
                if x > 0: nxt[x - 1] += err
                nxt[x] += err
                if x + 1 < w: nxt[x + 1] += err
            if y + 2 < h: a[y + 2][x] += err
    return Image.fromarray(a.clip(0, 255).astype(np.uint8)).convert("1", dither=Image.Dither.NONE)


# ---------------------------------------------------------------- map
def load_land() -> list[list[list[tuple[float, float]]]]:
    """Decode Natural Earth land (world-atlas TopoJSON) into polygons of lon/lat rings."""
    topo = json.loads((ROOT / "data" / "land-110m.json").read_text())
    (sx, sy), (tx, ty) = topo["transform"]["scale"], topo["transform"]["translate"]
    arcs = []
    for arc in topo["arcs"]:
        x = y = 0
        pts = []
        for dx, dy in arc:
            x += dx
            y += dy
            pts.append((x * sx + tx, y * sy + ty))
        arcs.append(pts)

    def ring(idx: list[int]) -> list[tuple[float, float]]:
        out: list[tuple[float, float]] = []
        for i in idx:
            seg = arcs[i] if i >= 0 else arcs[~i][::-1]
            out.extend(seg[1:] if out else seg)
        # Unwrap longitudes so rings crossing the antimeridian (Russia, Fiji) stay continuous;
        # render_map draws them twice, shifted by 360 degrees, and lets the canvas clip.
        for k in range(1, len(out)):
            lon, lat = out[k]
            prev = out[k - 1][0]
            while lon - prev > 180:
                lon -= 360
            while lon - prev < -180:
                lon += 360
            out[k] = (lon, lat)
        return out

    polys = []
    for geom in topo["objects"]["land"]["geometries"]:
        if geom["type"] == "Polygon":
            polys.append([ring(r) for r in geom["arcs"]])
        elif geom["type"] == "MultiPolygon":
            polys.extend([ring(r) for r in p] for p in geom["arcs"])
    return polys


LAND = None


def project(lon: float, lat: float, w: int, h: int) -> tuple[float, float]:
    return (lon + 180) / 360 * w, (LAT_TOP - lat) / (LAT_TOP - LAT_BOTTOM) * h


BAYER4 = (np.array([[0, 8, 2, 10], [12, 4, 14, 6], [3, 11, 1, 9], [15, 7, 13, 5]]) + 0.5) / 16


def blur(a: np.ndarray, sigma: float) -> np.ndarray:
    r = max(1, int(3 * sigma))
    k = np.exp(-0.5 * (np.arange(-r, r + 1) / sigma) ** 2)
    k /= k.sum()
    a = np.apply_along_axis(lambda v: np.convolve(v, k, mode="same"), 1, a)
    return np.apply_along_axis(lambda v: np.convolve(v, k, mode="same"), 0, a)


def render_map(points: list[tuple[float, float, int]], size: tuple[int, int]) -> Image.Image:
    global LAND
    LAND = LAND or load_land()
    w, h = size
    # Land mask (filled) and coastline
    mask = Image.new("L", size, 0)
    md = ImageDraw.Draw(mask)
    proj_polys = []
    for poly in LAND:
        lons = [lo for r in poly for lo, _ in r]
        shifts = [0] + ([-360] if max(lons) > 180 else []) + ([360] if min(lons) < -180 else [])
        for s in shifts:
            proj_polys.append([[project(lo + s, la, w, h) for lo, la in r] for r in poly])
    for poly in proj_polys:
        if len(poly[0]) > 2:
            md.polygon(poly[0], fill=255)
    for poly in proj_polys:
        for hole in poly[1:]:
            if len(hole) > 2:
                md.polygon(hole, fill=0)
    land = np.asarray(mask) > 127

    # Density: counts per pixel -> kernel smoothing -> log scale
    grid = np.zeros((h, w))
    for lon, lat, c in points:
        x, y = project(lon, lat, w, h)
        if 0 <= x < w and 0 <= y < h:
            grid[int(y), int(x)] += c
    sigma = max(1.2, w / 300)
    dens = blur(grid, sigma) * (2 * math.pi * sigma ** 2)  # a lone record peaks near 1
    level = np.zeros((h, w))
    if dens.max() > 0:
        v = np.log1p(dens)
        top = np.percentile(v[v > 0.05], 99.5) if (v > 0.05).any() else v.max()
        level = np.clip(v / max(top, 1e-9), 0, 1)
        level[dens < 0.12] = 0                                  # nothing here
        level[(dens >= 0.12) & (level < 0.3)] = 0.3             # sparse records stay visible

    # Compose: 1 = white. Ocean gets a faint dot grid so continents read clearly.
    yy, xx = np.mgrid[0:h, 0:w]
    out = np.ones((h, w), dtype=bool)
    out[(~land) & (yy % 4 == 0) & (xx % 4 == 0)] = False
    heat = np.round(level * 4) / 4                              # 4 steps: 25/50/75/100% ink
    thresh = BAYER4[yy % 4, xx % 4]
    out[(heat > 0) & (thresh < heat)] = False

    img = Image.fromarray((out * 255).astype(np.uint8), "L")
    d = ImageDraw.Draw(img)
    # Dotted equator
    ey = round(project(0, 0, w, h)[1])
    for x in range(0, w, 6):
        d.point((x, ey), fill=0)
    # Coastlines (islands smaller than ~2px would just read as ink blots)
    for poly in proj_polys:
        for r in poly:
            xs, ys = [p[0] for p in r], [p[1] for p in r]
            if max(xs) - min(xs) < 2.5 and max(ys) - min(ys) < 2.5:
                continue
            d.line(r + r[:1], fill=0)
    # Small ranges vanish at this scale, so circle the main clusters
    present = level > 0
    if present.any() and present.sum() < 0.02 * w * h:
        rad = max(7, round(w / 45))
        for cx, cy in clusters(present, dens, limit=3):
            for k in (0, 1):
                d.ellipse((cx - rad - k, cy - rad - k, cx + rad + k, cy + rad + k), outline=0)
    return img.convert("1", dither=Image.Dither.NONE)


def clusters(present: np.ndarray, weight: np.ndarray, limit: int) -> list[tuple[float, float]]:
    """Weighted centroids of the heaviest connected patches of records."""
    h, w = present.shape
    seen = np.zeros_like(present)
    found = []
    for y0, x0 in zip(*np.nonzero(present)):
        if seen[y0, x0]:
            continue
        stack, cells = [(y0, x0)], []
        seen[y0, x0] = True
        while stack:
            y, x = stack.pop()
            cells.append((y, x))
            for ny, nx in ((y + 1, x), (y - 1, x), (y, x + 1), (y, x - 1)):
                if 0 <= ny < h and 0 <= nx < w and present[ny, nx] and not seen[ny, nx]:
                    seen[ny, nx] = True
                    stack.append((ny, nx))
        ys, xs = np.array(cells).T
        wt = weight[ys, xs]
        found.append((wt.sum(), (xs * wt).sum() / wt.sum(), (ys * wt).sum() / wt.sum()))
    found.sort(reverse=True)
    heaviest = found[0][0] if found else 0
    return [(x, y) for s, x, y in found[:limit] if s >= 0.1 * heaviest]


def render_legend() -> Image.Image:
    sw, gap, h = 16, 3, 10
    img = Image.new("L", (4 * sw + 3 * gap, h), 255)
    a = np.array(img)
    yy, xx = np.mgrid[0:h, 0:sw]
    for i, lv in enumerate((0.25, 0.5, 0.75, 1.0)):
        x0 = i * (sw + gap)
        block = np.where(BAYER4[yy % 4, xx % 4] < lv, 0, 255)
        block[0, :] = block[-1, :] = block[:, 0] = block[:, -1] = 0
        a[:, x0:x0 + sw] = block
    return Image.fromarray(a.astype(np.uint8)).convert("1", dither=Image.Dither.NONE)


# ---------------------------------------------------------------- output
def compact(n: int) -> str:
    for div, suf in ((1e9, "B"), (1e6, "M"), (1e3, "K")):
        if n >= div:
            s = f"{n / div:.1f}".rstrip("0").rstrip(".")
            return s + suf
    return str(n)


def base_url(cli: str | None) -> str:
    if cli:
        return cli.rstrip("/") + "/"
    repo = os.environ.get("GITHUB_REPOSITORY")  # owner/name inside GitHub Actions
    if repo:
        owner, name = repo.split("/", 1)
        if name.lower() == f"{owner.lower()}.github.io":
            return f"https://{owner.lower()}.github.io/"
        return f"https://{owner.lower()}.github.io/{name}/"
    return "./"


def build(day: dt.date, out: Path, base: str, override: str | None) -> dict:
    plant = pick_plant(load_plants(), day, override)
    print(f"{day}: {plant['common']} ({plant['scientific']})")
    (out / "img").mkdir(parents=True, exist_ok=True)
    v = day.strftime("%Y%m%d")

    match = gbif_match(plant["scientific"])
    try:
        points = gbif_points(match["key"])
        total, top = gbif_country_stats(match["key"])
    except Exception as e:
        print(f"  GBIF occurrence lookup failed: {e}", file=sys.stderr)
        points, total, top = [], 0, []
    for name, size in MAP_SIZES.items():
        render_map(points, size).save(out / "img" / f"{name}.png", optimize=True)
    render_legend().save(out / "img" / "legend.png", optimize=True)

    photo, credit, taxon = find_photo(plant["scientific"], plant.get("inat"), plant.get("photo"))
    tall_h, _ = tall_fit(photo.width / photo.height)
    sizes = {"photo_tall": (TALL_W, tall_h), **PHOTO_SIZES}
    for name, size in sizes.items():
        dither_photo(photo, size).save(out / "img" / f"{name}.png", optimize=True)

    iucn = iucn_status(match["key"], taxon)
    url = lambda n: f"{base}img/{n}.png?v={v}"
    data = {
        "date": day.isoformat(),
        "date_label": f"{day:%A}, {day:%B} {day.day}",
        "plant_common": plant["common"],
        "plant_scientific": plant["scientific"],
        "plant_family": match["family"],
        "plant_kind": plant["kind"],
        "plant_description": plant.get("description") or auto_description(taxon),
        "fun_fact": plant["fact"],
        "iucn_code": iucn,
        "iucn_label": IUCN.get(iucn, "Not evaluated"),
        "records_total": total,
        "records_label": f"{compact(total)} GBIF records" if total else "No GBIF records",
        "top_countries": " · ".join(top),
        "top_countries_text": ", ".join(top[:-1]) + (" and " if len(top) > 1 else "") + (top[-1] if top else ""),
        "photo_credit": credit,
        "photo_tall_height": tall_h,
        "gbif_url": f"https://www.gbif.org/species/{match['key']}",
        **{f"img_{n}": url(n) for n in [*sizes, *MAP_SIZES, "legend"]},
    }
    (out / "today.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    write_index(out, data, [*sizes, *MAP_SIZES, "legend"])
    return data


def write_index(out: Path, data: dict, images: list[str]) -> None:
    rows = "".join(f"<tr><td>{html.escape(k)}</td><td>{html.escape(str(val))}</td></tr>" for k, val in data.items())
    imgs = "".join(f'<figure><img src="img/{n}.png"><figcaption>{n}</figcaption></figure>'
                   for n in images)
    (out / "index.html").write_text(f"""<!doctype html><meta charset="utf-8">
<title>Plant of the Day · {html.escape(data['plant_common'])}</title>
<style>body{{font:14px system-ui;margin:24px}}figure{{display:inline-block;margin:8px}}
img{{image-rendering:pixelated;border:1px solid #ccc}}td{{padding:2px 8px;vertical-align:top}}</style>
<h1>{html.escape(data['plant_common'])} <i>{html.escape(data['plant_scientific'])}</i></h1>
<p>TRMNL polling URL: <code>today.json</code></p>{imgs}<table>{rows}</table>""", encoding="utf-8")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default="site", type=Path)
    ap.add_argument("--date", help="YYYY-MM-DD (default: today in PLANT_TZ)")
    ap.add_argument("--plant", default=os.environ.get("PLANT_OVERRIDE") or None,
                    help="force a plant by common/scientific name or catalog index")
    ap.add_argument("--base-url", default=os.environ.get("PUBLIC_BASE_URL") or None,
                    help="public URL of the output folder (auto-detected on GitHub Pages)")
    a = ap.parse_args()
    day = dt.date.fromisoformat(a.date) if a.date else dt.datetime.now(TZ).date()
    build(day, a.out, base_url(a.base_url), a.plant)


if __name__ == "__main__":
    main()
