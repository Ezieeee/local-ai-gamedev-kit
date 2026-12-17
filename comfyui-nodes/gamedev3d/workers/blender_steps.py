"""Runs inside Blender:  blender -b --factory-startup -P blender_steps.py -- extract model.glb mesh.npz
                         blender -b --factory-startup -P blender_steps.py -- build job.json"""
import json
import math
import os
import sys

import bmesh
import bpy
import numpy as np
from mathutils import Matrix, Vector

TO_YUP = np.array([[1, 0, 0], [0, 0, 1], [0, -1, 0]], dtype=float)      # Blender (z up) -> glTF (y up)


def load(path):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    kind = os.path.splitext(path)[1].lower()
    if kind in (".glb", ".gltf"):
        bpy.ops.import_scene.gltf(filepath=path)
    elif kind == ".fbx":
        bpy.ops.import_scene.fbx(filepath=path)
    elif kind == ".obj":
        bpy.ops.wm.obj_import(filepath=path)
    elif kind in (".usd", ".usda", ".usdc", ".usdz"):
        bpy.ops.wm.usd_import(filepath=path)
    else:
        raise SystemExit(f"unknown model format: {kind}")
    meshes = [o for o in bpy.context.scene.objects if o.type == "MESH" and len(o.data.polygons)]
    if not meshes:
        raise SystemExit("the file has no mesh")
    bpy.ops.object.select_all(action="DESELECT")
    for o in meshes:                                                    # one mesh, no parents, no transforms
        world = o.matrix_world.copy()
        o.parent = None
        o.matrix_world = world
        for m in list(o.modifiers):
            o.modifiers.remove(m)
        o.vertex_groups.clear()
        o.select_set(True)
    bpy.context.view_layer.objects.active = meshes[0]
    if len(meshes) > 1:
        bpy.ops.object.join()
    o = bpy.context.view_layer.objects.active
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
    for x in list(bpy.context.scene.objects):
        if x is not o:
            bpy.data.objects.remove(x, do_unlink=True)
    return o


def points(me):
    v = np.empty(len(me.vertices) * 3, dtype=np.float32)
    me.vertices.foreach_get("co", v)
    return v.reshape(-1, 3).astype(float)


def extract(path, out):
    me = load(path).data
    me.calc_loop_triangles()
    f = np.empty(len(me.loop_triangles) * 3, dtype=np.int32)
    me.loop_triangles.foreach_get("vertices", f)
    n = np.empty(len(me.vertices) * 3, dtype=np.float32)
    me.vertex_normals.foreach_get("vector", n)
    np.savez(out, v=points(me) @ TO_YUP.T, f=f.reshape(-1, 3), n=n.reshape(-1, 3) @ TO_YUP.T)


def image_of(socket, depth=0):
    """The picture that feeds an input of a material, also through a normal map or a channel splitter."""
    if not socket.is_linked or depth > 6:
        return None
    node = socket.links[0].from_node
    if node.type == "TEX_IMAGE":
        return node if node.image else None
    return next((t for t in (image_of(i, depth + 1) for i in node.inputs) if t), None)


