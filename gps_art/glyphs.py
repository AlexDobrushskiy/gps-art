"""Bold outline digits made of straight edges (street-friendly block font).

Unit height. Every vertex coordinate is a named level, so the optimiser can slide whole edges
onto streets while the digit keeps its proportions. A digit is one outer loop plus a loop per hole
(0, 6, 8, 9); holes are joined to the outer loop by a short bridge, digits by a bridge along the base.
"""
import numpy as np

_X = dict(a=0.0, b=0.2, c=0.42, d=0.62)
_Y = dict(y0=0.0, y1=0.18, y2=0.41, y3=0.59, y4=0.82, y5=1.0)


def _d(x, y, loops, left, right):
    return dict(x=x, y=y, loops=loops, left=left, right=right)


def _pick(levels, *names):
    return {k: levels[k] for k in names}


DIGITS = {
    "0": _d(_X, _pick(_Y, "y0", "y1", "y4", "y5"),
            [[("d", "y0"), ("d", "y5"), ("a", "y5"), ("a", "y0")],
             [("b", "y1"), ("c", "y1"), ("c", "y4"), ("b", "y4")]], ("a", "y0"), ("d", "y0")),
    "1": _d(dict(i=0.0, g=0.12, g2=0.16, h=0.34), dict(y0=0.0, u=0.62, v=0.8, T=1.0),
            [[("g", "y0"), ("g", "u"), ("i", "u"), ("i", "v"), ("g2", "T"), ("h", "T"), ("h", "y0")]],
            ("g", "y0"), ("h", "y0")),
    "2": _d(_X, _Y,
            [[("a", "y0"), ("d", "y0"), ("d", "y1"), ("b", "y1"), ("b", "y2"), ("d", "y2"), ("d", "y5"),
              ("a", "y5"), ("a", "y4"), ("c", "y4"), ("c", "y3"), ("a", "y3")]], ("a", "y0"), ("d", "y0")),
    "3": _d(_X, _Y,
            [[("a", "y0"), ("d", "y0"), ("d", "y5"), ("a", "y5"), ("a", "y4"), ("c", "y4"), ("c", "y3"),
              ("b", "y3"), ("b", "y2"), ("c", "y2"), ("c", "y1"), ("a", "y1")]], ("a", "y0"), ("d", "y0")),
    "4": _d(dict(a=0.0, b=0.22, c=0.48, d=0.68), dict(y0=0.0, e=0.33, f=0.55, t4=1.0, T=1.0),
            [[("d", "y0"), ("d", "T"), ("c", "T"), ("c", "f"), ("b", "f"), ("b", "t4"), ("a", "t4"),
              ("a", "e"), ("c", "e"), ("c", "y0")]], ("c", "y0"), ("d", "y0")),
    "5": _d(_X, _Y,
            [[("a", "y0"), ("d", "y0"), ("d", "y3"), ("b", "y3"), ("b", "y4"), ("d", "y4"), ("d", "y5"),
              ("a", "y5"), ("a", "y2"), ("c", "y2"), ("c", "y1"), ("a", "y1")]], ("a", "y0"), ("d", "y0")),
    "6": _d(_X, _Y,
            [[("a", "y0"), ("d", "y0"), ("d", "y3"), ("b", "y3"), ("b", "y4"), ("d", "y4"), ("d", "y5"),
              ("a", "y5")],
             [("b", "y1"), ("c", "y1"), ("c", "y2"), ("b", "y2")]], ("a", "y0"), ("d", "y0")),
    "7": _d(_pick(_X, "a", "c", "d"), _pick(_Y, "y0", "y4", "y5"),
            [[("c", "y0"), ("d", "y0"), ("d", "y5"), ("a", "y5"), ("a", "y4"), ("c", "y4")]],
            ("c", "y0"), ("d", "y0")),
    "8": _d(_X, _Y,
            [[("a", "y0"), ("d", "y0"), ("d", "y5"), ("a", "y5")],
             [("b", "y1"), ("c", "y1"), ("c", "y2"), ("b", "y2")],
             [("b", "y3"), ("c", "y3"), ("c", "y4"), ("b", "y4")]], ("a", "y0"), ("d", "y0")),
    "9": _d(_X, _Y,
            [[("a", "y0"), ("d", "y0"), ("d", "y5"), ("a", "y5"), ("a", "y2"), ("c", "y2"), ("c", "y1"),
              ("a", "y1")],
             [("b", "y3"), ("c", "y3"), ("c", "y4"), ("b", "y4")]], ("a", "y0"), ("d", "y0")),
}
GAP = 0.18      # between digits
BOX = 0.10      # max shift of any level from nominal
MIN_GAP = 0.7   # adjacent levels keep >= this share of their nominal spacing
TIE = 0.12      # levels with equal nominal value may differ by at most this


