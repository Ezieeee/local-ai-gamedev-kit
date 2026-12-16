"""Small repairs of a triangle mesh (NumPy)."""
import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components


def fill_holes(v, f, most=400):
    """Closes holes whose rim has at most that many edges, with a fan around a new point in the middle."""
    n = len(v)
    e = np.concatenate([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]]).astype(np.int64)
    there = e[:, 0] * n + e[:, 1]
    rim = e[~np.isin(e[:, 1] * n + e[:, 0], there, assume_unique=False)]
    if not len(rim):
        return v, f
    _, part = connected_components(coo_matrix((np.ones(len(rim), np.int8), (rim[:, 0], rim[:, 1])), (n, n)), directed=False)
    part = part[rim[:, 0]]
    ids, part, count = np.unique(part, return_inverse=True, return_counts=True)
    ok = count[part] <= most
    middle = np.stack([np.bincount(part, v[rim[:, 0], i], len(ids)) for i in range(3)], 1) / count[:, None]
    new = np.stack([rim[ok, 1], rim[ok, 0], n + part[ok]], 1)
    return np.concatenate([v, middle.astype(v.dtype)]), np.concatenate([f, new.astype(f.dtype)])


def drop_dust(v, f, share=.0002):
    """Removes loose parts with very few faces and points that no face uses."""
    e = np.concatenate([f[:, :2], f[:, 1:]])
    _, part = connected_components(coo_matrix((np.ones(len(e), np.int8), (e[:, 0], e[:, 1])), (len(v), len(v))), directed=False)
    size = np.bincount(part[f[:, 0]], minlength=part.max() + 1)
    f = f[size[part[f[:, 0]]] >= share * len(f)]
    used, f = np.unique(f, return_inverse=True)
    return v[used], f.reshape(-1, 3)