def write_textures(o, folder, name, unity=False):
    """PNG files. Unreal: color, normal (DirectX) and ORM. Unity: color, normal (OpenGL), metallic + smoothness in alpha, occlusion. Color and normal also go into the FBX, which needs real file names."""
    def save(image, pixels, kind, part):
        new = bpy.data.images.new(f"T_{name}{part}_{kind}", *image.size, alpha=True)
        new.colorspace_settings.name = image.colorspace_settings.name
        new.pixels.foreach_set(pixels.ravel())
        new.file_format = "PNG"
        new.filepath_raw = os.path.join(folder, f"T_{name}{part}_{kind}.png")
        new.save()
        return new

    def read(image):
        a = np.empty(image.size[0] * image.size[1] * 4, dtype=np.float32)
        image.pixels.foreach_get(a)
        return a.reshape(-1, 4)

    mats = [m for m in o.data.materials if m and m.node_tree]
    for i, m in enumerate(mats):
        part = f"_{i + 1}" if len(mats) > 1 else ""
        shader = next((n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None)
        if shader is None:
            continue
        color, normal, rough, metal = (image_of(shader.inputs[k]) for k in ("Base Color", "Normal", "Roughness", "Metallic"))
        os.makedirs(folder, exist_ok=True)
        if rough or metal:
            source = (rough or metal).image
            a = read(source)
            orm = np.ones_like(a)
            occlusion = next((image_of(n.inputs["Occlusion"]) for n in m.node_tree.nodes if n.type == "GROUP" and "Occlusion" in n.inputs), None)
            if occlusion and tuple(occlusion.image.size) == tuple(source.size):
                orm[:, 0] = read(occlusion.image)[:, 0]
            orm[:, 1] = a[:, 1] if rough else shader.inputs["Roughness"].default_value
            orm[:, 2] = a[:, 2] if metal else shader.inputs["Metallic"].default_value
            if unity:
                save(source, np.concatenate([np.repeat(orm[:, :1], 3, 1), np.ones_like(orm[:, :1])], 1), "AO", part)
                save(source, np.concatenate([np.repeat(orm[:, 2:3], 3, 1), 1 - orm[:, 1:2]], 1).astype(np.float32), "MS", part)
            else:
                save(source, orm, "ORM", part)
        if normal:
            a = read(normal.image)
            if not unity:
                a[:, 1] = 1 - a[:, 1]                                   # glTF and Unity have green upwards, Unreal downwards
            normal.image = save(normal.image, a, "N", part)
        if color:
            color.image = save(color.image, read(color.image), "BC", part)


def lighter(o, count):
    """The same model with 50, 20 and 8 percent of its triangles, for when it is far away. The texture and the skin weights stay."""
    made = []
    for share in (.5, .2, .08)[:count]:
        if len(o.data.polygons) * share < 100:
            break
        p = o.copy()
        p.data = o.data.copy()
        bpy.context.scene.collection.objects.link(p)
        bpy.ops.object.select_all(action="DESELECT")
        bpy.context.view_layer.objects.active = p
        p.select_set(True)
        bm = bmesh.new()
        bm.from_mesh(p.data)
        bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=max(p.dimensions) * 1e-6)                # the texture seams are open in a GLB and would tear
        bm.to_mesh(p.data)
        bm.free()
        bpy.ops.mesh.customdata_custom_splitnormals_clear()
        m = p.modifiers.new("Decimate", "DECIMATE")
        m.ratio, m.use_collapse_triangulate = share, True
        while p.modifiers[0] != m:                                      # before the skeleton
            bpy.ops.object.modifier_move_up(modifier=m.name)
        bpy.ops.object.modifier_apply(modifier=m.name)
        bpy.ops.object.shade_smooth_by_angle(angle=math.radians(50))
        p.name = p.data.name = f"{o.name}_LOD{len(made) + 1}"
        made.append(p)
    return made


