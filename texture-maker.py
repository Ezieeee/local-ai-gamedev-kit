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
    preview.jpg: how the material looks in light, close up and on a large wall, and the maps

A surface can cover 4 or 16 times the area before it repeats (--area 2 or 4): it is sewn together from pieces of several
drawings, so no stain or stone comes back in rows. Another material can show where it has crumbled away (--under).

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

HERE = os.path.dirname(os.path.abspath(__file__))
# the part that makes the maps is shared with the wall boxes in ComfyUI
for place in (("ComfyUI", "ComfyUI", "custom_nodes"), ("custom_nodes",), ("comfyui-nodes",)):
    if os.path.isfile(os.path.join(HERE, *place, "gamedev3d", "texture_tools.py")):
        sys.path.append(os.path.join(HERE, *place, "gamedev3d"))
        break
import texture_tools as tt  # noqa: E402

API = "http://127.0.0.1:8000/v1"
OUT = os.path.join(HERE, "textures")
PROMPTS = {
    "surface": "{}, seamless tileable texture, flat even lighting, straight top-down view, fills the whole frame, "
               "no shadows, no objects, game texture",
    "cutout": "{}, isolated on a fully transparent background, alpha channel, flat even lighting, whole object "
              "visible, game texture",
}
PROMPTS["decal"] = ("{}, isolated on a fully transparent background, alpha channel, flat even lighting, seen straight from the "
                    "front, centered, irregular natural edges, nothing else in the picture, game decal texture")
PROMPTS["metal"] = PROMPTS["surface"].replace("{},", "{}, bare light grey metal,")
PROMPTS["worn"] = PROMPTS["surface"].replace("{},", "{}, worn metal surface,")
SIZES = {"1": 512, "2": 1024, "3": 2048, "4": 4096, "5": 8192}
SHARP = {1: 2048, 2: 4096, 4: 4096}  # the default size in pixels for a surface of 1, 2 or 4 pictures
DRAWINGS = {1: 1, 2: 2, 4: 3}  # how many different drawings a surface of this size is sewn from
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


# ---------------------------------------------------------------- the maps
def maps_from_picture(pictures, kind, size, tile, with_glow, strength=1.0, invert=False, area=1, seed=1):
    """pictures: one, or for a large surface several drawings of the same material."""
    picture = pictures[0]
    rgba = np.asarray(picture.convert("RGBA"), np.float32) / 255
    transparent = (rgba[..., 3] < 0.1).mean() > 0.02
    if kind is None:
        kind = "cutout" if transparent else "surface"
    if kind == "decal" and not transparent:  # drawn on plain paper: the paper becomes transparent
        dark = np.median(rgba[:12, :, :3]) > 0.5
        rgb, alpha = tt.cut_out(picture, size, dark)
        return tt.maps_from_color(rgb, kind, 1, with_glow, strength, invert, alpha)
    if kind in ("cutout", "decal"):
        if not transparent:
            print(t("  NOTE: this picture has no transparent part, so its opacity map is all white."))
        side = max(rgba.shape[:2])  # a square canvas, the object in the middle
        canvas = np.zeros((side, side, 4), np.float32)
        y, x = (side - rgba.shape[0]) // 2, (side - rgba.shape[1]) // 2
        canvas[y:y + rgba.shape[0], x:x + rgba.shape[1]] = rgba
        rgba = tt.resize(canvas, size)
        alpha = ((rgba[..., 3] - 0.1) / 0.8).clip(0, 1)  # the "empty" part is never quite empty
        return tt.maps_from_color(tt.bleed(rgba[..., :3], alpha), kind, 1, with_glow, strength, invert, alpha)
    if area > 1:
        print(t("  sewing the large surface together..."))
        rgb = tt.large_surface(pictures, area, size, seed)
    else:
        rgb = tt.small_surface(picture, size, tile)
    return tt.maps_from_color(rgb, kind, area, with_glow, strength, invert)


def crumble(top, under, amount, area, seed=1):
    """The top layer has fallen off in patches, and the other material shows there."""
    size = top["BC"].shape[0]
    one = size / area
    gone = tt.even_spread(0.88 * tt.noise((size, size), one * 0.7, seed, 2.0) + 0.12 * tt.noise((size, size), one / 14, seed + 1, 1.3))
    return {**top, **tt.two_layers(top, under, gone - (1 - amount), 2 / one)}  # one picture shows about 2 metres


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
        maps["E"] = tt.glow(np.asarray(maps["BC"], np.float32) / 255)
    return maps


# ---------------------------------------------------------------- files
def as_image(value, deep=False):
    if isinstance(value, Image.Image):
        return value
    if deep:  # 8 bits would show as steps when the surface is really displaced
        return Image.fromarray((value * 65535 + 0.5).astype(np.uint16))
    return Image.fromarray((value * 255 + 0.5).astype(np.uint8))


def save(name, maps, lit=True, kind="surface", area=1):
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
    with open(os.path.join(folder, "set.json"), "w", encoding="utf-8") as f:  # for unreal-import.py
        json.dump({"name": name, "kind": kind, "area": area}, f)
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
    views = tt.lit_views(images, area=area) if lit and {"BC", "N", "ORM"} <= images.keys() else []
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
    print(t("Size:  1 = 512    2 = 1024 (1K)    3 = 2048 (2K)    4 = 4096 (4K)    5 = 8192 (8K)"))
    return SIZES.get(ask("Choose", first))


def ask(question, default):
    return input(f"{t(question)} [{t(default)}]: ").strip() or default


