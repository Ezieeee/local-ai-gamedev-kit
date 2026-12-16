"""Makes animals move: idle, walk, trot and run for any skeleton with legs in pairs (2, 4, 6, 8). No AI model: the steps are computed from the length of the legs.
in.npz = rig.npz, out = folder. Options: motions ["idle", "walk", "trot", "run"], in_place, speed (1 = normal), energy (1 = normal size of the body's movement)."""
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import numpy as np                                                      # noqa: E402

import common                                                           # noqa: E402
from common import rotation_between                                     # noqa: E402

FPS, TAU = 30, 2 * np.pi
#        time of one step cycle (s), share of it on the ground, length of a step (in leg lengths), lift, bounce, when each leg lands (pairs from back to front: left, right)
GAITS = {"walk": (1.05, .62, .80, .13, .012, [(0., .5), (.25, .75)]),
         "trot": (.58, .44, .85, .20, .030, [(0., .5), (.5, 0.)]),
         "run": (.46, .30, 1.05, .28, .045, [(0., .12), (.46, .58)])}


def turn(x=0., y=0., z=0.):
    """Rotation matrices from small turns: x nods down, y looks to the left, z rolls (arrays of one number per frame)."""
    x, y, z = np.broadcast_arrays(*(np.atleast_1d(np.asarray(a, float)) for a in (x, y, z)))
    o, i = np.zeros_like(x), np.ones_like(x)
    m = lambda *r: np.stack(r, 1).reshape(-1, 3, 3)
    return (m(np.cos(y), o, np.sin(y), o, i, o, -np.sin(y), o, np.cos(y)) @ m(i, o, o, o, np.cos(x), -np.sin(x), o, np.sin(x), np.cos(x))
            @ m(np.cos(z), -np.sin(z), o, np.sin(z), np.cos(z), o, o, o, i))


class Skeleton:
    def __init__(self, rig):
        self.parents, self.heads, self.tails = rig["parents"].tolist(), rig["heads"].astype(float), rig["tails"].astype(float)
        n = len(self.parents)
        self.children = [[c for c in range(n) if self.parents[c] == i] for i in range(n)]
        self.height = max(self.heads[:, 1].max(), self.tails[:, 1].max())
        leaves = [i for i in range(n) if not self.children[i]]
        low = [i for i in leaves if self.tails[i, 1] < .13 * self.height and abs(self.tails[i, 0]) > .015 * self.height]
        pairs = []
        for i in low:
            for j in low:
                if self.tails[i, 0] > 0 > self.tails[j, 0] and np.abs(self.tails[i] - self.tails[j] * [-1, 1, 1]).max() < .12 * self.height:
                    a, b = self.leg(i), self.leg(j)
                    if not {a[0], b[0]} & {leg["joints"][0] for p in pairs for leg in p}:     # several toes: one of them leads the leg
                        pairs.append((self.describe(a), self.describe(b)))
        self.pairs = sorted(pairs, key=lambda p: p[0]["hip"][2])
        used = {j for p in self.pairs for leg in p for j in self.up(leg["joints"][0])}
        ends = [i for i in leaves if not any(i in leg["joints"] for p in self.pairs for leg in p)]
        middle = lambda i: abs(self.heads[i, 0]) < .03 * self.height
        # the head: the middle chain that ends farthest in front; the tail: the one that ends farthest behind
        front = max(range(n), key=lambda i: (self.heads[i, 2] + .5 * self.heads[i, 1]) if middle(i) and i not in used | set(sum((leg["joints"] for p in self.pairs for leg in p), [])) else -9e9)
        self.trunk = self.up(front)[::-1]
        tail = min(ends, key=lambda i: self.tails[i, 2]) if ends else None
        self.tail = [] if tail is None else [i for i in self.up(tail)[::-1] if i not in self.trunk]
        hips = min((leg["hip"][2] for p in self.pairs for leg in p), default=0)
        if self.tail and self.tails[self.tail[-1], 2] > hips - .08 * self.height:
            self.tail = []
        shoulder = max((self.trunk.index(next(j for j in self.up(p[0]["joints"][0]) if j in self.trunk)) for p in self.pairs), default=0)
        for k in range(shoulder + 1, len(self.trunk)):                  # ears and jaw hang on the head: the neck ends there
            if len(self.children[self.trunk[k]]) > 1:
                self.trunk = self.trunk[:k + 1]
                break
        if len(self.pairs) < 2:                                         # two legs: the body above the hips is one third of the way to the head
            shoulder += (len(self.trunk) - shoulder) // 3
        self.back, self.neck = self.trunk[:shoulder + 1], self.trunk[shoulder + 1:]

    def up(self, i):
        out = []
        while i >= 0:
            out.append(i)
            i = self.parents[i]
        return out

    def leg(self, leaf):
        side = abs(self.tails[leaf, 0])
        joints = [leaf]
        for i in self.up(leaf)[1:]:
            if abs(self.heads[i, 0]) < .3 * side:
                break
            joints.insert(0, i)
        return joints

    def describe(self, joints):
        p = [self.heads[i] for i in joints] + [self.tails[joints[-1]]]
        end = len(joints) - 1 if len(joints) > 2 else len(joints)       # the joint above the paw goes where the step needs it
        bones = np.linalg.norm(np.diff(np.array(p[:end + 1]), axis=0), axis=1)
        root = self.parents[joints[0]]
        return {"joints": joints, "points": np.array(p), "end": end, "hip": p[0], "reach": bones.sum(), "paw": 0. if end == len(joints) else float(np.linalg.norm(p[-1] - p[end])),
                "shoulder": root if root >= 0 and np.linalg.norm(self.heads[root] - p[0]) > 1e-4 and abs(self.heads[root, 0]) < .3 * abs(p[0][0]) and len(self.children[root]) == 1 else None}


