"""ComfyUI nodes that tidy up a generated 3D model before it gets its texture.

  Mesh Cleanup             flat surfaces: finds the nearly flat areas, makes them truly flat, sharpens the edges
                           between them and merges each one into a few large faces (furniture, crates, buildings).
                           quads: rebuilds the mesh from quads with QRemeshify (characters, anything you edit later).
  Unwrap (Mesh Cleanup)    ComfyUI's own UV unwrap, but a UV seam never cuts a quad in half, and sharp edges stay sharp.
  Save Quads (USD, OBJ)    GLB files can only hold triangles, so the quads are also saved as USD (for Blender) and OBJ.

Install: copy this file to ComfyUI\\ComfyUI\\custom_nodes and restart ComfyUI.

The quads need QRemeshify by ksami (GPL-3.0), which is NOT included. Get it from https://github.com/ksami/QRemeshify/releases
and install it in Blender (Edit > Preferences > Add-ons > Install from Disk), or unpack the zip to C:\\AI\\QRemeshify.
Blender does not have to run. The flat surfaces need nothing extra.

The work is done in a separate process (this same file, started as a script), so a crash there cannot take ComfyUI down.
"""
import glob
import json
import os
import sys
import time

import numpy as np
from scipy.sparse import coo_matrix, csr_matrix
from scipy.sparse.csgraph import connected_components
from scipy.spatial import cKDTree

QREMESHIFY_URL = "https://github.com/ksami/QRemeshify/releases"
MAX_INPUT = {"flat": 150_000, "quads": 100_000}  # triangles; a denser mesh only makes it slower
EDGE_ANGLE = 25.0    # two planes that meet at a larger angle (degrees) get a sharp edge
CREASE_ANGLE = 32.0  # shading: edges sharper than this stay hard


# ---------------------------------------------------------------- geometry helpers

def unit(a):
    return a / (np.linalg.norm(a, axis=-1, keepdims=True) + 1e-30)


def weld(v, f):
    _, first, inv = np.unique(np.round(v / 1e-6).astype(np.int64), axis=0, return_index=True, return_inverse=True)
    f = inv.reshape(-1)[f]
    return v[first], f[(f[:, 0] != f[:, 1]) & (f[:, 1] != f[:, 2]) & (f[:, 2] != f[:, 0])]


def face_geometry(v, f):
    """Unit normal, area and centre of every triangle."""
    n = np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]])
    length = np.linalg.norm(n, axis=1)
    return n / (length[:, None] + 1e-30), length / 2, v[f].mean(1)


def half_edges(f):
    k = f.shape[1]
    return np.stack([np.stack([f[:, i], f[:, (i + 1) % k]], 1) for i in range(k)], 1).reshape(-1, 2)


def edge_keys(f, nv):
    s = np.sort(half_edges(f), 1).astype(np.int64)
    return s[:, 0] * nv + s[:, 1]


def edge_pairs(f, nv):
    """The half-edges that share an edge, in pairs. Half-edge // 3 is the triangle."""
    key = edge_keys(f, nv)
    o = np.argsort(key, kind="stable")
    m = key[o[:-1]] == key[o[1:]]
    return o[:-1][m], o[1:][m]


def open_edges(f, nv):
    return int((np.unique(edge_keys(f, nv), return_counts=True)[1] == 1).sum())


def neighbours(f, nv):
    e = half_edges(f)
    e = np.concatenate([e, e[:, ::-1]])
    a = csr_matrix((np.ones(len(e)), (e[:, 0], e[:, 1])), (nv, nv))
    a.data[:] = 1
    return a, 1 / np.maximum(np.asarray(a.sum(1)).ravel(), 1)


def groups(a, b, count):
    """Numbers the groups of things that are linked by the pairs (a, b)."""
    return connected_components(csr_matrix((np.ones(len(a)), (a, b)), (count, count)), False)[1]


# ---------------------------------------------------------------- flat surfaces

def find_planes(v, f, tol, angle=20, min_area=0.002, max_planes=300, max_tries=900):
    """Gives every face the number of the plane it lies on, or -1 (curved). Planes are rows of (normal, distance)."""
    n, area, centre = face_geometry(v, f)
    a, b = edge_pairs(f, len(v))
    i, j = a // 3, b // 3
    count, total = len(f), area.sum()
    adj = csr_matrix((np.ones(2 * len(i)), (np.r_[i, j], np.r_[j, i])), (count, count))
    w = (adj.multiply(area[None, :]) + coo_matrix((area, (range(count),) * 2))).tocsr()
    smooth = [n]
    for _ in range(8):
        smooth.append(unit(w @ smooth[-1]))
    m, m4 = smooth[8], smooth[4]
    rough = 1 - (m[i] * m[j]).sum(1)
    rough = np.bincount(i, rough, count) + np.bincount(j, rough, count)
    for _ in range(6):
        rough = (w @ rough) / (np.asarray(w.sum(1)).ravel() + 1e-30)

    label, seen, planes = np.full(count, -1), np.zeros(count, bool), []
    order, at, tries, cos = np.argsort(rough), 0, 0, np.cos(np.radians(angle))
    while len(planes) < max_planes and tries < max_tries:  # grow one region at a time, from the smoothest spot left
        while at < count and (seen[order[at]] or label[order[at]] >= 0):
            at += 1
        if at >= count:
            break
        s = order[at]
        tries += 1
        pn, pd, free, region = m[s], m[s] @ centre[s], label < 0, None
        for step in range(6):
            ok = free & (m @ pn > cos) & (np.abs(centre @ pn - pd) < tol * (1 if step else .6))
            ok[s] = True
            keep = ok[i] & ok[j]
            part = groups(i[keep], j[keep], count)
            grown = part == part[s]
            settled = region is not None and (grown != region).sum() < 3
            region = grown
            if settled:
                break
            ra = area[region]
            c = (centre[region] * ra[:, None]).sum(0) / ra.sum()
            if len(ra) > 8:
                d = centre[region] - c
                pn = np.linalg.eigh((d * ra[:, None]).T @ d)[1][:, 0]
                pn = pn * (np.sign((n[region] * ra[:, None]).sum(0) @ pn) or 1)
            pd = pn @ c
        seen |= region
        ra = area[region]
        if ra.sum() > min_area * total and (n[region] * ra[:, None]).sum(0) @ pn / ra.sum() > .9 \
                and really_flat(m4[region], centre[region], ra, pn):
            label[region] = len(planes)
            planes.append((*pn, pd))
    planes = np.array(planes).reshape(-1, 4)
    if len(planes):
        label = widen(v, f, label, planes, n, i, j, half_edges(f)[a], tol)
    return label, planes, float(area[label >= 0].sum() / total)


def really_flat(m, centre, area, pn):
    """False for a piece of a curved surface: there the normals turn steadily from one side to the other."""
    w = area / area.sum()
    if (np.degrees(np.arccos(np.clip(m @ pn, -1, 1))) * w).sum() > 6.5:
        return False
    axes = np.linalg.svd(pn[None])[2][1:]
    q, t = (centre - w @ centre) @ axes.T, m @ axes.T
    spread, u = np.linalg.eigh((q * w[:, None]).T @ q)
    root = np.sqrt(w)[:, None]
    slope = np.linalg.lstsq(q @ u * root, (t - w @ t) * root, rcond=None)[0]
    return np.degrees(np.abs(slope) * np.sqrt(12 * np.maximum(spread, 0))[:, None]).max() < 14


