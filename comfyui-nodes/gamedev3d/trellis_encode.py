"""Any mesh -> shape latent of TRELLIS.2, so that its texture model can paint a shape that another model (or a person) made.
ComfyUI has only the decoder; this is the encoder and the mesh to voxel step of microsoft/TRELLIS.2 (MIT), written again in PyTorch for the graphics card."""
import math

import torch
import torch.nn as nn
import torch.nn.functional as F

import comfy.latent_formats
import comfy.model_management as mm
import comfy.utils
from comfy.ldm.trellis2.vae import SparseConv3d, SparseConvNeXtBlock3d, SparseSpatial2Channel, SparseTensor, ops

PAIRS = [(i, j) for i in range(4) for j in range(i, 4)]                 # the 10 different numbers of a symmetric 4x4 matrix


def expand(count, limit=2 ** 24):
    """Yields (row, number inside the row) for rows with different counts, in pieces that fit in memory."""
    total = count.cumsum(0)
    start = 0
    while start < len(count):
        base = int(total[start - 1]) if start else 0
        end = max(start + 1, int(torch.searchsorted(total, base + limit, right=True)))
        c = count[start:end]
        if int(c.sum()):
            row = torch.repeat_interleave(torch.arange(start, end, device=count.device), c)
            yield row, torch.arange(len(row), device=count.device) - (total[row] - count[row] - base)
        start = end


def split_large(tri, most=12.):
    """Cuts triangles that are longer than some voxels into four, again and again."""
    done = []
    while len(tri):
        big = (tri.amax(1) - tri.amin(1)).amax(1) > most
        done.append(tri[~big])
        a, b, c = tri[big].unbind(1)
        ab, bc, ca = (a + b) / 2, (b + c) / 2, (c + a) / 2
        tri = torch.cat([torch.stack(x, 1) for x in ((a, ab, ca), (ab, b, bc), (ca, bc, c), (ab, bc, ca))])
    return torch.cat(done)


