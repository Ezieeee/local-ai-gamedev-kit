"""The all-in-one workflow: 1. shape -> 2. mesh -> 3. texture. Every box runs a whole chain of ComfyUI's own nodes, with the settings that were tested."""
import copy
import math

import torch

import comfy.model_management as mm
import comfy.utils
import folder_paths
from comfy_api.latest import IO

from . import nodes_paint, nodes_shape
from .nodes_shape import CATEGORY, single

Work = IO.Custom("GAMEDEV3D_MODEL")
MODELS = ["TripoSG + Direct3D-V3", "TRELLIS.2", "TripoSG only (smooth, fast)"]
KINDS = ["triangles", "quads (QRemeshify)"]
MOST_PARTS = {False: 49152, True: 85000}                                # what TRELLIS.2 itself allows, and what can still work on 16 GB when nobody is in a hurry
MOST_TRIANGLES = 12_000_000
SLOW = "Off: open, hollow or leafy things step down to a detail that is quick. On: as much detail as fits on the graphics card, even if it takes 10 to 20 minutes. Simple things look the same either way."
SIZES = ["off", "1024", "2048", "4096", "8192"]


def call(name, **inputs):
    """Runs a node of ComfyUI (or of this kit) from code -> tuple of its outputs."""
    import nodes
    cls = nodes.NODE_CLASS_MAPPINGS.get(name)
    if cls is None:
        if name.startswith("MeshCleanup"):
            raise ValueError("mesh_cleanup.py is missing in ComfyUI\\custom_nodes. Copy it from the kit's comfyui-nodes folder and restart ComfyUI.")
        raise ValueError(f"This ComfyUI does not have the node \"{name}\". Update it to 0.48 or newer (update\\update_comfyui_stable.bat).")
    if hasattr(cls, "PREPARE_CLASS_CLONE"):
        out = cls.PREPARE_CLASS_CLONE(None).execute(**inputs)
        return out.args if hasattr(out, "args") else out
    return getattr(cls(), cls.FUNCTION)(**inputs)


def file(folder, *names, model="TRELLIS.2"):
    """The first of these files that is there."""
    for n in names:
        if folder_paths.get_full_path(folder, n):
            return n
    raise ValueError(f"{model} is not downloaded yet (missing: {names[0]}). Run download-3d-models.cmd and choose it there.")


def eyes(image, mask):
    """What TRELLIS.2 sees of the picture."""
    vision = call("CLIPVisionLoader", clip_name=file("clip_vision", "dino_v3_L_naf_fp32.safetensors"))[0]
    picture = call("ImageCropToMask", images=image, masks=mask, width=1024, height=1024, pad_factor=1.1, grow_mask=0, background="#000000")[0]
    return call("Trellis2Conditioning", clip_vision_model=vision, image=picture)


def trellis_model():
    return call("UNETLoader", unet_name=file("diffusion_models", "trellis_2_bf16.safetensors", "trellis_2_int8_convrot.safetensors"), weight_dtype="default")[0]


def shape_vae():
    return call("VAELoader", vae_name=file("vae", "trellis_2_shape_vae_bf16.safetensors"))[0]


def hidden(raw, closed, views=48, n=320):
    """How much of what one can see of the raw shape, from all sides, is behind a lid in the closed one (0 - 1)."""
    dev, total = mm.get_torch_device(), 0.
    a, b = (single(m)[0].to(dev).float() for m in (raw, closed))
    middle, size = (a.amin(0) + a.amax(0)) / 2, float((a.amax(0) - a.amin(0)).max())
    for k in range(views):
        z, turn = 1 - 2 * (k + .5) / views, k * 2.399963
        d = torch.tensor([math.sqrt(1 - z * z) * math.cos(turn), math.sqrt(1 - z * z) * math.sin(turn), z], device=dev)
        u = torch.linalg.cross(d, torch.tensor([0., 0., 1.] if abs(z) < .9 else [1., 0., 0.], device=dev))
        u = u / u.norm()
        look = torch.stack([u, torch.linalg.cross(d, u), d], 1)

        def depth(v):
            out = torch.full((n * n,), -9., device=dev)
            for part in v.split(8_000_000):
                q = (part - middle) @ look / size
                at = ((q[:, :2] / 1.8 + .5) * n).long().clamp(0, n - 1)
                out.scatter_reduce_(0, at[:, 0] * n + at[:, 1], q[:, 2], "amax")
            return out
        x, y = depth(a), depth(b)
        on = (x > -5) & (y > -5)
        total += float(((y - x)[on] > .04).float().mean())
    return total / views


