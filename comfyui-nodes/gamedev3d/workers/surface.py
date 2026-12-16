"""Fine surface of a shape that a network describes as "inside or outside at this point". Only the neighbourhood of the surface is looked at, so 1024 cells per side fit on a normal graphics card.
Vertices are moved onto the exact surface afterwards, which keeps edges crisper than plain marching cubes."""
import torch

CORNERS = [(i & 1, i >> 1 & 1, i >> 2 & 1) for i in range(8)]
EDGES = [(a, b) for a in range(8) for b in range(a + 1, 8) if bin(a ^ b).count("1") == 1]


def _find(keys, q):
    i = torch.searchsorted(keys, q).clamp(max=len(keys) - 1)
    return i, keys[i] == q


def extract(field, resolution=1024, base=128, box=1.005, near=.95, report=lambda x: None):
    """field(points [N,3]) -> values [N], above 0 = inside. Returns vertices and faces (normals point outward)."""
    dev = "cuda"
    corner = torch.tensor(CORNERS, device=dev)
    r = base
    g = torch.arange(r, device=dev)
    cells = torch.cartesian_prod(g, g, g)
    while True:
        n = r + 1
        key = lambda c: (c[..., 0] * n + c[..., 1]) * n + c[..., 2]
        cells = cells[((cells >= 0) & (cells < r)).all(1)]
        keys = torch.cat([key(cells + o) for o in corner]).unique()
        place = lambda k: torch.stack([k // (n * n), k // n % n, k % n], 1).float() * (2 * box / r) - box
        values = field(place(keys)).float()
        at = torch.searchsorted(keys, key(cells[:, None] + corner))
        v = values[at]
        crossing = (v > 0).any(1) & (v <= 0).any(1)
        report(min(1., r / resolution))
        if r >= resolution:
            break
        # cells with the surface inside, and those that come close to it, continue with all their neighbours
        active = cells[crossing | (v.abs().amin(1) < near)]
        if not len(active):
            raise SystemExit("ERROR: the model gave an empty shape")
        for a in range(3):
            step = torch.zeros(3, dtype=torch.long, device=dev)
            step[a] = 1
            active = torch.cat([active - step, active, active + step])
            active = active[((active >= 0) & (active < r)).all(1)]
            k = ((active[:, 0] * r + active[:, 1]) * r + active[:, 2]).unique()
            active = torch.stack([k // (r * r), k // r % r, k % r], 1)
        cells = (active[:, None] * 2 + corner).reshape(-1, 3)
        r *= 2

    cells, v = cells[crossing], v[crossing]
    size = 2 * box / r
    vertices, faces, cells = nets(cells, v, (cells[:, None] + corner) * size - box, n)
    low = cells.float() * size - box
    for _ in range(2):                                                  # onto the exact surface
        h = size * .5
        now = field(vertices).float()
        grad = torch.stack([field(vertices + h * e) - field(vertices - h * e) for e in torch.eye(3, device=dev)], 1).float() / (2 * h)
        move = -now[:, None] * grad / (grad ** 2).sum(1, keepdim=True).clamp(min=1e-6)
        vertices = torch.minimum(torch.maximum(vertices + move.clamp(-size, size), low), low + size)
    return vertices, faces


def nets(cells, v, at, n):
    """Surface nets. cells [N,3] that the surface crosses, values [N,8] and positions [N,8,3] of their corners. Returns vertices, faces and the cells in the order of the vertices."""
    dev = cells.device
    key = lambda c: (c[..., 0] * n + c[..., 1]) * n + c[..., 2]
    keys, order = key(cells).sort()
    cells, v, at = cells[order], v[order], at[order].float()
    total, count = torch.zeros(len(cells), 3, device=dev), torch.zeros(len(cells), 1, device=dev)
    for a, b in EDGES:
        hit = (v[:, a] > 0) != (v[:, b] > 0)
        t = torch.where(hit, v[:, a] / (v[:, a] - v[:, b]), 0.)[:, None]
        total += torch.where(hit[:, None], torch.lerp(at[:, a], at[:, b], t), 0.)
        count += hit[:, None]
    vertices = total / count
    faces = []
    for a in range(3):
        b, c = (a + 1) % 3, (a + 2) % 3
        eb, ec = torch.zeros(3, dtype=torch.long, device=dev), torch.zeros(3, dtype=torch.long, device=dev)
        eb[b], ec[c] = 1, 1
        start, end = v[:, 0] > 0, v[:, 1 << a] > 0
        own = (start != end).nonzero()[:, 0]
        quad, ok = [own], torch.ones(len(own), dtype=torch.bool, device=dev)
        for o in (eb, eb + ec, ec):
            q = cells[own] - o
            i, found = _find(keys, key(q))
            ok &= found & (q >= 0).all(1)
            quad.append(i)
        quad = torch.stack(quad, 1)[ok]
        flip = ~start[own][ok]
        quad[flip] = quad[flip].flip(1)
        p = vertices[quad]
        short = (p[:, 0] - p[:, 2]).norm(dim=1) <= (p[:, 1] - p[:, 3]).norm(dim=1)
        faces += [quad[short][:, [0, 1, 2]], quad[short][:, [0, 2, 3]], quad[~short][:, [0, 1, 3]], quad[~short][:, [1, 2, 3]]]
    return vertices, torch.cat(faces), cells


def finish(vertices, faces):
    """Without dust and pinholes, as NumPy arrays."""
    import os
    import sys
    sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from mesh_tools import drop_dust, fill_holes
    return fill_holes(*drop_dust(vertices.cpu().numpy(), faces.cpu().numpy()))
