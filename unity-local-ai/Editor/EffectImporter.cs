#pragma warning disable UAL0010, UAL0013   // Unity 6.7 wants an attribute for static fields that older versions do not have; nothing here needs a reset
using System;
using System.IO;
using UnityEditor;
using UnityEngine;

namespace LocalAI.Editor
{
    /// <summary>output/vfx/NAME/Unity (effect.json, sheet, sprites) -> Assets/LocalAI/Effects/NAME/NAME.prefab</summary>
    public static class EffectImporter
    {
#pragma warning disable 0649
        [Serializable] class Plan { public string name; public bool loop; public float seconds; public MainPart main; public Layer[] layers; public Lamp light; }
        [Serializable] class MainPart { public string blend, color, sheet; public float size, brightness; public bool on_ground; public int columns, rows; public Card[] cards; }
        [Serializable] class Card { public float x, y, z, size, phase, start, angle, brightness; public bool mirror; public float[] tint; }
        [Serializable] class Layer
        {
            public string name, sprite, blend, direction;
            public int burst;
            public float rate, start, spread, radius, gravity, drag, turbulence, grow, brightness, opacity, lift;
            public float[] life, speed, size;
            public string[] colors;
        }
        [Serializable] class Lamp { public string color; public float brightness, radius; }
#pragma warning restore 0649

        public static GameObject Import(string folder)
        {
            var plan = JsonUtility.FromJson<Plan>(File.ReadAllText(Path.Combine(folder, "effect.json")));
            string target = Files.Folder($"Assets/LocalAI/Effects/{plan.name}");
            var root = new GameObject(plan.name);
            try
            {
                var sheet = Files.Texture(Path.Combine(folder, plan.main.sheet), target, t => { t.alphaIsTransparency = true; t.wrapMode = TextureWrapMode.Clamp; t.maxTextureSize = 8192; });
                var material = Material(target, "M_" + plan.name, sheet, plan.main.blend, plan.main.brightness);
                root.AddComponent<ParticleSystem>();                    // empty, but Play and Stop on it reach everything below
                var empty = root.GetComponent<ParticleSystem>();
                empty.Stop(true, ParticleSystemStopBehavior.StopEmittingAndClear);
                var whole = empty.main;
                whole.duration = plan.seconds;
                whole.loop = plan.loop;
                var nothing = empty.emission;
                nothing.enabled = false;
                var hidden = root.GetComponent<ParticleSystemRenderer>();
                hidden.enabled = false;
                hidden.sharedMaterial = material;
                for (int i = 0; i < plan.main.cards.Length; i++) BuildCard(root, plan, plan.main.cards[i], i, material);
                foreach (var y in plan.layers ?? new Layer[0])
                {
                    var picture = Files.Texture(Path.Combine(folder, $"T_FX_{y.sprite}.png"), Files.Folder("Assets/LocalAI/Effects/Shared"), t => { t.alphaIsTransparency = true; t.wrapMode = TextureWrapMode.Clamp; });
                    BuildLayer(root, plan, y, Material(target, $"M_{plan.name}_{y.name}", picture, y.blend, y.brightness));
                }
                if (plan.light != null && plan.light.brightness > 0) BuildLight(root, plan);
                string path = $"{target}/{plan.name}.prefab";
                var prefab = PrefabUtility.SaveAsPrefabAsset(root, path);
                AssetDatabase.SaveAssets();
                Debug.Log($"[Local AI] effect ready: {path}", prefab);
                return prefab;
            }
            finally { UnityEngine.Object.DestroyImmediate(root); }
        }

        static Material Material(string folder, string name, Texture2D picture, string blend, float brightness)
        {
            bool glows = blend != "alpha";
            var shader = Shader.Find("Local AI/Effect");
            if (shader == null) throw new Exception("The shader \"Local AI/Effect\" is missing. Import the whole package again.");
            var m = Files.Asset($"{folder}/{name}.mat", () => new Material(shader));
            m.shader = shader;
            m.SetTexture("_MainTex", picture);
            m.SetFloat("_Brightness", glows ? brightness : Mathf.Min(brightness, 1));
            m.SetFloat("_Dst", (float)(glows ? UnityEngine.Rendering.BlendMode.One : UnityEngine.Rendering.BlendMode.OneMinusSrcAlpha));
            m.renderQueue = glows ? 3010 : 3000;
            EditorUtility.SetDirty(m);
            return m;
        }

