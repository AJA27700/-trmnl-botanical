import os
import json
import urllib.parse
import requests
from openai import OpenAI

# 1. Connect to Google Gemini using its free OpenAI-compatible endpoint
client = OpenAI(
    base_url="https://generativelanguage.googleapis.com/v1beta/openai/",
    api_key=os.environ.get("GEMINI_API_KEY")
)
TRMNL_WEBHOOK_URL = os.environ.get("TRMNL_WEBHOOK_URL")

prompt = """
Pick 1 unusual wild flower OR strange plant from somewhere in the world.
Respond ONLY with valid JSON in this exact structure:
{
  "specimen": {
    "type": "FLOWER OF THE DAY or PLANT OF THE DAY",
    "name": "Common Name",
    "scientific_name": "Binomial Name",
    "region": "City/Region, Country",
    "coords": "XX°XX'N, XX°XX'E",
    "status": "Conservation Status",
    "description": "Max 140 chars description.",
    "fun_fact": "Max 120 chars incredible fun fact."
  }
}
"""

response = client.chat.completions.create(
    model="gemini-1.5-flash",
    response_format={"type": "json_object"},
    messages=[{"role": "user", "content": prompt}]
)

data = json.loads(response.choices[0].message.content)
specimen = data.get("specimen", {})

# 2. Look up real photo on Wikipedia
fallback_img = "https://images.unsplash.com/photo-1509316975850-ff9c5deb0cd9?w=500&auto=format&fit=crop&q=80"
image_url = ""

for query in [specimen.get("scientific_name"), specimen.get("name")]:
    if not query:
        continue
    try:
        clean_title = urllib.parse.quote(query.strip().replace(" ", "_"))
        wiki_url = f"https://en.wikipedia.org/api/rest_v1/page/summary/{clean_title}"
        res = requests.get(wiki_url, headers={"User-Agent": "TRMNLBotanical/1.0"})
        if res.status_code == 200:
            thumb = res.json().get("thumbnail", {}).get("source")
            if thumb:
                safe_thumb = urllib.parse.quote_plus(thumb)
                image_url = f"https://wsrv.nl/?url={safe_thumb}&w=500&output=png"
                break
    except Exception:
        pass

data["specimen"]["image_url"] = image_url if image_url else fallback_img

# 3. Send to TRMNL Webhook
res = requests.post(
    TRMNL_WEBHOOK_URL,
    headers={"Content-Type": "application/json"},
    json={"merge_variables": data}
)

print(f"TRMNL Status: {res.status_code}")
