"""Brings the models, characters and walls made in ComfyUI into the open Unreal project.

In Unreal: Tools > Execute Python Script... and choose this file. Or in the Output Log, with Cmd set to Python:
    C:/AI/unreal-models.py                       the newest model
    C:/AI/unreal-models.py asylum_back_00001     this one, again if it is already there
    C:/AI/unreal-models.py all                   everything that is not in the project yet
Needs the "Python Editor Script Plugin" (Edit > Plugins).

Everything goes to /Game/Models/<Name>.
A wall      every part is a Static Mesh with its collision, BP_<Name> is the whole wall; each door leaf is a component that
            turns at its hinge (change its Yaw).
A model     Static Mesh with Nanite, and LODs for where Nanite is off.
A character Skeletal Mesh with its skeleton, its motions and LODs.
"""
import glob
import json
import os
import sys

import unreal

HERE = os.path.dirname(os.path.abspath(__file__))
SOURCES = [os.path.join(HERE, *x) for x in (("ComfyUI", "ComfyUI", "output", "3d"), ("output", "3d"))]
TARGET = "/Game/Models"
C, S = unreal.TextureCompressionSettings, unreal.MaterialSamplerType
# map: compression, sampler type, [(output of the texture, material property)]
MAPS = {
    "BC": (C.TC_DEFAULT, S.SAMPLERTYPE_COLOR, [("RGB", "MP_BASE_COLOR")]),
    "ORM": (C.TC_MASKS, S.SAMPLERTYPE_MASKS, [("R", "MP_AMBIENT_OCCLUSION"), ("G", "MP_ROUGHNESS"), ("B", "MP_METALLIC")]),
    "N": (C.TC_NORMALMAP, S.SAMPLERTYPE_NORMAL, [("RGB", "MP_NORMAL")]),
}
LODS = [(1., 1.), (.5, .35), (.2, .12), (.08, .04)]                     # share of the triangles, height on the screen from which it is used
edit, assets = unreal.MaterialEditingLibrary, unreal.EditorAssetLibrary
tools = unreal.AssetToolsHelpers.get_asset_tools()


def bring(path, folder, options=None):
    """-> the assets that came out of one file"""
    task = unreal.AssetImportTask()
    task.set_editor_properties({"filename": path, "destination_path": folder, "automated": True, "replace_existing": True, "save": False})
    if options:
        task.set_editor_property("options", options)
    tools.import_asset_tasks([task])
    found = [assets.load_asset(p) for p in task.get_editor_property("imported_object_paths")]
    if not found:
        raise RuntimeError(f"could not import {path}")
    return found


def texture(path, folder, kind):
    made = next(x for x in bring(path, folder) if isinstance(x, unreal.Texture2D))
    compression, sampler, _ = MAPS[kind]
    made.set_editor_properties({"srgb": sampler == S.SAMPLERTYPE_COLOR, "compression_settings": compression, "flip_green_channel": False, "virtual_texture_streaming": False})
    assets.save_loaded_asset(made)
    return made


def asset(name, folder, kind, factory):
    path = f"{folder}/{name}"
    return assets.load_asset(path) if assets.does_asset_exist(path) else tools.create_asset(name, folder, kind, factory)


def node(material, kind, x, y, **values):
    made = edit.create_material_expression(material, kind, x, y)
    made.set_editor_properties(values)
    return made


def glass(name, folder):
    m = asset(name, folder, unreal.Material, unreal.MaterialFactoryNew())
    edit.delete_all_material_expressions(m)
    m.set_editor_properties({"blend_mode": unreal.BlendMode.BLEND_TRANSLUCENT, "two_sided": True, "translucency_lighting_mode": unreal.TranslucencyLightingMode.TLM_SURFACE_PER_PIXEL_LIGHTING})
    colour = node(m, unreal.MaterialExpressionVectorParameter, -500, 0, parameter_name="Colour", default_value=unreal.LinearColor(.55, .66, .64, 1))
    edit.connect_material_property(colour, "", unreal.MaterialProperty.MP_BASE_COLOR)
    for i, (what, value, target) in enumerate((("Opacity", .16, "MP_OPACITY"), ("Roughness", .08, "MP_ROUGHNESS"), ("Specular", .6, "MP_SPECULAR"))):
        edit.connect_material_property(node(m, unreal.MaterialExpressionScalarParameter, -500, 200 + 120 * i, parameter_name=what, default_value=value), "", getattr(unreal.MaterialProperty, target))
    edit.recompile_material(m)
    assets.save_loaded_asset(m)
    return m


