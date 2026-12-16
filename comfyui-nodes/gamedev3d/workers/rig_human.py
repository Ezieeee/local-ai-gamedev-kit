"""Skeleton, skin weights and pose of a two-legged character with Make-It-Animatable (52 bones with fingers, Mixamo names)."""
import os
import sys
import types
from dataclasses import dataclass, field

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common
import shims
from finish_rig import finish

src, dst, opt = common.start()
import torch
import torch.nn.functional as F

BONES = ["Hips", "Spine", "Spine1", "Spine2", "Neck", "Head"]
ARM = ["Shoulder", "Arm", "ForeArm", "Hand"] + [f"Hand{f}{i}" for f in ("Thumb", "Index", "Middle", "Ring", "Pinky") for i in (1, 2, 3)]
LEG = ["UpLeg", "Leg", "Foot", "ToeBase"]
BONES += ["Left" + b for b in ARM] + ["Right" + b for b in ARM] + ["Left" + b for b in LEG] + ["Right" + b for b in LEG]
ID = {b: i for i, b in enumerate(BONES)}


def parent(b):
    if b == "Hips":
        return None
    if b in BONES[1:6]:
        return BONES[ID[b] - 1]
    side = "Left" if b.startswith("Left") else "Right"
    part = b[len(side):]
    if part == "Shoulder":
        return "Spine2"
    if part == "UpLeg":
        return "Hips"
    if part.startswith("Hand") and part.endswith("1"):
        return side + "Hand"
    chain = LEG if part in LEG else ARM
    return side + chain[chain.index(part) - 1]


PARENT = [-1 if parent(b) is None else ID[parent(b)] for b in BONES]


@dataclass(eq=False)
class Joint:
    name: str
    index: int
    parent: "Joint" = None
    children: list = field(default_factory=list)

    def __iter__(self):
        yield self
        for c in self.children:
            yield from c

    def __len__(self):
        return len(BONES)

    @property
    def parent_recursive(self):
        return [] if self.parent is None else [self.parent, *self.parent.parent_recursive]

    @property
    def children_recursive(self):
        return [x for c in self.children for x in c]

    @property
    def tree_levels_mask(self):
        level = [len(j.parent_recursive) for j in JOINTS]
        return [[x == n for x in level] for n in range(max(level) + 1)]


JOINTS = [Joint(b, i) for i, b in enumerate(BONES)]
for j, p in zip(JOINTS, PARENT):
    if p >= 0:
        j.parent = JOINTS[p]
        JOINTS[p].children.append(j)

shims.torch_cluster()
shims.pytorch3d()
common.code("make-it-animatable")
import util                                                             # noqa: E402
m = types.ModuleType("util.dataset_mixamo")                             # the original loads a Mixamo file into Blender for this
m.Joint = Joint
sys.modules["util.dataset_mixamo"] = m
from model import PCAE                                                  # noqa: E402
from util.utils import pose_rot_to_global                               # noqa: E402

torch.manual_seed(0)
np.random.seed(0)
dev = "cuda" if torch.cuda.is_available() else "cpu"
N = 32768
data = np.load(src)
verts, faces, normals = data["v"].astype(np.float64), data["f"], data["n"]


