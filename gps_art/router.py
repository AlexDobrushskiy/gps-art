"""Route glyph outlines on the street graph, score fidelity, remove detours, compose one run."""
import networkx as nx
import numpy as np
from scipy.spatial import cKDTree

SIG = 15.0  # metres: how hard each leg is pulled onto its target edge


def seg_dist(px, py, a, b):
    ab = b - a
    L2 = ab @ ab
    t = np.clip(((px - a[0]) * ab[0] + (py - a[1]) * ab[1]) / L2, 0, 1)
    return np.hypot(px - (a[0] + t * ab[0]), py - (a[1] + t * ab[1]))


def sample(P: np.ndarray, step: float) -> np.ndarray:
    out = []
    for a, b in zip(P[:-1], P[1:]):
        n = max(1, int(np.hypot(*(b - a)) / step))
        out.append(a + (b - a) * (np.arange(n) / n)[:, None])
    return np.vstack(out + [P[-1:]])


class Router:
    def __init__(self, G: nx.Graph):
        self.G = G
        self.ids = np.array(list(G.nodes))
        self.XY = np.array([(G.nodes[n]["x"], G.nodes[n]["y"]) for n in self.ids])
        self.tree = cKDTree(self.XY)
        self._snap: dict = {}
        self._seg: dict = {}

    # --- geometry helpers
    def coords(self, path) -> np.ndarray:
        return np.array([(self.G.nodes[n]["x"], self.G.nodes[n]["y"]) for n in path])

    def plen(self, path) -> float:
        return sum(self.G[a][b]["length"] for a, b in zip(path[:-1], path[1:]))

    def _local(self, a, b, pad):
        lo, hi = np.minimum(a, b) - pad, np.maximum(a, b) + pad
        m = (self.XY[:, 0] > lo[0]) & (self.XY[:, 0] < hi[0]) & (self.XY[:, 1] > lo[1]) & (self.XY[:, 1] < hi[1])
        return self.G.subgraph(self.ids[m])

    # --- routing
    def snap(self, pt) -> int:
        k = (round(pt[0] / 5), round(pt[1] / 5))
        if k not in self._snap:
            d, idx = self.tree.query(pt, k=8)
            # prefer junctions when nearly as close: corners read better on intersections
            self._snap[k] = min(zip(d, idx), key=lambda t: t[0] - (8 if self.G.degree(self.ids[t[1]]) >= 3 else 0))
            self._snap[k] = int(self.ids[self._snap[k][1]])
        return self._snap[k]

    def leg(self, u, v, a, b):
        key = (u, v, round(a[0] / 5), round(a[1] / 5), round(b[0] / 5), round(b[1] / 5))
        if key in self._seg:
            return self._seg[key]
        H = self._local(a, b, 350)
        res = None
        if u in H and v in H:
            N = H.nodes

            def w(x, y, d):
                xm, ym = (N[x]["x"] + N[y]["x"]) / 2, (N[x]["y"] + N[y]["y"]) / 2
                dd = max(seg_dist(xm, ym, a, b), seg_dist(N[x]["x"], N[x]["y"], a, b),
                         seg_dist(N[y]["x"], N[y]["y"], a, b))
                return d["length"] * d["pen"] * (1 + (dd / SIG) ** 2)
            try:
                res = nx.dijkstra_path(H, u, v, weight=w)
            except nx.NetworkXNoPath:
                pass
        self._seg[key] = res
        return res

    def through(self, pts: np.ndarray):
        sn = [self.snap(p) for p in pts]
        path = [sn[0]]
        for k in range(len(pts) - 1):
            if sn[k] == sn[k + 1]:
                continue
            s = self.leg(sn[k], sn[k + 1], pts[k], pts[k + 1])
            if s is None:
                return None
            path += s[1:]
        return path

    def build(self, loops, bridges):
        lp_paths = []
        for lp in loops:
            p = self.through(np.vstack([lp, lp[:1]]))
            if p is None:
                return None
            lp_paths.append(p)
        br_paths = []
        for la, va, lb, vb, seg in bridges:
            p = self.through(seg)
            if p is None:
                return None
            br_paths.append(p)
        return lp_paths, br_paths

    # --- scoring
    def evaluate(self, targets: list[np.ndarray], paths: list[list[int]]):
        R = np.vstack([sample(self.coords(p), 8) for p in paths if len(p) > 1])
        T = np.vstack([sample(t, 8) for t in targets])
        dR = cKDTree(T).query(R)[0]
        dT = cKDTree(R).query(T)[0]
        Lr = sum(self.plen(p) for p in paths)
        Lt = sum(float(np.sum(np.hypot(*np.diff(t, axis=0).T))) for t in targets)
        m = dict(len=Lr, mean_dev=float(dR.mean()), p90_dev=float(np.percentile(dR, 90)),
                 cov_mean=float(dT.mean()), cov_p90=float(np.percentile(dT, 90)))
        score = (m["mean_dev"] + 0.6 * m["p90_dev"] + 0.5 * m["cov_mean"] + 0.4 * m["cov_p90"]
                 + 40 * max(0.0, Lr / Lt - 1.15))
        return score, m

    # --- cleanup
    def _shortcut(self, u, v):
        a = np.array((self.G.nodes[u]["x"], self.G.nodes[u]["y"]))
        b = np.array((self.G.nodes[v]["x"], self.G.nodes[v]["y"]))
        H = self._local(a, b, 250)
        try:
            return nx.dijkstra_path(H, u, v, weight=lambda x, y, d: d["length"] * d["pen"])
        except (nx.NetworkXNoPath, nx.NodeNotFound):
            return None

    def _obj(self, path, target):
        R = sample(self.coords(path), 8)
        T = sample(target, 8)
        dR = cKDTree(T).query(R)[0]
        dT = cKDTree(R).query(T)[0]
        Lt = float(np.sum(np.hypot(*np.diff(target, axis=0).T)))
        return (dR.mean() + 0.4 * np.percentile(dR, 90) + 0.4 * dT.mean() + 0.3 * np.percentile(dT, 90)
                + 250 * self.plen(path) / Lt)

    def clean(self, path, target, keep: set):
        """Replace detours (route wanders off and comes back near where it left) with the direct way,
        when that does not make the digit worse. Nodes in `keep` (bridge anchors) are never cut out."""
        best = self._obj(path, target)
        changed = True
        while changed:
            changed = False
            C = self.coords(path)
            cum = np.r_[0, np.cumsum(np.hypot(*np.diff(C, axis=0).T))]
            cand = []
            for i in range(len(path)):
                for j in range(i + 2, len(path)):
                    arc = cum[j] - cum[i]
                    if arc > 500:
                        break
                    d = float(np.hypot(*(C[j] - C[i])))
                    if d < 150 and arc > max(1.6 * d, d + 35) and not keep.intersection(path[i + 1:j]):
                        cand.append((arc - d, i, j))
            cand.sort(reverse=True)
            for _, i, j in cand[:60]:
                s = self._shortcut(path[i], path[j])
                if s is None:
                    continue
                new = path[:i] + s + path[j + 1:]
                o = self._obj(new, target)
                if o < best - 0.05:
                    best, path, changed = o, new, True
                    break
        return despur(path, keep)


