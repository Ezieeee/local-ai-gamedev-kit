"""Walls with doors and windows in real sizes: the plan, the shapes and the painted surface. Only NumPy and Pillow; metres, x right, y up, z to the viewer.

A plan is a dict: width, height, thick, openings [{kind: door | window | hole, x: left edge, y: sill, w, h}], and what the doors and windows look like. An opening can have a top: straight, round, flat arch or pointed; h reaches to its highest point."""
import re

import numpy as np
from PIL import Image, ImageColor, ImageDraw

try:
    from . import texture_tools as tt
except ImportError:
    import texture_tools as tt

# The hole in the wall: width, height (and the sill of a window). 75, 90 and 100 x 210 are the usual doors in Europe.
DOORS = {"bathroom 75 x 210": (.75, 2.1), "room 90 x 210": (.9, 2.1), "entrance 100 x 210": (1., 2.1), "hospital bed 130 x 210": (1.3, 2.1),
         "double 160 x 210": (1.6, 2.1), "double 180 x 210": (1.8, 2.1)}
WINDOWS = {"bathroom 60 x 60": (.6, .6, 1.5), "small 90 x 120": (.9, 1.2, .9), "room 120 x 120": (1.2, 1.2, .9), "room 120 x 150": (1.2, 1.5, .9),
           "large 150 x 150": (1.5, 1.5, .9), "wide 180 x 150": (1.8, 1.5, .9), "wide 210 x 150": (2.1, 1.5, .9)}
WALLS = {"10 cm (partition)": .1, "12 cm (partition)": .12, "25 cm": .25, "30 cm (outer wall)": .3, "38 cm (old brick wall)": .38}
LAYOUTS = {"door + window": ["door", "window"], "door": ["door"], "window": ["window"], "two windows": ["window", "window"],
           "door between two windows": ["window", "door", "window"], "no opening": [], "as written below": None}
DOOR_LOOKS = ["panels (home)", "flat", "hospital (glass strip, steel plate)", "glass", "planks with iron straps"]
TOPS = ["straight", "round arch", "flat arch", "pointed arch"]
WINDOW_LOOKS = ["two sashes", "one sash", "old, small panes", "fixed glass"]
EXAMPLE = "door 90x210 at 0.5\nwindow 120x150 at 2.2 sill 90 round arch"
JAMB, LEAF, CASING = .045, .04, .07                                     # frame of a door, thickness of its leaf, the trim around it


class Arch:
    """The upper edge of an opening w wide and h high, x from its middle. Everything that follows it (frame, leaf, glass) is the same curve, d further in."""
    def __init__(self, top, w, h):
        self.top, self.w, self.h, half = top, w, h, w / 2
        self.rise = {"straight": 0., "round arch": half, "flat arch": w / 6, "pointed arch": w * .75}[top]
        self.spring = h - self.rise                                     # where the curve begins
        if self.rise:                                                   # pointed: two circles that cross in the middle
            self.r = (half ** 2 + self.rise ** 2) / (2 * self.rise) if top != "pointed arch" else (half ** 2 + self.rise ** 2) / w
            self.cx, self.cy = (0., h - self.r) if top != "pointed arch" else (self.r - half, self.spring)

    @classmethod
    def of(cls, o):
        return cls(o.get("top", TOPS[0]), o["w"], o["h"])

    def y(self, x, d=0.):
        if not self.rise:
            return self.h - d
        away = abs(x) + self.cx
        return self.cy + max((self.r - d) ** 2 - away ** 2, 0.) ** .5

    def steps(self, d=0., count=24):
        """Where the curve is cut into straight pieces, from left to right; closer together where it is steep."""
        half = self.w / 2 - d
        return [-half, half] if not self.rise else [-half * np.cos(np.pi * i / count) for i in range(count + 1)]


def two_leaves(plan, o):
    return plan.get("leaves") == 2 or not plan.get("leaves") and o["w"] >= 1.5


# ---------------------------------------------------------------- the plan
def read_openings(text):
    """One line = one opening: "window 120x150 at 2.2 sill 90". Sizes in cm, "at" = its left edge in metres from the left end of the wall."""
    found = []
    for line in text.splitlines():
        line = line.strip().lower().replace(",", ".")
        if not line or line.startswith("#"):
            continue
        m = re.match(r"(door|window|hole|ajt[oó]|ablak|ny[ií]l[aá]s)\s+(\d+)\s*[x×*]\s*(\d+)\s+(?:at\s+)?([\d.]+)\s*m?(?:\s+(?:sill|parapet)\s+(\d+))?(?:\s+(straight|round arch|flat arch|pointed arch))?$", line)
        if not m:
            raise ValueError(f"This line was not understood: {line}\nWrite it like this:\n{EXAMPLE}")
        kind = {"d": "door", "w": "window", "h": "hole", "n": "hole"}.get(m[1][0]) or ("window" if m[1] == "ablak" else "door")
        sill = int(m[5]) / 100 if m[5] else .9 if kind == "window" else 0.
        found.append({"kind": kind, "w": int(m[2]) / 100, "h": int(m[3]) / 100, "x": float(m[4]), "y": sill if kind != "door" else 0., "top": m[6] or TOPS[0]})
    if not found:
        raise ValueError(f"Write at least one opening, for example:\n{EXAMPLE}")
    return found


def make_plan(width, height, thick, layout, door, window, text="", door_look=DOOR_LOOKS[0], window_look=WINDOW_LOOKS[0], door_open=0., fill=True,
              door_top=TOPS[0], window_top=TOPS[0], leaves=0):
    """door: (width, height), window: (width, height[, sill])"""
    d, w = door, (*window, .9)
    kinds = LAYOUTS[layout]
    if kinds is None:
        openings = read_openings(text)
    else:                                                               # the same space left, right and between them
        sizes = [d[0] if k == "door" else w[0] for k in kinds]
        gap = (width - sum(sizes)) / (len(sizes) + 1)
        if kinds and gap < .12:
            raise ValueError(f"These openings need a wall of at least {sum(sizes) + .12 * (len(sizes) + 1):.2f} m. Make the wall wider or choose smaller ones.")
        openings, x = [], gap
        for k, s in zip(kinds, sizes):
            top, h = (door_top, d[1]) if k == "door" else (window_top, w[1])
            if k == "door" and top != TOPS[0]:                          # the arch comes on top, else one would hit the head at the side
                h = round(max(h, 1.9 + Arch(top, s, h).rise), 3)
            openings.append({"kind": k, "x": round(x, 3), "y": 0. if k == "door" else w[2], "w": s, "h": h, "top": top})
            x += s + gap
    openings.sort(key=lambda o: o["x"])
    end = 0
    for o in openings:
        what = f"{o['kind']} {o['w'] * 100:.0f} x {o['h'] * 100:.0f} cm"
        if o["x"] < .05 or o["x"] + o["w"] > width - .05:
            raise ValueError(f"The {what} does not fit: it ends at {o['x'] + o['w']:.2f} m and the wall is {width:.2f} m wide.")
        if o["x"] < end + .05:
            raise ValueError(f"The {what} at {o['x']:.2f} m runs into the opening beside it.")
        if o["y"] + o["h"] > height - .05:
            raise ValueError(f"The {what} reaches {o['y'] + o['h']:.2f} m, the wall is only {height:.2f} m high.")
        if o["w"] < .3 or o["h"] < .3 or o["kind"] == "door" and o["h"] < 1.2:
            raise ValueError(f"The {what} is too small. Sizes are in cm, for example 90x210.")
        if Arch.of(o).spring < (1.2 if o["kind"] == "door" else .15):
            raise ValueError(f"The {what} is too low for a {o['top']}. Make it higher or narrower, or choose another top.")
        end = o["x"] + o["w"]
    return {"width": width, "height": height, "thick": thick, "openings": openings, "door_look": door_look, "window_look": window_look,
            "door_open": door_open, "fill": fill, "leaves": leaves}


