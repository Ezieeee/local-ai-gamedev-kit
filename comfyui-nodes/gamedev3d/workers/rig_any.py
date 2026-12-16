"""Skeleton and skin weights for any creature or object with UniRig (VAST): animals, monsters, robots, people. in.npz (v, f, n; y up) -> rig.npz"""
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import numpy as np                                                      # noqa: E402
import torch                                                            # noqa: E402
from scipy.sparse import csr_matrix                                     # noqa: E402
from scipy.sparse.csgraph import shortest_path                          # noqa: E402
from scipy.spatial import cKDTree                                       # noqa: E402

import common                                                           # noqa: E402
import shims                                                            # noqa: E402
from finish_rig import finish                                           # noqa: E402

src, dst, opt = common.start()
common.code("unirig")
for s in (shims.torch_cluster, shims.torch_scatter, shims.spconv, shims.flash_attn, shims.addict, shims.lightning):
    s()
torch.manual_seed(opt.get("seed", 12345))
np.random.seed(opt.get("seed", 12345))

data = np.load(src)
UP = np.array([[1, 0, 0], [0, 0, -1], [0, 1, 0.]])                      # y up -> z up, looking at -y (how UniRig was trained)
raw = data["v"].astype(np.float64)
v0 = raw @ UP.T
middle, size = (v0.min(0) + v0.max(0)) / 2, np.ptp(v0, 0).max() / 2
key, back = np.unique(np.round((v0 - middle) / size * 2e5).astype(np.int64), axis=0, return_inverse=True)
back = back.ravel()
v = key / 2e5                                                           # points of texture seams are joined: the surface is one piece again
faces = back[data["f"]]
faces = faces[(faces[:, 0] != faces[:, 1]) & (faces[:, 1] != faces[:, 2]) & (faces[:, 0] != faces[:, 2])]
fn = np.cross(v[faces[:, 1]] - v[faces[:, 0]], v[faces[:, 2]] - v[faces[:, 0]])
area = np.linalg.norm(fn, axis=1)
faces, fn, area = faces[area > 1e-14], fn[area > 1e-14], area[area > 1e-14]
fn /= area[:, None]
vn = np.stack([np.bincount(faces.ravel(), np.repeat(fn[:, k] * area, 3), minlength=len(v)) for k in range(3)], 1)
vn /= np.maximum(np.linalg.norm(vn, axis=1, keepdims=True), 1e-12)


def sample(total, from_points=8192, values=None):
    """Some corners of the mesh and random points of its surface (big triangles more often: area squared, as in the training)."""
    ids = np.random.permutation(len(v))[:from_points]
    k = total - len(ids)
    t = np.minimum(np.searchsorted(np.cumsum(area ** 2), np.random.rand(k) * (area ** 2).sum()), len(faces) - 1)
    x, y = np.random.rand(2, k, 1)
    x, y = np.where(x + y > 1, 1 - x, x), np.where(x + y > 1, 1 - y, y)
    mix = lambda q: np.concatenate([q[ids], q[faces[t, 0]] * (1 - x - y) + q[faces[t, 1]] * x + q[faces[t, 2]] * y])
    return mix(v), np.concatenate([vn[ids], fn[t]]), None if values is None else mix(values)


# ---------------------------------------------------------------- 1. the skeleton, written bone by bone by a language model
N, BRANCH, BOS, EOS, PAD, SPRING, NONE, ANY = 256, 256, 257, 258, 259, 260, 263, 266
NEXT = {"first": [*range(N), SPRING, 261, 262], "more": [*range(N), SPRING, 261, 262, BRANCH, EOS], "number": [*range(N)]}


def state(ids):
    """What may follow a list of tokens (without the start)."""
    s = "first"
    for t in ids:
        if s == "first":
            s = "y" if t < N else "first"
        elif s in ("y", "z"):
            s = "z" if s == "y" else "more"
        elif s == "x":
            s = "y"
        else:
            s = "y" if t < N else "x"
    return s


def build_skeleton_model():
    from transformers import OPTConfig, OPTForCausalLM
    from src.model.michelangelo.get_model import get_encoder_simplified
    cfg = OPTConfig(vocab_size=267, hidden_size=1024, word_embed_proj_dim=1024, ffn_dim=4096, num_hidden_layers=24, num_attention_heads=16,
                    max_position_embeddings=3076, do_layer_norm_before=True, dropout=0., bos_token_id=BOS, eos_token_id=EOS, pad_token_id=PAD,
                    attn_implementation="sdpa")
    net = torch.nn.Module()
    net.transformer = OPTForCausalLM(cfg)
    net.mesh_encoder = encoder(get_encoder_simplified)
    net.output_proj = torch.nn.Linear(512, 1024)
    return net


