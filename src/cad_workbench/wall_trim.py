"""Optional adjustment of adjacent drafting linework. Axes, furniture and notes stay put."""

from .cad_records import entity
from .wall_links import inside, near
from .wall_move import offset, vertices


def attach(move):
    a, n = move.a, move.n
    edges = (move.lo, move.hi, move.flo, move.fhi)

    def nearby(p):
        return inside(p[a], move.start, move.end, 155) and inside(p[n], move.flo, move.fhi, 22)

    def at_edge(p):
        return nearby(p) and any(near(p[n], z, 1.5) or near(abs(p[n] - z), 20.0, 1.5) for z in edges)

    # Some continuations are drafted on the outline layer. Only follow a pair
    # of both faces with a matching return at each far endpoint.
    extensions = []
    if move.detail:
        lines = [e for e in move.m.items.values() if e.t == "LINE" and e.layer == "看线"]
        for end, sign in [(move.start, -1), (move.end, 1)]:
            group = []
            for face in (move.lo, move.hi):
                for e in lines:
                    if not (near(e.p[n], face) and near(e.q[n], face)):
                        continue
                    left, right = sorted([e.p, e.q], key=lambda p: p[a] * sign)
                    if not at_edge(left) or not 30 < (right[a] - end) * sign < 2500:
                        continue
                    returns = [
                        (r, [near(p[a], right[a]) and near(p[n], face) for p in (r.p, r.q)])
                        for r in lines
                        if near(r.p[a], right[a]) and near(r.q[a], right[a])
                    ]
                    returns = [(r, b) for r, b in returns if sum(b) == 1]
                    if len(returns) == 1:
                        group.append((face, e, right, returns[0]))
            if (
                len(group) == 2
                and group[0][0] != group[1][0]
                and abs(group[0][2][a] - group[1][2][a]) < 500
            ):
                for _, e, _, (r, bits) in group:
                    move.line(e, [True, True], "接续轮廓")
                    move.line(r, bits, "接续轮廓")
    # Avoid pulling isolated rungs away from a transverse outline which
    # continues outside the explicit wall selection.
    for e in move.m.items.values():
        if e.t != "LWPOLYLINE" or e.layer != "看线" or not nearby(e.p):
            continue
        ps = vertices(move.m.tags(e))
        if len(ps) == 2 and near(ps[0][n], ps[1][n]) and sum(map(at_edge, ps)) == 1:
            extensions.append((*sorted(p[a] for p in ps), ps[0][n]))
    for e in move.m.items.values():
        if e.h in move.edits:
            continue
        if (
            e.t in ("INSERT", "TEXT", "MTEXT")
            and e.layer in ("家具", "Room_text", "PUB_TEXT")
            and nearby(e.p)
        ):
            move.pending.append((e.h, e.layer + "位于墙边，保持原位"))
            continue
        if e.t not in ("LWPOLYLINE", "LINE") or e.layer not in ("看线", "DIM_LEAD", "2-WINDOW", "0"):
            continue
        if e.t == "LINE":
            ps = [e.p, e.q]
        else:
            tags = move.m.tags(e)
            ps = vertices(tags)
        bits = [nearby(p) if e.layer == "DIM_LEAD" else at_edge(p) for p in ps]
        if not any(bits):
            continue
        if not move.detail:
            move.pending.append((e.h, e.layer + "邻接线未随动"))
            continue
        if len(ps) == 2 and any(
            inside(p[a], left, r) and near(p[n], v) for p in ps for left, r, v in extensions
        ):
            move.pending.append((e.h, "跨段轮廓或相接梯线，保持原位"))
            continue
        if e.t == "LWPOLYLINE" and any(k in (102, 360) for k, v in tags):
            move.pending.append((e.h, e.layer + "邻近线条用途待核"))
            continue
        if e.t == "LWPOLYLINE":
            ext = [max(p[k] for p in ps) - min(p[k] for p in ps) for k in (a, n)]
            # Preserve complete attached caps. Move both ends of an arc, never just one.
            if max(ext) < 650 and bits[0] and bits[-1] and e.layer in ("看线", "0"):
                bits = [True] * len(ps)
            elif e.layer == "0":
                move.pending.append((e.h, "未认定的零层线条"))
                continue
            if any(k == 42 and float(v) for k, v in tags):
                pts = entity(move.m.data[e.i : e.j]).get_points("xyb")
                arcs = [(i, (i + 1) % len(pts)) for i, (_, _, b) in enumerate(pts) if b]
                for _ in arcs:
                    for i, j in arcs:
                        if bits[i] or bits[j]:
                            bits[i] = bits[j] = True
        elif e.layer == "0":
            move.pending.append((e.h, "未认定的零层线条"))
            continue
        if not all(bits):
            ct = len(ps) if e.t == "LWPOLYLINE" and int(dict(tags)[70]) & 1 else len(ps) - 1
            joints = [(i, (i + 1) % len(ps)) for i in range(ct) if bits[i] != bits[(i + 1) % len(ps)]]
            if any(not near(ps[i][a], ps[j][a]) for i, j in joints) and e.layer != "DIM_LEAD":
                move.pending.append((e.h, e.layer + "延伸到墙段外或包含弧线"))
                continue
            for i, j in joints:
                move.constrain_span(e.h, ps[i], ps[j], bits[i], bits[j])
        role = "引线端部" if e.layer == "DIM_LEAD" else "附属轮廓"
        if e.t == "LINE":
            move.line(e, bits, role)
        else:
            for i, b in enumerate(bits):
                if b:
                    offset(tags, move.code, move.amount, i)
            move.add(e, tags, role, ends=[i for i, b in enumerate(bits) if b])