def report(plan, person):
    """Sizes in words, and whether a character of this height gets through."""
    out = [f"wall {plan['width']:.2f} x {plan['height']:.2f} m, {plan['thick'] * 100:.0f} cm thick"]
    for o in plan["openings"]:
        line = f"{o['kind']} {o['w'] * 100:.0f} x {o['h'] * 100:.0f} cm at {o['x']:.2f} m"
        if o["top"] != TOPS[0]:
            line += f", {o['top']}"
        if o["y"] > .3:
            line += f", sill {o['y'] * 100:.0f} cm"
        else:                                                           # the frame takes some of the hole
            framed = plan["fill"] and o["kind"] == "door"
            w = o["w"] - 2 * JAMB if framed else o["w"]
            h = Arch.of(o).y(min(.2, w / 2 - .01), JAMB if framed else 0.)                        # beside the middle, where the head still has to fit
            line += f", free {w * 100:.0f} x {h * 100:.0f} cm"
            if h < person + .05:
                line += f" - TOO LOW for a character of {person:.2f} m"
            elif w < .4 * person:                                       # Unreal's capsule is 68 cm wide for a character of 1.8 m
                line += f" - NARROW for a character of {person:.2f} m"
        out.append(line)
    return "\n".join(out)


def drawing(plan, person, scale=220):
    """The plan seen from the front with its sizes in cm, and a person beside it."""
    W, H, m = plan["width"], plan["height"], 150
    image = Image.new("RGB", (int((W + person * .5 + .3) * scale) + 2 * m, int(H * scale) + 2 * m), (30, 42, 56))
    pen, floor = ImageDraw.Draw(image), m + H * scale
    line, soft, faint, skin = (235, 240, 245), (130, 155, 180), (44, 60, 78), (240, 170, 80)

    def X(x):
        return m + x * scale

    def Y(y):
        return floor - y * scale

    def note(x, y, text, anchor="mm"):
        pen.text((x, y), text, fill=line, font_size=20, anchor=anchor)
    for i in range(int(W) + 1):
        pen.line([X(i), Y(0), X(i), Y(H)], fill=faint)
    for i in range(int(H) + 1):
        pen.line([X(0), Y(i), X(W), Y(i)], fill=faint)
    pen.rectangle([X(0), Y(H), X(W), Y(0)], outline=line, width=4)
    pen.line([m / 2, floor, image.width - m / 2, floor], fill=line, width=3)
    for o in plan["openings"]:
        a, b, c, d = X(o["x"]), Y(o["y"] + o["h"]), X(o["x"] + o["w"]), Y(o["y"])
        curve = Arch.of(o)
        outline = [(a, d), *((X(o["x"] + o["w"] / 2 + x), Y(o["y"] + curve.y(x))) for x in curve.steps()), (c, d)]
        pen.polygon(outline, fill=(52, 74, 98))
        pen.line([*outline, outline[0]], fill=line, width=3)
        if o["kind"] == "door":
            e, two = Y(o["y"] + curve.spring), two_leaves(plan, o)      # points to the hinges
            middle = (a + c) / 2
            pen.line([middle if two else c, e, a, (e + d) / 2, middle if two else c, d], fill=soft, width=2)
            if two:
                pen.line([middle, e, c, (e + d) / 2, middle, d], fill=soft, width=2)
                pen.line([middle, b, middle, d], fill=soft, width=2)
        elif o["kind"] == "window":
            e = Y(o["y"] + curve.spring)
            pen.line([a, e, c, d], fill=soft, width=2)
            pen.line([a, d, c, e], fill=soft, width=2)
        if o["y"] > .2:
            note((a + c) / 2, (d + floor) / 2, f"{o['y'] * 100:.0f}")
        note((a + c) / 2, b - 16, f"{o['w'] * 100:.0f} x {o['h'] * 100:.0f}")
    edges = sorted({0., W, *(v for o in plan["openings"] for v in (o["x"], o["x"] + o["w"]))})
    for a, b in zip(edges, edges[1:]):
        pen.line([X(a), floor + 40, X(b), floor + 40], fill=soft, width=2)
        for v in (a, b):
            pen.line([X(v), floor + 30, X(v), floor + 50], fill=line, width=2)
        note((X(a) + X(b)) / 2, floor + 62, f"{(b - a) * 100:.0f}")
    note(X(W / 2), floor + 105, f"{W:.2f} m")
    note(X(0) - 14, Y(H / 2), f"{H:.2f} m", "rm")
    x, p = X(W + .15 + person * .25), person
    pen.ellipse([x - .06 * p * scale, Y(p), x + .06 * p * scale, Y(p * .87)], fill=skin)
    pen.rounded_rectangle([x - .13 * p * scale, Y(p * .85), x + .13 * p * scale, Y(p * .47)], 14, fill=skin)
    for s in (-1, 1):
        pen.rounded_rectangle([x + (s * .065 - .05) * p * scale, Y(p * .5), x + (s * .065 + .05) * p * scale, Y(0)], 8, fill=skin)
    note(x, Y(p) - 18, f"{p:.2f} m")
    return image