def ask_area():
    """How much the texture covers before it repeats."""
    print(t("How large is the place it goes on?"))
    print(t("  1  normal     it repeats after one picture (props, small parts)"))
    print(t("  2  large      4 times the area without repetition (rooms, house walls)"))
    print(t("  3  very large 16 times the area without repetition (long walls, ground, terrain)"))
    return {"2": 2, "3": 4}.get(ask("Choose", "1"), 1)


def ask_under():
    """What shows where the surface has crumbled away, and how much of it."""
    under = input(t("Is another material showing through where it is broken? (for example: red bricks; Enter = no): ")).strip()
    if not under:
        return None, 0.0
    return under, {"1": 0.08, "3": 0.4}.get(ask("How much is broken?  1 = a little    2 = medium    3 = a lot", "2"), 0.2)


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
                maps = maps_from_picture([Image.open(path)], a.kind, a.size or SHARP[a.area], not a.no_tile, a.glow,
                                         a.strength, a.invert, a.area, a.seed or 1)
            show(save(a.name or clean_name(os.path.splitext(os.path.basename(path))[0]), maps,
                      lit=not path.lower().endswith(".glb"), kind=a.kind or ("cutout" if "A" in maps else "surface"), area=a.area))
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
                        "parts are metal; cutout: with opacity (leaf, fence); decal: a sticker for walls and floors (crack, stain)")
    parser.add_argument("--size", type=int, choices=SIZES.values(),
                        help="default: 2048; the maps of a GLB keep their own size, or are made smaller")
    parser.add_argument("--glow", action="store_true", help="emissive map from the bright, colorful parts")
    parser.add_argument("--strength", type=float, default=1.0, help="how strong the relief is; 1 is normal")
    parser.add_argument("--invert", action="store_true", help="swap bumps and dents, if they came out the wrong way")
    parser.add_argument("--no-tile", action="store_true", help="do not make a surface seamless")
    parser.add_argument("--detailed", action="store_true", help="draw at 1536 instead of 1152: 2-3 minutes instead of ~25 s")
    parser.add_argument("--area", type=int, choices=(1, 2, 4), default=1, help="2 or 4: covers 4 or 16 times the area before it repeats")
    parser.add_argument("--under", help="another material that shows where the surface has crumbled away, for example: red bricks")
    parser.add_argument("--broken", type=float, default=0.2, help="how much of it has crumbled away, 0 to 1")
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
            glb = a.describe.lower().endswith(".glb")
            a.area = 1 if glb else ask_area()
            a.size = ask_size("as it is" if glb else "3" if a.area == 1 else "4")
            a.glow = ask("Does it glow (emissive map)? y/n", "n").lower().startswith(("y", "i"))
            return from_files(a)
        questions = True
        kinds = {"1": "surface", "2": "metal", "3": "worn", "4": "cutout", "5": "decal"}
        print(t("  1  surface   stone, wood, fabric, ground... (seamless)"))
        print(t("  2  metal     bare metal: steel, gold, copper..."))
        print(t("  3  worn      rusty or painted metal: only the grey parts shine like metal"))
        print(t("  4  cut-out   leaf, fence, grating... (with opacity)"))
        print(t("  5  decal     a sticker you put on a wall or floor: crack, water stain, moss, graffiti..."))
        a.kind = kinds.get(ask("Type", "1"), "surface")
        a.glow = ask("Does it glow (emissive map)? y/n", "n").lower().startswith(("y", "i"))
        if a.kind in ("surface", "metal", "worn"):
            a.area = ask_area()
            a.under, a.broken = ask_under()
        a.size = ask_size("3" if a.area == 1 else "4") or SHARP[a.area]
        print(t("Drawing:  1 = fast, ~25 seconds    2 = detailed, 2-3 minutes (worth it for 4K)"))
        a.detailed = ask("Choose", "1") == "2"
        a.name = clean_name(ask("Name", clean_name(a.describe)))
    a.kind = a.kind or "surface"
    if a.kind in ("cutout", "decal"):
        a.area, a.under = 1, None
    name, size, side = a.name or clean_name(a.describe), a.size or SHARP[a.area], 1536 if a.detailed else 1152

    def drawings(text, kind):
        """One picture, or for a large surface several different ones. A pattern (bricks, tiles) needs only one."""
        made = []
        for i in range(DRAWINGS[a.area]):
            print(t("Drawing..."))
            made.append(draw(PROMPTS[kind].format(text), side, None if a.seed is None else a.seed + i))
            if any(tt.pattern(made[0])):
                break
        return made

    pictures = under = None
    while True:
        try:
            if pictures is None:
                pictures = drawings(a.describe, a.kind)
                under = drawings(a.under, "surface") if a.under else None
        except (OSError, ValueError, KeyError) as error:
            print(t("ERROR: {error}", error=error))
            return 1
        maps = maps_from_picture(pictures, a.kind, size, not a.no_tile, a.glow, a.strength, a.invert, a.area, a.seed or 1)
        if under:
            maps = crumble(maps, maps_from_picture(under, "surface", size, True, False, a.strength, False, a.area, 7), a.broken, a.area, a.seed or 1)
        show(save(name, maps, kind=a.kind, area=a.area))
        if not questions:
            return 0
        print(t("Enter = done    + = stronger relief    - = weaker    i = swap bumps and dents    n = draw another one"))
        if under:
            print(t("b = more broken    v = less broken"))
        answer = input(t("Look at the preview. Change anything? ")).strip().lower()
        if answer in ("+", "-"):
            a.strength *= 1.5 if answer == "+" else 1 / 1.5
        elif answer in ("b", "v") and under:
            a.broken = min(a.broken * 1.5, 0.9) if answer == "b" else a.broken / 1.5
        elif answer == "i":
            a.invert = not a.invert
        elif answer == "n":
            pictures = None
        else:
            return 0


if __name__ == "__main__":
    sys.exit(main())
