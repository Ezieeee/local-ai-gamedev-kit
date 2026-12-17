#pragma warning disable UAL0010, UAL0013   // Unity 6.7 wants an attribute for static fields that older versions do not have; nothing here needs a reset
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using UnityEditor;
using UnityEditor.Animations;
using UnityEngine;
using UnityEngine.Rendering;

namespace LocalAI.Editor
{
    /// <summary>output/3d/animated_00001/Unity (FBX, textures, model.json) -> Assets/LocalAI/Models/NAME/NAME.prefab with material, avatar, clips and Animator.</summary>
    public static class ModelImport
    {
#pragma warning disable 0649
        [Serializable] class Info { public string name; public bool person, skeleton, root_motion, loop; public string[] motions, materials; }
        [Serializable] class SurfaceInfo { public string name, kind; public float metres; }
#pragma warning restore 0649

        // Mixamo name of the skeleton -> bone of Unity's Humanoid
        static readonly Dictionary<string, string> Body = new Dictionary<string, string>
        {
            { "Hips", "Hips" }, { "Spine", "Spine" }, { "Spine1", "Chest" }, { "Spine2", "UpperChest" }, { "Neck", "Neck" }, { "Head", "Head" },
            { "LeftShoulder", "LeftShoulder" }, { "LeftArm", "LeftUpperArm" }, { "LeftForeArm", "LeftLowerArm" }, { "LeftHand", "LeftHand" },
            { "RightShoulder", "RightShoulder" }, { "RightArm", "RightUpperArm" }, { "RightForeArm", "RightLowerArm" }, { "RightHand", "RightHand" },
            { "LeftUpLeg", "LeftUpperLeg" }, { "LeftLeg", "LeftLowerLeg" }, { "LeftFoot", "LeftFoot" }, { "LeftToeBase", "LeftToes" },
            { "RightUpLeg", "RightUpperLeg" }, { "RightLeg", "RightLowerLeg" }, { "RightFoot", "RightFoot" }, { "RightToeBase", "RightToes" },
        };

