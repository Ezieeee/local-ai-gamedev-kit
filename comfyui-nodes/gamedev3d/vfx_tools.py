"""What an effect is made of: its plan (effect.json), the small sprites, the flipbook sheet and the preview. No ComfyUI in here."""
import json
import math
import re

import numpy as np

SPRITES = ["glow", "spark", "smoke", "ring", "star", "dust", "flake", "streak"]
DIRECTIONS = ["up", "down", "out", "all", "in"]
BLENDS = ["additive", "alpha"]

# name: (kind, lowest, highest, default). "range" = two numbers, from - to.
LAYER = {
    "burst": ("int", 0, 400, 0), "rate": ("number", 0, 200, 0), "start": ("number", 0, 10, 0),
    "life": ("range", .05, 10, [.5, 1.]), "speed": ("range", 0, 40, [0, .5]), "spread": ("number", 0, 90, 20), "radius": ("number", 0, 10, .1),
    "gravity": ("number", -10, 20, 0), "drag": ("number", 0, 10, .5), "turbulence": ("number", 0, 3, 0),
    "size": ("range", .005, 10, [.05, .1]), "grow": ("number", 0, 8, 1), "brightness": ("number", .05, 20, 2), "opacity": ("number", .02, 1, 1),
}


def number(x, low, high, default):
    try:
        x = float(x)
    except (TypeError, ValueError):
        return default
    return min(max(x, low), high) if math.isfinite(x) else default


def colour(x, default):
    m = re.fullmatch(r"#?([0-9a-fA-F]{6})", str(x).strip())
    return "#" + m[1].lower() if m else default


def safe_name(text, default="Effect"):
    """PascalCase, only letters and numbers: good for both engines."""
    import unicodedata
    text = unicodedata.normalize("NFKD", str(text)).encode("ascii", "ignore").decode()
    words = re.findall(r"[A-Za-z0-9]+", text)
    name = "".join(w[0].upper() + w[1:] for w in words)[:40]
    return (name if name and not name[0].isdigit() else "Fx" + name) if name else default


def cards(main, loop, seconds):
    """Fire, smoke and explosions get depth the way games do it: several pictures over each other, moved, mirrored and at another moment. x right, y up, z back, in metres."""
    if main["volume"]:
        # x, y, z, size, phase (loop), start (once), mirror, angle, brightness
        rows = ([(0, 0, 0, 1, 0, 0, 0, 0, .6), (.15, 0, .1, .78, .37, 0, 1, 0, .4), (-.16, 0, -.1, .68, .71, 0, 0, 0, .35)] if loop else
                [(0, 0, 0, 1, 0, 0, 0, 0, .6), (.14, .05, .12, .8, 0, .05, 1, 25, .4), (-.15, .02, -.12, .72, 0, .1, 0, -30, .35)])
    else:
        rows = [(0, 0, 0, 1, 0, 0, 0, 0, 1)]
    m = main["size"]
    glows = main["blend"] == "additive"                                 # glowing pictures add up, so each one gives a part; covering ones do not
    return [{"x": round(x * m, 3), "y": round(y * m, 3), "z": round(z * m, 3), "size": round(k * m, 3), "phase": phase, "start": round(start * seconds, 3),
             "mirror": bool(mirror), "angle": 0 if main["on_ground"] else angle, "brightness": round(main["brightness"] * (b if glows else 1), 3)}
            for x, y, z, k, phase, start, mirror, angle, b in rows]


