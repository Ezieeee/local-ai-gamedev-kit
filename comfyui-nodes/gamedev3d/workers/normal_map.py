"""Picture -> normal map with StableNormal turbo (Stable-X, Apache-2.0). The shape models that follow see grooves and folds better in it than in a colour picture.
python normal_map.py in.png out.png '{}'"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import numpy as np                                                      # noqa: E402
import torch                                                            # noqa: E402
import torch.nn.functional as F                                         # noqa: E402

import common                                                           # noqa: E402


class NormalMap:
    """Loads the networks once. Call it with pictures [B,3,H,W] (0..1, sides divisible by 64); it returns unit normals of the same size."""

    def __init__(self):
        from diffusers import AutoencoderKL, UNet2DConditionModel
        from safetensors.torch import load_file
        W = common.weights("stable-normal")

        def net(cls, folder, config, half=False):
            m = cls(**{k: v for k, v in cls.load_config(f"{W}/{config}").items() if not k.startswith("_")})
            s = load_file(f"{W}/{folder}/diffusion_pytorch_model.fp16.safetensors")
            if folder == "vae":                                         # older names of the attention layers
                new = {"query": "to_q", "key": "to_k", "value": "to_v", "proj_attn": "to_out.0"}
                s = {".".join(new.get(p, p) for p in k.split(".")): v for k, v in s.items()}
            missing = m.load_state_dict(s, strict=not half).missing_keys
            assert all(k.startswith(("up_blocks", "conv_out", "conv_norm_out")) for k in missing), missing
            return m.eval()

        self.vae = net(AutoencoderKL, "vae", "vae").float().cuda()
        # the "control net" is a second copy of the first half of the same network, without its usual zero layers
        self.first = net(UNet2DConditionModel, "controlnet", "unet", True).half().cuda()
        self.main = net(UNet2DConditionModel, "unet", "unet").half().cuda()

    @torch.no_grad()
    def __call__(self, x):
        scale = self.vae.config.scaling_factor
        z = (self.vae.encode(x * 2 - 1).latent_dist.mode() * scale).half()
        text, t = torch.zeros(len(x), 257, 1024, dtype=torch.float16, device="cuda"), torch.zeros(len(x), device="cuda")
        c = self.first
        emb = c.time_embedding(c.time_proj(t).half())
        h = c.conv_in(z)
        down = (h,)
        for b in c.down_blocks:
            h, r = b(h, temb=emb, encoder_hidden_states=text) if getattr(b, "has_cross_attention", False) else b(h, temb=emb)
            down += r
        h = c.mid_block(h, emb, encoder_hidden_states=text)
        z = self.main(z, t, encoder_hidden_states=text, down_block_additional_residuals=down, mid_block_additional_residual=h, return_dict=False)[0]
        return F.normalize(self.vae.decode(z.float() / scale, return_dict=False)[0], dim=1)


def blur(x, size):
    k = torch.arange(-size, size + 1, device=x.device).float()
    k = torch.exp(-.5 * (k / (size / 2.5)) ** 2)
    k = (k / k.sum()).view(1, 1, -1, 1).expand(x.shape[1], 1, -1, 1)
    x = F.conv2d(F.pad(x, (0, 0, size, size), mode="replicate"), k, groups=x.shape[1])
    return F.conv2d(F.pad(x, (size, size, 0, 0), mode="replicate"), k.transpose(2, 3), groups=x.shape[1])


@torch.no_grad()
def normal_map(picture, side=1024, zoom=1, face=None, sharp=None, strength=1.):
    """RGB picture on white, the object in the middle -> RGB normal map of the same size.
    zoom 2 or more: looks at the picture again in enlarged, overlapping pieces, so that small things such as eyes, buckles and fingers show up too.
    face (middle x, middle y, size, 0..1 of the picture): looks at the face once more on its own, from the sharpest version of the picture."""
    from PIL import Image
    net = NormalMap()
    load = lambda s: torch.from_numpy(np.asarray(picture.resize((s, s), Image.LANCZOS)).copy()).float().permute(2, 0, 1)[None].cuda() / 255
    n = net(load(side))
    level = 1
    while level < zoom:
        level *= 2
        big = side * level
        x = load(big)
        base = F.interpolate(n, size=(big, big), mode="bicubic")
        total, weight = torch.zeros_like(base), torch.zeros_like(base[:, :1])
        w = torch.hann_window(side + 2, device="cuda")[1:-1]
        w = (w[:, None] * w[None])[None, None] + 1e-4
        spots = range(0, big - side + 1, side // 2)
        for a in spots:
            for b in spots:
                piece = x[..., a:a + side, b:b + side]
                if float((piece < .98).any(1).float().mean()) < .002:
                    continue                                            # only background
                low = blur(base[..., a:a + side, b:b + side], side // 24)
                new = net(piece)
                total[..., a:a + side, b:b + side] += w * (low + new - blur(new, side // 24))      # large forms from the whole picture, small ones from the piece
                weight[..., a:a + side, b:b + side] += w
        n = F.normalize(torch.where(weight > 0, total / weight.clamp(min=1e-6), base), dim=1)
    if face is not None:
        sharp = sharp or picture
        S, big = sharp.width, n.shape[-1]
        half = face[2] * .95
        box = [round(a * big) for a in (face[0] - half, face[1] - half)]
        size = min(round(2 * half * big), big)
        left, top = (min(max(0, a), big - size) for a in box)
        k = S / big
        piece = sharp.crop([round(a * k) for a in (left, top, left + size, top + size)]).resize((768, 768), Image.BICUBIC)
        new = net(torch.from_numpy(np.asarray(piece).copy()).float().permute(2, 0, 1)[None].cuda() / 255)
        old = n[..., top:top + size, left:left + size]
        new = F.interpolate(new, size=(size, size), mode="bicubic", antialias=True)
        soft = max(3, size // 5)
        y = torch.linspace(-1, 1, size, device="cuda")
        w = ((1.05 - (y[:, None] ** 2 + y[None] ** 2).sqrt()) / .35).clamp(0, 1)
        w = w * w * (3 - 2 * w) * strength
        n[..., top:top + size, left:left + size] = torch.lerp(old, F.normalize(blur(old, soft) + new - blur(new, soft), dim=1), w)
        n = F.normalize(n, dim=1)
    n = ((F.interpolate(n, size=picture.size[::-1], mode="bicubic", antialias=True)[0].permute(1, 2, 0) + 1) * 127.5).round().clamp(0, 255).byte().cpu().numpy()
    return Image.fromarray(n)


def with_alpha(path, margin, side, zoom=1, background=(255, 255, 255), face=None, strength=1.):
    """Square normal map of a cut-out RGBA picture, transparent outside the object."""
    from PIL import Image
    sharp, mask = common.cutout(path, background, margin), common.cutout(path, background, margin, alpha=True)
    if face is not None:                                                # given in the box of the object: x from its middle, y from its top, both in heights
        a = mask.point(lambda x: 255 * (x > 12)).getbbox()
        h, S = a[3] - a[1], mask.width
        face = ((a[0] + a[2]) / 2 + face[0] * h) / S, (a[1] + face[1] * h) / S, face[2] * h / S
    mask = mask.resize((side, side), Image.LANCZOS)
    n = normal_map(sharp.resize((side, side), Image.LANCZOS), 1024 if side >= 1024 else side, zoom, face, sharp, strength)
    n.putalpha(mask)
    return n


if __name__ == "__main__":
    a, b, o = common.start()
    common.progress(.1, "normal map of the picture")
    with_alpha(a, float(o.get("margin", .05)), int(o.get("side", 1536)), int(o.get("zoom", 2)), face=o.get("face"), strength=float(o.get("face_strength", 1))).save(b)
    common.progress(1, "done")