def bend(points, start, goal, rounds=24):
    """FABRIK for all frames at once: moves the chain so that it starts at start and ends at goal; the bones keep their length and bend the way they already do."""
    bones = np.linalg.norm(np.diff(points, axis=0), axis=1)
    p = points[None] - points[0] + start[:, None]
    p = np.einsum("tij,tnj->tni", rotation_between(points[-1][None] - points[0], goal - start), p - start[:, None]) + start[:, None]
    far = np.linalg.norm(goal - start, axis=1, keepdims=True)
    goal = start + (goal - start) * np.minimum(1, .998 * bones.sum() / np.maximum(far, 1e-9))
    for _ in range(rounds):
        p[:, -1] = goal
        for i in range(len(bones) - 1, -1, -1):
            d = p[:, i] - p[:, i + 1]
            p[:, i] = p[:, i + 1] + d * (bones[i] / np.linalg.norm(d, axis=1, keepdims=True))
        p[:, 0] = start
        for i in range(len(bones)):
            d = p[:, i + 1] - p[:, i]
            p[:, i + 1] = p[:, i] + d * (bones[i] / np.linalg.norm(d, axis=1, keepdims=True))
    return p


class Pose:
    """Rotations of all bones for all frames; children follow their parent until they get their own turn."""

    def __init__(self, s, frames):
        self.s, self.own, self.fixed = s, {}, {}
        self.T = frames

    def solve(self, root):
        s = self.s
        R, P = np.zeros((self.T, len(s.parents), 3, 3)), np.zeros((self.T, len(s.parents), 3))
        for i, q in enumerate(s.parents):                               # parents always come first
            base = np.eye(3)[None].repeat(self.T, 0) if q < 0 else R[:, q]
            P[:, i] = root if q < 0 else P[:, q] + np.einsum("tij,j->ti", R[:, q], s.heads[i] - s.heads[q])
            R[:, i] = self.fixed[i] if i in self.fixed else base @ self.own[i] if i in self.own else base
        return R, P


def legs(s, pose, root, goals, pitch):
    """Feet to their places. goals / pitch: per leg, the place of the last joint and the turn of the paw."""
    R, P = pose.solve(root)
    for p in s.pairs:
        for leg in p:
            j, e = leg["joints"], leg["end"]
            key = j[0]
            if leg["shoulder"] is not None:                             # the shoulder blade glides with the leg
                b = leg["shoulder"]
                swing = np.clip((goals[key][:, 2] - P[:, j[0], 2]) / leg["reach"], -1, 1) * .5 * np.sign(leg["hip"][0])
                base = R[:, s.parents[b]] if s.parents[b] >= 0 else np.eye(3)[None]
                pose.fixed[b] = base @ turn(y=-swing)
                P[:, j[0]] = P[:, b] + np.einsum("tij,j->ti", pose.fixed[b], s.heads[j[0]] - s.heads[b])
            x = bend(leg["points"][:e + 1], P[:, j[0]], goals[key])
            for i in range(e):
                pose.fixed[j[i]] = rotation_between((leg["points"][i + 1] - leg["points"][i])[None], x[:, i + 1] - x[:, i])
            if e < len(j):
                pose.fixed[j[e]] = turn(x=pitch[key])
    return pose.solve(root)