def widen(v, f, label, planes, n, i, j, edge, tol):
    """Lets the planes grow over the rounded rims between them, then straightens the borders."""
    frm, to = np.r_[i, j], np.r_[j, i]
    count, k = len(f), len(planes) + 1

    def distance(faces, plane):
        return np.abs(np.einsum("ijk,ik->ij", v[f[faces]], planes[plane, :3]) - planes[plane, 3:4]).max(1)

    for _ in range(10):
        s = (label[frm] < 0) & (label[to] >= 0)
        a, p = frm[s], label[to[s]]
        if not len(a):
            break
        d = distance(a, p)
        good = (d < 1.6 * tol) & ((n[a] * planes[p, :3]).sum(1) > .3)
        a, p, d = a[good], p[good], d[good]
        if not len(a):
            break
        o = np.lexsort((d, a))
        u, first = np.unique(a[o], return_index=True)
        label[u] = p[o][first]
    length = np.tile(np.linalg.norm(v[edge[:, 0]] - v[edge[:, 1]], axis=1), 2)
    for _ in range(6):
        h = coo_matrix((length, (frm, label[to] % k)), (count, k)).tocsr()
        best, most = np.asarray(h.argmax(1)).ravel(), np.asarray(h.max(1).todense()).ravel()
        s = np.flatnonzero((most > .6 * np.asarray(h.sum(1)).ravel()) & (best != label % k) & (best < k - 1))
        s = s[distance(s, best[s]) < 1.6 * tol] if len(s) else s
        if not len(s):
            break
        label[s] = best[s]
    return label


def flatten(v, f, label, planes, tol):
    """Moves the points onto their plane; where two or three planes meet, onto the shared edge or corner."""
    nv, owner = len(v), np.repeat(label, 3)
    s = owner >= 0
    pair, times = np.unique(np.stack([f.reshape(-1)[s], owner[s]], 1), axis=0, return_counts=True)
    vi, p = pair[:, 0], pair[:, 1]
    normal, gap = planes[p, :3], planes[p, 3] - (planes[p, :3] * v[vi]).sum(1)
    a, b = np.zeros((nv, 3, 3)), np.zeros_like(v)
    np.add.at(a, vi, np.einsum("ij,ik->ijk", normal, normal))
    np.add.at(b, vi, normal * gap[:, None])
    w, u = np.linalg.eigh(a)
    inv = np.where(w > .12, 1 / np.maximum(w, 1e-9), 0)  # nearly parallel planes must not slide a point sideways
    move = np.einsum("ijk,ik->ij", u, inv * np.einsum("ikj,ik->ij", u, b))
    main = np.full(nv, -1)
    o = np.lexsort((times, vi))
    main[vi[o]] = p[o]
    far = np.flatnonzero((np.linalg.norm(move, axis=1) > 2.5 * tol) & (main >= 0))
    q = planes[main[far]]
    move[far] = q[:, :3] * (q[:, 3] - (q[:, :3] * v[far]).sum(1))[:, None]
    adj, per = neighbours(f, nv)
    curved = main < 0
    for _ in range(12):  # the curved surroundings follow, so no step is left at the rim
        move[curved] = .85 * ((adj @ move) * per[:, None])[curved]
    return v + move


# ---------------------------------------------------------------- merging each flat area into a few faces

def cross2(a, b):
    return a[..., 0] * b[..., 1] - a[..., 1] * b[..., 0]


def simplify_line(p, eps):
    """Douglas-Peucker: True for the points that are needed to keep the line within eps."""
    keep = np.zeros(len(p), bool)
    keep[[0, -1]] = True
    todo = [(0, len(p) - 1)]
    while todo:
        a, b = todo.pop()
        if b - a < 2:
            continue
        d, q = p[b] - p[a], p[a + 1:b] - p[a]
        size = d @ d
        t = np.clip(q @ d / size, 0, 1) if size > 1e-18 else np.zeros(len(q))
        e = np.linalg.norm(q - t[:, None] * d, axis=1)
        k = int(e.argmax())
        if e[k] > eps:
            keep[a + 1 + k] = True
            todo += [(a, a + 1 + k), (a + 1 + k, b)]
    return keep


def outline(tris, uv, nv):
    """The border of a region as closed loops of point numbers, or None."""
    e = half_edges(tris).astype(np.int64)
    border = e[~np.isin(e[:, 0] * nv + e[:, 1], e[:, 1] * nv + e[:, 0])]
    following, loops = {}, []
    for a, b in border.tolist():
        following.setdefault(a, []).append(b)
    while following:
        start = x = next(iter(following))
        loop, before = [start], None
        while True:
            options = following[x]
            if len(options) > 1 and before is not None:  # two loops touch here: the sharpest right turn keeps them apart
                d = uv(x) - uv(before)
                turn = [np.arctan2(cross2(d, uv(y) - uv(x)), d @ (uv(y) - uv(x))) for y in options]
                y = options.pop(int(np.argmin(turn)))
            else:
                y = options.pop()
            if not options:
                del following[x]
            before, x = x, y
            if x == start:
                break
            if x not in following:
                return None
            loop.append(x)
        loops.append(loop)
    return loops


def triangulate(pts, outer, holes):
    """Ear clipping with holes. pts: {number: 2D point}; outer runs counter-clockwise, holes clockwise."""
    poly = list(outer)
    for hole in sorted(holes, key=lambda h: -max(pts[i][0] for i in h)):  # cut a bridge to every hole
        m = max(range(len(hole)), key=lambda i: pts[hole[i]][0])
        p = pts[hole[m]]
        q, h = np.array([pts[i] for i in poly]), np.array([pts[i] for i in hole])
        s, e = np.concatenate([q, h]), np.concatenate([np.roll(q, -1, 0), np.roll(h, -1, 0)])
        for j in np.argsort(((q - p) ** 2).sum(1)):
            b, prev, nxt = q[j], q[j - 1], q[(j + 1) % len(q)]
            in1, in2 = cross2(nxt - b, p - b) > 0, cross2(b - prev, p - prev) > 0
            if not ((in1 and in2) if cross2(b - prev, nxt - b) >= 0 else (in1 or in2)):
                continue
            side1 = cross2(b - p, s - p) * cross2(b - p, e - p)
            side2 = cross2(e - s, p - s) * cross2(e - s, b - s)
            if not ((side1 < -1e-20) & (side2 < -1e-20)).any():
                break
        else:
            return None
        poly = poly[:j + 1] + hole[m:] + hole[:m + 1] + poly[j:]
    xy, left, tris = np.array([pts[i] for i in poly]), list(range(len(poly))), []
    while len(left) > 3:
        y = xy[left]
        a, c, size = np.roll(y, 1, 0), np.roll(y, -1, 0), len(left)
        area = cross2(y - a, c - y)
        shape = area / (((y - a) ** 2).sum(1) + ((c - y) ** 2).sum(1) + ((a - c) ** 2).sum(1) + 1e-30)
        shape[area <= 1e-13] = -1
        inner, cut = y[area <= 1e-13], None
        for j in np.argsort(-shape):
            if shape[j] <= 0:
                break
            p, q, r = a[j], y[j], c[j]
            at_corner = np.min([np.abs(inner - x).sum(1) for x in (p, q, r)], axis=0) < 1e-12
            inside = (cross2(q - p, inner - p) >= -1e-14) & (cross2(r - q, inner - q) >= -1e-14) & \
                     (cross2(p - r, inner - r) >= -1e-14)
            if not (inside & ~at_corner).any():
                cut = int(j)
                break
        if cut is None:
            straight = np.flatnonzero(np.abs(area) <= 1e-13)
            if not len(straight):
                return None
            cut = int(straight[0])
        tris.append((poly[left[cut - 1]], poly[left[cut]], poly[left[(cut + 1) % size]]))
        left.pop(cut)
    tris.append(tuple(poly[i] for i in left))
    return [t for t in tris if len(set(t)) == 3]


