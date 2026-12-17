"""Model -> skeleton -> motion -> GLB and FBX. One node, because only one thing has to be chosen: what should move it."""
import glob
import hashlib
import json
import os
import re

import numpy as np

import folder_paths
from comfy_api.latest import IO, Types

from . import nodes_size, run

CATEGORY = "3d/gamedev"
MOVES = ["off", "person: skeleton only", "person: motion from text", "creature: skeleton only", "creature: idle, walk, trot, run"]
PROMPTS = """idle: A person stands relaxed and looks around.
walk: A person walks forward at a normal pace.
run: A person runs forward.
attack: A person swings a sword from right to left with both hands."""


def blender():
    """blender.exe: from the environment, or the newest one that is installed."""
    given = os.environ.get("BLENDER_EXE")
    if given and os.path.isfile(given):
        return given
    found = []
    for root in (os.environ.get("ProgramFiles", r"C:\Program Files"), os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs")):
        found += glob.glob(os.path.join(glob.escape(root), "Blender Foundation", "Blender *", "blender.exe"))
    found += glob.glob(r"C:\Program Files (x86)\Steam\steamapps\common\Blender\blender.exe")
    if not found:
        raise ValueError("Blender was not found. It writes the files with the skeleton, so install it from https://www.blender.org (or set BLENDER_EXE to the full path of blender.exe). It does not have to run.")
    number = lambda p: [int(x) for x in re.findall(r"\d+", os.path.basename(os.path.dirname(p)))] or [0]
    return max(found, key=number)


def in_blender(*args):
    run.worker(None, model="Blender", program=[blender(), "-b", "--factory-startup", "--python-exit-code", "3", "-P", os.path.join(run.HERE, "workers", "blender_steps.py"), "--", *args])


def cache(kind, *what):
    """A place for a result that depends only on these values. The second time it is already there."""
    key = hashlib.sha256("\0".join(str(w) for w in (kind, *what)).encode()).hexdigest()[:20]
    folder = os.path.join(folder_paths.get_temp_directory(), "gamedev3d_" + kind)
    os.makedirs(folder, exist_ok=True)
    return os.path.join(folder, key)


def safe(name):
    return re.sub(r"[^\w-]+", "_", name.strip()).strip("_")[:40]


def read_prompts(text, seconds):
    """One line = one motion. "name: text". "a > b" = first a, then b. "(3s)" at the end of a part = its own length."""
    clips, used = [], set()
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        m = re.match(r"^([\w -]{1,30}):\s*(.+)$", line)
        name, line = (m[1], m[2]) if m else (" ".join(line.split()[:4]), line)
        parts, lengths = [], []
        for p in re.split(r"\s*>\s*", line):
            t = re.search(r"\((\d+(?:[.,]\d+)?)\s*s\)\s*$", p)
            lengths.append(min(max(float(t[1].replace(",", ".")) if t else seconds, 1.), 10.))
            parts.append((p[:t.start()] if t else p).strip())
        if not all(parts):
            raise ValueError(f"An empty motion text: {line}")
        base = name = safe(name) or "motion"
        i = 2
        while name.lower() in used:
            name, i = f"{base}_{i}", i + 1
        used.add(name.lower())
        clips.append({"name": name, "prompts": parts, "seconds": lengths})
    if not clips:
        raise ValueError("Write at least one motion, for example:\nwalk: A person walks forward.")
    return clips


class Move(IO.ComfyNode):
    @classmethod
    def define_schema(cls):
        return IO.Schema(
            node_id="GameDev3DMove", display_name="Skeleton and Motion", category=CATEGORY, is_output_node=True,
            description="Gives a model a skeleton and skin weights, moves it, and saves a GLB (drag it into Unreal 5.8) and an FBX in centimetres. Your own models work too.\n"
                        "A person gets 52 bones with fingers (Make-It-Animatable), everything else the bones that fit it (UniRig).",
            inputs=[
                IO.MultiType.Input("model_3d", types=[IO.File3DAny, IO.File3DGLB, IO.File3DFBX, IO.File3DOBJ, IO.File3DGLTF]),
                IO.Combo.Input("move", options=MOVES, default="off",
                               tooltip="person: two arms, two legs, arms away from the body (T or A pose).\ncreature: animals, monsters, robots. The animal's own steps need legs in pairs."),
                IO.String.Input("motions", multiline=True, default=PROMPTS,
                                tooltip="One line = one animation, in English.\n\"name: text\" gives it a name. \"a person walks > sits down\" = one after the other. \"(3s)\" at the end = its own length.\nFor creatures: leave it, all four steps are made."),
                IO.Float.Input("seconds", default=5., min=1., max=10., step=.5, tooltip="Length of a motion made from text."),
                IO.Int.Input("seed", default=1, min=0, max=0xffffffffffffffff, control_after_generate=True, tooltip="Another number = another take of the same text."),
                IO.Float.Input("height", default=1.8, min=0., max=100., step=.01, tooltip="Height of the finished model in metres. 0 = as it comes, for example from the box Real Size. Man 1.75 to 1.85, woman 1.60 to 1.70, a child of ten 1.40. Doors are 2.10 high, so a monster above 2.00 does not fit through."),
                IO.Boolean.Input("in_place", default=False, tooltip="On: the character stays at one spot (for blend spaces). Off: it really walks, the root bone carries the steps (root motion)."),
                IO.Boolean.Input("loop", default=False, tooltip="Cuts every motion so that its end runs into its beginning without a jump. Good for idle, walk and run, not for an attack."),
                IO.String.Input("filename_prefix", default="3d/animated", advanced=True),
                IO.Combo.Input("engine", options=run.ENGINES, default=run.ENGINES[0],
                               tooltip="Unreal: GLB and FBX with DirectX normal map and ORM.\nUnity: a folder \"Unity\" with an FBX in metres and the textures the way Unity reads them; bring it in with Tools > Local AI > Import.\nWith \"off\" above, Unity still gets the model, without a skeleton."),
                IO.Int.Input("lods", default=3, min=0, max=3, optional=True, tooltip="LOD: how many lighter versions are made for when the model is far away, with 50, 20 and 8 percent of the triangles. Unity switches between them by itself. For Unreal they are in the folder LOD; a model without a skeleton does not need them there, Nanite does it. 0 = none."),
            ],
            outputs=[IO.File3DAny.Output(display_name="model_3d")],
            hidden=[IO.Hidden.unique_id],
        )

    @classmethod
    def execute(cls, model_3d, move, motions, seconds, seed, height, in_place, loop, filename_prefix, engine=run.ENGINES[0], lods=3):
        if move == "off" and "Unity" not in engine:
            return IO.NodeOutput(model_3d)
        blender()                                                       # say it now and not after five minutes
        who, what = move.split(": ", 1) if move != "off" else ("", "")
        clips = read_prompts(motions, seconds) if what == "motion from text" else []
        data = model_3d.get_bytes()
        if not height:
            if data[:4] != b"glTF":
                raise ValueError("Type the height of the model in metres, for example 1.8.")
            low, high = nodes_size.bounds(nodes_size.read_glb(data)[0])
            height = round(float(high[1] - low[1]), 3)
        model = cache("model", hashlib.sha256(data).hexdigest()) + "." + (model_3d.format or "glb")
        if not os.path.exists(model):
            with open(model, "wb") as f:
                f.write(data)

        if move == "off":
            name, folder = cls.place(re.sub(r"animated$", "static", filename_prefix))
            target = os.path.join(folder, "Unity", f"{name}.fbx")
            cls.build({"model": model, "name": name, "height": height, "outputs": [], "unity": target, "motions": [], "lods": lods})
            return cls.done(f"no skeleton\noutput\\{os.path.relpath(target, folder_paths.get_output_directory())}", model_3d)

        # 1. skeleton
        rig = cache("rig", model, who, f"{height:.3f}") + ".npz"
        if not os.path.exists(rig):
            mesh = cache("mesh", model) + ".npz"
            if not os.path.exists(mesh):
                in_blender("extract", model, mesh)
            part = rig[:-4] + "_new.npz"
            if who == "person":
                run.need("make-it-animatable", model="Make-It-Animatable (skeletons for people)")
                run.worker("rig_human.py", mesh, part, model="Make-It-Animatable", options={"height": height})
            else:
                run.need("unirig", model="UniRig (skeletons for creatures)")
                run.worker("rig_any.py", mesh, part, model="UniRig", options={"height": height})
            os.replace(part, rig)

        # 2. motions
        ready = []
        if what == "motion from text":
            run.need("kimodo", model="Kimodo (motion from text)")
            for c in clips:
                c["file"] = cache("motion", json.dumps([c["prompts"], c["seconds"], seed])) + ".npz"
            new = [c for c in clips if not os.path.exists(c["file"])]
            if new:
                run.worker("motion_text.py", "-", "-", model="Kimodo", options={"clips": new, "seed": seed % 2 ** 31})
            ready = [{"name": c["name"], "file": c["file"]} for c in clips]
        moved = cache("moved", rig, what, json.dumps(ready), in_place, loop)
        names = [m["name"] for m in ready]
        if ready:
            run.worker("motion_apply.py", rig, moved, model="The motion step", options={"motions": ready, "in_place": in_place, "loop": loop, "lock_feet": True})
        elif what.startswith("idle"):
            names = ["idle", "walk", "trot", "run"]
            run.worker("motion_creature.py", rig, moved, model="The motion step", options={"motions": names, "in_place": in_place})

        # 3. files
        name, folder = cls.place(filename_prefix)
        files = [os.path.join(folder, f"{name}.{kind}") for kind in ("fbx", "glb")] if "Unreal" in engine else [os.path.join(folder, f"{name}.glb")]
        unity = os.path.join(folder, "Unity", f"{name}.fbx") if "Unity" in engine else None
        cls.build({"model": model, "rig": rig, "name": name, "fps": 30, "lods": lods, "outputs": files, "unity": unity, "root_motion": not in_place,
                   "person": who == "person", "loop": loop or what.startswith("idle"), "motions": [{"name": n, "file": os.path.join(moved, n + ".npz")} for n in names]})
        bones = len(np.load(rig)["names"])
        text = f"{bones} bones" + (f", {len(names)} motion{'s' * (len(names) > 1)}: {', '.join(names)}" if names else "")
        for p in ([files[0]] if "Unreal" in engine else []) + ([unity] if unity else []):
            text += f"\noutput\\{os.path.relpath(p, folder_paths.get_output_directory())}"
        return cls.done(text, Types.File3D(files[-1], "glb"))

    @staticmethod
    def place(prefix):
        """A new, numbered folder in output."""
        folder, name, *_ = folder_paths.get_save_image_path(prefix, folder_paths.get_output_directory())
        number = 1
        while os.path.exists(os.path.join(folder, f"{name}_{number:05}")):
            number += 1
        name = f"{name}_{number:05}"
        os.makedirs(os.path.join(folder, name))
        return name, os.path.join(folder, name)

    @staticmethod
    def build(job):
        path = run.temp("job.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(job, f)
        in_blender("build", path)
        for p in job["outputs"] + [job["unity"]] * bool(job["unity"]):
            if not os.path.exists(p):
                raise RuntimeError(f"Blender did not write {p}")

    @classmethod
    def done(cls, text, model):
        print("[gamedev3d] " + text.replace("\n", " -> "))
        if cls.hidden.unique_id:
            from server import PromptServer
            PromptServer.instance.send_progress_text(text, cls.hidden.unique_id)
        return IO.NodeOutput(model)


NODES = [Move]