def bounce(s, pose, phase, back, neck, level, tail, lift):
    """Turns of the back, neck, head and tail. back / neck: functions of the phase -> (nod, look, roll) for the whole part."""
    for i, b in enumerate(s.back[1:] if len(s.back) > 1 else s.back):
        n = max(1, len(s.back) - 1)
        pose.own[b] = turn(*(a / n for a in back(phase - .04 * i)))
    for i, b in enumerate(s.neck):
        n = len(s.neck)
        x, y, z = neck(phase - .05 * i)
        pose.own[b] = turn(x / n - level(phase) / n, y / n, z / n)
    for i, b in enumerate(s.tail):
        k = (i + 1) / len(s.tail)
        pose.own[b] = turn(lift * (1 - k) + tail * .25 * np.sin(TAU * (2 * phase - .12 * i)), tail * (.4 + .6 * k) * np.sin(TAU * (phase - .13 * i)))


def step(s, name, speed, energy):
    time, duty, length, lift, up, when = GAITS[name]
    feet = [leg for p in s.pairs for leg in p]
    L = float(np.mean([leg["hip"][1] for leg in feet]))
    time *= np.sqrt(L / .6) / max(speed, .1)
    if len(s.pairs) == 1:
        when, duty = [(0., .5)], {"walk": .6, "trot": .42, "run": .34}[name]
        time *= 1.15
    elif len(s.pairs) > 2:                                              # insects: two groups of three (or four) legs take turns
        when = [(.5 * (k % 2), .5 * (1 - k % 2)) for k in range(len(s.pairs))]
        duty, time = max(duty, .5), time * .8
    N = max(8, round(time * FPS))
    phase = np.arange(N + 1) / N

    # how far the legs can go: the body sinks a little, and if that is not enough the steps get shorter
    middle = {id(leg): leg["points"][leg["end"]] + np.array([0, 0, .4 * (leg["hip"][2] - leg["points"][leg["end"]][2])]) for leg in feet}
    step_, sink = length * L, 0.
    while True:
        need = []
        for leg in feet:
            m, spare = middle[id(leg)] - leg["hip"], .5 * leg["paw"] + (.04 * L if leg["shoulder"] is not None else 0)
            a = max(abs(m[2] + step_ / 2) - .3 * spare, abs(m[2] - step_ / 2) - spare, 0)
            h = leg["reach"] ** 2 * .985 - a * a - m[0] ** 2
            need.append(-m[1] - np.sqrt(h) if h > 0 else 9.)
        sink = max(0., max(need)) + .01 * L
        if sink < .10 * L:
            break
        step_ *= .95
    travel = step_ / duty                                               # the way in one cycle
    goals, pitch = {}, {}
    for pair, w in zip(s.pairs, when):
        for leg, start in zip(pair, w):
            u = (phase - start) % 1
            on = u < duty
            a, b = u / duty, np.clip((u - duty) / (1 - duty), 0, 1)
            # in the air: from back to front, starting and landing with the speed of the ground
            slope = -step_ * (1 - duty) / duty
            h00, h10, h01, h11 = 2 * b ** 3 - 3 * b ** 2 + 1, b ** 3 - 2 * b ** 2 + b, -2 * b ** 3 + 3 * b ** 2, b ** 3 - b ** 2
            z = np.where(on, step_ / 2 - a * step_, -h00 * step_ / 2 + h01 * step_ / 2 + (h10 + h11) * slope)
            roll = np.clip((a - .6) / .4, 0, 1) ** 2 * .7               # the heel leaves the ground first
            paw = np.where(on, roll, .7 * (1 - b) ** 2 + 1.1 * np.sin(np.pi * b) ** 2 - .15 * np.sin(np.pi * b ** 2))
            y = np.where(on, 0, lift * L * np.sin(np.pi * b) ** 1.5)
            if leg["paw"]:                                              # turning about the toe moves the joint above it
                v = leg["points"][leg["end"]] - leg["points"][-1]
                moved = np.einsum("tij,j->ti", turn(x=np.where(on, roll, .7 * (1 - b) ** 2)), v) - v
            else:
                moved = np.zeros((N + 1, 3))
            side = .12 if name == "run" else .25 if name == "trot" else .15
            goals[leg["joints"][0]] = middle[id(leg)] * [1 - side, 1, 1] + moved + np.stack([0 * z, y, z], 1)
            pitch[leg["joints"][0]] = paw
    pose = Pose(s, N + 1)
    e = energy
    if name == "run" and len(s.pairs) > 1:
        wave = lambda p: np.sin(TAU * (p - .02))
        pose.own[s.trunk[0]] = turn(-.13 * e * wave(phase))             # the hips tuck under, then push
        bounce(s, pose, phase, lambda p: (.26 * e * wave(p), 0 * p, .03 * e * wave(p)), lambda p: (.16 * e * np.sin(TAU * (p + .2)), 0 * p, 0 * p),
               lambda p: .13 * e * wave(p) - .12, .16 * e, .42)
        body = -sink + up * L * e * np.sin(TAU * (phase + .12))
        ahead = .03 * L * np.sin(TAU * (phase + .3))
    else:
        twist = .07 * e if name == "walk" else .04 * e
        pose.own[s.trunk[0]] = turn(0 * phase, twist * np.sin(TAU * (phase + .15)), .05 * e * np.cos(TAU * phase))
        bounce(s, pose, phase, lambda p: (.02 * e * np.sin(2 * TAU * p), -1.7 * twist * np.sin(TAU * (p + .15)), -.08 * e * np.cos(TAU * p)),
               lambda p: (.07 * e * np.sin(2 * TAU * (p + .1)), .7 * twist * np.sin(TAU * (p + .15)), .03 * e * np.cos(TAU * p)), lambda p: 0 * p,
               .20 * e, .10 if name == "walk" else .30)
        body = -sink + up * L * e * np.sin(2 * TAU * (phase + (.03 if name == "walk" else .2)))
        ahead = 0 * phase
    root = s.heads[0] + np.stack([.012 * L * e * np.sin(TAU * (phase + .05)) * (name == "walk"), body, ahead], 1)
    R, _ = legs(s, pose, root, goals, pitch)
    return R, root, np.stack([0 * phase, 0 * phase, travel * phase], 1)