def clean_surface(raw, patient=True):
    """Millions of loose triangles -> one clean skin. Small gaps are closed; an opening that one can look into (box, cup, hood) stays open, with what is inside."""
    run = lambda resolution, fill: call("RemeshMesh", mesh=raw, resolution=resolution, sign_mode={"sign_mode": "solid", "fill": fill, "qef": False}, band=1., project_back=0., fix_poles=False,
                                        smooth_iters=20, drop_small_components=.01, precluster_max_verts=20000000)[0]
    mesh = run(1024, 20.)
    lid = hidden(raw, mesh)
    mm.soft_empty_cache()
    print(f"[gamedev3d] closed skin hides {lid:.1%} of the shape" + (", so its openings stay open" if lid > .004 else ""))
    return run(1024 if patient else 768, 60.) if lid > .004 else mesh


def smaller(resolution):
    """The wanted detail and everything below it."""
    return [resolution] + [r for r in (1792, 1536, 1408, 1280, 1152, 1024) if r < resolution]


def upsample(positive, negative, shape_latent, vae, size, patient):
    """-> (positive, negative, latent) or None when this thing has too much surface for this detail."""
    out = call("Trellis2UpsampleStage", positive=positive, negative=negative, shape_latent=shape_latent, vae=vae, target_resolution=size)
    parts = len(out[2]["coords"])
    print(f"[gamedev3d] detail {size}: {parts:,} parts")
    return out[:3] if parts <= MOST_PARTS[patient] or size <= 1024 else None


def trellis_shape(image, mask, resolution, seed, steps, tick, patient=False):
    """The same chain as in the workflow "3D 1"."""
    positive, negative = eyes(image, mask)
    model, vae = trellis_model(), shape_vae()
    ready = lambda start, rescale: call("RescaleCFG", model=call("CFGOverride", model=model, cfg=1., start_percent=start, end_percent=1.)[0], multiplier=rescale)[0]
    run = lambda m, p, n, x, scheduler="normal": call("KSampler", model=m, seed=seed, steps=steps, cfg=7.5, sampler_name="euler", scheduler=scheduler, positive=p, negative=n, latent_image=x, denoise=1.)[0]
    first = call("ModelSamplingSD3", model=ready(.667, .7), shift=5.)[0]
    x = run(first, positive, negative, call("EmptyTrellis2LatentStructure", batch_size=1)[0])
    tick()
    voxel = call("VaeDecodeStructureTrellis2", samples=x, vae=vae, resolution="32")[0]
    second = ready(.769, .5)
    p, n, x = call("Trellis2ShapeStage", positive=positive, negative=negative, voxel=voxel)
    x = run(second, p, n, x)
    tick()
    for size in smaller(resolution):
        found = upsample(p, n, x, vae, size, patient)
        if found is None:                                               # open, hollow or leafy things have far more surface: very slow, and then it does not fit on the card
            continue
        p2, n2, fine = found
        latent = run(second, p2, n2, fine, "simple")
        try:
            outer = call("VaeDecodeShapeTrellis", samples=latent, vae=vae)[0]
            break
        except mm.OOM_EXCEPTION:
            if size == 1024:
                raise
        print(f"[gamedev3d] detail {size} does not fit in the memory of the graphics card, trying a smaller one")
        mm.unload_all_models()
        mm.soft_empty_cache()
    tick()
    mesh = clean_surface(outer, patient)
    return mesh, latent


