"""Proxy between Continue and MCP for Unity: fewer tools, and the model gets "eyes".

1. MCP for Unity offers 48 tools, about 25,000 tokens of descriptions that a local model would read with every request.
   Only what is useful while making a game stays. Tools that ask for a paid key (generate_..., import_model) are left out.
2. Continue (2.0) does not pass pictures on to the model. Here the local colibri model (Qwen4) describes the screenshot,
   and the description goes on in place of the picture. Local only, no paid API.

Settings (environment variables, all optional):
  UNITY_TOOLS     names of tools with commas, or "all"
  VISION_API      http://127.0.0.1:8000/v1/chat/completions
  VISION_MODEL    colibri
  VISION_EFFORT   low      (how hard the describing model thinks: off, low, high)
  VISION_TIMEOUT  300      (seconds)
"""
from __future__ import annotations

import json
import os
import sys
import time
import urllib.request
from contextlib import AsyncExitStack

import anyio
import mcp.types as types
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server

API = os.environ.get("VISION_API", "http://127.0.0.1:8000/v1/chat/completions")
MODEL = os.environ.get("VISION_MODEL", "colibri")
EFFORT = os.environ.get("VISION_EFFORT", "low")
TIMEOUT = float(os.environ.get("VISION_TIMEOUT", "300"))
TOOLS = os.environ.get("UNITY_TOOLS") or (
    "execute_code,execute_menu_item,find_gameobjects,find_in_file,manage_animation,manage_asset,manage_camera,manage_components,manage_editor,"
    "manage_gameobject,manage_material,manage_prefabs,manage_scene,refresh_unity,create_script,script_apply_edits,manage_script,delete_script,"
    "validate_script,manage_shader,manage_ui,manage_vfx,read_console")
HERE = os.path.dirname(os.path.abspath(__file__))
LOG = os.path.join(HERE, "vision_proxy.log")

INSTRUCTIONS = (
    "You work in the open Unity project. Look before you change something: find_gameobjects and manage_scene show what is there. "
    "After every script change call refresh_unity, then read_console and fix the errors before you go on. "
    "To see the result: manage_camera with action='screenshot' and include_image=true; you get a description of the picture. "
    "Effects and 3D models made with ComfyUI: execute_menu_item 'Tools/Local AI/Import everything new' brings them in, "
    "the finished prefabs are in Assets/LocalAI/Effects and Assets/LocalAI/Models. Save the scene at the end."
)

SYSTEM = (
    "You are the eyes of an agent that builds a game in Unity but cannot see images. You get a screenshot and describe it so precisely "
    "that the agent can judge and fix its work. Be objective and concrete: every visible object, its shape, size, position and what it "
    "touches; gaps, overlaps, floating or sunken things; materials and colours (pink = missing shader); light and shadows; text and "
    "buttons of the user interface. Answer the agent's question if there is one. Finally list the problems you see, or 'Problems: none'. "
    "Do not invent things you cannot see."
)


def log(text: str) -> None:
    try:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + text + "\n")
    except OSError:
        pass


def describe(b64: str, mime: str, question: str) -> str:
    body = {"model": MODEL, "max_tokens": 4000, "temperature": 0.2, "messages": [
        {"role": "system", "content": SYSTEM},
        {"role": "user", "content": [
            {"type": "text", "text": question or "Is everything in the picture correct? What looks wrong?"},
            {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}}]}]}
    for effort in dict.fromkeys((EFFORT, "off")):
        body["reasoning_effort"] = effort
        request = urllib.request.Request(API, data=json.dumps(body).encode("utf-8"), headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=TIMEOUT) as r:
            text = (json.load(r)["choices"][0]["message"].get("content") or "").strip()
        if text:
            return text
    return "(The vision model returned no description.)"


async def main() -> None:
    env = dict(os.environ, DISABLE_TELEMETRY="1", UNITY_MCP_DISABLE_TELEMETRY="1", FASTMCP_CHECK_FOR_UPDATES="off", FASTMCP_SHOW_SERVER_BANNER="false")
    command = os.path.join(os.path.dirname(sys.executable), "mcp-for-unity.exe")
    wanted = {x.strip() for x in TOOLS.split(",") if x.strip()}
    async with AsyncExitStack() as stack:
        read, write = await stack.enter_async_context(stdio_client(StdioServerParameters(command=command, args=["--transport", "stdio"], env=env)))
        child = await stack.enter_async_context(ClientSession(read, write))
        init = await child.initialize()
        log(f"start: {init.serverInfo.name} {init.serverInfo.version}")
        server = Server("unity", version=init.serverInfo.version, instructions=INSTRUCTIONS)

        async def list_tools(req: types.ListToolsRequest) -> types.ServerResult:
            res = await child.list_tools(params=req.params)
            tools = []
            for t in res.tools:
                if "all" not in wanted and t.name not in wanted:
                    continue
                if t.name == "manage_camera":
                    schema = dict(t.inputSchema)
                    schema["properties"] = dict(schema.get("properties") or {}, question={
                        "type": "string", "description": "With a screenshot: what you want to check in the picture. A vision model describes it for you."})
                    t = t.model_copy(update={"inputSchema": schema})
                tools.append(t)
            return types.ServerResult(res.model_copy(update={"tools": tools}))

        async def call_tool(req: types.CallToolRequest) -> types.ServerResult:
            name, args = req.params.name, dict(req.params.arguments or {})
            question = str(args.pop("question", "") or "") if name == "manage_camera" else ""
            res = await child.call_tool(name, args)
            content = []
            for part in res.content:
                if isinstance(part, types.ImageContent):
                    begin = time.time()
                    try:
                        text = await anyio.to_thread.run_sync(describe, part.data, part.mimeType, question)
                        log(f"{name}: picture described in {time.time() - begin:.1f} s")
                    except Exception as e:                              # an error is a text too, the agent must not hang
                        text = f"(The picture could not be described: {e}. Is the colibri model running?)"
                        log(f"{name}: {e!r}")
                    part = types.TextContent(type="text", text=f"[What the picture shows, described by the local vision model]\n{text}")
                content.append(part)
            return types.ServerResult(res.model_copy(update={"content": content}))

        server.request_handlers[types.ListToolsRequest] = list_tools
        server.request_handlers[types.CallToolRequest] = call_tool
        async with stdio_server() as (sread, swrite):
            await server.run(sread, swrite, server.create_initialization_options())


if __name__ == "__main__":
    anyio.run(main)
