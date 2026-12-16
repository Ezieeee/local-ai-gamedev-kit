"""Text -> effect: 1. plan (Qwen3-4B) -> 2. moving picture on black (Z-Image-Turbo + Wan 2.2) -> 3. flipbook, sprites and effect.json for Unreal and Unity."""
import copy
import json
import os

import numpy as np
import torch

import comfy.model_management as mm
import comfy.utils
import folder_paths
from comfy_api.latest import IO

from . import nodes_words, vfx_tools
from .nodes_panel import call, file
from .nodes_words import show
from .run import ENGINES

CATEGORY = "vfx/gamedev"
WAN = "Wan 2.2 5B"
Plan = IO.Custom("GAMEDEV3D_EFFECT")
TIMES = ["auto", "loop (fire, aura, rain)", "once (explosion, hit, spell)"]
GRIDS = {"4 x 4 (16 pictures)": 4, "6 x 6 (36 pictures)": 6, "8 x 8 (64 pictures)": 8}

PLANNER = """You design visual effects (VFX) for games. The user describes an effect in any language. Answer with one JSON object and nothing else.
The effect has a "main" part, a short video on a black background that another model draws, and 1 to 4 "layers" of small particles that the game engine makes itself.

main.video: English, 40 to 70 words: what is seen, its shape and colours and how it MOVES from beginning to end. Only the effect itself, floating in black empty space: no ground, no people, no objects, no camera movement. Never name an object that is not part of the effect. Say the colours exactly; fire and explosions are yellow, orange and dark red, not white, unless the user wants another colour.
main.still: English, 20 to 40 words: the same effect at its most beautiful moment, as a photo on black.
main.blend: "additive" for everything that glows (fire, magic, electricity, light), "alpha" for what does not glow (smoke, dust, steam, splashing water, blood).
main.size: width in metres in the real world. main.on_ground: true if it stands on the floor (campfire, explosion on the ground), false if it floats. main.volume: true for a cloud without a fixed form (fire, smoke, explosion, dust, magic mist), false for a figure with a clear form (portal, ring, shield, rune, slash, lightning, beam).
loop: true if it goes on (fire, aura, steam, portal), false if it happens once (explosion, hit, spell cast). seconds: length of one round (2 to 3 when it is lively like fire, up to 4 when it is calm), or of the whole effect (0.4 to 3). brightness of main: 1 to 2 normally, 3 for blinding light.
main.spin: whole turns in one round, 1 or -1 for round things seen from the front that turn (portal, vortex, magic circle), otherwise 0. Fire, smoke and explosions: always 0.

Each layer: sprite is one of glow, spark, streak, smoke, ring, star, dust, flake. direction is one of up, down, out (along the floor), all (every way), in (to the middle).
burst = how many at once (only when loop is false), rate = how many per second (only when loop is true). start = delay in seconds. life, speed (m/s), size (m) are [from, to].
spread = cone angle in degrees, radius = size of the place they come from in metres. gravity: 9.8 falls like a stone, 0 floats, negative rises. drag slows down. turbulence 0 to 3. grow = size at the end compared to the beginning.
colors = [at birth, at the end]. brightness 1 to 10 for additive, 1 for alpha. opacity 0 to 1. light = a lamp that shines on the surroundings, or null when the effect does not glow.
The colours of layers and light follow the colours the user asks for. Use sizes that belong together, and only layers that make sense for this effect.

Example 1, "campfire":
{"name":"Campfire","loop":true,"seconds":2.7,"main":{"video":"A campfire flame seen straight from the side: tall orange and yellow tongues of fire shoot up fast, flicker wildly, twist, tear apart and vanish in the air, new ones rise from below all the time, bright yellow core, deep orange tips, rapid turbulent motion in real time.","still":"A tall campfire flame, bright yellow core, orange licking tongues, fine detail, isolated on black.","blend":"additive","size":1.2,"on_ground":true,"volume":true,"brightness":1.6},"layers":[{"name":"Embers","sprite":"spark","blend":"additive","direction":"up","rate":14,"life":[1,2.2],"speed":[0.6,1.6],"spread":20,"radius":0.25,"gravity":-0.5,"drag":0.4,"turbulence":1.5,"size":[0.015,0.035],"grow":0.4,"colors":["#ffb050","#ff3000"],"brightness":8},{"name":"Smoke","sprite":"smoke","blend":"alpha","direction":"up","rate":5,"life":[2,3],"speed":[0.6,1],"spread":12,"radius":0.15,"gravity":-0.3,"drag":0.2,"turbulence":0.6,"size":[0.4,0.6],"grow":2.5,"colors":["#3a3633","#1c1b1a"],"brightness":1,"opacity":0.25}],"light":{"color":"#ff8a3c","brightness":4,"radius":6}}

Example 2, "ice spell hits the ground":
{"name":"IceImpact","loop":false,"seconds":1.2,"main":{"video":"A burst of icy magic: a bright white-blue flash in the centre explodes outwards into sharp crystalline shards and swirling frost mist, the shards fly apart, the cold mist spreads, thins out and fades away completely.","still":"An exploding burst of glowing ice blue shards and frost mist around a white core, isolated on black.","blend":"additive","size":3,"on_ground":true,"volume":true,"brightness":1.6},"layers":[{"name":"Shards","sprite":"streak","blend":"additive","direction":"up","burst":40,"life":[0.4,0.9],"speed":[4,9],"spread":65,"radius":0.2,"gravity":9.8,"drag":0.5,"size":[0.04,0.09],"grow":0.3,"colors":["#e8fbff","#3aa0ff"],"brightness":6},{"name":"Shockwave","sprite":"ring","blend":"additive","direction":"all","burst":1,"life":[0.4,0.4],"speed":[0,0],"radius":0,"size":[0.5,0.5],"grow":7,"colors":["#bff0ff","#2060ff"],"brightness":3},{"name":"Frost","sprite":"smoke","blend":"alpha","direction":"out","burst":14,"life":[0.8,1.6],"speed":[0.8,2],"spread":10,"radius":0.4,"drag":2,"size":[0.6,1],"grow":2,"colors":["#cfe9f5","#8fb8cc"],"brightness":1,"opacity":0.35}],"light":{"color":"#7fd0ff","brightness":8,"radius":8}}

Example 3, "big explosion":
{"name":"BigExplosion","loop":false,"seconds":1.8,"main":{"video":"A huge fiery explosion: the fireball of bright yellow and orange flames bursts outwards violently, swells, rolls and boils, then breaks apart into dark orange curls of fire that burn out, grow thin and disappear completely into the black.","still":"A huge round fireball at its peak, blinding yellow-white core, boiling orange flames with dark red edges, crisp turbulent detail, high speed photo, isolated on black.","blend":"additive","size":5,"on_ground":true,"volume":true,"spin":0,"brightness":1.5},"layers":[{"name":"Sparks","sprite":"streak","blend":"additive","direction":"up","burst":70,"life":[0.5,1.3],"speed":[6,14],"spread":75,"radius":0.4,"gravity":9.8,"drag":0.6,"size":[0.04,0.09],"grow":0.3,"colors":["#ffd080","#ff4000"],"brightness":9},{"name":"Smoke","sprite":"smoke","blend":"alpha","direction":"up","burst":16,"start":0.15,"life":[1.6,3],"speed":[1,2.6],"spread":50,"radius":0.9,"gravity":-0.4,"drag":0.8,"turbulence":0.5,"size":[1.2,2],"grow":2,"colors":["#2b2725","#151413"],"brightness":1,"opacity":0.5},{"name":"Shockwave","sprite":"ring","blend":"additive","direction":"all","burst":1,"life":[0.35,0.35],"speed":[0,0],"radius":0,"size":[1,1],"grow":8,"colors":["#ffe0b0","#ff7020"],"brightness":2}],"light":{"color":"#ffa050","brightness":14,"radius":14}}

Example 4, "green portal":
{"name":"GreenPortal","loop":true,"seconds":3,"main":{"video":"A round magic portal seen from the front: thick arms of glowing green energy whirl fast around the dark centre, wisps of light tear off the rim, curl and flicker, waves of light run inwards all the time, rapid swirling motion.","still":"A round magic portal seen from the front, a thick bright ring of swirling emerald energy, fine glowing filaments and wisps around a dark centre, isolated on black.","blend":"additive","size":2.5,"on_ground":false,"volume":false,"spin":1,"brightness":1.8},"layers":[{"name":"Motes","sprite":"spark","blend":"additive","direction":"in","rate":35,"life":[0.7,1.3],"speed":[0.6,1.1],"radius":1.4,"gravity":0,"drag":0,"turbulence":1,"size":[0.03,0.06],"grow":0.3,"colors":["#c0ffd0","#10c050"],"brightness":6}],"light":{"color":"#40ff80","brightness":4,"radius":6}}"""

