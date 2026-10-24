import os
import json
import math
import random
import urllib.parse
import requests

TRMNL_WEBHOOK_URL = os.environ.get("TRMNL_WEBHOOK_URL")
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY")

BIODIVERSITY_HOTSPOTS = [
    "Madagascar", "Socotra Island", "Amazon Rainforest", "Andean Cloud Forest",
    "Borneo Rainforest", "Cape Floristic Region South Africa", "Namib Desert",
    "Mexican Chihuahuan Desert", "Australian Outback", "Japanese Alps",
    "Costa Rican Cloud Forest", "Philippine Archipelago", "Sumatran Jungle",
    "Canary Islands", "Patagonian Steppe", "Himalayan Foothills", "New Caledonia"
]

def robinson_xy(lat, lng):
    """Calibrated coordinate projection matching the uploaded Robinson world.svg"""
    x_scale = 1.0 - 0.38 * (abs(lat) / 90.0) ** 1.65
    x_pct = 47.4 + (lng / 360.0) * 98.5 * x_scale
    y_pct = ((83.6 - lat) / 139.6) * 100.0
    return round(max(3.0, min(97.0, x_pct)), 1), round(max(4.0, min(96.0, y_pct)), 1)

specimen = None

# 1. Ask Gemini 2.5 Flash for a plant/flower + native hotspots
if GEMINI_API_KEY:
    try:
        hotspot = random.choice(BIODIVERSITY_HOTSPOTS)
        url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key={GEMINI_API_KEY}"
        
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

        payload = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {
                "response_mime_type": "application/json",
                "temperature": 1.0
            }
        }

        res = requests.post(url, headers={"Content-Type": "application/json"}, json=payload, timeout=20)
        if res.status_code == 200:
            raw_text = res.json()["candidates"][0]["content"]["parts"][0]["text"]
            parsed = json.loads(raw_text)
            if isinstance(parsed, list) and len(parsed) > 0:
                parsed = parsed[0]
            if isinstance(parsed, dict) and parsed.get("scientific_name"):
                specimen = parsed
                print(f"Generated via Gemini: {specimen.get('name')} ({specimen.get('scientific_name')})")
    except Exception as e:
        print(f"Gemini error: {e}")

if not specimen:
    specimen = {
        "type": "FLOWER OF THE DAY",
        "name": "Bird of Paradise",
        "scientific_name": "Strelitzia reginae",
        "family": "Strelitziaceae",
        "region": "Eastern Cape, South Africa",
        "coords": "33°43'S, 25°40'E",
        "lat": -33.7,
        "lng": 25.6,
        "biome": "Coastal Bushveld",
        "realm": "Afrotropical",
        "status": "Least Concern",
        "description": "An iconic crane-like flower with vibrant orange sepals and vivid blue petals rising from a boat-shaped spathe.",
        "fun_fact": "Sunbirds perch on the rigid spathe to drink nectar; their weight pushes the petals open to dust their feet with pollen."
    }

sci_name = specimen.get("scientific_name", "")

# 2. Build Graduated Heatmap Circles (Varying Size & Opacity from Real GBIF Sightings)
raw_coords = []
try:
    gbif_match = requests.get(
        f"https://api.gbif.org/v1/species/match?kingdom=Plantae&name={urllib.parse.quote(sci_name)}",
        timeout=10
    ).json()
    taxon_key = gbif_match.get("usageKey")
    if taxon_key:
        occ_res = requests.get(
            f"https://api.gbif.org/v1/occurrence/search?taxonKey={taxon_key}&hasCoordinate=true&limit=150",
            timeout=10
        ).json()
        for rec in occ_res.get("results", []):
            lat = rec.get("decimalLatitude")
            lng = rec.get("decimalLongitude")
            if lat is not None and lng is not None and -56 <= lat <= 83:
                raw_coords.append((float(lat), float(lng)))
except Exception as e:
    print(f"GBIF occurrence lookup error: {e}")

# Fallback to primary coordinates if GBIF has no coordinate records
if not raw_coords:
    try:
        base_lat = float(specimen.get("lat", -33.7))
        base_lng = float(specimen.get("lng", 25.6))
    except (ValueError, TypeError):
        base_lat, base_lng = -33.7, 25.6
    raw_coords = [(base_lat, base_lng)] * 10 + [(base_lat + 2.5, base_lng - 2.0)] * 4

# Cluster sightings into regional cells and compute circle size & opacity
clusters = {}
for lat, lng in raw_coords:
    key = (round(lat / 8.0) * 8.0, round(lng / 8.0) * 8.0)
    if key not in clusters:
        clusters[key] = {"lats": [], "lngs": [], "count": 0}
    clusters[key]["lats"].append(lat)
    clusters[key]["lngs"].append(lng)
    clusters[key]["count"] += 1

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
    # Add outer soft halo around the primary native range
    if idx == 0:
        circles.append({"x": x, "y": y, "s": int(size * 1.65), "o": 0.22})
    circles.append({"x": x, "y": y, "s": size, "o": opacity})

specimen["circles"] = circles
specimen.pop("lat", None)
specimen.pop("lng", None)

# 3. Get Real Plant Photo from iNaturalist (Amazon S3)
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
    except Exception:
        pass

if not image_url:
    image_url = "https://images.unsplash.com/photo-1509316975850-ff9c5deb0cd9?w=500&q=80"

specimen["image_url"] = image_url

# 4. Send compact payload (~950 bytes) to TRMNL Webhook
if TRMNL_WEBHOOK_URL:
    webhook_body = {"merge_variables": {"specimen": specimen}}
    print(f"Payload size: {len(json.dumps(webhook_body))} bytes")
    trmnl_res = requests.post(
        TRMNL_WEBHOOK_URL,
        headers={"Content-Type": "application/json"},
        json=webhook_body,
        timeout=15
    )
    print(f"TRMNL Response: {trmnl_res.status_code} - {trmnl_res.text}")
