"""Walls for games: materials and stickers (decals) from text, doors and windows in real sizes, and one wall of all that for Unreal and Unity."""
import json
import os
import re
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import torch
from PIL import Image

import comfy.utils
import folder_paths
from comfy_api.latest import IO, Types

from . import run, wall_tools as wt, texture_tools as tt
from .nodes_move import blender, safe
from .nodes_panel import call
from .nodes_words import draw, english, language_model, show, write

CATEGORY = "3d/gamedev/walls"
Surface, Stickers, Wall, Joinery = (IO.Custom("GAMEDEV3D_" + x) for x in ("SURFACE", "DECALS", "WALL", "JOINERY"))
STYLES = {
    "realistic": "A photograph of a flat surface of {}. {} Highly detailed material scan for a realistic game.",
    "stylized": "A hand-painted stylized game texture of {}. {} Clean simple shapes, soft painted colours, little noise, like a cartoon adventure game.",
}
FLAT = "The surface is an upright wall, exactly parallel to the camera: all lines are exactly horizontal and vertical, everything has the same size at the top and at the bottom. It fills the whole picture from edge to edge and goes on beyond it. Even diffuse light, no shadows, no perspective, no frame, no objects, evenly spread small details."
GROUND = "Seen exactly straight from above, the ground fills the whole picture from edge to edge and goes on beyond it. Even diffuse light, no shadows, no perspective, no frame, no objects, evenly spread small details."
SOIL = r"(?i)\b(ground|soil|earth|mud\w*|grass\w*|sand\w*|gravel|snow\w*|leaves|moss\w*|forest|meadow|pebbles?|asphalt|lava|ice)\b"
STICKER = {
    "realistic": "A photograph of {}. {} Realistic, highly detailed.",
    "stylized": "A hand-painted stylized game picture of {}. {} Clean simple shapes, soft painted colours.",
}
ALONE = "Only this, alone in the middle of a perfectly plain, pure white background, seen exactly straight from the front, flat, with irregular natural edges and empty space around it. No wall, no surface, no shadow, no frame."
AREAS = {"normal": 1, "large (4 x the area)": 2, "very large (16 x the area)": 4}
KINDS = {"stone, plaster, tile, wood...": "surface", "bare metal": "metal", "rusty or painted metal": "worn"}
TEXTURES = ["one picture for this wall (baked)", "repeating materials (separate)"]
BACKS = ["same as the front", "plain: only the upper material"]
TALL = "How tall your character is, in metres. The box warns you if it does not fit through the door. Adults 1.60 to 1.90, a child of ten 1.40."


STUFF = """The user describes a door or a window. Answer in English with its material, colour and wear only, at most 12 words. If none is named, choose what is usual for it.
No shape, no parts, no size, no glass.
Examples:
old church door with a pointed arch -> very old dark oak wood, dry, deep grain
simple white room door -> smooth white painted wood
worn panelled double door of dark oak -> old dark oak wood, worn, scratched, dull varnish
old window frame, the white paint is peeling -> peeling white paint on grey weathered wood
hospital double door -> pale green painted steel, scratched
rusty cellar door -> rusty brown painted steel, flaking"""
BOARD = ("Extreme close-up photograph of a piece of {}, only twenty centimetres wide, photographed exactly from the front for a material scan. One single continuous flat piece, larger than the picture, "
         "without gaps, joints, edges, panels, mouldings, nails or fittings. The grain runs straight from the bottom to the top. Even diffuse light, no shadows, no perspective. {}")
SHEET = ("Close-up photograph of a smooth flat surface with {}, photographed exactly from the front for a material scan. One single even coat of paint, larger than the picture, "
         "without lines, grain, seams, rivets, edges or fittings, only a few fine scratches. Even diffuse light, no shadows, no reflections, no perspective. {}")
LOOK = {"realistic": "Realistic, highly detailed.", "stylized": "Hand-painted stylized game texture, clean simple shapes, soft painted colours."}

MARK = """The user names a mark on a wall: damage, dirt, paint, growth. Describe in English how it really looks, as one sentence of at most 35 words: irregular shape, uneven edges, fine detail. Keep the colours and words the user gives; write texts in capital letters as they are.
Say how it covers the surface. Never compare it with other things, no words for plants, leaves, circles or drops. Name no wall, no place and no light.
Examples:
long crack with branches -> A long jagged crack runs sideways and forks several times into thinner hairline cracks, with small crumbled plaster edges
water stain -> Water has leaked from above: many thin dirty rust-brown and grey vertical runs and drips of different length, blurred and faint, joined at the top, fading out downwards
mould -> Black mould from damp: soft cloudy dark grey-green and black patches, fuzzy and dusty, made of countless tiny specks, dense in irregular clusters and fading out into faint grey haze
blood stain -> Dark dried blood, a wide smeared splash with dragged streaks, spatter and long thin runs, dark brown-red, patchy and half dry
hand print in dried blood -> A full human hand print with palm and five spread fingers in dried dark brown-red paint, smeared downwards, patchy and half dry
GET OUT in blood -> The words GET OUT written by a desperate bloody hand: crooked uneven letters of thin smeared finger strokes in dried brown-red blood, blotchy, half transparent, with smudged fingerprints beside them and a few thin runs
dragged blood trail -> One long wide smear of dark dried blood dragged sideways over the surface: dozens of thin parallel streaks, broken and patchy, dense at one end, fading out at the other"""
DEEP = r"crack|hole|goug|scratch|carv|chip|peel|broke|crumbl|moss|slime|rust|bullet|dent|tar\b"                # all other marks are thin: paint, blood, water
ON_WALL = {
    "realistic": "Close-up documentary photograph of a smooth {1} plaster wall in flat even daylight, seen exactly straight from the front. {0}. It is large and fills most of the picture, but ends before the edges; the wall around it is clean, plain {1}. Natural, irregular, uneven, fine real detail.",
    "stylized": "Hand-painted stylized game art on a plain flat {1} background, seen exactly straight from the front. {0}. Clean simple shapes, soft painted colours. It is large and fills most of the picture, but ends before the edges; everything around it is plain {1}.",
}