def sample(v, count, hands=()):
    """Points on the surface with the normal of their triangle. With hands: half of the points go to the two hands (fingers are small)."""
    a, b, c = (v[faces[:, k]] for k in range(3))
    n = np.cross(b - a, c - a)
    area = np.linalg.norm(n, axis=1)
    n /= np.maximum(area, 1e-12)[:, None]

    def pick(tris, k):
        t = tris[np.minimum(np.searchsorted(np.cumsum(area[tris]), np.random.rand(k) * area[tris].sum()), len(tris) - 1)]
        x, y = np.random.rand(2, k, 1)
        x, y = np.where(x + y > 1, 1 - x, x), np.where(x + y > 1, 1 - y, y)
        return np.hstack([a[t] + x * (b[t] - a[t]) + y * (c[t] - a[t]), n[t]])

    every = np.arange(len(faces))
    out = [pick(every, count - count // 2 if len(hands) else count)]
    size = .15 * (v.max() - v.min()) / 2
    for h in hands:
        near = every[((np.minimum(np.minimum(a, b), c) < h + size) & (np.maximum(np.maximum(a, b), c) > h - size)).all(1)]
        got, want = [], count // 2 // len(hands)
        for _ in range(60):
            if not len(near) or sum(map(len, got)) >= want:
                break
            p = pick(near, want)
            got.append(p[(np.abs(p[:, :3] - h) < size).all(1)])
        out += [x for x in got]
        extra = sum(map(len, got)) - want
        if extra > 0:
            out[-1] = out[-1][:len(out[-1]) - extra]
    out = np.concatenate(out)
    return np.concatenate([out, pick(every, count - len(out))]) if len(out) < count else out


def net(name, hands=.5, **k):
    model = PCAE(N=N, deterministic=True, hierarchical_ratio=hands, output_dim=len(BONES), **{"input_normal": False, **k})
    state = common.load_checkpoint(common.weights("make-it-animatable", "output", "best", "new", name + ".pth"))
    model.load_state_dict(state["model"], strict=True)
    return model.to(dev).eval()


def tensor(a):
    return torch.from_numpy(np.asarray(a, dtype=np.float32))[None].to(dev)


with torch.no_grad():
    # 1. roughly where the joints are -> turn the body to face forward, hips at the origin
    common.progress(.05, "finding the body")
    low, high = verts.min(0), verts.max(0)
    centre, scale = (low + high) / 2, 2 / (high - low).max()
    pts = tensor((sample(verts, N)[:, :3] - centre) * scale)
    rough = net("joints_coarse", hands=0., predict_bw=False, predict_joints=True, predict_joints_tail=True)(pts).joints[0].cpu().numpy()
    hips, right, left = (rough[ID[b], :3] for b in ("Hips", "RightUpLeg", "LeftUpLeg"))
    z = np.cross(left - right, (left + right) / 2 - hips)                # out of the belly
    z *= np.sign(np.dot(z, np.cross(left - right, [0, -1, 0]))) or 1
    x = left - right
    x /= np.linalg.norm(x)
    z = z - x * np.dot(z, x)
    z /= np.linalg.norm(z)
    turn = np.stack([x, np.cross(z, x), z])                             # rows: new axes
    if opt.get("upright", True):                                        # only turn around the vertical axis
        a = np.arctan2(-x[2], x[0])
        turn = np.array([[np.cos(a), 0, -np.sin(a)], [0, 1, 0], [np.sin(a), 0, np.cos(a)]])
    v = ((verts - centre) * scale - hips) @ turn.T
    hands = [((rough[ID[s + "Hand"], 3:] - hips) @ turn.T) for s in ("Left", "Right")]
    pts = sample(v, N, hands)
    grow = 1 / np.abs(pts[:, :3]).max()
    pts[:, :3] *= grow
    v = v * grow
    p, pn = tensor(pts[:, :3]), tensor(pts)

    # 2. the exact joints and the pose
    common.progress(.25, "placing the bones")
    joints = net("joints", kinematic_tree=JOINTS[0], predict_bw=False, predict_joints=True, predict_joints_tail=True, joints_attn_causal=True)(p).joints
    pose = net("pose", kinematic_tree=JOINTS[0], predict_bw=False, predict_pose_trans=True, pose_mode="ortho6d", pose_input_joints=True,
               pose_attn_causal=True)(p, joints=joints).pose_trans
    pose, _ = pose_rot_to_global(pose.float().cpu(), joints[..., :3].float().cpu(), torch.tensor(PARENT))
    pose = pose[0].numpy().astype(np.float64)
    joints = joints[0].float().cpu().numpy().astype(np.float64)

    # 3. which bone moves which point
    common.progress(.5, "skin weights")
    a, b = net("bw"), net("bw_normal", input_normal=True, input_attention=True)
    vn = tensor(np.concatenate([v, normals @ turn.T], 1))
    arms = torch.tensor([i for i, n in enumerate(BONES) if any(x in n for x in ("Spine", "Shoulder", "Arm"))], device=dev)
    w = []
    for part in vn.split(50000, 1):
        plain, fine = a(p, part[..., :3]).bw[0], b(pn, part).bw[0]
        fine[:, arms] = plain[:, arms]                                  # like the authors: these are better without normals
        w.append(fine.float().cpu())
    w = torch.cat(w).numpy().astype(np.float64)

# back to the place and size of the original model
size = scale * grow
to = np.eye(4)
to[:3, :3] = turn * size
to[:3, 3] = -(turn @ (centre * scale + hips)) * grow
back = np.linalg.inv(to)
heads = joints[:, :3] @ back[:3, :3].T + back[:3, 3]
tails = joints[:, 3:] @ back[:3, :3].T + back[:3, 3]
common.progress(.9, "cleaning the weights")
finish(dst, verts, faces, BONES, PARENT, heads, tails, w, turn.T, opt.get("height", 1.8), pose=pose[:, :3, :3], kind="human")
common.progress(1., "done")
