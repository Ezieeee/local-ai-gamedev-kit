"""Plain PyTorch stand-ins for the compiled packages that the rig and shape models were written with (torch_cluster, torch_scatter,
pytorch3d, spconv, flash_attn). They have no Windows builds for new graphics cards; these few functions are all that the models use."""
import importlib.machinery
import math
import sys
import types

import torch
import torch.nn as nn
import torch.nn.functional as F


def module(name, **content):
    """Registers a module (and its parents) so that a later "import name" finds it."""
    parts = name.split(".")
    for i in range(1, len(parts) + 1):
        full = ".".join(parts[:i])
        if full not in sys.modules:
            m = types.ModuleType(full)
            m.__path__ = []
            m.__spec__ = importlib.machinery.ModuleSpec(full, None, is_package=True)
            sys.modules[full] = m
            if i > 1:
                setattr(sys.modules[".".join(parts[:i - 1])], parts[i - 1], m)
    for k, v in content.items():
        setattr(sys.modules[name], k, v)
    return sys.modules[name]


# ---------------------------------------------------------------- torch_cluster
def fps(x, batch=None, ratio=.5, random_start=True, **_):
    """Farthest point sampling: indices of points that are spread as evenly as possible."""
    if batch is None:
        batch = torch.zeros(len(x), dtype=torch.long, device=x.device)
    picked = []
    for b in range(int(batch.max()) + 1):
        ids = (batch == b).nonzero()[:, 0]
        p = x[ids].float()
        n = max(1, math.ceil(float(ratio) * len(p) - 1e-6))
        out = torch.empty(n, dtype=torch.long, device=x.device)
        at = torch.randint(len(p), (), device=x.device) if random_start else torch.zeros((), dtype=torch.long, device=x.device)
        far = torch.full((len(p),), float("inf"), device=x.device)
        for i in range(n):
            out[i] = at
            far = torch.minimum(far, (p - p[at]).square().sum(-1))
            at = far.argmax()
        picked.append(ids[out])
    return torch.cat(picked)


def torch_cluster():
    module("torch_cluster", fps=fps)


# ---------------------------------------------------------------- torch_scatter
def segment_csr(src, indptr, out=None, reduce="sum"):
    size = indptr[1:] - indptr[:-1]
    index = torch.repeat_interleave(torch.arange(len(size), device=src.device), size)
    return scatter(src, index, 0, len(size), reduce)


def scatter(src, index, dim=0, dim_size=None, reduce="sum", **_):
    assert dim in (0, -src.ndim)
    n = int(index.max()) + 1 if dim_size is None else dim_size
    out = torch.zeros((n, *src.shape[1:]), dtype=src.dtype, device=src.device)
    kind = {"sum": "sum", "add": "sum", "mean": "mean", "max": "amax", "min": "amin"}[reduce]
    if index.ndim == 1 and kind in ("sum", "mean"):
        out.index_add_(0, index, src)
        if kind == "mean":
            count = torch.bincount(index, minlength=n).clamp(min=1).to(src.dtype)
            out = out / count.view(-1, *[1] * (src.ndim - 1))
        return out
    index = index.view(-1, *[1] * (src.ndim - index.ndim)).expand_as(src)
    return out.scatter_reduce_(0, index, src, kind, include_self=False)


def torch_scatter():
    module("torch_scatter", segment_csr=segment_csr, scatter=scatter,
           scatter_mean=lambda s, i, dim=0, dim_size=None: scatter(s, i, dim, dim_size, "mean"),
           scatter_sum=lambda s, i, dim=0, dim_size=None: scatter(s, i, dim, dim_size, "sum"),
           scatter_add=lambda s, i, dim=0, dim_size=None: scatter(s, i, dim, dim_size, "sum"))


