"""GameDev 3D for ComfyUI: choose the shape model, rig the result and make it move.
The models are not part of this folder: run download-3d-models.cmd."""
from comfy_api.latest import ComfyExtension

from . import nodes_move, nodes_paint, nodes_panel, nodes_shape


class GameDev3D(ComfyExtension):
    async def get_node_list(self):
        return nodes_panel.NODES + nodes_move.NODES + nodes_shape.NODES + nodes_paint.NODES


async def comfy_entrypoint():
    return GameDev3D()