def scan(style, words):
    """The prompt for a material. A "floor" is drawn with its vanishing point, so the model must not hear that word."""
    if re.search(SOIL, words):
        return STYLES[style].format(words, GROUND)
    return STYLES[style].format(re.sub(r"(?i)\b(floor(ing)?|pavement|parquet floor)\b ?", "", words).strip(" ,") or "tiles", FLAT)


def to_image(a):
    return Image.fromarray((a * 255 + .5).clip(0, 255).astype(np.uint8))


def to_tensor(image):
    return torch.from_numpy(np.asarray(image.convert("RGB"), np.float32) / 255)[None]


def pictures_of(image):
    return [to_image(x[..., :3].cpu().numpy()) for x in image]


def looks(maps, area=1):
    """The material in light, as the texture maker shows it."""
    images = {k: to_image(maps[k]) for k in ("BC", "N", "ORM", "A") if k in maps}
    views = tt.lit_views(images, 512, area)
    sheet = Image.new("RGB", (522 * len(views) - 10, 512), (41, 41, 41))
    for i, v in enumerate(views):
        sheet.paste(v, (522 * i, 0))
    return sheet


def numbered(root, name):
    i = 1
    while os.path.exists(os.path.join(root, f"{name}_{i:05}")):
        i += 1
    os.makedirs(os.path.join(root, f"{name}_{i:05}"))
    return f"{name}_{i:05}", os.path.join(root, f"{name}_{i:05}")


def files_of(maps, target):
    """The maps the way an engine wants them: {file ending: picture}. target: Unreal, Unity or GLB."""
    red, green, blue = to_image(maps["N"]).split()
    upward = Image.merge("RGB", (red, green.point(lambda v: 255 - v), blue))
    if target == "GLB":
        return {"N_GL": upward}
    out = {"BC": to_image(maps["BC"])}
    if target == "Unity":                                               # smoothness in the alpha of metallic, green of the normal map upwards
        o, r, m = to_image(maps["ORM"]).split()
        out.update(N=upward, AO=o, MS=Image.merge("RGBA", (m, m, m, r.point(lambda v: 255 - v))))
        if "A" in maps:
            out["BC"].putalpha(to_image(maps["A"]))
        return out
    out.update(N=to_image(maps["N"]), ORM=to_image(maps["ORM"]))
    if "H" in maps:
        out["H"] = Image.fromarray((maps["H"].clip(0, 1) * 65535 + .5).astype(np.uint16))
    if "A" in maps:
        out["A"] = to_image(maps["A"])
    return out


def write_files(jobs):
    """[(picture, path)]; PNG packing is slow, so several at once."""
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(lambda j: j[0].save(j[1], compress_level=3), jobs))


class SurfaceFromText(IO.ComfyNode):
    @classmethod
    def define_schema(cls):
        return IO.Schema(
            node_id="GameDev3DSurface", display_name="Material from Text", category=CATEGORY,
            description="Write what it is made of, in any language, and get a seamless material with relief, roughness and occlusion: plaster, tiles, bricks, floor, ground, anything.",
            inputs=[
                IO.String.Input("text", multiline=True, default="old white square ceramic wall tiles, dirty joints", tooltip="For example: cracked cream wall plaster; red brick wall with light mortar; pale green oil paint on plaster."),
                IO.Combo.Input("kind", options=list(KINDS), tooltip="What it is made of. Only the grey parts of rusty or painted metal shine like metal."),
                IO.Combo.Input("style", options=list(STYLES), tooltip="realistic: like a photo. stylized: hand-painted, less real."),
                IO.Combo.Input("area", options=list(AREAS), tooltip="How much the material covers before it repeats. Large ones are sewn together from several drawings: long walls, ground."),
                IO.Float.Input("covers_m", default=2., min=.2, max=20., step=.1, tooltip="How many metres of the real thing one drawing shows."),
                IO.Float.Input("row_cm", default=0., min=0., max=200., step=.5, tooltip="Bricks, tiles, planks: the real height of one row with its joint in cm, then the size is exact. Brick 7.5, tile 10, 15, 20 or 30. 0 = use covers_m."),
                IO.Combo.Input("size", options=["1024", "2048", "4096", "8192"], default="2048", tooltip="Pixels of the finished material. Large areas: 4096."),
                IO.Float.Input("relief", default=1., min=0., max=4., step=.1, tooltip="How strong the bumps are. 1 = normal."),
                IO.Int.Input("seed", default=1, min=0, max=0xffffffffffffffff, control_after_generate=True, tooltip="Another number = another picture of the same text."),
                IO.Image.Input("own_picture", optional=True, tooltip="Your own photo of the material instead of the text."),
            ],
            outputs=[Surface.Output(display_name="material"), IO.Image.Output(display_name="preview")],
            hidden=[IO.Hidden.unique_id],
        )

    @classmethod
    def execute(cls, text, kind, style, area, covers_m, row_cm, size, relief, seed, own_picture=None):
        n, size, kind = AREAS[area], int(size), KINDS[kind]
        if own_picture is not None:
            pictures, words = pictures_of(own_picture), text.strip() or "own picture"
        else:
            if not text.strip():
                raise ValueError("Write what the material is, for example: old white ceramic wall tiles")
            clip = language_model()
            words = english(clip, text.strip(), seed)
            pictures = []
            for i in range({1: 1, 2: 2, 4: 3}[n]):
                pictures += pictures_of(draw(clip, scan(style, words), 1536, 1536, (seed + i) % 2 ** 64))
                if any(tt.pattern(pictures[0])):                        # two drawings never have the same bricks
                    break
            del clip
        row = tt.pattern(pictures[0])
        if n > 1:
            bar = comfy.utils.ProgressBar(100)
            colour = tt.large_surface(pictures, n, size, seed % 2 ** 32, lambda done: bar.update_absolute(int(done * 100), 100))
            share = [1 / int(n / r) if r else 0. for r in row]
        else:
            colour = tt.small_surface(pictures[0], size)
            share = tt.pattern(to_image(colour))
        maps = tt.maps_from_color(colour, kind, n, strength=relief)
        metres = covers_m * n
        if row_cm:
            if share[0]:
                metres = row_cm / 100 / share[0]
            else:
                print("[gamedev3d] no rows were found in this material, so covers_m is used")
        out = {"maps": maps, "metres": metres, "area": n, "row": share[0] * metres, "column": share[1] * metres, "words": words, "kind": kind}
        show(cls, words + f"\n{metres:.2f} m until it repeats" + (f", rows of {share[0] * metres * 100:.1f} cm" if share[0] else ""))
        return IO.NodeOutput(out, to_tensor(looks(maps, n)))