# ---------------------------------------------------------------- shapes
class Part:
    """One object: quads with a material each. Its origin is the point the engine turns or places it by."""
    def __init__(self, name, at=(0, 0, 0), turn=0., bevel=0.):
        self.name, self.at, self.turn, self.bevel = name, [float(v) for v in at], float(turn), bevel
        self.v, self.uv, self.m, self.b, self.boxes = [], [], [], [], 0             # b: which box a quad belongs to

    def quad(self, corners, uv, material):
        self.v += corners
        self.uv += uv
        self.m.append(material)
        self.b.append(self.boxes)

    def box(self, x0, x1, y0, y1, z0, z1, material, skip=""):
        """UV in metres; the grain runs along the longer side. skip: a face nobody can see."""
        x, y, z = sorted((x0, x1)), sorted((y0, y1)), sorted((z0, z1))
        for name, axes, corners in (("front", (0, 1), ((0, 0, 1), (1, 0, 1), (1, 1, 1), (0, 1, 1))), ("back", (0, 1), ((1, 0, 0), (0, 0, 0), (0, 1, 0), (1, 1, 0))),
                                    ("right", (2, 1), ((1, 0, 1), (1, 0, 0), (1, 1, 0), (1, 1, 1))), ("left", (2, 1), ((0, 0, 0), (0, 0, 1), (0, 1, 1), (0, 1, 0))),
                                    ("top", (0, 2), ((0, 1, 1), (1, 1, 1), (1, 1, 0), (0, 1, 0))), ("bottom", (0, 2), ((0, 0, 0), (1, 0, 0), (1, 0, 1), (0, 0, 1)))):
            if name == skip:
                continue
            p = [(x[a], y[b], z[c]) for a, b, c in corners]
            uv = [(q[axes[0]], q[axes[1]]) for q in p]
            if np.ptp([a for a, _ in uv]) > np.ptp([b for _, b in uv]):
                uv = [(b, a) for a, b in uv]
            self.quad(p, uv, material)
        self.boxes += 1

    def slab(self, outline, z0, z1, material, sides=(1, 1, 1, 1)):
        """Four corners (x, y), counter-clockwise, with a thickness. sides: which of the edges 0-1, 1-2, 2-3, 3-0 one can see."""
        self.quad([(x, y, z1) for x, y in outline], outline, material)
        self.quad([(x, y, z0) for x, y in outline[::-1]], outline[::-1], material)
        for i in range(4):
            (ax, ay), (bx, by) = outline[i], outline[(i + 1) % 4]
            long = float(np.hypot(bx - ax, by - ay))
            if sides[i] and long > 1e-6:
                self.quad([(ax, ay, z0), (bx, by, z0), (bx, by, z1), (ax, ay, z1)], [(0, 0), (0, long), (z1 - z0, long), (z1 - z0, 0)], material)

    def under_curve(self, x0, x1, y0, y1, z0, z1, material, curve, steps):
        """A box that is cut off where it would reach above the curve."""
        (x0, x1), (z0, z1) = sorted((x0, x1)), sorted((z0, z1))
        if min(curve(x) for x in (x0, x1)) >= y1 - 1e-6:                # the curve is highest in the middle
            return self.box(x0, x1, y0, y1, z0, z1, material)
        xs = sorted({x0, x1, *(x for x in steps if x0 + 1e-4 < x < x1 - 1e-4)})
        tops = [max(min(curve(x), y1), y0) for x in xs]
        shown = [i for i in range(len(xs) - 1) if max(tops[i], tops[i + 1]) > y0 + 1e-5]
        for i in shown:
            self.slab([(xs[i], y0), (xs[i + 1], y0), (xs[i + 1], tops[i + 1]), (xs[i], tops[i])], z0, z1, material, (1, i == shown[-1], 1, i == shown[0]))
        self.boxes += 1

    def ring(self, arch, outer, inner, z0, z1, material, low=0., part=0, shift=(0., 0.)):
        """The strip between the curve at outer and at inner, with legs down to low. part: -1 or 1 = only the left or right half."""
        path = []
        for d in (outer, inner):
            xs = arch.steps(d)
            if len(xs) == 2:
                xs = [xs[0], 0., xs[1]]
            path.append([(xs[0], low), *((x, arch.y(x, d)) for x in xs), (xs[-1], low)])
        n = len(path[0]) // 2
        pick = slice(None) if not part else slice(0, n + 1) if part < 0 else slice(n, None)
        a, b = ([(x + shift[0], y + shift[1]) for x, y in p[pick]] for p in path)
        for i in range(len(a) - 1):
            self.slab([a[i], b[i], b[i + 1], a[i + 1]], z0, z1, material, (i == 0, 1, i == len(a) - 2, 1))
        self.boxes += 1


def solid(plan, x, y):
    return not any(o["x"] < x < o["x"] + o["w"] and o["y"] < y < o["y"] + Arch.of(o).y(x - o["x"] - o["w"] / 2) for o in plan["openings"])


def wall_part(plan, split=0., tiles=None):
    """The wall itself. Baked: front and back have one picture each. tiles {"Upper": m, "Lower": m}: repeating materials that
    cover so many metres; the wall is then cut at the height split."""
    W, H, t = plan["width"], plan["height"], plan["thick"] / 2
    part = Part("Wall")
    xs = sorted({0., W, *(round(v, 4) for o in plan["openings"] for v in (o["x"], o["x"] + o["w"]))})
    ys = sorted({0., H, *([split] if tiles and split else []), *(round(v, 4) for o in plan["openings"] for v in (o["y"], o["y"] + o["h"]))})
    for x0, x1 in zip(xs, xs[1:]):
        for y0, y1 in zip(ys, ys[1:]):
            if any(o["x"] < (x0 + x1) / 2 < o["x"] + o["w"] and o["y"] < (y0 + y1) / 2 < o["y"] + o["h"] for o in plan["openings"]):
                continue
            for side in (1, -1):
                a, b = (x0, x1) if side > 0 else (x1, x0)
                corners = [(a, y0, side * t), (b, y0, side * t), (b, y1, side * t), (a, y1, side * t)]
                if tiles:
                    name = "Lower" if split and (y0 + y1) / 2 < split else "Upper"
                    wide = high = tiles[name]
                else:
                    name, wide, high = "Front" if side > 0 else "Back", W, H
                part.quad(corners, [((x if side > 0 else W - x) / wide, y / high) for x, y, _ in corners], name)
    for o in plan["openings"]:                                          # the corners between an arch and the straight wall above it
        curve, middle, top = Arch.of(o), o["x"] + o["w"] / 2, o["y"] + o["h"]
        for x0, x1 in zip(curve.steps(), curve.steps()[1:]) if curve.rise else ():
            y0, y1 = o["y"] + curve.y(x0), o["y"] + curve.y(x1)
            x0, x1 = x0 + middle, x1 + middle
            for side in (1, -1):
                corners = [(x0, y0, side * t), (x1, y1, side * t), (x1, top, side * t), (x0, top, side * t)]
                corners = corners if side > 0 else [corners[i] for i in (1, 0, 3, 2)]
                name = "Upper" if tiles else "Front" if side > 0 else "Back"
                wide, high = (tiles["Upper"],) * 2 if tiles else (W, H)
                part.quad(corners, [((x if side > 0 else W - x) / wide, y / high) for x, y, _ in corners], name)
    edge, k = ("Upper", tiles["Upper"]) if tiles else ("Edge", 1.)

    def strip(corners, length, start=0.):                               # across the thickness; the first two corners are one end
        part.quad(corners, [(0, start / k), (2 * t / k, start / k), (2 * t / k, (start + length) / k), (0, (start + length) / k)], edge)
    strip([(0, H, t), (0, H, -t), (W, H, -t), (W, H, t)][::-1], W)
    strip([(0, 0, -t), (0, 0, t), (0, H, t), (0, H, -t)], H)
    strip([(W, 0, t), (W, 0, -t), (W, H, -t), (W, H, t)], H)
    for o in plan["openings"]:                                          # the inside of the holes
        curve = Arch.of(o)
        a, b, c, d = o["x"], o["x"] + o["w"], o["y"], o["y"] + curve.spring
        strip([(a, c, t), (a, c, -t), (a, d, -t), (a, d, t)], d - c, c)
        strip([(b, c, -t), (b, c, t), (b, d, t), (b, d, -t)], d - c, c)
        gone = 0.
        for x0, x1 in zip(curve.steps(), curve.steps()[1:]):
            y0, y1 = c + curve.y(x0), c + curve.y(x1)
            x0, x1 = x0 + (a + b) / 2, x1 + (a + b) / 2
            strip([(x0, y0, t), (x0, y0, -t), (x1, y1, -t), (x1, y1, t)], float(np.hypot(x1 - x0, y1 - y0)), gone)
            gone += float(np.hypot(x1 - x0, y1 - y0))
        if c > 0:
            strip([(a, c, -t), (a, c, t), (b, c, t), (b, c, -t)], b - a)
    return part


