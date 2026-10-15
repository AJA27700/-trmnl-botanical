import os
import json
import base64
import random
import requests

TRMNL_WEBHOOK_URL = os.environ.get("TRMNL_WEBHOOK_URL")
GEMINI_API_KEY = os.environ.get("AQ.Ab8RN6La5du55H_PpuRpzQHbifTJVeD8eScCxSDQNfEOIdeqng")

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
        "biome": "Coastal Coastal Bushveld",
        "realm": "Afrotropical",
        "status": "Least Concern",
        "description": "An iconic crane-like flower featuring vibrant orange sepals and vivid blue petals rising from a boat-shaped spathe.",
        "fun_fact": "It is pollinated by sunbirds that perch directly on the spathe; their weight pushes the petals open to coat their feet in pollen."
    },
    {
        "type": "FLOWER OF THE DAY",
        "name": "Jade Vine",
        "scientific_name": "Strongylodon macrobotrys",
        "family": "Fabaceae",
        "region": "Luzon, Philippines",
        "coords": "14°08'N, 121°11'E",
        "lat": 14.1,
        "lng": 121.2,
        "biome": "Tropical Lowland Rainforest",
        "realm": "Indo-Malayan",
        "status": "Critically Endangered",
        "description": "A woody climber with luminous claw-shaped flowers hanging in cascades up to 3 meters long.",
        "fun_fact": "Its rare turquoise hue reflects nighttime light to attract fruit bats who pollinate it upside-down."
    },
    {
        "type": "PLANT OF THE DAY",
        "name": "Dragon's Blood Tree",
        "scientific_name": "Dracaena cinnabari",
        "family": "Asparagaceae",
        "region": "Socotra Island, Yemen",
        "coords": "12°30'N, 53°55'E",
        "lat": 12.5,
        "lng": 53.9,
        "biome": "Arid Mountain Plateau",
        "realm": "Afrotropical",
        "status": "Vulnerable",
        "description": "An umbrella-shaped tree adapted to arid mountain plateaus that funnels mist directly to its roots.",
        "fun_fact": "It produces a dense red resin that Roman gladiators once used as a medicinal antiseptic and dye."
    }
]

specimen = None

# 1. Ask Gemini 2.5 Flash for the botanical data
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
          "family": "Botanical Family (e.g. Strelitziaceae)",
          "region": "City/Region, Country",
          "coords": "XX°XX'N, XX°XX'E",
          "lat": numeric latitude (float between -90 and 90),
          "lng": numeric longitude (float between -180 and 180),
          "biome": "Biome description (e.g. Coastal Bushveld)",
          "realm": "Biogeographic realm (e.g. Afrotropical)",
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

# 2. Map coordinates for the world map
try:
    lat = float(specimen.get("lat", 0.0))
    lng = float(specimen.get("lng", 0.0))
except (ValueError, TypeError):
    lat, lng = -33.7, 25.6

specimen["map_x"] = max(4.0, min(96.0, round(((lng + 180.0) / 360.0) * 100.0, 1)))
specimen["map_y"] = max(6.0, min(94.0, round(((90.0 - lat) / 180.0) * 100.0, 1)))

# 3. Generate ISOLATED AI image via Google Imagen 3 (Pure white background)
image_url = ""
if GEMINI_API_KEY:
    try:
        imagen_url = f"https://generativelanguage.googleapis.com/v1beta/models/imagen-3.0-generate-002:predict?key={GEMINI_API_KEY}"
        
        # Exact prompt structure to get an isolated plant on white background:
        img_prompt = (
            f"Studio product photography of a healthy {specimen.get('name')} ({specimen.get('scientific_name')}), "
            f"planted in a minimalist white ceramic pot, isolated on a completely pure solid white background, "
            f"centered composition, no shadows, no background clutter, crisp edges, bright even lighting."
        )

        img_payload = {
            "instances": [{"prompt": img_prompt}],
            "parameters": {
                "sampleCount": 1,
                "aspectRatio": "3:4"
            }
        }

        img_res = requests.post(imagen_url, headers={"Content-Type": "application/json"}, json=img_payload, timeout=30)
        
        if img_res.status_code == 200:
            predictions = img_res.json().get("predictions", [])
            if predictions and "bytesBase64Encoded" in predictions[0]:
                b64 = predictions[0]["bytesBase64Encoded"]
                image_url = f"data:image/jpeg;base64,{b64}"
                print("Generated isolated plant image via Imagen 3!")
        else:
            print(f"Imagen API note ({img_res.status_code}): {img_res.text}")
    except Exception as e:
        print(f"Imagen generation exception: {e}")

# Fallback: Free on-the-fly AI isolated image prompt
if not image_url:
    query = requests.utils.quote(f"isolated {specimen.get('name')} in white pot on pure white background, studio lighting, product photography")
    image_url = f"https://image.pollinations.ai/prompt/{query}?width=500&height=700&nologo=true"

specimen["image_url"] = image_url

# 4. Send to TRMNL Webhook
if TRMNL_WEBHOOK_URL:
    requests.post(
        TRMNL_WEBHOOK_URL,
        headers={"Content-Type": "application/json"},
        json={"merge_variables": {"specimen": specimen}},
        timeout=20
    )
    print("Sent to TRMNL successfully!")