class LayTiles(IO.ComfyNode):
    @classmethod
    def define_schema(cls):
        return IO.Schema(
            node_id="GameDev3DLay", display_name="Lay Tiles, Bricks or Boards", category=CATEGORY,
            description="Lays a material piece by piece in real sizes: chessboard floor, tiles, bricks, floor boards. Every piece is a little different, some are cracked or missing. Give it a plain material such as marble, glazed ceramic or oak wood, not one that already shows tiles.",
            inputs=[
                Surface.Input("material"),
                Surface.Input("second", optional=True, tooltip="The other colour of a chessboard. In the other layouts it is mixed in."),
                Surface.Input("under", optional=True, tooltip="What shows where a piece is missing."),
                IO.Combo.Input("layout", options=wt.BONDS, default=wt.BONDS[1], tooltip="boards: long pieces that stand upright on a wall; on a floor turn the material by 90 degrees if you like."),
                IO.Float.Input("width_cm", default=30., min=1., max=500., step=.5, tooltip="Tiles 10, 15, 20, 30 or 60. Bricks 25. Boards: their length, for example 120."),
                IO.Float.Input("height_cm", default=30., min=1., max=200., step=.5, tooltip="Tiles as wide as high. Bricks 7.5 with the joint. Boards: their width, for example 14."),
                IO.Float.Input("joint_mm", default=3., min=0., max=50., step=.5, tooltip="Tiles 2 to 4, bricks 10, boards 1."),
                IO.String.Input("joint_colour", default="#4a463d", tooltip="#4a463d or grey."),
                IO.Float.Input("repeats_m", default=2.4, min=.2, max=20., step=.1, tooltip="How many metres until it repeats. Larger = less monotonous, but less sharp."),
                IO.Float.Input("uneven", default=.4, min=0., max=1., step=.05, tooltip="How different the pieces are in tone, height and tilt. 0 = new."),
                IO.Float.Input("cracked", default=.12, min=0., max=1., step=.01, tooltip="Share of the cracked pieces."),
                IO.Float.Input("missing", default=.02, min=0., max=.9, step=.01, tooltip="Share of the missing pieces."),
                IO.Float.Input("dirt", default=.5, min=0., max=1., step=.05, tooltip="Dirt in the joints and in patches."),
                IO.Float.Input("wet", default=0., min=0., max=1., step=.05, tooltip="Puddles in the low places, they mirror the light. 0.3 = a few."),
                IO.Combo.Input("size", options=["1024", "2048", "4096", "8192"], default="4096", tooltip="Pixels of the finished material."),
                IO.Int.Input("seed", default=1, min=0, max=0xffffffffffffffff, control_after_generate=True, tooltip="Another number = other cracks and dirt."),
            ],
            outputs=[Surface.Output(display_name="material"), IO.Image.Output(display_name="preview")],
            hidden=[IO.Hidden.unique_id],
        )

    @classmethod
    def execute(cls, material, layout, width_cm, height_cm, joint_mm, joint_colour, repeats_m, uneven, cracked, missing, dirt, wet, size, seed, second=None, under=None):
        if layout == wt.BONDS[1] and not second:
            raise ValueError("A chessboard needs two materials: connect the other colour to \"second\".")
        out = wt.lay(material, second, under, layout, width_cm / 100, height_cm / 100, joint_mm / 1000, joint_colour, max(repeats_m, width_cm / 100, height_cm / 100), int(size),
                     uneven, cracked, missing, dirt, wet, seed % 2 ** 31)
        show(cls, f"{out['metres']:.2f} m until it repeats")
        return IO.NodeOutput(out, to_tensor(looks(out["maps"])))


