#pragma warning disable UAL0010, UAL0013   // Unity 6.7 wants an attribute for static fields that older versions do not have; nothing here needs a reset
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using UnityEditor;
using UnityEngine;

namespace LocalAI.Editor
{
    /// <summary>Tools > Local AI > Import: everything that is ready in ComfyUI's output folder, one click to bring it in.</summary>
    public class ImportWindow : EditorWindow
    {
        const string Key = "LocalAI.Output";
        string output;
        Vector2 scroll;
        readonly List<Item> found = new List<Item>();

        const string Tongue = "LocalAI.Hungarian";

        /// <summary>The texts of this package in English or Hungarian. The button in the window switches it.</summary>
        internal static string T(string english, string hungarian) => EditorPrefs.GetBool(Tongue, Application.systemLanguage == SystemLanguage.Hungarian) ? hungarian : english;

        struct Item
        {
            public string name, folder;
            public string kind;                                         // the folder in ComfyUI's output: vfx, 3d, textures
            public DateTime time;
            public string Asset() => $"Assets/LocalAI/{(kind == "vfx" ? "Effects" : kind == "3d" ? "Models" : "Textures")}/{name}/{name}.prefab";
        }

        [MenuItem("Tools/Local AI/Import effects and models...")]
        static void Open() => GetWindow<ImportWindow>("Local AI").Refresh();

        [MenuItem("Tools/Local AI/Import everything new")]
        static void ImportNew()
        {
            var w = CreateInstance<ImportWindow>();                     // not shown, it only looks for what is ready
            try
            {
                int made = 0;
                foreach (var x in w.found.ToArray())
                    if (!File.Exists(x.Asset())) { Bring(x.folder); made++; }
                Debug.Log(made == 0 ? T("[Local AI] nothing new", "[Local AI] nincs új") : T("[Local AI] imported: ", "[Local AI] behozva: ") + made);
            }
            finally { DestroyImmediate(w); }
        }

        void OnEnable()
        {
            output = EditorPrefs.GetString(Key, @"C:\AI\ComfyUI\ComfyUI\output");
            Refresh();
        }

        void Refresh()
        {
            found.Clear();
            foreach (var (kind, file) in new[] { ("vfx", "effect.json"), ("3d", "model.json"), ("textures", "surface.json") })
            {
                string place = Path.Combine(output ?? "", kind);
                if (!Directory.Exists(place)) continue;
                foreach (var d in Directory.GetDirectories(place))
                {
                    string f = Path.Combine(d, "Unity", file);
                    if (File.Exists(f)) found.Add(new Item { name = Path.GetFileName(d), folder = Path.Combine(d, "Unity"), kind = kind, time = File.GetLastWriteTime(f) });
                }
            }
            found.Sort((a, b) => b.time.CompareTo(a.time));
            Repaint();
        }

        void OnGUI()
        {
            EditorGUILayout.Space();
            using (new EditorGUILayout.HorizontalScope())
            {
                string now = EditorGUILayout.DelayedTextField(T("ComfyUI output folder", "A ComfyUI output mappája"), output);
                if (GUILayout.Button("...", GUILayout.Width(28))) now = EditorUtility.OpenFolderPanel(T("ComfyUI output folder", "A ComfyUI output mappája"), output, "") is string s && s != "" ? s : now;
                if (now != output) { output = now; EditorPrefs.SetString(Key, output); Refresh(); }
            }
            using (new EditorGUILayout.HorizontalScope())
            {
                if (GUILayout.Button(T("Refresh", "Frissítés"))) Refresh();
                if (GUILayout.Button(T("Magyar", "English"), GUILayout.Width(70))) EditorPrefs.SetBool(Tongue, T("", "hu") == "");
            }
            if (found.Count == 0)
                EditorGUILayout.HelpBox(T("Nothing here yet. In ComfyUI set \"engine\" to Unity (or Unreal + Unity) in the last box and press Run.", "Itt még nincs semmi. A ComfyUI utolsó dobozában állítsd a motort Unity-re (vagy Unreal + Unity-re), majd Run."), MessageType.Info);
            scroll = EditorGUILayout.BeginScrollView(scroll);
            foreach (var x in found.ToArray())
                using (new EditorGUILayout.HorizontalScope(EditorStyles.helpBox))
                {
                    string asset = x.Asset();
                    bool here = File.Exists(asset);
                    EditorGUILayout.LabelField((x.kind == "vfx" ? T("Effect", "Effekt") : x.kind == "3d" ? T("Model", "Modell") : T("Texture", "Textúra")) + "   " + x.name, here ? T("in the project", "a projektben van") : x.time.ToString("yyyy-MM-dd HH:mm"));
                    if (GUILayout.Button(here ? T("Again", "Újra") : T("Import", "Behozás"), GUILayout.Width(70))) Show(Bring(x.folder));
                    using (new EditorGUI.DisabledScope(!here))
                        if (GUILayout.Button(T("Into scene", "Jelenetbe"), GUILayout.Width(80))) Place(AssetDatabase.LoadAssetAtPath<GameObject>(asset));
                }
            EditorGUILayout.EndScrollView();
        }

        /// <summary>Imports one "Unity" folder of the kit. Also usable from your own scripts and by the AI agent.</summary>
        public static GameObject Bring(string folder)
        {
            if (File.Exists(Path.Combine(folder, "effect.json"))) return EffectImporter.Import(folder);
            if (File.Exists(Path.Combine(folder, "model.json"))) return ModelImport.Import(folder);
            if (File.Exists(Path.Combine(folder, "surface.json"))) return ModelImport.ImportTextures(folder);
            if (Directory.Exists(Path.Combine(folder, "Unity"))) return Bring(Path.Combine(folder, "Unity"));
            throw new FileNotFoundException($"No effect.json, model.json or surface.json in {folder}");
        }

        static void Show(GameObject o)
        {
            Selection.activeObject = o;
            EditorGUIUtility.PingObject(o);
        }

        static void Place(GameObject prefab)
        {
            var o = (GameObject)PrefabUtility.InstantiatePrefab(prefab);
            var view = SceneView.lastActiveSceneView;
            if (view != null) o.transform.position = view.pivot;
            Undo.RegisterCreatedObjectUndo(o, "Place " + prefab.name);
            Selection.activeGameObject = o;
        }
    }
}