def encoder(make):
    return make(num_latents=512, embed_dim=64, point_feats=3, num_freqs=8, include_pi=False, heads=8, width=512, num_encoder_layers=16, use_ln_post=True,
                init_scale=.25, qkv_bias=False, use_checkpoint=False, flash=True, supervision_type="sdf", query_method=False, token_num=1024,
                device="cpu", dtype="float32")


def fill(net, *parts):
    sd = {k.removeprefix("model."): x for k, x in common.load_checkpoint(common.weights("unirig", *parts))["state_dict"].items()}
    missing, extra = net.load_state_dict(sd, strict=False)
    missing = [m for m in missing if "frequencies" not in m]
    assert not missing and not extra, (missing[:5], extra[:5])
    return net.cuda().eval()


@torch.no_grad()
def write_skeleton():
    from transformers import LogitsProcessor, LogitsProcessorList
    net = fill(build_skeleton_model(), "skeleton", "articulation-xl_quantization_256", "model.ckpt")
    pts, nrm, _ = sample(65536)
    pts, nrm = (torch.from_numpy(x).float().cuda()[None] for x in (pts, nrm))

    class Grammar(LogitsProcessor):
        def __call__(self, ids, scores):
            mask = torch.full_like(scores, float("-inf"))
            for i, s in enumerate(ids.tolist()):
                mask[i, NEXT.get(state(s), NEXT["number"])] = 0
            common.progress(.1 + .35 * min(ids.shape[1] / 400, 1), "drawing the skeleton")
            return scores + mask

    with torch.autocast("cuda", torch.bfloat16):
        shape = net.output_proj(net.mesh_encoder.encode_latents(pts, nrm)[1])
        start = net.transformer.get_input_embeddings()(torch.tensor([[BOS, ANY]], device="cuda"))
        ids = net.transformer.generate(inputs_embeds=torch.cat([shape, start], 1), attention_mask=torch.ones(1, shape.shape[1] + 2, device="cuda"),
                                       logits_processor=LogitsProcessorList([Grammar()]), max_new_tokens=2048, num_beams=opt.get("beams", 15), do_sample=True,
                                       top_k=5, top_p=.95, repetition_penalty=3., temperature=1.5, bos_token_id=BOS, eos_token_id=EOS, pad_token_id=PAD)[0]
    return [t for t in ids.tolist() if t not in (BOS, PAD, ANY)]


def read_skeleton(ids):
    place = lambda t: (np.array(t) + .5) / N * 2 - 1
    joints, parents, i, last, branch = [], [], 0, None, False
    while i < len(ids) and ids[i] != EOS:
        if ids[i] == BRANCH:
            branch = True
            i += 1
        elif ids[i] >= N:
            i += 1
        else:
            if branch:
                p, i = place(ids[i:i + 3]), i + 3
                parent = int(((np.array(joints) - p) ** 2).sum(1)[::-1].argmin())
                parent = len(joints) - 1 - parent
            else:
                parent = -1 if last is None else last
            joints.append(place(ids[i:i + 3]))
            parents.append(parent)
            last, branch, i = len(joints) - 1, False, i + 3
    return np.array(joints), np.array(parents)


common.progress(.05, "looking at the shape")
heads, parents = read_skeleton(write_skeleton())
J = len(heads)
torch.cuda.empty_cache()
kids = [np.nonzero(parents == i)[0] for i in range(J)]
tails = np.empty_like(heads)
for i in range(J):
    if len(kids[i]) == 1:
        tails[i] = heads[kids[i][0]]
    else:
        d = heads[i] - heads[parents[i]] if parents[i] >= 0 else np.zeros(3)
        tails[i] = heads[i] + (d * .5 if np.linalg.norm(d) > 1e-6 else [0, 0, .05])


# ---------------------------------------------------------------- 2. how far every point is from every joint, walking inside the body
def filled_voxels(grid):
    n = max(200000, int((area.sum() / 2) / (2 / grid) ** 2 * 8))
    t = np.random.choice(len(faces), n, p=area / area.sum())
    x, y = np.random.rand(2, n, 1)
    x, y = np.where(x + y > 1, 1 - x, x), np.where(x + y > 1, 1 - y, y)
    p = np.concatenate([v, v[faces[t, 0]] * (1 - x - y) + v[faces[t, 1]] * x + v[faces[t, 2]] * y])
    full = np.zeros((grid,) * 3, bool)
    full[tuple(np.clip(((p + 1) / 2 * grid).astype(int), 0, grid - 1).T)] = True
    between = lambda a: np.logical_or.accumulate(full, a) & np.flip(np.logical_or.accumulate(np.flip(full, a), a), a)
    inside = sum(between(a).astype(np.int8) for a in range(3)) >= 2
    return (np.argwhere(full | inside) + .5) / grid * 2 - 1