        public static GameObject Import(string folder)
        {
            var info = JsonUtility.FromJson<Info>(File.ReadAllText(Path.Combine(folder, "model.json")));
            string target = Files.Folder($"Assets/LocalAI/Models/{info.name}"), pictures = Files.Folder(target + "/Textures");
            string source = Path.Combine(folder, "textures");
            bool wall = info.materials != null && info.materials.Length > 0;                 // a wall has a material for every part, a model only one
            var made_of = new Dictionary<string, Material>();
            foreach (var m in wall ? info.materials : new string[0])
                made_of[$"M_{info.name}_{m}"] = m == "Glass" ? Glass($"{target}/M_{info.name}_{m}.mat") : Surface(source, pictures, $"{target}/M_{info.name}_{m}.mat", $"{info.name}_{m}");
            var material = wall ? null : Surface(source, pictures, $"{target}/M_{info.name}.mat", info.name);
            Material For(string n) => n != null && made_of.TryGetValue(n, out var own) ? own : material ?? made_of.Values.First();

            string path = $"{target}/{info.name}.fbx";
            File.Copy(Path.Combine(folder, info.name + ".fbx"), path, true);
            AssetDatabase.ImportAsset(path, ImportAssetOptions.ForceSynchronousImport);
            var fbx = (UnityEditor.ModelImporter)AssetImporter.GetAtPath(path);
            fbx.materialImportMode = ModelImporterMaterialImportMode.ImportStandard;
            fbx.importNormals = ModelImporterNormals.Import;
            fbx.importTangents = ModelImporterTangents.CalculateMikk;
            fbx.animationType = !info.skeleton ? ModelImporterAnimationType.None : ModelImporterAnimationType.Generic;
            fbx.importAnimation = info.skeleton;
            fbx.SaveAndReimport();
            if (info.skeleton)
            {
                var model = AssetDatabase.LoadAssetAtPath<GameObject>(path);
                if (info.person && Humanoid(model, out var human))
                {
                    fbx.animationType = ModelImporterAnimationType.Human;
                    fbx.avatarSetup = ModelImporterAvatarSetup.CreateFromThisModel;
                    fbx.humanDescription = human;
                }
                else
                {
                    fbx.avatarSetup = ModelImporterAvatarSetup.CreateFromThisModel;
                    fbx.motionNodeName = info.root_motion ? Find(model.transform, "root") : "";
                }
                fbx.clipAnimations = Clips(fbx, info);
            }
            foreach (var id in fbx.GetExternalObjectMap().Keys.Where(k => k.type == typeof(Material)).ToArray()) fbx.RemoveRemap(id);
            foreach (var m in AssetDatabase.LoadAllAssetsAtPath(path).OfType<Material>().ToArray())
                fbx.AddRemap(new AssetImporter.SourceAssetIdentifier(typeof(Material), m.name), For(m.name));
            fbx.SaveAndReimport();

            var made = (GameObject)PrefabUtility.InstantiatePrefab(AssetDatabase.LoadAssetAtPath<GameObject>(path));
            try
            {
                foreach (var r in made.GetComponentsInChildren<Renderer>()) r.sharedMaterials = r.sharedMaterials.Select(m => For(m == null ? null : m.name)).ToArray();
                if (wall)                                               // one can stand in the doorway: the collider is the mesh itself
                    foreach (var f in made.GetComponentsInChildren<MeshFilter>()) f.gameObject.AddComponent<MeshCollider>().sharedMesh = f.sharedMesh;
                if (made.TryGetComponent<LODGroup>(out var group))      // the lighter versions (NAME_LOD1 and so on) come in when it gets small on the screen
                {
                    var levels = group.GetLODs();
                    for (int i = 0; i < levels.Length; i++) levels[i].screenRelativeTransitionHeight = i == levels.Length - 1 ? .005f : new[] { .4f, .15f, .05f }[i];
                    group.SetLODs(levels);
                }
                if (info.skeleton)
                {
                    var animator = made.GetComponent<Animator>() ?? made.AddComponent<Animator>();
                    animator.applyRootMotion = info.root_motion;
                    var clips = AssetDatabase.LoadAllAssetsAtPath(path).OfType<AnimationClip>().Where(c => !c.name.StartsWith("__preview")).ToArray();
                    if (clips.Length > 0) animator.runtimeAnimatorController = Controller($"{target}/{info.name}.controller", clips, info);
                }
                var prefab = PrefabUtility.SaveAsPrefabAsset(made, $"{target}/{info.name}.prefab");
                AssetDatabase.SaveAssets();
                Debug.Log($"[Local AI] model ready: {target}/{info.name}.prefab", prefab);
                return prefab;
            }
            finally { UnityEngine.Object.DestroyImmediate(made); }
        }

        static Material Surface(string source, string target, string path, string name)
        {
            Texture2D Get(string kind, Action<TextureImporter> set)
            {
                string p = Path.Combine(source, $"T_{name}_{kind}.png");
                return File.Exists(p) ? Files.Texture(p, target, t => { t.maxTextureSize = 8192; set(t); }) : null;
            }
            var colour = Get("BC", t => t.sRGBTexture = true);
            var normal = Get("N", t => t.textureType = TextureImporterType.NormalMap);
            var metal = Get("MS", t => { t.sRGBTexture = false; t.alphaIsTransparency = false; });
            var shade = Get("AO", t => t.sRGBTexture = false);

            var m = Lit(path);
            foreach (var slot in new[] { "_BaseMap", "_MainTex", "_BaseColorMap" }) if (m.HasProperty(slot)) m.SetTexture(slot, colour);
            foreach (var slot in new[] { "_BumpMap", "_NormalMap" }) if (m.HasProperty(slot)) m.SetTexture(slot, normal);
            if (m.HasProperty("_MetallicGlossMap")) m.SetTexture("_MetallicGlossMap", metal);
            if (m.HasProperty("_OcclusionMap")) m.SetTexture("_OcclusionMap", shade);
            foreach (var slot in new[] { "_Smoothness", "_GlossMapScale" }) if (m.HasProperty(slot)) m.SetFloat(slot, 1);
            if (m.HasProperty("_Metallic")) m.SetFloat("_Metallic", metal != null ? 1 : 0);
            if (normal != null) m.EnableKeyword("_NORMALMAP");
            if (metal != null) { m.EnableKeyword("_METALLICGLOSSMAP"); m.EnableKeyword("_METALLICSPECGLOSSMAP"); }
            if (shade != null) m.EnableKeyword("_OCCLUSIONMAP");
            EditorUtility.SetDirty(m);
            return m;
        }