def solid_boxes(plan):
    """The wall as a few boxes without holes: exact collision, so a character can walk through the door."""
    W, H, t = plan["width"], plan["height"], plan["thick"] / 2
    boxes, x = [], 0.
    for o in plan["openings"]:
        boxes.append((x, o["x"], 0., H, -t, t))
        x = o["x"] + o["w"]
        if o["y"] > 0:
            boxes.append((o["x"], x, 0., o["y"], -t, t))
        curve, xs = Arch.of(o), [o["x"], x]
        if curve.rise:                                                  # steps that follow the arch
            xs = list(np.linspace(o["x"], x, 9))
        for a, b in zip(xs, xs[1:]):
            boxes.append((a, b, o["y"] + max(curve.y(v - o["x"] - o["w"] / 2) for v in (a, b)), H, -t, t))
    return [*boxes, (x, W, 0., H, -t, t)]


def along_wall(plan, y0, y1, deep, name, gap):
    """A strip along both sides of the wall (skirting board, rail) that stops at the openings."""
    t = plan["thick"] / 2
    part, x, pieces = Part(name, bevel=.004), 0., []
    for o in plan["openings"]:
        if o["y"] < y1 + gap and o["y"] + o["h"] > y0:
            pieces.append((x, o["x"] - gap))
            x = o["x"] + o["w"] + gap
    for a, b in [*pieces, (x, plan["width"])]:
        if b - a > .02:
            part.box(a, b, y0, y1, t, t + deep, "Paint", "back")
            part.box(a, b, y0, y1, -t - deep, -t, "Paint", "front")
    return part


def door_parts(plan, o, number):
    """Frame (origin: middle of the threshold) and one or two leaves (origin: the hinge, so the engine only has to turn them)."""
    w, t, look, arch, trim = o["w"], plan["thick"] / 2, plan["door_look"], Arch.of(o), plan.get("door_frame", "Paint")
    frame = Part(f"Door{number}_Frame", (o["x"] + w / 2, 0, 0), bevel=.003)
    frame.ring(arch, 0, JAMB, -t, t, trim)
    frame.ring(arch, -CASING + .02, .02, t, t + .014, trim)
    frame.ring(arch, -CASING + .02, .02, -t - .014, -t, trim)
    stop = t - LEAF - .004                                              # the leaf closes against it
    frame.ring(arch, JAMB, JAMB + .012, stop - .03, stop, trim)

    parts, double, d = [frame], two_leaves(plan, o), JAMB + .003
    free = w - 2 * d
    lw = (free - .004) / 2 if double else free
    for side in ((1, -1) if double else (1,)):                          # 1: the hinges are on the left
        hinge = -side * (w / 2 - d)                                     # from the middle of the opening
        leaf = Part(f"Door{number}_Leaf{'' if side > 0 else 'Right'}", (o["x"] + w / 2 + hinge, .008, t - .002), -side * plan["door_open"], .003)
        steps, lh = [x - hinge for x in arch.steps(d)], arch.h - d - .008

        def curve(x, more=0.):                                          # the upper edge of the leaf, in its own coordinates
            return arch.y(x + hinge, d + more) - .008

        def box(x0, x1, y0, y1, z0, z1, material="Leaf", more=0.):
            leaf.under_curve(side * x0, side * x1, y0, y1, z0, z1, material, lambda x: curve(x, more), steps)
        low = min(curve(0), curve(side * lw)) if arch.rise else lh      # up to here the leaf has its full width
        if look.startswith("flat"):
            box(0, lw, 0, lh, -LEAF, 0)
        elif look.startswith("planks"):
            count = max(round(lw / .14), 2)
            for i in range(count):
                box(i * lw / count + .001, (i + 1) * lw / count - .001, 0, lh, -LEAF + .006, 0)
            for y in (.28, low - .3):
                box(0, lw - .02, y, y + .12, -LEAF, -LEAF + .006)       # a board across the back
                box(-.004, lw * .82, y + .035, y + .085, 0, .006, "Metal")
                for i in range(4):
                    x = .06 + i * lw * .235
                    box(x - .009, x + .009, y + .051, y + .069, .006, .012, "Metal")
        elif look.startswith("hospital"):                               # a narrow glass to see who comes, steel where beds and trolleys hit
            g0, g1, gw = .95, min(1.75, low - .15), min(.2, lw * .3)
            gx = lw - .16 - gw
            box(0, gx, 0, lh, -LEAF, 0)
            box(gx + gw, lw, 0, lh, -LEAF, 0)
            box(gx, gx + gw, 0, g0, -LEAF, 0)
            box(gx, gx + gw, g1, lh, -LEAF, 0)
            box(gx, gx + gw, g0, g1, -.024, -.016, "Glass")
            for z0, z1 in ((0, .004), (-LEAF - .004, -LEAF)):
                box(gx - .02, gx, g0 - .02, g1 + .02, z0, z1, "Metal")
                box(gx + gw, gx + gw + .02, g0 - .02, g1 + .02, z0, z1, "Metal")
                box(gx, gx + gw, g0 - .02, g0, z0, z1, "Metal")
                box(gx, gx + gw, g1, g1 + .02, z0, z1, "Metal")
                box(.03, lw - .03, .03, .38, z0, z1, "Metal")
        else:                                                           # stiles and rails with panels or glass between them
            s = .11 if lw > .5 else .08
            rows = [(.2, .85), (1.0, lh - s)] if look.startswith("panels") else [(.2, lh - s)]
            box(0, s, 0, lh, -LEAF, 0)
            box(lw - s, lw, 0, lh, -LEAF, 0)
            y = 0.
            for r0, r1 in rows:
                box(s, lw - s, y, r0, -LEAF, 0)
                y, last = r1, (r0, r1) == rows[-1]
                more = s if last and arch.rise else 0.                  # the upper field ends under the curved rail
                r1 = lh if more else r1
                if look.startswith("glass"):
                    box(s, lw - s, r0, r1, -.024, -.016, "Glass", more)
                    continue
                box(s, lw - s, r0, r1, -.028, -.012, "Leaf", more)
                for z0, z1 in ((-.012, -.005), (-.035, -.028)):         # the raised field of the panel
                    box(s + .045, lw - s - .045, r0 + .045, r1 - .045, z0, z1, "Leaf", more + .045 if more else 0.)
            if arch.rise:
                rail = [x for x in sorted({0., side * lw, *(v for v in steps if 1e-4 < side * v < lw - 1e-4)})]
                for a, b in zip(rail, rail[1:]):
                    leaf.slab([(a, max(curve(a, s), 0)), (b, max(curve(b, s), 0)), (b, curve(b)), (a, curve(a))], -LEAF + .0005, -.0005, "Leaf", (1, 0, 1, 0))
                leaf.boxes += 1
            else:
                box(s, lw - s, y, lh, -LEAF, 0)
        x = lw - .06                                                    # the handle is at 105 cm
        for out, face in ((1, 0.), (-1, -LEAF)):
            box(x - .02, x + .02, .95, 1.17, face, face + out * .006, "Metal")
            box(x - .01, x + .01, 1.03, 1.05, face + out * .006, face + out * .05, "Metal")
            box(x - .125, x + .012, 1.028, 1.052, face + out * .045, face + out * .06, "Metal")
        for y in (.22, low / 2, low - .25):
            leaf.box(side * -.008, side * .006, y, y + .09, -.004, .012, "Metal")
        parts.append(leaf)
    return parts


