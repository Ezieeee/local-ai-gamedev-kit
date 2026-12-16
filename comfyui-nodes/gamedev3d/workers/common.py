"""Shared by the workers: folders, progress, arguments. A worker runs as its own process, so the graphics card is free again when it ends."""
import argparse
import json
import os
import sys

import numpy as np

DATA = os.environ.get("GAMEDEV3D_DATA") or ""          # ComfyUI\models\gamedev3d


def start():
    """python worker.py in.npz out.npz '{"options": ...}'   Returns them and opens the folders with the packages and the model code."""
    a, b, options = sys.argv[1:4]
    sys.path.append(os.path.join(DATA, "_packages"))   # last: ComfyUI's own versions win
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
    return a, b, json.loads(options)


def code(name):
    """Adds the downloaded source code of a model to the search path."""
    p = os.path.join(DATA, "_code", name)
    if not os.path.isdir(p):
        raise SystemExit(f"MISSING: {p}")
    sys.path.insert(0, p)
    return p


def weights(*parts):
    p = os.path.join(DATA, *parts)
    if not os.path.exists(p):
        raise SystemExit(f"MISSING: {p}")
    return p


def progress(done, text):
    print(f"@@{done:.3f} {text}", flush=True)


def load_checkpoint(path):
    """Only numbers and settings are read, never code (weights_only)."""
    import torch
    from collections import OrderedDict
    torch.serialization.add_safe_globals([argparse.Namespace, (OrderedDict, "box.box.Box"), torch._tensor._rebuild_from_type_v2])
    return torch.load(path, map_location="cpu", weights_only=True, mmap=True)


def rotation_between(a, b):
    """Smallest rotation that turns direction a to direction b (arrays of vectors)."""
    a = a / np.maximum(np.linalg.norm(a, axis=-1, keepdims=True), 1e-9)
    b = b / np.maximum(np.linalg.norm(b, axis=-1, keepdims=True), 1e-9)
    v, c = np.cross(a, b), (a * b).sum(-1)
    k = np.zeros(v.shape[:-1] + (3, 3))
    k[..., 0, 1], k[..., 0, 2], k[..., 1, 2] = -v[..., 2], v[..., 1], -v[..., 0]
    k -= np.swapaxes(k, -1, -2)
    r = np.eye(3) + k + k @ k / np.maximum(1 + c, 1e-6)[..., None, None]
    return r


def cutout(path, background, margin, alpha=False):
    """Cut-out RGBA picture -> square RGB picture, the object in the middle with some margin (or only its mask)."""
    from PIL import Image
    im = Image.open(path).convert("RGBA")
    box = im.getchannel("A").point(lambda a: 255 * (a > 12)).getbbox()
    if not box:
        raise SystemExit("ERROR: the picture is empty")
    im = im.crop(box)
    side = round(max(im.size) * (1 + 2 * margin))
    at = (side - im.width) // 2, (side - im.height) // 2
    if alpha:
        out = Image.new("L", (side, side))
        out.paste(im.getchannel("A"), at)
        return out
    out = Image.new("RGBA", (side, side), tuple(background) + (255,))
    out.alpha_composite(im, at)
    return out.convert("RGB")
