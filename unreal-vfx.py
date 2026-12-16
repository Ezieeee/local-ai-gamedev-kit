"""Brings the effects made in ComfyUI ("VFX 1 - EFFECT FROM TEXT") into the open Unreal project as finished Niagara systems.

In Unreal: Tools > Execute Python Script... and choose this file. Or in the Output Log, with Cmd set to Python:
    C:/AI/unreal-vfx.py              every effect that is not in the project yet
    C:/AI/unreal-vfx.py Campfire     this one, again if it is already there
    C:/AI/unreal-vfx.py D:/x/Unreal  the effect in this folder (the one with effect.json in it)
Needs two plugins (Edit > Plugins): "Python Editor Script Plugin" and "Niagara Toolsets". Made for Unreal Engine 5.8.

Each effect goes to /Game/VFX/<Name>: drag NS_<Name> into the level, or play it with "Spawn System at Location".
Everything in it is ordinary Niagara: one emitter for each layer, open it and change what you like.
"""
import json
import math
import os
import sys
import traceback

import unreal

HERE = os.path.dirname(os.path.abspath(__file__))
SOURCES = [os.path.join(HERE, *x) for x in (("ComfyUI", "ComfyUI", "output", "vfx"), ("output", "vfx"))]
TARGET = "/Game/VFX"
SHARED = f"{TARGET}/Shared"
edit, assets = unreal.MaterialEditingLibrary, unreal.EditorAssetLibrary
N = "/Niagara/Modules/"


# ---------------------------------------------------------------- Niagara through Unreal's own toolset

def call(tool, **values):
    r = unreal.ToolsetRegistry.execute_tool("NiagaraToolsets.NiagaraToolset_System", tool, json.dumps(values))
    if r.error:
        raise RuntimeError(f"{tool}: {str(r.error)[:600]}")
    return json.loads(r.value).get("returnValue") if r.value else None


def ref(path):
    return {"refPath": path if "." in path.split("/")[-1] else f"{path}.{path.split('/')[-1]}"}


NUMBER, VECTOR2, VECTOR, COLOR = ("/Script/Niagara.NiagaraFloat", "/Script/CoreUObject.Vector2f", "/Script/CoreUObject.Vector3f", "/Script/CoreUObject.LinearColor")
POSITION = "/Script/Niagara.NiagaraPosition"
EMPTY = {POSITION: {"x": 0, "y": 0, "z": 0}, NUMBER: {"value": 0}, VECTOR2: {"x": 0, "y": 0}, VECTOR: {"x": 0, "y": 0, "z": 0}, COLOR: {"r": 1, "g": 1, "b": 1, "a": 1}}


def value(x):
    """Python value -> what the toolset wants. A text is an HLSL expression."""
    if isinstance(x, bool):
        return {"struct": {"refPath": "/Script/Niagara.NiagaraBool"}, "value": {"value": -1 if x else 0}}
    if isinstance(x, int):
        return {"struct": {"refPath": "/Script/Niagara.NiagaraInt32"}, "value": {"value": x}}
    if isinstance(x, float):
        return {"struct": {"refPath": NUMBER}, "value": {"value": x}}
    if isinstance(x, str):
        return {"struct": {"refPath": "/Script/NiagaraEditor.NiagaraExt_StackInputData_HlslExpression"}, "value": {"hlslExpression": x}}
    if isinstance(x, dict):
        return {"struct": {"refPath": "/Script/NiagaraEditor.NiagaraExt_StackInputData_Enum"}, "value": x}
    return {"struct": {"refPath": VECTOR}, "value": dict(zip("xyz", x))}


def choice(enum, number):
    path = f"/Niagara/Enums/{enum}.{enum}"
    return {"enum": {"refPath": path}, "enumName": f"{enum}::NewEnumerator{number}", "displayName": ""}


def remove(system, emitter):
    call("RemoveEmitter", emitterToRemove={"system": system, "emitterName": emitter, "scriptName": "", "moduleName": "", "rendererIndex": 0, "inputNameStack": []})


