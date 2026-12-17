"""Text -> picture for the 3D boxes (Z-Image-Turbo). Its text encoder is a small language model (Qwen3-4B), so it also understands Hungarian and fills in the details."""
import json
import re

import comfy.model_management as mm
from comfy_api.latest import IO

from .nodes_panel import call, file
from .nodes_shape import CATEGORY

NAME = "Z-Image-Turbo"
KINDS = {
    "object": ("one single object", "The whole object is in the picture with empty space around it, seen from the front, slightly from above and slightly from one side, so that its depth can be seen."),
    "person (T pose)": ("one single full-body character", "The whole body from head to feet is in the picture, standing upright, seen exactly from the front, in a T pose: both arms stretched straight out to the sides, "
                        "fingers apart, empty hands, legs slightly apart. Nothing hangs between the arms and the body."),
    "creature": ("one single full-body creature", "The whole creature is in the picture, standing on all its legs in a neutral pose, seen from the front and slightly from one side, the legs apart so that each one can be seen."),
    "exactly as written": ("", ""),
}
HOLLOW = r"(?i)\b(open\w*|ajar|hollow|empty|fill\w*|full of|inside|bowl|cup|mug|basket|bucket|pot|bathtub|crate)\b"
INTO = ("The whole object is in the picture with empty space around it, seen from the front and from high above, at 45 degrees, so that one looks straight down into its opening and sees the inner walls "
        "and the bottom. Lids, flaps and doors are folded outwards, away from the opening; nothing covers the opening.")
STUDIO = "Even, soft studio light without hard shadows, plain light grey background, nothing else in the picture. Sharp, highly detailed, realistic materials, 3D game asset reference."
WRITER = """You write prompts for an image generator. The picture will be turned into a 3D model for a game.
The user names a thing, in any language. Answer in English with one paragraph of 50 to 90 words that describes how this thing looks: shape, parts, proportions, state, materials, colours, wear.
Keep every detail of the user exactly (for example: half open, broken, three legs). State a pose or a state so that it can be drawn: say what is open and how far. Flaps, lids and doors of an open thing point outwards and never cover the opening.
Do not invent contents: what the user does not name is empty.
Only the thing itself: no background, no scene, no camera, no light, no people unless the user asks for one, no text on it unless the user asks for it.
Answer with the paragraph only."""


ENGLISH = """Translate into English. Keep every detail, add nothing. Answer with the translation only.
Examples:
hatalmas tűz -> huge fire
hatalmas robbanás -> huge explosion
örvénylő fény -> swirling light
baszó nagy láng -> enormous flame
szétrepülő szilánkok -> shards flying apart
rozsdás, törött kard -> rusty broken sword
véres kézlenyomat a falon -> bloody hand print on the wall
beázás nyoma -> water stain from a leak
hámló festék -> peeling paint
boltíves, kétszárnyú, kazettás tölgyfa ajtó -> arched double door of panelled oak
ein alter Holztisch -> an old wooden table"""


def language_model():
    """Qwen3-4B, in the form Z-Image-Turbo wants it."""
    return call("CLIPLoader", clip_name=file("text_encoders", "qwen_3_4b.safetensors", "qwen_3_4b_fp8_mixed.safetensors", model=NAME), type="lumina2", device="default")[0]


def write(clip, system, text, seed, length=400, temperature=.6):
    """One answer of the language model."""
    tokens = clip.tokenize(text, system_prompt=system, thinking=False)
    ids = clip.generate(tokens, do_sample=True, max_length=length, temperature=temperature, top_k=20, top_p=.9, min_p=0., repetition_penalty=1.02, seed=seed % 2 ** 31)
    return re.sub(r"(?s)^.*</think>", "", clip.decode(ids)).strip()


def english(clip, text, seed):
    """The small model understands a thing better when it has said it in English first."""
    words = write(clip, ENGLISH, text, seed, temperature=.1)
    return words if words and max(words) < "\u3000" else text          # now and then it answers in Chinese


def draw(clip, prompt, width, height, seed, steps=9):
    """Z-Image-Turbo with the settings of its makers."""
    positive = call("CLIPTextEncode", clip=clip, text=prompt)[0]
    negative = call("ConditioningZeroOut", conditioning=positive)[0]
    model = call("UNETLoader", unet_name=file("diffusion_models", "z_image_turbo_bf16.safetensors", "z_image_turbo_int8_convrot.safetensors", model=NAME), weight_dtype="default")[0]
    model = call("ModelSamplingAuraFlow", model=model, shift=3.)[0]
    latent = call("EmptySD3LatentImage", width=width, height=height, batch_size=1)[0]
    latent = call("KSampler", model=model, seed=seed, steps=steps, cfg=1., sampler_name="res_multistep", scheduler="simple", positive=positive, negative=negative, latent_image=latent, denoise=1.)[0]
    image = call("VAEDecode", vae=call("VAELoader", vae_name=file("vae", "ae.safetensors", model=NAME))[0], samples=latent)[0]
    mm.soft_empty_cache()
    return image


def show(cls, text):
    if cls.hidden.unique_id:
        from server import PromptServer
        PromptServer.instance.send_progress_text(text, cls.hidden.unique_id)


class Words(IO.ComfyNode):
    @classmethod
    def define_schema(cls):
        return IO.Schema(
            node_id="GameDev3DWords", display_name="0. Picture from Text", category=CATEGORY,
            description="Write what you want, in English or in your own language, and Z-Image-Turbo draws the picture that the 3D boxes need: one thing, whole, on a plain background.",
            inputs=[
                IO.String.Input("text", multiline=True, default="a half-open cardboard box", tooltip="For example: a half-open cardboard box. State, material, colour and style help."),
                IO.Combo.Input("kind", options=list(KINDS), default="object", tooltip="person: T pose, ready for a skeleton.\nexactly as written: your text goes to the image model unchanged (English is best)."),
                IO.Boolean.Input("add_details", default=True, tooltip="On: a small language model first writes a detailed description from your words. Off: only your words."),
                IO.Combo.Input("size", options=["1024", "1536", "2048"], default="1536", tooltip="1536 is good for everything. 2048 gives a better face, but it is slower."),
                IO.Int.Input("seed", default=1, min=0, max=0xffffffffffffffff, control_after_generate=True, tooltip="Another number = another picture of the same text."),
            ],
            outputs=[IO.Image.Output(display_name="image"), IO.String.Output(display_name="description")],
            hidden=[IO.Hidden.unique_id],
        )

    @classmethod
    def execute(cls, text, kind, add_details, size, seed):
        text = text.strip()
        if not text:
            raise ValueError("Write what you want, for example: a half-open cardboard box")
        clip = language_model()
        what, view = KINDS[kind]
        words = text
        if what:
            if add_details:
                plain = english(clip, text, seed)
                words = write(clip, WRITER, f"{what}: {plain}", seed)
                if kind == "object" and re.search(HOLLOW, plain):       # the 3D model only gets an inside when the picture shows it
                    view = INTO
            prompt = f"A picture of {what}. {words} {view} {STUDIO}"
        else:
            prompt = text
        show(cls, words)
        print("[gamedev3d] picture: " + json.dumps(words, ensure_ascii=False))
        return IO.NodeOutput(draw(clip, prompt, int(size), int(size), seed), words)


NODES = [Words]