def clean(plan):
    """Whatever the language model wrote -> a complete plan with sensible numbers."""
    plan = plan if isinstance(plan, dict) else {}
    out = {"version": 1, "name": safe_name(plan.get("name", "")), "loop": plan.get("loop") in (True, "true", "True", 1)}
    out["seconds"] = round(number(plan.get("seconds"), 1.5 if out["loop"] else .3, 4 if out["loop"] else 5, 2.7 if out["loop"] else 1.5), 2)
    f = plan.get("main") if isinstance(plan.get("main"), dict) else {}
    start = colour(f.get("color"), "#ffffff")
    out["main"] = {
        "video": re.sub(r"\s+", " ", str(f.get("video") or plan.get("video") or "")).strip()[:900],
        "still": re.sub(r"\s+", " ", str(f.get("still") or "")).strip()[:600],
        "blend": f.get("blend") if f.get("blend") in BLENDS else "additive", "size": round(number(f.get("size"), .05, 30, 2), 3),
        "on_ground": f.get("on_ground") in (True, "true", "True", 1), "brightness": round(number(f.get("brightness"), .1, 5, 1.6), 2), "color": start}
    out["main"]["volume"] = f.get("volume") in (True, "true", "True", 1)
    out["main"]["spin"] = 0 if out["main"]["volume"] else int(number(f.get("spin"), -3, 3, 0))
    out["main"]["cards"] = cards(out["main"], out["loop"], out["seconds"])
    out["layers"] = []
    for x in plan.get("layers") if isinstance(plan.get("layers"), list) else []:
        if not isinstance(x, dict) or len(out["layers"]) == 5:
            continue
        y = {"name": safe_name(x.get("name", ""), f"Layer{len(out['layers']) + 1}"), "sprite": x.get("sprite") if x.get("sprite") in SPRITES else "glow",
             "blend": x.get("blend") if x.get("blend") in BLENDS else "additive", "direction": x.get("direction") if x.get("direction") in DIRECTIONS else "all"}
        while any(y["name"] == z["name"] for z in out["layers"]):
            y["name"] += "B"
        for key, (kind, low, high, default) in LAYER.items():
            v = x.get(key)
            if kind == "range":
                v = list(v) if isinstance(v, (list, tuple)) and len(v) else [v, v]
                a, b = (number(q, low, high, d) for q, d in zip((v[0], v[-1]), default))
                y[key] = [round(min(a, b), 3), round(max(a, b), 3)]
            else:
                y[key] = round(number(v, low, high, default), 3)
                if kind == "int":
                    y[key] = int(y[key])
        if out["loop"]:                                                 # in a loop everything flows, a one-time effect only bursts
            y["rate"] = y["rate"] or round(max(y["burst"], 1) / out["seconds"], 2)
            y["burst"], y["start"] = 0, 0
        else:
            y["burst"] = y["burst"] or max(1, int(y["rate"] * out["seconds"] / 2))
            y["rate"], y["start"] = 0, min(y["start"], out["seconds"])
        c = x.get("colors") if isinstance(x.get("colors"), list) and x.get("colors") else [x.get("color")]
        y["colors"] = [colour(c[0], start), colour(c[-1], colour(c[0], start))]
        cloud = y["sprite"] in ("smoke", "dust", "glow") and y["direction"] != "up"
        y["lift"] = round(y["size"][1] * (1 + y["grow"]) / 2 * .42, 3) if cloud and out["main"]["on_ground"] else .03 if y["sprite"] == "ring" and out["main"]["on_ground"] else 0.   # above the floor, else it cuts the cloud
        out["layers"].append(y)
    light = plan.get("light")
    out["light"] = {"color": colour(light.get("color"), start), "brightness": round(number(light.get("brightness"), 0, 20, 3), 2),
                    "radius": round(number(light.get("radius"), .2, 30, 4), 2)} if isinstance(light, dict) and light.get("brightness") != 0 else None
    return out


def read_plan(text):
    """The first JSON object in an answer. Small models like to add a comma or a comment too many."""
    a = text.find("{")
    if a < 0:
        raise ValueError("no plan in the answer")
    depth, inside, end = 0, False, None
    for i in range(a, len(text)):
        c = text[i]
        if c == '"' and text[i - 1] != "\\":
            inside = not inside
        elif not inside and c in "{}":
            depth += 1 if c == "{" else -1
            if depth == 0:
                end = i + 1
                break
    part = text[a:end] if end else text[a:] + "}" * max(depth, 0)
    part = re.sub(r"(?m)//[^\n\"]*$", "", part)
    part = re.sub(r",\s*([}\]])", r"\1", part)
    return json.loads(part)


