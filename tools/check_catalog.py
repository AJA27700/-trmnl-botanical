#!/usr/bin/env python3
"""Check every plants.json entry resolves on GBIF (with records) and has an iNaturalist photo."""
import sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import build

bad = 0
for i, p in enumerate(build.load_plants()):
    try:
        m = build.gbif_match(p["scientific"])
        n = build.get("https://api.gbif.org/v1/occurrence/search",
                      params={"taxonKey": m["key"], "limit": 0, "hasCoordinate": "true"}).json()["count"]
        res = build.get("https://api.inaturalist.org/v1/taxa",
                        params={"q": p.get("inat", p["scientific"]), "is_active": "true", "per_page": 5}).json()["results"]
        exact = [t for t in res if build.norm(t["name"]) == build.norm(p.get("inat", p["scientific"])) and t.get("default_photo")]
        note = "" if exact else "  <- no exact iNat photo match (falls back)"
        if n < 20 or not exact:
            bad += 1
        print(f"{i:3d} {p['scientific']:32s} gbif={m['key']:<9} {m['rank']:8s} geo-records={n:<9} {note}")
    except Exception as e:
        bad += 1
        print(f"{i:3d} {p['scientific']:32s} ERROR {e}")
    time.sleep(0.6)
print("problems:", bad)
