"""Texture sets for Unreal Engine and Blender: from a description, a picture or a 3D model (GLB).

    texture-maker.py                         asks what to make, draws it with Qwen-Image (menu: T)
    texture-maker.py picture.png model.glb   makes the maps from files (or drop them on texture-maker.cmd)

Every set is a folder of PNG files, textures\\<Name>\\ next to this file:
    Unreal\\   T_<Name>_BC    base color                 Blender\\  <Name>_BaseColor
              T_<Name>_N     normal, DirectX                      <Name>_Normal (OpenGL)
              T_<Name>_ORM   R = ambient occlusion,               <Name>_AO
                             G = roughness,                       <Name>_Roughness
                             B = metallic                         <Name>_Metallic
              T_<Name>_H     height, 16-bit                       <Name>_Displacement
              T_<Name>_A     opacity (cut-outs only)              <Name>_Alpha
              T_<Name>_E     emissive (if it glows)               <Name>_Emission
    preview.jpg: how the material looks in light, and the maps

From a GLB the maps are the ones baked from the real 3D shape (there is no height map: the shape is in the
model). From a picture only the color and the opacity are real: height, normal, occlusion and roughness are
estimated from its light and dark parts, and metallic is what you chose.
Needs: py -3 -m pip install numpy pillow
"""
import argparse
import base64
import io
import json
import os
import re
import struct
import shutil
import sys
import unicodedata
import urllib.request

import numpy as np
from PIL import Image, ImageChops, ImageDraw

from language import t

API = "http://127.0.0.1:8000/v1"
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "textures")
PROMPTS = {
    "surface": "{}, seamless tileable texture, flat even lighting, straight top-down view, fills the whole frame, "
               "no shadows, no objects, game texture",
    "cutout": "{}, isolated on a fully transparent background, alpha channel, flat even lighting, whole object "
              "visible, game texture",
}
PROMPTS["metal"] = PROMPTS["surface"].replace("{},", "{}, bare light grey metal,")
PROMPTS["worn"] = PROMPTS["surface"].replace("{},", "{}, worn metal surface,")
ROUGHNESS = {"surface": 0.75, "cutout": 0.65, "metal": 0.35, "worn": 0.35}
SIZES = {"1": 512, "2": 1024, "3": 2048, "4": 4096}
DEPTH = 0.015  # how deep the relief is, as a share of the texture's width
Image.MAX_IMAGE_PIXELS = None  # 8192 x 8192 maps are normal here


# ---------------------------------------------------------------- the local image model
def image_model_ready():
    try:
        with urllib.request.urlopen(API + "/models", timeout=5) as r:
            return any("image_generation" in (m.get("capabilities") or []) for m in json.load(r)["data"])
    except (OSError, ValueError, KeyError):
        return False