def dual_grid(vertices, faces, R):
    """Mesh (inside 0..R) -> voxels on its surface, one point in each, and which of the 3 edges at the voxel's far corner cross the surface."""
    dev = vertices.device
    v = vertices.double()
    tri = split_large(v[faces.long()])
    n = torch.linalg.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 1])
    size = n.norm(dim=1)
    tri, n = tri[size > 1e-12], n[size > 1e-12] / size[size > 1e-12, None]
    code = lambda c: (c[..., 0] * R + c[..., 1]) * R + c[..., 2]

    def hits():
        """Where the surface crosses the lines of the grid."""
        for a2 in range(3):
            a0, a1 = (a2 + 1) % 3, (a2 + 2) % 3
            t = tri[:, :, [a0, a1, a2]]
            low = t[..., :2].amin(1).ceil().clamp(1, R).long()
            high = t[..., :2].amax(1).floor().clamp(0, R - 1).long()
            many = (high - low + 1).clamp(min=0)
            for row, k in expand(many[:, 0] * many[:, 1]):
                p = low[row] + torch.stack([k % many[row, 0], k // many[row, 0]], 1)
                q = t[row]
                d = q[..., :2] - p[:, None]
                w = torch.stack([d[:, (i + 1) % 3, 0] * d[:, (i + 2) % 3, 1] - d[:, (i + 2) % 3, 0] * d[:, (i + 1) % 3, 1] for i in range(3)], 1)
                s = w.sum(1)
                ok = (s.abs() > 1e-12) & ((w * s.sign()[:, None]) >= -1e-9).all(1)
                row, p, w = row[ok], p[ok], w[ok] / s[ok, None]
                z = (w * t[row][..., 2]).sum(1)
                iz = z.floor().long()
                ok = (iz >= 0) & (iz < R)
                yield a0, a1, a2, row[ok], p[ok], z[ok], iz[ok]

    found = []
    for a0, a1, a2, row, p, z, iz in hits():
        c = torch.empty(len(p), 3, dtype=torch.long, device=dev)
        for dx in (0, 1):
            for dy in (0, 1):
                c[:, a0], c[:, a1], c[:, a2] = p[:, 0] - 1 + dx, p[:, 1] - 1 + dy, iz
                found.append(code(c).unique())
    keys = torch.cat(found).unique()
    if not len(keys):
        raise ValueError("The mesh is empty.")
    coords = torch.stack([keys // (R * R), keys // R % R, keys % R], 1)
    M = len(keys)
    Q = torch.zeros(M, 10, dtype=torch.float64, device=dev)
    mean, count = torch.zeros(M, 3, dtype=torch.float64, device=dev), torch.zeros(M, dtype=torch.float64, device=dev)
    crossed = torch.zeros(M, 3, dtype=torch.bool, device=dev)

    def add(ids, normal, point, weight=1.):
        """The squared distance to a plane, seen from the voxel's own corner."""
        plane = torch.cat([normal, -(normal * (point - coords[ids])).sum(1, keepdim=True)], 1)
        Q.index_add_(0, ids, torch.stack([plane[:, i] * plane[:, j] for i, j in PAIRS], 1) * weight)

    for a0, a1, a2, row, p, z, iz in hits():
        c, at = torch.empty(len(p), 3, dtype=torch.long, device=dev), torch.empty(len(p), 3, dtype=torch.float64, device=dev)
        at[:, a0], at[:, a1], at[:, a2] = p[:, 0].double(), p[:, 1].double(), z
        for dx in (0, 1):
            for dy in (0, 1):
                c[:, a0], c[:, a1], c[:, a2] = p[:, 0] - 1 + dx, p[:, 1] - 1 + dy, iz
                ids = torch.searchsorted(keys, code(c))
                if not dx and not dy:
                    crossed[ids, a2] = True
                add(ids, n[row], tri[row, 0])
                mean.index_add_(0, ids, at - coords[ids])
                count.index_add_(0, ids, torch.ones_like(z))

    # every triangle that touches a voxel also counts
    low = tri.amin(1).floor().clamp(0, R - 1).long()
    many = (tri.amax(1) + 1).floor().clamp(max=R).long() - low
    for row, k in expand(many.prod(1), 2 ** 23):
        m = many[row]
        c = low[row] + torch.stack([k % m[:, 0], k // m[:, 0] % m[:, 1], k // (m[:, 0] * m[:, 1])], 1)
        q = code(c)
        ids = torch.searchsorted(keys, q).clamp(max=M - 1)
        ok = keys[ids] == q
        row, c, ids = row[ok], c[ok].double(), ids[ok]
        t, nn_ = tri[row] - c[:, None], n[row]
        far = (nn_ > 0).double()
        d = (nn_ * t[:, 0]).sum(1)
        ok = ((nn_ * far).sum(1) - d) * ((nn_ * (1 - far)).sum(1) - d) <= 0
        for a, b, o in ((0, 1, 2), (1, 2, 0), (2, 0, 1)):
            s = torch.where(nn_[:, o] < 0, -1., 1.).double()
            for i in range(3):
                e = t[:, (i + 1) % 3] - t[:, i]
                x, y = -s * e[:, b], s * e[:, a]
                ok &= x.clamp(min=0) + y.clamp(min=0) - x * t[:, i, a] - y * t[:, i, b] >= 0
        add(ids[ok], nn_[ok], tri[row[ok], 0])

    # open borders hold the point on the border line
    e = torch.cat([faces[:, [0, 1]], faces[:, [1, 2]], faces[:, [2, 0]]]).long().sort(1).values
    e, times = e.unique(dim=0, return_counts=True)
    a, b = v[e[times == 1, 0]], v[e[times == 1, 1]]
    length = (b - a).norm(dim=1)
    a, b, length = a[length > 1e-6], b[length > 1e-6], length[length > 1e-6]
    for row, k in expand((length * 4).ceil().long() + 1):
        p = a[row] + (b - a)[row] * (k / (length[row] * 4).ceil())[:, None]
        q = torch.stack([row, code(p.floor().clamp(0, R - 1).long())], 1).unique(dim=0)
        ids = torch.searchsorted(keys, q[:, 1].contiguous()).clamp(max=M - 1)
        ok = keys[ids] == q[:, 1]
        row, ids = q[ok, 0], ids[ok]
        dir_ = (b - a)[row] / length[row, None]
        for i in range(3):                                              # I - d dT as three planes
            unit = torch.zeros_like(dir_)
            unit[:, i] = 1
            add(ids, unit - dir_ * dir_[:, i:i + 1], a[row], .2)

    p = mean / count[:, None]
    w = .01 * count
    full = torch.zeros(M, 4, 4, dtype=torch.float64, device=dev)
    for k, (i, j) in enumerate(PAIRS):
        full[:, i, j] = full[:, j, i] = Q[:, k]
    full[:, :3, :3] += torch.eye(3, dtype=torch.float64, device=dev) * w[:, None, None]
    full[:, :3, 3] -= p * w[:, None]
    full[:, 3, :3] -= p * w[:, None]
    full[:, 3, 3] += (p * p).sum(1) * w
    x = torch.linalg.solve(full[:, :3, :3], -full[:, :3, 3])
    out = ((x < 0) | (x > 1)).any(1).nonzero()[:, 0]
    x[out] = inside_box(full[out])
    return coords, x.clamp(0, 1).float(), crossed


def inside_box(q):
    """Best point on the sides, edges and corners of the unit cube."""
    best, where = torch.full((len(q),), float("inf"), dtype=q.dtype, device=q.device), torch.zeros(len(q), 3, dtype=q.dtype, device=q.device)
    for fixed in range(1, 8):
        held = [i for i in range(3) if fixed >> i & 1]
        free = [i for i in range(3) if i not in held]
        for side in range(2 ** len(held)):
            p = torch.zeros(len(q), 4, dtype=q.dtype, device=q.device)
            p[:, 3] = 1
            for k, i in enumerate(held):
                p[:, i] = side >> k & 1
            if free:
                right = -(q[:, free] * p[:, None]).sum(2)
                p[:, free] = torch.linalg.solve(q[:, free][:, :, free], right)
            ok = ((p[:, :3] >= 0) & (p[:, :3] <= 1)).all(1)
            error = torch.where(ok, torch.einsum("ni,nij,nj->n", p, q, p), torch.inf)
            better = error < best
            best = torch.where(better, error, best)
            where[better] = p[better, :3]
    return where


class Down(nn.Module):
    """Half the resolution: 8 voxels become one."""

    def __init__(self, channels, out_channels):
        super().__init__()
        self.out = out_channels
        self.norm1 = ops.LayerNorm(channels, elementwise_affine=True, eps=1e-6)
        self.conv1 = SparseConv3d(channels, out_channels // 8, 3)
        self.conv2 = SparseConv3d(out_channels, out_channels, 3)
        self.updown = SparseSpatial2Channel(2)

    def forward(self, x):
        h = self.conv1(x.replace(F.silu(self.norm1(x.feats))))
        for k, c in h._spatial_cache.items():                           # both ways use the same voxel lists
            x._spatial_cache.setdefault(k, {}).update(c)
        h = self.updown(h)
        for k, c in h._spatial_cache.items():
            x._spatial_cache.setdefault(k, {}).update(c)
        x = self.updown(x)
        h = self.conv2(h.replace(F.silu(F.layer_norm(h.feats, h.feats.shape[-1:], eps=1e-6))))
        return h.replace(h.feats + x.feats.reshape(len(x.feats), self.out, -1).mean(-1))


class Encoder(nn.Module):
    def __init__(self, channels=(64, 128, 256, 512, 1024), blocks=(0, 4, 8, 16, 4), latent=32):
        super().__init__()
        self.input_layer, self.to_latent = ops.Linear(6, channels[0]), ops.Linear(channels[-1], 2 * latent)
        self.blocks = nn.ModuleList()
        for i, n in enumerate(blocks):
            self.blocks.append(nn.ModuleList([SparseConvNeXtBlock3d(channels[i]) for _ in range(n)]))
            if i < len(blocks) - 1:
                self.blocks[-1].append(Down(channels[i], channels[i + 1]))

    def forward(self, coords, points, crossed, R, dtype, step=lambda: None):
        c = torch.cat([torch.zeros_like(coords[:, :1]), coords], 1).int()
        h = SparseTensor(feats=self.input_layer(torch.cat([points - .5, crossed.float() - .5], 1)).to(dtype), coords=c)
        for group in self.blocks:
            for b in group:
                h = b(h)
                step()
        f = F.layer_norm(h.feats.float(), h.feats.shape[-1:])
        return self.to_latent(f).chunk(2, -1)[0], h.coords


def encode(vertices, faces, weights, resolution):
    """Mesh with y up, any size -> latent for "Trellis2 Texture Stage" and "Trellis2 VAE Decode Shape"."""
    resolution = int(resolution) // 16 * 16
    dev = mm.get_torch_device()
    v, f = vertices.to(dev).double(), faces.to(dev).long()
    low, high = v.amin(0), v.amax(0)
    v = (v - (low + high) / 2) * (.99999 / (high - low).max())
    v = (torch.stack([v[:, 0], -v[:, 2], v[:, 1]], 1) + .5) * resolution
    coords, points, crossed = dual_grid(v, f, resolution)
    mm.load_models_gpu([], memory_required=3 * 1024 ** 3 + len(coords) * 64 * 2 * 14)
    net = Encoder()
    net.load_state_dict(comfy.utils.load_torch_file(weights, safe_load=True))
    net.blocks.half()
    net.input_layer.float()
    net.to_latent.float()
    net.to(dev).eval()
    bar = comfy.utils.ProgressBar(sum(len(b) for b in net.blocks))
    with torch.no_grad():
        feats, c = net(coords, points, crossed, resolution, torch.float16, lambda: bar.update(1))
    del net
    if not torch.isfinite(feats).all():
        raise ValueError("The shape encoder gave a wrong result for this mesh.")
    feats = comfy.latent_formats.Trellis2ShapeSLAT().process_in(feats)
    return {"samples": feats.T[None, :, :, None].float().cpu(), "coords": c.int().cpu(), "coord_counts": torch.tensor([len(c)]),
            "coord_resolution": resolution // 16, "type": "trellis2", "model_frame": "z_up"}, math.sqrt(len(coords))
