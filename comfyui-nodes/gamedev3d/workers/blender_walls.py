"""Runs inside Blender:  blender -b --factory-startup -P blender_walls.py -- job.json
Makes the parts of a wall (wall_tools.py) into GLB and FBX files. Every door leaf has its origin at the hinge.

job: parts (npz with v, uv, m for every part), list [{name, at, turn, bevel, materials}], materials {name: {file kind: png}}, outputs [{file, engine, parts}], boxes"""
import json
import math
import os
import sys

import bpy
import bmesh
import numpy as np
from mathutils import Matrix, Vector


def material(name, files, unity, glb):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nodes, links = m.node_tree.nodes, m.node_tree.links
    shader = next(n for n in nodes if n.type == "BSDF_PRINCIPLED")
    if name.endswith("_Glass"):
        shader.inputs["Base Color"].default_value = (.78, .86, .86, 1)
        shader.inputs["Alpha"].default_value = .22
        shader.inputs["Roughness"].default_value = .06
        m.surface_render_method = "BLENDED"
        return m

    def picture(kind, colour=False):
        node = nodes.new("ShaderNodeTexImage")
        node.image = bpy.data.images.load(files[kind], check_existing=True)
        node.image.colorspace_settings.name = "sRGB" if colour else "Non-Color"
        return node.outputs["Color"]
    links.new(picture("BC", True), shader.inputs["Base Color"])
    bump = nodes.new("ShaderNodeNormalMap")
    links.new(picture("N_GL" if unity or glb else "N"), bump.inputs["Color"])
    links.new(bump.outputs["Normal"], shader.inputs["Normal"])
    if glb:                                                             # FBX has no place for it, there the engine takes the PNG
        split = nodes.new("ShaderNodeSeparateColor")
        links.new(picture("ORM"), split.inputs["Color"])
        links.new(split.outputs["Green"], shader.inputs["Roughness"])
        links.new(split.outputs["Blue"], shader.inputs["Metallic"])
        group = bpy.data.node_groups.get("glTF Material Output") or bpy.data.node_groups.new("glTF Material Output", "ShaderNodeTree")
        if not group.interface.items_tree:
            group.interface.new_socket("Occlusion", in_out="INPUT", socket_type="NodeSocketFloat")
        out = nodes.new("ShaderNodeGroup")
        out.node_tree = group
        links.new(split.outputs["Red"], out.inputs["Occlusion"])
    return m


def mesh(part, data, unit, made):
    """Metres, y up -> Blender, z up."""
    v, uv = data[part["name"] + ".v"].reshape(-1, 3), data[part["name"] + ".uv"].reshape(-1, 2)
    v = np.stack([v[:, 0], -v[:, 2], v[:, 1]], 1) * unit
    me = bpy.data.meshes.new(part["name"])
    me.from_pydata(v.tolist(), [], np.arange(len(v)).reshape(-1, 4).tolist())
    layer = me.uv_layers.new(name="UVMap")
    layer.data.foreach_set("uv", uv.astype(np.float32).ravel())
    for name in part["materials"]:
        me.materials.append(made[name])
    me.polygons.foreach_set("material_index", data[part["name"] + ".m"].astype(np.int32))
    if part["bevel"]:                                                   # the corners of every box are joined, so that its edges can be rounded
        bm = bmesh.new()
        bm.from_mesh(me)
        bm.faces.ensure_lookup_table()
        owner = data[part["name"] + ".box"]
        target = {}
        for box in np.unique(owner):
            near = {}
            for f in np.nonzero(owner == box)[0]:
                for x in bm.faces[f].verts:
                    key = tuple(round(c / unit, 5) for c in x.co)
                    if key in near:
                        target[x] = near[key]
                    else:
                        near[key] = x
        bmesh.ops.weld_verts(bm, targetmap=target)
        bm.to_mesh(me)
        bm.free()
    me.validate()
    o = bpy.data.objects.new(part["name"], me)
    bpy.context.scene.collection.objects.link(o)
    if part["bevel"]:
        b = o.modifiers.new("Bevel", "BEVEL")
        b.width, b.segments, b.limit_method, b.angle_limit = part["bevel"] * unit, 2, "ANGLE", math.radians(40)
        b.harden_normals, b.use_clamp_overlap = True, True
        bpy.context.view_layer.objects.active = o
        o.select_set(True)
        me.shade_smooth()
        bpy.ops.object.modifier_apply(modifier="Bevel")
        o.select_set(False)
    return o


def build(job):
    data = np.load(job["parts"])
    for out in job["outputs"]:
        bpy.ops.wm.read_factory_settings(use_empty=True)
        glb, unity = out["file"].endswith(".glb"), out["engine"] == "Unity"
        unit = 1. if glb else 100.
        scene = bpy.context.scene
        scene.unit_settings.system = "METRIC"
        scene.unit_settings.scale_length = 1 / unit
        used = {m for p in job["list"] if p["name"] in out["parts"] for m in p["materials"]}
        made = {name: material(name, job["materials"][name], unity, glb) for name in sorted(used)}
        alone = len(out["parts"]) == 1                                  # a file of its own: the part stands at its origin
        for p in job["list"]:
            if p["name"] not in out["parts"]:
                continue
            o = mesh(p, data, unit, made)
            if not alone:
                x, y, z = p["at"]
                o.matrix_world = Matrix.Translation(Vector((x, -z, y)) * unit) @ Matrix.Rotation(math.radians(p["turn"]), 4, "Z")
            if p["name"] == "Wall" and out["engine"] == "Unreal" and not glb:
                for i, (x0, x1, y0, y1, z0, z1) in enumerate(job["boxes"]):                       # Unreal reads these as the collision
                    bm = bmesh.new()
                    bmesh.ops.create_cube(bm, size=1)
                    me = bpy.data.meshes.new(f"UCX_Wall_{i:02}")
                    bm.to_mesh(me)
                    bm.free()
                    box = bpy.data.objects.new(me.name, me)
                    me.transform(Matrix.Translation(Vector(((x0 + x1) / 2, -(z0 + z1) / 2, (y0 + y1) / 2)) * unit) @ Matrix.Diagonal(((x1 - x0) * unit, (z1 - z0) * unit, (y1 - y0) * unit, 1)))
                    scene.collection.objects.link(box)
        os.makedirs(os.path.dirname(out["file"]), exist_ok=True)
        if glb:
            bpy.ops.export_scene.gltf(filepath=out["file"], export_format="GLB", export_animations=False, export_tangents=False)
        else:
            bpy.ops.export_scene.fbx(filepath=out["file"], object_types={"MESH"}, mesh_smooth_type="FACE", use_tspace=True, bake_anim=False,
                                     path_mode="STRIP" if unity else "COPY", embed_textures=not unity, apply_scale_options="FBX_SCALE_NONE")
        print("SAVED", out["file"], flush=True)


if __name__ == "__main__":
    build(json.load(open(sys.argv[sys.argv.index("--") + 1], encoding="utf-8")))