class Emitter:
    def __init__(self, system, name):
        self.system, self.name = system, name
        call("AddEmitter", system=system, templateEmitter=ref("/Niagara/DefaultAssets/Templates/Emitters/Minimal"), emitterName=name)

    def at(self, script="", module="", inputs=(), renderer=0):
        return {"system": self.system, "emitterName": self.name, "scriptName": script, "moduleName": module, "rendererIndex": renderer, "inputNameStack": list(inputs)}

    def set(self, script, module, **values):
        for key, x in values.items():
            call("SetStackInputData", stackInputRef=self.at(script, module, [key.replace("_", " ")]), inputData=value(x))

    def add(self, script, path, **values):
        unreal.load_asset(N + path)
        module = call("AddModule", moduleLocationRef=self.at(script), moduleAsset=ref(N + path))["moduleName"]
        self.set(script, module, **values)

    def write(self, script, *parameters):
        """A "Set Parameters" module: (name, type, HLSL expression)."""
        module = call("AddSetParametersModule", moduleLocationRef=self.at(script), parameters=[
            {"variable": {"name": f"Particles.{name}", "type": {"classStructOrEnum": {"refPath": kind}}}, "defaultValue": {"struct": {"refPath": kind}, "value": EMPTY[kind]}}
            for name, kind, _ in parameters])["moduleName"]
        for name, _, hlsl in parameters:
            call("SetStackInputData", stackInputRef=self.at(script, module, [f"Particles.{name}"]), inputData=value(hlsl))

    def state(self, loop, seconds):
        self.set("EmitterUpdateScript", "EmitterState", **{"Life Cycle Mode": choice("ENiagaraEmitterLifeCycleMode", 1)})
        self.set("EmitterUpdateScript", "EmitterState", **{"Loop Behavior": choice("ENiagara_EmitterStateOptions", 0 if loop else 1), "Loop Duration": float(seconds)})

    def renderer(self, **values):
        call("SetRendererData", renderer=self.at(), rendererData={"propertyValues": json.dumps(values)})

    def data(self, **values):
        call("SetEmitterData", emitter=self.at(), emitterData={"propertyValues": json.dumps(values)})


# ---------------------------------------------------------------- pictures and materials

def texture(path, folder):
    task = unreal.AssetImportTask()
    task.set_editor_properties({"filename": path, "destination_path": folder, "automated": True, "replace_existing": True, "save": False})
    unreal.AssetToolsHelpers.get_asset_tools().import_asset_tasks([task])
    t = assets.load_asset(f"{folder}/{os.path.splitext(os.path.basename(path))[0]}")
    if t is None:
        raise RuntimeError(f"could not import {path}")
    t.set_editor_properties({"srgb": True, "compression_settings": unreal.TextureCompressionSettings.TC_BC7, "virtual_texture_streaming": False,
                             "never_stream": True, "lod_group": unreal.TextureGroup.TEXTUREGROUP_EFFECTS})
    assets.save_loaded_asset(t)
    return t


def material(name, folder, picture, blend, soft=0.):
    """Unlit, for Niagara sprites. The brightness comes with the particle colour. soft: fades in front of walls, in cm."""
    path = f"{folder}/{name}"
    m = assets.load_asset(path) if assets.does_asset_exist(path) else unreal.AssetToolsHelpers.get_asset_tools().create_asset(
        name, folder, unreal.Material, unreal.MaterialFactoryNew())
    edit.delete_all_material_expressions(m)
    m.set_editor_properties({"shading_model": unreal.MaterialShadingModel.MSM_UNLIT, "two_sided": True,
                             "blend_mode": unreal.BlendMode.BLEND_TRANSLUCENT if blend == "alpha" else unreal.BlendMode.BLEND_ADDITIVE})
    getattr(edit, "set_base_material_usage", edit.set_material_usage)(m, unreal.MaterialUsage.MATUSAGE_NIAGARA_SPRITES)
    P = unreal.MaterialProperty

    def node(kind, x, y, *inputs, **values):
        e = edit.create_material_expression(m, getattr(unreal, "MaterialExpression" + kind), x, y)
        if values:
            e.set_editor_properties(values)
        for source, output, pin in inputs:
            if not edit.connect_material_expressions(source, output, e, pin):
                raise RuntimeError(f"material {name}: {kind}.{pin}")
        return e

    sheet = node("ParticleSubUV", -900, 0, texture=picture, blend=True, sampler_type=unreal.MaterialSamplerType.SAMPLERTYPE_COLOR)
    tint = node("ParticleColor", -900, 320)
    rgb = node("Multiply", -600, 0, (sheet, "RGB", "A"), (tint, "RGB", "B"))
    alpha = node("Multiply", -600, 240, (sheet, "A", "A"), (tint, "A", "B"))
    if soft:
        alpha = node("DepthFade", -400, 240, (alpha, "", "Opacity"), fade_distance_default=soft)
    edit.connect_material_property(rgb, "", P.MP_EMISSIVE_COLOR)        # additive materials are multiplied by the opacity too
    edit.connect_material_property(alpha, "", P.MP_OPACITY)
    edit.recompile_material(m)
    assets.save_loaded_asset(m)
    return m


