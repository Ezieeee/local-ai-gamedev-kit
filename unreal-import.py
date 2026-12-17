"""Brings the texture sets made by texture-maker.py and by the wall boxes in ComfyUI into the open Unreal project, with a finished material.

In Unreal: Tools > Execute Python Script... and choose this file. Or in the Output Log, with Cmd set to Python:
    C:/AI/unreal-import.py              every set that is not in the project yet
    C:/AI/unreal-import.py OakPlanks    this one, again if it is already there
Needs the "Python Editor Script Plugin" (Edit > Plugins).

Each set goes to /Game/Textures/<Name>: the textures with the right settings (sRGB off for everything but
color, normal map and mask compression) and M_<Name>, wired up, with a "Tiling" parameter. Cut-outs are masked
and two-sided. A large surface starts with a smaller Tiling, so that bricks keep their size. A decal (sticker:
crack, stain, poster) becomes a decal material: drag it from the Content Browser onto a wall. The height map is wired to Displacement: it works on Nanite meshes after you tick
"Enable Tessellation" in the material.
"""
import json
import os
import sys

import unreal

HERE = os.path.dirname(os.path.abspath(__file__))
SOURCES = [os.path.join(HERE, *x) for x in (("textures",), ("ComfyUI", "ComfyUI", "output", "textures"), ("output", "textures"))]
TARGET = "/Game/Textures"
C, S = unreal.TextureCompressionSettings, unreal.MaterialSamplerType
# map: parameter name, compression, sampler type, [(output of the texture, material attribute)]
MAPS = {
    "BC": ("BaseColor", C.TC_DEFAULT, S.SAMPLERTYPE_COLOR, [("RGB", "BaseColor")]),
    "ORM": ("ORM", C.TC_MASKS, S.SAMPLERTYPE_MASKS,
            [("R", "AmbientOcclusion"), ("G", "Roughness"), ("B", "Metallic")]),
    "N": ("Normal", C.TC_NORMALMAP, S.SAMPLERTYPE_NORMAL, [("RGB", "Normal")]),
    "H": ("Height", C.TC_GRAYSCALE, S.SAMPLERTYPE_LINEAR_GRAYSCALE, [("R", "Displacement")]),
    "A": ("Opacity", C.TC_ALPHA, S.SAMPLERTYPE_ALPHA, [("R", "OpacityMask")]),
    "E": ("Emissive", C.TC_DEFAULT, S.SAMPLERTYPE_COLOR, [("RGB", "EmissiveColor")]),
}
edit, assets = unreal.MaterialEditingLibrary, unreal.EditorAssetLibrary


def import_texture(path, folder, compression, color):
    task = unreal.AssetImportTask()
    task.set_editor_properties({"filename": path, "destination_path": folder, "automated": True,
                                "replace_existing": True, "save": False})
    unreal.AssetToolsHelpers.get_asset_tools().import_asset_tasks([task])
    texture = assets.load_asset(f"{folder}/{os.path.splitext(os.path.basename(path))[0]}")
    if texture is None:
        raise RuntimeError(f"could not import {path}")
    texture.set_editor_properties({"srgb": color, "compression_settings": compression, "flip_green_channel": False,
                                   "virtual_texture_streaming": False})
    assets.save_loaded_asset(texture)
    return texture


def import_set(name, place):
    source, folder = os.path.join(place, "Unreal"), f"{TARGET}/{name}"
    info = {"kind": "", "area": 1}
    if os.path.isfile(os.path.join(place, "set.json")):
        with open(os.path.join(place, "set.json"), encoding="utf-8") as f:
            info.update(json.load(f))
    decal = info["kind"] == "decal"
    textures = {}
    for key, (_, compression, sampler, _) in MAPS.items():
        path = os.path.join(source, f"T_{name}_{key}.png")
        if os.path.isfile(path) and not (decal and key == "H"):
            textures[key] = import_texture(path, folder, compression, sampler == S.SAMPLERTYPE_COLOR)

    material = assets.load_asset(f"{folder}/M_{name}") if assets.does_asset_exist(f"{folder}/M_{name}") else None
    if material is None:
        material = unreal.AssetToolsHelpers.get_asset_tools().create_asset(
            f"M_{name}", folder, unreal.Material, unreal.MaterialFactoryNew())
    edit.delete_all_material_expressions(material)
    material.set_editor_property("use_material_attributes", True)  # the only way to reach Displacement from Python
    if decal:
        material.set_editor_properties({"material_domain": unreal.MaterialDomain.MD_DEFERRED_DECAL,
                                        "blend_mode": unreal.BlendMode.BLEND_TRANSLUCENT})
    elif "A" in textures:
        material.set_editor_properties({"blend_mode": unreal.BlendMode.BLEND_MASKED, "two_sided": True})

    uv = edit.create_material_expression(material, unreal.MaterialExpressionTextureCoordinate, -1100, 0)
    tiling = edit.create_material_expression(material, unreal.MaterialExpressionScalarParameter, -1100, 150)
    tiling.set_editor_properties({"parameter_name": "Tiling", "default_value": 1.0 / info["area"]})
    scaled = edit.create_material_expression(material, unreal.MaterialExpressionMultiply, -900, 50)
    edit.connect_material_expressions(uv, "", scaled, "A")
    edit.connect_material_expressions(tiling, "", scaled, "B")
    attributes = edit.create_material_expression(material, unreal.MaterialExpressionMakeMaterialAttributes, -200, 0)
    for row, (key, texture) in enumerate(textures.items()):
        parameter, _, sampler, wires = MAPS[key]
        node = edit.create_material_expression(
            material, unreal.MaterialExpressionTextureSampleParameter2D, -600, row * 280 - 400)
        node.set_editor_properties({"parameter_name": parameter, "texture": texture, "sampler_type": sampler})
        edit.connect_material_expressions(scaled, "", node, "UVs")
        for output, target in wires if not (decal and key == "A") else [("R", "Opacity")]:
            if not edit.connect_material_expressions(node, output, attributes, target):
                raise RuntimeError(f"could not wire {key}.{output} in M_{name}")
    edit.connect_material_property(attributes, "", unreal.MaterialProperty.MP_MATERIAL_ATTRIBUTES)
    edit.recompile_material(material)
    assets.save_loaded_asset(material)
    unreal.log(f"READY: {folder}/M_{name} ({', '.join(textures)})")


def main():
    wanted = sys.argv[1:]
    found = {n: os.path.join(s, n) for s in reversed(SOURCES) if os.path.isdir(s)
             for n in sorted(os.listdir(s)) if os.path.isdir(os.path.join(s, n, "Unreal"))}
    for name in wanted:
        if name not in found:
            unreal.log_error(f"There is no texture set called {name} in {' or '.join(SOURCES[:2])}")
    names = [n for n in found if (n in wanted if wanted else not assets.does_asset_exist(f"{TARGET}/{n}/M_{n}"))]
    if not names:
        unreal.log(f"Nothing new to import from {' or '.join(SOURCES[:2])}")
    with unreal.ScopedSlowTask(len(names), "Importing texture sets...") as progress:
        progress.make_dialog(True)
        for name in names:
            if progress.should_cancel():
                break
            progress.enter_progress_frame(1, name)
            import_set(name, found[name])


main()