def window_parts(plan, o, number):
    """Frame, sashes, glass, inner board and outer sill in one (origin: middle of the lower edge of the hole)."""
    w, h, t, look, arch, trim = o["w"], o["h"], plan["thick"] / 2, plan["window_look"], Arch.of(o), plan.get("window_frame", "Paint")
    part = Part(f"Window{number}", (o["x"] + w / 2, o["y"], 0), bevel=.003)
    a, b, f, low = -w / 2, w / 2, .055, .03
    z1 = min(-t + .11, t - .01)                                         # it sits near the outer side, the back
    z0 = z1 - min(.07, 2 * t - .02)
    middle = (z0 + z1) / 2
    part.ring(arch, 0, f, z0, z1, trim, low)
    part.box(a + f, b - f, low, low + f, z0, z1, trim)
    s = 0. if look.startswith("fixed") else .05
    sashes = 2 if s and not look.startswith("one") and w >= .8 else 1
    each, steps = (w - 2 * f) / sashes, arch.steps(f)

    def box(x0, x1, y0, y1, z0, z1, material, d):
        part.under_curve(x0, x1, y0, y1, z0, z1, material, lambda x: arch.y(x, d), steps)
    if s:
        part.ring(arch, f, f + s, middle - .02, z1 + .012, trim, low + f)
        part.box(a + f + s, b - f - s, low + f, low + f + s, middle - .02, z1 + .012, trim)
        if sashes == 2:                                                 # the two sashes meet
            box(-s, s, low + f + s, h, middle - .02, z1 + .012, trim, f + s)
    for i in range(sashes):
        x0, x1 = a + f + i * each + s, a + f + (i + 1) * each - s
        y0, y1 = low + f + s, h - f - s
        box(x0, x1, y0, y1, middle - .004, middle + .004, "Glass", f + s)
        if look.startswith("old"):
            rows = max(round((y1 - y0) / .4), 1)
            for r in range(1, rows):
                y = y0 + r * (y1 - y0) / rows
                reach = [x for x in np.linspace(x0, x1, 41) if arch.y(x, f + s) > y + .012]
                if reach:
                    part.box(reach[0], reach[-1], y - .012, y + .012, middle - .014, middle + .014, trim)
            if x1 - x0 > .6:
                box((x0 + x1) / 2 - .012, (x0 + x1) / 2 + .012, y0, y1, middle - .0135, middle + .0135, trim, f + s)
    if s:                                                               # the handle
        x = s / 2 if sashes == 2 else b - f - s / 2
        y = min(h / 2, arch.spring * .7)
        part.box(x - .014, x + .014, y - .035, y + .035, z1 + .012, z1 + .02, "Metal")
        part.box(x - .009, x + .009, y - .11, y + .012, z1 + .02, z1 + .034, "Metal")
    part.box(a + .001, b - .001, 0, low, z1 - .02, t, trim, "front")
    part.box(a - .04, b + .04, 0, low, t, t + .04, trim)                # the board reaches out of the wall
    part.box(a + .001, b - .001, .004, low, -t - .04, z1 - .02, "Metal")
    return [part]


def parts_of(plan, split=0., tiles=None, skirting=0., rail=0.):
    parts, gap = [wall_part(plan, split, tiles)], CASING - .02 if plan["fill"] else 0.
    if skirting:
        parts.append(along_wall(plan, 0, skirting, .014, "Skirting", gap))
    if rail:
        parts.append(along_wall(plan, rail - .1, rail + .1, .03, "Rail", gap))
    if plan["fill"]:
        count = {"door": 0, "window": 0}
        for o in plan["openings"]:
            if o["kind"] in count:
                count[o["kind"]] += 1
                parts += (door_parts if o["kind"] == "door" else window_parts)(plan, o, count[o["kind"]])
    return parts


# ---------------------------------------------------------------- the painted surface
def sampled(surface, shape, pixel, seed=None):
    """A repeating material on a wall of shape pixels, its first row at the floor. seed: start somewhere else instead."""
    side = max(int(round(surface["metres"] / pixel)), 8)
    down, right = np.random.default_rng(seed).integers(0, side, 2) if seed is not None else (0, 0)
    place = np.ix_((np.arange(shape[0]) - shape[0] + down) % side, (np.arange(shape[1]) + right) % side)
    out = {}
    for key in ("BC", "N", "ORM", "H"):
        a = surface["maps"][key]
        out[key] = tt.resize(a.reshape(*a.shape[:2], -1), side)[place]
    out["H"] = out["H"][..., 0]
    return out


def joints(line, count):
    """Where the joints between the tiles are, as shares of the width. line: how much every row (or column) stands out."""
    n, found = len(line), []
    for i in np.argsort(-line):
        if all(min(abs(i - k), n - abs(i - k)) > .55 * n / count for k in found):
            found.append(i)
            if len(found) == count:
                break
    return np.sort(np.array([k for k in found if line[k] > .35 * line[found[0]]])) / n


