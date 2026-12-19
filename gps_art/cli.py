import json
import logging
import math
import os
import pickle
from multiprocessing import Pool
from pathlib import Path

import click
import numpy as np

from . import export, fit, osm
from .geo import Proj
from .glyphs import Number
from .router import Router, compose

CACHE = Path.home() / ".cache" / "gps-art"
_W: dict = {}


def _init(graph_file, dist_file, text, half):
    _W["G"] = pickle.loads(Path(graph_file).read_bytes())
    _W["router"] = Router(_W["G"])
    _W["dist"] = np.load(dist_file, mmap_mode="r")
    _W["num"] = Number(text)
    _W["half"] = half


def _search(args):
    H, radius, top = args
    return fit.coarse_search(_W["num"], _W["dist"], _W["half"], [H], radius, top)


def _opt(args):
    start, seed, hmin, hmax = args
    return fit.optimise(_W["num"], _W["router"], start, seed, hmin, hmax)


@click.command()
@click.argument("number")
@click.option("--home", required=True, envvar="GPS_ART_HOME", help="lat,lon of start/finish (or env GPS_ART_HOME)")
@click.option("--radius-km", default=3.8, show_default=True, help="max distance of the number's centre from home")
@click.option("--heights-km", default="1.2,1.5,1.8,2.1", show_default=True, help="digit heights to try")
@click.option("--variants", default=3, show_default=True)
@click.option("--candidates", default=16, show_default=True, help="placements refined in detail")
@click.option("--max-km", type=float, default=None, help="drop variants longer than this")
@click.option("--elevation/--no-elevation", default=True, show_default=True)
@click.option("--workers", default=min(8, os.cpu_count() or 1), show_default=True)
@click.option("--out", "out_dir", type=click.Path(path_type=Path), default=None, help="default ./gps-art-<number>")
def main(number, home, radius_km, heights_km, variants, candidates, max_km, elevation, workers, out_dir):
    """Generate GPS-art running routes that draw NUMBER (bold outline digits) through real streets."""
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    if not number.isdigit():
        raise click.BadParameter("digits 0-9 only", param_hint="NUMBER")
    num = Number(number)
    lat, lon = (float(v) for v in home.split(","))
    heights = [float(h) * 1000 for h in heights_km.split(",")]
    radius = radius_km * 1000
    need = radius + max(heights) * (num.width + 0.4) / 2 + 400
    half = max(7000, math.ceil(need / 1000) * 1000)  # one cached network serves most numbers
    out_dir = out_dir or Path(f"gps-art-{number}")
    out_dir.mkdir(parents=True, exist_ok=True)

    G = osm.load(lat, lon, int(half), CACHE)
    graph_file = CACHE / f"graph_{lat:.4f}_{lon:.4f}_{int(half)}.pkl"
    dist_file = CACHE / f"dist_{lat:.4f}_{lon:.4f}_{int(half)}.npy"
    if not dist_file.exists():
        click.echo("building street-orientation rasters…")
        np.save(dist_file, fit.orientation_rasters(G, half))

    with Pool(workers, initializer=_init, initargs=(str(graph_file), str(dist_file), number, half)) as pool:
        click.echo(f"coarse search: {len(heights)} heights…")
        found = [c for part in pool.map(_search, [(H, radius, candidates) for H in heights]) for c in part]
        found.sort()
        starts = []
        for c in found:
            if all(math.hypot(c[3] - s[3], c[4] - s[4]) > 400 or abs(c[1] - s[1]) > 250 for s in starts):
                starts.append(c)
        starts = starts[:candidates]
        click.echo(f"optimising {len(starts)} placements…")
        hmin, hmax = min(heights) * 0.8, max(heights) * 1.15
        results = pool.map(_opt, [(s, i, hmin, hmax) for i, s in enumerate(starts)])
    results.sort(key=lambda r: r["score"])

    router = Router(G)
    proj = Proj(lat, lon)
    home_xy = np.array([0.0, 0.0])
    cards, picked = [], []
    for r in results:
        if len(cards) >= variants:
            break
        gl = r["placement"]
        if any(math.hypot(gl["cx"] - q["cx"], gl["cy"] - q["cy"]) < 250 and abs(gl["H"] - q["H"]) < 200 for q in picked):
            continue
        loops, bridges = num.place(r["params"], gl["H"], gl["th"], gl["cx"], gl["cy"])
        lp, bp = router.build(loops, bridges)
        keep = {p[0] for p in bp} | {p[-1] for p in bp}
        lp = [router.clean(p, np.vstack([t, t[:1]]), keep) for p, t in zip(lp, loops)]
        path, off = compose(router, lp, bp, bridges, home_xy)
        st = export.stats(G, path)
        if max_km and st["len_km"] > max_km:
            continue
        picked.append(gl)
        k = len(cards) + 1
        xy, pts = export.track_points(router, path, proj)
        name = f"{number}-v{k}.gpx"
        (out_dir / name).write_text(export.gpx(f"{number} v{k}", pts))
        gain = export.elevation_gain(pts[::8]) if elevation else None
        cards.append(dict(title=f"Variant {k}", gpx=name, svg=export.svg(G, xy, num.target_polylines(loops, bridges), home_xy),
                          H_km=gl["H"] / 1000, gain_m=gain, home_off_m=round(off), start=pts[0],
                          params=r["params"], placement=gl, score=r["score"], **st))
        click.echo(f"v{k}: {st['len_km']} km, digits {gl['H'] / 1000:.1f} km tall, score {r['score']:.1f}"
                   + (f", +{gain} m" if gain is not None else ""))
    (out_dir / "index.html").write_text(export.page(number, cards))
    (out_dir / "result.json").write_text(json.dumps(
        [{k: v for k, v in c.items() if k != "svg"} for c in cards], indent=1, ensure_ascii=False))
    click.echo(f"wrote {out_dir}/index.html and {len(cards)} GPX")
