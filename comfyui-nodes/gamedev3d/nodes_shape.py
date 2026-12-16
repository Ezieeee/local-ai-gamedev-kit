"""Picture -> clean shape (TripoSG) -> fine detail (Direct3D-V3) -> the form that TRELLIS.2 can paint. Meshes have y up and look towards +z."""
import numpy as np
import torch
import torch.nn.functional as F

import comfy.model_management as mm
import comfy.samplers
import comfy.sd
import comfy.clip_vision
import comfy.utils
import folder_paths
from comfy_api.latest import IO, Types

from . import run
from .mesh_tools import drop_dust, fill_holes

CATEGORY = "3d/gamedev"
DETAIL = ["off", "1024", "1536"]


def cut_out(image, mask):
    """First picture and its mask -> RGBA PNG for the workers."""
    from PIL import Image
    image = image[0, ..., :3].cpu()
    mask = mask[:1].cpu()
    if mask.shape[1:] != image.shape[:2]:
        mask = F.interpolate(mask[None], size=image.shape[:2], mode="bilinear")[0]
    if float((mask > .05).float().mean()) < .001:
        raise ValueError("Nothing is left of the picture after the background was removed. Use a picture with one clear object.")
    p = run.temp("picture.png")
    Image.fromarray((torch.cat([image, mask[0, ..., None]], 2).clamp(0, 1) * 255).round().byte().numpy()).save(p)
    return p


def to_mesh(v, f):
    return Types.MESH(vertices=torch.as_tensor(v).float()[None], faces=torch.as_tensor(f).int()[None])


def single(mesh):
    n = None if mesh.vertex_counts is None else int(mesh.vertex_counts[0])
    m = None if mesh.face_counts is None else int(mesh.face_counts[0])
    return mesh.vertices[0, :n], mesh.faces[0, :m].long()


class Shape(IO.ComfyNode):
    @classmethod
    def define_schema(cls):
        return IO.Schema(
            node_id="GameDev3DShape", display_name="Shape from Picture (TripoSG)", category=CATEGORY,
            description="Makes a clean, closed, smooth shape with reliable proportions. Give it to \"Fine Detail\" for the folds, straps and the face.",
            inputs=[
                IO.Image.Input("image"),
                IO.Mask.Input("mask", tooltip="White = object (from Remove Background)."),
                IO.Int.Input("seed", default=1, min=0, max=0xffffffffffffffff, control_after_generate=True),
                IO.Int.Input("steps", default=50, min=8, max=100, tooltip="More steps = cleaner shape. 50 is the model's own best setting."),
            ],
            outputs=[IO.Mesh.Output(display_name="mesh")],
        )

    @classmethod
    def execute(cls, image, mask, seed, steps):
        out = run.temp("shape.npz")
        run.need("triposg", "transformer", model="TripoSG")
        run.worker("shape_triposg.py", cut_out(image, mask), out, model="TripoSG", options={"seed": seed % 2 ** 31, "steps": steps})
        d = np.load(out)
        return IO.NodeOutput(to_mesh(d["v"], d["f"]))


