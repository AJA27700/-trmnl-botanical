import os
import json
import requests
from openai import OpenAI

# Groq uses the exact same OpenAI library, completely free:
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
    "fun_fact": "Max 120 chars incredible fun fact.",
    "image_url": "Direct link to a Wikimedia Commons botanical illustration or public domain image"
  }
}
"""

response = client.chat.completions.create(
    model="llama-3.3-70b-versatile",
    response_format={"type": "json_object"},
    messages=[{"role": "user", "content": prompt}]
)

data = json.loads(response.choices[0].message.content)

# Send to TRMNL
requests.post(
    TRMNL_WEBHOOK_URL,
    headers={"Content-Type": "application/json"},
    json={"merge_variables": data}
)
