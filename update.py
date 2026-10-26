import os
import sys
import json
import random
import time
import urllib.parse
import requests
 
TRMNL_WEBHOOK_URL = os.environ.get("TRMNL_WEBHOOK_URL")
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY")
 
# TRMNL free plan webhook limit is 2 KB (2048 bytes); TRMNL+ is 5 KB.
MAX_PAYLOAD_BYTES = int(os.environ.get("TRMNL_MAX_BYTES", "2000"))
 
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-2.5-flash")
 
BIODIVERSITY_HOTSPOTS = [
    "Madagascar", "Socotra Island", "Amazon Rainforest", "Andean Cloud Forest",
    "Borneo Rainforest", "Cape Floristic Region South Africa", "Namib Desert",
    "Mexican Chihuahuan Desert", "Australian Outback", "Japanese Alps",
    "Costa Rican Cloud Forest", "Philippine Archipelago", "Sumatran Jungle",
    "Canary Islands", "Patagonian Steppe", "Himalayan Foothills", "New Caledonia",
]
 
 
def fail(msg):
    """Exit non-zero so the GitHub Actions run goes red instead of looking successful."""
    print(f"ERROR: {msg}", file=sys.stderr)
    sys.exit(1)
 
 
def robinson_xy(lat, lng):
    """Calibrated coordinate projection matching the uploaded Robinson world.svg"""
    x_scale = 1.0 - 0.38 * (abs(lat) / 90.0) ** 1.65
    x_pct = 47.4 + (lng / 360.0) * 98.5 * x_scale
    y_pct = ((83.6 - lat) / 139.6) * 100.0
    return round(max(3.0, min(97.0, x_pct)), 1), round(max(4.0, min(96.0, y_pct)), 1)
 
 
# ---------------------------------------------------------------- 0. Sanity checks
if not TRMNL_WEBHOOK_URL:
    fail("TRMNL_WEBHOOK_URL is not set. Add it as a repo secret AND map it in the "
         "workflow's `env:` block, otherwise the script has nothing to post to.")
if not GEMINI_API_KEY:
    fail("GEMINI_API_KEY is not set. Add it as a repo secret AND map it in the workflow's `env:` block.")
 
# ---------------------------------------------------------------- 1. Gemini
hotspot = random.choice(BIODIVERSITY_HOTSPOTS)
print(f"Hotspot: {hotspot}")
 
prompt = f"""
Pick 1 striking, real wild flower OR unusual plant native to {hotspot}.
Respond ONLY with a valid JSON object (not a list) in this exact schema:
{{
"type": "FLOWER OF THE DAY or PLANT OF THE DAY",
"name": "Common Name",
"scientific_name": "Exact Scientific Binomial Name (Genus species)",
"family": "Botanical Family",
"region": "Specific Region, Country",
"coords": "XX°XX'N, XX°XX'E",
"lat": numeric primary latitude (-55 to 80),
"lng": numeric primary longitude (-175 to 175),
"biome": "Short Biome Name (max 22 chars)",
"realm": "Biogeographic Realm",
"status": "IUCN Status",
"description": "1-2 sentences describing what this specific plant looks like (max 135 chars).",
"fun_fact": "1 amazing fun fact specifically about this exact plant species (max 125 chars)."
}}
"""
 
gemini_url = f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent"
payload = {
    "contents": [{"parts": [{"text": prompt}]}],
    "generationConfig": {
        "responseMimeType": "application/json",
        "temperature": 1.0,
        "thinkingConfig": {"thinkingBudget": 0},
    },
}
 
specimen = None
last_error = "unknown"
for attempt in range(1, 4):
    try:
        res = requests.post(
            gemini_url,
            headers={"Content-Type": "application/json", "x-goog-api-key": GEMINI_API_KEY},
            json=payload,
            timeout=30,
        )
        if res.status_code != 200:
            last_error = f"HTTP {res.status_code}: {res.text[:300]}"
            print(f"Gemini attempt {attempt} failed: {last_error}")
            if res.status_code in (429, 500, 503):
                time.sleep(5 * attempt)
                continue
            break  # 400/403/404 won't fix themselves on retry
 
        raw_text = res.json()["candidates"][0]["content"]["parts"][0]["text"]
        parsed = json.loads(raw_text)
        if isinstance(parsed, list) and parsed:
            parsed = parsed[0]
        if isinstance(parsed, dict) and parsed.get("scientific_name"):
            specimen = parsed
            print(f"Generated via Gemini: {specimen.get('name')} ({specimen.get('scientific_name')})")
            break
        last_error = f"Unexpected JSON shape: {raw_text[:300]}"
        print(f"Gemini attempt {attempt}: {last_error}")
    except Exception as e:
        last_error = repr(e)
        print(f"Gemini attempt {attempt} error: {last_error}")
        time.sleep(3)
 
if not specimen:
    # Deliberately do NOT push a hardcoded default: that overwrites a good screen with
    # the same plant every day and hides the failure. Leave the last good data in place.
    fail(f"Gemini did not return a usable plant ({last_error}). TRMNL not updated.")
 