def draw(prompt, side, seed):
    body = {"model": "colibri", "prompt": prompt, "size": f"{side}x{side}"}
    if seed is not None:
        body["seed"] = seed
    request = urllib.request.Request(API + "/images/generations", json.dumps(body).encode(),
                                     {"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=1200) as r:
        answer = json.load(r)
    print(t("  drawn, seed {seed}", seed=answer["colibri"]["seed"]))
    return Image.open(io.BytesIO(base64.b64decode(answer["data"][0]["b64_json"])))


# ---------------------------------------------------------------- pixels
def blur(a, sigma):
    """Gaussian blur that wraps around the edges, as a tiling texture does."""
    fy, fx = np.fft.fftfreq(a.shape[0])[:, None], np.fft.rfftfreq(a.shape[1])[None]
    kernel = np.exp(-2 * (np.pi * sigma) ** 2 * (fy ** 2 + fx ** 2)).astype(np.float32)
    return np.fft.irfft2(np.fft.rfft2(a) * kernel, a.shape).astype(np.float32)


def luminance(rgb):
    return rgb @ np.array([0.2126, 0.7152, 0.0722], np.float32)


def stretch(a):
    """To 0..1, but an almost even surface stays almost flat."""
    low, high = np.percentile(a[::4, ::4], (1, 99))
    return np.clip((a - (low + high) / 2) / max(high - low, 0.2) + 0.5, 0, 1)


def smoothstep(a, low, high):
    t = np.clip((a - low) / (high - low), 0, 1)
    return t * t * (3 - 2 * t)


def cut_costs(a, over, start=None):
    """For the last `over` columns laid on the first ones: where the two differ, and the cheapest way down to
    every pixel. The way has to end where it starts, so the top and the bottom stay seamless."""
    differ = ((a[:, a.shape[1] - over:] - a[:, :over]) ** 2).sum(2)
    if start is None:
        start = int(blur(differ, 2)[0, over // 4:-(over // 4)].argmin()) + over // 4
    total = np.full_like(differ, np.inf)
    total[0, start] = differ[0, start]
    for y in range(1, len(differ)):
        up = np.pad(total[y - 1], 1, constant_values=np.inf)
        total[y] = differ[y] + np.minimum(np.minimum(up[:-2], up[1:-1]), up[2:])
    return total, start


def seamless(a):
    """Makes the left and right edges meet: the right edge is laid over the left one and cut along the line
    where the two differ least. The width of the overlap is the one that fits the pattern best, so rows of
    stones or planks go on instead of being cut in half. Only the details are cut: the broad light and dark
    areas fade over, else the cut would show as a crack on an even surface."""
    width = a.shape[1]
    n = 4
    small = a[:len(a) // n * n, :width // n * n]
    small = small.reshape(len(small) // n, n, -1, n, 3).mean((1, 3))
    best = None
    for over in range(small.shape[1] // 16, small.shape[1] * 2 // 5):
        total, start = cut_costs(small, over)
        if best is None or total[-1, start] < best[0]:
            best = total[-1, start], over * n
    over = best[1]
    total, start = cut_costs(a, over)
    cut = np.empty(len(total), int)
    cut[-1] = start
    for y in range(len(total) - 2, -1, -1):
        low = max(cut[y + 1] - 1, 0)
        cut[y] = low + int(total[y, low:cut[y + 1] + 2].argmin())
    mask = np.clip((np.arange(over)[None] - cut[:, None]) / 6 + 0.5, 0, 1)[..., None]
    pad = over // 2
    broad = np.stack([blur(np.pad(a[..., c], ((0, 0), (pad, pad)), mode="reflect"), over / 6)[:, pad:pad + width]
                      for c in range(3)], 2)
    fade = smoothstep(np.arange(over), 0, over - 1)[None, :, None]
    out = a[:, :width - over].copy()
    out[:, :over] = a[:, width - over:] * (1 - mask) + out[:, :over] * mask \
        + (broad[:, :over] - broad[:, width - over:]) * (fade - mask)
    return out.clip(0, 1)


def resize(a, size):
    """Resized with the edges wrapped, so a tiling picture still tiles."""
    pad = 16
    channels = [np.pad(a[..., c], pad, mode="wrap") for c in range(a.shape[2])]
    box = (pad, pad, pad + a.shape[1], pad + a.shape[0])
    return np.stack([np.asarray(Image.fromarray(c.astype(np.float32)).resize((size, size), Image.LANCZOS, box))
                     for c in channels], 2).clip(0, 1)


def bleed(rgb, alpha):
    """The object's colors carried out under the transparent part, so no halo shows at its edge."""
    mean = (rgb * alpha[..., None]).sum((0, 1)) / max(alpha.sum(), 1e-3)
    out, known = rgb * alpha[..., None], alpha.copy()
    for sigma in (2, 8, 32, 128):
        spread = np.stack([blur(rgb[..., c] * alpha, sigma) for c in range(3)], 2)
        weight = blur(alpha, sigma).clip(1e-6)
        take = (1 - known) * smoothstep(weight, 0.0005, 0.02)
        out += spread / weight[..., None] * take[..., None]
        known += take
    return (out + mean * (1 - known)[..., None]).clip(0, 1)


def glow(rgb):
    """The bright, strongly colored parts, the rest black."""
    high, low = rgb.max(2), rgb.min(2)
    return rgb * smoothstep((high - low) * high, 0.30, 0.55)[..., None]


# ---------------------------------------------------------------- the maps
def maps_from_picture(picture, kind, size, tile, with_glow, strength=1.0, invert=False):
    rgba = np.asarray(picture.convert("RGBA"), np.float32) / 255
    transparent = (rgba[..., 3] < 0.1).mean() > 0.02
    if kind is None:
        kind = "cutout" if transparent else "surface"
    if kind == "cutout":
        if not transparent:
            print(t("  NOTE: this picture has no transparent part, so its opacity map is all white."))
        side = max(rgba.shape[:2])  # a square canvas, the object in the middle
        canvas = np.zeros((side, side, 4), np.float32)
        y, x = (side - rgba.shape[0]) // 2, (side - rgba.shape[1]) // 2
        canvas[y:y + rgba.shape[0], x:x + rgba.shape[1]] = rgba
        rgba = resize(canvas, size)
        alpha = ((rgba[..., 3] - 0.1) / 0.8).clip(0, 1)  # the "empty" part is never quite empty
        rgb = bleed(rgba[..., :3], alpha)
    else:
        side = min(rgba.shape[:2])
        rgb = rgba[:side, :side, :3]
        if tile:
            rgb = seamless(seamless(rgb).transpose(1, 0, 2)).transpose(1, 0, 2)
        rgb, alpha = resize(rgb, size), None
        light = blur(luminance(rgb), size / 6)  # uneven lighting would show as a repeating patch
        rgb = (rgb * ((light.mean() / light.clip(0.02)) ** 0.7)[..., None]).clip(0, 1)

    metal = np.full((size, size), 1.0 if kind in ("metal", "worn") else 0.0, np.float32)
    if kind == "worn":  # rust and paint have a color, bare metal is grey
        metal = 1 - smoothstep(blur((rgb.max(2) - rgb.min(2)) / rgb.max(2).clip(0.05), size / 1024), 0.12, 0.3)
    if metal.any():  # a dark color on a metal is not dark metal but black: lift it to where real metals are
        mean = float((luminance(rgb) * metal).sum() / metal.sum())
        bright = rgb ** min(1.0, np.log(0.65) / np.log(np.clip(mean, 0.02, 0.98)))
        rgb = rgb + (bright - rgb) * metal[..., None]
    rgb = rgb.clip(0.12, 0.94)  # nothing real is pure black or pure white

    light = luminance(rgb)
    shape = blur(light, size / 350)  # the forms count more than the grain, else the normal map is only noise
    height = stretch(shape - blur(light, size / 6) + 0.3 * (blur(light, size / 2048) - shape))
    rough = ROUGHNESS[kind] + 0.3 * (0.5 - height)
    if kind == "worn":
        rough += 0.5 * (1 - metal)
    if invert:
        height = 1 - height
    depth = DEPTH * size * strength
    dx = (np.roll(height, -1, 1) - np.roll(height, 1, 1)) / 2 * depth
    dy = (np.roll(height, -1, 0) - np.roll(height, 1, 0)) / 2 * depth
    normal = np.stack([-dx, -dy, np.ones_like(dx)], 2)  # DirectX: green points down the picture
    normal /= np.linalg.norm(normal, axis=2, keepdims=True)
    cavity = sum((blur(height, size / d) - height).clip(0) for d in (256, 64, 24)) / 3
    ao = (1 - 1.6 * strength * cavity).clip(0.2, 1)
    maps = {"BC": rgb, "N": normal / 2 + 0.5, "ORM": np.stack([ao, rough.clip(0.05, 1), metal], 2),
            "H": blur(smoothstep(height, 0, 0.8), size / 400).clip(0, 1)}  # smoother: it really moves the surface
    if alpha is not None:
        maps["A"] = alpha
    if with_glow:
        maps["E"] = glow(rgb)
    return maps


def maps_from_glb(path, with_glow):
    """The baked maps of the model's first textured material, as they are in the file."""
    with open(path, "rb") as f:
        data = f.read()
    if data[:4] != b"glTF":
        raise ValueError("not a GLB file")
    length = struct.unpack_from("<I", data, 12)[0]
    gltf, start = json.loads(data[20:20 + length]), 28 + length

    def image(info):
        source = gltf["images"][gltf["textures"][info["index"]]["source"]]
        view = gltf["bufferViews"][source["bufferView"]]
        offset = start + view.get("byteOffset", 0)
        return Image.open(io.BytesIO(data[offset:offset + view["byteLength"]]))

    material = next((m for m in gltf.get("materials", [])
                     if "baseColorTexture" in m.get("pbrMetallicRoughness", {})), None)
    if material is None:
        raise ValueError("this model has no textures (it was made with TEXTURE? = false)")
    pbr = material["pbrMetallicRoughness"]
    color = image(pbr["baseColorTexture"])
    maps = {"BC": color.convert("RGB")}
    if material.get("alphaMode", "OPAQUE") != "OPAQUE" and color.mode == "RGBA":
        maps["A"] = color.getchannel("A")
    if "normalTexture" in material:
        r, g, b = image(material["normalTexture"]).convert("RGB").split()
        maps["N"] = Image.merge("RGB", (r, ImageChops.invert(g), b))  # glTF is OpenGL, Unreal DirectX
    if "metallicRoughnessTexture" in pbr:
        orm = image(pbr["metallicRoughnessTexture"]).convert("RGB")
        occlusion = material.get("occlusionTexture")
        if occlusion is None:
            orm = Image.merge("RGB", (Image.new("L", orm.size, 255), *orm.split()[1:]))
        elif occlusion["index"] != pbr["metallicRoughnessTexture"]["index"]:
            orm = Image.merge("RGB", (image(occlusion).convert("RGB").resize(orm.size).getchannel("R"), *orm.split()[1:]))
        maps["ORM"] = orm
    if "emissiveTexture" in material:
        maps["E"] = image(material["emissiveTexture"]).convert("RGB")
    elif with_glow:
        maps["E"] = glow(np.asarray(maps["BC"], np.float32) / 255)
    return maps


# ---------------------------------------------------------------- the preview: how the material looks in light
def unit(v):
    return v / np.linalg.norm(v, axis=-1, keepdims=True).clip(1e-6)


def shade(maps, u, v, across, down, out):
    """Color of every pixel: one sun and a sky, the usual game shading (GGX). u, v: where the pixel is on the
    texture; across, down, out: the directions of the surface there (x right, y up, z to the viewer)."""
    side = maps["BC"].shape[0]
    at = (v * side).astype(int) % side, (u * side).astype(int) % side
    color, (ao, rough, metal) = maps["BC"][at] ** 2.2, np.moveaxis(maps["ORM"][at], -1, 0)[..., None]
    bump = maps["N"][at] * 2 - 1
    n = unit(across * bump[..., :1] + down * bump[..., 1:2] + out * bump[..., 2:])
    eye, sun = np.array([0, 0, 1.0]), unit(np.array([-0.55, 0.6, 0.6]))
    half = unit(eye + sun)
    nv, nl, nh = n[..., 2:].clip(0.05, 1), (n @ sun)[..., None].clip(0, 1), (n @ half)[..., None].clip(0, 1)
    base = 0.04 * (1 - metal) + color * metal
    a2 = rough.clip(0.08, 1) ** 4
    k = (rough + 1) ** 2 / 8
    sharp = a2 / (np.pi * (nh ** 2 * (a2 - 1) + 1) ** 2) / (4 * (nv * (1 - k) + k) * (nl * (1 - k) + k))
    fresnel = base + (1 - base) * (1 - eye @ half) ** 5
    light = (color * (1 - metal) / np.pi + sharp * fresnel) * nl * np.array([1.0, 0.95, 0.87]) * 4

    def sky(up, spread):  # bright above, dark below, a soft horizon
        return np.array([0.10, 0.09, 0.08]) + smoothstep(up, -spread, spread) * np.array([0.60, 0.70, 0.85])
    mirror = 2 * nv * n[..., 1:2]  # how much the reflection looks up
    grazing = base + (np.maximum(1 - rough, base) - base) * (1 - nv) ** 5
    light += (color * (1 - metal) * sky(n[..., 1:2], 1.0) + grazing * sky(mirror, 0.15 + rough)) * ao
    light *= 0.7
    return (light * (2.51 * light + 0.03) / (light * (2.43 * light + 0.59) + 0.14)).clip(0, 1) ** (1 / 2.2)


def lit_views(images, size=485):
    """The material on a ball and on a wall (2 x 2 tiles); a cut-out on a card."""
    maps = {key: np.asarray(images[key].convert("RGB").resize((1024, 1024), Image.LANCZOS), np.float32) / 255
            for key in ("BC", "N", "ORM")}
    n = size * 2  # drawn twice as big, then made smaller: smooth edges
    x, y = np.meshgrid((np.arange(n) + 0.5) / n, (np.arange(n) + 0.5) / n)
    right, down, out = np.eye(3)[0], -np.eye(3)[1], np.eye(3)[2]
    back = np.full((n, n, 3), 0.16)
    if "A" in images:
        alpha = np.asarray(images["A"].resize((n, n), Image.LANCZOS), np.float32)[..., None] / 255
        views = [shade(maps, x, y, right, down, out) * alpha + back * (1 - alpha)]
    else:
        px, py = (x * 2 - 1) * 1.06, (1 - y * 2) * 1.06
        inside = px ** 2 + py ** 2 < 1
        pz = np.sqrt((1 - px ** 2 - py ** 2).clip(1e-4))
        around, height = np.arctan2(px, pz), np.arcsin(py.clip(-1, 1))
        zero = np.zeros_like(px)
        ball = shade(maps, around / np.pi * 2, 0.5 - height / np.pi * 2,
                     np.stack([np.cos(around), zero, -np.sin(around)], -1),
                     np.stack([np.sin(height) * np.sin(around), -np.cos(height), np.sin(height) * np.cos(around)], -1),
                     np.stack([px, py, pz], -1))
        views = [np.where(inside[..., None], ball, back), shade(maps, x * 2, y * 2, right, down, out)]
    return [Image.fromarray((v * 255).astype(np.uint8)).resize((size, size), Image.LANCZOS) for v in views]


# ---------------------------------------------------------------- files
def as_image(value, deep=False):
    if isinstance(value, Image.Image):
        return value
    if deep:  # 8 bits would show as steps when the surface is really displaced
        return Image.fromarray((value * 65535 + 0.5).astype(np.uint16))
    return Image.fromarray((value * 255 + 0.5).astype(np.uint8))


def save(name, maps, lit=True):
    """lit: show the material in light on the preview. Not for a GLB: its maps only make sense on its shape."""
    images = {key: as_image(value, key == "H") for key, value in maps.items()}
    files = {f"Unreal/T_{name}_{key}": image for key, image in images.items()}
    blender = {"BC": "BaseColor", "H": "Displacement", "A": "Alpha", "E": "Emission"}
    if "N" in images:
        red, green, blue = images["N"].split()
        files[f"Blender/{name}_Normal"] = Image.merge("RGB", (red, ImageChops.invert(green), blue))
    if "ORM" in images:
        for label, channel in zip(("AO", "Roughness", "Metallic"), images["ORM"].split()):
            files[f"Blender/{name}_{label}"] = channel

    folder = os.path.join(OUT, name)
    for sub in ("Unreal", "Blender"):  # an earlier version of the same set may have had more maps
        os.makedirs(os.path.join(folder, sub), exist_ok=True)
        for old in os.listdir(os.path.join(folder, sub)):
            if re.fullmatch(rf"(T_)?{re.escape(name)}_[A-Za-z]+\.png", old):
                os.remove(os.path.join(folder, sub, old))
    for path, image in files.items():
        image.save(os.path.join(folder, path + ".png"), compress_level=4)
    for key, label in blender.items():  # these are the same picture in both
        if key in images:
            shutil.copyfile(os.path.join(folder, "Unreal", f"T_{name}_{key}.png"),
                            os.path.join(folder, "Blender", f"{name}_{label}.png"))

    tiles = []
    for key, value in maps.items():
        tile = as_image(value).convert("RGB").resize((320, 320), Image.LANCZOS)
        ImageDraw.Draw(tile).text((8, 6), key, fill="white", stroke_width=2, stroke_fill="black", font_size=24)
        tiles.append(tile)
    views = lit_views(images) if lit and {"BC", "N", "ORM"} <= images.keys() else []
    top = 495 if views else 0
    sheet = Image.new("RGB", (max(330 * len(tiles), 495 * len(views)) - 10, top + 320), (41, 41, 41))
    for i, view in enumerate(views):
        sheet.paste(view, (495 * i, 0))
    for i, tile in enumerate(tiles):
        sheet.paste(tile, (330 * i, top))
    sheet.save(os.path.join(folder, "preview.jpg"), quality=92)
    print(t("  READY: {folder}  ({maps}; {width} px)", folder=folder, maps=", ".join(maps), width=images["BC"].width))
    return folder


def clean_name(text):
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    words = re.findall(r"[A-Za-z0-9]+", plain)
    return "".join(w[0].upper() + w[1:] for w in words[:4]) or "Texture"


def ask_size(first):
    """first: what plain Enter means."""
    print(t("Size:  1 = 512    2 = 1024 (1K)    3 = 2048 (2K)    4 = 4096 (4K)"))
    return SIZES.get(ask("Choose", first))


def ask(question, default):
    return input(f"{t(question)} [{t(default)}]: ").strip() or default


def from_files(a):
    failed = 0
    for path in a.files:
        print(os.path.basename(path))
        try:
            if path.lower().endswith(".glb"):
                maps = maps_from_glb(path, a.glow)
                if a.size:
                    maps = {key: as_image(value) for key, value in maps.items()}
                    maps = {key: image.resize((a.size, a.size), Image.LANCZOS) if image.width > a.size else image
                            for key, image in maps.items()}
            else:
                maps = maps_from_picture(Image.open(path), a.kind, a.size or 2048, not a.no_tile, a.glow,
                                         a.strength, a.invert)
            show(save(a.name or clean_name(os.path.splitext(os.path.basename(path))[0]), maps,
                      lit=not path.lower().endswith(".glb")))
        except (OSError, ValueError, KeyError) as error:
            print(t("  ERROR: {error}", error=error))
            failed = 1
    return failed


def show(folder):
    if sys.stdin.isatty():
        os.startfile(folder)
        os.startfile(os.path.join(folder, "preview.jpg"))


def main():
    parser = argparse.ArgumentParser(description="Texture sets for Unreal Engine.")
    parser.add_argument("files", nargs="*", help="pictures or GLB models; none: describe a texture instead")
    parser.add_argument("--describe", help="what to draw, without the questions")
    parser.add_argument("--name", help="name of the set")
    parser.add_argument("--kind", choices=tuple(PROMPTS), help="worn: rusty or painted metal, only its grey "
                        "parts are metal; cutout: with opacity (leaf, decal, fence)")
    parser.add_argument("--size", type=int, choices=SIZES.values(),
                        help="default: 2048; the maps of a GLB keep their own size, or are made smaller")
    parser.add_argument("--glow", action="store_true", help="emissive map from the bright, colorful parts")
    parser.add_argument("--strength", type=float, default=1.0, help="how strong the relief is; 1 is normal")
    parser.add_argument("--invert", action="store_true", help="swap bumps and dents, if they came out the wrong way")
    parser.add_argument("--no-tile", action="store_true", help="do not make a surface seamless")
    parser.add_argument("--detailed", action="store_true", help="draw at 1536 instead of 1152: 2-3 minutes instead of ~25 s")
    parser.add_argument("--seed", type=int)
    parser.add_argument("--ready", action="store_true", help="only check that the image model is running")
    a = parser.parse_args()
    if a.ready:
        return 0 if image_model_ready() else 1

    if a.files:
        return from_files(a)
    if not image_model_ready():
        print(t("The image model is not running: start Qwen-Image first (AI-MENU.cmd, 3)."))
        return 1
    questions = False
    if not a.describe:
        print(t("Describe the texture (for example: old mossy cobblestone),"))
        a.describe = input(t("or drop a picture or a GLB model here: ")).strip().strip('"')
        if not a.describe:
            return 1
        if os.path.isfile(a.describe):
            a.files = [a.describe]
            a.size = ask_size("as it is" if a.describe.lower().endswith(".glb") else "3")
            a.glow = ask("Does it glow (emissive map)? y/n", "n").lower().startswith(("y", "i"))
            return from_files(a)
        questions = True
        kinds = {"1": "surface", "2": "metal", "3": "worn", "4": "cutout"}
        print(t("  1  surface   stone, wood, fabric, ground... (seamless)"))
        print(t("  2  metal     bare metal: steel, gold, copper..."))
        print(t("  3  worn      rusty or painted metal: only the grey parts shine like metal"))
        print(t("  4  cut-out   leaf, decal, fence... (with opacity)"))
        a.kind = kinds.get(ask("Type", "1"), "surface")
        a.glow = ask("Does it glow (emissive map)? y/n", "n").lower().startswith(("y", "i"))
        a.size = ask_size("3") or 2048
        print(t("Drawing:  1 = fast, ~25 seconds    2 = detailed, 2-3 minutes (worth it for 4K)"))
        a.detailed = ask("Choose", "1") == "2"
        a.name = clean_name(ask("Name", clean_name(a.describe)))
    a.kind = a.kind or "surface"
    name, picture = a.name or clean_name(a.describe), None
    while True:
        try:
            if picture is None:
                print(t("Drawing..."))
                picture = draw(PROMPTS[a.kind].format(a.describe), 1536 if a.detailed else 1152, a.seed)
        except (OSError, ValueError, KeyError) as error:
            print(t("ERROR: {error}", error=error))
            return 1
        show(save(name, maps_from_picture(picture, a.kind, a.size or 2048, not a.no_tile, a.glow, a.strength, a.invert)))
        if not questions:
            return 0
        print(t("Enter = done    + = stronger relief    - = weaker    i = swap bumps and dents    n = draw another one"))
        answer = input(t("Look at the preview. Change anything? ")).strip().lower()
        if answer in ("+", "-"):
            a.strength *= 1.5 if answer == "+" else 1 / 1.5
        elif answer == "i":
            a.invert = not a.invert
        elif answer == "n":
            picture = None
        else:
            return 0


if __name__ == "__main__":
    sys.exit(main())
