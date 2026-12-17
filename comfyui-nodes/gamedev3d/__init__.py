"""GameDev 3D for ComfyUI: text or picture -> model, skeleton, motion; text -> effect, material, wall for Unreal and Unity.
The models are not part of this folder: run download-3d-models.cmd."""
from comfy_api.latest import ComfyExtension

from . import language, nodes_move, nodes_paint, nodes_panel, nodes_shape, nodes_size, nodes_vfx, nodes_walls, nodes_words


class GameDev3D(ComfyExtension):
    async def get_node_list(self):
        nodes = nodes_panel.NODES + nodes_move.NODES + nodes_shape.NODES + nodes_paint.NODES + nodes_words.NODES + nodes_vfx.NODES + nodes_walls.NODES + nodes_size.NODES
        return [language.translated(n) for n in nodes] if language.TEXTS else nodes


async def comfy_entrypoint():
    return GameDev3D()