sci_name = specimen.get("scientific_name", "")
 
# ---------------------------------------------------------------- 2. GBIF heatmap
raw_coords = []
try:
    gbif_match = requests.get(
        f"https://api.gbif.org/v1/species/match?kingdom=Plantae&name={urllib.parse.quote(sci_name)}",
        timeout=10,
    ).json()
    taxon_key = gbif_match.get("usageKey")
    if taxon_key:
        occ_res = requests.get(
            f"https://api.gbif.org/v1/occurrence/search?taxonKey={taxon_key}&hasCoordinate=true&limit=150",
            timeout=10,
        ).json()
        for rec in occ_res.get("results", []):
            lat = rec.get("decimalLatitude")
            lng = rec.get("decimalLongitude")
            if lat is not None and lng is not None and -56 <= lat <= 83:
                raw_coords.append((float(lat), float(lng)))
except Exception as e:
    print(f"GBIF occurrence lookup error: {e}")
 
if not raw_coords:
    try:
        base_lat = float(specimen.get("lat", -33.7))
        base_lng = float(specimen.get("lng", 25.6))
    except (ValueError, TypeError):
        base_lat, base_lng = -33.7, 25.6
    raw_coords = [(base_lat, base_lng)] * 10 + [(base_lat + 2.5, base_lng - 2.0)] * 4
 
clusters = {}
for lat, lng in raw_coords:
    key = (round(lat / 8.0) * 8.0, round(lng / 8.0) * 8.0)
    c = clusters.setdefault(key, {"lats": [], "lngs": [], "count": 0})
    c["lats"].append(lat)
    c["lngs"].append(lng)
    c["count"] += 1
 
sorted_clusters = sorted(clusters.values(), key=lambda c: c["count"], reverse=True)[:5]
max_count = sorted_clusters[0]["count"] if sorted_clusters else 1
 
circles = []
for idx, cl in enumerate(sorted_clusters):
    avg_lat = sum(cl["lats"]) / len(cl["lats"])
    avg_lng = sum(cl["lngs"]) / len(cl["lngs"])
    x, y = robinson_xy(avg_lat, avg_lng)
    ratio = cl["count"] / max_count
    size = int(round(12 + 24 * (ratio ** 0.6)))
    opacity = round(0.32 + 0.53 * ratio, 2)
    if idx == 0:
        circles.append({"x": x, "y": y, "s": int(size * 1.65), "o": 0.22})
    circles.append({"x": x, "y": y, "s": size, "o": opacity})
 
specimen["circles"] = circles
specimen.pop("lat", None)
specimen.pop("lng", None)
 
# ---------------------------------------------------------------- 3. iNaturalist photo
image_url = ""
for query in [sci_name, specimen.get("name", "")]:
    if not query or image_url:
        continue
    try:
        inat_url = f"https://api.inaturalist.org/v1/taxa?q={urllib.parse.quote(query)}&per_page=1"
        inat_res = requests.get(inat_url, timeout=10).json()
        results = inat_res.get("results", [])
        if results and results[0].get("default_photo"):
            photo = results[0]["default_photo"].get("medium_url")
            if photo:
                image_url = photo
                break
    except Exception as e:
        print(f"iNaturalist error for '{query}': {e}")
 
if not image_url:
    print("No iNaturalist photo found; using Unsplash placeholder.")
    image_url = "https://images.unsplash.com/photo-1509316975850-ff9c5deb0cd9?w=500&q=80"
 
specimen["image_url"] = image_url
 
# ---------------------------------------------------------------- 4. Post to TRMNL
def body_size(s):
    return len(json.dumps({"merge_variables": {"specimen": s}}, ensure_ascii=False).encode("utf-8"))
 
# Trim until we fit under the webhook limit (oversized payloads get a 413 and are dropped).
while body_size(specimen) > MAX_PAYLOAD_BYTES and len(specimen["circles"]) > 2:
    specimen["circles"].pop()
for field in ("fun_fact", "description"):
    while body_size(specimen) > MAX_PAYLOAD_BYTES and len(specimen.get(field, "")) > 60:
        specimen[field] = specimen[field][: len(specimen[field]) - 15].rstrip() + "…"
 
size = body_size(specimen)
print(f"Payload size: {size} bytes (limit {MAX_PAYLOAD_BYTES})")
if size > MAX_PAYLOAD_BYTES:
    fail("Payload still too large after trimming.")
 
trmnl_res = requests.post(
    TRMNL_WEBHOOK_URL,
    headers={"Content-Type": "application/json"},
    data=json.dumps({"merge_variables": {"specimen": specimen}}, ensure_ascii=False).encode("utf-8"),
    timeout=15,
)
print(f"TRMNL Response: {trmnl_res.status_code} - {trmnl_res.text}")
if not trmnl_res.ok:
    fail(f"TRMNL rejected the payload (HTTP {trmnl_res.status_code}).")
 
print(f"Done: {specimen.get('name')} pushed to TRMNL.")
 
Claude finished the response