# ---------------------------------------------------------------- sprites

def _grid(n):
    a = (np.arange(n) + .5) / n * 2 - 1
    x, y = np.meshgrid(a, a)
    return x, y, np.hypot(x, y)


def _noise(n, cells, rng, octaves=5):
    out, gain, total = np.zeros((n, n)), 1., 0.
    for _ in range(octaves):
        g = rng.random((cells + 1, cells + 1))
        p = np.linspace(0, cells, n, endpoint=False)
        i, t = p.astype(int), p % 1
        t = t * t * (3 - 2 * t)
        a = g[i][:, i] * (1 - t) + g[i][:, i + 1] * t
        b = g[i + 1][:, i] * (1 - t) + g[i + 1][:, i + 1] * t
        out += gain * (a * (1 - t[:, None]) + b * t[:, None])
        total, gain, cells = total + gain, gain * .5, cells * 2
    return out / total


def sprite(kind, n=256, seed=8):
    """White picture, its form in the alpha channel -> (n, n, 4) uint8."""
    x, y, r = _grid(n)
    rng = np.random.default_rng(seed)
    edge = np.clip((1 - r) * 4, 0, 1)
    if kind == "spark":
        a = np.exp(-(r * 5) ** 2) + .35 * np.exp(-(r * 2.2) ** 2) * edge
    elif kind == "streak":                                              # long along y, the engines turn it into the direction of flight
        a = np.exp(-(x * 9) ** 2) * np.clip(1 - np.abs(y), 0, 1) ** 1.5
    elif kind == "ring":
        a = np.exp(-((r - .78) / .045) ** 2) + .25 * np.clip(r / .78, 0, 1) ** 6 * (r < .78)
    elif kind == "star":
        a = (np.exp(-np.abs(x) * 26) * np.exp(-np.abs(y) * 4) + np.exp(-np.abs(y) * 26) * np.exp(-np.abs(x) * 4) + np.exp(-(r * 6) ** 2)) * edge
    elif kind == "smoke":
        bend = lambda cells: (_noise(n, cells, rng, 3) - .5) * n * .22
        i, j = np.mgrid[:n, :n]                                         # noise that is bent by other noise curls like smoke and shows no grid
        turn = rng.random() * 6.2832
        u, v = bend(3) + i * np.cos(turn) - j * np.sin(turn), bend(3) + i * np.sin(turn) + j * np.cos(turn)
        w = _noise(3 * n, 13, rng)[(u + n * 1.2).astype(int) % (3 * n), (v + n * 1.2).astype(int) % (3 * n)]
        w = np.clip((w - w.min()) / (w.max() - w.min()), 0, 1)
        a = np.clip(w * 1.25 + .3 - 1.35 * r ** 1.2, 0, 1) ** 1.4 * np.clip((1 - r) * 4, 0, 1)
    elif kind == "dust":
        w = _noise(n, 7, rng)
        a = np.clip((w - .36 - r * .28) * 6, 0, 1) * edge * .9
    elif kind == "flake":                                               # ash, paper, leaf
        t = np.arctan2(y, x)
        a = np.clip((.62 + .16 * np.cos(2 * t) + .06 * np.sin(5 * t + 1) - r) * 22, 0, 1)
    else:
        a = np.exp(-(r * 2.4) ** 2) * edge
    out = np.full((n, n, 4), 255, np.uint8)
    out[..., 3] = (np.clip(a / max(a.max(), 1e-6), 0, 1) * 255 + .5).astype(np.uint8)
    return out


# ---------------------------------------------------------------- flipbook

