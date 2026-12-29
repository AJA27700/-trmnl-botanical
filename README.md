# Plant of the Day for TRMNL

A private TRMNL plugin that shows a different plant or flower every day. Each screen has a photo, a short description, a fun fact, and a world heatmap showing where the plant has been recorded.

![Full layout](preview.png)

## How it works

A GitHub Action runs shortly after midnight New York time. It picks today's plant from `plants.json` (146 flowers, trees, crops, succulents, carnivorous plants and oddities, shuffled so flowers, trees and crops mix through the year) and builds everything the display needs.

The photo comes from iNaturalist (Wikipedia as a fallback). The build uses the community's default photo unless it would lose more than 15% to cropping, skips photos whose license doesn't allow a modified copy, and crops it into a large 280×315 slot that fills the left column. It's then Atkinson-dithered at its exact display size so it stays crisp on 1-bit e-ink. Where the default photo showed only a part of the plant (a cone instead of the tree, leaves instead of the flower), the catalog pins a better one. The heatmap is built from GBIF's occurrence density tiles, which give real record counts at about 0.35° resolution. It's smoothed, log-scaled into four ink levels, and drawn over Natural Earth coastlines. Small ranges like Rafflesia or Welwitschia get circled so they don't disappear at this scale. Under the photo, a conservation scale shows the plant's global IUCN Red List category (Extinct, Extinct in the Wild, Critically Endangered, Endangered, Vulnerable, Near Threatened, Least Concern), from GBIF with iNaturalist as a fallback. Many garden and crop plants have never been assessed, and those show "Not evaluated by IUCN".

Twice a year, on Earth Day (April 22) and Remembrance Day for Lost Species (November 30), the screen shows a lost plant instead: the St Helena olive (extinct) or one of three plants that survive only in cultivation (Franklin tree, toromiro, Cooke's koki'o). These entries are marked `"extinct": true` in `plants.json` and never appear in the normal rotation.

The output (`today.json` plus PNGs) is published to GitHub Pages. TRMNL polls `today.json` and renders the Liquid markup in `trmnl/`. No API keys are needed anywhere.

## Setup

1. Push this folder to a public GitHub repo. It can replace the contents of your existing `-trmnl-botanical` repo.
2. In the repo, open Settings → Pages and set Source to "GitHub Actions".
3. Open the Actions tab, pick "Plant of the Day", and click "Run workflow". After about a minute, `https://<your-username>.github.io/<repo>/today.json` should load. For the existing repo that's `https://aja27700.github.io/-trmnl-botanical/today.json`.
4. In TRMNL, go to Plugins → Private Plugin → Add new. Set Strategy to Polling and paste the `today.json` URL as the Polling URL. A refresh rate of every 4 hours is plenty.
5. Click Edit Markup and paste each file from `trmnl/` into its matching tab (Full, Half Horizontal, Half Vertical, Quadrant). Save, then add the plugin to your playlist.

The full and half-vertical views show the description and the fun fact. The half-horizontal and quadrant views only have room for the fun fact.

## Day-to-day use

To show a specific plant, run the workflow manually and type a common or scientific name in the "plant" box. Tomorrow's scheduled run returns to the normal rotation.

To add plants, append entries to `plants.json` with `common`, `scientific`, `kind`, `description` and `fact`. Keep descriptions under about 115 characters and facts under about 165 so they fit every layout. If iNaturalist uses a different name than GBIF, add an `inat` field. To force a specific photo, add `photo` with an iNaturalist photo id from that taxon's photo list. If you leave out `description`, the build falls back to a trimmed Wikipedia summary. Run `python tools/check_catalog.py` afterwards to confirm every entry resolves on GBIF and has a photo.

To build and preview locally:

```
pip install -r requirements.txt python-liquid playwright
playwright install chromium
python build.py --out site --plant "Venus flytrap"
python tools/preview.py --site site --out previews
```

`previews/` then holds 1-bit screenshots of all four layouts, rendered with TRMNL's own framework CSS.

The time zone defaults to America/New_York; set the `PLANT_TZ` environment variable to change it.

GitHub pauses scheduled workflows after 60 days without repo activity. The workflow re-enables itself through the API on each scheduled run to prevent that. If it ever stops anyway, click "Enable workflow" in the Actions tab.

## Data and credits

Occurrence data comes from GBIF.org, and the map shows all georeferenced records, so cultivated and introduced plants show up alongside native ranges. Photos come from iNaturalist contributors under their stated licenses, and the credit line is shown on the full layout. Coastlines are Natural Earth (public domain) via the `world-atlas` package. The descriptions and fun facts were written for this project.