def idle(s, speed, energy):
    N = round(6 * FPS / max(speed, .1))
    phase = np.arange(N + 1) / N
    L = float(np.mean([leg["hip"][1] for p in s.pairs for leg in p])) if s.pairs else s.height / 2
    e, pose = energy, Pose(s, N + 1)
    breath = lambda p: np.sin(TAU * 2 * p)
    pose.own[s.trunk[0]] = turn(0 * phase, .015 * e * np.sin(TAU * phase), .012 * e * np.sin(TAU * (phase + .2)))
    look = lambda p: .30 * e * np.sin(TAU * p) ** 3 + .10 * e * np.sin(TAU * (2 * p + .1))
    bounce(s, pose, phase, lambda p: (-.025 * e * breath(p), 0 * p, 0 * p), lambda p: (.05 * e * breath(p - .05) + .07 * e * np.sin(TAU * (p + .35)), look(p), .04 * e * np.sin(TAU * (p + .6))),
           lambda p: 0 * p, 0., .05)
    for i, b in enumerate(s.tail):
        k = (i + 1) / len(s.tail)
        pose.own[b] = turn(.03 * e * np.sin(TAU * (2 * phase - .1 * i)), .16 * e * (.3 + .7 * k) * np.sin(TAU * (3 * phase - .11 * i)) * (.65 + .35 * np.sin(TAU * phase)))
    root = s.heads[0] + np.stack([.012 * L * e * np.sin(TAU * phase), -.018 * L + .008 * L * e * breath(phase), 0 * phase], 1)
    goals = {leg["joints"][0]: np.repeat(leg["points"][leg["end"]][None], N + 1, 0) for p in s.pairs for leg in p}
    R, _ = legs(s, pose, root, goals, {k: 0 * phase for k in goals})
    return R, root, np.zeros((N + 1, 3))


if __name__ == "__main__":
    rig, out, opt = common.start()
    s = Skeleton(dict(np.load(rig)))
    os.makedirs(out, exist_ok=True)
    print(f"{2 * len(s.pairs)} legs, back {s.back}, neck {s.neck}, tail {s.tail}")
    names = opt.get("motions") or ["idle", "walk", "trot", "run"]
    if not s.pairs and set(names) - {"idle"}:
        raise SystemExit("ERROR: No legs were found on this creature, so it cannot walk. Only \"idle\" works for it.")
    for i, name in enumerate(names):
        common.progress(i / len(names), f"creature motion: {name}")
        R, root, way = idle(s, opt.get("speed", 1), opt.get("energy", 1)) if name == "idle" else step(s, name, opt.get("speed", 1), opt.get("energy", 1))
        np.savez(os.path.join(out, name + ".npz"), rotations=R.astype(np.float32), root=(root if opt.get("in_place") else root + way).astype(np.float32), fps=FPS)
    common.progress(1., "done")