def tiles_gone(surface, shape, pixel, amount, seed):
    """Tiles fall off one by one, not in clouds. None if the material has no tiles."""
    high, wide, size = surface.get("row", 0), surface.get("column", 0), surface["metres"]
    if not high or not wide:
        return None
    light, index = tt.luminance(surface["maps"]["BC"]), []
    for axis, step in enumerate((high, wide)):
        line = light.mean(1 - axis)
        at = joints(np.abs(line - np.median(line)), max(round(size / step), 1))
        place = (np.arange(shape[axis]) - (shape[0] if axis == 0 else 0)) * pixel / size          # sampled() starts the same way
        k = (np.floor(place) * len(at) + np.searchsorted(at, place % 1)).astype(int)
        index.append(k - k.min())
    row, column = index
    n, chance = (row.max() + 1, column.max() + 1), np.random.default_rng(seed)
    cells = .55 * tt.noise((max(n[0], 8), max(n[1], 8)), 4, seed, 1.5)[:n[0], :n[1]] + .45 * chance.random(n)
    rank = np.empty(cells.size)
    rank[np.argsort(cells.ravel())] = (np.arange(cells.size) + .5) / cells.size
    gone = rank.reshape(n)[np.ix_(row, column)] - (1 - amount)
    chip = tt.noise(shape, .25 / pixel, seed + 5, 1.9)                  # some are only broken
    return np.where((gone > -.04) & (gone < .03), chip - .55, gone)


def near_weak_places(plan, shape, pixel):
    """0..1: plaster breaks first at the corners of openings, at the floor and at the ceiling."""
    y, x = (shape[0] - np.arange(shape[0]) - .5) * pixel, (np.arange(shape[1]) + .5) * pixel
    out = np.maximum(np.exp(-y / .25), .6 * np.exp(-(plan["height"] - y) / .2))[:, None] * np.ones(shape[1])[None]
    for o in plan["openings"]:
        for cx in (o["x"], o["x"] + o["w"]):
            top = o["y"] + Arch.of(o).spring
            for cy in (o["y"], top) if o["y"] > 0 else (top,):
                out = np.maximum(out, np.exp(-np.hypot(x[None] - cx, y[:, None] - cy) / .22))
    return out.astype(np.float32)


def stamp(maps, sticker, x, y, pixel, turn, flip):
    """Puts one sticker (decal) on the surface, its middle at x, y pixels."""
    n, shape = max(int(sticker["metres"] / pixel), 8), maps["BC"].shape
    top, left = int(y) - n // 2, int(x) - n // 2
    t0, t1, l0, l1 = max(top, 0), min(top + n, shape[0]), max(left, 0), min(left + n, shape[1])
    if t0 >= t1 or l0 >= l1:
        return
    part, here = (slice(t0 - top, t1 - top), slice(l0 - left, l1 - left)), (slice(t0, t1), slice(l0, l1))

    def ready(a):
        im = Image.fromarray((a * 255 + .5).clip(0, 255).astype(np.uint8)).resize((n, n), Image.LANCZOS)
        return np.asarray((im.transpose(Image.FLIP_LEFT_RIGHT) if flip else im).rotate(turn, Image.BICUBIC), np.float32)[part] / 255
    a, colour = ready(sticker["maps"]["A"])[..., None], ready(sticker["maps"]["BC"])
    maps["BC"][here] = maps["BC"][here] * (1 - a) + colour * a
    rough = maps["ORM"][here]
    rough[..., 1:2] = rough[..., 1:2] * (1 - a) + .85 * a
    rough[..., 2:] *= 1 - a
    maps["ORM"][here] = rough
    dent = np.pad((1 - tt.luminance(colour)) ** 2 * a[..., 0], 2)       # dark parts lie deeper: a crack is a groove
    maps["N"][here] = tt.add_relief(np.pad(maps["N"][here], ((2, 2), (2, 2), (0, 0)), mode="edge"), -dent * min(.004 / pixel, 4.))[2:-2, 2:-2]


def paint_wall(plan, upper, lower=None, under=None, stickers=(), split=1.5, line="", upper_broken=.15, lower_broken=.08, dirt=.4,
               sticker_count=4, pixel=1 / 1024, seed=1, mirrored=False):
    """One whole side of the wall as a picture: two materials, broken places, dirt, and stickers. mirrored: the back, seen from behind."""
    W, H = plan["width"], plan["height"]
    if mirrored:
        plan = {**plan, "openings": [{**o, "x": W - o["x"] - o["w"]} for o in plan["openings"]]}
    shape = (int(round(H / pixel)), int(round(W / pixel)))
    up, along = (shape[0] - np.arange(shape[0]) - .5) * pixel, (np.arange(shape[1]) + .5) * pixel
    ragged = tt.even_spread(.8 * tt.noise(shape, 1.1 / pixel, seed, 2.) + .12 * tt.noise(shape, .12 / pixel, seed + 1, 1.3) + .35 * near_weak_places(plan, shape, pixel))
    maps = sampled(upper, shape, pixel, None if upper.get("row") else seed)
    below = sampled(under, shape, pixel) if under else None
    if under and upper_broken:
        maps = tt.two_layers(maps, below, ragged - (1 - upper_broken), pixel)
    if lower and split:
        front, tiled = sampled(lower, shape, pixel), bool(lower.get("row"))
        if under and lower_broken:
            gone = tiles_gone(lower, shape, pixel, lower_broken, seed + 2)
            front = tt.two_layers(front, below, ragged[::-1, ::-1] - (1 - lower_broken) if gone is None else gone, pixel, .01)
        wave = 0 if tiled else (tt.noise((8, shape[1]), .5 / pixel, seed + 3)[0] - .5)[None] * .006          # a painted edge is never quite straight
        maps = tt.two_layers(front, maps, np.broadcast_to(up[:, None] - split - wave, shape), pixel, .008 if tiled else .0006)
    if line and lower and split:
        on = (tt.smoothstep(.025 - np.abs(up - split - .03), 0, .0025)[:, None] * tt.smoothstep(1 - ragged, 0, .07) * .92)[..., None]
        maps["BC"] = maps["BC"] * (1 - on) + colour_of(line) * on
    if dirt:
        cloud = tt.noise(shape, .8 / pixel, seed + 4, 1.6)
        fall = np.exp(-up / .35)[:, None] * (.35 + .9 * cloud) + .45 * np.exp(-(H - up) / .25)[:, None] * cloud ** 2 + .25 * cloud ** 3
        drips = tt.noise((8, shape[1]), .07 / pixel, seed + 6, 1.1)[0] ** 3
        for o in plan["openings"]:
            if o["y"] > 0:                                              # water runs down from the ends of a window sill
                down = o["y"] - up
                ends = np.exp(-np.minimum(np.abs(along - o["x"]), np.abs(along - o["x"] - o["w"])) / .12) + .25 * ((along > o["x"]) & (along < o["x"] + o["w"]))
                fall = fall + np.where(down > 0, np.exp(-down.clip(0) / .45), 0)[:, None] * (drips * ends)[None] * 1.3
        joints = (1 - maps["ORM"][..., 0]) * 1.2                        # it stays in the joints
        k = (dirt * (fall + joints * dirt)).clip(0, .85).astype(np.float32)[..., None]
        maps["BC"] = maps["BC"] * (1 - k * (1 - np.array([.36, .29, .2], np.float32)))
        maps["ORM"] = maps["ORM"] * (1 - k * [0, 1, 0]) + k * [0, .9, 0]
    maps = {key: np.array(a, np.float32) for key, a in maps.items()}
    chance = np.random.default_rng(seed + 9)
    for i in range(sticker_count if stickers else 0):
        s = stickers[i % len(stickers)]
        for _ in range(40):                                             # not where a hole is
            x, y = chance.uniform(.05, W - .05), chance.uniform(.15, H - .1)
            if all(solid(plan, x + dx * s["metres"] * .25, y + dy * s["metres"] * .25) for dx in (-1, 0, 1) for dy in (-1, 0, 1)):
                break
        stamp(maps, s, x / pixel, (H - y) / pixel, pixel, chance.uniform(-12, 12), chance.random() < .5)
    return {key: a.clip(0, 1) for key, a in maps.items()}


