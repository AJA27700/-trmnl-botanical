#!/usr/bin/env python3
"""Render the TRMNL layouts locally with TRMNL's own framework CSS/JS.

  pip install python-liquid playwright && playwright install chromium
  python tools/preview.py --site site --out previews

Wraps each trmnl/*.liquid the way the platform does (screen > view > your markup),
fills it from site/today.json, screenshots at device size and saves a 1-bit PNG.
"""
import argparse
import json
from pathlib import Path

import liquid
from PIL import Image
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
CSS = "https://usetrmnl.com/css/latest/plugins.css"
JS = "https://usetrmnl.com/js/latest/plugins.js"

# layout -> (mashup class, view class, how many copies) ; all on an 800x480 OG screen
SCREENS = {
    "full": (None, "view--full", 1),
    "half_horizontal": ("mashup--1Tx1B", "view--half_horizontal", 2),
    "half_vertical": ("mashup--1Lx1R", "view--half_vertical", 2),
    "quadrant": ("mashup--2x2", "view--quadrant", 4),
}


def page(body: str, site: Path, css: str, js: str) -> str:
    return f"""<!doctype html><html><head><meta charset="utf-8">
<base href="{site.resolve().as_uri()}/">
<link rel="stylesheet" href="{css}"><script src="{js}"></script></head>
<body class="environment trmnl"><div class="screen screen--og screen--1bit">{body}</div></body></html>"""


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--site", default="site", type=Path)
    ap.add_argument("--out", default="previews", type=Path)
    ap.add_argument("--css", default=CSS)
    ap.add_argument("--js", default=JS)
    a = ap.parse_args()
    data = json.loads((a.site / "today.json").read_text())
    a.out.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        b = p.chromium.launch()
        pg = b.new_page(viewport={"width": 800, "height": 480})
        for name, (mashup, view, n) in SCREENS.items():
            markup = liquid.parse((ROOT / "trmnl" / f"{name}.liquid").read_text()).render(data)
            views = "".join(f'<div class="view {view}">{markup}</div>' for _ in range(n))
            body = f'<div class="mashup {mashup}">{views}</div>' if mashup else views
            html_path = a.out / f"{name}.html"
            html_path.write_text(page(body, a.site, a.css, a.js))
            pg.goto(html_path.resolve().as_uri())
            pg.wait_for_load_state("networkidle")
            pg.wait_for_timeout(300)
            # Report any element that overflows its view, and the layout box size
            info = pg.evaluate("""() => {
              const v = document.querySelector('.view'), l = v.querySelector('.layout');
              const vb = v.getBoundingClientRect(), lb = l.getBoundingClientRect();
              const over = [...l.querySelectorAll('*')].filter(e => {
                const r = e.getBoundingClientRect();
                return r.width && (r.right > lb.right + 0.5 || r.bottom > lb.bottom + 0.5);
              }).map(e => e.className || e.tagName);
              const imgs = [...l.querySelectorAll('img')].map(i => [i.getAttribute('src').split('/').pop().split('?')[0], i.naturalWidth, i.naturalHeight, Math.round(i.getBoundingClientRect().width), Math.round(i.getBoundingClientRect().height)]);
              const clipped = [...l.querySelectorAll('p')].filter(e => e.scrollHeight > e.clientHeight + 1 && getComputedStyle(e).webkitLineClamp === 'none').map(e => e.className);
              const hit = (a, b) => a.bottom > b.top + 0.5 && b.bottom > a.top + 0.5 && a.right > b.left + 0.5 && b.right > a.left + 0.5;
              const overlap = [...l.querySelectorAll('*')].some(par => {
                const kids = [...par.children].filter(k => getComputedStyle(k).position === 'static').map(k => k.getBoundingClientRect()).filter(r => r.width && r.height);
                return kids.some((a, i) => kids.slice(i + 1).some(b => hit(a, b)));
              });
              return {view: [vb.width, vb.height], layout: [lb.width, lb.height], overflow: over, clipped, overlap, imgs};
            }""")
            print(name, json.dumps(info))
            shot = a.out / f"{name}.png"
            pg.screenshot(path=str(shot))
            Image.open(shot).convert("L").point(lambda v: 255 if v >= 128 else 0).convert("1").save(shot)
        b.close()


if __name__ == "__main__":
    main()