        static ParticleSystemRenderer Renderer(ParticleSystem ps, Material m, int order)
        {
            var r = ps.GetComponent<ParticleSystemRenderer>();
            r.sharedMaterial = m;
            r.sortingOrder = order;
            r.maxParticleSize = 10;                                     // the usual limit (half a screen) makes large effects shrink when you go near
            r.shadowCastingMode = UnityEngine.Rendering.ShadowCastingMode.Off;
            r.receiveShadows = false;
            r.SetActiveVertexStreams(new System.Collections.Generic.List<ParticleSystemVertexStream> {
                ParticleSystemVertexStream.Position, ParticleSystemVertexStream.Color, ParticleSystemVertexStream.UV, ParticleSystemVertexStream.UV2, ParticleSystemVertexStream.AnimBlend });
            return r;
        }

        /// <summary>One picture of the flipbook. Fire, smoke and explosions have three that cover each other: that gives them depth.</summary>
        static void BuildCard(GameObject root, Plan plan, Card card, int number, Material material)
        {
            var o = new GameObject("Picture" + (number + 1));
            o.transform.SetParent(root.transform, false);
            o.transform.localPosition = new Vector3(card.x, card.y, card.z);
            var ps = o.AddComponent<ParticleSystem>();
            ps.Stop(true, ParticleSystemStopBehavior.StopEmittingAndClear);
            var main = ps.main;
            main.duration = plan.seconds;
            main.loop = plan.loop;
            main.startLifetime = plan.loop ? 100000 : plan.seconds;     // a loop is one picture that never dies: no gap between two rounds
            main.startSpeed = 0;
            main.startDelay = card.start;
            main.startSize = card.size;
            main.startRotation = card.angle * Mathf.Deg2Rad;
            var tint = new Color(1, 1, 1) * (plan.main.blend == "alpha" ? 1 : Mathf.Min(card.brightness / plan.main.brightness, 1));
            if (card.tint != null && card.tint.Length == 3) tint *= new Color(card.tint[0], card.tint[1], card.tint[2]);
            if (PlayerSettings.colorSpace == ColorSpace.Linear) tint = tint.gamma;  // the Particle System turns it back into linear light
            tint *= Colour(plan.main.color);
            tint.a = 1;
            main.startColor = tint;
            main.maxParticles = 1;
            main.scalingMode = ParticleSystemScalingMode.Hierarchy;
            main.simulationSpace = ParticleSystemSimulationSpace.Local;
            main.stopAction = ParticleSystemStopAction.None;
            var emission = ps.emission;
            emission.rateOverTime = 0;
            emission.SetBursts(new[] { new ParticleSystem.Burst(0, 1) });
            var shape = ps.shape;
            shape.enabled = false;
            int pictures = plan.main.columns * plan.main.rows;
            var sheet = ps.textureSheetAnimation;
            sheet.enabled = true;
            sheet.numTilesX = plan.main.columns;
            sheet.numTilesY = plan.main.rows;
            if (plan.loop)
            {
                sheet.timeMode = ParticleSystemAnimationTimeMode.FPS;
                sheet.fps = pictures / plan.seconds;
                sheet.frameOverTime = new ParticleSystem.MinMaxCurve(1, AnimationCurve.Linear(0, 0, 1, 1));
            }
            else sheet.frameOverTime = new ParticleSystem.MinMaxCurve(.9999f, AnimationCurve.Linear(0, 0, 1, 1));
            if (plan.loop) sheet.startFrame = card.phase;
            var r = Renderer(ps, material, 1);
            r.flip = new Vector3(card.mirror ? 1 : 0, 0, 0);
            r.renderMode = ParticleSystemRenderMode.Billboard;
            r.alignment = ParticleSystemRenderSpace.Facing;
            if (plan.main.on_ground)
            {
                r.renderMode = ParticleSystemRenderMode.VerticalBillboard;
                r.pivot = new Vector3(0, .5f, 0);
            }
        }