def build(job):
    for target in [*job["outputs"], *([job["unity"]] if job.get("unity") else [])]:                                        # FBX in centimetres, GLB in metres
        unity = target == job.get("unity")
        unit = 100. if target.endswith(".fbx") else 1.
        o = load(job["model"])
        scene = bpy.context.scene
        scene.unit_settings.system = "METRIC"
        scene.unit_settings.scale_length = 1 / unit
        if "rig" not in job:                                            # only for Unity: the model as it is, at its height
            v = points(o.data)
            low, high = v.min(0), v.max(0)
            k = job["height"] * unit / max(high[2] - low[2], 1e-6)
            o.data.transform(Matrix.Scale(k, 4) @ Matrix.Translation((-(low[0] + high[0]) / 2, -(low[1] + high[1]) / 2, -low[2])))
            o.name = o.data.name = job["name"]
            os.makedirs(os.path.dirname(target), exist_ok=True)
            write_textures(o, os.path.join(os.path.dirname(target), "textures"), job["name"], True)
            if lighter(o, job.get("lods", 0)):                          # Unity makes a LOD Group out of these names
                o.name = o.data.name = job["name"] + "_LOD0"
            bpy.ops.export_scene.fbx(filepath=target, object_types={"MESH"}, mesh_smooth_type="FACE", use_tspace=True, bake_anim=False, path_mode="STRIP", apply_scale_options="FBX_SCALE_NONE")
            print("SAVED", target, flush=True)
            continue
        rig = np.load(job["rig"])
        names = [str(n) for n in rig["names"]]
        prefix = job.get("prefix", "")
        yup = Matrix(TO_YUP.tolist()).to_4x4()
        put = Matrix.Diagonal((unit, unit, unit, 1)) @ yup.transposed() @ Matrix(rig["matrix"].tolist()) @ yup
        o.data.transform(put)
        o.data.update()
        o.name = o.data.name = job["name"]
        back = lambda p: np.asarray(p) @ TO_YUP * unit                  # to Blender's axes
        heads, tails, parents = back(rig["heads"]), back(rig["tails"]), rig["parents"]

        data = bpy.data.armatures.new("Armature")
        arm = bpy.data.objects.new("Armature", data)                    # Unreal leaves an object with this name out of the skeleton
        scene.collection.objects.link(arm)
        bpy.context.view_layer.objects.active = arm
        bpy.ops.object.mode_set(mode="EDIT")
        root = data.edit_bones.new("root")
        root.head, root.tail = (0, 0, 0), (0, -.15 * unit, 0)
        root.use_deform = False
        made = []
        size = np.ptp(points(o.data), 0).max()
        for i, n in enumerate(names):
            b = data.edit_bones.new(prefix + n)
            b.head = heads[i]
            b.tail = tails[i] if np.linalg.norm(tails[i] - heads[i]) > .004 * size else heads[i] + [0, 0, .02 * size]
            b.parent = made[parents[i]] if parents[i] >= 0 else root
            b.align_roll(Vector((0, -1, 0)) if abs(b.vector.normalized().y) < .9 else Vector((0, 0, 1)))
            made.append(b)
        bones = [b.name for b in made]
        bpy.ops.object.mode_set(mode="OBJECT")

        o.parent = arm
        o.modifiers.new("Armature", "ARMATURE").object = arm
        w = rig["weights"]
        for i, n in enumerate(bones):
            g = o.vertex_groups.new(name=n)
            ids = np.nonzero(w[:, i])[0]
            level = np.round(w[ids, i] * 1000).astype(int)              # points with equal weight go in together
            for q in np.unique(level):
                if q:
                    g.add(ids[level == q].tolist(), q / 1000, "REPLACE")

        fps = job.get("fps", 30)
        scene.render.fps = fps
        B = np.array([data.bones["root"].matrix_local, *(data.bones[n].matrix_local for n in bones)])
        up = np.r_[-1, parents + 1]
        longest = 1
        fbx = unit != 1.
        # Unreal takes the first frame of the first animation in an FBX as the pose the skin was made in, so that has to be the model's own pose.
        for m in [{"name": "bind_pose"}] * (fbx and bool(job["motions"])) + job["motions"]:
            d = np.load(m["file"]) if "file" in m else {"rotations": np.tile(np.eye(3), (2, len(bones), 1, 1)), "root": np.tile(rig["heads"][:1], (2, 1))}
            R, hips = d["rotations"], d["root"]
            T = len(R)
            R = TO_YUP.T @ R @ TO_YUP
            hips = back(hips)
            M = np.tile(np.eye(4), (T, len(B), 1, 1))
            if job.get("root_motion", True) and "file" in m:
                M[:, 0, :2, 3] = hips[:, :2]                            # the root bone carries the steps, the hips only the body
            at = np.zeros((T, len(bones), 3))
            for i, p in enumerate(parents):
                at[:, i] = hips if p < 0 else at[:, p] + np.einsum("tij,j->ti", R[:, p], heads[i] - heads[p])
            M[:, 1:, :3, :3] = R
            M[:, 1:, :3, 3] = at - np.einsum("tkij,kj->tki", R, heads)
            M = M @ B
            basis = np.empty_like(M)
            for i, p in enumerate(up):
                basis[:, i] = np.linalg.inv(B[i]) @ M[:, i] if p < 0 else np.linalg.inv(np.linalg.inv(B[p]) @ B[i]) @ np.linalg.inv(M[:, p]) @ M[:, i]
            action = bpy.data.actions.new(m["name"])
            action.use_fake_user = True
            slot = action.slots.new(id_type="OBJECT", name="Armature")
            bag = action.layers.new("motion").strips.new(type="KEYFRAME").channelbag(slot, ensure=True)
            frames = np.arange(T, dtype=np.float32) + 1
            longest = max(longest, T)

            def keys(path, values):
                for k in range(values.shape[1]):
                    c = bag.fcurves.new(path, index=k)
                    c.keyframe_points.add(T)
                    c.keyframe_points.foreach_set("co", np.stack([frames, values[:, k].astype(np.float32)], 1).ravel())
                    c.keyframe_points.foreach_set("interpolation", np.ones(T, dtype=np.int32))
                    c.update()

            for i, n in enumerate(["root", *bones]):
                q = np.array([Matrix(x.tolist()).to_quaternion() for x in basis[:, i, :3, :3]])
                for t in range(1, T):
                    if np.dot(q[t], q[t - 1]) < 0:
                        q[t] *= -1
                keys(f'pose.bones["{n}"].rotation_quaternion', q)
                if i < 2:
                    keys(f'pose.bones["{n}"].location', basis[:, i, :3, 3])
            arm.animation_data_create()
            track = arm.animation_data.nla_tracks.new()
            track.name = m["name"]
            strip = track.strips.new(m["name"], 1, action)
            strip.action_slot = slot
            track.mute = not fbx and len(job["motions"]) > 1            # the FBX exporter leaves out muted tracks
        if job["motions"]:
            scene.frame_start, scene.frame_end = 1, longest
        os.makedirs(os.path.dirname(target), exist_ok=True)
        if fbx:
            write_textures(o, os.path.join(os.path.dirname(target), "textures"), job["name"], unity)
            lods = lighter(o, job.get("lods", 0))
            if unity and lods:
                o.name = o.data.name = job["name"] + "_LOD0"
            elif lods:                                                  # Unreal takes every level as a file of its own
                os.makedirs(os.path.join(os.path.dirname(target), "LOD"), exist_ok=True)
                for p in lods:
                    bpy.ops.object.select_all(action="DESELECT")
                    arm.select_set(True)
                    p.select_set(True)
                    bpy.ops.export_scene.fbx(filepath=os.path.join(os.path.dirname(target), "LOD", p.name + ".fbx"), use_selection=True, object_types={"ARMATURE", "MESH"}, add_leaf_bones=False,
                                             mesh_smooth_type="FACE", use_tspace=True, bake_anim=False, path_mode="STRIP", apply_scale_options="FBX_SCALE_NONE")
                for p in lods:
                    bpy.data.objects.remove(p, do_unlink=True)
            bpy.ops.export_scene.fbx(filepath=target, object_types={"ARMATURE", "MESH"}, add_leaf_bones=False, mesh_smooth_type="FACE", use_tspace=True,
                                     bake_anim=bool(job["motions"]), bake_anim_use_nla_strips=True, bake_anim_use_all_actions=False,
                                     bake_anim_force_startend_keying=True, bake_anim_simplify_factor=0., path_mode="STRIP" if unity else "COPY", embed_textures=not unity,
                                     apply_scale_options="FBX_SCALE_NONE")
        else:
            bpy.ops.export_scene.gltf(filepath=target, export_format="GLB", export_animations=bool(job["motions"]), export_animation_mode="NLA_TRACKS",
                                      export_skins=True, export_def_bones=False, export_tangents=False)
        print("SAVED", target, flush=True)
    if job.get("unity"):                                                # what the importer in Unity cannot see in an FBX
        with open(os.path.join(os.path.dirname(job["unity"]), "model.json"), "w", encoding="utf-8") as f:
            json.dump({"name": job["name"], "person": bool(job.get("person")), "skeleton": "rig" in job, "root_motion": bool(job.get("root_motion")), "loop": bool(job.get("loop")),
                       "motions": [m["name"] for m in job["motions"]]}, f, indent=2)


if __name__ == "__main__":
    a = sys.argv[sys.argv.index("--") + 1:]
    if a[0] == "extract":
        extract(a[1], a[2])
    else:
        build(json.load(open(a[1], encoding="utf-8")))