def walking_distance(joints, grid=196, grid_weight=3., alpha=.5):
    cells = filled_voxels(grid)
    V, M, step = len(v), len(cells), 2 / grid * 1.001
    d, i = cKDTree(cells).query(cells, 7)
    ok = (d > 0) & (d < step)
    a1, b1, w1 = np.nonzero(ok)[0] + V, i[ok] + V, d[ok] * grid_weight
    d, i = cKDTree(v).query(cells)
    ok = (d > 0) & (d < step)
    a2, b2, w2 = np.nonzero(ok)[0] + V, i[ok], d[ok]
    a3, b3 = faces.ravel(), np.roll(faces, -1, 1).ravel()
    w3 = np.linalg.norm(v[a3] - v[b3], axis=1)
    g = csr_matrix((np.r_[w1, w2, w3], (np.r_[a1, a2, a3], np.r_[b1, b2, b3])), shape=(V + M, V + M))
    at = cKDTree(np.concatenate([v, cells])).query(joints)[1]
    far = shortest_path(g, "D", directed=False, indices=at)[:, :V]
    lost = np.isinf(far).all(0)
    if lost.any():                                                      # loose parts: the nearest joints through the air
        k = min(len(joints), 3)
        d, i = cKDTree(joints).query(v[lost], k)
        far[i.reshape(-1, k).T, np.nonzero(lost)[0][None]] = d.reshape(-1, k).T
    top = far[np.isfinite(far)].max()
    far = np.clip(np.where(np.isfinite(far), far, top), 1e-6, None)
    w = (1 / ((1 - alpha) * far + alpha * far ** 2)) ** 2
    return (w / w.sum(0)).T


common.progress(.5, "measuring the body")
near = walking_distance(heads)


# ---------------------------------------------------------------- 3. the skin weights
@torch.no_grad()
def skin_weights(times=2):
    spec = shims.module("src.model.spec", ModelSpec=torch.nn.Module, ModelInput=object)     # noqa: F841
    from src.model.unirig_skin import UniRigSkin
    shape = dict(num_latents=512, embed_dim=64, point_feats=3, num_freqs=8, include_pi=False, heads=8, width=512, num_encoder_layers=16, use_ln_post=True,
                 init_scale=.25, qkv_bias=False, use_checkpoint=False, flash=True, supervision_type="sdf", query_method=False, token_num=1024, device="cpu",
                 dtype="float32", __target__="michelangelo_encoder")
    net = UniRigSkin(num_train_vertex=512, num_heads=16, feat_dim=768, grid_size=.005, mlp_dim=512, num_bone_attn=8, num_mesh_bone_attn=16,
                     bone_embed_dim=1024, voxel_mask=3., global_encoder=shape,
                     mesh_encoder=dict(__target__="ptv3obj", in_channels=9, cls_mode=False, shuffle_orders=True, drop_path=0., upcast_attention=False,
                                       upcast_softmax=False, enc_depths=[3, 3, 3, 6, 16], enc_channels=[32, 64, 128, 256, 384],
                                       enc_num_head=[2, 4, 8, 16, 24], enable_qknorm=True, layer_norm=False, res_linear=True))
    fill(net, "skin", "articulation-xl", "model.ckpt")
    points, values = [], []
    for k in range(times):                                              # two different samplings, averaged below
        common.progress(.65 + .2 * k / times, "skin weights")
        p, n, w = sample(32768, values=near)
        t = lambda x: torch.from_numpy(np.asarray(x)).float().cuda()[None]
        batch = dict(num_bones=torch.tensor([J]), vertices=t(p), normals=t(n), joints=t(heads), tails=t(tails), voxel_skin=t(w),
                     parents=torch.from_numpy(parents)[None].cuda(), offset=torch.tensor([len(p)]).cuda())
        with torch.autocast("cuda", torch.bfloat16):
            values.append(net.predict_step(batch)[0].float().cpu().numpy())
        points.append(p)
    return np.concatenate(points), np.concatenate(values)


common.progress(.6, "skin weights")
points, values = skin_weights()
idx = cKDTree(points).query(v, 9)[1]
w = np.empty((len(v), J), np.float32)
for part in np.array_split(np.arange(len(v)), max(1, len(v) // 20000)):
    w[part] = np.median(values[idx[part]], 1)
bad = w.sum(1) < .01
w[bad] = near[bad]
common.progress(.9, "cleaning the weights")
home = lambda p: (p * size + middle) @ UP
names = [f"bone_{i:02d}" for i in range(J)]
finish(dst, raw, data["f"], names, parents, home(heads), home(tails), w[back], np.eye(3), opt.get("height") or np.ptp(raw[:, 1]), kind="any")
common.progress(1., f"done: {J} bones")