class Number:
    def __init__(self, text: str):
        bad = [c for c in text if c not in DIGITS]
        if bad:
            raise ValueError(f"unsupported characters: {''.join(bad)} (digits only)")
        self.text = text
        self.nom: dict[str, float] = {}
        self.offsets: list[float] = []
        self.loops: list[tuple[int, list[tuple[str, str]]]] = []   # (digit, vertex level names)
        self.bridges: list[tuple[int, int, int, int]] = []         # (loopA, vertexA, loopB, vertexB)
        x = 0.0
        outer: list[int] = []
        for i, ch in enumerate(text):
            D = DIGITS[ch]
            self.offsets.append(x)
            for k, v in {**D["x"], **D["y"]}.items():
                self.nom[f"{i}.{k}"] = v
            first = len(self.loops)
            for lp in D["loops"]:
                self.loops.append((i, lp))
            outer.append(first)
            self._join_holes(i, first, len(D["loops"]))
            x += max(D["x"].values()) + GAP
        self.width = x - GAP
        for i in range(len(text) - 1):
            la, lb = outer[i], outer[i + 1]
            va = self.loops[la][1].index(DIGITS[text[i]]["right"])
            vb = self.loops[lb][1].index(DIGITS[text[i + 1]]["left"])
            self.bridges.append((la, va, lb, vb))

    def _join_holes(self, digit: int, first: int, n: int) -> None:
        """Prim's MST over the digit's loops, joined at their nearest vertex pair."""
        pts = self.unit_loops(self.nom)
        tree = {first}
        while len(tree) < n:
            best = None
            for a in tree:
                for b in range(first, first + n):
                    if b in tree:
                        continue
                    d = np.linalg.norm(pts[a][:, None, :] - pts[b][None, :, :], axis=2)
                    ia, ib = np.unravel_index(np.argmin(d), d.shape)
                    if best is None or d[ia, ib] < best[0]:
                        best = (d[ia, ib], a, int(ia), b, int(ib))
            _, a, ia, b, ib = best
            self.bridges.append((a, ia, b, ib))
            tree.add(b)

    def unit_loops(self, p: dict[str, float]) -> list[np.ndarray]:
        out = []
        for i, lp in self.loops:
            off = self.offsets[i]
            out.append(np.array([(p[f"{i}.{x}"] + off, p[f"{i}.{y}"]) for x, y in lp], float))
        return out

    def valid(self, p: dict[str, float]) -> bool:
        for k, v in p.items():
            if abs(v - self.nom[k]) > BOX:
                return False
        for i, ch in enumerate(self.text):
            D = DIGITS[ch]
            for levels in (D["x"], D["y"]):
                names = sorted(levels, key=levels.get)
                for a, b in zip(names, names[1:]):
                    gap = levels[b] - levels[a]
                    pa, pb = p[f"{i}.{a}"], p[f"{i}.{b}"]
                    if gap == 0 and abs(pb - pa) > TIE:
                        return False
                    if gap > 0 and pb - pa < MIN_GAP * gap:
                        return False
        for i in range(len(self.text) - 1):
            right = max(p[f"{i}.{k}"] for k in DIGITS[self.text[i]]["x"]) + self.offsets[i]
            left = min(p[f"{i + 1}.{k}"] for k in DIGITS[self.text[i + 1]]["x"]) + self.offsets[i + 1]
            if left - right < 0.06:
                return False
        return True

    def place(self, p: dict[str, float], H: float, th_deg: float, cx: float, cy: float):
        """Loops and bridge segments in local metres."""
        th = np.radians(th_deg)
        c, s = np.cos(th), np.sin(th)

        def tf(a):
            a = (a - (self.width / 2, 0.5)) * H
            return np.c_[c * a[:, 0] - s * a[:, 1] + cx, s * a[:, 0] + c * a[:, 1] + cy]

        loops = [tf(lp) for lp in self.unit_loops(p)]
        bridges = [(la, va, lb, vb, np.array([loops[la][va], loops[lb][vb]])) for la, va, lb, vb in self.bridges]
        return loops, bridges

    def target_polylines(self, loops, bridges) -> list[np.ndarray]:
        return [np.vstack([lp, lp[:1]]) for lp in loops] + [seg for *_, seg in bridges]