class DecalsFromText(IO.ComfyNode):
    @classmethod
    def define_schema(cls):
        return IO.Schema(
            node_id="GameDev3DDecals", display_name="Stickers (Decals) from Text", category=CATEGORY,
            description="One line = one sticker with a transparent background: cracks, water stains, moss, graffiti, posters. Put them on a wall with the wall box, or save them and paint with them in the engine.",
            inputs=[
                IO.String.Input("text", multiline=True, default="long jagged crack with small branches (120cm)\nbrown water stain running down (100cm)\nblack mould spots (60cm)",
                                tooltip="One line = one sticker, in any language. The size in brackets is how large it is in the world; without it 80 cm."),
                IO.Combo.Input("edges", options=["soft (crack, stain, dirt, paint)", "solid (poster, sign, hole)"], tooltip="soft: half-transparent parts stay so. solid: one thing that covers what is behind it."),
                IO.Combo.Input("style", options=list(STICKER), tooltip="realistic: like a photo. stylized: hand-painted, less real."),
                IO.Combo.Input("size", options=["512", "1024", "2048"], default="1024", tooltip="Pixels of every sticker."),
                IO.Int.Input("seed", default=1, min=0, max=0xffffffffffffffff, control_after_generate=True, tooltip="Another number = another picture of the same text."),
            ],
            outputs=[Stickers.Output(display_name="stickers"), IO.Image.Output(display_name="preview")],
            hidden=[IO.Hidden.unique_id],
        )

    @classmethod
    def execute(cls, text, edges, style, size, seed):
        lines = [x.strip() for x in text.splitlines() if x.strip() and not x.strip().startswith("#")]
        if not lines:
            raise ValueError("Write at least one sticker, for example: long crack with small branches (120cm)")
        clip, size, out, sheets, bar = language_model(), int(size), [], [], comfy.utils.ProgressBar(len(lines))
        for i, line in enumerate(lines):
            m = re.search(r"\(\s*(\d+(?:[.,]\d+)?)\s*(cm|m)\s*\)\s*$", line)
            metres = float(m[1].replace(",", ".")) / (100 if m[2] == "cm" else 1) if m else .8
            words = english(clip, line[:m.start()].strip() if m else line, seed)
            solid = edges.startswith("solid")
            light = not solid and write(clip, "Is the thing mostly white or very light, such as snow, frost, white paint or salt? Answer with yes or no only.", words, seed, 5, .1).lower().startswith("yes")
            if solid:
                picture = draw(clip, STICKER[style].format(words, ALONE), 1024, 1024, (seed + i) % 2 ** 64)
                mask = call("RemoveBackground", bg_removal_model=call("LoadBackgroundRemovalModel", bg_removal_name="lucida.safetensors")[0], image=picture, resolution=1024)[0]
                both = tt.resize(np.concatenate([picture[0, ..., :3].cpu().numpy(), mask.reshape(*picture.shape[1:3], 1).cpu().numpy()], 2).astype(np.float32), size)
                colour, alpha = tt.bleed(both[..., :3], both[..., 3]), both[..., 3]
            else:
                detail = write(clip, MARK, words, seed, 80, .2).strip().rstrip(".")
                for light in (light, not light):                        # nothing to see: it has the colour of the wall, so on the other one
                    picture = draw(clip, ON_WALL[style].format(detail, "black" if light else "white"), 1024, 1024, (seed + i) % 2 ** 64)
                    colour, alpha = tt.cut_out(pictures_of(picture)[0], size, not light)
                    if alpha.mean() >= .002:
                        break
            if alpha.mean() < .002:
                raise ValueError(f"The picture of \"{words}\" came out empty. Try another seed or other words.")
            maps = tt.maps_from_color(colour, "decal", alpha=alpha, strength=1. if solid or re.search(DEEP, words, re.I) else .2)
            out.append({"maps": maps, "metres": metres, "words": words})
            sheets.append(looks(maps))
            bar.update(1)
        show(cls, "\n".join(f"{s['metres'] * 100:.0f} cm: {s['words']}" for s in out))
        print("[gamedev3d] stickers: " + " | ".join(s["words"] for s in out))
        return IO.NodeOutput(out, torch.cat([to_tensor(s) for s in sheets]))