class Model(IO.ComfyNode):
    @classmethod
    def define_schema(cls):
        return IO.Schema(
            node_id="GameDev3DModel", display_name="1. Shape", category=CATEGORY,
            description="Picture -> shape. TripoSG + Direct3D-V3: the better choice for characters, clean surface and fine detail. TRELLIS.2: good for objects, the most true to odd shapes.",
            inputs=[
                IO.Image.Input("image"),
                IO.Mask.Input("mask", tooltip="White = object (from Remove Background)."),
                IO.Combo.Input("model", options=MODELS, default=MODELS[0]),
                IO.Combo.Input("detail", options=["1024", "1536", "2048"], default="1536", tooltip="How fine the shape is. 1024: faster. 2048: only TRELLIS.2 goes this far, Direct3D-V3 stops at 1536."),
                IO.Int.Input("seed", default=1, min=0, max=0xffffffffffffffff, control_after_generate=True, tooltip="Another number = another version of the same picture."),
                IO.Int.Input("steps", default=24, min=8, max=50, advanced=True, tooltip="Only for TRELLIS.2: 12 fast, 24 good, 30 best. TripoSG always takes its own 50."),
                IO.Float.Input("relief", default=2., min=1., max=6., step=.25, advanced=True, tooltip="Only for Direct3D-V3: how deep the detail is carved. 2 = natural, 4 = strong (good for engravings, too much for a face)."),
                IO.Boolean.Input("best_slow", default=False, optional=True, tooltip="Only for TRELLIS.2, the other models always run at their best. " + SLOW),
            ],
            outputs=[Work.Output(display_name="model"), IO.Mesh.Output(display_name="mesh")],
        )

    @classmethod
    def execute(cls, image, mask, model, detail, seed, steps, relief=2., best_slow=False):
        mask = mask.float()
        work = {"image": image, "mask": mask, "guide": None, "latent": None}
        if model == "TRELLIS.2":
            bar = comfy.utils.ProgressBar(4)
            work["high"], work["latent"] = trellis_shape(image, mask, int(detail), seed, steps, lambda: bar.update(1), best_slow)
        else:
            mesh = nodes_shape.Shape.execute(image, mask, seed, 50).args[0]
            if model == MODELS[0]:
                mesh, work["guide"] = nodes_shape.Refine.execute(mesh, image, mask, str(min(int(detail), 1536)), seed, True, relief).args
            work["high"], work["detail"] = mesh, min(int(detail), 1536)
        return IO.NodeOutput(work, work["high"])


class Upsample(IO.ComfyNode):
    @classmethod
    def define_schema(cls):
        return IO.Schema(
            node_id="GameDev3DUpsample", display_name="Upsample Stage (sized for this card)", category=CATEGORY,
            description="The same as \"Trellis2 Upsample Stage\", but open, hollow or leafy things step down to a detail that fits on the graphics card, instead of an error after twenty minutes.",
            inputs=[
                IO.Conditioning.Input("positive"), IO.Conditioning.Input("negative"), IO.Latent.Input("shape_latent"), IO.Vae.Input("vae"),
                IO.Int.Input("target_resolution", default=1024, min=1024, max=2048, step=128),
                IO.Boolean.Input("best_slow", default=True, tooltip=SLOW),
            ],
            outputs=[IO.Conditioning.Output(display_name="positive"), IO.Conditioning.Output(display_name="negative"), IO.Latent.Output()],
        )

    @classmethod
    def execute(cls, positive, negative, shape_latent, vae, target_resolution, best_slow):
        return IO.NodeOutput(*next(filter(None, (upsample(positive, negative, shape_latent, vae, size, best_slow) for size in smaller(target_resolution)))))