def surface(name, folder, pictures, base):
    """A material from T_<base>_BC, _N and _ORM."""
    m = asset(name, folder, unreal.Material, unreal.MaterialFactoryNew())
    edit.delete_all_material_expressions(m)
    for row, (kind, (_, sampler, wires)) in enumerate(MAPS.items()):
        path = os.path.join(pictures, f"T_{base}_{kind}.png")
        if os.path.isfile(path):
            sample = node(m, unreal.MaterialExpressionTextureSampleParameter2D, -500, row * 280 - 250, parameter_name=kind, texture=texture(path, f"{folder}/Textures", kind), sampler_type=sampler)
            for output, target in wires:
                edit.connect_material_property(sample, output, getattr(unreal.MaterialProperty, target))
    edit.recompile_material(m)
    assets.save_loaded_asset(m)
    return m


def fbx(skeleton):
    o = unreal.FbxImportUI()
    o.set_editor_properties({"import_mesh": True, "import_materials": False, "import_textures": False, "import_as_skeletal": skeleton, "import_animations": skeleton,
                             "automated_import_should_detect_type": False, "mesh_type_to_import": unreal.FBXImportType.FBXIT_SKELETAL_MESH if skeleton else unreal.FBXImportType.FBXIT_STATIC_MESH})
    data = o.skeletal_mesh_import_data if skeleton else o.static_mesh_import_data
    data.set_editor_property("normal_import_method", unreal.FBXNormalImportMethod.FBXNIM_IMPORT_NORMALS)
    if not skeleton:
        data.set_editor_properties({"combine_meshes": True, "auto_generate_collision": False, "one_convex_hull_per_ucx": True})
    return o


def dress(mesh, materials):
    """Gives every slot the material with its name."""
    for i, slot in enumerate(mesh.get_editor_property("static_materials")):
        own = str(slot.get_editor_property("material_slot_name"))
        mesh.set_material(i, materials.get(own) or next((m for n, m in materials.items() if own.startswith(n)), None) or next(iter(materials.values())))


def blueprint(name, folder, parts):
    """One actor from [(name, mesh, place, yaw)]."""
    path = f"{folder}/{name}"
    if assets.does_asset_exist(path):
        assets.delete_asset(path)
    factory = unreal.BlueprintFactory()
    factory.set_editor_property("parent_class", unreal.Actor)
    made = tools.create_asset(name, folder, unreal.Blueprint, factory)
    system, library = unreal.get_engine_subsystem(unreal.SubobjectDataSubsystem), unreal.SubobjectDataBlueprintFunctionLibrary
    root = system.k2_gather_subobject_data_for_blueprint(made)[0]
    for part, mesh, place, yaw in parts:
        handle, reason = system.add_new_subobject(unreal.AddNewSubobjectParams(parent_handle=root, new_class=unreal.StaticMeshComponent, blueprint_context=made))
        if not library.is_handle_valid(handle):
            raise RuntimeError(f"{part}: {reason}")
        system.rename_subobject(handle, unreal.Text(part))
        component = library.get_associated_object(library.get_data(handle))
        component.set_editor_properties({"static_mesh": mesh, "relative_location": place, "relative_rotation": unreal.Rotator(0, 0, yaw)})
        if "Leaf" in part:
            component.set_editor_property("mobility", unreal.ComponentMobility.MOVABLE)
    unreal.BlueprintEditorLibrary.compile_blueprint(made)
    assets.save_loaded_asset(made)
    return made


def wall(name, source, folder):
    with open(os.path.join(source, "wall.json"), encoding="utf-8") as f:
        info = json.load(f)
    materials = {}
    for m in sorted({m for p in info["parts"] for m in p["materials"]}):
        materials[m] = glass(m, folder) if m.endswith("_Glass") else surface(m, folder, os.path.join(source, "textures"), m[2:])
    parts = []
    for p in info["parts"]:
        mesh = next(x for x in bring(os.path.join(source, "parts", f"SM_{name}_{p['name']}.fbx"), folder, fbx(False)) if isinstance(x, unreal.StaticMesh))
        dress(mesh, materials)
        if p["name"] != "Wall":                                         # frames, leaves and windows: one collides with what one sees
            mesh.get_editor_property("body_setup").set_editor_property("collision_trace_flag", unreal.CollisionTraceFlag.CTF_USE_COMPLEX_AS_SIMPLE)
        assets.save_loaded_asset(mesh)
        x, y, z = p["at"]
        parts.append((p["name"], mesh, unreal.Vector(x * 100, z * 100, y * 100), -p["turn"]))     # metres with y up -> centimetres with z up
    return blueprint(f"BP_{name}", folder, parts)


