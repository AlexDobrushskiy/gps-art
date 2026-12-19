"""Find where the number fits the streets: coarse raster search, then joint placement + glyph optimisation."""
import math
import random

import numpy as np
from scipy import ndimage

from .glyphs import Number
from .router import Router, sample

RES = 5.0
NB = 8  # street orientation bins over 180 degrees


def orientation_rasters(G, half: float) -> np.ndarray:
    """Per orientation bin: distance (m) to the nearest street running within ~±30° of that bearing."""
    N = int(2 * half / RES)
    masks = np.zeros((NB, N, N), bool)
    for a, b, d in G.edges(data=True):
        if d["pen"] > 1.45 or d["hw"] == "link" or d["length"] < 1:
            continue
        x1, y1, x2, y2 = G.nodes[a]["x"], G.nodes[a]["y"], G.nodes[b]["x"], G.nodes[b]["y"]
        k = int((math.degrees(math.atan2(y2 - y1, x2 - x1)) % 180) // (180 / NB)) % NB
        n = max(2, int(d["length"] / 2))
        i = ((np.linspace(y1, y2, n) + half) / RES).astype(int)
        j = ((np.linspace(x1, x2, n) + half) / RES).astype(int)
        ok = (i >= 0) & (i < N) & (j >= 0) & (j < N)
        masks[k, i[ok], j[ok]] = True
    dist = np.zeros((NB, N, N), np.float32)
    for k in range(NB):
        m = masks[k] | masks[(k - 1) % NB] | masks[(k + 1) % NB]
        dist[k] = ndimage.distance_transform_edt(~m) * RES
    return dist


def _raster_score(dist, half, polylines) -> float:
    S, A = [], []
    for P in polylines:
        for a, b in zip(P[:-1], P[1:]):
            n = max(1, int(np.hypot(*(b - a)) / 15))
            S.append(a + (b - a) * (np.arange(n) / n)[:, None])
            A += [math.degrees(math.atan2(b[1] - a[1], b[0] - a[0])) % 180] * n
    S = np.vstack(S)
    k = (np.array(A) // (180 / NB)).astype(int) % NB
    i = ((S[:, 1] + half) / RES).astype(int)
    j = ((S[:, 0] + half) / RES).astype(int)
    N = dist.shape[1]
    if (i < 0).any() or (i >= N).any() or (j < 0).any() or (j >= N).any():
        return 1e9
    d = dist[k, i, j]
    return float(np.mean(np.minimum(d, 100)) + 60 * np.mean(d > 35))


def coarse_search(num: Number, dist, half, heights, radius, top: int):
    res = []
    for H in heights:
        for thd in range(-30, 31, 6):
            for cx in np.arange(-radius, radius + 1, 100):
                for cy in np.arange(-radius, radius + 1, 100):
                    if math.hypot(cx, cy) > radius:
                        continue
                    loops, bridges = num.place(num.nom, H, thd, cx, cy)
                    s = _raster_score(dist, half, num.target_polylines(loops, bridges))
                    res.append((s / H * 1000, H, thd, float(cx), float(cy)))
    res.sort()
    keep = []
    for r in res:
        if all(math.hypot(r[3] - k[3], r[4] - k[4]) > 600 or abs(r[1] - k[1]) > 300 for k in keep):
            keep.append(r)
        if len(keep) >= top:
            break
    return keep


def optimise(num: Number, router: Router, start, seed: int, hmin: float, hmax: float):
    """Coordinate descent over placement (H, rotation, centre) and every glyph level."""
    rnd = random.Random(seed)
    _, H, thd, cx, cy = start
    p, gl = dict(num.nom), dict(H=H, th=thd, cx=cx, cy=cy)

    def score(p, gl):
        if not num.valid(p):
            return 1e9, None
        loops, bridges = num.place(p, gl["H"], gl["th"], gl["cx"], gl["cy"])
        built = router.build(loops, bridges)
        if built is None:
            return 1e9, None
        sc, m = router.evaluate(num.target_polylines(loops, bridges), built[0] + built[1])
        reg = sum(((p[k] - num.nom[k]) / 0.08) ** 2 for k in p)
        return sc / gl["H"] * 1000 + 0.4 * reg, m

    best, bm = score(p, gl)

    def try_gl(scale):
        nonlocal best, bm, gl
        g2 = dict(gl)
        g2["H"] = min(hmax, max(hmin, gl["H"] * rnd.uniform(1 - 0.1 * scale, 1 + 0.12 * scale)))
        g2["th"] += rnd.uniform(-5, 5) * scale
        g2["cx"] += rnd.uniform(-90, 90) * scale
        g2["cy"] += rnd.uniform(-90, 90) * scale
        s, m = score(p, g2)
        if s < best:
            best, bm, gl = s, m, g2

    for it in range(40):               # placement first, nominal glyph
        try_gl(1.0 if it < 25 else 0.4)
    for step in (0.06, 0.035, 0.02, 0.01):
        for _ in range(12):
            try_gl(0.5)
        keys = list(p)
        rnd.shuffle(keys)
        for k in keys:
            for dl in (-2 * step, -step, step, 2 * step):
                q = dict(p)
                q[k] += dl
                s, m = score(q, gl)
                if s < best:
                    best, bm, p = s, m, q
    return dict(score=best, metrics=bm, params=p, placement=gl)
