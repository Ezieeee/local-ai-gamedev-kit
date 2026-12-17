"""Puts a motion on a skeleton. A motion (motion.npz) holds, for every frame, the rotation of every joint compared with a T-pose, and where the
joints are; y up, facing +z, metres. Result: rotation of every bone compared with the model's own pose, and the place of the hips."""
import numpy as np

from common import rotation_between

FINGERS = ("Thumb", "Index", "Middle", "Ring", "Pinky")
# our bone -> joint of the motion (NVIDIA SOMA names)
SOMA = {"Hips": "Hips", "Spine": "Spine1", "Spine1": "Spine2", "Spine2": "Chest", "Neck": "Neck1", "Head": "Head"}
for s in ("Left", "Right"):
    SOMA |= {s + a: s + b for a, b in (("Shoulder", "Shoulder"), ("Arm", "Arm"), ("ForeArm", "ForeArm"), ("Hand", "Hand"), ("UpLeg", "Leg"),
                                        ("Leg", "Shin"), ("Foot", "Foot"), ("ToeBase", "ToeBase"))}
    SOMA |= {f"{s}Hand{f}{i}": f"{s}Hand{f}{i if f == 'Thumb' else i + 1}" for f in FINGERS for i in (1, 2, 3)}


def chain(names, parents, offsets, rot, root):
    """Places of the joints from the bone rotations."""
    p = np.zeros(rot.shape[:2] + (3,))
    for i, q in enumerate(parents):
        p[:, i] = root if q < 0 else p[:, q] + np.einsum("tij,j->ti", rot[:, q], offsets[i] - offsets[q])
    return p


def smooth_mask(on, width):
    k = np.hanning(2 * width + 3)[1:-1]
    return np.clip(np.convolve(np.pad(on.astype(float), width, mode="edge"), k / k.sum() * 1.6, "valid"), 0, 1)


def two_bone(hip, knee, ankle, goal, upper, lower):
    """Bends a leg so that the ankle reaches the goal. Returns the extra rotations of the upper and the lower leg."""
    a, b = np.linalg.norm(knee - hip, axis=1), np.linalg.norm(ankle - knee, axis=1)
    to = goal - hip
    d = np.clip(np.linalg.norm(to, axis=1), abs(a - b) * 1.02 + 1e-6, (a + b) * .9995)
    u = to / np.linalg.norm(to, axis=1, keepdims=True)
    pole = knee - hip
    pole = pole - u * (pole * u).sum(1, keepdims=True)
    flat = np.linalg.norm(pole, axis=1) < 1e-4
    pole[flat] = [0, 0, 1]
    pole -= u * (pole * u).sum(1, keepdims=True)
    pole /= np.linalg.norm(pole, axis=1, keepdims=True)
    x = (a * a - b * b + d * d) / (2 * d)
    new_knee = hip + u * x[:, None] + pole * np.sqrt(np.maximum(a * a - x * x, 0))[:, None]
    new_ankle = hip + u * d[:, None]
    r1 = rotation_between(knee - hip, new_knee - hip) @ upper
    r2 = rotation_between(ankle - knee, new_ankle - new_knee) @ lower
    return r1, r2


