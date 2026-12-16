"""Second half of both rig workers: cleans the skin weights, puts the character on the ground at its real size, facing forward.
The result (rig.npz, metres, y up, facing +z) is what the motion steps and Blender use."""
import numpy as np
from scipy.sparse import coo_matrix, diags
from scipy.spatial import cKDTree


def distances(parents):
    """Number of steps between every two bones."""
    n = len(parents)
    d = np.full((n, n), 99)
    np.fill_diagonal(d, 0)
    for i, p in enumerate(parents):
        if p >= 0:
            d[i, p] = d[p, i] = 1
    for k in range(n):
        d = np.minimum(d, d[:, k:k + 1] + d[k:k + 1])
    return d


def allowed(names, parents):
    """A point that mostly belongs to bone i may also follow bone j only if j is close by in the skeleton and not on the other side."""
    ok = distances(parents) <= 2
    side = np.array([1 if "Left" in n else 2 if "Right" in n else 0 for n in names])
    finger = np.array([next((k + 1 for k, f in enumerate(("Thumb", "Index", "Middle", "Ring", "Pinky")) if f in n), 0) for n in names])
    for s in (side, finger):
        ok &= ~((s[:, None] != s[None]) & (s[:, None] > 0) & (s[None] > 0))
    return ok


def clean(v, f, w, names, parents, smooth=6, most=4):
    # points at the same place (texture seams) get the same weights, otherwise the seam would open in motion
    key = np.unique(np.round(v / (np.ptp(v, 0).max() * 1e-5)).astype(np.int64), axis=0, return_inverse=True)[1].ravel()
    n = key.max() + 1
    count = np.bincount(key, minlength=n)[:, None]
    u = np.stack([np.bincount(key, w[:, k], minlength=n) for k in range(w.shape[1])], 1) / count
    p = np.stack([np.bincount(key, v[:, k], minlength=n) for k in range(3)], 1) / count
    ok = allowed(names, parents)
    u = np.clip(u, 0, None)
    u *= ok[u.argmax(1)]
    u /= np.maximum(u.sum(1, keepdims=True), 1e-9)
    # smoothing along the surface, weaker over long edges
    t = key[f]
    e = np.concatenate([t[:, [0, 1]], t[:, [1, 2]], t[:, [2, 0]]])
    e = e[e[:, 0] != e[:, 1]]
    near = 1 / np.maximum(np.linalg.norm(p[e[:, 0]] - p[e[:, 1]], axis=1), 1e-5 * np.ptp(v, 0).max())
    a = coo_matrix((np.r_[near, near], (np.r_[e[:, 0], e[:, 1]], np.r_[e[:, 1], e[:, 0]])), shape=(n, n)).tocsr()
    a = diags(1 / np.maximum(np.asarray(a.sum(1)).ravel(), 1e-12)) @ a
    for _ in range(smooth):
        u = .5 * u + .5 * (a @ u)
    u *= ok[u.argmax(1)]
    cut = np.sort(u, 1)[:, -most][:, None]
    u = np.where((u >= cut) & (u > .01), u, 0)
    u /= np.maximum(u.sum(1, keepdims=True), 1e-9)
    # small loose parts (buckles, buttons) move with one bone mix, so they keep their shape
    from scipy.sparse.csgraph import connected_components
    _, part = connected_components(a, directed=False)
    size = np.bincount(part)
    for k in np.nonzero(size < max(60, .004 * n))[0]:
        ids = np.nonzero(part == k)[0]
        if np.ptp(p[ids], 0).max() < .06 * np.ptp(v, 0).max():
            m = u[ids].mean(0)
            m[np.argsort(m)[:-most]] = 0
            u[ids] = m / m.sum()
    return u[key].astype(np.float32)


def place(v, heads, tails, facing, height, size=None):
    """-> 4x4 matrix: turns the character to +z, stands it on the ground and scales it to the wanted height in metres."""
    low = (v @ facing).min(0)
    high = (v @ facing).max(0)
    s = height / (size or (high[1] - low[1]))
    m = np.eye(4)
    m[:3, :3] = facing.T * s
    hip = heads[0] @ facing
    m[:3, 3] = -np.array([hip[0], low[1], hip[2]]) * s
    return m


def finish(dst, v, f, names, parents, heads, tails, w, facing, height, pose=None, kind="any", **more):
    m = place(v, heads, tails, facing, height)
    go = lambda p: p @ m[:3, :3].T + m[:3, 3]
    w = clean(v, f, w, names, parents)
    np.savez(dst, names=np.array(names), parents=np.array(parents), heads=go(heads), tails=go(tails), weights=w, matrix=m, kind=kind,
             pose=np.eye(3)[None].repeat(len(names), 0) if pose is None else pose, **more)


def nearest(v, samples, values):
    return values[cKDTree(samples).query(v)[1]]
