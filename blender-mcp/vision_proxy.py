"""Proxy between Continue and MCP for Blender that gives the model "eyes".

Continue (2.0) does not pass the pictures in an MCP tool's answer on to the model, only the text.
This server forwards everything to blender_mcp unchanged, but has the pictures in the answers (the
viewport from `look`, for example) described in detail by the local colibri model (Qwen4, which reads
images) and returns that description in place of the picture. Local only, no paid API.

The `look` tool gets a new, optional `question` parameter: what the model wants to check in the
picture (it goes to the describing model; blender_mcp never sees it).

Settings (environment variables, all optional):
  VISION_API      http://127.0.0.1:8000/v1/chat/completions
  VISION_MODEL    colibri
  VISION_EFFORT   high     (how hard the describing model thinks: off, low, high; high is more accurate, about 50 s)
  VISION_TIMEOUT  300      (seconds)
"""
from __future__ import annotations

import base64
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
EFFORT = os.environ.get("VISION_EFFORT", "high")
TIMEOUT = float(os.environ.get("VISION_TIMEOUT", "300"))
LOG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "vision_proxy.log")

QUESTION_PARAM = {
    "type": "string",
    "description": (
        "What you want to check in the picture, in your own words (e.g. 'Does the ribbon pass through "
        "the pages? Is there a gap between the spine and the boards?'). The picture is described for you "
        "by a vision model, so ask about exactly what you need to verify. Tip: to check geometry (gaps, "
        "intersections, floating parts), shading='solid' with mode='angles' gives a clearer picture than a dark "
        "render; use get_scene_info for exact positions and sizes."
    ),
}

SYSTEM = (
    "You are the eyes of a 3D modelling agent that works in Blender but cannot see images. "
    "You get a picture of the Blender scene and must describe it so precisely that the agent can judge "
    "and fix its work. Be objective and concrete. Describe: every visible object and its shape; "
    "proportions and relative sizes; positions and alignment (what touches what, gaps, overlaps, "
    "objects passing through each other, floating parts); surface smoothness (faceting, jagged or "
    "broken geometry, holes, flipped or dark faces); materials and colours; lighting problems. "
    "If the picture has several tiles, describe each tile separately in the given order. "
    "Then answer the agent's question directly. Finally list every problem you can see as a short "
    "bullet list ('Problems: none' if there are none). Do not invent things you cannot see; say when "
    "something is unclear."
)


def log(msg: str) -> None:
    try:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + msg + "\n")
    except OSError:
        pass


def describe_image(b64: str, mime: str, context: str, question: str) -> str:
    """The picture described by the local colibri model (synchronous, runs in its own thread)."""
    user_text = (
        (f"Caption from Blender: {context}\n" if context else "")
        + f"The agent's question: {question or 'Is everything in the picture correct? What looks wrong?'}"
    )
    body = {
        "model": MODEL,
        "messages": [
            {"role": "system", "content": SYSTEM},
            {"role": "user", "content": [
                {"type": "text", "text": user_text},
                {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}},
            ]},
        ],
        "max_tokens": 6000,
        "temperature": 0.2,
        "reasoning_effort": EFFORT,
    }
    for effort in (EFFORT, "off"):
        body["reasoning_effort"] = effort
        req = urllib.request.Request(API, data=json.dumps(body).encode("utf-8"),
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            data = json.loads(r.read().decode("utf-8"))
        text = (data["choices"][0]["message"].get("content") or "").strip()
        if text:
            return text
        log(f"empty description (effort={effort}), trying again without thinking")
    return "(The vision model returned no description.)"


async def main() -> None:
    env = dict(os.environ)
    params = StdioServerParameters(command=sys.executable, args=["-m", "blender_mcp"], env=env)

    async with AsyncExitStack() as stack:
        read, write = await stack.enter_async_context(stdio_client(params))
        child = await stack.enter_async_context(ClientSession(read, write))
        init = await child.initialize()
        caps = init.capabilities
        log(f"start: {init.serverInfo.name} {init.serverInfo.version}, vision model: {MODEL} @ {API} (effort {EFFORT})")

        server = Server(init.serverInfo.name or "blender", version=init.serverInfo.version,
                        instructions=init.instructions)

        async def list_tools(req: types.ListToolsRequest) -> types.ServerResult:
            res = await child.list_tools(params=req.params)
            tools = []
            for t in res.tools:
                if t.name == "look":
                    schema = dict(t.inputSchema)
                    props = dict(schema.get("properties") or {})
                    props["question"] = QUESTION_PARAM
                    schema["properties"] = props
                    t = t.model_copy(update={"inputSchema": schema})
                tools.append(t)
            return types.ServerResult(res.model_copy(update={"tools": tools}))

        async def call_tool(req: types.CallToolRequest) -> types.ServerResult:
            name = req.params.name
            args = dict(req.params.arguments or {})
            question = str(args.pop("question", "") or "") if name == "look" else ""
            res = await child.call_tool(name, args)
            images = [c for c in res.content if isinstance(c, types.ImageContent)]
            if not images:
                return types.ServerResult(res)
            caption = " ".join(c.text for c in res.content if isinstance(c, types.TextContent))
            content: list = []
            for i, img in enumerate(images, 1):
                t0 = time.time()
                try:
                    desc = await anyio.to_thread.run_sync(describe_image, img.data, img.mimeType, caption, question)
                    log(f"{name}: image {i}/{len(images)} described in {time.time() - t0:.1f} s ({len(desc)} characters)")
                except Exception as e:  # an error becomes text too, so the agent does not get stuck
                    desc = f"(The image could not be described: {e}. Is the colibri model running?)"
                    log(f"{name}: describing failed: {e!r}")
                label = f"image {i} of {len(images)}" if len(images) > 1 else "the image"
                content.append(types.TextContent(type="text", text=(
                    f"[What {label} shows, described by the local vision model, because this client "
                    f"cannot pass images to you]\n{desc}")))
            content += [c for c in res.content if not isinstance(c, types.ImageContent)]
            return types.ServerResult(res.model_copy(update={"content": content}))

        server.request_handlers[types.ListToolsRequest] = list_tools
        server.request_handlers[types.CallToolRequest] = call_tool

        if caps.prompts:
            async def list_prompts(req: types.ListPromptsRequest) -> types.ServerResult:
                return types.ServerResult(await child.list_prompts(params=req.params))

            async def get_prompt(req: types.GetPromptRequest) -> types.ServerResult:
                return types.ServerResult(await child.get_prompt(req.params.name, req.params.arguments))

            server.request_handlers[types.ListPromptsRequest] = list_prompts
            server.request_handlers[types.GetPromptRequest] = get_prompt

        if caps.resources:
            async def list_resources(req: types.ListResourcesRequest) -> types.ServerResult:
                return types.ServerResult(await child.list_resources(params=req.params))

            async def list_templates(req: types.ListResourceTemplatesRequest) -> types.ServerResult:
                return types.ServerResult(await child.list_resource_templates(params=req.params))

            async def read_resource(req: types.ReadResourceRequest) -> types.ServerResult:
                return types.ServerResult(await child.read_resource(req.params.uri))

            server.request_handlers[types.ListResourcesRequest] = list_resources
            server.request_handlers[types.ListResourceTemplatesRequest] = list_templates
            server.request_handlers[types.ReadResourceRequest] = read_resource

        async with stdio_server() as (sread, swrite):
            await server.run(sread, swrite, server.create_initialization_options())


if __name__ == "__main__":
    anyio.run(main)