def allow_direct3d_1_1():
    """ComfyUI 0.48 knows only the first release of Direct3D-V3; 0.49 and later need nothing. The 1.1 networks are deeper (22 blocks), so their cross links sit one block later."""
    import inspect
    import textwrap
    import comfy.ldm.direct3d_v3.model as m
    import comfy.model_detection as detection
    import comfy.supported_models
    if hasattr(comfy.supported_models, "Direct3DV3_1_1") or getattr(m, "_gamedev3d", False):
        return
    source = textwrap.dedent(inspect.getsource(m.Direct3DV3.forward_orig))
    for old, new in (("skips = h.new_empty((num_skips, *h.shape))", "skips = h.new_empty((len(self.blocks) - 1 - num_skips, *h.shape))"),
                     ("skips[len(self.blocks) - 1 - i]", "skips[i - num_skips - 1]"),
                     ("if i < num_skips:", "if num_skips - len(skips) <= i < num_skips:"),
                     ("skips[i].copy_(h)", "skips[num_skips - 1 - i].copy_(h)")):
        if source.count(old) != 1:
            raise ValueError("This ComfyUI cannot run Direct3D-V3 1.1. Update ComfyUI to 0.49 or newer (update\\update_comfyui_stable.bat).")
        source = source.replace(old, new)
    found = {}
    exec(source, m.__dict__, found)
    original = detection.detect_unet_config

    def detect(state_dict, key_prefix, *args, **kwargs):
        c = original(state_dict, key_prefix, *args, **kwargs)
        if isinstance(c, dict) and c.get("image_model") == "direct3d_v3":
            c["depth"] = detection.count_blocks(list(state_dict.keys()), key_prefix + "blocks.{}.")
            c["decoder_channels"] = state_dict[key_prefix + "decoder.input_proj.weight"].shape[0]
        return c

    m.Direct3DV3.forward_orig, detection.detect_unet_config, m._gamedev3d = found["forward_orig"], detect, True


class Refine(IO.ComfyNode):
    @classmethod
    def define_schema(cls):
        return IO.Schema(
            node_id="GameDev3DRefine", display_name="Fine Detail (Direct3D-V3)", category=CATEGORY,
            description="Carves the small details of the picture (folds, straps, engravings) into a finished shape with Direct3D-V3 1.1. The proportions stay.\n"
                        "The picture is turned into a normal map first, because the model sees grooves much better in it.",
            inputs=[
                IO.Mesh.Input("mesh"),
                IO.Image.Input("image"),
                IO.Mask.Input("mask"),
                IO.Combo.Input("detail", options=DETAIL, default="1536", tooltip="Cells per side. 1536: about 2 minutes, the finest. 1024: about 1 minute. off: the smooth shape as it is."),
                IO.Int.Input("seed", default=1, min=0, max=0xffffffffffffffff, control_after_generate=True),
                IO.Boolean.Input("normal_map", default=True, tooltip="Off: the colour picture itself is the guide."),
                IO.Float.Input("guidance", default=2., min=1., max=8., step=.25, advanced=True, tooltip="How deep the detail is carved. 2 = natural, 4 = strong (lips and noses get too large)."),
                IO.Float.Input("face_strength", default=1., min=0., max=1., step=.05, advanced=True, tooltip="A human face is looked at once more on its own. 0 = off."),
            ],
            outputs=[IO.Mesh.Output(display_name="mesh"), IO.Image.Output(display_name="guide")],
        )

    @classmethod
    def execute(cls, mesh, image, mask, detail, seed, normal_map, guidance=2., face_strength=1.):
        if detail == "off":
            return IO.NodeOutput(mesh, image)
        from PIL import Image
        import nodes
        from comfy_extras.nodes_custom_sampler import CFGOverride
        from comfy_extras.nodes_direct3d_v3 import Direct3DV3Conditioning, Direct3DV3Decode, Direct3DV3UpsampleStage

        stages = [r for r in (512, 1024, 1536) if r <= int(detail)]
        files = {}
        for r in stages:
            names = [f"direct3d_v3_1.1_{r}_{kind}.safetensors" for kind in ("bf16", "int8_convrot")]
            found = [p for p in (folder_paths.get_full_path("diffusion_models", n) for n in names) if p]
            if not found:
                raise ValueError(f"Direct3D-V3 is not downloaded yet (missing: {names[0]}). Run download-3d-models.cmd and choose it there.")
            files[r] = found[0]
        eyes = folder_paths.get_full_path("clip_vision", "dino_v3_vit_h_bf16.safetensors")
        if not eyes:
            raise ValueError("Direct3D-V3 is not downloaded yet (missing: dino_v3_vit_h_bf16.safetensors). Run download-3d-models.cmd and choose it there.")
        picture = cut_out(image, mask)
        if normal_map:
            run.need("stable-normal", "unet", model="StableNormal")
            guide = run.temp("normal.png")
            run.worker("normal_map.py", picture, guide, model="StableNormal", options={"side": 1536, "margin": .05, "zoom": 2, "face": find_face(image, mask.float()) if face_strength > 0 else None, "face_strength": face_strength})
            x = torch.from_numpy(np.asarray(Image.open(guide)).copy()).float() / 255
            x[..., 0] = 1 - x[..., 0]                                   # Direct3D-V3 learned normal maps with red to the right
        else:
            x = torch.from_numpy(np.asarray(Image.open(picture)).copy()).float() / 255
        image, mask = x[None, ..., :3], x[None, ..., 3]
        allow_direct3d_1_1()
        v, f = single(mesh)
        encoder = comfy.clip_vision.load(eyes)
        positive, negative, latent = Direct3DV3Conditioning.execute(encoder, "512", to_mesh(v, f), image, mask).args
        del encoder
        for r in stages:
            if r > 512:
                positive, negative, latent = Direct3DV3UpsampleStage.execute(positive, latent, str(r)).args
            model = CFGOverride.execute(comfy.sd.load_diffusion_model(files[r], {"dtype": torch.bfloat16}), guidance, .1, .9).args[0]
            latent = nodes.common_ksampler(model, seed, 15, 1., "lcm", "simple", positive, negative, latent)[0]
            del model
            mm.soft_empty_cache()
        v, f = single(Direct3DV3Decode.execute(latent).args[0])
        v, f = fill_holes(*drop_dust(v.cpu().numpy(), f.cpu().numpy()))
        return IO.NodeOutput(to_mesh(v, f), image * mask[..., None] + 1 - mask[..., None])