        static Material Lit(string path)
        {
            string shader = "Standard";
            if (GraphicsSettings.currentRenderPipeline != null)
                shader = GraphicsSettings.currentRenderPipeline.GetType().Name.Contains("HD") ? "HDRP/Lit" : "Universal Render Pipeline/Lit";
            var found = Shader.Find(shader);
            if (found == null) throw new Exception($"The shader \"{shader}\" was not found.");
            var m = Files.Asset(path, () => new Material(found));
            m.shader = found;
            return m;
        }

        /// <summary>Standard, URP and HDRP each have their own names for "one can see through it".</summary>
        static void SeeThrough(Material m)
        {
            void Set(string slot, float value) { if (m.HasProperty(slot)) m.SetFloat(slot, value); }
            Set("_Surface", 1); Set("_SurfaceType", 1); Set("_Blend", 0); Set("_BlendMode", 0); Set("_Mode", 2);
            Set("_SrcBlend", (float)BlendMode.SrcAlpha); Set("_DstBlend", (float)BlendMode.OneMinusSrcAlpha); Set("_SrcBlendAlpha", 1); Set("_DstBlendAlpha", (float)BlendMode.OneMinusSrcAlpha);
            Set("_AlphaCutoffEnable", 0); Set("_ZWrite", 0);
            m.SetOverrideTag("RenderType", "Transparent");
            m.EnableKeyword("_SURFACE_TYPE_TRANSPARENT");
            m.EnableKeyword("_ALPHABLEND_ON");
            m.renderQueue = (int)RenderQueue.Transparent;
            EditorUtility.SetDirty(m);
        }

        static Material Glass(string path)
        {
            var m = Lit(path);
            foreach (var slot in new[] { "_BaseColor", "_Color" }) if (m.HasProperty(slot)) m.SetColor(slot, new Color(.78f, .86f, .86f, .22f));
            foreach (var slot in new[] { "_Smoothness", "_Glossiness" }) if (m.HasProperty(slot)) m.SetFloat(slot, .94f);
            SeeThrough(m);
            return m;
        }

        /// <summary>output/textures/NAME/Unity (PNGs, surface.json) -> Assets/LocalAI/Textures/NAME: the material, and a plate of the real size with it. A sticker lies a hair in front of the wall.</summary>
        public static GameObject ImportTextures(string folder)
        {
            var info = JsonUtility.FromJson<SurfaceInfo>(File.ReadAllText(Path.Combine(folder, "surface.json")));
            string target = Files.Folder($"Assets/LocalAI/Textures/{info.name}");
            var material = Surface(folder, target, $"{target}/M_{info.name}.mat", info.name);
            bool sticker = info.kind == "decal";
            if (sticker) SeeThrough(material);

            var plate = new GameObject(info.name);
            try
            {
                var quad = GameObject.CreatePrimitive(PrimitiveType.Quad);
                quad.name = "Plate";
                quad.transform.SetParent(plate.transform, false);
                quad.transform.localScale = new Vector3(info.metres, info.metres, 1);
                quad.transform.localPosition = new Vector3(0, 0, sticker ? -.003f : 0);
                var r = quad.GetComponent<MeshRenderer>();
                r.sharedMaterial = material;
                if (sticker)
                {
                    UnityEngine.Object.DestroyImmediate(quad.GetComponent<Collider>());
                    r.shadowCastingMode = ShadowCastingMode.Off;
                }
                var prefab = PrefabUtility.SaveAsPrefabAsset(plate, $"{target}/{info.name}.prefab");
                AssetDatabase.SaveAssets();
                Debug.Log($"[Local AI] {(sticker ? "sticker" : "material")} ready: {target}/M_{info.name}.mat ({info.metres:0.##} m)", prefab);
                return prefab;
            }
            finally { UnityEngine.Object.DestroyImmediate(plate); }
        }

