// Unlit particles for the effects of the kit. Works in the Built-in pipeline and in URP (no LightMode tag = drawn by both).
Shader "Local AI/Effect"
{
    Properties
    {
        [MainTexture] _MainTex ("Sheet", 2D) = "white" {}
        [HDR] _Color ("Tint", Color) = (1, 1, 1, 1)
        _Brightness ("Brightness", Float) = 1
        [Enum(UnityEngine.Rendering.BlendMode)] _Dst ("Blend: One = glows, OneMinusSrcAlpha = covers", Float) = 1
    }
    SubShader
    {
        Tags { "Queue" = "Transparent" "RenderType" = "Transparent" "IgnoreProjector" = "True" "PreviewType" = "Plane" }
        Blend SrcAlpha [_Dst], Zero OneMinusSrcAlpha
        ZWrite Off
        Cull Off

        Pass
        {
            CGPROGRAM
            #pragma vertex vert
            #pragma fragment frag
            #pragma target 3.0
            #pragma multi_compile_instancing
            #pragma multi_compile_fog
            #include "UnityCG.cginc"

            sampler2D _MainTex;
            float4 _MainTex_ST;
            half4 _Color;
            half _Brightness;
            float _Dst;

            struct appdata
            {
                float4 vertex : POSITION;
                half4 color : COLOR;
                float4 uv : TEXCOORD0;      // xy: this picture, zw: the next one
                float blend : TEXCOORD1;    // how far it is on the way to the next one
                UNITY_VERTEX_INPUT_INSTANCE_ID
            };

            struct v2f
            {
                float4 pos : SV_POSITION;
                half4 color : COLOR;
                float4 uv : TEXCOORD0;
                float blend : TEXCOORD1;
                UNITY_FOG_COORDS(2)
                UNITY_VERTEX_OUTPUT_STEREO
            };

            v2f vert (appdata v)
            {
                v2f o;
                UNITY_SETUP_INSTANCE_ID(v);
                UNITY_INITIALIZE_OUTPUT(v2f, o);
                UNITY_INITIALIZE_VERTEX_OUTPUT_STEREO(o);
                o.pos = UnityObjectToClipPos(v.vertex);
                o.color = v.color;
                o.uv = v.uv;
                o.blend = v.blend;
                UNITY_TRANSFER_FOG(o, o.pos);
                return o;
            }

            half4 frag (v2f i) : SV_Target
            {
                half4 a = tex2D(_MainTex, i.uv.xy), b = tex2D(_MainTex, i.uv.zw);
                half alpha = lerp(a.a, b.a, i.blend);
                // colours are mixed by how much of each picture is there, so that the empty one does not bleach the other
                half3 rgb = lerp(a.rgb * a.a, b.rgb * b.a, i.blend) / max(alpha, 1e-3);
                half4 c = half4(rgb * _Color.rgb * i.color.rgb * _Brightness, saturate(alpha * _Color.a * i.color.a));
                if (_Dst < 1.5) { UNITY_APPLY_FOG_COLOR(i.fogCoord, c, half4(0, 0, 0, 0)); }
                else { UNITY_APPLY_FOG(i.fogCoord, c); }
                return c;
            }
            ENDCG
        }
    }
}
