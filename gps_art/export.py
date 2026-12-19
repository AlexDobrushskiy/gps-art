"""GPX files, route stats and a self-contained HTML page (SVG maps, light/dark)."""
import html
import json
import logging
import math
import time
import urllib.request

import numpy as np

from .router import sample

log = logging.getLogger(__name__)
COBBLE = {"sett", "paving_stones", "cobblestone", "unhewn_cobblestone", "stone"}


def gpx(name: str, pts: list[tuple[float, float]]) -> str:
    body = "\n".join(f'<trkpt lat="{a:.6f}" lon="{b:.6f}"/>' for a, b in pts)
    return ('<?xml version="1.0" encoding="UTF-8"?>\n'
            '<gpx version="1.1" creator="gps-art" xmlns="http://www.topografix.com/GPX/1/1">\n'
            f"<metadata><name>{html.escape(name)}</name></metadata>\n"
            f"<trk><name>{html.escape(name)}</name><trkseg>\n{body}\n</trkseg></trk></gpx>\n")


def stats(G, path) -> dict:
    L = cob = steps = 0.0
    for a, b in zip(path[:-1], path[1:]):
        d = G[a][b]
        L += d["length"]
        cob += d["length"] if d.get("surface") in COBBLE else 0
        steps += d["length"] if d["hw"] == "steps" else 0
    return dict(len_km=round(L / 1000, 1), cobble_pct=round(100 * cob / L), steps_m=round(steps))


def elevation_gain(latlon: list[tuple[float, float]]) -> int | None:
    """Open-Meteo DEM (90 m; overestimates in cities). Rate-limited: backs off on 429."""
    el = []
    for k in range(0, len(latlon), 100):
        ch = latlon[k:k + 100]
        url = ("https://api.open-meteo.com/v1/elevation?latitude=" + ",".join(f"{a:.5f}" for a, _ in ch)
               + "&longitude=" + ",".join(f"{b:.5f}" for _, b in ch))
        for attempt in range(8):
            try:
                with urllib.request.urlopen(url, timeout=30) as r:
                    el += json.load(r)["elevation"]
                break
            except Exception:  # noqa: BLE001 — 429s and timeouts, retry with backoff
                time.sleep(10 * (attempt + 1))
        else:
            log.warning("elevation lookup failed")
            return None
        time.sleep(2)
    dz = np.diff(el)
    return int(round(float(dz[dz > 0].sum())))


def svg(G, route_xy: np.ndarray, targets: list[np.ndarray], home_xy) -> str:
    allp = np.vstack([route_xy] + targets)
    lo, hi = allp.min(0) - 180, allp.max(0) + 180
    W, H = hi - lo
    S = 1000 / W

    def f(x, y):
        return f"{(x - lo[0]) * S:.1f},{(hi[1] - y) * S:.1f}"

    def fx(x, y):
        return (x - lo[0]) * S, (hi[1] - y) * S

    d = []
    for a, b, e in G.edges(data=True):
        if e["hw"] == "link":
            continue
        x1, y1, x2, y2 = G.nodes[a]["x"], G.nodes[a]["y"], G.nodes[b]["x"], G.nodes[b]["y"]
        if (lo[0] < x1 < hi[0] and lo[1] < y1 < hi[1]) or (lo[0] < x2 < hi[0] and lo[1] < y2 < hi[1]):
            d.append(f"M{f(x1, y1)}L{f(x2, y2)}")
    T = route_xy
    route = "M" + " L".join(f(x, y) for x, y in T[::2]) + " L" + f(*T[-1])
    tgt = "".join("M" + " L".join(f(x, y) for x, y in t) for t in targets)
    cum = np.r_[0, np.cumsum(np.hypot(*np.diff(T, axis=0).T))]
    marks = ""
    for k in range(2, int(cum[-1] / 1000) + 1, 2):
        x, y = fx(*T[np.searchsorted(cum, k * 1000)])
        marks += f'<g class="km"><circle cx="{x:.1f}" cy="{y:.1f}" r="9"/><text x="{x:.1f}" y="{y + 4:.1f}">{k}</text></g>'
    arrows = ""
    for k in np.arange(500, cum[-1], 1000):
        i = int(np.searchsorted(cum, k))
        j = min(i + 3, len(T) - 1)
        ang = math.degrees(math.atan2(-(T[j][1] - T[i][1]), T[j][0] - T[i][0]))
        x, y = fx(*T[i])
        arrows += f'<path class="arr" d="M-8,-8 L6,0 L-8,8" transform="translate({x:.1f},{y:.1f}) rotate({ang:.0f})"/>'
    sx, sy = fx(*T[0])
    sb = 500 * S
    return (f'<svg viewBox="0 0 1000 {H * S:.0f}" role="img">'
            f'<path class="streets" d="{"".join(d)}"/><path class="target" d="{tgt}"/>'
            f'<path class="route" d="{route}"/>{arrows}{marks}'
            f'<g class="pin"><circle cx="{sx:.1f}" cy="{sy:.1f}" r="15"/><text x="{sx:.1f}" y="{sy + 4.5:.1f}">S/F</text></g>'
            f'<g class="scale"><path d="M{1000 - sb - 20:.1f},{H * S - 20:.1f} h{sb:.1f}"/>'
            f'<text x="{1000 - sb / 2 - 20:.1f}" y="{H * S - 28:.1f}">500 m</text></g></svg>')