LOOKS = {  # words of an English description -> what is built, the first that fits
    "top": [("pointed arch", r"pointed|gothic|lancet|ogive|csúcsíves"), ("flat arch", r"(flat|slight\w*|shallow|low|segment\w*)[ -]+(arch|curv)\w*|(lapos|enyhe|enyhén) (bolt)?ív\w*"), ("round arch", r"arch|vault|curved top|round(ed)? top|semicirc|roman|boltív|boltoz|íves|félkör"), ("straight", r"straight|rectang|egyenes|szögletes")],
    "door": [(DOOR_LOOKS[4], r"plank|board|castle|medieval|barn|dungeon|rustic|iron (strap|band|fitting)|iron-?bound|cellar|stable|deszka|vasalt|pince|vár\b"), (DOOR_LOOKS[2], r"hospital|clinic|ward|kick ?plate|swing door|operating|kórház"),
             (DOOR_LOOKS[3], r"glass|glazed|üveg"), (DOOR_LOOKS[1], r"flat|smooth|plain|steel|metal|fire door|modern|security|sima|acél|fém|vasajtó"), (DOOR_LOOKS[0], r"panel|home|classic|old|wood|kazettás")],
    "window": [(WINDOW_LOOKS[2], r"small pane|pane|lattice|grid|muntin|old|antique|medieval|church|castle|gothic|divided|kis (osztás|ablakszem)|osztott"), (WINDOW_LOOKS[3], r"fixed|shop|panorama|does not open"), (WINDOW_LOOKS[1], r"single|one[ -]sash|one[ -]wing"),
               (WINDOW_LOOKS[0], r"two|double|casement")],
    "leaves": [(2, r"double|dupla|kétszárny|two[ -](lea|wing|part|panel door)|two-?leaf|french door"), (1, r"single|egyszárny|szimpla|one[ -](leaf|wing)")],
}


def understand(words, kind):
    """What a description says about the form: {top, look, leaves, size}; None = it says nothing."""
    words = words.lower()
    find = lambda table: next((value for value, pattern in LOOKS[table] if re.search(r"\b(" + pattern + ")", words)), None)
    size = re.search(r"(\d{2,3})\s*(?:cm)?\s*(?:x|×|by)\s*(\d{2,3})", words)
    return {"top": find("top"), "look": find(kind), "leaves": find("leaves") if kind == "door" else None, "size": (int(size[1]) / 100, int(size[2]) / 100) if size else None}


BONDS = ["straight rows", "checkerboard (two materials)", "half shifted (bricks)", "boards (joints anywhere)"]