def leave_room(picture, on_ground, part=.72):
    """Painters like to fill the frame. Smaller, with black around it, the flames have somewhere to go and are not cut off. (1, h, w, 3) torch"""
    import torch
    _, h, w, _ = picture.shape
    x = picture.float()
    rim = torch.cat([x[:, :8].flatten(1, 2), x[:, :, :8].flatten(1, 2), x[:, :, -8:].flatten(1, 2)], 1).amax(-1).median()
    x = ((x - rim) / (1 - rim)).clamp(0, 1)
    u, v = torch.linspace(0, 1, w), torch.linspace(0, 1, h)
    x = x * ((u / .08).clamp(0, 1) * ((1 - u) / .08).clamp(0, 1))[None, None, :, None] * ((v / .1).clamp(0, 1) * ((1 - v) / .04).clamp(0, 1))[None, :, None, None]
    lit = x[0].amax(-1) > .15
    rows, columns = lit.float().mean(1).gt(.01).nonzero().flatten(), lit.float().mean(0).gt(.01).nonzero().flatten()
    used = max(len(rows) and int(rows[-1] - rows[0]) / h, len(columns) and int(columns[-1] - columns[0]) / w, .05)
    scale = min(1., part / used)
    a, b = round(h * scale), round(w * scale)
    small = torch.nn.functional.interpolate(x.movedim(-1, 1), size=(a, b), mode="bicubic", antialias=True).clamp(0, 1).movedim(1, -1)
    out = torch.zeros_like(x)
    top, left = round((h - a) * (.75 if on_ground else .5)), (w - b) // 2
    out[:, top:top + a, left:left + b] = small
    return out


def turn(film, turns, burst, on_ground):
    """Whole turns during the film (a portal), and for a burst: it shoots up at the beginning and keeps growing a little. (t, h, w, 3) torch"""
    import torch
    t = len(film)
    angle = torch.arange(t) / t * 2 * math.pi * turns
    grow = 1 - .5 * torch.exp(-torch.arange(t) / t * 22) - .3 * torch.exp(-torch.arange(t) / t * 3.5) if burst else torch.ones(t)
    pivot = .55 if on_ground else 0.
    c, s = torch.cos(angle) / grow, torch.sin(angle) / grow
    move = torch.stack([torch.stack([c, s, -s * pivot], 1), torch.stack([-s, c, pivot - c * pivot], 1)], 1)
    x = film.movedim(-1, 1)
    return torch.nn.functional.grid_sample(x, torch.nn.functional.affine_grid(move, x.shape, align_corners=False), mode="bicubic", align_corners=False).clamp(0, 1).movedim(1, -1)


def fill(frames, on_ground, most=1.9):
    """The same crop for every picture, so that the effect uses the whole picture: sharper, and its size in metres is right. (t, h, h, 4)"""
    import torch
    h = frames.shape[1]
    seen = frames[..., 3].max(0) > .08
    rows, columns = np.nonzero(seen.mean(1) > .006)[0], np.nonzero(seen.mean(0) > .006)[0]
    if not len(rows) or not len(columns):
        return frames
    middle = (h - 1) / 2
    wide = 2 * max(middle - columns[0], columns[-1] - middle)
    tall = h - rows[0] if on_ground else 2 * max(middle - rows[0], rows[-1] - middle)
    side = int(min(h, max(wide, tall) * 1.08, h))
    side = max(side, int(h / most))
    if side > h * .96:
        return frames
    left, top = (h - side) // 2, h - side if on_ground else (h - side) // 2
    x = frames[:, top:top + side, left:left + side]
    x = torch.from_numpy(np.concatenate([x[..., :3] * x[..., 3:], x[..., 3:]], -1)).movedim(-1, 1)
    x = torch.nn.functional.interpolate(x, size=(h, h), mode="bicubic").clamp(0, 1).movedim(1, -1).numpy()
    x[..., :3] = np.where(x[..., 3:] > 1 / 512, x[..., :3] / np.maximum(x[..., 3:], 1 / 512), 1).clip(0, 1)
    return x