BLACK = "Isolated visual effect element on a pure solid black background, centered, completely inside the frame with black space on every side, nothing else in the picture. VFX stock footage, high detail."
NOT = ("ground, floor, horizon, landscape, sky, room, wall, person, hand, face, object, text, watermark, logo, frame, border, grey background, lens flare, camera movement, zoom, cut, "
       "static, frozen, blurry, low quality, jpeg artifacts, 色调艳丽，过曝，静态，细节模糊不清，字幕，画面，静止，整体发灰，最差质量，低质量，JPEG压缩残留，静止不动的画面，杂乱的背景")


def summary(plan):
    m = plan["main"]
    text = f"{plan['name']}: {'loop' if plan['loop'] else 'once'}, {plan['seconds']:g} s, {m['size']:g} m, {m['blend']}\n{m['video']}"
    for y in plan["layers"]:
        text += f"\n+ {y['name']} ({y['sprite']}, {y['rate']:g}/s)" if plan["loop"] else f"\n+ {y['name']} ({y['sprite']}, {y['burst']})"
    return text + (f"\n+ light {plan['light']['color']}" if plan["light"] else "")


class Design(IO.ComfyNode):
    @classmethod
    def define_schema(cls):
        return IO.Schema(
            node_id="GameDev3DEffectPlan", display_name="1. Effect Plan", category=CATEGORY,
            description="Write down an effect in your own words. A small language model plans it: the moving picture, the particles around it and the light.",
            inputs=[
                IO.String.Input("text", multiline=True, default="a magic portal, swirling purple energy", tooltip="English or your own language. Colour, size, speed and mood help: \"small blue sparks when a sword hits metal\"."),
                IO.Combo.Input("time", options=TIMES, default=TIMES[0], tooltip="auto: the plan decides. loop: runs until you stop it. once: plays and disappears."),
                IO.Float.Input("size", default=0., min=0., max=30., step=.1, tooltip="Width in metres. 0 = the plan decides."),
                IO.Int.Input("seed", default=1, min=0, max=0xffffffffffffffff, control_after_generate=True, tooltip="Another number = another plan from the same text."),
                IO.String.Input("own_plan", multiline=True, default="", optional=True, advanced=True, tooltip="Paste an effect.json here to change numbers by hand; then the text above is not used."),
            ],
            outputs=[Plan.Output(display_name="effect"), IO.String.Output(display_name="plan")],
            hidden=[IO.Hidden.unique_id],
        )

    @classmethod
    def execute(cls, text, time, size, seed, own_plan=""):
        if own_plan and own_plan.strip():
            try:
                plan = vfx_tools.read_plan(own_plan)
            except ValueError as e:
                raise ValueError(f"The plan is not valid JSON: {e}")
        else:
            if not text.strip():
                raise ValueError("Write down an effect, for example: a magic portal, swirling purple energy")
            clip, plan, hint = nodes_words.language_model(), None, {TIMES[1]: " (it must loop)", TIMES[2]: " (it happens once)"}.get(time, "")
            words = nodes_words.english(clip, text.strip(), seed)
            for attempt in range(3):
                answer = nodes_words.write(clip, PLANNER, words + hint, seed + attempt, length=1600, temperature=.5)
                try:
                    plan = vfx_tools.read_plan(answer)
                    if not isinstance(plan.get("main"), dict) or not plan["main"].get("video"):
                        raise ValueError("no video in the plan")
                    break
                except ValueError as e:
                    print(f"[gamedev3d] effect plan, try {attempt + 1}: {e}")
                    plan = None
            if plan is None:
                raise ValueError("The language model did not give a usable plan. Try another seed or simpler words.")
            plan["main"]["color"] = "#ffffff"                           # the film has its own colours
        if time != TIMES[0]:
            plan["loop"] = time == TIMES[1]
        plan = vfx_tools.clean(plan)
        if size > 0:                                                    # everything grows together
            k = size / plan["main"]["size"]
            plan["main"]["size"] = round(size, 3)
            for y in plan["layers"]:
                for key in ("speed", "size"):
                    y[key] = [round(q * k, 4) for q in y[key]]
                y["lift"] = round(y["lift"] * k, 3)
                y["radius"], y["gravity"] = round(y["radius"] * k, 4), round(y["gravity"] * (k if y["gravity"] < 5 else 1), 4)
            if plan["light"]:
                plan["light"]["radius"] = round(plan["light"]["radius"] * k, 2)
            plan["main"]["cards"] = vfx_tools.cards(plan["main"], plan["loop"], plan["seconds"])
        plan["text"] = text.strip()
        show(cls, summary(plan))
        return IO.NodeOutput(plan, json.dumps(plan, indent=2, ensure_ascii=False))


