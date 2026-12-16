"""Picture -> shape with TripoSG (MIT). Needs the cut-out picture as RGBA PNG."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import code, cutout, progress, start, weights

picture, out, o = start()
code("triposg")

import numpy as np
import torch
import diffusers.models.normalization as normalization
from safetensors.torch import load_file
from transformers import Dinov2Model

normalization.LayerNorm = getattr(normalization, "LayerNorm", torch.nn.LayerNorm)           # newer diffusers dropped the name
from triposg.models.autoencoders import TripoSGVAEModel
from triposg.models.transformers import TripoSGDiTModel
from surface import extract, finish

torch.set_grad_enabled(False)
steps, guidance, tokens = int(o.get("steps", 50)), float(o.get("guidance", 7)), int(o.get("tokens", 4096))
W = weights("triposg")


def load(cls, folder, dtype, build="meta"):
    config = {k: v for k, v in cls.load_config(f"{W}/{folder}").items() if not k.startswith("_")}
    with torch.device(build):
        net = cls(**config)
    net.load_state_dict({k: v.to(dtype) for k, v in load_file(f"{W}/{folder}/diffusion_pytorch_model.safetensors").items()}, assign=True)
    return net.eval()


progress(.02, "TripoSG: reading the picture")
dino = Dinov2Model.from_pretrained(f"{W}/image_encoder_dinov2", dtype=torch.float32)
im = cutout(picture, (255, 255, 255), .1).resize((256, 256), 3).crop((16, 16, 240, 240))
x = torch.from_numpy(np.asarray(im).copy()).float() / 255
x = ((x - torch.tensor([.485, .456, .406])) / torch.tensor([.229, .224, .225])).permute(2, 0, 1)[None].cuda()
cond = dino.cuda().eval()(x).last_hidden_state.half()
del dino

net = load(TripoSGDiTModel, "transformer", torch.float16).cuda()
z = torch.randn((1, tokens, 64), generator=torch.Generator("cuda").manual_seed(int(o.get("seed", 1))), device="cuda")
context = torch.cat([torch.zeros_like(cond), cond])
sigma = torch.linspace(1, 0, steps + 1).tolist()
for i in range(steps):
    none, good = net(torch.cat([z, z]).half(), torch.full((2,), sigma[i] * 1000, device="cuda"), encoder_hidden_states=context, return_dict=False)[0].float().chunk(2)
    z = z + (sigma[i] - sigma[i + 1]) * (none + guidance * (good - none))
    progress(.1 + .6 * (i + 1) / steps, "TripoSG: making the shape")
del net
torch.cuda.empty_cache()

vae = load(TripoSGVAEModel, "vae", torch.float32, "cpu").cuda()
d = vae.decoder
h = vae.post_quant(z)
for b in d.blocks[:-1]:
    h = b(h)


def field(p):
    r = []
    for q in p.split(100000):
        q = d.proj_query(vae.embedder(q[None]))
        r.append(-d.proj_out(d.norm_out(d.blocks[-1](q, encoder_hidden_states=h)))[0, :, 0])
    return torch.cat(r)


resolution = int(o.get("resolution", 1024))
for r, near in ((resolution, .95), (resolution, .6), (resolution // 2, .95)):           # a thin, open shape has far more surface than a figure
    try:
        v, f = extract(field, r, near=near, report=lambda x: progress(.7 + .25 * x, "TripoSG: drawing the surface"))
        break
    except torch.OutOfMemoryError:
        if r != resolution:
            raise
    torch.cuda.empty_cache()
v, f = finish(v, f)
np.savez(out, v=v.astype(np.float32), f=f.astype(np.int32))
progress(1, "done")
