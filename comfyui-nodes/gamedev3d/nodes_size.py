"""Gives a finished model its real size: 1.80 m for a person, 0.75 m for a television."""
import json
import re
import struct

import numpy as np

from comfy_api.latest import IO, Types

from .nodes_words import CATEGORY, language_model, show, write

GUESS = """How high is this thing in real life, in centimetres, from its lowest to its highest point, the way it usually stands? Think of the usual size. A size in the text counts more than the usual one. Toys are as small as toys, not as large as what they look like.
Answer with one number only.
Examples:
a half-open cardboard box -> 35
a television on its stand -> 75
an office chair -> 110
a coffee mug -> 10
a wooden door -> 210
a medieval knight in armour -> 185
a small girl -> 115
a rag doll, a toy figure -> 35
a toy car -> 6
a ceiling lamp with its shade -> 35
a bedside lamp -> 45
a stack of old books -> 25
a heap of stones -> 60
a parked car -> 150
a wolf -> 85
a giant troll, 4 metres tall -> 400
an iron sword -> 100
a street lamp -> 500
a pine tree -> 1500"""


def read_glb(data):
    if data[:4] != b"glTF":
        raise ValueError("This box needs a GLB model. Connect the model of the TEXTURE box, or a GLB file of your own.")
    length = struct.unpack_from("<I", data, 12)[0]
    start = 20 + length
    return json.loads(data[20:start]), bytearray(data[start + 8:start + 8 + struct.unpack_from("<I", data, start)[0]]) if len(data) > start else bytearray()


def write_glb(gltf, binary):
    text = json.dumps(gltf, separators=(",", ":")).encode()
    text += b" " * (-len(text) % 4)
    binary = bytes(binary) + b"\0" * (-len(binary) % 4)
    out = struct.pack("<4sIIII", b"glTF", 2, 28 + len(text) + len(binary), len(text), 0x4E4F534A) + text
    return out + struct.pack("<II", len(binary), 0x004E4942) + binary


def matrix(node):
    if "matrix" in node:
        return np.array(node["matrix"], float).reshape(4, 4).T
    x, y, z, w = node.get("rotation", (0, 0, 0, 1))
    m = np.eye(4)
    m[:3, :3] = np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)], [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                          [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]]) * np.array(node.get("scale", (1, 1, 1)))
    m[:3, 3] = node.get("translation", (0, 0, 0))
    return m


def bounds(gltf):
    """Lowest and highest corner of everything in the file, in metres."""
    corners = []

    def visit(index, above):
        node = gltf["nodes"][index]
        here = above @ matrix(node)
        for p in gltf["meshes"][node["mesh"]]["primitives"] if "mesh" in node else ():
            a = gltf["accessors"][p["attributes"]["POSITION"]]
            box = np.array([[(a["min"], a["max"])[i >> k & 1][k] for k in range(3)] + [1] for i in range(8)], float)
            corners.append((box @ here.T)[:, :3])
        for child in node.get("children", ()):
            visit(child, here)
    for root in gltf["scenes"][gltf.get("scene", 0)]["nodes"]:
        visit(root, np.eye(4))
    if not corners:
        raise ValueError("There is no shape in this model.")
    corners = np.concatenate(corners)
    return corners.min(0), corners.max(0)


def resized(data, height):
    """The model this many metres high, standing on the floor in the middle -> (GLB, width, depth)."""
    gltf, binary = read_glb(data)
    low, high = bounds(gltf)
    k = height / max(high[1] - low[1], 1e-9)
    move = -np.array([(low[0] + high[0]) / 2, low[1], (low[2] + high[2]) / 2])
    scene = gltf["scenes"][gltf.get("scene", 0)]
    simple = not gltf.get("skins") and not gltf.get("animations") and all(np.allclose(matrix(n), np.eye(4)) for n in gltf["nodes"])
    if simple:                                                          # into the points themselves: then every program reads the right size
        for index in {p["attributes"]["POSITION"] for m in gltf["meshes"] for p in m["primitives"]}:
            a = gltf["accessors"][index]
            view = gltf["bufferViews"][a["bufferView"]]
            step = view.get("byteStride", 12) // 4
            points = np.frombuffer(binary, np.float32, (a["count"] - 1) * step + 3, view.get("byteOffset", 0) + a.get("byteOffset", 0))
            place = np.arange(a["count"])[:, None] * step + np.arange(3)
            new = ((points[place] + move) * k).astype(np.float32)
            points[place] = new
            a["min"], a["max"] = new.min(0).tolist(), new.max(0).tolist()
    else:
        gltf["nodes"].append({"name": "Size", "children": list(scene["nodes"]), "scale": [k] * 3, "translation": (move * k).tolist()})
        scene["nodes"] = [len(gltf["nodes"]) - 1]
    return write_glb(gltf, binary), float((high[0] - low[0]) * k), float((high[2] - low[2]) * k)


class RealSize(IO.ComfyNode):
    @classmethod
    def define_schema(cls):
        return IO.Schema(
            node_id="GameDev3DSize", display_name="Real Size", category=CATEGORY,
            description="Makes the model as high as the real thing and stands it on the floor. Takes no time, so you can change it without making the model again.",
            inputs=[
                IO.MultiType.Input("model_3d", types=[IO.File3DGLB, IO.File3DAny]),
                IO.Float.Input("height_m", default=0., min=0., max=1000., step=.01,
                               tooltip="Height in metres, for example 1.80 for a person, 0.75 for a television.\n0 = automatic: the usual height, guessed from the text. Without a text the model keeps its size."),
                IO.String.Input("what", default="", tooltip="What it is, for the automatic height: a television, a coffee mug. The text of box 0 can be connected here."),
            ],
            outputs=[IO.File3DGLB.Output(display_name="model_3d"), IO.Float.Output(display_name="height_m")],
            hidden=[IO.Hidden.unique_id],
        )

    @classmethod
    def execute(cls, model_3d, height_m, what=""):
        data, guessed = model_3d.get_bytes(), ""
        if not height_m and what.strip():
            answer = re.search(r"\d+(?:\.\d+)?", write(language_model(), GUESS, what.strip(), 1, 12, .1))
            if answer:
                height_m, guessed = min(max(float(answer[0]) / 100, .01), 300.), " (guessed, type another one if it is wrong)"
        if not height_m:
            low, high = bounds(read_glb(data)[0])
            show(cls, f"unchanged: {high[1] - low[1]:.2f} m high")
            return IO.NodeOutput(model_3d, float(high[1] - low[1]))
        data, wide, deep = resized(data, height_m)
        show(cls, f"{height_m:.2f} m high{guessed}\n{wide:.2f} m wide, {deep:.2f} m deep")
        from io import BytesIO
        return IO.NodeOutput(Types.File3D(BytesIO(data), "glb"), float(height_m))


NODES = [RealSize]
