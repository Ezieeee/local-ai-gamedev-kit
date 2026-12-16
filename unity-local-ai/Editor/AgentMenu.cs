#pragma warning disable UAL0010, UAL0013   // Unity 6.7 wants an attribute for static fields that older versions do not have; nothing here needs a reset
using System;
using System.Linq;
using UnityEditor;
using UnityEditor.PackageManager;
using UnityEditor.PackageManager.Requests;
using UnityEngine;

namespace LocalAI.Editor
{
    /// <summary>One click instead of five settings: lets the local AI agent (Continue in VS Code) work in this project through MCP for Unity.</summary>
    public static class AgentMenu
    {
        const string Package = "https://github.com/CoplayDev/unity-mcp.git?path=/MCPForUnity#v10.3.0";
        const string Waiting = "LocalAI.ConnectWhenReady";
        static AddRequest adding;

        static Type Find(string name) => AppDomain.CurrentDomain.GetAssemblies().Where(a => a.GetName().Name == "MCPForUnity.Editor").Select(a => a.GetType(name)).FirstOrDefault(t => t != null);

        [MenuItem("Tools/Local AI/Connect the AI agent")]
        static void Connect()
        {
            if (Find("MCPForUnity.Editor.Services.Transport.Transports.StdioBridgeHost") != null) { Start(); return; }
            if (!EditorUtility.DisplayDialog("Local AI", ImportWindow.T("The agent needs the free package \"MCP for Unity\" (MIT licence) in this project. Unity downloads it from github.com/CoplayDev/unity-mcp.",
                "Az ügynöknek az ingyenes \"MCP for Unity\" csomag kell ebbe a projektbe (MIT licenc). A Unity innen tölti le: github.com/CoplayDev/unity-mcp."), ImportWindow.T("Add it", "Hozzáadás"), ImportWindow.T("Cancel", "Mégse"))) return;
            SessionState.SetBool(Waiting, true);                        // the scripts are loaded again after the package arrives
            adding = Client.Add(Package);
            EditorApplication.update += Wait;
        }

        static void Wait()
        {
            if (!adding.IsCompleted) return;
            EditorApplication.update -= Wait;
            if (adding.Status != StatusCode.Failure) return;
            SessionState.EraseBool(Waiting);
            Debug.LogError(ImportWindow.T("[Local AI] MCP for Unity could not be added. It needs Git for Windows and an internet connection.\n", "[Local AI] Az MCP for Unity nem adható hozzá. Git for Windows és internet kell hozzá.\n") + adding.Error?.message);
        }

        [InitializeOnLoadMethod]
        static void AfterLoading()
        {
            if (SessionState.GetBool(Waiting, false) && Find("MCPForUnity.Editor.Services.Transport.Transports.StdioBridgeHost") != null)
                EditorApplication.delayCall += () => { SessionState.EraseBool(Waiting); Start(); };
        }

        /// <summary>Local connection (stdio), no usage statistics, connected again by itself each time the project opens.</summary>
        public static void Start()
        {
            EditorPrefs.SetBool("MCPForUnity.TelemetryDisabled", true);
            EditorPrefs.SetBool("MCPForUnity.UseHttpTransport", false);
            EditorPrefs.SetBool("MCPForUnity.SetupDismissed", true);
            var settings = Find("MCPForUnity.Editor.Services.EditorConfigurationCache");
            var now = settings?.GetProperty("Instance")?.GetValue(null);
            settings?.GetMethod("SetUseHttpTransport")?.Invoke(now, new object[] { false });
            var bridge = Find("MCPForUnity.Editor.Services.Transport.Transports.StdioBridgeHost");
            bridge?.GetMethod("StartAutoConnect")?.Invoke(null, null);
            bool running = bridge?.GetProperty("IsRunning")?.GetValue(null) is bool b && b;
            if (running) Debug.Log(ImportWindow.T("[Local AI] The agent can work in this project. In VS Code: Continue > Agent mode.", "[Local AI] Az ügynök dolgozhat ebben a projektben. VS Code: Continue > Agent mód."));
            else Debug.LogWarning(ImportWindow.T("[Local AI] The connection did not start. Open Window > MCP for Unity, choose Stdio and press Start.", "[Local AI] A kapcsolat nem indult el. Window > MCP for Unity, válaszd a Stdio-t, majd Start."));
        }
    }
}