def despur(path, keep=frozenset()):
    changed = True
    while changed:
        changed = False
        for i in range(1, len(path) - 1):
            if path[i - 1] == path[i + 1] and path[i] not in keep:
                path = path[:i] + path[i + 2:]
                changed = True
                break
    return path


def compose(router: Router, lp_paths, br_paths, bridges, home_xy):
    """One continuous run from the loop point nearest home: walk each loop; at a bridge anchor, cross,
    do the next loop, cross back. Every bridge is run twice; start = finish."""
    adj: dict[int, list] = {i: [] for i in range(len(lp_paths))}
    for (la, va, lb, vb, _), bp in zip(bridges, br_paths):
        adj[la].append((bp[0], lb, bp[-1], bp))
        adj[lb].append((bp[-1], la, bp[0], bp[::-1]))
    best = None
    for li, lp in enumerate(lp_paths):
        C = router.coords(lp[:-1])
        d = np.hypot(*(C - home_xy).T)
        k = int(np.argmin(d))
        if best is None or d[k] < best[0]:
            best = (float(d[k]), li, k)
    seen: set[int] = set()

    def emit(li, s):
        seen.add(li)
        lp = lp_paths[li][:-1]
        n = len(lp)
        out = []
        for t in range(n + 1):
            node = lp[(s + t) % n]
            out.append(node)
            for an, lj, bn, bp in adj[li]:
                if lj not in seen and an == node:
                    sub = emit(lj, lp_paths[lj][:-1].index(bn))
                    out += bp[1:] + sub[1:] + bp[::-1][1:]
        return out

    path = emit(best[1], best[2])
    if len(seen) != len(lp_paths):
        raise RuntimeError("could not connect all loops")
    return path, best[0]
