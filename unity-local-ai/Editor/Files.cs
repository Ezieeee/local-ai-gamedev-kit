#pragma warning disable UAL0010, UAL0013   // Unity 6.7 wants an attribute for static fields that older versions do not have; nothing here needs a reset
using System;
using System.IO;
using UnityEditor;
using UnityEngine;

namespace LocalAI.Editor
{
    static class Files
    {
        /// <summary>Makes the folder (and everything above it) if it is not there.</summary>
        public static string Folder(string path)
        {
            string done = "Assets";
            foreach (var part in path.Split('/'))
            {
                if (part == "Assets") continue;
                if (!AssetDatabase.IsValidFolder($"{done}/{part}")) AssetDatabase.CreateFolder(done, part);
                done += "/" + part;
            }
            return done;
        }

        public static Texture2D Texture(string source, string folder, Action<TextureImporter> set)
        {
            string path = $"{folder}/{Path.GetFileName(source)}";
            File.Copy(source, path, true);
            File.SetAttributes(path, FileAttributes.Normal);
            AssetDatabase.ImportAsset(path, ImportAssetOptions.ForceSynchronousImport);
            var t = (TextureImporter)AssetImporter.GetAtPath(path);
            t.mipmapEnabled = true;
            set(t);
            t.SaveAndReimport();
            return AssetDatabase.LoadAssetAtPath<Texture2D>(path);
        }

        /// <summary>The asset at this path, or a new one. An existing one keeps its identity, so scenes that use it stay whole.</summary>
        public static T Asset<T>(string path, Func<T> make) where T : UnityEngine.Object
        {
            var old = AssetDatabase.LoadAssetAtPath<T>(path);
            if (old != null) return old;
            var made = make();
            AssetDatabase.CreateAsset(made, path);
            return made;
        }
    }
}