class ToTrellis(IO.ComfyNode):
    @classmethod
    def define_schema(cls):
        return IO.Schema(
            node_id="GameDev3DToTrellis", display_name="Mesh to TRELLIS.2 Shape", category=CATEGORY,
            description="Writes any mesh in the language of TRELLIS.2, so that its texture model can paint it. Works with the shapes of other models and with your own models too.",
            inputs=[
                IO.Mesh.Input("mesh"),
                IO.Int.Input("resolution", default=1024, min=512, max=1536, step=128, tooltip="How finely the shape is described for the painter. Same scale as \"Shape detail\"."),
            ],
            outputs=[IO.Latent.Output(display_name="shape_latent"), IO.Mesh.Output(display_name="mesh", tooltip="The same mesh, in the size and place of the latent.")],
        )

    @classmethod
    def execute(cls, mesh, resolution):
        from .trellis_encode import encode
        v, f = single(mesh)
        latent, _ = encode(v, f, run.need("trellis2", "ckpts", "shape_enc_next_dc_f16c32_fp16.safetensors", model="The TRELLIS.2 shape encoder"), resolution)
        low, high = v.double().amin(0), v.double().amax(0)
        return IO.NodeOutput(latent, to_mesh(((v.double() - (low + high) / 2) * (.99999 / (high - low).max())).float(), f))


