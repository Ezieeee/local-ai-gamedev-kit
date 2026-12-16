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
        [Serializable] class Info { public string name; public bool person, skeleton, root_motion, loop; public string[] motions; }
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
            var material = Surface(Path.Combine(folder, "textures"), pictures, $"{target}/M_{info.name}.mat", info.name);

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
                fbx.AddRemap(new AssetImporter.SourceAssetIdentifier(typeof(Material), m.name), material);
            fbx.SaveAndReimport();

            var made = (GameObject)PrefabUtility.InstantiatePrefab(AssetDatabase.LoadAssetAtPath<GameObject>(path));
            try
            {
                foreach (var r in made.GetComponentsInChildren<Renderer>()) r.sharedMaterials = r.sharedMaterials.Select(_ => material).ToArray();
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

            string shader = "Standard";
            if (GraphicsSettings.currentRenderPipeline != null)
                shader = GraphicsSettings.currentRenderPipeline.GetType().Name.Contains("HD") ? "HDRP/Lit" : "Universal Render Pipeline/Lit";
            var found = Shader.Find(shader);
            if (found == null) throw new Exception($"The shader \"{shader}\" was not found.");
            var m = Files.Asset(path, () => new Material(found));
            m.shader = found;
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