def cut_black(frames, black=None, soft=.06, loop=False):
    """Pictures on black (t, h, w, 3) 0..1 -> straight colour and alpha (t, h, w, 4). colour * alpha is the picture again."""
    x = np.asarray(frames, np.float32)
    t, h, w, _ = x.shape
    if black is None:                                                   # video models do not reach real black: take it from the rim
        b = max(2, h // 40)
        rim = np.concatenate([x[:, :b].reshape(-1, 3), x[:, -b:].reshape(-1, 3), x[:, :, :b].reshape(-1, 3), x[:, :, -b:].reshape(-1, 3)])
        black = float(np.percentile(rim.max(1), 60))
    black = min(black + .015, .25)
    x = np.clip((x - black) / (1 - black), 0, 1)
    a = x.max(-1)
    a = a * np.clip(a / .04, 0, 1)                                      # the last traces of compression noise
    u, v = np.abs((np.arange(w) + .5) / w * 2 - 1), np.abs((np.arange(h) + .5) / h * 2 - 1)
    ramp = lambda q: np.clip((1 - q) / (2 * soft), 0, 1)
    a = a * (ramp(u)[None, :] * ramp(v)[:, None])[None]
    if not loop:                                                        # a one-time effect ends in nothing: it is eaten away from its dark parts, like fire that burns out
        n = max(2, round(t * .42))
        k = np.linspace(0, 1, n + 1)[1:, None, None]
        grain = _noise(max(h, w), 7, np.random.default_rng(3))[:h, :w]
        grain = (grain - grain.min()) / (grain.max() - grain.min())
        left = np.clip((x[-n:].mean(-1) * .5 + grain * .5 - k * .95) / .22 + 1, 0, 1)
        a[-n:] *= left * left * (3 - 2 * left) * (1 - k ** 3)
    rgb = np.where(x.max(-1, keepdims=True) > 1e-4, x / np.maximum(x.max(-1, keepdims=True), 1e-4), 1)
    return np.concatenate([rgb, a[..., None]], -1).astype(np.float32)


def match_colours(plan, frames, examples):
    """The lamp shines in the colour of the film. Particles do too when the language model only copied a colour out of its examples."""
    import colorsys
    c, a = frames[..., :3].reshape(-1, 3)[::7], frames[..., 3].reshape(-1)[::7]
    k = a * (c.max(1) - c.min(1)) + 1e-9                                # the colourful parts say more than the white ones
    mean = (c * k[:, None]).sum(0) / k.sum()
    if k.sum() / max(a.sum(), 1e-6) < .08:                              # white, grey: there is no colour to follow
        return
    for q in plan["main"]["cards"]:                                     # dimmed yellow looks olive: the darker pictures at the sides go towards the film's own strongest colour
        k = min(q["brightness"] / plan["main"]["brightness"], 1)
        q["tint"] = [round(float(k ** (1.4 * (1 - m))), 3) for m in mean / mean.max()]
    hue, strength, _ = colorsys.rgb_to_hsv(*(mean / mean.max()))
    shine = lambda s, v: "#" + "".join(f"{int(q * 255 + .5):02x}" for q in colorsys.hsv_to_rgb(hue, s, v))
    if plan["light"]:
        plan["light"]["color"] = shine(min(strength, .75), 1)
    for y in plan["layers"]:
        h = colorsys.rgb_to_hsv(*(int(y["colors"][1][i:i + 2], 16) / 255 for i in (1, 3, 5)))[0]
        if y["blend"] == "additive" and all(q in examples for q in y["colors"]) and abs((h - hue + .5) % 1 - .5) > .1:
            y["colors"] = [shine(strength * .3, 1), shine(min(1, strength * 1.2), .9)]
        if y["sprite"] == "smoke" and y["blend"] == plan["main"]["blend"] == "alpha" and abs((h - hue + .5) % 1 - .5) < .17:
            y["colors"] = ["#" + "".join(f"{int(min(q * g, 1) * 255 + .5):02x}" for q in mean) for g in (1, .75)]   # wisps of the same cloud, not a second one in another green
            y["opacity"] = min(y["opacity"], .45)


def stand(frames):
    """An effect on the floor: its lowest point goes to the bottom of the picture, and the glow that the painter put on the floor goes away."""
    x = frames.copy()
    t, h, w, _ = x.shape
    rows = np.nonzero((x[..., 3] > .35).mean((0, 2)) > .004)[0]
    if not len(rows):
        return x
    base = int(rows[-1]) + 1
    zone = np.clip((np.arange(h) - (base - h * .16)) / (h * .06), 0, 1)[None, :, None]
    k = np.clip((x[..., 3] - .25) / .35, 0, 1)
    x[..., 3] *= 1 - zone * (1 - k * k * (3 - 2 * k))
    move = int(h * .985) - base
    if move > 0:
        x[:, move:] = x[:, :h - move].copy()
        x[:, :move] = 0
    x[..., 3] *= np.clip((h - .5 - np.arange(h)) / (h * .03), 0, 1)[None, :, None]
    return x


def join_ends(frames, blend):
    """The last pictures melt into the first ones, so that it can run forever."""
    x = np.asarray(frames, np.float32)
    n = len(x) - blend
    out = x[:n].copy()
    k = ((np.arange(blend) + 1) / (blend + 1))[:, None, None, None]
    out[:blend] = x[:blend] * k + x[n:] * (1 - k)
    return out


def sheet(frames, columns, rows):
    """(t, s, s, 4) 0..1 -> one picture, row by row from the top left."""
    t, h, w, c = frames.shape
    assert t == columns * rows
    return frames.reshape(rows, columns, h, w, c).transpose(0, 2, 1, 3, 4).reshape(rows * h, columns * w, c)


# ---------------------------------------------------------------- preview

def rgb(text):
    """sRGB "#rrggbb" -> linear."""
    c = np.array([int(text[i:i + 2], 16) for i in (1, 3, 5)]) / 255
    return np.where(c <= .04045, c / 12.92, ((c + .055) / 1.055) ** 2.4)


def preview(plan, frames, side=480, fps=24, seed=1):
    """A simple picture of the whole effect: the same numbers the engines get. frames: straight colour and alpha -> list of uint8 pictures."""
    from PIL import Image
    main, loop, seconds = plan["main"], plan["loop"], plan["seconds"]
    tail = 0 if loop else min(2., max([y["start"] + y["life"][1] for y in plan["layers"]] + [q["start"] + seconds for q in main["cards"]]) - seconds)
    total = max(4, int(round((seconds + max(tail, 0)) * fps)))
    reach = main["size"] * 1.25
    middle = (.0 if not main["on_ground"] else main["size"] * .42)
    scale = side / reach
    floor = np.linspace(.035, .012, side)[:, None, None] * np.ones((1, side, 1)) * np.array([1., 1.05, 1.25])
    rng, dt = np.random.default_rng(seed), 1 / fps
    made = []
    for y in plan["layers"]:
        s = Image.fromarray(sprite(y["sprite"], 96)[..., 3])
        warm = y["life"][1] if loop else 0                              # a loop is already running when the picture starts
        count = int(y["rate"] * (seconds + warm)) if loop else y["burst"]
        count = min(count, 500)
        born = np.sort(rng.random(count)) * (seconds + warm) - warm if loop else np.full(count, y["start"])
        life = rng.uniform(*y["life"], count)
        z, ang = rng.uniform(-1, 1, count), rng.uniform(0, 2 * np.pi, count)
        ball = np.stack([np.sqrt(1 - z * z) * np.cos(ang), z, np.sqrt(1 - z * z) * np.sin(ang)], 1)
        p = ball * (y["radius"] * rng.random(count) ** (1 / 3))[:, None]
        tilt = np.radians(y["spread"]) * np.sqrt(rng.random(count))
        cone = np.stack([np.sin(tilt) * np.cos(ang), np.cos(tilt), np.sin(tilt) * np.sin(ang)], 1)
        d = {"up": cone, "down": cone * [1, -1, 1], "all": ball, "in": -ball,
             "out": np.stack([np.cos(ang), np.tan(np.radians(min(y["spread"], 60))) * rng.random(count) * .6, np.sin(ang)], 1)}[y["direction"]]
        if y["direction"] == "in":
            p = ball * y["radius"]
        p = p + np.array([0, y["lift"], 0])
        made.append((y, s, born, life, p, d * rng.uniform(*y["speed"], count)[:, None], rng.uniform(*y["size"], count), rng.uniform(0, 360, count), rng.uniform(0, 6.28, (count, 3))))
    out = []
    for i in range(total):
        now = i * dt
        back = floor.copy()

        def put(alpha, cx, cy, colour, additive):
            h, w = alpha.shape[:2]
            x0, y0 = int(round(cx - w / 2)), int(round(cy - h / 2))
            a0, b0, a1, b1 = max(0, -x0), max(0, -y0), min(w, side - x0), min(h, side - y0)
            if a1 <= a0 or b1 <= b0:
                return
            a = alpha[b0:b1, a0:a1]
            a = a[..., None] if a.ndim == 2 else a
            c = colour[b0:b1, a0:a1] if isinstance(colour, np.ndarray) and colour.ndim == 3 else colour
            view = back[y0 + b0:y0 + b1, x0 + a0:x0 + a1]
            view[:] = view + c * a if additive else view * (1 - a) + c * a

        def particles(additive):
            for y, s, born, life, p0, v0, size, turn, phase in made:
                if (y["blend"] == "additive") != additive:
                    continue
                for j in np.nonzero((now >= born) & (now < born + life))[0]:
                    t = now - born[j]
                    k = t / life[j]
                    g = y["drag"]
                    go = (1 - math.exp(-g * t)) / g if g > .01 else t
                    p = p0[j] + v0[j] * go + np.array([0, -y["gravity"], 0]) * (t * t / 2 if g <= .01 else (t - go) / g)
                    p = p + y["turbulence"] * .25 * np.sin(t * 2.3 + phase[j]) * min(t, 1)
                    q = max(2, size[j] * (1 + (y["grow"] - 1) * k) * scale)
                    if q > side * 2:
                        q = side * 2
                    long = 1.
                    angle = turn[j]
                    if y["sprite"] == "streak":
                        v = v0[j] * math.exp(-g * t) + np.array([0, -y["gravity"], 0]) * go
                        angle, long = math.degrees(math.atan2(-v[0], v[1])), 2.5
                    im = s.resize((max(2, int(q)), max(2, int(q * long))), Image.BILINEAR).rotate(angle, Image.BILINEAR, expand=True)
                    fade = min(1, k / .08) * min(1, (1 - k) / .4) * y["opacity"]
                    c = rgb(y["colors"][0]) * (1 - k) + rgb(y["colors"][1]) * k
                    put(np.asarray(im) / 255 * fade, side / 2 + p[0] * scale, side / 2 - (p[1] - middle) * scale, c * (y["brightness"] if additive else min(y["brightness"], 1)), additive)

        particles(False)
        for q in main["cards"]:
            t = now - q["start"]
            if t < 0 or (not loop and t >= seconds):
                continue
            f = frames[int((t / seconds + q["phase"]) * len(frames)) % len(frames)]
            f = f[:, ::-1] if q["mirror"] else f
            n = int(q["size"] * scale)
            im = Image.fromarray((f * 255 + .5).astype(np.uint8), "RGBA").resize((n, n), Image.BILINEAR)
            im = np.asarray(im.rotate(q["angle"], Image.BILINEAR) if q["angle"] else im) / 255
            c = np.where(im[..., :3] <= .04045, im[..., :3] / 12.92, ((im[..., :3] + .055) / 1.055) ** 2.4) * rgb(main["color"]) * q.get("tint", (1, 1, 1))
            up = q["y"] + (q["size"] / 2 if main["on_ground"] else 0) - middle
            put(im[..., 3], side / 2 + q["x"] * scale, side / 2 - up * scale, c * (q["brightness"] if main["blend"] == "additive" else min(q["brightness"], 1)), main["blend"] == "additive")
        particles(True)
        x = back
        x = np.clip(x * (2.51 * x + .03) / (x * (2.43 * x + .59) + .14), 0, 1)     # ACES, so that bright parts go white like in a game
        out.append((np.where(x <= .0031308, x * 12.92, 1.055 * np.power(np.maximum(x, 1e-9), 1 / 2.4) - .055) * 255 + .5).astype(np.uint8))
    return out