def retarget(rig, motion, in_place=False, lock_feet=True):
    names, parents = [str(n) for n in rig["names"]], rig["parents"]
    id_ = {n: i for i, n in enumerate(names)}
    heads, tails, pose = rig["heads"], rig["tails"], rig["pose"]
    src = {str(n): i for i, n in enumerate(motion["names"])}
    rest, G, P = motion["rest"].astype(float), motion["rotations"].astype(float), motion["positions"].astype(float)
    table = {n: src[SOMA[n]] for n in names if SOMA.get(n) in src}
    T = len(G)

    def direction(n, p, where, other):
        """of a bone in its T-pose, from the joint to the next one"""
        nxt = {"Arm": "ForeArm", "ForeArm": "Hand", "Hand": "HandMiddle1", "UpLeg": "Leg", "Leg": "Foot", "Foot": "ToeBase"}
        side = "Left" if n.startswith("Left") else "Right"
        part = n[len(side):]
        if part in nxt:
            m = side + nxt[part]
        elif n[-1] in "12":
            m = n[:-1] + str(int(n[-1]) + 1)
        else:
            return None
        return None if m not in other else p[where(m)] - p[where(n)]

    # turn of every bone from the model's own pose to the T-pose of the motion
    to_t = np.eye(3)[None].repeat(len(names), 0)
    for n, j in table.items():
        i = id_[n]
        limb = n.startswith(("Left", "Right"))
        if not limb:
            continue
        mine = direction(n, heads, lambda m: id_[m], id_)
        theirs = direction(n, rest, lambda m: table[m], table)
        if "ToeBase" in n or n.endswith("Foot"):                        # feet stay flat, only the toes turn forward
            foot = heads[id_[n.replace("Foot", "ToeBase").replace("ToeBaseBase", "ToeBase")]] - heads[id_[n.replace("ToeBase", "Foot")]]
            goal = rest[table[n.replace("Foot", "ToeBase").replace("ToeBaseBase", "ToeBase")]] - rest[table[n.replace("ToeBase", "Foot")]]
            to_t[i] = rotation_between(foot * [1, 0, 1], goal * [1, 0, 1])
        elif mine is None or theirs is None:
            to_t[i] = to_t[parents[i]] if "Hand" in n else pose[i]
        else:
            to_t[i] = rotation_between(pose[i] @ mine, theirs) @ pose[i]

    R = np.zeros((T, len(names), 3, 3))
    for i, n in enumerate(names):
        R[:, i] = G[:, table[n]] @ to_t[i] if n in table else R[:, parents[i]] if parents[i] >= 0 else np.eye(3)

    # the hips: as high as our legs allow, steps as long as our legs
    def leg(p, i, sole):
        return np.mean([np.linalg.norm(p[i(s + "UpLeg")] - p[i(s + "Leg")]) + np.linalg.norm(p[i(s + "Leg")] - p[i(s + "Foot")]) + p[i(s + "Foot")][1] - sole
                        for s in ("Left", "Right")])

    foot_rest = rest[[table[s + "ToeBase"] for s in ("Left", "Right")], 1].min()
    sole = min(foot_rest, rest[:, 1].min())
    mine, theirs = leg(heads, lambda m: id_[m], 0.), leg(rest, lambda m: table[m], sole)
    k = mine / theirs
    up = np.mean([heads[0, 1] - heads[id_[s + "UpLeg"], 1] for s in ("Left", "Right")])
    stand = rest[table["Hips"], 1] - sole
    hips = P[:, table["Hips"]].copy()
    root = np.stack([hips[:, 0] * k, (hips[:, 1] - stand) * k + mine + up, hips[:, 2] * k], 1)
    J = chain(names, parents, heads, R, root)

    if lock_feet and "contacts" in motion:
        for c, s in enumerate(("Left", "Right")):
            a, b, e = (id_[s + x] for x in ("UpLeg", "Leg", "Foot"))
            on = motion["contacts"][:, c] > .5
            goal, t = J[:, e].copy(), 0
            while t < T:                                                # every contact: the foot stays where it stood in the middle of it
                if not on[t]:
                    t += 1
                    continue
                z = t
                while z < T and on[z]:
                    z += 1
                goal[t:z] = np.median(J[t:z, e], 0)
                t = z
            m = smooth_mask(on, 3)[:, None]
            # where no contact is near, the goal follows the motion
            idx = np.arange(T)
            if on.any():
                near = idx[on][np.abs(idx[:, None] - idx[on][None]).argmin(1)]
                goal = np.where(on[:, None], goal, goal[near])
            goal = J[:, e] * (1 - m) + goal * m
            r1, r2 = two_bone(J[:, a], J[:, b], J[:, e], goal, R[:, a], R[:, b])
            R[:, a], R[:, b] = r1, r2
        J = chain(names, parents, heads, R, root)
    # nothing under the floor: the lowest toe or heel of the calm frames is the ground
    low = np.minimum(*(J[:, id_[s + "ToeBase"], 1] - heads[id_[s + "ToeBase"], 1] for s in ("Left", "Right")))
    root[:, 1] -= np.percentile(low, 10)
    start = root[0] * [1, 0, 1]
    root -= start
    if in_place:
        root[:, [0, 2]] = 0
    return R, root