def lighter(mesh):
    """Nanite, and LODs for mobile, VR and everything else without it."""
    system = unreal.get_editor_subsystem(unreal.StaticMeshEditorSubsystem)
    options = unreal.StaticMeshReductionOptions(auto_compute_lod_screen_size=False, reduction_settings=[unreal.StaticMeshReductionSettings(percent_triangles=a, screen_size=b) for a, b in LODS])
    system.set_lods(mesh, options)
    nanite = system.get_nanite_settings(mesh)
    nanite.set_editor_property("enabled", True)
    system.set_nanite_settings(mesh, nanite, True)


def model(name, source, folder):
    found = bring(source, folder)
    mesh = next(x for x in found if isinstance(x, unreal.StaticMesh))
    lighter(mesh)
    for x in found:
        assets.save_loaded_asset(x)
    return mesh


def character(name, source, folder):
    material = surface(f"M_{name}", folder, os.path.join(source, "textures"), name)
    material.set_editor_property("used_with_skeletal_mesh", True)
    edit.recompile_material(material)
    assets.save_loaded_asset(material)
    found = bring(os.path.join(source, f"{name}.fbx"), folder, fbx(True))
    mesh = next((x for x in found if isinstance(x, unreal.SkeletalMesh)), None)
    if mesh is None:
        raise RuntimeError(f"{name}.fbx has no skeleton")
    slots = mesh.get_editor_property("materials")
    for i, slot in enumerate(slots):
        slot.set_editor_property("material_interface", material)
        slots[i] = slot                                                 # a slot is a copy: it has to go back into the list
    mesh.set_editor_property("materials", slots)
    for x in found:                                                     # nurse_00001stalk -> nurse_00001_stalk
        old = x.get_name()
        if isinstance(x, unreal.AnimSequence) and old.startswith(name) and old[len(name):len(name) + 1] not in ("", "_"):
            new = f"{folder}/{name}_{old[len(name):]}"
            if assets.does_asset_exist(new):
                assets.delete_asset(new)
            assets.rename_asset(x.get_path_name().split(".")[0], new)
    unreal.get_editor_subsystem(unreal.SkeletalMeshEditorSubsystem).regenerate_lod(mesh, len(LODS), False, False)
    assets.save_directory(folder, only_if_is_dirty=True)
    return mesh


def found():
    """{name: (kind, path)}, the newest last"""
    out = {}
    for s in SOURCES:
        for p in sorted(glob.glob(os.path.join(glob.escape(s), "*")), key=os.path.getmtime):
            name = os.path.splitext(os.path.basename(p))[0].rstrip("_")
            if p.lower().endswith(".glb"):
                out[name] = model, p
            elif os.path.isfile(os.path.join(p, "wall.json")):
                out[name] = wall, p
            elif os.path.isfile(os.path.join(p, f"{name}.fbx")):
                out[name] = character, p
    return out


def main(wanted):
    things = found()
    if not things:
        unreal.log_warning(f"There is nothing in {SOURCES[0]} yet")
        return
    if wanted == ["all"]:
        wanted = [n for n in things if not assets.does_directory_exist(f"{TARGET}/{n}")]
    names = wanted or [list(things)[-1]]
    for name in names:
        if name not in things:
            unreal.log_error(f"There is no model called {name} in {SOURCES[0]}")
    names = [n for n in names if n in things]
    with unreal.ScopedSlowTask(len(names), "Importing models...") as progress:
        progress.make_dialog(True)
        for name in names:
            if progress.should_cancel():
                break
            progress.enter_progress_frame(1, name)
            kind, source = things[name]
            made = kind(name, source, f"{TARGET}/{name}")
            unreal.log(f"READY: {made.get_path_name()}")


main(sys.argv[1:])