def find_face(image, mask):
    """Middle and size of the face, measured in the box of the object: x right, y down, 0..1 of the height. None when there is no human face."""
    from comfy_extras.nodes_mediapipe import LoadMediaPipeFaceLandmarker, MediaPipeFaceLandmarker
    if not folder_paths.get_full_path("detection", "mediapipe_face_fp32.safetensors"):
        print("[gamedev3d] the face finder is not downloaded (mediapipe_face_fp32.safetensors), so the face gets no extra triangles")
        return None
    on = (mask[0] > .5).nonzero()
    if not len(on):
        return None
    a, b = on.amin(0), on.amax(0) + 1
    H = float(b[0] - a[0])
    finder = LoadMediaPipeFaceLandmarker.execute("mediapipe_face_fp32.safetensors").args[0]
    x = image[:1, ..., :3] * mask[:1, ..., None] + .5 * (1 - mask[:1, ..., None])
    # the whole object first, then its upper parts enlarged: a face in a full-length picture is small
    for part in (1., .5, .3):
        side = int(max(H * part, 64))
        middle = int(a[1] + b[1]) // 2
        for left in ((middle - side // 2,) if part == 1 else (middle - side // 2, int(a[1]), int(b[1]) - side)):
            top, pad = int(a[0]), side // 6
            y0, y1, x0, x1 = max(0, top - pad), min(x.shape[1], top + side), max(0, left - pad), min(x.shape[2], left + side + pad)
            piece = x[:, y0:y1, x0:x1]
            k = 768 / max(piece.shape[1:3])
            piece = F.interpolate(piece.permute(0, 3, 1, 2), scale_factor=k, mode="bicubic", antialias=True).permute(0, 2, 3, 1).clamp(0, 1)
            boxes = MediaPipeFaceLandmarker.execute(finder, piece, "both", 1, .5, "empty").args[1][0]
            if boxes:
                q = boxes[0]
                cx, cy, size = (q["x"] + q["width"] / 2) / k + x0, (q["y"] + q["height"] / 2) / k + y0, max(q["width"], q["height"]) / k
                return (cx - (float(a[1]) + float(b[1])) / 2) / H, (cy - float(a[0])) / H, size / H
    return None


class Reduce(IO.ComfyNode):
    @classmethod
    def define_schema(cls):
        return IO.Schema(
            node_id="GameDev3DReduce", display_name="Fewer Triangles, Enough for the Face", category=CATEGORY,
            description="Makes the model light enough for a game. Finds the face on the picture and leaves a much denser net there, so that eyes and mouth keep their form.\n"
                        "Without a human face on the picture it is the same as Decimate Mesh.",
            inputs=[
                IO.Mesh.Input("mesh", tooltip="Looks towards +z, the way all shape nodes here give it."),
                IO.Image.Input("image"),
                IO.Mask.Input("mask"),
                IO.Int.Input("triangles", default=120000, min=1000, max=20000000, step=1000),
                IO.Float.Input("face_detail", default=4., min=1., max=8., step=.5, tooltip="How many times finer the face is than the body. 1 = the same everywhere."),
            ],
            outputs=[IO.Mesh.Output(display_name="mesh")],
        )

    @classmethod
    def execute(cls, mesh, image, mask, triangles, face_detail):
        from comfy_extras.mesh3d.postprocess.qem_decimate import qem_simplify
        v, f = single(mesh)
        dev = mm.get_torch_device()
        v, f = v.to(dev).float(), f.to(dev)
        if len(f) <= triangles:
            return IO.NodeOutput(mesh)
        face = find_face(image, mask.float()) if face_detail > 1 else None
        big = v
        if face is not None:
            low, high = v.amin(0), v.amax(0)
            H = float(high[1] - low[1])
            x, y, r = float(low[0] + high[0]) / 2 + face[0] * H, float(high[1]) - face[1] * H, face[2] * H * .62
            near = ((v[:, :2] - v.new_tensor([x, y])).norm(dim=1) < r * .5)
            if bool(near.any()):
                z = float(v[near, 2].amax()) - r * .7
                # the face is blown up like a balloon, everything else only moves away: the reduction then sees its small forms as large ones
                d = v - v.new_tensor([x, y, z])
                far = d.norm(dim=1, keepdim=True).clamp(min=1e-9)
                big = v + d * (face_detail - 1) * (far.clamp(max=r) / far)
                print(f"[gamedev3d] face found, its net is {face_detail:g} times finer")
        out, faces, old = qem_simplify(big, f, int(triangles), colors=v)
        return IO.NodeOutput(to_mesh(old.cpu(), faces.cpu()))


NODES = [Shape, Refine, ToTrellis, Reduce]