# ---------------------------------------------------------------- pytorch3d.transforms (row vectors, like the original)
class Transform3d:
    def __init__(self, matrix=None, **_):
        m = torch.eye(4)[None] if matrix is None else matrix
        self.m = m if m.ndim == 3 else m[None]

    def get_matrix(self):
        return self.m

    def compose(self, *others):
        m = self.m
        for o in others:
            m = m @ o.m.to(m)
        return Transform3d(m)

    def inverse(self):
        return Transform3d(torch.linalg.inv(self.m.double()).to(self.m))

    def to(self, *a, **k):
        return Transform3d(self.m.to(*a, **k))

    def transform_points(self, p):
        q = F.pad(p, (0, 1), value=1.) @ self.m.to(p)
        return q[..., :3] / q[..., 3:]

    def transform_normals(self, n):
        return n @ torch.linalg.inv(self.m[:, :3, :3].double()).transpose(1, 2).to(n)


def Scale(x, *_, **__):
    x = torch.as_tensor(x, dtype=torch.float32)
    x = x.view(-1, 1).expand(-1, 3) if x.ndim < 2 else x
    return Transform3d(torch.diag_embed(F.pad(x, (0, 1), value=1.)))


def Translate(x, *_, **__):
    m = torch.eye(4).to(x).repeat(len(x), 1, 1)
    m[:, 3, :3] = x
    return Transform3d(m)


def quaternion_to_matrix(q):
    r, i, j, k = torch.unbind(q, -1)
    s = 2. / (q * q).sum(-1)
    return torch.stack((1 - s * (j * j + k * k), s * (i * j - k * r), s * (i * k + j * r), s * (i * j + k * r), 1 - s * (i * i + k * k),
                        s * (j * k - i * r), s * (i * k - j * r), s * (j * k + i * r), 1 - s * (i * i + j * j)), -1).reshape(q.shape[:-1] + (3, 3))


def pytorch3d():
    module("pytorch3d.transforms", Transform3d=Transform3d, Scale=Scale, Translate=Translate, quaternion_to_matrix=quaternion_to_matrix)


# ---------------------------------------------------------------- spconv (sparse 3D convolution, stride 1, same cells in and out)
class SparseConvTensor:
    grid = voxel_num = thrust_allocator = _timer = force_algo = int8_scale = None
    benchmark, benchmark_record = False, {}

    def __init__(self, features, indices, spatial_shape, batch_size, grid=None, voxel_num=None, indice_dict=None, *_, **__):
        self._features, self.indices, self.spatial_shape, self.batch_size = features, indices, list(spatial_shape), batch_size
        self.neighbours = {} if indice_dict is None else indice_dict

    features = property(lambda self: self._features, lambda self, x: setattr(self, "_features", x))
    indice_dict = property(lambda self: self.neighbours)

    def replace_feature(self, features):
        t = SparseConvTensor(features, self.indices, self.spatial_shape, self.batch_size)
        t.neighbours = self.neighbours
        return t


def neighbours(x, kernel):
    """For every cell and kernel offset: the row of that neighbour, or the row count when the cell is empty."""
    name = kernel, len(x.indices), x.indices.data_ptr()
    if name not in x.neighbours:
        c = x.indices.long()
        low = c[:, 1:].amin(0) - kernel
        size = (c[:, 1:].amax(0) - low + kernel + 1).tolist()
        key = lambda q: ((q[..., 0] * size[0] + q[..., 1] - low[0]) * size[1] + q[..., 2] - low[1]) * size[2] + q[..., 3] - low[2]
        keys, order = key(c).sort()
        r = torch.arange(kernel, device=c.device) - kernel // 2
        offsets = torch.stack(torch.meshgrid(r, r, r, indexing="ij"), -1).reshape(-1, 3)
        rows = []
        for o in offsets:
            k = key(torch.cat([c[:, :1], c[:, 1:] + o], 1))
            at = torch.searchsorted(keys, k).clamp(max=len(keys) - 1)
            rows.append(torch.where(keys[at] == k, order[at], len(c)))
        x.neighbours[name] = torch.stack(rows, 1)
    return x.neighbours[name]