        static ModelImporterClipAnimation[] Clips(UnityEditor.ModelImporter fbx, Info info)
        {
            var clips = new List<ModelImporterClipAnimation>();
            foreach (var c in fbx.defaultClipAnimations)
            {
                string name = c.takeName.Contains("|") ? c.takeName.Substring(c.takeName.LastIndexOf('|') + 1) : c.takeName;
                if (name == "bind_pose") continue;                      // only there for Unreal
                c.name = name;
                c.loopTime = info.loop;
                // in place: the body stays where the author put it; root motion: the Animator moves the character
                c.lockRootRotation = c.lockRootHeightY = true;
                c.keepOriginalOrientation = c.keepOriginalPositionY = true;
                c.lockRootPositionXZ = !info.root_motion;
                c.keepOriginalPositionXZ = true;
                clips.Add(c);
            }
            return clips.ToArray();
        }

        static AnimatorController Controller(string path, AnimationClip[] clips, Info info)
        {
            AssetDatabase.DeleteAsset(path);
            var controller = AnimatorController.CreateAnimatorControllerAtPath(path);
            var machine = controller.layers[0].stateMachine;
            var first = clips.FirstOrDefault(c => c.name == "idle") ?? clips[0];
            foreach (var name in info.motions)
            {
                var clip = clips.FirstOrDefault(c => c.name == name);
                if (clip == null) continue;
                var state = machine.AddState(name);
                state.motion = clip;
                if (clip == first) machine.defaultState = state;
            }
            return controller;
        }

        static bool Humanoid(GameObject model, out HumanDescription human)
        {
            var all = model.GetComponentsInChildren<Transform>();
            var bones = new List<HumanBone>();
            string Clean(string n) => n.Contains(":") ? n.Substring(n.LastIndexOf(':') + 1) : n;
            foreach (var t in all)
            {
                string n = Clean(t.name), to = null;
                if (!Body.TryGetValue(n, out to))
                {
                    // LeftHandIndex2 -> Left Index Intermediate
                    foreach (var side in new[] { "Left", "Right" })
                        foreach (var finger in new[] { "Thumb", "Index", "Middle", "Ring", "Pinky" })
                            for (int i = 1; i <= 3; i++)
                                if (n == $"{side}Hand{finger}{i}")
                                    to = $"{side} {(finger == "Pinky" ? "Little" : finger)} {new[] { "Proximal", "Intermediate", "Distal" }[i - 1]}";
                }
                if (to != null) bones.Add(new HumanBone { boneName = t.name, humanName = to, limit = new HumanLimit { useDefaultValues = true } });
            }
            human = new HumanDescription
            {
                human = bones.ToArray(),
                skeleton = all.Select(t => new SkeletonBone { name = t.name, position = t.localPosition, rotation = t.localRotation, scale = t.localScale }).ToArray(),
                upperArmTwist = .5f, lowerArmTwist = .5f, upperLegTwist = .5f, lowerLegTwist = .5f, armStretch = .05f, legStretch = .05f, feetSpacing = 0, hasTranslationDoF = false,
            };
            var missing = HumanTrait.BoneName.Where((b, i) => HumanTrait.RequiredBone(i) && bones.All(x => x.humanName != b)).ToArray();
            if (missing.Length > 0) Debug.LogWarning($"[Local AI] not a Humanoid rig, missing: {string.Join(", ", missing)}. It is imported as Generic.");
            return missing.Length == 0;
        }

        static string Find(Transform t, string name)
        {
            var hit = t.GetComponentsInChildren<Transform>().FirstOrDefault(x => x.name == name);
            return hit == null ? "" : AnimationUtility.CalculateTransformPath(hit, t);
        }
    }
}