def even_out(tris, pts):
    """Delaunay edge flips: turns slivers into well-shaped triangles."""
    tris = [list(t) for t in tris]
    owner = {(t[k], t[(k + 1) % 3]): i for i, t in enumerate(tris) for k in range(3)}
    todo, flips = [e for e in owner if e[0] < e[1] and (e[1], e[0]) in owner], 0

    def corner(a, b, c):
        u, w = pts[a] - pts[c], pts[b] - pts[c]
        return np.arctan2(abs(cross2(u, w)), u @ w)

    while todo and flips < 20000:
        a, b = todo.pop()
        i, j = owner.get((a, b)), owner.get((b, a))
        if i is None or j is None or i == j:
            continue
        c, d = [x for x in tris[i] if x not in (a, b)], [x for x in tris[j] if x not in (a, b)]
        if len(c) != 1 or len(d) != 1 or c == d:
            continue
        c, d = c[0], d[0]
        if (c, d) in owner or (d, c) in owner or corner(a, b, c) + corner(a, b, d) <= np.pi + 1e-9 \
                or cross2(pts[a] - pts[c], pts[d] - pts[c]) <= 1e-14 or cross2(pts[d] - pts[c], pts[b] - pts[c]) <= 1e-14:
            continue
        flips += 1
        tris[i], tris[j] = [c, a, d], [c, d, b]
        del owner[(a, b)], owner[(b, a)]
        for q in (i, j):
            for k in range(3):
                owner[(tris[q][k], tris[q][(k + 1) % 3])] = q
        todo += [e for e in ((a, d), (d, b), (b, c), (c, a)) if (e[1], e[0]) in owner]
    return tris


def merge_planes(v, f, label, planes, eps):
    """Replaces the triangles of each flat region by as few as possible. Neighbours share the same border points,
    so the mesh stays closed. A region that cannot be rebuilt keeps its triangles."""
    nv, count = len(v), len(f)
    a, b = edge_pairs(f, nv)
    i, j = a // 3, b // 3
    label = label.copy()
    for _ in range(8):
        s = (label[i] == label[j]) & (label[i] >= 0)
        part = groups(i[s], j[s], count)
        ids, size = np.unique(part[label >= 0], return_counts=True)
        region = np.where((label >= 0) & np.isin(part, ids[size >= 4]), part, -1)
        around = np.unique(np.stack([f.reshape(-1), np.repeat(region, 3)], 1), axis=0)
        fixed = np.bincount(around[:, 0], minlength=nv) >= 3
        fixed[around[around[:, 1] < 0, 0]] = True
        keep, done, loops_of, bad = fixed.copy(), set(), {}, []
        for r in np.unique(region[region >= 0]):
            inside = np.flatnonzero(region == r)
            pn = planes[label[inside[0]], :3]
            axes = np.linalg.svd(pn[None])[2][1:]
            if np.linalg.det(np.vstack([axes, pn])) < 0:
                axes = axes[::-1]
            loops = outline(f[inside], lambda x: axes @ v[x], nv)
            if loops is None:
                bad.append(r)
                continue
            loops_of[r] = axes, loops
            for loop in loops:
                stops = [q for q, x in enumerate(loop) if fixed[x]]
                if len(stops) < 2:
                    s = stops[0] if stops else int(np.argmin(loop))
                    stops = sorted({s, int(np.linalg.norm(v[loop] - v[loop[s]], axis=1).argmax())})
                    keep[[loop[q] for q in stops]] = True
                for s, e in zip(stops, stops[1:] + stops[:1]):
                    line = loop[s:e + 1] if e > s else loop[s:] + loop[:e + 1]
                    key = (min(line[0], line[-1]), max(line[0], line[-1]), min(line[1:-1], default=-1))
                    if len(line) > 2 and key not in done:  # each border is simplified once, for both sides
                        done.add(key)
                        line = np.array(line if line[0] <= line[-1] else line[::-1])
                        keep[line[simplify_line(v[line], eps)]] = True
        out, kinds = [f[region < 0]], [label[region < 0]]
        for r, (axes, loops) in loops_of.items():
            loops = [c for c in ([x for x in c if keep[x]] for c in loops) if len(c) >= 3]
            pts = {x: axes @ v[x] for c in loops for x in c}
            size = [.5 * sum(cross2(pts[c[q - 1]], pts[c[q]]) for q in range(len(c))) for c in loops]
            outer = [c for c, s in zip(loops, size) if s > 0]
            tris = triangulate(pts, outer[0], [c for c, s in zip(loops, size) if s <= 0]) if len(outer) == 1 else None
            if tris:
                got = sum(.5 * cross2(pts[q] - pts[p], pts[s] - pts[p]) for p, q, s in tris)
                if abs(got - sum(size)) <= .01 * abs(sum(size)) + 1e-9:
                    out.append(np.array(even_out(tris, pts)))
                    kinds.append(np.full(len(tris), label[np.flatnonzero(region == r)[0]]))
                    continue
            bad.append(r)
        if not bad:
            f = np.concatenate(out)
            break
        label[np.isin(region, bad)] = -1
    else:
        kinds = [label]
    used, inv = np.unique(f, return_inverse=True)
    return v[used], inv.reshape(-1, 3), np.concatenate(kinds)


