"""Puts one or more motions on a rigged character. in.npz = rig.npz, out = folder. Options: motions [{file, name}], in_place, loop, lock_feet."""
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import numpy as np                                                      # noqa: E402

import common                                                           # noqa: E402
from retarget import loop, retarget                                     # noqa: E402

rig, out, opt = common.start()
rig = dict(np.load(rig))
os.makedirs(out, exist_ok=True)
for i, m in enumerate(opt["motions"]):
    common.progress(i / len(opt["motions"]), "moving the skeleton: " + m["name"])
    motion = dict(np.load(m["file"]))
    if opt.get("loop"):
        motion = loop(motion)
    R, root = retarget(rig, motion, opt.get("in_place", False), opt.get("lock_feet", True))
    np.savez(os.path.join(out, m["name"] + ".npz"), rotations=R.astype(np.float32), root=root.astype(np.float32), fps=int(motion["fps"]))
common.progress(1., "done")