def loop(motion, shortest=.8, blend=8):
    """Cuts out the longest piece that ends as it began and closes the small gap, so the motion can repeat without a jump (walk, run, idle).
    A motion from text often begins standing still: that part fits itself best, so only the part where the motion is in full swing is searched."""
    G, P, fps = motion["rotations"].astype(float), motion["positions"].astype(float), int(motion["fps"])
    T, hips = len(G), [str(n) for n in motion["names"]].index("Hips")
    flat = np.stack([G[:, hips, 0, 2], G[:, hips, 2, 2]], 1)
    flat /= np.maximum(np.linalg.norm(flat, axis=1, keepdims=True), 1e-6)
    turn = np.zeros((T, 3, 3))                                          # turns every frame to face forward
    turn[:, 0, 0] = turn[:, 2, 2] = flat[:, 1]
    turn[:, 0, 2], turn[:, 2, 0], turn[:, 1, 1] = -flat[:, 0], flat[:, 0], 1
    body = np.einsum("tij,tkj->tki", turn, P - P[:, hips:hips + 1] * [1, 0, 1])
    speed = np.gradient(body, axis=0) * fps / 6
    x = np.concatenate([body, speed], 1).reshape(T, -1) / np.sqrt(body.shape[1])
    d = np.sqrt(np.maximum((x * x).sum(1)[:, None] + (x * x).sum(1)[None] - 2 * x @ x.T, 0))
    gap = np.arange(T)[None] - np.arange(T)[:, None]
    busy = np.linalg.norm(np.gradient(P, axis=0), axis=2).mean(1) * fps  # mean speed of the joints, m/s
    wide = min(fps // 2, T // 2) | 1
    busy = np.convolve(np.pad(busy, wide // 2, mode="edge"), np.ones(wide) / wide, "valid")
    level = np.percentile(busy, 80)
    if level < .5:                                                      # idle: nothing to wait for, but a short piece would look like a twitch
        ok, blend = gap >= min(int(max(shortest * fps, T / 2)), T - 2), 2 * blend
    else:
        for share in (.8, .6, .4, 0):
            end = np.arange(T)                                          # the last frame up to which the motion does not slow down
            for t in range(T - 2, -1, -1):
                if busy[t] >= share * level and busy[t + 1] >= share * level:
                    end[t] = end[t + 1]
            ok = (gap >= min(int(shortest * fps), T - 2)) & (np.arange(T)[None] <= end[:, None])
            if ok.any():
                break
    cost = np.where(ok, d * (1 + .25 * (1 - gap / T)), np.inf)          # a little better for longer pieces
    a, b = np.unravel_index(cost.argmin(), cost.shape)
    out = {k: v for k, v in motion.items()}
    G, P = G[a:b + 1].copy(), P[a:b + 1].copy()
    n = min(blend, (b - a) // 2)
    from scipy.spatial.transform import Rotation, Slerp
    for t in range(n + 1):                                              # the last frames slide over to the first one
        k = (1 - np.cos(np.pi * t / n)) / 2
        i = len(G) - 1 - n + t
        for j in range(G.shape[1]):
            goal = turn[b].T @ turn[a] @ G[0, j]
            G[i, j] = Slerp([0, 1], Rotation.from_matrix([G[i, j], goal]))(k).as_matrix()
        dy = P[0, hips, 1] - P[-1, hips, 1] if t == 0 else dy           # noqa: F821
        P[i, :, 1] += k * dy
    out["rotations"], out["positions"] = G, P
    if "contacts" in motion:
        out["contacts"] = motion["contacts"][a:b + 1]
    return out
