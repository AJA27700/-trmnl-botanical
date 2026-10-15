import os
import json
import random
import urllib.parse
import requests

TRMNL_WEBHOOK_URL = os.environ.get("TRMNL_WEBHOOK_URL")
GEMINI_API_KEY = os.environ.get("AQ.Ab8RN6La5du55H_PpuRpzQHbifTJVeD8eScCxSDQNfEOIdeqng")

# Built-in curated backup in case Google API ever limits or fails
CURATED_SPECIMENS = [
    {
        "type": "FLOWER OF THE DAY",
        "name": "Jade Vine",
        "scientific_name": "Strongylodon macrobotrys",
        "region": "Luzon Rainforests, Philippines",
        "coords": "14°08'N, 121°11'E",
        "status": "Critically Endangered",
        "description": "A woody climber with luminous claw-shaped flowers hanging in cascades up to 3 meters long.",
        "fun_fact": "Its rare turquoise hue reflects nighttime light to attract fruit bats who pollinate it upside-down."
    },
    {
        "type": "PLANT OF THE DAY",
        "name": "Welwitschia",
        "scientific_name": "Welwitschia mirabilis",
        "region": "Namib Desert, Namibia",
        "coords": "20°26'S, 13°32'E",
        "status": "Protected Living Fossil",
        "description": "An ancient gymnosperm that grows only two lifelong leaves, frayed into ribbons by desert gales.",
        "fun_fact": "Specimens can live over 2,000 years, surviving purely on morning ocean fog rather than rain."
    },
    {
        "type": "FLOWER OF THE DAY",
        "name": "Queen of the Night",
        "scientific_name": "Epiphyllum oxypetalum",
        "region": "Chihuahuan Desert, Mexico",
        "coords": "28°38'N, 106°05'W",
        "status": "Native Wildflower",
        "description": "A nocturnal cactus flower that opens for only a single night each year, releasing a sweet vanilla perfume.",
        "fun_fact": "Its blooms synchronize across desert colonies to maximize nighttime hawk-moth pollination."
    },
    {
        "type": "PLANT OF THE DAY",
        "name": "Dragon's Blood Tree",
        "scientific_name": "Dracaena cinnabari",
        "region": "Socotra Island, Yemen",
        "coords": "12°30'N, 53°55'E",
        "status": "Vulnerable",
        "description": "An umbrella-shaped tree adapted to arid mountain plateaus that funnels mist directly to its roots.",
        "fun_fact": "It produces a dense red resin that Roman gladiators once used as a medicinal antiseptic and dye."
    }
]

specimen = None

# 1. Ask Gemini 2.5 Flash via native v1beta REST API
if GEMINI_API_KEY:
    try:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key={GEMINI_API_KEY}"
        
        prompt = """
        Pick 1 unusual wild flower OR strange plant from somewhere in the world.
        Respond ONLY with a valid JSON object in this exact schema:
        {
          "type": "FLOWER OF THE DAY or PLANT OF THE DAY",
          "name": "Common Name",
          "scientific_name": "Binomial Name",
          "region": "Region, Country",
          "coords": "XX°XX'N, XX°XX'E",
          "status": "Conservation Status",
          "description": "Max 140 chars description.",
          "fun_fact": "Max 120 chars incredible fun fact."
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
            print(f"Generated via Gemini 2.5 Flash: {specimen.get('name')}")
        else:
            print(f"Gemini API returned status {res.status_code}: {res.text}")
    except Exception as e:
        print(f"Gemini call exception: {e}")

# Fallback if Gemini fails
if not specimen or not specimen.get("name"):
    print("Using curated botanical archive fallback.")
    specimen = random.choice(CURATED_SPECIMENS)

# 2. Fetch real Wikipedia photo
fallback_img = "https://images.unsplash.com/photo-1509316975850-ff9c5deb0cd9?w=500&auto=format&fit=crop&q=80"
image_url = ""

for query in [specimen.get("scientific_name"), specimen.get("name")]:
    if not query:
        continue
    try:
        clean_title = urllib.parse.quote(query.strip().replace(" ", "_"))
        wiki_url = f"https://en.wikipedia.org/api/rest_v1/page/summary/{clean_title}"
        wiki_res = requests.get(wiki_url, headers={"User-Agent": "TRMNLBotanical/1.0"}, timeout=10)
        if wiki_res.status_code == 200:
            thumb = wiki_res.json().get("thumbnail", {}).get("source")
            if thumb:
                safe_thumb = urllib.parse.quote_plus(thumb)
                image_url = f"https://wsrv.nl/?url={safe_thumb}&w=500&output=png"
                break
    except Exception:
        pass

specimen["image_url"] = image_url if image_url else fallback_img

# 3. Send payload to TRMNL Webhook
if TRMNL_WEBHOOK_URL:
    final_payload = {"merge_variables": {"specimen": specimen}}
    trmnl_res = requests.post(
        TRMNL_WEBHOOK_URL,
        headers={"Content-Type": "application/json"},
        json=final_payload,
        timeout=15
    )
    print(f"TRMNL Webhook Response: {trmnl_res.status_code}")
else:
    print("Error: TRMNL_WEBHOOK_URL is missing!")
