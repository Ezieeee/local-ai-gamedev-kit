"""Puts the fine detail of the original picture (face, letters, buckles) on the side of the model that the picture shows."""
import math

import numpy as np
import torch
import torch.nn.functional as F

import comfy.model_management as mm
import comfy.utils
from comfy_api.latest import IO

CATEGORY = "3d/gamedev"


def blur(x, mask, size):
    """Gaussian blur of [C,H,W] that only looks at pixels inside the mask."""
    k = max(1, round(3 * size))
    w = torch.exp(-.5 * (torch.arange(-k, k + 1, device=x.device).float() / size) ** 2)
    w = w / w.sum()

    def run(a):
        a = F.conv2d(a[:, None], w.view(1, 1, -1, 1), padding=(k, 0))
        return F.conv2d(a, w.view(1, 1, 1, -1), padding=(0, k))[:, 0]
    return run(x * mask) / run(mask.expand_as(x)).clamp(min=1e-4)


def square(image, mask, margin=.06):
    """Cuts the object out: [3,S,S] picture and [1,S,S] mask with the object in the middle."""
    x, m = image[0, ..., :3].permute(2, 0, 1).float(), mask[:1].float()
    if m.shape[1:] != x.shape[1:]:
        m = F.interpolate(m[None], size=x.shape[1:], mode="bilinear")[0]
    on = (m[0] > .5).nonzero()
    if not len(on):
        raise ValueError("Nothing is left of the picture after the background was removed.")
    a, b = on.amin(0), on.amax(0) + 1
    side = round(float((b - a).max()) * (1 + 2 * margin))
    top, left = ((a + b - side) // 2).tolist()
    pad = (max(0, -left), max(0, left + side - x.shape[2]), max(0, -top), max(0, top + side - x.shape[1]))
    x, m = F.pad(x[None], pad, mode="replicate")[0], F.pad(m, pad)
    top, left = top + pad[2], left + pad[0]
    return x[:, top:top + side, left:left + side], m[:, top:top + side, left:left + side]


class View:
    """The picture's camera. Numbers: move x, move y, zoom, look from the side, look from above, roll, depth (0 = no perspective)."""

    def __init__(self, v, f, normals):
        from comfy_extras import nodes_mesh_postprocess as post
        self.post, self.v, self.f, self.n = post, v, f, normals
        self.center = (v.amin(0) + v.amax(0)) / 2
        self.size = float((v.amax(0) - v.amin(0))[:2].max())
        self.tri = v[f]
        self.bvh = post._build_triangle_bvh(self.tri)

    def camera(self, q):
        x, y, zoom, yaw, pitch, roll, depth = (float(a) for a in q)
        half = self.size / 2 * math.exp(zoom)
        fov = min(max(depth, .02), 1.2)
        away = half / math.tan(fov / 2)
        back = np.array([math.sin(yaw) * math.cos(pitch), math.sin(pitch), math.cos(yaw) * math.cos(pitch)])
        right = np.array([math.cos(yaw), 0, -math.sin(yaw)])
        up = np.cross(back, right)
        up, right = up * math.cos(roll) + right * math.sin(roll), right * math.cos(roll) - up * math.sin(roll)
        at = self.center.cpu().numpy() + right * x * self.size + up * y * self.size
        d = lambda a: {k: float(b) for k, b in zip("xyz", a)}
        return {"position": d(at + back * away), "target": d(at), "up": d(up), "fov": math.degrees(fov), "zoom": 1., "cameraType": "perspective"}

    def bake(self, q, picture, mask, base, uv, deep=.008):
        """Picture [3,S,S] -> texture. Small hollows just behind an edge (eyelids, folds) count as seen, so no old colour shines through there."""
        post = self.post
        eye, f, r, u, fov, _ = post._mesh_view_camera(self.camera(q), self.v.device)
        side, tn, size = base.shape[0], math.tan(fov / 2), self.size
        face, bary, on = post._rasterize_uv_barycentric(self.f.cpu().numpy(), post._normalize_uvs_to_unit(uv.cpu().numpy()), side)
        corners, b = self.f[face[on]], bary[on][:, :, None]
        p = (b * self.v[corners]).sum(1) - eye
        n = F.normalize((b * self.n[corners]).sum(1), dim=-1)
        z, far = p @ f, p.norm(dim=-1)
        at = torch.stack([(p @ r) / (z * tn), -(p @ u) / (z * tn)], -1)[None, None]
        facing = -(n * p).sum(-1) / far
        _, _, depth = self.render(q, 2048)
        depth = depth.nan_to_num(posinf=1e9)[None, None]
        soft = lambda x: x.clamp(0, 1) ** 2 * (3 - 2 * x.clamp(0, 1))
        seen = 0                                                        # looked up at several places around the point, so the edge of what is seen is soft
        around = [(dx, dy) for dx in (-2.4, -1.2, 0, 1.2, 2.4) for dy in (-2.4, -1.2, 0, 1.2, 2.4)]
        for o in around:
            hidden = far - F.grid_sample(depth, at + at.new_tensor(o) / 1024, mode="nearest", align_corners=False)[0, 0, 0]
            seen = seen + soft((2 * deep * size - hidden) / (deep * size)) / len(around)
        w = soft((facing - .08) / .4) * soft(seen * 1.6 - .15) * (at[0, 0].abs().amax(-1) < 1)
        w = w * F.grid_sample(mask[None], at, align_corners=False)[0, 0, 0]
        new = F.grid_sample(picture[None], at, mode="bicubic", align_corners=False, padding_mode="border")[0, :, 0].T.clamp(0, 1)
        old = self.follow(p, base[on], new, w)
        out = torch.zeros_like(base)
        out[on] = torch.lerp(old, new, w[:, None])
        return post._jfa_fill(torch.cat([out, out[..., :1]], -1), on)[..., :3]

    def follow(self, p, old, new, w, near=.012, reach=.05):
        """The places that the picture does not show take over the change of colour of the places next to them, so there is no edge and nothing of the old painting sticks out."""
        low, light = p.amin(0), lambda x: x.clamp(0, 1) ** 2.2 + .003
        change, total = torch.zeros_like(old), torch.zeros_like(w)
        for k, part in ((near / 3, 6.), (near, 1.), (near * 2, .25), (reach, .06)):     # grids from fine to coarse
            step = k * self.size
            n = ((p.amax(0) - low) / step).ceil().long() + 3
            cell = (p - low) / step + 1
            def spread(x):
                """weighted sum of the points in every cell, then a small blur"""
                g = torch.zeros(int(n.prod()), x.shape[1], device=x.device)
                c = cell.round().long()
                g.index_add_(0, (c[:, 0] * n[1] + c[:, 1]) * n[2] + c[:, 2], x)
                g = g.T.view(1, -1, *n.tolist())
                for _ in range(2):
                    g = F.avg_pool3d(g, 3, 1, 1)
                return F.grid_sample(g, (cell[:, [2, 1, 0]] / (n[[2, 1, 0]] - 1) * 2 - 1)[None, None, None], align_corners=True)[0, :, 0, 0].T
            v = w[:, None] ** 2
            g = spread(torch.cat([light(new) * v, light(old) * v, v, torch.ones_like(v)], 1))
            share = (g[:, 6] / g[:, 7].clamp(min=1e-6)).clamp(0, 1)     # how much of the surroundings the picture shows
            k = part * share / (share + .02)
            change += k[:, None] * (g[:, :3] / g[:, 3:6].clamp(min=1e-9)).clamp(.2, 5).log()
            total += k
        change = change / total.clamp(min=1e-6)[:, None] * (total / .06).clamp(0, 1)[:, None]
        return ((light(old) * change.exp() - .003).clamp(0, 1)) ** (1 / 2.2)

    def render(self, q, side, texture=None, uv=None):
        eye, f, r, u, fov, half = self.post._mesh_view_camera(self.camera(q), self.v.device)
        k = {} if texture is not None else {"vertex_normals": self.n, "render_normal": torch.stack([r, u, -f])}
        return self.post._render_view(self.tri, self.bvh, uv, self.f, texture, eye, f, r, u, fov, side, side, ortho_half=half, **k)


def fit(view, mask, guide, tick):
    """Finds the camera of the picture: the outline has to match, and the surface directions too when a normal map is there."""
    from scipy.optimize import minimize
    small = lambda a, s: F.interpolate(a[None], size=(s, s), mode="area")[0]

    def cost(q, side):
        n, hit, _ = view.render(q, side)
        m = targets[side][0]
        hit = hit.float()
        c = 1 - (hit * m).sum() / torch.maximum(hit, m).sum().clamp(min=1)
        if guide is not None:
            both = hit * (m > .9)
            a = F.normalize(n * 2 - 1, dim=-1)
            c = c + .8 * (((1 - (a * targets[side][1]).sum(-1)) * both).sum() / both.sum().clamp(min=1))
        return float(c) + .02 * float(q[3] ** 2 + q[4] ** 2) + .05 * float(q[5] ** 2)

    targets = {}
    for s in (160, 448):
        g = None if guide is None else F.normalize(small(guide, s).permute(1, 2, 0) * 2 - 1, dim=-1)
        targets[s] = (small(mask, s)[0], g)
    # the first guess: the same box as the outline
    on = (mask[0] > .5).nonzero().float() / mask.shape[1]
    a, b = on.amin(0), on.amax(0)
    ext = (view.v.amax(0) - view.v.amin(0)) / view.size
    zoom = math.log(float(((ext[1] / (b[0] - a[0])) + (ext[0] / (b[1] - a[1]))) / 2))
    best = None
    step = np.array([.02, .02, .03, .06, .05, .02, .12])
    for depth in (.1, .45, .8):
        x = np.array([0, 0, zoom, 0, 0, 0, depth])
        r = minimize(cost, x, args=(160,), method="Nelder-Mead", options={"maxfev": 130, "initial_simplex": np.vstack([x, x + np.diag(step)]), "xatol": 1e-4, "fatol": 1e-5})
        tick()
        if best is None or r.fun < best.fun:
            best = r
    r = minimize(cost, best.x, args=(448,), method="Nelder-Mead", options={"maxfev": 220, "initial_simplex": np.vstack([best.x, best.x + np.diag(step * .25)]), "xatol": 1e-5, "fatol": 1e-6})
    tick()
    return r.x, r.fun


def nudge(normals, hit, guide, mask, limit=.02):
    """The model never follows the picture to the pixel. Finds a smooth field of small moves that lays the picture's surface directions on the model's. [1,S,S,2], in units of the picture."""
    with torch.inference_mode(False), torch.enable_grad():
        a = F.normalize(normals.clone().permute(2, 0, 1)[None] * 2 - 1, dim=1)
        b, m, on = guide.clone()[None] * 2 - 1, mask.clone()[None], hit.clone()[None]
        S = a.shape[-1]
        y, x = torch.meshgrid(*[(torch.arange(S, device=a.device) + .5) / S * 2 - 1] * 2, indexing="ij")
        grid = torch.stack([x, y], -1)[None]
        d = torch.zeros(1, 2, 8, 8, device=a.device)
        for cells, soft in ((8, 12), (16, 8), (32, 5), (64, 3), (128, 1.5)):
            d = F.interpolate(d, size=(cells, cells), mode="bicubic", align_corners=True).detach().requires_grad_()
            opt = torch.optim.Adam([d], lr=.0016)
            wa, wb = (blur(q[0], torch.ones_like(q[0, :1]), soft)[None] for q in (a, b))
            for _ in range(60):
                move = F.interpolate(d, size=(S, S), mode="bicubic", align_corners=True)
                g = grid + move.permute(0, 2, 3, 1)
                w = on * F.grid_sample(m, g, align_corners=False).clamp(0, 1)
                c = ((wa - F.grid_sample(wb, g, align_corners=False, padding_mode="border")).square().sum(1, keepdim=True).clamp(max=.6) * w).sum() / w.sum()
                rough = ((d[..., 1:] - d[..., :-1]).square().mean() + (d[..., 1:, :] - d[..., :-1, :]).square().mean()) * cells ** 2
                opt.zero_grad()
                (c + 4. * rough + 8. * d.square().mean()).backward()
                opt.step()
                with torch.no_grad():
                    d.clamp_(-2 * limit, 2 * limit)
        move = F.interpolate(d, size=(S, S), mode="bicubic", align_corners=True)
        return (grid + move.permute(0, 2, 3, 1)).detach(), float(move.detach().abs().mean()) / 2


class Paint(IO.ComfyNode):
    @classmethod
    def define_schema(cls):
        return IO.Schema(
            node_id="GameDev3DPaintFromPicture", display_name="Fine Colours from the Picture", category=CATEGORY,
            description="Finds out from where the picture shows the model, and puts the picture's own fine detail on that side. Shadows and highlights of the picture stay out: "
                        "the broad colours come from the texture that is already there. The other sides do not change.",
            inputs=[
                IO.Mesh.Input("mesh", tooltip="A model with UVs and a texture."),
                IO.Image.Input("image"),
                IO.Mask.Input("mask"),
                IO.Image.Input("guide", optional=True, tooltip="Normal map of the picture from \"Fine Detail\". With it the fit is more exact."),
                IO.Float.Input("strength", default=1., min=0., max=1., step=.05, tooltip="0 = off."),
                IO.Float.Input("match", default=.035, min=.005, max=.2, step=.005, advanced=True, tooltip="Details smaller than this share of the picture come from the picture, larger colours from the texture."),
            ],
            outputs=[IO.Mesh.Output(display_name="mesh"), IO.Image.Output(display_name="base_color"), IO.Image.Output(display_name="fit", tooltip="Left: the picture. Right: the model from the same place.")],
        )

    @classmethod
    def execute(cls, mesh, image, mask, strength, match, guide=None):
        if strength <= 0:
            return IO.NodeOutput(mesh, mesh.texture, image)
        if mesh.uvs is None or mesh.texture is None:
            raise ValueError("\"Fine Colours from the Picture\" needs a model that already has a texture.")
        import copy
        from comfy_extras import nodes_mesh_postprocess as post
        dev = mm.get_torch_device()
        v, f, _, uv, n = post.get_mesh_batch_item(mesh, 0)
        v, f, uv = v.to(dev).float(), f.to(dev).long(), uv.to(dev).float()
        n = n.to(dev).float() if n is not None else post._compute_vertex_normals(v, f)
        tex = mesh.texture[0].to(dev).float()
        pic, m = square(image.to(dev), mask.to(dev))
        if guide is not None:
            # the guide was cut out with its own margin: bring both to the same frame
            g = guide[0, ..., :3].permute(2, 0, 1).to(dev).float()
            gm = (g.amin(0, keepdim=True) < .985).float()
            on = (gm[0] > .5).nonzero()
            a, b = on.amin(0), on.amax(0) + 1
            s = round(float((b - a).max()) * 1.12)
            top, left = ((a + b - s) // 2).tolist()
            g = F.pad(g, (200, 200, 200, 200), value=1.)[:, top + 200:top + 200 + s, left + 200:left + 200 + s]
            guide = g
        bar = comfy.utils.ProgressBar(6)
        view = View(v, f, n)
        q, left_over = fit(view, m, guide, lambda: bar.update(1))
        side = min(2048, max(1024, pic.shape[1]))
        pic = F.interpolate(pic[None], size=(side, side), mode="bicubic", antialias=True)[0].clamp(0, 1)
        m = F.interpolate(m[None], size=(side, side), mode="bilinear")[0]
        if guide is not None:
            normals, hit, _ = view.render(q, 1024)
            grid, moved = nudge(normals, hit[None].float(), F.interpolate(guide[None], size=(1024, 1024), mode="area")[0], F.interpolate(m[None], size=(1024, 1024), mode="area")[0])
            grid = F.interpolate(grid.permute(0, 3, 1, 2), size=(side, side), mode="bilinear", align_corners=False).permute(0, 2, 3, 1)
            pic, m = (F.grid_sample(a[None], grid, mode=how, align_corners=False, padding_mode=pad)[0].clamp(0, 1) for a, how, pad in ((pic, "bicubic", "border"), (m, "bilinear", "zeros")))
            print(f"[gamedev3d] small parts moved into place, {moved:.2%} on average")
        now, hit, _ = view.render(q, side, tex, uv)
        now, hit = now.permute(2, 0, 1), hit[None].float()
        iou = float((hit * (m > .5)).sum() / torch.maximum(hit, (m > .5).float()).sum())
        print(f"[gamedev3d] picture fitted to the model: outline {iou:.1%}, rest {left_over:.3f}, camera {np.round(q, 3).tolist()}")
        if iou < .8:
            print("[gamedev3d] the picture does not fit this model well, so its colours were not used")
            return IO.NodeOutput(mesh, mesh.texture, image)
        both = hit * (m > .6)
        size = match * side
        light = lambda x: x.clamp(0, 1) ** 2.2
        broad_now, broad_pic = blur(light(now), both, size), blur(light(pic), both, size)
        new = light(pic) * ((broad_now + .004) / (broad_pic + .004)).clamp(.25, 4)
        new = torch.lerp(light(now), new, strength * both).clamp(0, 1) ** (1 / 2.2)
        # stay away from the outline, where the picture already mixes with the background
        safe = 1 - F.max_pool2d(1 - both[None], 2 * max(1, side // 400) + 1, 1, max(1, side // 400))[0]
        out = view.bake(q, new, safe, tex, uv)
        result = copy.copy(mesh)
        result.texture = out[None].to(mesh.texture)
        bar.update_absolute(6, 6)
        after, _, _ = view.render(q, side, out, uv)
        return IO.NodeOutput(result, result.texture, torch.cat([(pic * m).permute(1, 2, 0), after], 1)[None].cpu())


class CleanNormalMap(IO.ComfyNode):
    @classmethod
    def define_schema(cls):
        return IO.Schema(
            node_id="GameDev3DCleanNormalMap", display_name="Clean Normal Map", category=CATEGORY,
            description="In narrow gaps (between the lips, behind a strap, under the hair) a baked normal map picks up the opposite side and gets dark dots and scratches. "
                        "Such places are found by their impossible steepness and made flat.",
            inputs=[
                IO.Image.Input("normal_map"),
                IO.Float.Input("steepest", default=60., min=20., max=89., step=1., tooltip="Directions that lean more than this many degrees away from the surface are errors."),
            ],
            outputs=[IO.Image.Output(display_name="normal_map")],
        )

    @classmethod
    def execute(cls, normal_map, steepest):
        dev, out = mm.get_torch_device(), []
        for x in normal_map:
            n = F.normalize(x[..., :3].permute(2, 0, 1).to(dev).float() * 2 - 1, dim=0)
            side = n.shape[-1]
            limit = math.cos(math.radians(steepest))
            bad = (n[2:3] < limit).float()
            grow = max(1, side // 1024)
            bad = F.max_pool2d(bad[None], 2 * grow + 1, 1, grow)
            bad = F.avg_pool2d(bad, 2 * grow + 1, 1, grow)[0]
            flat = n.new_tensor([0, 0, 1]).view(3, 1, 1)
            n = F.normalize(torch.lerp(n, flat.expand_as(n), bad), dim=0)
            out.append(((n + 1) / 2).permute(1, 2, 0).to(normal_map))
        return IO.NodeOutput(torch.stack(out))


NODES = [Paint, CleanNormalMap]
