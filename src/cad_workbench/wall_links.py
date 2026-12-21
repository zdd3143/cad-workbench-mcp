"""Infer straight wall runs from paired jambs and unbroken WALL line coverage."""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from dataclasses import dataclass

import networkx as nx
from shapely import LineString, Point, STRtree, box

from .cad_records import entity, fields, header, records
from .edit_catalog import frames_for_insert

TOL = 2.0  # model mm, for comparing nominally coincident lines only


def near(a, b, tol=TOL):
    return abs(a - b) <= tol


def inside(x, a, b, tol=TOL):
    return a - tol <= x <= b + tol


def point(d, k):
    return (float(d.get(k, 0)), float(d.get(k + 10, 0)))


def opening_kind(e):
    name = e.name.upper()
    if e.t != "INSERT":
        return ""
    if name.startswith("$DORLIB2D$") and e.layer in ("WINDOW", "DOOR_FIRE"):
        return "门"
    if (name.startswith("$WINLIB2D$") or name == "$TCHSYS$WIN2D") and e.layer in ("WINDOW", "2-WINDOW"):
        return "窗"
    return ""


@dataclass(slots=True)
class Item:
    h: str
    t: str
    layer: str
    i: int
    j: int
    p: tuple
    q: tuple
    name: str
    owner: str
    w: float = 0
    rot: float = 0


