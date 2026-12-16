# Notices

The scripts, settings and texts of this kit are under the [MIT License](LICENSE). These parts are different:

## ComfyUI workflows

The files `3D 1`, `3D 2` and `3D 3` in `comfyui-workflows/English` and `comfyui-workflows/Magyar` are changed versions of workflow templates by Comfy Org
(https://github.com/Comfy-Org/workflow_templates), used under this licence:

```
MIT License

Copyright (c) 2023-present Comfy Org

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

## Parts of the all-in-one workflow that come from others

`comfyui-nodes/gamedev3d/trellis_encode.py` follows the voxel and encoder code of [TRELLIS.2](https://github.com/microsoft/TRELLIS.2)
(commit 75fbf01), rewritten for ComfyUI. `comfyui-nodes/gamedev3d/workers/normal_map.py` follows the model code of
[StableNormal](https://github.com/Stable-X/StableNormal), `workers/shims.py` and `workers/rig_human.py` work with the code of UniRig and
Make-It-Animatable. TRELLIS.2 is used under this licence:

```
MIT License

Copyright (c) Microsoft Corporation.

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

## Models that `download-3d-models.cmd` fetches

Nothing of them is in this repository. The script downloads them, and the source code they need, from their makers at your request.

| Model | Licence |
|---|---|
| [TRELLIS.2](https://github.com/microsoft/TRELLIS.2) (Microsoft) | MIT |
| [TripoSG](https://github.com/VAST-AI-Research/TripoSG) (VAST) | MIT |
| [Direct3D-V3](https://huggingface.co/Comfy-Org/Direct3D-v3) | MIT |
| DINOv3 (Meta), the "eyes" of TRELLIS.2 and Direct3D-V3 | [DINOv3 License](https://ai.meta.com/resources/models-and-libraries/dinov3-license/) |
| [StableNormal](https://huggingface.co/Stable-X/yoso-normal-v1-8-1) (Stable-X) | Apache-2.0 |
| [MediaPipe face models](https://huggingface.co/Comfy-Org/mediapipe) (Google) | Apache-2.0 |
| [Make-It-Animatable](https://github.com/jasongzy/Make-It-Animatable) | Apache-2.0 (model), MIT (code) |
| [UniRig](https://github.com/VAST-AI-Research/UniRig) (VAST) | MIT; `src/model/michelangelo` is GPL-3.0. It runs as a program of its own and is not part of this kit |
| [Kimodo](https://github.com/nv-tlabs/kimodo) (NVIDIA) | Apache-2.0 (code), [NVIDIA Open Model License](https://www.nvidia.com/en-us/agreements/enterprise-software/nvidia-open-model-license/) (model) |
| Meta Llama 3 8B Instruct | [Meta Llama 3 Community License](https://www.llama.com/llama3/license/), Copyright (c) Meta Platforms, Inc. All Rights Reserved. **Built with Meta Llama 3** |
| [LLM2Vec](https://github.com/McGill-NLP/llm2vec) adapters (McGill NLP) | MIT, on top of Llama 3 |
| [Z-Image-Turbo](https://huggingface.co/Tongyi-MAI/Z-Image-Turbo) (Alibaba Tongyi) | Apache-2.0 |
| [Qwen3 4B](https://huggingface.co/Qwen/Qwen3-4B) (Alibaba), its text encoder and the planner of the effects | Apache-2.0 |
| [Wan 2.2 TI2V 5B](https://huggingface.co/Wan-AI/Wan2.2-TI2V-5B) (Alibaba) | Apache-2.0 |

## Example pictures

`vfx-effects.gif` and `text-to-picture.jpg` in `docs/images/` were made with Apache-2.0 models (Z-Image-Turbo, Wan 2.2) and are free to use.

The other pictures in `docs/images/` are **not** under the MIT License. They were made with, or from pictures made with,
Qwen-Image-2.1-Turbo, under the Qwen Research License Agreement (Copyright (c) 2026 Hangzhou Tongyi Laboratory
Technology Co., Ltd.). They are here only to show and evaluate what the tools do. Do not use them commercially.

## Programs and models this kit works with

None of them are included. You download them from their makers and accept their licences yourself.

| Program | Licence |
|---|---|
| [colibri](https://github.com/JustVugg/colibri), Copyright 2026 Vincenzo Fornaro | Apache-2.0 |
| [Kismet](https://github.com/kismetai-io/Kismet) | Apache-2.0 |
| [Continue](https://github.com/continuedev/continue) | Apache-2.0 |
| [ComfyUI](https://github.com/Comfy-Org/ComfyUI) | GPL-3.0 |
| [MCP for Blender](https://pypi.org/project/mcp-for-blender/) | GPL-3.0-or-later |
| [MCP for Unity](https://github.com/CoplayDev/unity-mcp), Coplay | MIT |
| [QRemeshify](https://github.com/ksami/QRemeshify) by ksami ([Gumroad](https://ksami.gumroad.com/l/QRemeshify)), built on [QuadWild Bi-MDF](https://github.com/cgg-bern/quadwild-bimdf) and [QuadWild](https://github.com/nicopietroni/quadwild) | GPL-3.0-or-later |
| Unreal Engine, Unity, Blender, Visual Studio Code | their own licences |

`image-sizes.py` adds the size picker to the copy of colibri's chat page on your own PC. To find the right places, it quotes a few
short lines of that page (Apache-2.0). The original page is kept beside it as `index.html.orig`.

`comfyui-nodes/mesh_cleanup.py` runs the copy of QRemeshify that you installed yourself, in a process of its own. It contains no code of
QRemeshify or QuadWild.

The licences of the AI models are in the [README](README.md#licences-read-this-before-you-sell-a-game).

## Names

Unreal Engine, Unity, MCP for Unity, Blender, Kismet, ComfyUI, Continue, colibri, QRemeshify, QuadWild, Qwen, Z-Image, Wan, TRELLIS.2, Pixal3D, NVIDIA and other names belong to their
owners. This is an unofficial project. It is not made, sponsored or endorsed by any of them.
