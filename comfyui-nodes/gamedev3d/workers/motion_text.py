"""Text -> motion with NVIDIA Kimodo (SOMA skeleton). in.npz is not used. Options: prompts (one text, or several that follow each other),
seconds, seed, steps, guidance. Or clips: a list of {file, prompts, seconds}, every one a motion of its own; then out.npz is not used either."""
import sys
import types
import os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import numpy as np                                                      # noqa: E402
import torch                                                            # noqa: E402

import common                                                           # noqa: E402
from text_encoder import TextEncoder                                    # noqa: E402

_, dst, opt = common.start()
root = common.code("kimodo")
# Kimodo's own start file also loads its web demo and a settings library; only the model itself is needed here
for name, folder in (("kimodo", "kimodo"), ("kimodo.model", "kimodo/model")):
    m = types.ModuleType(name)
    m.__path__ = [os.path.join(root, *folder.split("/"))]
    sys.modules[name] = m
oc = types.ModuleType("omegaconf")
oc.ListConfig = type("ListConfig", (list,), {})
sys.modules.setdefault("omegaconf", oc)
loading = types.ModuleType("kimodo.model.loading")
loading.load_checkpoint_state_dict = lambda p: __import__("safetensors.torch").torch.load_file(str(p))
sys.modules["kimodo.model.loading"] = loading

from kimodo.model.kimodo_model import Kimodo                            # noqa: E402
from kimodo.model.twostage_denoiser import TwostageDenoiser             # noqa: E402
from kimodo.motion_rep import KimodoMotionRep                           # noqa: E402
from kimodo.skeleton import SOMASkeleton30                              # noqa: E402
from kimodo.assets import SKELETONS_ROOT                                # noqa: E402

folder = common.weights("kimodo", "Kimodo-SOMA-RP-v1.2")
clips = opt.get("clips") or [{"file": dst, "prompts": opt["prompts"], "seconds": opt.get("seconds", 5.)}]
for c in clips:
    c["prompts"] = c["prompts"] if isinstance(c["prompts"], list) else [c["prompts"]]
    c["seconds"] = c["seconds"] if isinstance(c["seconds"], list) else [c["seconds"]] * len(c["prompts"])
common.progress(.02, "reading the text")
encoder = TextEncoder(common.weights("kimodo", "text-encoder"), progress=lambda x: common.progress(.02 + .55 * x, "reading the text"))
encoder([p for c in clips for p in c["prompts"]])                        # all sentences in one go: the big text model is read only once
skeleton = SOMASkeleton30(SKELETONS_ROOT / "somaskel30")
rep = KimodoMotionRep(fps=30, stats_path=os.path.join(folder, "stats", "motion"), skeleton=skeleton)
net = TwostageDenoiser(motion_rep=rep, motion_mask_mode="concat", llm_shape=[1, 4096], use_text_mask=False, latent_dim=1024, ff_size=2048,
                       num_layers=16, num_heads=8, activation="gelu", dropout=0., pe_dropout=0., norm_first=False, input_first_heading_angle=True,
                       num_text_tokens_override=50, ckpt_path=os.path.join(folder, "model.safetensors"))
model = Kimodo(net, encoder, num_base_steps=1000, device="cuda", cfg_type="separated").eval()


full = model.output_skeleton
for n, clip in enumerate(clips):
    def bar(x):
        x = list(x)
        for i, v in enumerate(x):
            common.progress(.6 + .38 * (n + i / len(x)) / len(clips), "making the motion" + (f" {n + 1}/{len(clips)}" if len(clips) > 1 else ""))
            yield v

    torch.manual_seed(opt.get("seed", 1))
    out = model(clip["prompts"], [max(20, round(s * 30)) for s in clip["seconds"]], num_denoising_steps=opt.get("steps", 100), multi_prompt=True, num_samples=1,
                cfg_weight=[opt.get("guidance", 2.), 2.], post_processing=False, return_numpy=True, progress_bar=bar)
    out = {k: v[0] for k, v in out.items()}
    c = out["foot_contacts"]                                            # left heel, left toe, toe end, right heel, right toe, toe end
    np.savez(clip["file"], names=np.array([n for n, _ in full.bone_order_names_with_parents]), rest=full.neutral_joints.cpu().numpy(), fps=30,
             rotations=out["global_rot_mats"], positions=out["posed_joints"],
             contacts=np.stack([c[..., :3].max(-1), c[..., 3:].max(-1)], -1).astype(np.float32))
common.progress(1., "done")
