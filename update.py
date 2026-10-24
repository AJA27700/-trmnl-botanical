import os
import json
import random
import urllib.parse
import requests

TRMNL_WEBHOOK_URL = os.environ.get("TRMNL_WEBHOOK_URL")
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY")

# Randomize region prompt so Gemini picks a brand-new plant every single run
BIODIVERSITY_HOTSPOTS = [
    "Madagascar", "Socotra Island", "Amazon Rainforest", "Andean Cloud Forest",
    "Borneo Rainforest", "Cape Floristic Region South Africa", "Namib Desert",
    "Mexican Chihuahuan Desert", "Australian Outback", "Japanese Alps",
    "Costa Rican Cloud Forest", "Philippine Archipelago", "Sumatran Jungle",
    "Canary Islands", "Patagonian Steppe", "Himalayan Foothills", "New Caledonia"
]

specimen = None

# 1. Ask Gemini 2.5 Flash for a plant/flower + a fun fact specifically about it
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
            # Handle case where Gemini wraps the object in a list [...]
            if isinstance(parsed, list) and len(parsed) > 0:
                parsed = parsed[0]
            if isinstance(parsed, dict) and parsed.get("scientific_name"):
                specimen = parsed
                print(f"Generated via Gemini: {specimen.get('name')} ({specimen.get('scientific_name')})")
        else:
            print(f"Gemini HTTP {res.status_code}: {res.text}")
    except Exception as e:
        print(f"Gemini error: {e}")

# Fallback if Gemini key is missing
if not specimen:
    specimen = {
        "type": "FLOWER OF THE DAY",
        "name": "Bird of Paradise",
        "scientific_name": "Strelitzia reginae",
        "family": "Strelitziaceae",
        "region": "Eastern Cape, South Africa",
        "coords": "33°43'S, 25°40'E",
        "biome": "Coastal Bushveld",
        "realm": "Afrotropical",
        "status": "Least Concern",
        "description": "An iconic crane-like flower with vibrant orange sepals and vivid blue petals rising from a boat-shaped spathe.",
        "fun_fact": "Sunbirds perch on the rigid spathe to drink nectar; their weight pushes the petals open to dust their feet with pollen."
    }

sci_name = specimen.get("scientific_name", "")

# 2. Get the GBIF Taxon Key for the Real World Distribution Heatmap
taxon_key = 2760970  # Default: Strelitzia reginae
try:
    gbif_url = f"https://api.gbif.org/v1/species/match?kingdom=Plantae&name={urllib.parse.quote(sci_name)}"
    gbif_res = requests.get(gbif_url, timeout=10).json()
    if gbif_res.get("usageKey"):
        taxon_key = gbif_res["usageKey"]
        print(f"Matched GBIF Taxon Key: {taxon_key}")
except Exception as e:
    print(f"GBIF lookup error: {e}")

specimen["taxon_key"] = taxon_key

# 3. Get a REAL Plant Photo from iNaturalist (Hosted on Amazon S3 - Never Blocked)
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
                print(f"Found iNaturalist photo: {image_url}")
                break
    except Exception as e:
        print(f"iNaturalist lookup error: {e}")

if not image_url:
    image_url = "https://images.unsplash.com/photo-1509316975850-ff9c5deb0cd9?w=500&q=80"

specimen["image_url"] = image_url

# 4. Send compact payload (< 1 KB) to TRMNL Webhook
if TRMNL_WEBHOOK_URL:
    webhook_body = {"merge_variables": {"specimen": specimen}}
    payload_size = len(json.dumps(webhook_body))
    print(f"Sending payload size: {payload_size} bytes (Limit is 2048 bytes)")

    trmnl_res = requests.post(
        TRMNL_WEBHOOK_URL,
        headers={"Content-Type": "application/json"},
        json=webhook_body,
        timeout=15
    )
    print(f"TRMNL Response: {trmnl_res.status_code} - {trmnl_res.text}")