class Model:
    def __init__(self, data):
        self.data = data
        self.items = {}
        self.frames = {}
        self.attrs = defaultdict(list)
        self.dimrefs = Counter()
        self.locked = set()
        self.mm = header(data, "INSUNITS") == b"4"
        for h, t, i, j in records(data, "TABLES"):
            if t == "LAYER":
                d = dict(fields(data[i:j]))
                if int(d[70]) & 4:
                    self.locked.add(d[2].decode())
        for h, t, i, j in records(data, "ENTITIES"):
            if t not in (
                "LINE",
                "LWPOLYLINE",
                "DIMENSION",
                "INSERT",
                "ATTRIB",
                "HATCH",
                "TEXT",
                "MTEXT",
            ):
                continue
            rec = data[i:j]
            d = dict(fields(rec))
            if int(d.get(67, 0)):
                continue
            layer = d[8].decode()
            p, q = point(d, 10), point(d, 11)
            if t == "DIMENSION":
                p, q = point(d, 13), point(d, 14)
            e = Item(h, t, layer, i, j, p, q, d.get(2, b"").decode(), d.get(330, b"").decode())
            if t == "INSERT":
                e.w = abs(float(d.get(41, 1)))
                e.rot = float(d.get(50, 0))
                if e.name.upper().startswith("YCT-"):
                    bounds = frames_for_insert(entity(rec))
                    if bounds:
                        self.frames[h] = bounds
            if t in ("DIMENSION", "INSERT"):
                self.dimrefs[e.name] += 1
            if h in self.items:
                raise ValueError("重复句柄 " + h)
            self.items[h] = e
        for e in self.items.values():
            if e.t == "ATTRIB":
                self.attrs[e.owner].append(e.h)
        self.walls = [
            e
            for e in self.items.values()
            if e.layer == "WALL" and e.t == "LINE" and math.dist(e.p, e.q) >= 1
        ]
        self.index = STRtree([LineString([e.p, e.q]) for e in self.walls])
        self.opens = [e for e in self.items.values() if opening_kind(e)]
        self.pairs = {}
        self.unresolved = {}
        self.runs = []
        self.discover()

    def tags(self, e):
        return fields(self.data[e.i : e.j])

    def frame(self, p):
        hits = [h for h, (x, y, X, Y) in self.frames.items() if x <= p[0] <= X and y <= p[1] <= Y]
        return hits[0] if len(hits) == 1 else ""

    def jambs(self, e):
        a = round(e.rot / 90) % 2
        n = 1 - a
        if abs(e.rot - round(e.rot / 90) * 90) > 0.02 or not 100 <= e.w <= 6000:
            return
        ids = []
        for direction in (-1, 1):
            end = list(e.p)
            end[a] += direction * e.w / 2
            matches = []
            for i in self.index.query(Point(end), predicate="dwithin", distance=TOL):
                j = self.walls[i]
                if near(j.p[a], end[a]) and near(j.q[a], end[a]) and 55 <= abs(j.p[n] - j.q[n]) <= 520:
                    matches.append(j)
            if len(matches) != 1:
                return
            ids.append(matches[0])
        sides = [sorted([j.p[n], j.q[n]]) for j in ids]
        if max(abs(x - y) for x, y in zip(*sides)) > TOL:
            return
        return a, tuple(sum(z) / 2 for z in zip(*sides)), tuple(j.h for j in ids)

    def discover(self):
        # Project the two wall faces and the confirmed openings onto the same axis.
        # A gap remains a break unless a jamb pair or the opposite face bridges it.
        cohorts = defaultdict(list)
        for e in self.opens:
            pair = self.jambs(e)
            frame = self.frame(e.p)
            if not frame or not pair:
                self.unresolved[e.h] = "无唯一图框" if not frame else "未找到唯一双侧洞口边"
                continue
            self.pairs[e.h] = pair
            a, (lo, hi), _ = pair
            groups = cohorts[frame, a]
            group = next((g for g in groups if near(g[0], lo) and near(g[1], hi)), None)
            if group is None:
                group = (lo, hi, [])
                groups.append(group)
            group[2].append(e)
        for (frame, a), groups in cohorts.items():
            n = 1 - a
            bounds = self.frames[frame]
            for lo, hi, doors in groups:
                region = (
                    (bounds[0], lo - TOL, bounds[2], hi + TOL)
                    if a == 0
                    else (lo - TOL, bounds[1], hi + TOL, bounds[3])
                )
                intervals = [(e.p[a] - e.w / 2, e.p[a] + e.w / 2, e.h) for e in doors]
                for i in self.index.query(box(*region)):
                    w = self.walls[i]
                    if (
                        any(near(w.p[n], v) and near(w.q[n], v) for v in (lo, hi))
                        and abs(w.p[a] - w.q[a]) >= 5
                    ):
                        intervals.append((*sorted((w.p[a], w.q[a])), w.h))
                g = nx.Graph()
                right = -math.inf
                prev = None
                for start, end, h in sorted(intervals):
                    g.add_node(h, x0=start, x1=end)
                    if prev is not None and start <= right + TOL:
                        g.add_edge(prev, h)
                    if end > right:
                        prev, right = h, end
                for comp in nx.connected_components(g):
                    openings = sorted(comp & self.pairs.keys(), key=lambda h: self.items[h].p[a])
                    if not openings:
                        continue
                    lines = comp - set(openings)
                    if not all(any(near(self.items[h].p[n], side) for h in lines) for side in (lo, hi)):
                        continue
                    mn = min(g.nodes[h]["x0"] for h in comp)
                    mx = max(g.nodes[h]["x1"] for h in comp)
                    jambs = [j for h in openings for j in self.pairs[h][2]]
                    self.runs.append(
                        dict(
                            frame=frame,
                            axis=a,
                            low=lo,
                            high=hi,
                            start=mn,
                            end=mx,
                            openings=openings,
                            faces=sorted(lines),
                            jambs=jambs,
                        )
                    )
        self.runs.sort(key=lambda r: (r["frame"], r["openings"][0]))

    def select(self, frame, seed):
        if not self.mm:
            raise ValueError("联动需要已校准的毫米图，请使用毫米版建筑图")
        candidates = [
            r
            for r in self.runs
            if r["frame"] == frame and any(seed in r[k] for k in ("openings", "faces", "jambs"))
        ]
        if len(candidates) != 1:
            raise ValueError(f"{seed} 在图框 {frame} 内无法定位唯一的墙段，请从构件清单选择")
        return candidates[0]

    def summary(self, run):
        opens = [self.items[h] for h in run["openings"]]
        labels = []
        for e in opens:
            labels.extend(dict(self.tags(self.items[h])).get(1, b"").decode() for h in self.attrs[e.h])
        return dict(
            frame=run["frame"],
            wall=run["faces"][0],
            direction="水平" if not run["axis"] else "竖直",
            thickness=round(run["high"] - run["low"], 2),
            length=round(run["end"] - run["start"], 2),
            doors=sum(opening_kind(o) == "门" for o in opens),
            windows=sum(opening_kind(o) == "窗" for o in opens),
            tags=[s for s in labels if s],
            openings=run["openings"],
            faces=run["faces"],
            jambs=run["jambs"],
            start=run["start"],
            end=run["end"],
            center=(run["high"] + run["low"]) / 2,
        )