def soiled(maps, seed):
    """Brown grime in clouds and in runs from the top to the bottom, on something smooth such as a painted door."""
    n = len(maps["BC"])
    runs = np.cumsum(np.concatenate([tt.noise((n, n), 60, seed, 1.)] * 2), 0)
    runs = tt.even_spread(runs[n // 3:n // 3 + n] - runs[:n])           # blurred only along the height
    clouds = tt.even_spread(tt.noise((n, n), 500, seed + 1, 2.1))
    specks = tt.even_spread(tt.noise((n, n), 14, seed + 2, 1.))
    dirt = (.08 + .3 * tt.smoothstep(clouds, .2, 1.3) + .3 * tt.smoothstep(runs * .7 + clouds * .3, .5, 1.1) + .12 * tt.smoothstep(specks * .6 + clouds * .4, .8, 1.)).clip(0, .85)[..., None]
    orm = maps["ORM"].copy()
    orm[..., 1:2] += (.85 - orm[..., 1:2]) * dirt
    return {**maps, "BC": maps["BC"] * (1 - dirt) + maps["BC"] * np.array([.5, .42, .3], np.float32) * dirt, "ORM": orm}


class JoineryFromText(IO.ComfyNode):
    @classmethod
    def define_schema(cls):
        return IO.Schema(
            node_id="GameDev3DJoinery", display_name="Doors and Windows from Text", category=CATEGORY,
            description="Describe the door and the window in any language: arched or straight, one or two leaves, wood, steel or glass. They are built to fit exactly into the wall, with a frame that follows the arch.",
            inputs=[
                IO.String.Input("door", multiline=True, default="old oak double door with a round arch and iron straps",
                                tooltip="Understood: round, flat or pointed arch; double or single; planks with iron, panels, flat, glass, hospital. A size such as 160x240 counts too. Empty = as set in the wall box."),
                IO.String.Input("window", multiline=True, default="old wooden window with small panes and a round arch",
                                tooltip="Understood: round, flat or pointed arch; small panes, one sash, two sashes, fixed. A size such as 120x150 counts too. Empty = as set in the wall box."),
                IO.Combo.Input("style", options=list(STYLES), tooltip="realistic: like a photo. stylized: hand-painted, less real."),
                IO.Int.Input("seed", default=1, min=0, max=0xffffffffffffffff, control_after_generate=True, tooltip="Another number = another picture of the same material."),
            ],
            outputs=[Joinery.Output(display_name="doors_windows"), IO.Image.Output(display_name="materials")],
            hidden=[IO.Hidden.unique_id],
        )

    @classmethod
    def execute(cls, door, window, style, seed):
        out, said, sheets, clip = {}, [], [], language_model()
        for i, (kind, text) in enumerate((("door", door.strip()), ("window", window.strip()))):
            if not text:
                continue
            words = english(clip, text, seed)
            found = wt.understand(f"{text} {words}", kind)
            stuff = write(clip, STUFF, words, seed, 40, .2).split("\n")[0].strip(" .\"")
            steel = re.search(r"(?i)\b(steel|iron|metal|alumin\w+|brass|copper)\b", words + " " + stuff)
            painted = re.search(r"(?i)\b(paint\w*|enamel\w*|lacquer\w*|coated)\b", words + " " + stuff)
            metal = steel and not painted                               # paint does not shine like metal, the sheet under it is smooth
            if steel and painted:
                stuff = re.sub(r"(?i)\b(steel|iron|metal|sheet)\b ?", "", stuff).strip(" ,") + ", satin enamel paint"
            picture = pictures_of(draw(clip, (SHEET if steel and painted else BOARD).format(re.sub(r"(?i)\b(panel\w*|planks?|boards?|carved|doors?|frames?|windows?|double\S*|hung|casements?|sash\w*|panes?|arch\w*|divi\w+|small|squared?)\b ?", "", stuff), LOOK[style]), 1024, 1024, (seed + i) % 2 ** 64))[0]
            picture = picture.crop((80, 80, 944, 944))                  # now and then one sees the edge of the board
            maps = tt.maps_from_color(tt.small_surface(picture, 1024), "worn" if metal else "surface", strength=.2 if steel else .6)
            if not metal:                                               # lacquered wood is smoother than stone
                maps["ORM"][..., 1] *= .8
            if not steel and re.search(r"(?i)\b(peel|flak|chip)\w*", words + " " + stuff):              # the image model paints it whole, so the paint comes off here
                bare = {**maps, "BC": (.3 + .45 * (maps["BC"] - maps["BC"].mean())) * np.array([1., .9, .78], np.float32)}
                off = .6 * tt.noise((1024, 1024), 260, seed % 2 ** 31, 1.5) + .4 * tt.noise((1024, 1024), 50, seed % 2 ** 31 + 1, 1.2)
                maps = tt.two_layers(maps, {k: v.clip(0, 1) for k, v in bare.items()}, (tt.even_spread(off) - .84) * .25, 1 / 1024, .0012)
            if re.search(r"(?i)\b(dirt\w*|grim\w*|filth\w*|stain\w*|soil\w*)\b", words + " " + stuff):
                maps = soiled(maps, seed % 2 ** 31)
            found["material"] = {"maps": maps, "metres": 1., "area": 1, "row": 0., "column": 0., "words": stuff, "kind": "worn" if metal else "surface"}
            out[kind] = found
            size = f", {found['size'][0] * 100:.0f} x {found['size'][1] * 100:.0f} cm" if found["size"] else ""
            leaves = {1: ", one leaf", 2: ", two leaves"}.get(found["leaves"], "")
            said.append(f"{kind}: {found['top'] or 'straight'}, {found['look'] or 'as in the wall box'}{leaves}{size}\n   {stuff}")
            sheets.append(to_tensor(looks(maps)))
        if not out:
            raise ValueError("Describe a door or a window, for example: old oak double door with a round arch")
        show(cls, "\n".join(said))
        print("[gamedev3d] " + " | ".join(said).replace("\n", " "))
        return IO.NodeOutput(out, torch.cat(sheets))


class WallPlan(IO.ComfyNode):
    @classmethod
    def define_schema(cls):
        return IO.Schema(
            node_id="GameDev3DWallPlan", display_name="Wall: Sizes, Doors, Windows", category=CATEGORY,
            description="The wall with its doors and windows in the usual real sizes, as a drawing with a person beside it. This takes no time, so try things here first.",
            inputs=[
                IO.Float.Input("width_m", default=4., min=.5, max=20., step=.05, tooltip="Whole metres (2, 3, 4) fit together on the grid of the engine."),
                IO.Float.Input("height_m", default=3., min=1., max=12., step=.05, tooltip="Homes 2.60 to 2.75, old houses, schools and hospitals 3.00 to 3.50."),
                IO.Combo.Input("thickness", options=list(wt.WALLS), default="25 cm", tooltip="Inner walls 10 to 12 cm, walls that carry the house 25 to 38 cm."),
                IO.Combo.Input("openings", options=list(wt.LAYOUTS), tooltip="What is in the wall. They get the same space between them. \"as written below\": exactly where you say."),
                IO.Combo.Input("door", options=list(wt.DOORS), default="room 90 x 210", tooltip="Size of the hole in the wall in cm; the free passage is about 9 cm narrower and 4 cm lower. From 150 cm it has two leaves."),
                IO.Combo.Input("window", options=list(wt.WINDOWS), default="room 120 x 150", tooltip="Size of the hole in cm. The sill is at 90 cm, in a bathroom at 150 cm."),
                IO.Combo.Input("door_look", options=wt.DOOR_LOOKS, tooltip="Every leaf is its own object that turns at its hinge."),
                IO.Combo.Input("window_look", options=wt.WINDOW_LOOKS, tooltip="With glass, inner board and outer sill."),
                IO.Combo.Input("door_top", options=wt.TOPS, tooltip="The upper edge of the door. With an arch the door becomes higher, so that nobody hits the head at the side."),
                IO.Combo.Input("window_top", options=wt.TOPS, tooltip="The upper edge of the window. The arch is inside the chosen height."),
                IO.Combo.Input("door_leaves", options=["automatic", "one", "two"], tooltip="automatic: two leaves from 150 cm."),
                IO.Float.Input("door_open", default=0., min=0., max=120., step=5., tooltip="How far the door stands open, in degrees. In the engine you can turn it too."),
                IO.Boolean.Input("doors_and_windows", default=True, tooltip="Off: only the holes, for your own doors and windows."),
                IO.Float.Input("character_m", default=1.8, min=.3, max=6., step=.01, tooltip=TALL),
                IO.String.Input("own_openings", multiline=True, default=wt.EXAMPLE, tooltip="Only for \"as written below\". One line = one opening, sizes in cm, \"at\" = its left edge in metres:\ndoor 90x210 at 0.5\nwindow 120x150 at 2.2 sill 90 round arch\nhole 100x210 at 1.5"),
                Joinery.Input("doors_windows", optional=True, tooltip="From the box Doors and Windows from Text. What the description says counts more than the settings here."),
            ],
            outputs=[Wall.Output(display_name="wall"), IO.Image.Output(display_name="drawing")],
            hidden=[IO.Hidden.unique_id],
        )

    @classmethod
    def execute(cls, width_m, height_m, thickness, openings, door, window, door_look, window_look, door_top, window_top, door_leaves, door_open, doors_and_windows, character_m, own_openings, doors_windows=None):
        d, w = ((doors_windows or {}).get(k, {}) for k in ("door", "window"))
        plan = wt.make_plan(width_m, height_m, wt.WALLS[thickness], openings, d.get("size") or wt.DOORS[door], w.get("size") or wt.WINDOWS[window], own_openings,
                            d.get("look") or door_look, w.get("look") or window_look, door_open, doors_and_windows, d.get("top") or door_top, w.get("top") or window_top,
                            d.get("leaves") or {"one": 1, "two": 2}.get(door_leaves, 0))
        plan["materials"] = {}
        if d:
            plan["materials"]["Leaf"], plan["door_frame"] = d["material"], "Leaf"
        if w:
            plan["materials"]["Window"], plan["window_frame"] = w["material"], "Window"
        show(cls, wt.report(plan, character_m))
        return IO.NodeOutput(plan, to_tensor(wt.drawing(plan, character_m)))


class WallFinish(IO.ComfyNode):
    @classmethod
    def define_schema(cls):
        return IO.Schema(
            node_id="GameDev3DWallFinish", display_name="Wall: Finish and Save", category=CATEGORY, is_output_node=True,
            description="Covers the wall: one material above, another below, broken places where the bricks show, dirt, stickers. Saves it with its doors and windows for Unreal and Unity.",
            inputs=[
                Wall.Input("wall"),
                Surface.Input("upper", tooltip="The upper half, or the whole wall if nothing is connected to lower."),
                Surface.Input("lower", optional=True, tooltip="The lower half: tiles, oil paint, wood."),
                Surface.Input("under", optional=True, tooltip="What shows where plaster or tiles have fallen off: bricks, concrete."),
                Stickers.Input("stickers", optional=True, tooltip="Cracks, stains, posters: spread over the baked wall."),
                Surface.Input("door_material", optional=True, tooltip="For the door leaves instead of paint, for example wood."),
                IO.Float.Input("lower_height_m", default=1.5, min=0., max=10., step=.05, tooltip="Where the lower material ends. Hospitals and schools 1.50, bathrooms 2.10, wood panelling 0.90. Tiles end at a whole row."),
                IO.Float.Input("upper_broken", default=.12, min=0., max=.9, step=.01, tooltip="How much of the upper material has fallen off. 0 = none, 0.1 = old, 0.3 = ruin."),
                IO.Float.Input("lower_broken", default=.08, min=0., max=.9, step=.01, tooltip="How much of the lower material has fallen off. Tiles fall off one by one."),
                IO.Float.Input("dirt", default=.4, min=0., max=1., step=.05, tooltip="Dirt at the floor, in the joints and under the window. 0 = clean."),
                IO.Int.Input("sticker_count", default=4, min=0, max=60, tooltip="How many stickers are on one side of the wall."),
                IO.String.Input("line_colour", default="", tooltip="A painted line where the two materials meet: #3f6b5c or green. Empty = none."),
                IO.String.Input("paint_colour", default="#dcdad0", tooltip="Colour of doors, frames, skirting and rail: #8fa39a, or a name such as white or brown."),
                IO.Float.Input("skirting_cm", default=0., min=0., max=40., step=1., tooltip="Height of the skirting board. Usual: 6 to 10. 0 = none."),
                IO.Boolean.Input("crash_rail", default=False, tooltip="A wide rail at 90 cm, as in hospitals."),
                IO.Combo.Input("textures", options=TEXTURES, tooltip="baked: every stain is unique, best for a wall you see up close.\nseparate: small repeating materials you can use on many walls; without dirt, broken places and stickers (paint those with decals in the engine)."),
                IO.Combo.Input("pixels_per_m", options=["256", "512", "1024", "2048"], default="1024", tooltip="Sharpness of the baked picture. 512 for far walls, 1024 for a first-person game."),
                IO.Combo.Input("back", options=BACKS, tooltip="The other side of the wall."),
                IO.Int.Input("seed", default=1, min=0, max=0xffffffffffffffff, control_after_generate=True, tooltip="Another number = other broken places and stains."),
                IO.String.Input("name", default="wall", tooltip="Name of the folder in output\\3d."),
                IO.Combo.Input("engine", options=run.ENGINES, default=run.ENGINES[2], tooltip="Unreal: GLB, and an FBX for every part with collision.\nUnity: a folder for Tools > Local AI > Import."),
            ],
            outputs=[IO.File3DAny.Output(display_name="model_3d"), IO.Image.Output(display_name="front"), IO.String.Output(display_name="folder")],
            hidden=[IO.Hidden.unique_id],
        )

    @classmethod
    def execute(cls, wall, upper, lower_height_m, upper_broken, lower_broken, dirt, sticker_count, line_colour, paint_colour, skirting_cm, crash_rail, textures, pixels_per_m, back, seed, name,
                engine, lower=None, under=None, stickers=None, door_material=None):
        blender()                                                       # say it now and not after two minutes
        wt.colour_of(paint_colour)
        if line_colour.strip():
            wt.colour_of(line_colour)
        seed, baked = seed % 2 ** 31, textures == TEXTURES[0]
        split = min(lower_height_m, wall["height"]) if lower else 0.
        if split and lower["row"]:
            split = min(max(round(split / lower["row"]), 1) * lower["row"], wall["height"])
        pixel = max(1 / int(pixels_per_m), max(wall["width"], wall["height"]) / 8192)
        bar = comfy.utils.ProgressBar(100)

        painted = wt.paint(paint_colour, dirt * .8, seed + 20)
        maps, metres = {"Paint": painted, "Metal": wt.steel(dirt), "Leaf": painted}, {}
        for key, thing in {**wall["materials"], **({"Leaf": door_material} if door_material else {})}.items():
            maps[key], metres[key] = thing["maps"], thing["metres"]
        if baked:
            def side(mirrored):
                plain = mirrored and back == BACKS[1]
                return wt.paint_wall(wall, upper, None if plain else lower, None if plain else under, () if plain else stickers or (), split, line_colour.strip(),
                                     upper_broken, lower_broken, dirt, sticker_count, pixel * (2 if plain else 1), seed + 100 * mirrored, mirrored)
            with ThreadPoolExecutor(2) as pool:
                maps["Front"], maps["Back"] = pool.map(side, (False, True))
            front = maps["Front"]["BC"]
            for key in ("Front", "Back"):                               # engines want powers of two
                maps[key] = {k: cls.power_of_two(a) for k, a in maps[key].items()}
            maps["Edge"] = {k: a[:, :, 0] if k == "H" else a for k, a in
                            ((k, tt.resize(a.reshape(*a.shape[:2], -1), 1024)) for k, a in upper["maps"].items() if k in ("BC", "N", "ORM", "H"))}
            metres["Edge"] = upper["metres"]
            tiles = None
        else:
            maps["Upper"], tiles = upper["maps"], {"Upper": upper["metres"]}
            if lower:
                maps["Lower"], tiles["Lower"] = lower["maps"], lower["metres"]
            front = upper["maps"]["BC"]
        bar.update_absolute(60, 100)

        parts = wt.parts_of(wall, split, tiles, skirting_cm / 100, .9 if crash_rail else 0.)
        used = sorted({m for p in parts for m in p.m})
        name, folder = numbered(os.path.join(folder_paths.get_output_directory(), "3d"), safe(name) or "wall")
        targets = [t for t in ("Unreal", "Unity") if t in engine]
        place = {"Unreal": os.path.join(folder, "textures"), "Unity": os.path.join(folder, "Unity", "textures"), "GLB": os.path.join(folder_paths.get_temp_directory(), "gamedev3d_walls", name)}
        writing, paths = [], {m: {} for m in used}
        for target in [*targets, "GLB"]:
            os.makedirs(place[target], exist_ok=True)
            for m in used:
                if m == "Glass":
                    continue
                files = files_of(maps[m], target)
                if target == "GLB" and "Unreal" not in targets:         # the GLB needs these two as well
                    files.update({k: v for k, v in files_of(maps[m], "Unreal").items() if k in ("BC", "ORM")})
                for kind, picture in files.items():
                    path = os.path.join(place[target], f"T_{name}_{m}_{kind}.png")
                    writing.append((picture, path))
                    if target != "Unity":
                        paths[m][kind] = path
        write_files(writing)
        bar.update_absolute(80, 100)

        data, listed = {}, []
        for p in parts:
            own = sorted(set(p.m))
            scale = np.repeat([1 / metres.get(m, 1.) for m in p.m], 4)[:, None]
            data.update({p.name + ".v": np.array(p.v, float), p.name + ".uv": np.array(p.uv, float) * scale, p.name + ".m": np.array([own.index(m) for m in p.m]), p.name + ".box": np.array(p.b)})
            listed.append({"name": p.name, "at": p.at, "turn": p.turn, "bevel": p.bevel, "materials": [f"M_{name}_{m}" for m in own]})
        everything = [p.name for p in parts]
        outputs = [{"file": os.path.join(folder, f"{name}.glb"), "engine": "Unreal", "parts": everything}]
        if "Unreal" in targets:
            outputs += [{"file": os.path.join(folder, "parts", f"SM_{name}_{p}.fbx"), "engine": "Unreal", "parts": [p]} for p in everything]
        if "Unity" in targets:
            outputs.append({"file": os.path.join(folder, "Unity", f"{name}.fbx"), "engine": "Unity", "parts": everything})
        arrays, job = run.temp("wall.npz"), run.temp("wall.json")
        np.savez(arrays, **data)
        with open(job, "w", encoding="utf-8") as f:
            json.dump({"parts": arrays, "list": listed, "materials": {f"M_{name}_{m}": paths[m] for m in used}, "outputs": outputs, "boxes": wt.solid_boxes(wall)}, f)
        run.worker(None, model="Blender", program=[blender(), "-b", "--factory-startup", "--python-exit-code", "3", "-P", os.path.join(run.HERE, "workers", "blender_walls.py"), "--", job])
        for o in outputs:
            if not os.path.exists(o["file"]):
                raise RuntimeError(f"Blender did not write {o['file']}")
        if "Unity" in targets:
            with open(os.path.join(folder, "Unity", "model.json"), "w", encoding="utf-8") as f:
                json.dump({"name": name, "person": False, "skeleton": False, "root_motion": False, "loop": False, "motions": [], "materials": used}, f, indent=2)
        with open(os.path.join(folder, "wall.json"), "w", encoding="utf-8") as f:
            json.dump({**{k: v for k, v in wall.items() if k != "materials"}, "lower_height": split, "parts": listed}, f, indent=2)
        bar.update_absolute(100, 100)
        text = f"output\\3d\\{name}\n{len(parts)} parts, {sum(len(p.m) for p in parts) * 2} triangles before the edges are rounded"
        if lower:
            text += f"\nlower material up to {split:.2f} m"
        show(cls, text)
        print("[gamedev3d] " + text.replace("\n", " -> "))
        small = to_image(front)
        small.thumbnail((2048, 2048), Image.LANCZOS)
        return IO.NodeOutput(Types.File3D(outputs[0]["file"], "glb"), to_tensor(small), folder)

    @staticmethod
    def power_of_two(a):
        high, wide = (min(2 ** round(np.log2(n)), 8192) for n in a.shape[:2])
        if (high, wide) == a.shape[:2]:
            return a
        channels = [np.asarray(Image.fromarray(c).resize((wide, high), Image.LANCZOS)) for c in np.moveaxis(a.reshape(*a.shape[:2], -1), -1, 0)]
        return np.stack(channels, -1).reshape(high, wide, *a.shape[2:]).clip(0, 1)


class SaveTextures(IO.ComfyNode):
    @classmethod
    def define_schema(cls):
        return IO.Schema(
            node_id="GameDev3DSaveTextures", display_name="Save Materials and Stickers", category=CATEGORY, is_output_node=True,
            description="Writes a material or stickers as texture files for Unreal (unreal-import.py) and Unity (Tools > Local AI > Import), to paint and build with them there.",
            inputs=[
                Surface.Input("material", optional=True),
                Stickers.Input("stickers", optional=True),
                IO.String.Input("name", default="", tooltip="Empty = the first words of the text."),
                IO.Combo.Input("engine", options=run.ENGINES, default=run.ENGINES[2], tooltip="Which game engine the files are for."),
            ],
            outputs=[IO.String.Output(display_name="folder")],
            hidden=[IO.Hidden.unique_id],
        )

    @classmethod
    def execute(cls, name, engine, material=None, stickers=None):
        root = os.path.join(folder_paths.get_output_directory(), "textures")
        things = ([(material, material["kind"], material["area"])] if material else []) + [(s, "decal", 1) for s in stickers or []]
        if not things:
            raise ValueError("Connect a material or stickers.")
        writing, made = [], []
        for thing, kind, area in things:
            words = name if name.strip() else " ".join(thing["words"].split()[:4])
            base = "".join(w[:1].upper() + w[1:] for w in re.findall(r"[A-Za-z0-9]+", words)) or "Texture"
            own, i = base, 2
            while os.path.exists(os.path.join(root, own)):
                own, i = f"{base}{i}", i + 1
            os.makedirs(os.path.join(root, own))
            made.append(own)
            info = {"name": own, "kind": kind, "area": area, "metres": thing["metres"]}
            for target in ("Unreal", "Unity"):
                if target not in engine:
                    continue
                place = os.path.join(root, own, target)
                os.makedirs(place)
                writing += [(p, os.path.join(place, f"T_{own}_{k}.png")) for k, p in files_of(thing["maps"], target).items()]
                with open(os.path.join(place, "surface.json") if target == "Unity" else os.path.join(root, own, "set.json"), "w", encoding="utf-8") as f:
                    json.dump(info, f, indent=2)
        write_files(writing)
        show(cls, "\n".join(f"output\\textures\\{m}" for m in made))
        return IO.NodeOutput(root)


NODES = [SurfaceFromText, LayTiles, DecalsFromText, JoineryFromText, WallPlan, WallFinish, SaveTextures]