def raise_steps(v, f, label, planes, least=2e-4):
    """Where two parallel planes touch (an iron band on a wooden side), they cannot share their border points. Each gets its own,
    with a low wall between them."""
    start = {e: h for h, e in enumerate(map(tuple, half_edges(f).tolist()))}
    corner, points, extra = f.reshape(-1).copy(), v.copy(), []
    pair = np.unique(np.stack([f.reshape(-1), np.repeat(label, 3)], 1)[np.repeat(label, 3) >= 0], axis=0)[:, 0]
    at = {}
    for x in np.unique(pair[1:][pair[1:] == pair[:-1]]).tolist():
        at[x] = []
    for h, x in enumerate(f.reshape(-1).tolist()):
        if x in at:
            at[x].append(h)
    parallel = planes[:, :3] @ planes[:, :3].T > np.cos(np.radians(28))
    for x, around in at.items():
        fan = [around[0]]  # the corners around the point, in order
        while len(fan) <= len(around):
            t, k = divmod(fan[-1], 3)
            h = start.get((x, int(f[t, (k + 2) % 3])))
            if h is None or h == fan[0]:
                break
            fan.append(h)
        if h is None or len(fan) != len(around):
            continue
        kind = [int(label[h // 3]) for h in fan]
        ids = sorted({k for k in kind if k >= 0}, key=lambda k: -kind.count(k))
        height = {k: float(planes[k, :3] @ v[x] - planes[k, 3]) for k in ids}
        split = next(((a, b) for q, a in enumerate(ids) for b in ids[q + 1:] if parallel[a, b] and abs(height[a] - height[b]) > least), None)
        if split is None:
            continue
        side = {k: int(abs(height[k] - height[split[1]]) < abs(height[k] - height[split[0]])) for k in ids if parallel[split[0], k]}
        group = [side.get(k, -1) for k in kind]
        for _ in range(2):
            for q in range(len(group)):  # the other faces around the point go with the one before them
                group[q] = group[q - 1] if group[q] < 0 else group[q]
        while True:
            turns = [q for q in range(len(group)) if group[q] != group[q - 1]]
            if len(turns) <= 2:
                break
            a, b = min(zip(turns, turns[1:] + [turns[0] + len(group)]), key=lambda t: t[1] - t[0])
            for q in range(a, b):
                group[q % len(group)] ^= 1
        if not turns:
            continue
        for g in (0, 1):
            own = {k for k, s in zip(kind, group) if s == g and k >= 0 and side.get(k, g) == g} or {split[g]}
            own |= {k for k in ids if k not in side}
            own = planes[sorted(own)]
            w, u = np.linalg.eigh(own[:, :3].T @ own[:, :3])
            move = u @ (np.where(w > .12, 1 / np.maximum(w, 1e-9), 0) * (u.T @ (own[:, :3].T @ (own[:, 3] - own[:, :3] @ v[x]))))
            if np.linalg.norm(move) > .02:
                move = -height[split[g]] * planes[split[g], :3]
            if g:
                extra.append(v[x] + move)
                corner[[h for h, s in zip(fan, group) if s]] = len(v) + len(extra) - 1
            else:
                points[x] = v[x] + move
    if not extra:
        return v, f, label
    a, b = edge_pairs(f, len(v))

    def after(h):
        return h // 3 * 3 + (h + 1) % 3
    here, there, there2, here2 = corner[a], corner[after(a)], corner[b], corner[after(b)]
    walls = np.concatenate([np.stack([there, here, here2], 1)[here != here2],
                            np.stack([there, here2, there2], 1)[there != there2]])
    return np.concatenate([points, extra]), np.concatenate([corner.reshape(-1, 3), walls]), \
        np.concatenate([label, np.full(len(walls), -1)])


# ---------------------------------------------------------------- quads (QRemeshify)

def find_qremeshify():
    """The folder with QRemeshify's library, or None. Looks in C:\\AI\\QRemeshify and in Blender's extensions."""
    root = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".."))
    found = []
    for place in filter(None, (os.environ.get("QREMESHIFY_DIR"), os.path.join(root, "QRemeshify"))):
        found += glob.glob(os.path.join(glob.escape(place), "**", "lib_quadwild.dll"), recursive=True)
    if not found:
        base = glob.escape(os.path.join(os.environ.get("APPDATA", ""), "Blender Foundation", "Blender"))
        for pattern in ("*/extensions/*/qremeshify/lib", "*/scripts/addons/*emeshify*/lib"):
            found += glob.glob(os.path.join(base, *pattern.split("/"), "lib_quadwild.dll"))
        found.sort(key=os.path.getmtime)
    return os.path.dirname(found[-1]) if found else None


def load_qremeshify(folder):
    import importlib.util
    spec = importlib.util.spec_from_file_location("qremeshify_lib", os.path.join(folder, "__init__.py"),
                                                  submodule_search_locations=[folder])
    module = importlib.util.module_from_spec(spec)
    sys.modules["qremeshify_lib"] = module
    spec.loader.exec_module(module)
    return module


def write_obj(path, v, f):
    with open(path, "w") as o:
        np.savetxt(o, v, "v %.6f %.6f %.6f")
        np.savetxt(o, f + 1, "f" + " %d" * f.shape[1])


def read_quads(path):
    v, f = [], []
    with open(path) as o:
        for line in o:
            t = line.split()
            if t and t[0] == "v":
                v.append([float(x) for x in t[1:4]])
            elif t and t[0] == "f" and len(t) == 5:
                f.append([int(x.split("/")[0]) - 1 for x in t[1:]])
    f = np.array(f, np.int64).reshape(-1, 4)
    s = np.sort(f, 1)
    return np.array(v).reshape(-1, 3), f[(s[:, 1:] != s[:, :-1]).all(1)]


def write_sharp_edges(path, v, f, label, planes):
    """The edges of the planes, in the format QuadWild reads: convex, face, edge of the face."""
    a, b = edge_pairs(f, len(v))
    i, j = a // 3, b // 3
    n, area, c = face_geometry(v, f)
    side = np.where((label >= 0)[:, None], planes[label, :3] if len(planes) else n, n)
    angle = np.degrees(np.arccos(np.clip((side[i] * side[j]).sum(1), -1, 1)))
    flat = (label[i] >= 0).astype(int) + (label[j] >= 0)  # 2: between two planes, 1: where a plane meets a curved part
    s = (label[i] != label[j]) & np.where(flat == 2, angle > EDGE_ANGLE, (flat == 1) & (angle > 50))
    # A curved part counts only if it really turns away. Beyond a shallow step, the surface soon runs on in the same direction.
    rim = np.flatnonzero(s & (flat == 1))
    if len(rim):
        tree = cKDTree(c)
        for k, near in zip(rim, tree.query_ball_point((c[i[rim]] + c[j[rim]]) / 2, .03)):
            own = max(label[i[k]], label[j[k]])
            near = np.array(near)
            near = near[label[near] != own]
            s[k] = unit((n[near] * area[near, None]).sum(0)) @ planes[own, :3] < np.cos(np.radians(50))
    convex = ((c[j] - c[i]) * n[i]).sum(1) < 0
    with open(path, "w") as o:
        o.write(f"{s.sum()}\n")
        np.savetxt(o, np.stack([convex[s], i[s], a[s] % 3], 1), "%d,%d,%d")
    return int(s.sum())


def make_quads(folder, v, f, target, label, planes, sharp, work, report):
    lib = load_qremeshify(folder)
    path = os.path.join(work, "mesh.obj")
    write_obj(path, v, f)
    qw = lib.Quadwild(path)
    sharp = sharp and write_sharp_edges(qw.sharp_path, v, f, label, planes) > 0
    report(.15, "quads: even triangles")
    qw.remeshAndField(remesh=True, enableSharp=bool(sharp), sharpAngle=EDGE_ANGLE)
    with open(qw.remeshed_path) as o:
        dense = sum(line.startswith("f ") for line in o)
    report(.5, "quads: patches")
    qw.trace()
    # The number of quads follows base + slope / scale^2. The first guess is corrected from the measured result.
    base, slope, best, tried = .06 * dense, .43 * dense, None, []
    for step in range(3):
        scale = float(np.clip(np.sqrt(slope / max(target - base, .04 * target)), .15, 6))
        report(.7 + .08 * step, "quads: building")
        qw.quadrangulate(
            enableSmoothing=True, scaleFact=scale, fixedChartClusters=0, alpha=.3, ilpMethod="LEASTSQUARES",
            timeLimit=200, gapLimit=0.0, minimumGap=.4, isometry=True, regularityQuadrilaterals=True,
            regularityNonQuadrilaterals=True, regularityNonQuadrilateralsWeight=.9, alignSingularities=True,
            alignSingularitiesWeight=.1, repeatLosingConstraintsIterations=True, repeatLosingConstraintsQuads=False,
            repeatLosingConstraintsNonQuads=False, repeatLosingConstraintsAlign=True, hardParityConstraint=True,
            flowConfig="SIMPLE", satsumaConfig="DEFAULT", callbackTimeLimit=[3, 5, 10, 20, 30, 60, 90, 120],
            callbackGapLimit=[.005, .02, .05, .1, .15, .2, .25, .3])  # QRemeshify's defaults, but alpha is .3
                                                                      # (not .005): lines on flat sides are twice as straight
        if not os.path.exists(qw.output_smoothed_path):
            break
        result = read_quads(qw.output_smoothed_path)
        os.remove(qw.output_smoothed_path)
        got = len(result[1])
        if best is None or abs(got - target) < abs(len(best[1]) - target):
            best = result
        tried.append((1 / scale ** 2, got))
        if abs(got - target) < .12 * target:
            break
        if len(tried) > 1 and abs(tried[-1][0] - tried[-2][0]) > 1e-6:
            slope = max((tried[-1][1] - tried[-2][1]) / (tried[-1][0] - tried[-2][0]), .05 * dense)
        base = got - slope / scale ** 2
    return best


def closest_on_triangles(p, a, b, c):
    ab, ac, ap, bp, cp = b - a, c - a, p - a, p - b, p - c
    d1, d2, d3, d4, d5, d6 = ((x * y).sum(-1) for x, y in ((ab, ap), (ac, ap), (ab, bp), (ac, bp), (ab, cp), (ac, cp)))
    va, vb, vc = d3 * d6 - d5 * d4, d5 * d2 - d1 * d6, d1 * d4 - d3 * d2

    def div(x, y):
        return (x / np.where(np.abs(y) < 1e-30, 1e-30, y))[..., None]

    r = a + div(vb, va + vb + vc) * ab + div(vc, va + vb + vc) * ac
    for where, point in (((va <= 0) & (d4 >= d3) & (d5 >= d6), b + div(d4 - d3, d4 - d3 + d5 - d6) * (c - b)),
                         ((vb <= 0) & (d2 >= 0) & (d6 <= 0), a + div(d2, d2 - d6) * ac),
                         ((vc <= 0) & (d1 >= 0) & (d3 <= 0), a + div(d1, d1 - d3) * ab),
                         ((d6 >= 0) & (d5 <= d6), c), ((d3 >= 0) & (d4 <= d3), b), ((d1 <= 0) & (d2 <= 0), a)):
        r[where] = point[where]
    return r


def pull_to_surface(x, quads, v, f, rounds):
    """QuadWild smooths its result, which rounds it off a little. This puts the points back on the original surface."""
    a, b, c = v[f[:, 0]], v[f[:, 1]], v[f[:, 2]]
    n, _, centre = face_geometry(v, f)
    tree, k = cKDTree(centre), min(24, len(f))
    adj, per = neighbours(quads, len(x))

    def normals():
        fn, out = np.cross(x[quads[:, 2]] - x[quads[:, 0]], x[quads[:, 3]] - x[quads[:, 1]]), np.zeros_like(x)
        for q in range(4):
            np.add.at(out, quads[:, q], fn)
        return unit(out)

    for step in range(rounds):
        near = tree.query(x, k)[1].reshape(len(x), k)
        p = np.repeat(x[:, None], k, 1)
        hit = closest_on_triangles(p, a[near], b[near], c[near])
        d = np.linalg.norm(hit - p, axis=2) + 10 * ((n[near] * normals()[:, None]).sum(-1) < -.2)  # not through thin parts
        x = hit[np.arange(len(x)), d.argmin(1)]
        if step < rounds - 1:
            vn, d = normals(), (adj @ x) * per[:, None] - x
            x = x + .4 * (d - (d * vn).sum(1, keepdims=True) * vn)
    return x


def fill_holes(q, nv, longest=64):
    """QuadWild can leave small holes at thin spikes. Closes them with quads; returns the new quads and leftover triangles."""
    e = half_edges(q).astype(np.int64)
    following, new, extra = {}, [], []
    for a, b in e[~np.isin(e[:, 0] * nv + e[:, 1], e[:, 1] * nv + e[:, 0])].tolist():
        following.setdefault(b, []).append(a)  # against the direction of the border, so the patch faces outwards
    while following:
        path = [next(iter(following))]
        while path:
            options = following.get(path[-1])
            if not options:
                break
            x = options.pop()
            if not options:
                del following[path[-1]]
            if x in path:  # a closed loop: cut it off and fill it
                k = path.index(x)
                loop, path = path[k:], path[:k + 1] if k else []
                if 3 <= len(loop) <= longest:
                    new += [(loop[0], loop[i], loop[i + 1], loop[i + 2]) for i in range(1, len(loop) - 2, 2)]
                    if len(loop) % 2:
                        extra.append((loop[0], loop[-2], loop[-1]))
            else:
                path.append(x)
    return np.concatenate([q, np.array(new, np.int64).reshape(-1, 4)]), np.array(extra, np.int64).reshape(-1, 3)


def split_quads(v, q):
    """Two triangles per quad, always (a, b, c) and (a, c, d), cut along the diagonal that bends least."""
    def even(a, b, c, d):
        return (unit(np.cross(v[b] - v[a], v[c] - v[a])) * unit(np.cross(v[c] - v[a], v[d] - v[a]))).sum(1)
    turned = np.roll(q, -1, 1)
    q = np.where((even(*q.T) < even(*turned.T) - 1e-6)[:, None], turned, q)
    return np.stack([q[:, [0, 1, 2]], q[:, [0, 2, 3]]], 1).reshape(-1, 3)


def intact(v, tris, area, opened):
    """Does the result still look like the model? No new holes, and about the same surface."""
    return len(tris) > 0 and open_edges(tris, len(v)) <= opened and abs(face_geometry(v, tris)[1].sum() / area - 1) < .15


# ---------------------------------------------------------------- the separate process

def worker(source, target, options):
    opt = json.loads(options)
    started, progress = time.time(), target + ".progress"

    def report(part, text):
        with open(progress + ".new", "w") as o:
            json.dump([part, text], o)
        for _ in range(20):
            try:
                return os.replace(progress + ".new", progress)
            except OSError:  # ComfyUI is reading it at this very moment
                time.sleep(.05)

    data = np.load(source)
    v, f = data["v"].astype(np.float64), data["f"].astype(np.int64)
    middle, size = (v.max(0) + v.min(0)) / 2, float((v.max(0) - v.min(0)).max()) or 1.0
    v, f = weld((v - middle) / size, f)
    area, opened, note = face_geometry(v, f)[1].sum(), open_edges(f, len(v)), []
    label, planes, tol = np.full(len(f), -1), np.zeros((0, 4)), opt["tolerance"]
    if opt["flat"]:
        report(.02, "flat surfaces")
        label, planes, part = find_planes(v, f, tol)
        if len(planes):
            v = flatten(v, f, label, planes, tol)
        note.append(f"{len(planes)} flat surfaces ({part:.0%})")
    if opt["quads"]:
        result = None
        for sharp in ([True, False] if len(planes) else [False]):
            got = make_quads(opt["folder"], v, f, opt["count"], label, planes, sharp, os.path.dirname(target), report)
            if got is None or not len(got[1]):
                continue
            q, extra = fill_holes(got[1], len(got[0])) if not opened else (got[1], np.zeros((0, 3), np.int64))
            x = pull_to_surface(got[0], q, v, f, 1 if sharp else 6)
            tris = np.concatenate([split_quads(x, q), extra])
            if intact(x, tris, area, opened):
                result = x, tris, len(q)
                break
        if result is None:
            raise RuntimeError("QRemeshify could not rebuild this model. Set QUADS to false, or try another VARIATION (seed).")
        v, f, quads = result
        note.append(f"{quads:,} quads")
    else:
        if len(planes):
            x, tris, kind = merge_planes(v, f, label, planes, tol * .35)
            if intact(x, tris, area, opened):
                v, f = x, tris
                x, tris, _ = raise_steps(v, f, kind, planes)
                if intact(x, tris, area, opened):
                    v, f = x, tris
            else:
                note.append("flattened, not merged")
        note.append(f"{len(f):,} triangles")
    np.savez(target, v=(v * size + middle).astype(np.float32), f=f.astype(np.int32))
    report(1, ", ".join(note) + f", {time.time() - started:.0f} s")


if __name__ == "__main__":
    worker(*sys.argv[1:4])
else:
    # ------------------------------------------------------------ the ComfyUI side
    import logging
    import shutil
    import subprocess
    import tempfile

    import torch
    from PIL import Image

    import comfy.model_management
    import comfy.utils
    import folder_paths
    from comfy_api.latest import IO, ComfyExtension
    from comfy_extras import nodes_mesh_postprocess as mesh_nodes
    from comfy_extras.nodes_save_3d import get_mesh_batch_item, pack_variable_mesh_batch
    from server import PromptServer

    def show(node, text):
        if node.hidden and node.hidden.unique_id:
            PromptServer.instance.send_progress_text(text, node.hidden.unique_id)

    def run_worker(v, f, options, node):
        work = tempfile.mkdtemp(prefix="mesh_cleanup_")
        try:
            source, target, log = (os.path.join(work, x) for x in ("in.npz", "out.npz", "log.txt"))
            np.savez(source, v=v, f=f)
            bar, shown = comfy.utils.ProgressBar(100), None
            with open(log, "w") as out:
                p = subprocess.Popen([sys.executable, "-s", os.path.abspath(__file__), source, target, json.dumps(options)],
                                     stdout=out, stderr=subprocess.STDOUT, cwd=work,
                                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                try:
                    while p.poll() is None:
                        comfy.model_management.throw_exception_if_processing_interrupted()
                        time.sleep(.3)
                        try:
                            with open(target + ".progress") as o:
                                state = json.load(o)
                        except (OSError, ValueError):
                            continue
                        if state != shown:
                            shown = state
                            bar.update_absolute(int(state[0] * 100), 100)
                            show(node, state[1])
                finally:
                    if p.poll() is None:  # cancelled
                        p.kill()
                        p.wait()
            if p.returncode or not os.path.exists(target):
                with open(log, errors="replace") as o:
                    tail = o.read().strip().splitlines()[-12:]
                logging.error("Mesh Cleanup failed:\n%s", "\n".join(tail))
                known = tail and tail[-1].startswith("RuntimeError: ")
                raise RuntimeError("Mesh Cleanup: " + (tail[-1][14:] if known else
                                   f"the helper stopped (exit code {p.returncode}). The details are in the ComfyUI window."))
            with open(target + ".progress") as o:
                text = json.load(o)[1]
            show(node, text)
            logging.info("Mesh Cleanup: %s", text)
            with np.load(target) as data:
                return data["v"], data["f"]
        finally:
            shutil.rmtree(work, ignore_errors=True)

    class MeshCleanup(IO.ComfyNode):
        @classmethod
        def define_schema(cls):
            return IO.Schema(
                node_id="MeshCleanup", display_name="Mesh Cleanup (flat surfaces, quads)", category="3d/mesh",
                description="Makes nearly flat areas truly flat with sharp edges, and / or rebuilds the mesh from quads with "
                            "QRemeshify. Put it after Decimate Mesh, before the UV unwrap. With both off, the mesh passes through.",
                inputs=[
                    IO.Mesh.Input("mesh"),
                    IO.Boolean.Input("flat_surfaces", default=False, tooltip="For furniture, crates, buildings. Off for characters."),
                    IO.Boolean.Input("quads", default=False, tooltip="Needs QRemeshify: " + QREMESHIFY_URL),
                    IO.Int.Input("quad_count", default=10_000, min=500, max=100_000, step=500,
                                 tooltip="About this many quads. A complicated model cannot go below a few thousand."),
                    IO.Float.Input("flat_tolerance", default=.004, min=.0005, max=.02, step=.0005, round=False, advanced=True,
                                   tooltip="How uneven a flat surface may be, compared to the size of the model. .004 = 0.4%"),
                ],
                outputs=[IO.Mesh.Output("mesh"),
                         IO.Float.Output(display_name="crease_angle", tooltip="For Unwrap (Mesh Cleanup). 180 = smooth shading")],
                hidden=[IO.Hidden.unique_id])

        @classmethod
        def execute(cls, mesh, flat_surfaces, quads, quad_count, flat_tolerance=.004):
            if not (flat_surfaces or quads):
                show(cls, "off")
                return IO.NodeOutput(mesh, 180.0)
            folder = find_qremeshify() if quads else None
            if quads and not folder:
                raise RuntimeError("QUADS needs QRemeshify, and it is not installed. Download it from " + QREMESHIFY_URL + " and "
                                   "install it in Blender (Edit > Preferences > Add-ons > Install from Disk), or unpack it to "
                                   "C:\\AI\\QRemeshify. Or set QUADS to false.")
            out_v, out_f, limit = [], [], MAX_INPUT["quads" if quads else "flat"]
            for i in range(mesh.vertices.shape[0]):
                v, f, *_ = get_mesh_batch_item(mesh, i)
                if f.shape[0] > limit:
                    device = comfy.model_management.get_torch_device()
                    v, f, _ = mesh_nodes.qem_simplify(v.to(device), f.to(device), limit, colors=None, config=mesh_nodes.QEMConfig())
                v, f = run_worker(v.cpu().numpy(), f.cpu().numpy(), dict(
                    flat=flat_surfaces, quads=quads, count=quad_count, tolerance=flat_tolerance, folder=folder), cls)
                out_v.append(torch.from_numpy(v))
                out_f.append(torch.from_numpy(f))
            return IO.NodeOutput(pack_variable_mesh_batch(out_v, out_f), CREASE_ANGLE if flat_surfaces else 180.0)

    def quad_starts(faces):
        """Where the two triangles of each quad begin. split_quads writes them one after the other: (a, b, c) (a, c, d)."""
        match = ((faces[:-1, 0] == faces[1:, 0]) & (faces[:-1, 2] == faces[1:, 1])).tolist()
        starts, i = [], 0
        while i < len(match):
            if match[i]:
                starts.append(i)
                i += 1
            i += 1
        return np.array(starts, np.int64)

    def keep_quads_whole(cluster):
        """Wraps ComfyUI's chart segmentation: both halves of a quad end up in the same UV island."""
        def wrapped(mesh, *args, **kwargs):
            chart = cluster(mesh, *args, **kwargs)
            c, beside = chart.cpu().numpy().copy(), mesh.face_face.cpu().numpy()
            starts = quad_starts(mesh.faces.cpu().numpy())
            c[starts + 1] = c[starts]
            a, k = np.nonzero(beside >= 0)
            b = beside[a, k]
            s = c[a] == c[b]
            return torch.from_numpy(groups(a[s], b[s], len(c)).astype(np.int64)).to(chart)
        return wrapped

    def crease_normals(v, f, angle, quads):
        """Smooth shading with hard edges above the angle, also across UV seams.
        Returns which points to copy, the new faces and the normal of every new point."""
        point = np.unique(np.round(v / (np.ptp(v, axis=0).max() * 1e-6 + 1e-30)).astype(np.int64), axis=0,
                          return_inverse=True)[1].reshape(-1)[f]
        n, area, _ = face_geometry(v, f)
        a, b = edge_pairs(point, len(v))
        i, j = a // 3, b // 3
        half = np.zeros(len(f) + 1, bool)
        if quads:
            half[quad_starts(f)] = True
        # In one plane? Measured by how far the next point lies from the larger face: the direction of a long thin face is only noise.
        wider = area[i] >= area[j]
        face, h = np.where(wider, i, j), np.where(wider, b, a)
        tip = v[f.reshape(-1)[h // 3 * 3 + (h + 2) % 3]].astype(np.float64)
        flat = 1e-5 * np.ptp(v, axis=0).max()
        level = np.abs(((tip - v[f[face, 0]]) * n[face]).sum(1)) < flat
        level &= ((n[i] * n[j]).sum(1) > 0) | (np.minimum(area[i], area[j]) < 1e-3 * np.maximum(area[i], area[j]))
        s = ((n[i] * n[j]).sum(1) >= np.cos(np.radians(angle))) | level
        # A face with no width lies in the planes on both sides of an edge. It belongs to the larger one, or it would join them.
        q = v[f].astype(np.float64)
        longest = np.linalg.norm(q - np.roll(q, 1, 1), axis=2).max(1)
        thin = 2 * area < 3 * flat * longest
        small, large = np.where(wider, j, i), np.maximum(area[i], area[j])
        at = np.flatnonzero(thin[i] | thin[j])
        order = at[np.lexsort((-large[at], small[at]))]
        best = order[np.unique(small[order], return_index=True)[1]]
        s[at] = level[at] = False
        s[best] = level[best] = True
        s |= (np.abs(i - j) == 1) & half[np.minimum(i, j)]  # never an edge across the middle of a quad
        # Every flat area counts with its full size and its own direction, so that the small faces next to it cannot bend its shading.
        part = groups(i[level], j[level], len(f))
        weight = np.bincount(part, area)[part]
        whole = np.zeros((part.max() + 1, 3))
        np.add.at(whole, part, n * area[:, None])
        n = unit(whole)[part]
        a, b, corner = a[s], b[s], point.reshape(-1)

        def after(h):
            return h // 3 * 3 + (h + 1) % 3
        # corners at the same point share their normal when smooth edges join their faces around that point
        level = corner[a] == corner[b]
        group = groups(np.r_[a, after(a)], np.r_[np.where(level, b, after(b)), np.where(level, after(b), b)], f.size)
        p = v[f].astype(np.float64)
        wide = np.arccos(np.clip((unit(np.roll(p, -1, 1) - p) * unit(np.roll(p, 1, 1) - p)).sum(-1), -1, 1)).reshape(-1)
        total = np.zeros((group.max() + 1, 3))
        np.add.at(total, group, np.repeat(n, 3, 0) * (wide * np.repeat(weight, 3))[:, None])
        _, first, inverse = np.unique(f.reshape(-1).astype(np.int64) * len(total) + group, return_index=True, return_inverse=True)
        return f.reshape(-1)[first], inverse.reshape(-1, 3), unit(total)[group[first]]

    class MeshCleanupUnwrap(mesh_nodes.UnwrapMesh):
        @classmethod
        def define_schema(cls):
            schema = super().define_schema()
            schema.node_id, schema.display_name = "MeshCleanupUnwrap", "Unwrap (Mesh Cleanup)"
            schema.description = "Unwrap Mesh UVs, but quads stay whole and edges above crease_angle are shaded sharp."
            schema.inputs.append(IO.Float.Input("crease_angle", default=180.0, min=0.0, max=180.0, step=1.0,
                                                tooltip="Connect it to Mesh Cleanup. 180 = smooth shading everywhere"))
            return schema

        @classmethod
        def execute(cls, mesh, segmenter, resolution, padding, weld_distance, crease_angle=180.0):
            faces = get_mesh_batch_item(mesh, 0)[1]
            quads = len(quad_starts(faces.cpu().numpy())) * 2 > .95 * len(faces)
            seg = mesh_nodes._uv_seg
            original = seg.cluster_charts_pec, seg.segment_charts
            try:
                if quads:
                    seg.cluster_charts_pec, seg.segment_charts = map(keep_quads_whole, original)
                out = super().execute(mesh, segmenter, resolution, padding, weld_distance).args[0]
            finally:
                seg.cluster_charts_pec, seg.segment_charts = original
            if crease_angle < 180:
                parts = []
                for i in range(out.vertices.shape[0]):
                    v, f, _, uv, _ = get_mesh_batch_item(out, i)
                    take, faces, normals = crease_normals(v.cpu().numpy(), f.cpu().numpy().astype(np.int64), crease_angle,
                                                           quads)
                    take = torch.from_numpy(take)
                    parts.append((v.cpu()[take], torch.from_numpy(faces.astype(np.int32)), uv.cpu()[take],
                                  torch.from_numpy(normals.astype(np.float32))))
                v, f, uv, n = map(list, zip(*parts))
                out = pack_variable_mesh_batch(v, f, uvs=uv, normals=n)
            return IO.NodeOutput(out)

    def drop_empty(faces, point_of):
        """Without the faces that have no area: a point used twice, or two faces back to back. Blender rejects the UVs because of them."""
        p = np.sort(point_of[faces], 1)
        _, which, times = np.unique(p, axis=0, return_inverse=True, return_counts=True)
        return faces[(p[:, 1:] != p[:, :-1]).all(1) & (times[which.reshape(-1)] == 1)]

    def write_textured_obj(path, points, faces, point_of, uv, normals, maps):
        name = os.path.splitext(os.path.basename(path))[0]
        with open(path[:-4] + ".mtl", "w") as o:
            o.write("newmtl model\nKd 1 1 1\n")
            for key, kind in (("map_Kd", "BaseColor"), ("map_Pr", "Roughness"), ("map_Pm", "Metallic"), ("map_Bump -bm 1.0", "Normal")):
                if kind in maps:
                    o.write(f"{key} {maps[kind]}\n")
        with open(path, "w") as o:
            o.write(f"mtllib {name}.mtl\no {name}\n")
            np.savetxt(o, points, "v %.6f %.6f %.6f")
            np.savetxt(o, uv, "vt %.6f %.6f")
            if normals is not None:
                np.savetxt(o, normals, "vn %.4f %.4f %.4f")
            o.write("usemtl model\ns 1\n")
            for part in faces:
                if len(part):
                    columns = [x for corner in part.T for x in [point_of[corner]] + [corner] * (2 if normals is not None else 1)]
                    np.savetxt(o, np.stack(columns, 1) + 1, "f" + (" %d/%d" + "/%d" * (normals is not None)) * part.shape[1])

    def write_usd(path, points, faces, point_of, uv, normals, maps):
        corner = np.concatenate([x.reshape(-1) for x in faces])

        def rows(a, form):
            return "[" + ", ".join(("(" + ", ".join([form] * a.shape[1]) + ")") % tuple(r) for r in a.tolist()) + "]"

        shader, textures = [], []
        for kind, target, output, space in (("BaseColor", "color3f inputs:diffuseColor", "float3 outputs:rgb", "sRGB"),
                                            ("Roughness", "float inputs:roughness", "float outputs:r", "raw"),
                                            ("Metallic", "float inputs:metallic", "float outputs:r", "raw"),
                                            ("Normal", "normal3f inputs:normal", "float3 outputs:rgb", "raw")):
            if kind in maps:
                shader.append(f"{target}.connect = </Model/Material/{kind}.{output.split()[1]}>")
                textures.append(f"""
        def Shader "{kind}"
        {{
            uniform token info:id = "UsdUVTexture"
            asset inputs:file = @./{maps[kind]}@
            token inputs:sourceColorSpace = "{space}"
            token inputs:wrapS = "repeat"
            token inputs:wrapT = "repeat"
            {"float4 inputs:scale = (2, 2, 2, 1)" if kind == "Normal" else ""}
            {"float4 inputs:bias = (-1, -1, -1, 0)" if kind == "Normal" else ""}
            float2 inputs:st.connect = </Model/Material/UV.outputs:result>
            {output}
        }}""")
        shading = "" if normals is None else \
            f'normal3f[] normals = {rows(normals[corner], "%.4f")} (interpolation = "faceVarying")'
        with open(path, "w") as o:
            o.write(f"""#usda 1.0
(
    defaultPrim = "Model"
    metersPerUnit = 1
    upAxis = "Y"
)

def Xform "Model" (kind = "component")
{{
    def Mesh "Mesh" (prepend apiSchemas = ["MaterialBindingAPI"])
    {{
        uniform token subdivisionScheme = "none"
        rel material:binding = </Model/Material>
        int[] faceVertexCounts = {[4] * len(faces[0]) + [3] * len(faces[1])}
        int[] faceVertexIndices = {point_of[corner].tolist()}
        point3f[] points = {rows(points, "%.6f")}
        texCoord2f[] primvars:st = {rows(uv[corner], "%.6f")} (interpolation = "faceVarying")
        {shading}
    }}

    def Material "Material"
    {{
        token outputs:surface.connect = </Model/Material/Surface.outputs:surface>

        def Shader "Surface"
        {{
            uniform token info:id = "UsdPreviewSurface"
            {(chr(10) + " " * 12).join(shader)}
            token outputs:surface
        }}

        def Shader "UV"
        {{
            uniform token info:id = "UsdPrimvarReader_float2"
            string inputs:varname = "st"
            float2 outputs:result
        }}{"".join(textures)}
    }}
}}
""")

    class MeshCleanupSaveQuads(IO.ComfyNode):
        @classmethod
        def define_schema(cls):
            return IO.Schema(
                node_id="MeshCleanupSaveQuads", display_name="Save Quads (USD, OBJ)", category="3d", is_output_node=True,
                description="Saves the mesh with real quads, because GLB can only hold triangles. The folder gets a USD file "
                            "(for Blender: the material is right at once), an OBJ (for everything else) and the textures.",
                inputs=[IO.Mesh.Input("mesh"), IO.Boolean.Input("enabled", default=True),
                        IO.String.Input("filename_prefix", default="3d/quads")],
                outputs=[], hidden=[IO.Hidden.unique_id])

        @classmethod
        def execute(cls, mesh, enabled, filename_prefix):
            if not enabled:
                show(cls, "off")
                return IO.NodeOutput()
            v, f, _, uv, n = (None if x is None else x.cpu().numpy() for x in get_mesh_batch_item(mesh, 0))
            output = folder_paths.get_output_directory()
            folder, name, *_ = folder_paths.get_save_image_path(filename_prefix, output)
            number = 1
            while os.path.exists(os.path.join(folder, f"{name}_{number:05}")):
                number += 1
            name = f"{name}_{number:05}"
            folder = os.path.join(folder, name)
            os.makedirs(folder)

            def save(image, kind):
                pixels = (image.cpu().numpy() * 255 + .5).clip(0, 255).astype(np.uint8)
                Image.fromarray(pixels).save(os.path.join(folder, f"{name}_{kind}.png"), compress_level=1)
                maps[kind] = f"{name}_{kind}.png"

            maps = {}
            if mesh.texture is not None:
                save(mesh.texture[0][..., :3], "BaseColor")
            if mesh.metallic_roughness is not None:
                save(mesh.metallic_roughness[0][..., 1], "Roughness")
                save(mesh.metallic_roughness[0][..., 2], "Metallic")
            if mesh.normal_map is not None:
                save(mesh.normal_map[0][..., :3], "Normal")

            spot = np.unique(np.concatenate([v, uv], 1), axis=0, return_inverse=True)[1].reshape(-1)
            starts, single = quad_starts(spot[f]), np.ones(len(f), bool)
            single[starts] = single[starts + 1] = False
            faces = np.concatenate([f[starts], f[starts + 1][:, 2:]], 1), f[single]
            # points that only differ in UV or shading become one point, so the faces stay connected
            _, first, same = np.unique(v, axis=0, return_index=True, return_inverse=True)
            faces = [drop_empty(x, same.reshape(-1)) for x in faces]
            uv = np.stack([uv[:, 0], 1 - uv[:, 1]], 1)
            for write, kind in ((write_textured_obj, "obj"), (write_usd, "usda")):
                write(os.path.join(folder, f"{name}.{kind}"), v[first], faces, same.reshape(-1), uv, n, maps)
            text = f"{len(starts):,} quads" + (f", {single.sum():,} triangles" if single.any() else "")
            show(cls, f"{text}\noutput\\{os.path.relpath(folder, output)}")
            logging.info("Save Quads: %s, %s", text, folder)
            return IO.NodeOutput()

    class MeshCleanupExtension(ComfyExtension):
        async def get_node_list(self):
            return [MeshCleanup, MeshCleanupUnwrap, MeshCleanupSaveQuads]

    async def comfy_entrypoint():
        return MeshCleanupExtension()
