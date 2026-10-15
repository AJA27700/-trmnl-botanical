import os
import json
import base64
import random
import requests

TRMNL_WEBHOOK_URL = os.environ.get("TRMNL_WEBHOOK_URL")
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY")

CURATED_SPECIMENS = [
    {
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
        "description": "An iconic crane-like flower featuring vibrant orange sepals and vivid blue petals rising from a boat-shaped spathe.",
        "fun_fact": "It is pollinated by sunbirds that perch directly on the spathe; their weight pushes the petals open to coat their feet in pollen."
    },
    {
        "type": "PLANT OF THE DAY",
        "name": "Welwitschia",
        "scientific_name": "Welwitschia mirabilis",
        "family": "Welwitschiaceae",
        "region": "Namib Desert, Namibia",
        "coords": "20°26'S, 13°32'E",
        "lat": -20.4,
        "lng": 13.5,
        "biome": "Hyper-Arid Fog Desert",
        "realm": "Afrotropical",
        "status": "Protected Living Fossil",
        "description": "An ancient gymnosperm that grows only two lifelong leaves, frayed into ribbons by desert gales.",
        "fun_fact": "Specimens can live over 2,000 years, surviving purely on morning ocean fog rather than rain."
    }
]

specimen = None

# 1. Ask Gemini 2.5 Flash for botanical data
if GEMINI_API_KEY:
    try:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key={GEMINI_API_KEY}"
        
        prompt = """
        Pick 1 famous wild flower OR striking potted/botanical plant from around the world.
        Respond ONLY with a valid JSON object in this exact schema:
        {
          "type": "FLOWER OF THE DAY or PLANT OF THE DAY",
          "name": "Common Name",
          "scientific_name": "Binomial Name",
          "family": "Botanical Family",
          "region": "City/Region, Country",
          "coords": "XX°XX'N, XX°XX'E",
          "lat": numeric latitude (float between -90 and 90),
          "lng": numeric longitude (float between -180 and 180),
          "biome": "Biome description",
          "realm": "Biogeographic realm",
          "status": "Conservation Status",
          "description": "Max 150 chars description.",
          "fun_fact": "Max 130 chars incredible fun fact."
        }
        """

        payload = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"response_mime_type": "application/json"}
        }

        res = requests.post(url, headers={"Content-Type": "application/json"}, json=payload, timeout=20)
        if res.status_code == 200:
            result_text = res.json()["candidates"][0]["content"]["parts"][0]["text"]
            specimen = json.loads(result_text)
            print(f"Generated text for: {specimen.get('name')}")
    except Exception as e:
        print(f"Gemini text exception: {e}")

if not specimen or not specimen.get("name"):
    specimen = random.choice(CURATED_SPECIMENS)

# 2. Calculate coordinate position for the map pin
try:
    lat = float(specimen.get("lat", 0.0))
    lng = float(specimen.get("lng", 0.0))
except (ValueError, TypeError):
    lat, lng = -20.4, 13.5

specimen["map_x"] = max(4.0, min(96.0, round(((lng + 180.0) / 360.0) * 100.0, 1)))
specimen["map_y"] = max(6.0, min(94.0, round(((90.0 - lat) / 180.0) * 100.0, 1)))

# 3. Read YOUR uploaded world map file directly from GitHub
map_data = ""
if os.path.exists("world_map.png"):
    with open("world_map.png", "rb") as f:
        map_data = f"data:image/png;base64,{base64.b64encode(f.read()).decode('utf-8')}"
    print("Loaded world_map.png from repository!")
elif os.path.exists("world_map.svg"):
    with open("world_map.svg", "rb") as f:
        map_data = f"data:image/svg+xml;base64,{base64.b64encode(f.read()).decode('utf-8')}"
    print("Loaded world_map.svg from repository!")
else:
    print("Notice: world_map.png not found in repository root yet.")

specimen["map_image"] = map_data

# 4. Generate clean isolated plant image via Imagen 3
image_url = ""
if GEMINI_API_KEY:
    try:
        imagen_url = f"https://generativelanguage.googleapis.com/v1beta/models/imagen-3.0-generate-002:predict?key={GEMINI_API_KEY}"
        img_prompt = (
            f"Studio product photography of a healthy {specimen.get('name')} ({specimen.get('scientific_name')}), "
            f"planted in a minimalist white ceramic pot, isolated on a completely pure solid white background, "
            f"centered composition, no shadows, no background clutter, crisp edges, bright even lighting."
        )
        img_payload = {
            "instances": [{"prompt": img_prompt}],
            "parameters": {"sampleCount": 1, "aspectRatio": "3:4"}
        }
        img_res = requests.post(imagen_url, headers={"Content-Type": "application/json"}, json=img_payload, timeout=30)
        if img_res.status_code == 200:
            predictions = img_res.json().get("predictions", [])
            if predictions and "bytesBase64Encoded" in predictions[0]:
                image_url = f"data:image/jpeg;base64,{predictions[0]['bytesBase64Encoded']}"
                print("Generated plant image via Imagen 3!")
    except Exception as e:
        print(f"Imagen exception: {e}")

if not image_url:
    fallback = "https://images.unsplash.com/photo-1509316975850-ff9c5deb0cd9?w=500&auto=format&fit=crop&q=80"
    image_url = fallback

specimen["image_url"] = image_url

# 5. Send everything to TRMNL Webhook
if TRMNL_WEBHOOK_URL:
    requests.post(
        TRMNL_WEBHOOK_URL,
        headers={"Content-Type": "application/json"},
        json={"merge_variables": {"specimen": specimen}},
        timeout=20
    )
    print("Sent payload to TRMNL successfully!")