def lay(first, second, under, bond, wide, high, joint, joint_colour, metres, size, uneven=.4, cracked=.1, gone=.02, dirt=.5, wet=0., seed=1):
    """Tiles, bricks or boards laid one by one in their real size, every one with its own piece of the material. All in metres, seamless.
    -> a material like those from text."""
    rows, columns = (2 * max(round(metres / x / 2), 1) if bond != BONDS[0] else max(round(metres / x), 1) for x in (high, wide))
    pixel, chance = metres / size, np.random.default_rng(seed)
    high, wide, shape = metres / rows, metres / columns, (size, size)
    y, x = np.meshgrid(*[(np.arange(size, dtype=np.float32) + .5) * pixel] * 2, indexing="ij")
    row = np.minimum((y / high).astype(int), rows - 1)
    if bond == BONDS[2]:
        x = x + (row % 2) * wide / 2
    elif bond == BONDS[3]:                                              # the boards stand: every column has its joints elsewhere
        row, x, y = np.minimum((x / high).astype(int), rows - 1), y, x
        x = x + (chance.random(rows).astype(np.float32) * metres)[row]
    column = (x / wide).astype(int) % columns
    own = row * columns + column
    count = rows * columns
    u, v = x % wide, y % high                                           # the place inside the tile
    roll = lambda low, up: chance.uniform(low, up, count).astype(np.float32)[own]
    fine, soft = tt.noise(shape, .03 / pixel, seed + 1, 1.2), tt.noise(shape, .3 / pixel, seed + 2, 1.7)

    # the form: an edge that is a little worn, a joint that lies deeper
    edge = np.minimum(np.minimum(u, wide - u), np.minimum(v, high - v)) - joint / 2
    chipped = tt.smoothstep(tt.noise(shape, .05 / pixel, seed + 3, 1.3), .86 - .1 * uneven, 1.) * uneven * .012
    edge = edge - chipped - (fine - .5) * .0012
    tile = tt.smoothstep(edge, -.0006, .0012)
    rounded = .0018 * (1 - tt.smoothstep(edge, 0, .005)) ** 2
    lean = ((u / wide - .5) * roll(-1, 1) + (v / high - .5) * roll(-1, 1) + .6 * roll(-1, 1)) * .0016 * uneven

    # cracks: one line through the tile, with a branch
    turn, bend = roll(0, 2 * np.pi), (tt.noise(shape, .12 / pixel, seed + 4, 1.35) - .5) * .06
    across = (u - wide * roll(.3, .7)) * np.cos(turn) + (v - high * roll(.3, .7)) * np.sin(turn) + bend
    along = (v - high / 2) * np.cos(turn) - (u - wide / 2) * np.sin(turn)
    fork = (across - along * roll(.4, .9)) * .8 + bend * .4
    has, split = roll(0, 1) < cracked, roll(0, 1) < .6
    line = np.where(has, np.minimum(np.abs(across), np.where(split & (along > 0), np.abs(fork), 1.)), 1.)
    crack = (1 - tt.smoothstep(line, .0005, .0016 + .0022 * soft)) * tile
    lean = lean + np.where(has & (across > 0), .0012 * roll(-1, 1), 0)  # one half has sunk
    lost = (roll(0, 1) < gone) | (has & (roll(0, 1) < gone * 2) & (across > 0))
    there = np.where(lost, 0, tile)

    # the materials: every tile shows another piece of the picture
    down, right = chance.integers(0, 1 << 20, count)[own], chance.integers(0, 1 << 20, count)[own]
    turned = bond == BONDS[3]
    here = ((v if not turned else u) / pixel).astype(int), ((u if not turned else v) / pixel).astype(int)

    def piece(surface):
        side = max(int(round(surface["metres"] / pixel)), 8)
        place = (here[0] + down) % side, (here[1] + right) % side
        return {k: tt.resize(surface["maps"][k].reshape(*surface["maps"][k].shape[:2], -1), side)[place] for k in ("BC", "N", "ORM")}
    maps = piece(first)
    if second:
        other = ((row + column) % 2 == 1) if bond == BONDS[1] else roll(0, 1) < .5
        maps = {k: np.where(other[..., None], a, maps[k]) for k, a in piece(second).items()}
    tone = 1 + uneven * .22 * roll(-1, 1)
    colour = maps["BC"] * tone[..., None] * (1 - .35 * uneven * (1 - tt.smoothstep(edge, 0, .012)))[..., None]
    mortar = colour_of(joint_colour) * (.65 + .5 * fine)[..., None]
    bed, bed_rough = mortar * .8, .95
    if under:
        base = sampled(under, shape, pixel, seed)
        bed = np.where(lost[..., None], base["BC"], mortar)
    colour = colour * there[..., None] + bed * (1 - there[..., None])
    colour = colour * (1 - .85 * crack)[..., None]
    depth = np.where(lost, -.006 + .004 * soft, 0) * tile - .0022 * (1 - tile) - rounded - .0015 * crack + lean * there
    rough = maps["ORM"][..., 1] * there + bed_rough * (1 - there)
    metal = maps["ORM"][..., 2] * there

    # dirt in the joints, in the corners and in clouds; then water in the low places
    if dirt:
        grime = (dirt * (.75 * tt.smoothstep(tt.noise(shape, .9 / pixel, seed + 5, 1.5) * .6 + fine * .4, .75 - .45 * dirt, 1.) + .7 * (1 - tt.smoothstep(edge, -.001, .012 + .02 * soft)))).clip(0, .9)
        colour = colour * (1 - grime[..., None]) + np.array([.075, .06, .042], np.float32) * (.6 + .8 * fine)[..., None] * grime[..., None]
        rough = rough * (1 - grime) + (.72 + .2 * fine) * grime
    normal = tt.add_relief(maps["N"] * there[..., None] + np.array([.5, .5, 1.]) * (1 - there[..., None]), tt.blur(depth.astype(np.float32), 1.) / pixel)
    if under:
        normal = np.where((lost & (tile > .5))[..., None], tt.add_relief(base["N"], tt.blur(depth.astype(np.float32), 1.) / pixel), normal)
    if wet:
        low = tt.even_spread(tt.noise(shape, 1.4 / pixel, seed + 6, 2.) - 60 * depth.astype(np.float32).clip(-.004, .004))
        film = tt.smoothstep(low, 1.02 - wet, 1.1 - wet * .9)[..., None]
        damp = tt.smoothstep(low, .8 - wet, 1.1 - wet)[..., None]
        colour = colour * (1 - .45 * damp)
        rough = rough * (1 - .35 * damp[..., 0]) * (1 - film[..., 0]) + .04 * film[..., 0]
        normal = normal * (1 - film) + np.array([.5, .5, 1.]) * film
    normal = normal * 2 - 1
    shadow = (1 - 60 * (tt.blur(depth.astype(np.float32), .006 / pixel) - depth).clip(0, .006)).clip(.35, 1)
    out = {"BC": colour.clip(.01, .94), "N": normal / np.linalg.norm(normal, axis=2, keepdims=True) / 2 + .5, "ORM": np.stack([shadow, rough.clip(.03, 1), metal], 2), "H": ((depth + .008) / .011).clip(0, 1)}
    return {"maps": {k: a.astype(np.float32) for k, a in out.items()}, "metres": metres, "area": 1, "row": float(wide if turned else high), "column": float(high if turned else wide), "words": first["words"], "kind": first["kind"]}


def colour_of(text):
    """#rrggbb or an English colour name -> 0..1"""
    try:
        return np.array(ImageColor.getrgb(text.strip())[:3], np.float32) / 255
    except ValueError:
        raise ValueError(f"This is not a colour: {text}. Write #8fa39a, or an English name such as white, green or brown.")


def brushed(size, across, along, seed):
    """Fine lines, as a brush or a belt leaves them (they run along v)."""
    white = np.fft.rfft2(np.random.default_rng(seed).standard_normal((size, size), np.float32))
    fy, fx = np.fft.fftfreq(size)[:, None] * size, np.fft.rfftfreq(size)[None] * size
    return tt.even_spread(np.fft.irfft2(white * np.exp(-(fy / along) ** 2 - (fx / across) ** 2), (size, size)).astype(np.float32))


def paint(colour, wear, seed=3, size=1024, below=(.42, .33, .25)):
    """Painted wood, one metre large: brush marks and chips. wear 0..1"""
    tone, brush = tt.noise((size, size), size / 3, seed, 1.5), brushed(size, 160, 12, seed)
    chips = tt.even_spread(.6 * tt.noise((size, size), size / 5, seed + 1, 1.5) + .4 * tt.noise((size, size), size / 30, seed + 2, 1.2))
    off = tt.smoothstep(chips, 1.002 - .035 * wear, 1.004 - .035 * wear) if wear else np.zeros_like(tone)
    bc = colour_of(colour) * (.94 + .05 * brush + .05 * tone * (1 + wear))[..., None]
    bc = bc * (1 - off[..., None]) + np.array(below) * (.8 + .3 * brush)[..., None] * off[..., None]
    rough = (.38 + .12 * tone + .25 * wear * tone + .3 * off).clip(0, 1)
    maps = {"BC": bc.clip(0, 1), "N": tt.normal_from(.35 * brush - 1.6 * tt.blur(off, 1.)), "ORM": np.stack([np.ones_like(rough), rough, np.zeros_like(rough)], 2), "H": .8 - .5 * off}
    return {k: v.astype(np.float32) for k, v in maps.items()}


def steel(wear=.3, size=512):
    """Brushed steel for handles and plates."""
    brush, cloud = brushed(size, 200, 6, 5), tt.noise((size, size), size / 3, 8, 1.6)
    maps = {"BC": np.repeat((.6 + .06 * brush - .12 * wear * cloud)[..., None], 3, 2), "N": tt.normal_from(.15 * brush),
            "ORM": np.stack([np.ones_like(brush), .28 + .1 * brush + .3 * wear * cloud, np.ones_like(brush)], 2), "H": np.full_like(brush, .5)}
    return {k: v.astype(np.float32) for k, v in maps.items()}
