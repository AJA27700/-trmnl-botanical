import os
import json
import requests
from openai import OpenAI

client = OpenAI(
    base_url="https://api.groq.com/openai/v1",
    api_key=os.environ.get("GROQ_API_KEY")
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
    model="llama-3.3-70b-versatile",
    response_format={"type": "json_object"},
    messages=[{"role": "user", "content": prompt}]
)

data = json.loads(response.choices[0].message.content)
specimen = data.get("specimen", {})

# Automatically fetch the REAL photo from Wikipedia
image_url = ""
for search_term in [specimen.get("scientific_name"), specimen.get("name")]:
    if not search_term:
        continue
    try:
        wiki_url = f"https://en.wikipedia.org/api/rest_v1/page/summary/{search_term.replace(' ', '_')}"
        res = requests.get(wiki_url, headers={"User-Agent": "TRMNLBotanical/1.0"})
        if res.status_code == 200:
            thumb = res.json().get("thumbnail", {}).get("source")
            if thumb:
                # Proxy through wsrv.nl so Wikipedia doesn't block TRMNL
                image_url = f"https://wsrv.nl/?url={thumb}&w=400&output=png"
                break
    except Exception:
        pass

# Fallback illustration if Wikipedia doesn't have an image
if not image_url:
    image_url = "https://wsrv.nl/?url=https://upload.wikimedia.org/wikipedia/commons/thumb/d/d7/Strongylodon_macrobotrys_Blanco2.256.png/400px-Strongylodon_macrobotrys_Blanco2.256.png&w=400&output=png"

data["specimen"]["image_url"] = image_url

# Send to TRMNL
requests.post(
    TRMNL_WEBHOOK_URL,
    headers={"Content-Type": "application/json"},
    json={"merge_variables": data}
)
