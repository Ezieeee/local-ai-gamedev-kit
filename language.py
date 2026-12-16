"""English or Hungarian for everything in this kit. The choice is in language.txt ("en" or "hu"); menu L changes it.

    from language import t
    print(t("Drawing..."))                       the same text, or its Hungarian pair from language_hu.json

AI-MENU.cmd and comfy.ps1 use it from the command line:
    py -3 language.py menu | comfy | switch | say "text"
Another language: copy language_hu.json, translate the right side, and write its two letters into language.txt."""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
CHOICE = os.path.join(HERE, "language.txt")


def current():
    try:
        with open(CHOICE, encoding="utf-8-sig") as f:
            return f.read().strip().lower()[:2] or "en"
    except OSError:
        return "en"


def texts(language):
    try:
        with open(os.path.join(HERE, f"language_{language}.json"), encoding="utf-8") as f:
            return json.load(f)
    except OSError:
        return {}


TEXTS = texts(current())


def t(text, **values):
    text = TEXTS.get(text, text)
    return text.format(**values) if values else text


MENU = """============================================
  LOCAL AI  (runs only on your PC)
============================================

  1  Qwen4-35B       USE THIS: Unreal/Kismet, Unity, Blender, VS Code agent, reads images too
  2  Qwen3-Coder     simple code chat only (not for Kismet, Unity, Blender or agent mode)
  3  Qwen-Image      image generation (textures, icons, concept art)
  4  3D and effects  ComfyUI: text or picture -> 3D model -> texture -> skeleton -> animation, and text -> VFX
  T  Texture set     seamless textures as PNG: color, normal, roughness, height, alpha... for Unreal, Unity, Blender
  D  Models for 4    download them: shape, texture, skeleton, motion, text to 3D, effects (choose which ones)

  5  Stop            stop everything (frees the VRAM)
  6  Status          what is running now
  7  Open chat       in the browser (colibri)
  8  Exit            (whatever is running keeps running in the background)
  L  Magyar          switch the language of this kit

  Only one fits on the graphics card at a time: switching stops the other.
"""


COMFY = [
    "In the browser: Workflows on the left, then the folder English or Magyar.",
    "  3D 0   picture -> 3D model -> texture -> skeleton -> motion",
    "  3D 5   the same from a text: \"a half-open cardboard box\"",
    "  3D 4   skeleton and motion for a model you already have",
    "  VFX 1  effect from a text: \"big campfire\", \"purple portal\" (Unreal Niagara, Unity)",
    "Finished files: ComfyUI\\ComfyUI\\output\\3d and output\\vfx",
]


def main(arguments):
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    what = arguments[0] if arguments else "menu"
    if what == "switch":
        other = "en" if current() == "hu" else "hu"
        with open(CHOICE, "w", encoding="utf-8") as f:
            f.write(other)
    elif what == "say":
        print(t(" ".join(arguments[1:])))
    elif what == "comfy":
        print("\n".join(map(t, COMFY)))
    else:
        print(t(MENU))
        print(t("Choose (1-8, T, D, L): "), end="", flush=True)


if __name__ == "__main__":
    main(sys.argv[1:])