class Film(IO.ComfyNode):
    @classmethod
    def define_schema(cls):
        return IO.Schema(
            node_id="GameDev3DEffectFilm", display_name="2. Effect Picture", category=CATEGORY,
            description="Draws the main part of the effect and makes it move, on black: Z-Image-Turbo paints its best moment, Wan 2.2 5B the motion.",
            inputs=[
                Plan.Input("effect"),
                IO.Combo.Input("pictures", options=list(GRIDS), default="8 x 8 (64 pictures)", tooltip="How many pictures the animation has. 64 is smooth, 16 is light (mobile)."),
                IO.Combo.Input("detail", options=["512", "704", "960"], default="704", tooltip="Size of the video in pixels. 704 is what the model likes best, 512 is quick, 960 is sharper."),
                IO.Int.Input("seed", default=1, min=0, max=0xffffffffffffffff, control_after_generate=True, tooltip="Another number = another take of the same plan."),
                IO.Boolean.Input("painted_start", default=True, tooltip="On: the film starts from a painted picture, so it is sharper and richer. Off: only from the text, it moves more but looks simpler."),
                IO.Int.Input("steps", default=24, min=8, max=50, advanced=True),
            ],
            outputs=[Plan.Output(display_name="effect"), IO.Image.Output(display_name="film")],
        )

    @classmethod
    def execute(cls, effect, pictures, detail, seed, painted_start, steps):
        main, loop, side = effect["main"], effect["loop"], int(detail)
        count = GRIDS[pictures] ** 2
        need = 64                                                       # the film is always long enough to move well, then pictures are left out
        blend = 16 if loop else 0
        length = (need + blend - 1 + 3) // 4 * 4 + 1
        start = None
        if painted_start:
            start = nodes_words.draw(nodes_words.language_model(), f"{main['still'] or main['video']} {BLACK}", side, side, seed)
            start = vfx_tools.leave_room(start, main["on_ground"], .66 if loop else .55)
        clip = call("CLIPLoader", clip_name=file("text_encoders", "umt5_xxl_fp8_e4m3fn_scaled.safetensors", model=WAN), type="wan", device="default")[0]
        positive = call("CLIPTextEncode", clip=clip, text=f"{main['video']} {BLACK} Static locked camera.")[0]
        negative = call("CLIPTextEncode", clip=clip, text=NOT)[0]
        del clip
        vae = call("VAELoader", vae_name=file("vae", "wan2.2_vae.safetensors", model=WAN))[0]
        latent = call("Wan22ImageToVideoLatent", vae=vae, width=side, height=side, length=length, batch_size=1, start_image=start)[0]
        model = call("UNETLoader", unet_name=file("diffusion_models", "wan2.2_ti2v_5B_fp16.safetensors", model=WAN), weight_dtype="default")[0]
        model = call("ModelSamplingSD3", model=model, shift=8.)[0]
        latent = call("KSampler", model=model, seed=seed, steps=steps, cfg=5., sampler_name="uni_pc", scheduler="simple", positive=positive, negative=negative, latent_image=latent, denoise=1.)[0]
        del model
        film = call("VAEDecode", vae=vae, samples=latent)[0]
        film = film.reshape(-1, *film.shape[-3:])[..., :3].float().cpu()
        mm.soft_empty_cache()
        x = film.numpy()[:need + blend]
        if loop:
            x = vfx_tools.join_ends(x, blend)
        x = x[np.round(np.arange(count) * (len(x) / count)).astype(int).clip(0, len(x) - 1)] if loop else x[np.round(np.linspace(0, len(x) - 1, count)).astype(int)]
        x = torch.from_numpy(np.ascontiguousarray(x))
        if main["spin"] or not loop:
            x = vfx_tools.turn(x, main["spin"], not loop, main["on_ground"])
        return IO.NodeOutput(effect, x)