class CleanSurface(IO.ComfyNode):
    @classmethod
    def define_schema(cls):
        return IO.Schema(
            node_id="GameDev3DCleanSurface", display_name="Clean Surface (openings stay open)", category=CATEGORY,
            description="Millions of loose triangles -> one clean skin. Small gaps are closed. An opening that one can look into (box, cup, hood) stays open, with what is inside.",
            inputs=[IO.Mesh.Input("mesh")], outputs=[IO.Mesh.Output()],
        )

    @classmethod
    def execute(cls, mesh):
        return IO.NodeOutput(clean_surface(mesh))


class LowPoly(IO.ComfyNode):
    @classmethod
    def define_schema(cls):
        return IO.Schema(
            node_id="GameDev3DLowPoly", display_name="2. Mesh", category=CATEGORY,
            description="Millions of triangles -> a mesh for a game, with UVs. The fine detail comes back later as a normal map.",
            inputs=[
                Work.Input("model"),
                IO.Combo.Input("kind", options=KINDS, default=KINDS[0], tooltip="quads: even, flowing squares for editing and animation. Needs QRemeshify (free, see README)."),
                IO.Int.Input("polygons", default=100000, min=500, max=20000000, step=500,
                             tooltip="Triangles: character 50,000-150,000, object 5,000-50,000, Unreal with Nanite 1,000,000.\nQuads: 5,000-50,000 (one quad is two triangles in the game).\nVertices: about half as many as triangles, about as many as quads."),
                IO.Float.Input("face_detail", default=4., min=1., max=8., step=.5, tooltip="How many times finer a human face is than the body. 1 = the same. Only for triangles."),
                IO.Boolean.Input("flat_surfaces", default=False, tooltip="Really flat sides with sharp edges: furniture, crates, houses. Off for characters."),
            ],
            outputs=[Work.Output(display_name="model"), IO.Mesh.Output(display_name="mesh")],
            hidden=[IO.Hidden.unique_id],
        )

    @classmethod
    def execute(cls, model, kind, polygons, face_detail, flat_surfaces):
        quads, mesh = kind != KINDS[0], model["high"]
        if not quads:
            mesh = nodes_shape.Reduce.execute(mesh, model["image"], model["mask"], polygons, 1. if flat_surfaces else face_detail).args[0]
        mesh, crease = call("MeshCleanup", mesh=mesh, flat_surfaces=flat_surfaces, quads=quads, quad_count=min(max(polygons, 500), 100000), flat_tolerance=.004)
        mesh = call("MeshSmoothNormals", mesh=mesh, crease_angle=180.)[0]
        mesh = call("MeshCleanupUnwrap", mesh=mesh, segmenter="pec", resolution=2048, padding=1, weld_distance=.0002, crease_angle=crease)[0]
        v, f = single(mesh)
        points = len(v.double().mul(1e5).round().unique(dim=0))
        text = (f"{len(f) // 2:,} quads" if quads else f"{len(f):,} triangles") + f"\n{points:,} vertices ({len(v):,} with the texture seams)"
        if cls.hidden.unique_id:
            from server import PromptServer
            PromptServer.instance.send_progress_text(text, cls.hidden.unique_id)
        return IO.NodeOutput({**model, "low": mesh, "quads": quads, "flat": flat_surfaces}, mesh)


