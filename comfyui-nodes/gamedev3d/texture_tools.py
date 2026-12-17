"""Pictures -> PBR maps: seamless, large without visible repetition, two layers, stickers (decals). Only NumPy and Pillow.
Used by texture-maker.py (menu T) and by the wall boxes in ComfyUI, so both make the same materials.

A set of maps is a dict of arrays (0..1): BC color, N normal (DirectX), ORM occlusion + roughness + metallic, H height, and if needed
A opacity, E emissive."""
import numpy as np
from PIL import Image

ROUGHNESS = {"surface": 0.75, "cutout": 0.65, "metal": 0.35, "worn": 0.35, "decal": 0.8}
DEPTH = 0.015  # how deep the relief is, as a share of the width of one picture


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


# ---------------------------------------------------------------- large surfaces without visible repetition
def rhythm(light, axis):
    """Distance of the rows (axis 0) or columns (axis 1) of a pattern in pixels, and how clear it is (0..1). Bricks,
    tiles and planks have one; plaster and earth have not."""
    n = light.shape[axis]
    line = (light - blur(light, n / 12)).mean(1 - axis)
    window = np.hanning(n)
    own = np.fft.irfft(np.abs(np.fft.rfft((line - line.mean()) * window, 2 * n)) ** 2)[:n]
    lost = np.fft.irfft(np.abs(np.fft.rfft(window, 2 * n)) ** 2)[:n]
    own = (own / max(own[0], 1e-9) / (lost / lost[0]).clip(0.05))[:n // 2]
    below = np.nonzero(own < 0)[0]
    if not len(below):
        return 0.0, 0.0
    peaks = [i for i in range(max(below[0], n // 40) + 1, len(own) - 1) if own[i - 1] <= own[i] > own[i + 1]]
    if not peaks or max(own[k] for k in peaks) <= 0:
        return 0.0, 0.0
    first = next(i for i in peaks if own[i] > 0.75 * max(own[k] for k in peaks))
    a, b, c = own[first - 1:first + 2]
    return float(first + (a - c) / (2 * (a - 2 * b + c) - 1e-9)), float(own[first])


def pattern(picture):
    """(height of a row, width of a column) as a share of the picture, 0 = there is no pattern that way."""
    side = min(picture.size)
    light = np.asarray(picture.convert("L").crop((0, 0, side, side)).resize((768, 768), Image.LANCZOS), np.float32) / 255
    found = []
    for axis in (0, 1):
        step, clear = rhythm(light, axis)
        latent = abs(step * side / 768 - 32) < 0.5  # every 32 pixels: a trace of the image model, not a pattern
        found.append(step / 768 if clear > 0.5 and 768 / 40 < step < 768 / 2.1 and not latent else 0.0)
    return tuple(found)


def even_light(rgb):
    """Takes out the light that falls off to one side or to the edges. Parts that are simply another material (a hole
    with bricks) do not count as shadow."""
    n = len(rgb)
    y, x = np.meshgrid(np.linspace(-1, 1, n), np.linspace(-1, 1, n), indexing="ij")
    terms = np.stack([np.ones_like(x), x, y, x * x, y * y, x * y], -1)
    few, light = terms[::8, ::8].reshape(-1, 6), np.log(luminance(rgb[::8, ::8]).clip(0.02)).ravel()
    weight = np.ones_like(light)
    for _ in range(12):
        fit = np.linalg.lstsq(few * weight[:, None], light * weight, rcond=None)[0]
        off = light - few @ fit
        weight = np.sqrt((1 - (off / (4 * np.median(np.abs(off)) + 1e-4)) ** 2).clip(0, 1) ** 2 + 1e-6)
    fall = (terms @ np.array([0, *fit[1:]])).clip(-0.5, 0.5)
    return (rgb * np.exp(np.median(fall) - fall)[..., None]).clip(0, 1).astype(np.float32)


def cheapest_way(cost):
    """From the top to the bottom, one column for every row."""
    total = cost.copy()
    for y in range(1, len(total)):
        up = np.pad(total[y - 1], 1, constant_values=np.inf)
        total[y] += np.minimum(np.minimum(up[:-2], up[1:-1]), up[2:])
    way = np.empty(len(total), int)
    way[-1] = total[-1].argmin()
    for y in range(len(total) - 2, -1, -1):
        low = max(way[y + 1] - 1, 0)
        way[y] = low + int(total[y, low:way[y + 1] + 2].argmin())
    return way


def sew(pictures, area, seed=1, progress=None):
    """A seamless surface, area x area pictures large, sewn together from overlapping pieces of the pictures (all S x S).
    Each piece is the one that fits its neighbors best and was not used nearby; the cut runs where the two differ least."""
    few = 4  # the search runs on pictures this much smaller
    chance = np.random.default_rng(seed)
    full = pictures[0].shape[0]
    small_side = full // few
    sources = [x for p in pictures for x in (p, p[:, ::-1])]  # every picture also mirrored
    small = [s.reshape(small_side, few, small_side, few, 3).mean((1, 3)).astype(np.float32) for s in sources]
    spectra = [(np.fft.rfft2(x, axes=(0, 1)), np.fft.rfft2((x ** 2).sum(2))) for x in small]
    contrast = float(np.mean([x.var((0, 1)).sum() for x in small])) + 1e-6
    side, count, over = area * small_side, max(round(area / 0.38), 3), round(small_side * 0.2)
    places = [round(i * side / count) for i in range(count)]
    block = max(b - a for a, b in zip(places, places[1:] + [side])) + over
    n, o, width, free = block * few, over * few, side * few, small_side - block - 1
    out, done = np.zeros((width, width, 3), np.float32), np.zeros((width, width), bool)
    onward = np.zeros((2, width, width, 3), np.float32)  # how the picture goes on below and to the right of every pixel
    yy, xx = np.arange(1, 1 + free)[:, None], np.arange(1, 1 + free)[None]
    used = []
    for number, (top, left) in enumerate((y, x) for y in places for x in places):
        if progress:
            progress(number / count ** 2)
        there = np.ix_(np.arange(top * few, top * few + n) % width, np.arange(left * few, left * few + n) % width)
        here, have = out[there], done[there]
        known = have[::few, ::few].astype(np.float32)
        wanted, mask = np.zeros((small_side, small_side, 3), np.float32), np.zeros((small_side, small_side), np.float32)
        wanted[:block, :block] = here.reshape(block, few, block, few, 3).mean((1, 3)) * known[..., None]
        mask[:block, :block] = known
        own, at_wanted, at_mask = float((wanted ** 2).sum()), np.conj(np.fft.rfft2(wanted, axes=(0, 1))), np.conj(np.fft.rfft2(mask))
        best = None
        for i, (color, square) in enumerate(spectra):
            score = chance.random((free, free)) * 0.02
            if known.any():
                differ = own + np.fft.irfft2(square * at_mask - 2 * (color * at_wanted).sum(2), (small_side, small_side))
                score += differ[1:1 + free, 1:1 + free] / known.sum() / contrast
            for used_top, used_left, j, y, x in used:
                if j // 2 == i // 2:
                    far = np.hypot(*(min(abs(d), side - abs(d)) for d in (used_top - top, used_left - left))) / small_side
                    x = x if j == i else small_side - x - block
                    shared = (1 - np.abs(yy - y) / block).clip(0) * (1 - np.abs(xx - x) / block).clip(0)
                    score += 0.25 * (np.exp(-(far / 1.6) ** 2) + 0.15) * shared
            k = int(score.argmin())
            if best is None or score.flat[k] < best[0]:
                best = score.flat[k], i, k // free + 1, k % free + 1
        _, i, y, x = best
        used.append((top, left, i, y, x))
        y, x = y * few, x * few

        def piece(down, right, step=1):
            return sources[i][y + down:y + down + n:step, x + right:x + right + n:step]
        down = right = 0
        if have.any():
            seen, old = have[::2, ::2], here[::2, ::2]
            _, down, right = min((float(((piece(a, b, 2)[seen] - old[seen]) ** 2).sum()), a, b)
                                 for a in range(-3, 4) for b in range(-3, 4))
        new = piece(down, right)
        take = np.ones((n, n), bool)
        cost = ((new - here) ** 2).sum(2) + 1e-5
        for turn in range(4):  # left, top, right, bottom
            costs, filled, part = (np.rot90(a, turn) for a in (cost, have, take))
            if filled[n // 2, o // 2]:
                part[:, :o] &= np.arange(o)[None] > cheapest_way(np.where(filled[:, :o], costs[:, :o], 1e-5))[:, None]
        take |= ~have
        out[there] = np.where(take[..., None], new, here)
        for axis, (a, b) in enumerate(((1, 0), (0, 1))):
            onward[axis][there] = np.where(take[..., None], piece(down + a, right + b) - new, onward[axis][there])
        done[there] = True
    # the pieces keep their details, the steps in color and brightness between them melt away (screened Poisson equation)
    for axis in range(2):
        onward[axis] -= np.roll(out, -1, axis) - out
    fy, fx = np.fft.fftfreq(width)[:, None], np.fft.rfftfreq(width)[None]
    soft = (4 - 2 * np.cos(2 * np.pi * fy) - 2 * np.cos(2 * np.pi * fx) + (1 / (0.1 * full)) ** 2).astype(np.float32)
    for c in range(3):
        step = sum(np.roll(onward[a][..., c], 1, a) - onward[a][..., c] for a in range(2))
        out[..., c] += np.fft.irfft2(np.fft.rfft2(step) / soft, (width, width)).astype(np.float32)
    return out.clip(0, 1)


def large_surface(pictures, area, size, seed=1, progress=None):
    """Pictures of one material -> the color of a seamless surface, area x area pictures large, size x size pixels."""
    side = min(1152, size // area) // 8 * 8
    row = pattern(pictures[0])
    if any(row):
        pictures = pictures[:1]  # two drawings of a brick wall never have the same bricks
    tiles = []
    for picture in pictures:
        picture = picture.convert("RGB")
        edge = min(picture.size)
        # a whole number of rows has to fit on the surface, else the last one would be cut
        wide, high = (int(np.ceil(side * (area / int(area / r)) / r)) if r else side for r in row[::-1])
        scaled = picture.crop((0, 0, edge, edge)).resize((max(wide, side), max(high, side)), Image.LANCZOS)
        tiles.append(even_light(np.asarray(scaled, np.float32)[:side, :side] / 255))
    mean, spread = tiles[0].mean((0, 1)), tiles[0].std((0, 1))
    tiles = [tiles[0]] + [((t - t.mean((0, 1))) / t.std((0, 1)).clip(1e-3) * spread + mean).clip(0, 1).astype(np.float32) for t in tiles[1:]]
    return resize(sew(tiles, area, seed, progress), size)


def small_surface(picture, size, tile=True):
    """One picture -> the color of a seamless tile."""
    rgb = np.asarray(picture.convert("RGB"), np.float32) / 255
    side = min(rgb.shape[:2])
    rgb = rgb[:side, :side]
    if tile:
        rgb = seamless(seamless(rgb).transpose(1, 0, 2)).transpose(1, 0, 2)
    rgb = resize(rgb, size)
    light = blur(luminance(rgb), size / 6)  # uneven lighting would show as a repeating patch
    return (rgb * ((light.mean() / light.clip(0.02)) ** 0.7)[..., None]).clip(0, 1)


# ---------------------------------------------------------------- the maps
def maps_from_color(rgb, kind="surface", area=1, with_glow=False, strength=1.0, invert=False, alpha=None):
    """Height, normal, occlusion, roughness and metallic, estimated from the light and dark parts of the color."""
    size = rgb.shape[0]
    one = size / area  # pixels of one picture: the relief belongs to the bricks, not to the size of the surface
    metal = np.full((size, size), 1.0 if kind in ("metal", "worn") else 0.0, np.float32)
    if kind == "worn":  # rust and paint have a color, bare metal is grey
        metal = 1 - smoothstep(blur((rgb.max(2) - rgb.min(2)) / rgb.max(2).clip(0.05), one / 1024), 0.12, 0.3)
    if metal.any():  # a dark color on a metal is not dark metal but black: lift it to where real metals are
        mean = float((luminance(rgb) * metal).sum() / metal.sum())
        bright = rgb ** min(1.0, np.log(0.65) / np.log(np.clip(mean, 0.02, 0.98)))
        rgb = rgb + (bright - rgb) * metal[..., None]
    if kind != "decal":
        rgb = rgb.clip(0.12, 0.94)  # nothing real is pure black or pure white

    light = luminance(rgb)
    shape = blur(light, one / 350)  # the forms count more than the grain, else the normal map is only noise
    height = stretch(shape - blur(light, one / 6) + 0.3 * (blur(light, one / 2048) - shape))
    rough = ROUGHNESS[kind] + 0.3 * (0.5 - height)
    if kind == "worn":
        rough += 0.5 * (1 - metal)
    if invert:
        height = 1 - height
    cavity = sum((blur(height, one / d) - height).clip(0) for d in (256, 64, 24)) / 3
    ao = (1 - 1.6 * strength * cavity).clip(0.2, 1)
    maps = {"BC": rgb, "N": normal_from(height * DEPTH * one * strength), "ORM": np.stack([ao, rough.clip(0.05, 1), metal], 2).astype(np.float32),
            "H": blur(smoothstep(height, 0, 0.8), one / 400).clip(0, 1)}  # smoother: it really moves the surface
    if alpha is not None:
        maps["A"] = alpha
    if with_glow:
        maps["E"] = glow(rgb)
    return maps


def slopes(depth):
    """How steep a relief (in pixels) is, to the right and down."""
    return (np.roll(depth, -1, 1) - np.roll(depth, 1, 1)) / 2, (np.roll(depth, -1, 0) - np.roll(depth, 1, 0)) / 2


def normal_from(depth):
    dx, dy = slopes(depth)
    normal = np.stack([-dx, -dy, np.ones_like(dx)], 2)  # DirectX: green points down the picture
    return normal / np.linalg.norm(normal, axis=2, keepdims=True) / 2 + 0.5


def add_relief(normal, depth):
    """One more relief on top of a normal map, for example the edge of broken plaster."""
    n = normal * 2 - 1
    up = n[..., 2:].clip(0.05)
    dx, dy = slopes(depth)
    n = np.stack([n[..., 0] / up[..., 0] - dx, n[..., 1] / up[..., 0] - dy, np.ones_like(dx)], 2)
    return (n / np.linalg.norm(n, axis=2, keepdims=True) / 2 + 0.5).astype(np.float32)


# ---------------------------------------------------------------- two layers
def noise(shape, size, seed, rough=1.6):
    """Seamless clouds with an even spread from 0 to 1. size: the largest forms in pixels; rough: 1 = jagged, 2 = soft."""
    fy, fx = np.fft.fftfreq(shape[0])[:, None], np.fft.rfftfreq(shape[1])[None]
    f = np.sqrt(fy ** 2 + fx ** 2) * size
    white = np.fft.rfft2(np.random.default_rng(seed).standard_normal(shape, np.float32))
    a = np.fft.irfft2(white * (np.exp(-0.5 / f.clip(1e-3) ** 2) * f.clip(1e-3) ** -rough).astype(np.float32), shape).astype(np.float32)
    return even_spread(a)


def even_spread(a):
    """The same order of values, but every value equally frequent: "more than 0.8" is then exactly a fifth."""
    few = np.sort(a[::4, ::4].ravel())
    return np.interp(a, few, np.linspace(0, 1, len(few))).astype(np.float32)


def two_layers(top, under, gone, pixel, thick=0.012):
    """The top layer has come off where gone > 0, and the one below shows. gone: an array that crosses 0 at the edge,
    about 1 per metre steep; pixel: the size of one pixel in metres; thick: thickness of the top layer in metres."""
    reach = max(0.004 / pixel, 1.0)
    hole = smoothstep(blur((gone > 0).astype(np.float32), reach * 0.35), 0.3, 0.7)
    h = hole[..., None]
    out = {"BC": top["BC"] * (1 - h) + under["BC"] * h, "ORM": top["ORM"] * (1 - h) + under["ORM"] * h,
           "N": top["N"] * (1 - h) + under["N"] * h}
    rim = (blur(hole, reach) * (1 - hole) * 2).clip(0, 1)  # the broken edge: bare, a little lighter and rougher
    bare = out["BC"].mean((0, 1)) * 0.5 + 0.36
    out["BC"] = out["BC"] + (bare - out["BC"]) * (rim * 0.45)[..., None]
    shadow = (blur(1 - hole, reach * 2.2) * hole * 1.5).clip(0, 1)  # inside the hole, next to the edge
    out["BC"] = out["BC"] * (1 - 0.45 * shadow)[..., None]
    out["ORM"] = out["ORM"] * np.stack([1 - 0.6 * shadow, np.ones_like(rim), np.ones_like(rim)], 2)
    out["N"] = add_relief(out["N"], -blur(hole, reach * 0.5) * min(thick / pixel, reach * 3))
    out["H"] = (top["H"] * 0.3 + 0.7) * (1 - hole) + under["H"] * 0.5 * hole
    return out


# ---------------------------------------------------------------- stickers (decals)
def cut_out(picture, size, dark=True):
    """Something on a plain white (dark=True) or plain black wall -> color and opacity, cut to what is there. Half-transparent stains stay so."""
    rgb = np.asarray(picture.convert("RGB"), np.float32) / 255
    small = np.asarray(picture.convert("RGB").resize((96, 96), Image.BOX), np.float32).reshape(-1, 3) / 255
    y, x = (a.ravel() for a in np.mgrid[-1:1:96j, -1:1:96j])
    shape = np.stack([np.ones_like(x), x, y, x * x, x * y, y * y], 1)
    frame = np.median(small[(np.abs(x) > 0.9) | (np.abs(y) > 0.9)], 0)
    weight, light = 1 / (1 + (np.abs(small - frame).max(1) / 0.06) ** 2), None
    for _ in range(12):  # the light on the empty wall: a soft slope, fitted without what is on the wall
        light = np.linalg.lstsq(shape * weight[:, None], small * weight[:, None], rcond=None)[0]
        off = ((shape @ light - small) * (1 if dark else -1)).max(1)
        weight = np.where(off > 0, 1 / (1 + (off / 0.015) ** 2), 1.0)
    y, x = np.mgrid[-1:1:complex(rgb.shape[0]), -1:1:complex(rgb.shape[1])].astype(np.float32)
    plain = (np.stack([np.ones_like(x), x, y, x * x, x * y, y * y], 2) @ light.astype(np.float32)).clip(0, 1)
    away = ((plain - rgb) / plain.clip(0.05) if dark else (rgb - plain) / (1 - plain).clip(0.05)).max(2)
    alpha = (1.06 * away * smoothstep(away, 0.02, 0.12)).clip(0, 1)  # thin paint lets the wall through and has a deep color, it is not a pale opaque one
    color = ((rgb - plain * (1 - alpha[..., None])) / alpha[..., None].clip(0.08)).clip(0, 1)
    n = len(alpha)
    edge = np.minimum(np.arange(n), np.arange(n)[::-1]) / n  # nothing may end at the edge of the picture
    alpha = alpha * np.minimum.outer(smoothstep(edge, 0.005, 0.09), smoothstep(edge, 0.005, 0.09))
    seen = blur(alpha, n / 200) > 0.03
    if seen.any():  # cut to what is there, as a square
        rows, columns = (np.nonzero(seen.any(a))[0] for a in (1, 0))
        half = int(min(max(np.ptp(rows), np.ptp(columns)) * 0.53 + 8, n / 2))
        top, left = (int(np.clip((a[0] + a[-1]) // 2 - half, 0, n - 2 * half)) for a in (rows, columns))
        here = slice(top, top + 2 * half), slice(left, left + 2 * half)
        color, alpha = color[here], alpha[here]
    both = resize(np.concatenate([color, alpha[..., None]], 2).astype(np.float32), size)
    return bleed(both[..., :3], both[..., 3]), both[..., 3]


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


def lit_views(images, size=485, area=1):
    """The material on a ball, on a wall close up (2 x 2 pictures) and on a large wall far away; a cut-out on a card."""
    maps = {key: np.asarray(images[key].convert("RGB").resize((1024, 1024), Image.LANCZOS), np.float32) / 255
            for key in ("BC", "N", "ORM")}
    n = size * 2  # drawn twice as big, then made smaller: smooth edges
    x, y = np.meshgrid((np.arange(n) + 0.5) / n, (np.arange(n) + 0.5) / n)
    right, down, out = np.eye(3)[0], -np.eye(3)[1], np.eye(3)[2]
    back = np.full((n, n, 3), 0.16)
    if "A" in images:
        alpha = np.asarray(images["A"].resize((n, n), Image.LANCZOS), np.float32)[..., None] / 255
        back = np.full((n, n, 3), 0.45 if (alpha > 0.5).mean() < 0.35 else 0.16)
        views = [shade(maps, x, y, right, down, out) * alpha + back * (1 - alpha)]
    else:
        px, py = (x * 2 - 1) * 1.06, (1 - y * 2) * 1.06
        inside = px ** 2 + py ** 2 < 1
        pz = np.sqrt((1 - px ** 2 - py ** 2).clip(1e-4))
        around, height = np.arctan2(px, pz), np.arcsin(py.clip(-1, 1))
        zero = np.zeros_like(px)
        near = 2 / area
        ball = shade(maps, around / np.pi * near, 0.5 - height / np.pi * near,
                     np.stack([np.cos(around), zero, -np.sin(around)], -1),
                     np.stack([np.sin(height) * np.sin(around), -np.cos(height), np.sin(height) * np.cos(around)], -1),
                     np.stack([px, py, pz], -1))
        views = [np.where(inside[..., None], ball, back), shade(maps, x * near, y * near, right, down, out)]
        wide = 8 / area  # 8 x 8 pictures: here a repetition would jump out
        few = {key: np.asarray(images[key].convert("RGB").resize((int(n / wide),) * 2, Image.LANCZOS), np.float32) / 255 for key in maps}
        views.append(shade(few, x * wide, y * wide, right, down, out))
    return [Image.fromarray((v * 255).astype(np.uint8)).resize((size, size), Image.LANCZOS) for v in views]