# ---------------------------------------------------------------- the effect

def linear(text):
    c = [int(text[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    return [x / 12.92 if x <= .04045 else ((x + .055) / 1.055) ** 2.4 for x in c]


def f3(c, k=1.):
    return "float3(%s)" % ", ".join(f"{x * k:.5f}" for x in c)


def between(a, b, k=1., random="rand(1.0)"):
    return f"{a * k:.4f}" if abs(a - b) < 1e-6 else f"lerp({a * k:.4f}, {b * k:.4f}, {random})"


def picture(system, plan, card, number, m):
    """One picture of the flipbook. Fire, smoke and explosions have three that cover each other: that gives them depth."""
    main, loop, seconds = plan["main"], plan["loop"], plan["seconds"]
    e, size = Emitter(system, f"Picture{number}"), card["size"] * 100
    e.state(loop, seconds + card["start"])
    e.data(bLocalSpace=True)
    e.add("EmitterUpdateScript", "Emitter/SpawnBurst_Instantaneous", **{"Spawn Count": 1, "Spawn Time": float(card["start"])})
    if loop:                                                            # one picture that never dies: no gap between two rounds
        e.set("EmitterUpdateScript", "SpawnBurst_Instantaneous", UseLoopCountLimit=True, **{"Loop Count Limit": 1})
        e.set("ParticleUpdateScript", "ParticleState", **{"Kill Particles When Lifetime Has Elapsed": False})
        e.set("ParticleUpdateScript", "ParticleState", **{"Loop Particles Lifetime": True, "Let Infinitely Lived Particles Die When Emitter Deactivates": True})
    e.set("ParticleSpawnScript", "InitializeParticle", Lifetime=float(seconds))
    bright = card["brightness"] if main["blend"] != "alpha" else min(card["brightness"], 1)
    pictures = main["columns"] * main["rows"]
    flat = not main["on_ground"]
    e.write("ParticleSpawnScript",
            ("Position", POSITION, f"float3({card['z'] * 100:.3f}, {card['x'] * 100:.3f}, {card['y'] * 100:.3f})"),
            ("SpriteSize", VECTOR2, f"float2({size:.3f}, {size:.3f})"), ("SpriteRotation", NUMBER, f"{-card['angle'] if flat else 0:.3f}"),
            ("UVScale", VECTOR2, "float2(%s, 1.0)" % ("-1.0" if card["mirror"] else "1.0")),
            ("Color", COLOR, f"float4({f3([a * b for a, b in zip(linear(main['color']), card.get('tint') or (1, 1, 1))], bright)}, 1.0)"))
    e.write("ParticleUpdateScript", ("SubImageIndex", NUMBER,
            f"frac(Particles.NormalizedAge + {card['phase']:.3f}) * {pictures:.1f}" if loop else f"Particles.NormalizedAge * {pictures - 1.01:.2f}"))
    e.renderer(Material=ref(m.get_path_name()), SubImageSize={"x": main["columns"], "y": main["rows"]}, bSubImageBlend=True, SortOrderHint=1,
               PivotInUVSpace={"x": .5, "y": .5 if flat else 1.}, bCastShadows=False)


def layer(system, plan, y, m):
    loop, e = plan["loop"], Emitter(system, y["name"])
    e.state(loop, plan["seconds"])
    ring, streak = y["sprite"] == "ring", y["sprite"] == "streak"
    if loop:
        e.add("EmitterUpdateScript", "Emitter/SpawnRate", SpawnRate=float(y["rate"]))
    else:
        e.data(bLocalSpace=True)
        e.add("EmitterUpdateScript", "Emitter/SpawnBurst_Instantaneous", **{"Spawn Count": int(y["burst"]), "Spawn Time": float(y["start"])})
    spawn, update, low, high = "ParticleSpawnScript", "ParticleUpdateScript", *y["speed"]
    # random numbers first, then everything that is made of them
    e.write(spawn, ("Lifetime", NUMBER, between(*y["life"])), ("LocalAI_Random", VECTOR, "float3(rand(1.0), rand(1.0), rand(1.0))"), ("LocalAI_Size", NUMBER, between(*y["size"], 100.)),
            ("SpriteRotation", NUMBER, "0.0" if ring or streak else "rand(360.0)"))
    r, turn, tilt = "Particles.LocalAI_Random", "(Particles.LocalAI_Random.x * 6.28318)", math.radians(min(y["spread"], 90))
    ball = f"float3(sqrt(1.0 - pow({r}.y * 2.0 - 1.0, 2.0)) * cos{turn}, sqrt(1.0 - pow({r}.y * 2.0 - 1.0, 2.0)) * sin{turn}, {r}.y * 2.0 - 1.0)"
    cone = f"float3(sin({tilt:.4f} * sqrt({r}.y)) * cos{turn}, sin({tilt:.4f} * sqrt({r}.y)) * sin{turn}, cos({tilt:.4f} * sqrt({r}.y)))"
    way = {"up": cone, "down": f"({cone} * float3(1.0, 1.0, -1.0))", "in": f"(-{ball})",
           "out": f"float3(cos{turn}, sin{turn}, {math.tan(min(tilt, 1.04)) * .6:.4f} * {r}.y)"}.get(y["direction"], ball)
    radius = y["radius"] * 100
    place = f"{ball} * {radius:.3f}" + ("" if y["direction"] == "in" else f" * pow({r}.z, 0.3333)")
    floor = ring and plan["main"]["on_ground"]
    if y["direction"] in ("up", "down", "out"):                         # from a disc on the floor, not from a ball that is half under it
        place = f"float3(cos{turn}, sin{turn}, 0.0) * {radius:.3f} * sqrt({r}.z)"
    place = f"{place} + float3(0.0, 0.0, {y['lift'] * 100:.2f})"
    speed = between(low, high, 100.)
    if loop:                                                            # loops stay behind when the effect moves, so they need the place and turn of the actor
        e.write(spawn, ("Position", POSITION, f"Engine.Owner.Position + mul(float4({place}, 0.0), Engine.Owner.SystemLocalToWorld).xyz"),
                ("Velocity", VECTOR, f"mul(float4({way} * {speed}, 0.0), Engine.Owner.SystemLocalToWorld).xyz"))
    else:
        e.write(spawn, ("Position", POSITION, place), ("Velocity", VECTOR, f"{way} * {speed}"))
    if abs(y["gravity"]) > .01:
        e.add(update, "Update/Forces/GravityForce", Gravity=[0., 0., y["gravity"] * -100.])
    if y["drag"] > .01:
        e.add(update, "Update/Forces/Drag", Drag=float(y["drag"]))
    if y["turbulence"] > .01:
        e.add(update, "Update/Forces/V2/CurlNoiseForce", **{"Noise Strength": y["turbulence"] * 80., "Noise Frequency": 4.})
    e.add(update, "Solvers/SolveForcesAndVelocity")
    a, b, bright = linear(y["colors"][0]), linear(y["colors"][1]), y["brightness"] if y["blend"] != "alpha" else min(y["brightness"], 1)
    age = "Particles.NormalizedAge"
    grow = f"Particles.LocalAI_Size * lerp(1.0, {y['grow']:.3f}, {age})"
    e.write(update, ("Color", COLOR, f"float4(lerp({f3(a, bright)}, {f3(b, bright)}, {age}), {y['opacity']:.3f} * saturate({age} / 0.08) * saturate((1.0 - {age}) / 0.4))"),
            ("SpriteSize", VECTOR2, f"float2(1.0, {2.5 if streak else 1.0}) * {grow}"))
    if floor:                                                           # a shock wave runs along the floor
        e.write(spawn, ("SpriteFacing", VECTOR, "float3(0.0, 0.0, 1.0)"), ("SpriteAlignment", VECTOR, "float3(1.0, 0.0, 0.0)"))
    e.renderer(Material=ref(m.get_path_name()), bCastShadows=False, SortOrderHint=0 if y["blend"] == "alpha" else 2,
               Alignment="VelocityAligned" if streak else "CustomAlignment" if floor else "Automatic", FacingMode="CustomFacingVector" if floor else "Automatic")


def lamp(system, plan):
    light, loop, seconds, main = plan["light"], plan["loop"], plan["seconds"], plan["main"]
    e = Emitter(system, "Light")
    e.state(loop, seconds)
    e.data(bLocalSpace=True)
    e.add("EmitterUpdateScript", "Emitter/SpawnBurst_Instantaneous", **{"Spawn Count": 1})
    if loop:
        e.set("EmitterUpdateScript", "SpawnBurst_Instantaneous", UseLoopCountLimit=True, **{"Loop Count Limit": 1})
        e.set("ParticleUpdateScript", "ParticleState", **{"Kill Particles When Lifetime Has Elapsed": False})
        e.set("ParticleUpdateScript", "ParticleState", **{"Loop Particles Lifetime": True, "Let Infinitely Lived Particles Die When Emitter Deactivates": True})
    e.set("ParticleSpawnScript", "InitializeParticle", Lifetime=float(seconds))
    up = main["size"] * 40 if main["on_ground"] else 0
    e.write("ParticleSpawnScript", ("Position", POSITION, f"float3(0.0, 0.0, {up:.2f})"), ("LightRadius", NUMBER, f"{light['radius'] * 100:.2f}"))
    age = "Particles.NormalizedAge"
    # full turns inside one round, so that the flicker has no jump at the end
    flow = (f"(0.82 + 0.1 * sin({age} * 6.28318 * {max(1, round(seconds * 3))}.0) + 0.08 * sin({age} * 6.28318 * {max(2, round(seconds * 7))}.0 + 1.3))" if loop
            else f"(saturate({age} / 0.06) * pow(1.0 - {age}, 1.5))")
    e.write("ParticleUpdateScript", ("Color", COLOR, f"float4({f3(linear(light['color']), light['brightness'])} * {flow}, 1.0)"))
    call("RemoveRenderer", rendererToRemove=e.at())
    call("AddRenderer", newRendererLocation=e.at(), rendererClass={"refPath": "/Script/Niagara.NiagaraLightRendererProperties"})
    e.renderer(bUseInverseSquaredFalloff=False, RadiusScale=1., DefaultExponent=2.)


def make(folder):
    with open(os.path.join(folder, "effect.json"), encoding="utf-8") as f:
        plan = json.load(f)
    name, main = plan["name"], plan["main"]
    target, path = f"{TARGET}/{name}", f"{TARGET}/{name}/NS_{name}"
    soft = min(max(main["size"] * 8, 5), 60)
    sheet = material(f"M_{name}", target, texture(os.path.join(folder, main["sheet"]), target), main["blend"], 0 if main["on_ground"] else soft)
    if assets.does_asset_exist(path):                                   # filled again, so that it stays where it already is in the levels
        unreal.load_asset(path)
        system = ref(path)
    else:
        system = call("CreateNiagaraSystem", assetName=f"NS_{name}", assetPath=target, templateSystem=ref("/Niagara/DefaultAssets/DefaultSystem"))
    for e in call("GetSystemSummary", system=system)["emitters"]:
        remove(system, e["emitterName"])
    if plan["light"]:
        lamp(system, plan)
    for i, card in enumerate(main["cards"], 1):
        picture(system, plan, card, i, sheet)
    for y in plan["layers"]:
        file = os.path.join(folder, f"T_FX_{y['sprite']}.png")
        look = f"M_FX_{y['sprite']}_{y['blend']}"
        m = assets.load_asset(f"{SHARED}/{look}") if assets.does_asset_exist(f"{SHARED}/{look}") else material(
            look, SHARED, texture(file, SHARED), y["blend"], 25. if y["sprite"] in ("smoke", "dust") else 0)
        layer(system, plan, y, m)
    Emitter(system, "Last")                                             # goes away again in finish()
    if plan["loop"] and plan["layers"]:                                 # it is already burning when the level starts
        call("SetSystemData", system=system, systemData={"propertyValues": json.dumps({"WarmupTime": min(max(y["life"][1] for y in plan["layers"]), 5.), "WarmupTickDelta": 1 / 15})})
    return system


def finish(system):
    """Unreal compiles in the background and overlooks what was changed in the meantime. So: wait, make one last change, wait again, save."""
    for step in range(2):
        state = unreal.ToolsetRegistry.execute_tool("NiagaraToolsets.NiagaraToolset_System", "GetSystemCompileState", json.dumps({"system": system}))
        while not state.is_complete:
            yield
        for _ in range(5):
            yield
        if step == 0:
            remove(system, "Last")
            yield
    answer = json.loads(state.value)["returnValue"] if state.value else {}
    if answer.get("bHasErrors"):
        unreal.log_warning(f"{system['refPath']}: Niagara reports errors, open the system to see them")
    assets.save_loaded_asset(unreal.find_object(None, system["refPath"]), only_if_is_dirty=False)


def wanted(arguments):
    for x in arguments:
        if os.path.isfile(os.path.join(x, "effect.json")):
            yield x, True
            continue
        found = [p for p in (os.path.join(s, x, "Unreal") for s in SOURCES) if os.path.isfile(os.path.join(p, "effect.json"))]
        if not found:
            raise SystemExit(f"There is no effect called {x} in {SOURCES[0]}")
        yield found[0], True
    if not arguments:
        for s in SOURCES:
            for x in sorted(os.listdir(s)) if os.path.isdir(s) else []:
                if os.path.isfile(os.path.join(s, x, "Unreal", "effect.json")):
                    yield os.path.join(s, x, "Unreal"), False


def main(arguments):
    if not hasattr(unreal, "ToolsetRegistry"):
        unreal.log_error('Please switch on the plugin "Niagara Toolsets" (Edit > Plugins), restart Unreal and run this again.')
        return
    folders, seen = [], 0
    for folder, again in wanted(arguments):
        seen += 1
        with open(os.path.join(folder, "effect.json"), encoding="utf-8") as f:
            name = json.load(f)["name"]
        if again or not assets.does_asset_exist(f"{TARGET}/{name}/NS_{name}"):
            folders.append((name, folder))
    if not folders:
        unreal.log("nothing new: every effect is already in the project" if seen else f"no effects yet in {SOURCES[0]}")
        return
    run(work(folders))


def work(folders):
    ready = []
    for name, folder in folders:
        unreal.log(f"effect: {name}")
        system = make(folder)
        yield
        yield from finish(system)
        ready.append(system["refPath"].split(".")[0])
    unreal.log("ready: " + ", ".join(ready))
    assets.sync_browser_to_objects(ready)


def run(steps):
    """One step in each frame of the editor, so that Unreal can work in between."""
    busy = []

    def tick(_):
        if busy:                                                        # a progress bar makes frames of its own
            return
        busy.append(True)
        try:
            next(steps)
        except StopIteration:
            unreal.unregister_slate_post_tick_callback(handle)
        except Exception:
            unreal.unregister_slate_post_tick_callback(handle)
            unreal.log_error(traceback.format_exc())
        finally:
            busy.clear()
    handle = unreal.register_slate_post_tick_callback(tick)


if __name__ == "__main__":
    main(sys.argv[1:])