class Save(IO.ComfyNode):
    @classmethod
    def define_schema(cls):
        return IO.Schema(
            node_id="GameDev3DEffectSave", display_name="3. For Unreal and Unity", category=CATEGORY, is_output_node=True,
            description="Cuts the effect out of the black, puts it on one sheet (flipbook) and writes everything the importers for Unreal and Unity need. Shows a preview of the whole effect.",
            inputs=[
                Plan.Input("effect"),
                IO.Image.Input("film", tooltip="16, 36 or 64 pictures on black. Your own film works too."),
                IO.Combo.Input("sheet_size", options=["1024", "2048", "4096", "8192"], default="4096", tooltip="Width and height of the sheet. 4096 with 8 x 8 = 512 pixels for each picture. Mobile: 2048."),
                IO.String.Input("name", default="", tooltip="Empty = the name from the plan."),
                IO.Combo.Input("engine", options=ENGINES, default=ENGINES[2], tooltip="Unreal: for unreal-vfx.py (Niagara).\nUnity: for the Local AI importer (Particle System).\nUnreal + Unity: a folder for each."),
            ],
            outputs=[IO.Image.Output(display_name="preview"), IO.String.Output(display_name="folder")],
            hidden=[IO.Hidden.unique_id, IO.Hidden.prompt, IO.Hidden.extra_pnginfo],
        )

    @classmethod
    def execute(cls, effect, film, sheet_size, name, engine=ENGINES[2]):
        from PIL import Image
        plan, side = copy.deepcopy(effect), int(round(len(film) ** .5))
        if side * side != len(film):
            raise ValueError(f"The film has {len(film)} pictures. It has to be 16, 36 or 64.")
        base = name = vfx_tools.safe_name(name) if name.strip() else plan["name"]
        root, i = os.path.join(folder_paths.get_output_directory(), "vfx"), 2
        while os.path.exists(os.path.join(root, name)):
            name, i = f"{base}{i}", i + 1
        plan["name"], folder = name, os.path.join(root, name)
        frames = vfx_tools.cut_black(film.cpu().numpy(), loop=plan["loop"])
        if plan["main"]["on_ground"]:
            frames = vfx_tools.stand(frames)
        vfx_tools.match_colours(plan, frames, PLANNER.lower())
        frames = vfx_tools.fill(frames, plan["main"]["on_ground"])
        if frames[..., 3].max() < .05:
            raise ValueError("The film is black, there is nothing to save. Try another seed in box 2.")
        cell = int(sheet_size) // side
        x = torch.from_numpy(np.concatenate([frames[..., :3] * frames[..., 3:], frames[..., 3:]], -1)).movedim(-1, 1)
        x = torch.nn.functional.interpolate(x, size=(cell, cell), mode="bicubic", antialias=True).clamp(0, 1).movedim(1, -1).numpy()
        x[..., :3] = np.where(x[..., 3:] > 1 / 512, x[..., :3] / np.maximum(x[..., 3:], 1 / 512), 1).clip(0, 1)
        to8 = lambda a: (np.clip(a, 0, 1) * 255 + .5).astype(np.uint8)
        picture = Image.fromarray(to8(vfx_tools.sheet(x, side, side)), "RGBA")
        plan["main"].update(sheet=f"T_{name}.png", columns=side, rows=side)
        for target in ("Unreal", "Unity"):
            if target not in engine:
                continue
            place = os.path.join(folder, target)
            os.makedirs(place)
            picture.save(os.path.join(place, f"T_{name}.png"), compress_level=4)
            for kind in sorted({y["sprite"] for y in plan["layers"]}):
                Image.fromarray(vfx_tools.sprite(kind), "RGBA").save(os.path.join(place, f"T_FX_{kind}.png"))
            with open(os.path.join(place, "effect.json"), "w", encoding="utf-8") as f:
                json.dump(plan, f, indent=2, ensure_ascii=False)
        shown = vfx_tools.preview(plan, frames)
        pictures = [Image.fromarray(q) for q in shown]
        pictures[0].save(os.path.join(folder, "preview.webp"), save_all=True, append_images=pictures[1:], duration=42, loop=0, quality=88)
        show(cls, f"output\\vfx\\{name}\n" + summary(plan).split("\n", 1)[0] + "\nUnreal: unreal-vfx.py   Unity: Tools > Local AI > Import")
        return IO.NodeOutput(torch.from_numpy(np.stack(shown)).float() / 255, folder, ui={"images": [{"filename": "preview.webp", "subfolder": f"vfx/{name}", "type": "output"}], "animated": (True,)})


NODES = [Design, Film, Save]
