using UnityEngine;

namespace LocalAI
{
    /// <summary>The lamp of an effect: flickers in a loop, flashes and dies away in a one-time effect.</summary>
    [RequireComponent(typeof(Light)), ExecuteAlways]
    public class EffectLight : MonoBehaviour
    {
        public float intensity = 4f;
        public float seconds = 1f;
        public bool loop = true;
        [Range(0, 1)] public float flicker = .25f;

        Light lamp;
        ParticleSystem effect;
        float born;

        void OnEnable()
        {
            lamp = GetComponent<Light>();
            effect = GetComponentInParent<ParticleSystem>();
            born = Time.time;
        }

        void Update()
        {
            float t = effect != null ? effect.time : Time.time - born;
            if (loop)
            {
                bool on = effect == null || effect.isPlaying || !Application.isPlaying;
                lamp.intensity = on ? intensity * (1 - flicker + 2 * flicker * Mathf.PerlinNoise(Time.time * 7f, .5f)) : 0;
                return;
            }
            if (effect != null && !effect.isPlaying && !effect.isPaused) t = seconds;
            Flash(t);
        }

        /// <summary>How bright a one-time effect is t seconds after it started.</summary>
        public void Flash(float t)
        {
            float k = Mathf.Clamp01(t / Mathf.Max(seconds, .01f));
            GetComponent<Light>().intensity = intensity * Mathf.Min(1, k / .08f) * (1 - k) * (1 - k);
        }
    }
}