        static void BuildLayer(GameObject root, Plan plan, Layer y, Material material)
        {
            var o = new GameObject(y.name);
            o.transform.SetParent(root.transform, false);
            o.transform.localPosition = new Vector3(0, y.lift, 0);
            var ps = o.AddComponent<ParticleSystem>();
            ps.Stop(true, ParticleSystemStopBehavior.StopEmittingAndClear);
            var main = ps.main;
            main.duration = plan.seconds;
            main.loop = plan.loop;
            main.prewarm = plan.loop;
            main.startDelay = plan.loop ? 0 : y.start;
            main.startLifetime = Between(y.life);
            main.startSpeed = y.direction == "in" ? new ParticleSystem.MinMaxCurve(-y.speed[1], -y.speed[0]) : Between(y.speed);
            main.startSize = Between(y.size);
            main.startRotation = y.sprite == "ring" || y.sprite == "streak" ? 0 : new ParticleSystem.MinMaxCurve(0, Mathf.PI * 2);
            main.gravityModifier = y.gravity / 9.81f;
            main.scalingMode = ParticleSystemScalingMode.Hierarchy;
            main.simulationSpace = plan.loop ? ParticleSystemSimulationSpace.World : ParticleSystemSimulationSpace.Local;
            main.maxParticles = Mathf.Clamp(Mathf.CeilToInt(plan.loop ? y.rate * y.life[1] * 1.5f + 10 : y.burst), 1, 2000);
            var emission = ps.emission;
            emission.rateOverTime = plan.loop ? y.rate : 0;
            if (!plan.loop) emission.SetBursts(new[] { new ParticleSystem.Burst(0, (short)y.burst) });

            var shape = ps.shape;
            shape.enabled = true;
            shape.radius = Mathf.Max(y.radius, .001f);
            switch (y.direction)
            {
                case "up":
                case "down":
                    shape.shapeType = ParticleSystemShapeType.Cone;
                    shape.angle = Mathf.Min(y.spread, 89);
                    shape.rotation = new Vector3(y.direction == "up" ? -90 : 90, 0, 0);
                    break;
                case "out":
                    shape.shapeType = ParticleSystemShapeType.Circle;
                    shape.rotation = new Vector3(90, 0, 0);
                    break;
                default:
                    shape.shapeType = ParticleSystemShapeType.Sphere;
                    if (y.direction == "in") shape.radiusThickness = 0;
                    break;
            }
            if (y.drag > .01f)
            {
                var slow = ps.limitVelocityOverLifetime;
                slow.enabled = true;
                slow.limit = 1000;
                slow.dampen = 0;
                slow.drag = y.drag;
                slow.multiplyDragByParticleSize = false;
                slow.multiplyDragByParticleVelocity = false;
            }
            if (y.turbulence > .01f)
            {
                var noise = ps.noise;
                noise.enabled = true;
                noise.strength = y.turbulence * .5f;
                noise.frequency = .7f;
                noise.scrollSpeed = .4f;
                noise.octaveCount = 2;
            }
            if (Mathf.Abs(y.grow - 1) > .01f)
            {
                float most = Mathf.Max(1, y.grow);
                var size = ps.sizeOverLifetime;
                size.enabled = true;
                size.size = new ParticleSystem.MinMaxCurve(most, AnimationCurve.Linear(0, 1 / most, 1, y.grow / most));
            }
            var colour = ps.colorOverLifetime;
            colour.enabled = true;
            var g = new Gradient();
            g.SetKeys(new[] { new GradientColorKey(Colour(y.colors[0]), 0), new GradientColorKey(Colour(y.colors[1]), 1) },
                      new[] { new GradientAlphaKey(0, 0), new GradientAlphaKey(y.opacity, .08f), new GradientAlphaKey(y.opacity, .6f), new GradientAlphaKey(0, 1) });
            colour.color = g;
            var r = Renderer(ps, material, y.blend == "alpha" ? 0 : 2);
            if (y.sprite == "streak")
            {
                r.renderMode = ParticleSystemRenderMode.Stretch;
                r.lengthScale = 2.5f;
                r.velocityScale = .02f;
            }
            else if (y.sprite == "ring" && plan.main.on_ground)         // a shock wave runs along the floor
                r.renderMode = ParticleSystemRenderMode.HorizontalBillboard;
        }

        static void BuildLight(GameObject root, Plan plan)
        {
            var o = new GameObject("Light");
            o.transform.SetParent(root.transform, false);
            float away = Mathf.Max(plan.main.size * .6f, .3f);          // from the floor, or from whatever is next to it
            float power = plan.light.brightness * .5f * away * away;    // light gets weaker with the square of the distance: a small lamp close by is as bright as a big one far away
            o.transform.localPosition = new Vector3(0, plan.main.on_ground ? away : 0, 0);
            var lamp = o.AddComponent<Light>();
            lamp.type = LightType.Point;
            lamp.color = Colour(plan.light.color);
            lamp.range = plan.light.radius;
            lamp.shadows = LightShadows.None;
            lamp.intensity = power;
            var e = o.AddComponent<EffectLight>();
            e.intensity = power;
            e.seconds = plan.seconds;
            e.loop = plan.loop;
        }

        static ParticleSystem.MinMaxCurve Between(float[] x) => new ParticleSystem.MinMaxCurve(x[0], x[x.Length - 1]);
        static Color Colour(string s) => ColorUtility.TryParseHtmlString(s, out var c) ? c : Color.white;
    }
}
