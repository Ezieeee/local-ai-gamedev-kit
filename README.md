# Local AI Game Dev Kit

**From one sentence to a textured 3D asset in Unreal Engine, on your own PC.** No subscription, no API key, no cloud.

One menu starts everything: an AI agent that builds Blueprints in Unreal and models in Blender, an image
generator, an image-to-3D generator, and a texture maker that turns a description into a full PBR set.

![A portal: concept picture, 3D model and final render, all made on one PC](docs/images/portal-render.jpg)

| You want | You get | Menu |
|---|---|---|
| An AI that works **inside Unreal** (Blueprints, materials, widgets) | Kismet + Qwen4-35B | `1` |
| An AI that works **inside Blender** and looks at what it made | Continue + MCP for Blender + Qwen4-35B | `1` |
| A coding assistant in VS Code | Continue + Qwen4-35B | `1` |
| Pictures from text, up to 4K | Qwen-Image | `3` |
| A 3D model from a picture | TRELLIS.2 / Pixal3D in ComfyUI | `4` |
| A seamless PBR texture set from a description, a photo or a 3D model | the texture maker | `T` |

**Contents:** [How it fits together](#how-it-fits-together) · [What is in this repository](#what-is-in-this-repository) ·
[What this kit adds](#what-this-kit-adds) · [Requirements](#requirements) · [Installation](#installation) ·
[**Practice project: from a sentence to a playable scene**](#practice-project-from-a-sentence-to-a-playable-scene) ·
[Using each part](#using-each-part) · [Measured times](#measured-times) · [Licences](#licences-read-this-before-you-sell-a-game) ·
[Privacy](#privacy-and-paid-services) · [Troubleshooting](#troubleshooting) · [Update and uninstall](#update-and-uninstall)

---

## How it fits together

```mermaid
flowchart LR
    menu([AI-MENU.cmd]) --> colibri
    menu --> comfy[ComfyUI :8188<br/>TRELLIS.2, Pixal3D]
    menu --> tex[texture-maker.py]
    colibri[colibri :8000<br/>Qwen4 / Qwen3-Coder / Qwen-Image]
    chat[Browser chat :8790] --> colibri
    kismet[Kismet<br/>in Unreal] --> colibri
    cont[Continue<br/>in VS Code] --> colibri
    cont --> proxy[vision_proxy.py] --> blender[Blender add-on :9876]
    proxy -- "describe this picture" --> colibri
    tex -- "draw this" --> colibri
    chat -- picture --> comfy
    comfy -- GLB file --> blender
    comfy -- GLB file --> unreal[Unreal Engine]
    tex -- PNG files --> blender
    tex -- "unreal-import.py" --> unreal
    kismet --- unreal
```

Three things worth knowing:

- **Everything talks to one local server**, colibri, at `http://127.0.0.1:8000`. Every model answers to the same name
  (`colibri`), so Kismet, Continue and Blender keep working when you switch models.
- **Kismet, Blender and ComfyUI do not talk to each other directly.** They meet through files: ComfyUI writes a GLB, the
  texture maker writes PNGs, and you bring those into Unreal or Blender.
- **One model fits on the graphics card at a time.** The menu stops the running one before it starts another.

| Port | What |
|---|---|
| 8000 | colibri: the AI models (OpenAI- and Anthropic-compatible API) |
| 8790 | colibri: the chat page |
| 8188 | ComfyUI |
| 9876 | the Blender add-on |

All of them listen on `127.0.0.1` only, so other computers cannot reach them.

---

## What is in this repository

Only the glue: scripts, settings and workflows. The programs and the models are downloaded from their own makers.

| File | What it does |
|---|---|
| `AI-MENU.cmd` | **The menu. Double-click this.** |
| `texture-maker.py`, `texture-maker.cmd` | PBR texture sets. Drop pictures or GLB files on the `.cmd` |
| `unreal-import.py` | Run inside Unreal: imports the texture sets with the right settings and builds the materials |
| `image-sizes.py` | Adds the size and quality picker to colibri's chat page |
| `comfy.ps1`, `wait-ready.py` | Start and stop ComfyUI; wait until a model has loaded (the menu uses them) |
| `blender-mcp/vision_proxy.py` | Gives the Blender agent "eyes" (see below) |
| `blender-mcp/setup-blender-addon.py`, `requirements.txt` | Install the Blender connection |
| `comfyui-workflows/*.json` | Three image-to-3D workflows with a settings panel |
| `comfyui-workflows/download-models.ps1` | Downloads the 3D models |
| `config/kismet-settings.json` | Points Kismet at the local server |
| `config/continue-config.yaml` | Points Continue at the local server and at Blender |
| `prompts/blender-book.txt` | An example of a long, well-structured Blender prompt |
| `LICENSE`, `NOTICE.md` | The licence of this kit, and of the parts that come from others |

---

## What this kit adds

Installing the tools gives you separate programs. These parts were made for this kit:

- **One menu** that starts, stops and swaps everything, so two models never fight for the graphics card.
- **A texture maker.** Type "old mossy cobblestone" and get a *seamless* set: base color, normal, ambient occlusion,
  roughness, metallic, 16-bit height, and opacity or emissive when needed.
  - Four sizes: **512, 1K, 2K, 4K**.
  - Types: surface, bare metal, worn (rusty or painted) metal, cut-out (leaf, decal, fence).
  - A preview on a lit ball and wall, with no 3D program open. Then make the relief stronger or weaker, swap bumps
    and dents, or draw another one.
  - Separate folders for Unreal (DirectX normal, packed ORM) and Blender (OpenGL normal, separate files).
  - It also takes the baked textures out of any GLB model.
- **One-step import into Unreal.** `unreal-import.py` turns sRGB off where it must be, sets the compression, and builds
  a wired material with a *Tiling* parameter.
- **A settings panel in the 3D workflows**, so you never hunt through nodes: texture on/off, texture size (1024–8192),
  triangle count, shape detail (1024 / 1536 / 2048), steps, variation, model precision.
- **Shape-only mode**: a clean UV-mapped model without textures, for when the material comes from Unreal or Blender.
- **A several-views workflow** (front + side + back), so the back of the object is not invented.
- **Eyes for the Blender agent.** Continue drops pictures that tools return. `vision_proxy.py` lets the local model
  describe the viewport in detail (what touches, what floats, what cuts through what) and passes the text on.
- **Image sizes up to 4K** in colibri's chat page, which could only draw 768×512.

![A texture set: the material in light, and its maps](docs/images/texture-preview.jpg)

Four sets in Blender, each made from one sentence (with real displacement):

![Oak planks, cast iron, mossy cobblestone and a fern leaf, rendered in Blender](docs/images/texture-render.jpg)

---

## Requirements

| | Minimum for this setup | Tested on |
|---|---|---|
| Graphics card | NVIDIA, 16 GB VRAM | RTX 5070 Ti 16 GB |
| Memory | 32 GB | 32 GB |
| Disk | ~135 GB free on an SSD, plus Unreal | NVMe SSD |
| System | Windows 10/11, recent NVIDIA driver | Windows 11 Pro, driver 621.47 |

With less VRAM, use the `-Int8` 3D models and smaller settings; this has not been tested below 16 GB.

You do not need every part. Skip the ones you do not use:

| Part | Needs |
|---|---|
| Anything | Git, Python 3.10+, colibri |
| Texture maker | `numpy`, `pillow`, the Qwen-Image model (32.5 GB) |
| Unreal agent | Unreal Engine 5.6–5.9, the Kismet plugin, the Qwen4 model (38.2 GB) |
| Blender agent | Blender, VS Code with Continue, the Qwen4 model |
| Image to 3D | ComfyUI (2 GB download), the 3D models (~37 GB, or ~21 GB with `-Int8`) |

---

## Installation

The commands are for PowerShell. **Use `C:\AI` as the folder**: the scripts work anywhere, but the Continue settings
contain that path.

### 1. Basic programs

```powershell
winget install Git.Git
```

```powershell
winget install Python.Python.3.13
```

```powershell
winget install 7zip.7zip
```

Open a new PowerShell window afterwards, so it finds them.

### 2. This kit and colibri

```powershell
git clone https://github.com/Ezieeee/local-ai-gamedev-kit C:\AI
```

```powershell
git clone https://github.com/JustVugg/colibri C:\AI\colibri
```

```powershell
py -3 -m pip install numpy pillow
```

### 3. Environment variables

They make every model answer to one name and switch telemetry off.

```powershell
@{COLI_MODEL_ID='colibri'; KISMET_CONFIG_DIR="$HOME\.kismet"; KISMET_TELEMETRY_DISABLE='1'; BLENDER_MCP_DISABLE_TELEMETRY='1'; BLENDERMCP_NO_UPDATE_CHECK='1'}.GetEnumerator() | ForEach-Object { [Environment]::SetEnvironmentVariable($_.Key, $_.Value, 'User') }
```

**Sign out of Windows and back in**, otherwise Unreal and VS Code do not see them.

### 4. The first model

Double-click `C:\AI\AI-MENU.cmd` and press **1**. The first time, it downloads colibri's engine and the model
(38.2 GB), so it takes a while. When you see `READY`, press **7** and say hello in the browser.

Options **2** (17.7 GB) and **3** (32.5 GB) download their models the same way, the first time you choose them.

### 5. Unreal Engine + Kismet

[Kismet](https://kismetai.io) is a free, open-source AI agent that lives inside the Unreal editor.

1. Close Unreal. Download Kismet from **[kismetai.io/download](https://kismetai.io/download)** or
   **[GitHub releases](https://github.com/kismetai-io/Kismet/releases)**. Take the file that matches your engine:
   `KismetAI-<version>-UE5.8-Win64-release.zip`.
2. Unzip it into the engine's `Marketplace` folder (create the folder if it is missing). Keep the name `KismetAI`:

   ```
   <your Unreal folder>\UE_5.8\Engine\Plugins\Marketplace\KismetAI\KismetAI.uplugin
   ```

   Installed here, it works in every project of that engine version.
3. Point it at the local model:

   ```powershell
   New-Item -ItemType Directory -Force "$HOME\.kismet" | Out-Null; Copy-Item C:\AI\config\kismet-settings.json "$HOME\.kismet\settings.json"
   ```

4. Start model **1** from the menu, open a project, then **Tools → Kismet**.

You do not need a Kismet account. The profile is called "LM Studio (local)", but it points to colibri: leave it as it is.

For the texture import, also check **Edit → Plugins → Python Editor Script Plugin** is on (restart Unreal if you turn it on).

### 6. Blender + Continue

What gets installed for Blender:

| What | Where | Why |
|---|---|---|
| Blender | Program Files | the program itself |
| `mcp-for-blender`, `mcp` (Python packages) | `C:\AI\blender-mcp\venv` | the bridge between an AI and Blender |
| The **MCP for Blender** add-on (`blender_mcp.py`) | Blender's own add-ons folder | runs the AI's commands inside Blender |
| `vision_proxy.py` | comes with this kit | lets the AI see the viewport |
| VS Code and the **Continue** extension | — | where you type to the agent |

Nothing else is needed: GLB import and Node Wrangler are built into Blender.

```powershell
winget install BlenderFoundation.Blender
```

```powershell
winget install Microsoft.VisualStudioCode
```

**Start Blender once and close it**, so it creates its user folder. Then:

```powershell
py -3 -m venv C:\AI\blender-mcp\venv
```

```powershell
C:\AI\blender-mcp\venv\Scripts\python.exe -m pip install -r C:\AI\blender-mcp\requirements.txt
```

```powershell
C:\AI\blender-mcp\venv\Scripts\python.exe C:\AI\blender-mcp\setup-blender-addon.py
```

```powershell
code --install-extension Continue.continue
```

```powershell
New-Item -ItemType Directory -Force "$HOME\.continue" | Out-Null; Copy-Item C:\AI\config\continue-config.yaml "$HOME\.continue\config.yaml"
```

> The last command replaces an existing Continue configuration. Keep a copy if you already have one.

In VS Code, open **Settings**, search for `continue telemetry` and turn it off. If Continue asks you to sign in, skip it.

**Check:** start Blender and press **N** in the 3D view. The *MCP for Blender* tab should say it is running.

### 7. ComfyUI (image to 3D)

1. Download `ComfyUI_windows_portable_nvidia.7z` (2 GB) from the
   [ComfyUI 0.48.0 release](https://github.com/Comfy-Org/ComfyUI/releases/tag/v0.48.0).
2. Unpack it with 7-Zip and rename the folder to `C:\AI\ComfyUI`. This file must exist:
   `C:\AI\ComfyUI\python_embeded\python.exe`
3. Copy the workflows:

   ```powershell
   New-Item -ItemType Directory -Force C:\AI\ComfyUI\ComfyUI\user\default\workflows | Out-Null; Copy-Item C:\AI\comfyui-workflows\*.json C:\AI\ComfyUI\ComfyUI\user\default\workflows
   ```

4. Download the models (~37 GB; it continues where it stopped if it is interrupted):

   ```powershell
   powershell -NoProfile -ExecutionPolicy Bypass -File C:\AI\comfyui-workflows\download-models.ps1
   ```

   Add `-Int8` at the end for the smaller versions (~21 GB, less VRAM). Then choose the `int8` file in point 7 of the
   settings panel.

No custom nodes are needed.

---

## Practice project: from a sentence to a playable scene

You make a treasure chest on a mossy stone floor, and a Blueprint that reacts when the player walks up to it. It uses
almost every part of the kit.

**Before you start:** steps 1–5 and 7 of the installation are done. Close other heavy programs.

### Step 1 · Draw the chest

1. Double-click `AI-MENU.cmd`, press **3**, Enter. Wait for `READY`, then press any key.
2. Press **7**, Enter. The chat opens in the browser.
3. Under the message box, set **Size** to `1536×1536` (in the `1:1` group) and **Quality** to `Fast`.
4. Paste this and send it:

   > a single old wooden treasure chest with black iron bands and a big lock, closed, three-quarter view from slightly
   > above, the whole object visible, centered, plain light grey background, soft even studio lighting, no floor shadow,
   > realistic game asset concept art

5. Click **Download** under the picture. Do it now: after a reload the page only keeps a small copy.

✅ *You should have* a sharp picture of **one** chest, fully visible, on a plain background. If not, send it again: every
try is different.

<img src="docs/images/practice-chest.jpg" width="320" alt="The chest drawn by the local model from the text above">

### Step 2 · Turn it into a 3D model

1. In the menu, press **4**, Enter. This stops the image model and opens ComfyUI in the browser.
2. On the left, click **Workflows** (or press `W`) and open **3D 1 - one image, TRELLIS.2**.
3. In the **Load Image** box, click *choose file to upload* and pick the chest. (The box has a red frame until you do.)
4. On the green **SETTINGS** panel next to it, set these for a quick first try:

   | Setting | Value |
   |---|---|
   | 1. TEXTURE? | `true` |
   | 2. TEXTURE SIZE | `2048` |
   | 3. TRIANGLES | `200000` |
   | 4. SHAPE DETAIL | `1536` |
   | 5. STEPS | `12` |

5. Click **Run** at the top. A green frame shows which box is working.

✅ *You should have* a model you can turn around in the **Preview 3D** box, and a file in
`C:\AI\ComfyUI\ComfyUI\output\3d\` called `trellis2_….glb`. Not good? Change **6. VARIATION** and run it again. When you
like the shape, set everything back to the maximum for the final version.

### Step 3 · Make the floor texture

1. In the menu, press **T**, Enter. If the image model is not running, it starts first (1–2 minutes).
2. Answer the questions:

   | Question | Answer |
   |---|---|
   | Describe the texture | `old mossy cobblestone` |
   | Type | `1` (surface) |
   | Does it glow? | `n` |
   | Size | `3` (2K) |
   | Drawing | `1` (fast) |
   | Name | `MossyCobblestone` |

3. The folder and the preview open by themselves. Look at the ball and the wall, then go back to the menu window:
   **+** or **-** changes the relief, **i** swaps bumps and dents, **n** draws another one, **Enter** finishes.

✅ *You should have* the folder `C:\AI\textures\MossyCobblestone\` with `Unreal`, `Blender` and `preview.jpg` in it.

### Step 4 · Bring both into Unreal

1. Open Unreal and create a project: **Games → Third Person**, **Blueprint**. Name it `LocalAITest`.
2. **The chest:** in the **Content Browser**, right-click → **New Folder** → `Chest`, and open it. Drag the `.glb` file into
   it from Windows Explorer. In the import window turn on **Build Nanite** (the *Static Meshes* part), then **Import**.
3. **The floor:** **Tools → Execute Python Script…** and choose `C:\AI\unreal-import.py`.
4. In the Content Browser, open **Textures → MossyCobblestone** and drag `M_MossyCobblestone` onto the floor of the level.
5. Stones too big or too small? Right-click `M_MossyCobblestone` → **Create Material Instance**, open it, tick **Tiling**, set
   it to `8`, save, and drag this instance onto the floor instead.

✅ *You should have* a chest in the Content Browser with its own material, and a stone floor whose joints look deep when you
move around.

### Step 5 · Let Kismet build the gameplay

1. In the menu, press **1**, Enter, and wait for `READY`. This stops the image model and starts the agent model.
2. In the Content Browser, right-click the chest **mesh** → **Copy Reference**.
3. **Tools → Kismet**. Paste this, with your reference in place of `<REFERENCE>`:

   > Create an Actor Blueprint called BP_TreasureChest in /Game/Chest. Add a StaticMeshComponent that uses this mesh:
   > <REFERENCE>. Add a SphereCollision with a radius of 250, and a warm yellow PointLight 100 units above the mesh with
   > intensity 0. When the player's character enters the sphere, set the light intensity to 5000 and print "You found the
   > treasure!" on the screen for 3 seconds. When the character leaves, set the intensity back to 0. Compile it and fix
   > any errors.

4. If it asks for permission to make a change, read it and accept. It shows every step it takes.

✅ *You should have* `BP_TreasureChest` in the `Chest` folder, with no red error when you open it.

### Step 6 · Play

1. Drag `BP_TreasureChest` from the Content Browser onto the floor. If it is the wrong size, select it and change **Scale** in
   the Details panel.
2. Press **Play** (Alt+P), click into the view, and walk to the chest with **W A S D**.

✅ The light goes on and the text appears. **You made a playable scene from a few sentences.**

### Step 7 · Ask for more

Try these in Kismet, one at a time:

- *"In BP_TreasureChest, make the chest slowly move up and down while the player is near it. Use a Timeline."*
- *"Add an Integer variable Gold to BP_TreasureChest, default 50, editable per instance, and show its value in the message."*
- *"Create a material instance of /Game/Textures/MossyCobblestone/M_MossyCobblestone called MI_Floor with Tiling 12."*

And this in Blender (model **1** running, Blender open, VS Code → Continue → **Agent** mode):

- *"Build a low-poly wooden barrel with two iron hoops in Blender. Then look at the viewport and fix what is wrong."*

### If something went wrong

| What you see | What to do |
|---|---|
| The 3D model is a flat plate | The picture had more than one object, or it was cut off. Draw it again |
| *Execute Python Script* is missing | Turn on **Python Editor Script Plugin** (Edit → Plugins) and restart Unreal |
| Kismet: "No server answering" | The menu has to be on model **1** and say `READY` |
| Unreal stutters | The model and Unreal share the graphics card. Press **5** in the menu while you only edit or play |
| Kismet did something else | Press Ctrl+Z, and ask for one smaller thing at a time |

---

## Using each part

### The menu

```
1  Qwen4-35B       USE THIS: Unreal/Kismet, Blender, VS Code agent, Unity, reads images too
2  Qwen3-Coder     simple code chat only (not for Kismet, Blender or agent mode)
3  Qwen-Image      image generation (textures, icons, concept art)
4  Image to 3D     TRELLIS.2 / Pixal3D in ComfyUI: 3D model from an image, textured or not
T  Texture set     seamless textures as PNG: color, normal, roughness, height, alpha... for Unreal, Blender

5  Stop            stop everything (frees the VRAM)
6  Status          what is running now
7  Open chat       in the browser (colibri)
8  Exit            (whatever is running keeps running in the background)
```

### Pictures (3, then 7)

| Quality | What it does | Time |
|---|---|---|
| **Fast** | draws at up to 1536×864 (or 1152×1152) and enlarges to the size you chose | ~10–35 s |
| **Detailed** | draws Full HD at its real size; 2K and 4K are enlarged from 2048×1152 (or 1536×1536) | ~2–3 min |

The model cannot draw more than 2048 pixels on a side, so **2K and 4K are larger, not more detailed**.

![The size and quality picker under the message box](docs/images/chat-image-sizes.jpg)

### Texture sets (T)

**Three ways in:**

- **Describe it:** menu **T**, then type what you want.
- **From a picture:** a photo of a wall, a drawing, a leaf with a transparent background. Drop it on `texture-maker.cmd`, or
  into the **T** window when it asks for a description.
- **From a 3D model:** the same with a `.glb` file. You get the maps that were baked from the real shape.

**What comes out** (`C:\AI\textures\<Name>\`):

| Map | `Unreal\` | `Blender\` | In the material |
|---|---|---|---|
| Base color | `T_<Name>_BC` | `<Name>_BaseColor` | Base Color |
| Normal | `T_<Name>_N` (DirectX) | `<Name>_Normal` (OpenGL) | Normal |
| Ambient occlusion | `T_<Name>_ORM`, red | `<Name>_AO` | Ambient Occlusion |
| Roughness | `T_<Name>_ORM`, green | `<Name>_Roughness` | Roughness |
| Metallic | `T_<Name>_ORM`, blue | `<Name>_Metallic` | Metallic |
| Height (16-bit) | `T_<Name>_H` | `<Name>_Displacement` | Displacement |
| Opacity (cut-outs) | `T_<Name>_A` | `<Name>_Alpha` | Opacity Mask / Alpha |
| Emissive (if it glows) | `T_<Name>_E` | `<Name>_Emission` | Emissive Color |

**Into Unreal:** Tools → Execute Python Script… → `C:\AI\unreal-import.py`. It imports every set that is not in the project
yet into `/Game/Textures/`. To bring in a changed set again, type this in the **Output Log** with *Cmd* switched to *Python*:
`C:/AI/unreal-import.py MossyCobblestone`

<details>
<summary>By hand, or in another engine</summary>

1. Drag the files from the `Unreal` folder into the Content Browser.
2. Open each texture. `_BC` and `_E`: sRGB **on**. `_ORM`, `_H`, `_A`: sRGB **off**. `_ORM`: Compression *Masks*.
   `_N`: Compression *Normalmap*; **do not** tick *Flip Green Channel*, it is already DirectX.
3. Connect them as in the table above. For a cut-out, set the material's Blend Mode to *Masked* and tick *Two Sided*.

Unity uses OpenGL normal maps: take the files from the `Blender` folder.
</details>

**Real relief in Unreal:** the height map is already connected. On a mesh with Nanite on, open the material, tick **Enable
Tessellation** (Nanite part of the Details panel) and set *Displacement → Magnitude* (4 is 4 cm).

**Into Blender:** turn on **Node Wrangler** (Edit → Preferences → Add-ons). In the Shader Editor, click the *Principled BSDF*,
press **Ctrl+Shift+T**, and select every file in the `Blender` folder. It connects them and sets *Non-Color* by itself. For real
relief, set *Material properties → Settings → Displacement* to *Displacement and Bump* and give the mesh enough subdivisions.

**What to expect.** The color is drawn by the AI. Normal, height, roughness and occlusion are *estimated* from its light and dark
parts, as most single-picture tools do. That works very well for stone, wood, soil, fabric and plaster. Where dark does not
mean deep (painted patterns, tread plates), use **i**, **-**, or a different description. For a hero surface seen from very close,
scanned textures are still better.

A 4K set is enlarged from at most 1536 pixels. For a sharper floor, use a 2K set with a higher *Tiling* value.

**From the command line:**

```powershell
py -3 C:\AI\texture-maker.py --describe "red clay roof tiles" --kind surface --size 4096 --detailed --strength 1.5 --name RoofTiles
```

`py -3 C:\AI\texture-maker.py --help` lists every option.

### A 3D model from a picture (4)

| Workflow | For | Licence of the models |
|---|---|---|
| **3D 1 - one image, TRELLIS.2** | One picture. **Start with this.** | free for commercial use |
| **3D 2 - several views** | Front + side (+ back, + other side). The back comes from your picture, not from a guess | free for commercial use, see [Licences](#licences-read-this-before-you-sell-a-game) |
| **3D 3 - one image, Pixal3D** | One picture, closer to its colors and proportions | **non-commercial only** |

The settings panel:

<img src="docs/images/settings-panel.jpg" width="360" alt="The green SETTINGS panel in ComfyUI">

| # | Setting | Default (maximum) | Good to know |
|---|---|---|---|
| 1 | TEXTURE? | `true` | `false` = shape only, with UVs |
| 2 | TEXTURE SIZE | 8192 | 2048 for games, 4096 for a hero object |
| 3 | TRIANGLES | 1,000,000 | fine with Nanite; 20,000–80,000 without it |
| 4 | SHAPE DETAIL | 2048 | 1024 or 1536 is faster |
| 5 | STEPS | 30 | 12 for a quick try, 24 is good |
| 6 | VARIATION | 42 | another number gives another result |
| 7 | MODEL | `bf16` | `int8` is faster and needs less VRAM |

**A good picture makes a good model:**

- One object only, all of it visible, on a plain background, at least about 1000 pixels.
- Several views: the same object at the same size, exactly from the front, side and back. **You need at least one side view**:
  front and back alone gave a broken model in the tests.
- Glow does not get into the model, only its color. Add it back with an emissive material.

At maximum settings almost all of the 16 GB VRAM and 32 GB RAM is used: close Unreal, Blender and games first.

![From a concept picture to a 3D model](docs/images/concept-to-3d.jpg)

**Shape only, material from Kismet:** run with *TEXTURE?* = `false`, drag the GLB into Unreal, and ask Kismet: *"Create a material
M_DarkMetal in /Game/Materials: dark purple metal, Metallic 1, Roughness 0.35, with a faint purple glow. Put it on the mesh
component of BP_Sword."* The automatic UVs have many small islands, so for a tiling texture ask for a *World Aligned* material.

### Unreal with Kismet (1)

**It can** create and edit Blueprints (events, variables, functions, nodes, components), compile them, and make UMG widgets, structs,
enums, materials, material instances and Animation Blueprints.

**It cannot** import files, make Niagara effects, or start the game. You do those.

- Try it on a test Blueprint first, and keep your project in version control.
- Use full asset paths: right-click an asset → *Copy Reference*.
- Ask for one thing at a time. A simple Blueprint took about 25 seconds in the test.

<details>
<summary>Optional, not tested with this kit: let the VS Code agent drive Unreal too</summary>

Kismet also has an MCP server (`http://127.0.0.1:8323/mcp`), so the agent in Continue can work in Unreal as it does in Blender.
It needs the token from `%USERPROFILE%\.kismet\mcp_token` (keep it secret, never commit it) and permission to edit, given in the
Unreal console. See [Kismet's MCP documentation](https://kismetai.io/docs/mcp-server).
</details>

### Blender with Continue (1)

1. Menu **1**, start Blender, open VS Code → **Continue**, and switch to **Agent** mode.
2. Say what you want, and say *where*: *"Build it in Blender, then look at it and fix what is wrong."*

- To stop confirming every step: Continue → gear → **Tools** → **Blender**. Set `execute_blender_code`, `get_scene_info`, `look` and
  `get_addon_status` to *Automatic*. Set every `generate_…` tool (paid cloud services) and `record_trajectory_feedback` (sends data)
  to *Excluded*.
- A look at the viewport takes about 50 seconds. It is working, not stuck.
- Do not ask it to "reset Blender to factory settings": that switches the add-on off. Ask it to delete every object instead.
- *Safe mode* is on: code that touches files, the network or other programs does not run.
- Split big tasks into stages. `prompts/blender-book.txt` shows how.

### VS Code (1)

Open Continue and ask, or select code and press Ctrl+I. There are two entries for the same model: *thorough* (the default) and
*maximum*, which thinks longer. Unity C# works the same way.

---

## Measured times

On the test machine (RTX 5070 Ti 16 GB, 32 GB RAM):

| Task | Time |
|---|---|
| Picture, 1024×1024 | 17–25 s |
| Picture, 4K, Fast | 31 s |
| Picture, Full HD, Detailed | 2 min 13 s |
| Texture set, 2K, from a description | 31 s |
| Texture set, 2K, from a picture | 7 s |
| 3D sword, maximum settings | 1 min 31 s |
| 3D axe from two views, maximum / trial settings | 12 min / 1.5 min |
| 3D portal, maximum settings (24 million triangles reduced to 1 million) | 15 min |
| Kismet: a simple Blueprint | ~25 s |
| Blender agent: a sphere and a light | 9 s |
| Blender agent: one look at the viewport | ~50 s |

---

## Licences: read this before you sell a game

Running on your own PC is free. **What you may do with the results depends on the model:**

| Part | Licence | Results in a commercial game? |
|---|---|---|
| **Qwen-Image-2.1-Turbo** (menu 3, and **T** from a description) | Qwen Research Licence | **No.** It allows research and evaluation only. This includes textures, and 3D models made from its pictures |
| TRELLIS.2 (3D 1) | MIT, with Meta's DINOv3 licence | Yes |
| Pixal3D several views (3D 2) | MIT | Yes by its licence, but Tencent's own download page excludes the EU |
| Pixal3D + MoGe-2 (3D 3) | MoGe-2: CC BY-NC-SA 4.0 | **No** |
| Qwen4-35B, Qwen3-Coder | Apache-2.0 | Yes |

**For a commercial game, start from a picture you may use:** your own photo or drawing, or a CC0 picture (for example from
[Poly Haven](https://polyhaven.com) or [ambientCG](https://ambientcg.com)). The texture maker and TRELLIS.2 then work without
Qwen-Image.

The programs: colibri, Kismet and Continue are Apache-2.0, ComfyUI is GPL-3.0, MCP for Blender is GPL-3.0-or-later. None of them
are included here. Licences change: check the model's own page. This is a summary, not legal advice.

**This kit itself** is under the [MIT License](LICENSE): use it and change it freely, keep the copyright line, and there is no
warranty. The workflows come from ComfyUI's templates, and the example pictures are not MIT: see [NOTICE.md](NOTICE.md).

**Use it at your own risk.** AI agents change real projects and files, and they make mistakes. Keep backups or version control.

This is an unofficial project. It is not connected to Epic Games, the Blender Foundation, or the makers of the other tools.

---

## Privacy and paid services

After the downloads, everything works without internet, and no key is stored anywhere.

- **Kismet** also lists paid providers (OpenAI, Anthropic, Google). Do not choose them. Without a key they cannot run.
- **Continue** only has the local model in its settings.
- **The Blender add-on** has paid generators (Hyper3D, Tripo, Meshy and others). They are off; leave them off. Poly Haven is free.
- **ComfyUI** starts with `--offline`, so its paid cloud nodes are not even loaded.
- **colibri's** chat page has a web search button. It is off unless you turn it on.

Never commit the files in `%USERPROFILE%\.kismet`: they contain your tokens.

---

## Troubleshooting

| Problem | Solution |
|---|---|
| The model does not start | Look at the log: `py -3 C:\AI\colibri\c\coli logs -n 50` |
| Kismet: "model `colibri` does not exist" | Sign out of Windows and back in (the `COLI_MODEL_ID` variable), then start the model again from the menu |
| Everything is slow | Menu **6** shows the VRAM. Close what uses it, or start Unreal first and the model second |
| No size picker in the chat page | Press F5. If colibri was updated and its page changed, the menu says so and leaves the page alone |
| Texture maker: "The image model is not running" | Start it with menu **3**, or use menu **T**, which starts it |
| Texture maker: `No module named numpy` | `py -3 -m pip install numpy pillow` |
| The relief of a texture looks inside out | Press **i** after the preview. In Unreal, check *Flip Green Channel* is off |
| A material in Unreal looks washed out or plastic | sRGB is on for `_ORM`. Use `unreal-import.py`, it sets this |
| Continue shows no Blender tools | Use **Agent** mode, with Blender running and the add-on started |
| Continue: "unsupported item of type image" | Press Ctrl+Shift+P → **Developer: Reload Window** |
| Continue: the picture "could not be described" | Model **1** is not running |
| Blender: "Could not connect" | In Blender: **N** → *MCP for Blender* → **Start MCP Server** |
| 3D: "out of memory" | Setting 7: `int8`, setting 4: `1536`. Close Unreal and Blender |
| 3D: a box with a red frame, a missing model | Run `download-models.ps1` again. *3D 1* needs the Pixal3D file too |
| 3D: the PC freezes or restarts | RAM is full at maximum settings. Close everything else, or use lower settings |
| ComfyUI does not start | Its own window, minimized on the taskbar, shows the error |

---

## Update and uninstall

**Update colibri:** `git -C C:\AI\colibri pull`, then start the model again from the menu. **Update this kit:** `git -C C:\AI pull`.
Kismet and ComfyUI: replace their folders with the new version. Keep `ComfyUI\ComfyUI\models`, `output` and `user`.

**Uninstall:**

| Part | Delete |
|---|---|
| Models | `%USERPROFILE%\colibri-models` |
| colibri | `C:\AI\colibri`, `%LOCALAPPDATA%\colibri` |
| ComfyUI and the 3D models | `C:\AI\ComfyUI` |
| Kismet | `…\UE_5.8\Engine\Plugins\Marketplace\KismetAI`, `%USERPROFILE%\.kismet` |
| Continue | uninstall it in VS Code, then `%USERPROFILE%\.continue` |
| Blender add-on | Blender → Preferences → Add-ons → *MCP for Blender* → Uninstall; `C:\AI\blender-mcp` |
| Variables | Windows → *Edit environment variables for your account*: the five from installation step 3 |

---

## Thanks to

[colibri](https://github.com/JustVugg/colibri) · [Kismet](https://github.com/kismetai-io/Kismet) ·
[ComfyUI](https://github.com/Comfy-Org/ComfyUI) · [Continue](https://github.com/continuedev/continue) · MCP for Blender ·
[Blender](https://www.blender.org) · the makers of Qwen, TRELLIS.2 and Pixal3D