class Texture(IO.ComfyNode):
    @classmethod
    def define_schema(cls):
        return IO.Schema(
            node_id="GameDev3DTexture", display_name="3. Texture", category=CATEGORY,
            description="Paints the model with TRELLIS.2: base colour, roughness, metallic, ambient occlusion, normal map. Then the picture's own fine detail goes on the side it shows.",
            inputs=[
                Work.Input("model"),
                IO.Combo.Input("size", options=SIZES, default="4096", tooltip="Width and height of every texture in pixels. off: the shape only, with UVs."),
                IO.Int.Input("seed", default=42, min=0, max=0xffffffffffffffff, control_after_generate=True),
                IO.Float.Input("picture_detail", default=1., min=0., max=1., step=.05, tooltip="How much fine detail (face, letters, buckles) comes straight from the picture. 0 = only what TRELLIS.2 paints."),
                IO.Int.Input("steps", default=24, min=8, max=50, advanced=True),
            ],
            outputs=[IO.File3DGLB.Output(display_name="model_3d"), IO.Mesh.Output(display_name="mesh")],
        )

    @classmethod
    def execute(cls, model, size, seed, picture_detail, steps):
        low, high = model["low"], model["high"]
        if size == "off":
            return cls.finish(model, low)
        bar, side = comfy.utils.ProgressBar(6), int(size)
        vae, latent = shape_vae(), model["latent"]
        if latent is None:                                              # a shape of another model: write it in the language of TRELLIS.2
            latent, high = nodes_shape.ToTrellis.execute(high, model["detail"]).args
            low = cls.like(low, model["high"], high)
        bar.update(1)
        positive, negative = eyes(model["image"], model["mask"])
        p, n, x = call("Trellis2TextureStage", positive=positive, negative=negative, shape_latent=latent)
        x = call("KSampler", model=trellis_model(), seed=seed, steps=steps, cfg=1., sampler_name="euler", scheduler="normal", positive=p, negative=n, latent_image=x, denoise=1.)[0]
        bar.update(1)
        outer, parts = call("VaeDecodeShapeTrellis", samples=latent, vae=vae)
        colours = call("VaeDecodeTextureTrellis", samples=x, vae=call("VAELoader", vae_name=file("vae", "trellis_2_texture_vae_bf16.safetensors"))[0], shape_subdivides=parts)[0]
        del x, parts
        mm.soft_empty_cache()
        bar.update(1)
        raw = sum(len(f) for f in outer.faces)                          # the raw surface of a hollow thing can be 30 million triangles: that would spill out of the graphics card and take ten times as long
        print(f"[gamedev3d] texture from {raw:,} triangles" + (", too many: from the cleaned surface" if raw > MOST_TRIANGLES else ""))
        colour, metal, rough = call("BakeTextureFromVoxel", mesh=low, voxel_colors=colours, texture_size=side, reference_mesh=high if model["flat"] or raw > MOST_TRIANGLES else outer)[:3]
        del outer
        bar.update(1)
        count = len(single(low)[1])
        normal = call("BakeNormalMapFromMesh", low_poly=low, high_poly=high, resolution=side, cage_distance=.005 if count >= 40000 and not model["flat"] else .02, ignore_backfaces=True)[0]
        normal = nodes_paint.CleanNormalMap.execute(normal, 60.).args[0]
        shade = call("BakeAmbientOcclusion", low_poly=low, high_poly=high, resolution=side, samples=64, max_distance=.71, strength=1., bias=.01)[0]
        mesh = call("ApplyTextureToMesh", mesh=low, base_color=colour, metallic=metal, roughness=rough, occlusion=shade, normal_map=normal)[0]
        bar.update(1)
        if picture_detail > 0:
            mesh = nodes_paint.Paint.execute(mesh, model["image"], model["mask"], picture_detail, .035, model["guide"]).args[0]
        bar.update_absolute(6, 6)
        return cls.finish(model, mesh)

    @staticmethod
    def like(low, old, new):
        """ToTrellis moves and scales the fine mesh; the light one has to follow."""
        a, b = single(old)[0].double(), single(new)[0].double()
        scale = ((b.amax(0) - b.amin(0)).max() / (a.amax(0) - a.amin(0)).max())
        out = copy.copy(low)
        out.vertices = ((low.vertices.double().cpu() - (a.amin(0) + a.amax(0)).cpu() / 2) * scale.cpu() + (b.amin(0) + b.amax(0)).cpu() / 2).to(low.vertices)
        return out

    @staticmethod
    def finish(model, mesh):
        if model["quads"]:
            call("MeshCleanupSaveQuads", mesh=mesh, enabled=True, filename_prefix="3d/quads")
        return IO.NodeOutput(call("MeshToFile3D", mesh=mesh)[0], mesh)


NODES = [Model, Upsample, CleanSurface, LowPoly, Texture]