class SubMConv3d(nn.Module):
    """The weight has spconv's layout: out, depth, height, width, in."""

    def __init__(self, in_channels, out_channels, kernel_size, stride=1, padding=0, dilation=1, groups=1, bias=True, **_):
        super().__init__()
        assert stride == 1 and dilation == 1 and groups == 1
        self.in_channels, self.out_channels = in_channels, out_channels
        self.kernel = kernel_size if isinstance(kernel_size, int) else kernel_size[0]
        self.weight = nn.Parameter(torch.zeros(out_channels, self.kernel, self.kernel, self.kernel, in_channels))
        self.bias = nn.Parameter(torch.zeros(out_channels)) if bias else None

    def forward(self, x):
        f = x.features
        w = self.weight.to(f.dtype).flatten(1, 3).permute(1, 2, 0)      # offset, in, out
        table = neighbours(x, self.kernel)
        padded = torch.cat([f, f.new_zeros(1, f.shape[1])])
        out = f.new_zeros(len(f), w.shape[2])
        for k in range(table.shape[1]):
            out += padded[table[:, k]] @ w[k]
        return x.replace_feature(out if self.bias is None else out + self.bias.to(f.dtype))


class SparseSequential(nn.Sequential):
    def forward(self, x):
        for m in self:
            x = m(x) if isinstance(m, (SubMConv3d, SparseSequential)) else x.replace_feature(m(x.features))
        return x


def spconv():
    content = dict(SparseConvTensor=SparseConvTensor, SubMConv3d=SubMConv3d, SparseConv3d=SubMConv3d, SparseSequential=SparseSequential, SparseModule=nn.Module,
                   ConvAlgo=types.SimpleNamespace(Native=0, MaskImplicitGemm=1))
    module("spconv.pytorch.modules", is_spconv_module=lambda m: isinstance(m, (SubMConv3d, SparseSequential)), **content)
    module("spconv.pytorch", **content)
    module("spconv", SparseConvTensor=SparseConvTensor)


# ---------------------------------------------------------------- flash_attn (attention over patches of different length)
def flash_attn_varlen_qkvpacked_func(qkv, cu_seqlens, max_seqlen=None, dropout_p=0., softmax_scale=None, **_):
    size = cu_seqlens[1:] - cu_seqlens[:-1]
    out = torch.empty_like(qkv[:, 0])
    for n in size.unique().tolist():                                    # patches of the same length go through together
        starts = cu_seqlens[:-1][size == n]
        rows = (starts[:, None] + torch.arange(n, device=qkv.device)).long()
        for part in rows.split(max(1, 2 ** 21 // max(n, 1))):
            q, k, v = qkv[part].permute(2, 0, 3, 1, 4).unbind(0)         # patch, head, token, channel
            out[part] = F.scaled_dot_product_attention(q, k, v, scale=softmax_scale).transpose(1, 2).to(out.dtype)
    return out


class MHA(nn.Module):
    def __init__(self, embed_dim, num_heads, cross_attn=False, **_):
        super().__init__()
        self.heads, self.cross = num_heads, cross_attn
        if cross_attn:
            self.Wq, self.Wkv = nn.Linear(embed_dim, embed_dim), nn.Linear(embed_dim, 2 * embed_dim)
        else:
            self.Wqkv = nn.Linear(embed_dim, 3 * embed_dim)
        self.out_proj = nn.Linear(embed_dim, embed_dim)

    def forward(self, x, x_kv=None, **_):
        parts = [self.Wq(x), *self.Wkv(x if x_kv is None else x_kv).chunk(2, -1)] if self.cross else self.Wqkv(x).chunk(3, -1)
        q, k, v = (p.unflatten(-1, (self.heads, -1)).transpose(1, 2) for p in parts)
        return self.out_proj(F.scaled_dot_product_attention(q, k, v).transpose(1, 2).flatten(2))


def flash_attn():
    module("flash_attn.modules.mha", MHA=MHA)
    module("flash_attn", flash_attn_varlen_qkvpacked_func=flash_attn_varlen_qkvpacked_func)


# ---------------------------------------------------------------- small pure Python helpers
class AttributeDict(dict):
    """addict.Dict"""

    def __getattr__(self, name):
        try:
            return self[name]
        except KeyError:
            raise AttributeError(name)

    def __setattr__(self, name, value):
        self[name] = value


def addict():
    module("addict", Dict=AttributeDict)


def lightning():
    m = module("lightning.pytorch", LightningModule=nn.Module)
    module("lightning", LightningModule=nn.Module, pytorch=m)
