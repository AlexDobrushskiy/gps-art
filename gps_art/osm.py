"""Walkable street network from OpenStreetMap (Overpass), as a networkx graph in local metres."""
import json
import time
import logging
import math
import pickle
import urllib.parse
import urllib.request
from pathlib import Path

import networkx as nx
import numpy as np
from scipy.spatial import cKDTree

from .geo import Proj

log = logging.getLogger(__name__)
OVERPASS = ("https://overpass-api.de/api/interpreter", "https://overpass.private.coffee/api/interpreter",
            "https://overpass.kumi.systems/api/interpreter")
HIGHWAYS = ("primary|primary_link|secondary|secondary_link|tertiary|tertiary_link|unclassified|residential|"
            "living_street|pedestrian|footway|path|cycleway|service|track|steps|road")
# Cost multipliers: prefer quiet streets; road centrelines over separately-mapped sidewalks.
PEN = {"primary": 1.6, "primary_link": 1.6, "secondary": 1.25, "secondary_link": 1.25, "track": 1.4,
       "path": 1.3, "steps": 1.8, "service": 1.1, "footway": 1.12}
ROAD = {"residential", "living_street", "unclassified", "tertiary", "tertiary_link", "secondary",
        "secondary_link", "service", "pedestrian", "road", "primary", "primary_link"}
FOOT = {"footway", "path", "cycleway", "steps", "track"}
LINK_M = 15.0  # sidewalk <-> road step-across distance


def fetch(lat: float, lon: float, radius: int, cache: Path) -> list[dict]:
    f = cache / f"osm_{lat:.4f}_{lon:.4f}_{radius}.json"
    if f.exists():
        return json.loads(f.read_text())["elements"]
    q = (f'[out:json][timeout:180];way(around:{radius},{lat},{lon})["highway"~"^({HIGHWAYS})$"]'
         f'["access"!~"^(private|no)$"]["foot"!~"^(no|private)$"];(._;>;);out body;')
    log.info("downloading OSM network (radius %d m)", radius)
    body = None
    for attempt in range(6):
        url = OVERPASS[attempt % len(OVERPASS)]
        req = urllib.request.Request(url, data=urllib.parse.urlencode({"data": q}).encode(),
                                     headers={"User-Agent": "gps-art/0.1"})
        try:
            with urllib.request.urlopen(req, timeout=240) as r:
                body = r.read()
            json.loads(body)["elements"]  # mirrors sometimes answer 200 with an HTML error page
            break
        except Exception as e:  # noqa: BLE001 — 429/502/504 are routine on public Overpass
            body = None
            log.warning("overpass %s failed (%s), retrying", url, e)
            time.sleep(10 * (attempt + 1))
    if body is None:
        raise RuntimeError("Overpass unavailable")
    cache.mkdir(parents=True, exist_ok=True)
    f.write_bytes(body)
    return json.loads(body)["elements"]


def build(elements: list[dict], proj: Proj) -> nx.Graph:
    nodes = {e["id"]: proj.xy(e["lat"], e["lon"]) for e in elements if e["type"] == "node"}
    layered: set[int] = set()
    G = nx.Graph()
    for e in elements:
        if e["type"] != "way":
            continue
        t = e.get("tags", {})
        hw = t["highway"]
        if t.get("area") == "yes":
            continue
        if t.get("tunnel") == "yes" and hw == "service":  # garage ramps
            continue
        if t.get("bridge") or t.get("tunnel") or t.get("layer") not in (None, "0") or t.get("covered") == "yes":
            layered.update(e["nodes"])
        pen = PEN.get(hw, 1.0)
        for a, b in zip(e["nodes"], e["nodes"][1:]):
            if a not in nodes or b not in nodes:
                continue
            if G.has_edge(a, b) and G[a][b]["pen"] <= pen:
                continue
            (x1, y1), (x2, y2) = nodes[a], nodes[b]
            G.add_edge(a, b, length=math.hypot(x2 - x1, y2 - y1), pen=pen, hw=hw,
                       name=t.get("name", ""), surface=t.get("surface", ""))
    for n in G.nodes:
        G.nodes[n]["x"], G.nodes[n]["y"] = nodes[n]
    _link_sidewalks(G, layered)
    cc = max(nx.connected_components(G), key=len)
    return G.subgraph(cc).copy()


def _link_sidewalks(G: nx.Graph, layered: set[int]) -> None:
    """OSM joins separately-mapped sidewalks to the road only at crossings; a runner can step across anywhere.
    Without these links the router detours to the nearest crossing (the 'hooks')."""
    road, foot = set(), set()
    for a, b, d in G.edges(data=True):
        if d["hw"] in ROAD:
            road.update((a, b))
        elif d["hw"] in FOOT:
            foot.update((a, b))
    road = [n for n in road if n not in layered]
    foot = [n for n in foot if n not in layered]
    if not road or not foot:
        return
    xy = lambda ns: np.array([(G.nodes[n]["x"], G.nodes[n]["y"]) for n in ns])
    for src, dst in ((foot, road), (road, foot)):
        tree = cKDTree(xy(dst))
        d, j = tree.query(xy(src))
        for n, dd, jj in zip(src, d, j):
            m = dst[jj]
            if dd < LINK_M and n != m and not G.has_edge(n, m):
                G.add_edge(n, m, length=float(dd) + 3, pen=1.0, hw="link", name="", surface="")


def load(lat: float, lon: float, radius: int, cache: Path) -> nx.Graph:
    f = cache / f"graph_{lat:.4f}_{lon:.4f}_{radius}.pkl"
    if f.exists():
        return pickle.loads(f.read_bytes())
    G = build(fetch(lat, lon, radius, cache), Proj(lat, lon))
    f.write_bytes(pickle.dumps(G))
    log.info("graph: %d nodes, %d edges", G.number_of_nodes(), G.number_of_edges())
    return G