CSS = """:root{--bg:#f6f4ef;--card:#fff;--ink:#1d1d1b;--mute:#6b6a65;--street:#d9d6cf;--route:#e4572e;--target:#2f6fde;--line:#e7e3da;--pin:#1d1d1b;--pinink:#fff}
:root[data-theme="dark"]{--bg:#141414;--card:#1e1e1e;--ink:#ecebe6;--mute:#9a9891;--street:#3a3936;--route:#ff7a4d;--target:#6b9cff;--line:#2c2b29;--pin:#ecebe6;--pinink:#141414}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.5 -apple-system,system-ui,sans-serif}
main{max-width:980px;margin:0 auto;padding:28px 18px 60px}h1{font-size:28px;margin:0 0 4px}.sub{color:var(--mute);margin:0 0 24px}
.card{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:18px;margin:0 0 22px}h2{font-size:20px;margin:0 0 2px}
.stats{display:flex;flex-wrap:wrap;gap:6px 22px;margin:10px 0 12px;color:var(--mute);font-size:14px}.stats b{color:var(--ink);font-size:18px}
svg{width:100%;height:auto;display:block;border-radius:10px;background:var(--bg)}
.streets{stroke:var(--street);stroke-width:1;fill:none}.target{stroke:var(--target);stroke-width:1.6;stroke-dasharray:6 6;fill:none;opacity:.55}
.route{stroke:var(--route);stroke-width:4.5;fill:none;stroke-linejoin:round;stroke-linecap:round}
.arr{fill:none;stroke:var(--ink);stroke-width:2.6;stroke-linecap:round;stroke-linejoin:round}
.km circle{fill:var(--card);stroke:var(--route);stroke-width:2}.km text{font-size:11px;font-weight:700;text-anchor:middle;fill:var(--ink)}
.pin circle{fill:var(--pin)}.pin text{fill:var(--pinink);font-size:13px;font-weight:700;text-anchor:middle}
.scale path{stroke:var(--ink);stroke-width:2.5}.scale text{fill:var(--ink);font-size:12px;text-anchor:middle}
a{color:var(--target)}code{font-size:13px;background:var(--bg);padding:1px 5px;border-radius:4px}"""


def page(number: str, cards: list[dict]) -> str:
    body = ""
    for c in cards:
        gain = f'<span><b>~{c["gain_m"]} m</b> climb (DEM)</span>' if c.get("gain_m") is not None else ""
        body += (f'<section class="card"><h2>{html.escape(c["title"])}, {c["len_km"]:.1f} km</h2>'
                 f'<div class="stats"><span><b>{c["len_km"]:.1f} km</b> track</span>'
                 f'<span><b>{c["H_km"]:.1f} km</b> digit height</span>{gain}'
                 f'<span><b>~{c["cobble_pct"]}%</b> cobbles/sett</span>'
                 f'<span><b>{c["home_off_m"]} m</b> from home to start</span></div>{c["svg"]}'
                 f'<p>GPX: <code>{html.escape(c["gpx"])}</code> · <a href="https://www.google.com/maps/search/?api=1&query='
                 f'{c["start"][0]},{c["start"][1]}">start on map</a></p></section>')
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width,initial-scale=1"><title>{number} — GPS-art route</title>'
            f'<style>{CSS}</style></head><body><main><h1>{number} — GPS-art route</h1>'
            f'<p class="sub">Bold outline digits through real streets. Start and finish at home; follow the arrows. '
            f'Bridges between digits are run out and back. Dashed line = ideal shape, circles = km.</p>'
            f'{body}</main></body></html>')


def track_points(router, path, proj) -> tuple[np.ndarray, list[tuple[float, float]]]:
    xy = sample(router.coords(path), 8)
    return xy, [proj.ll(x, y) for x, y in xy]
