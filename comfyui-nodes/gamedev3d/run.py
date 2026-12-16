"""Starts a worker as its own process: a crash there cannot take ComfyUI down, and the graphics card is free again afterwards."""
import json
import os
import queue
import subprocess
import sys
import threading

import comfy.model_management as mm
import comfy.utils
import folder_paths

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(folder_paths.models_dir, "gamedev3d")
ENGINES = ["Unreal", "Unity", "Unreal + Unity"]                         # the switch on the boxes that write files for a game engine


def need(*parts, model):
    """Full path of a downloaded file, or a message that says how to get it."""
    p = os.path.join(DATA, *parts)
    if not os.path.exists(p):
        raise ValueError(f"{model} is not downloaded yet (missing: {p}).\nRun download-3d-models.cmd and choose it there, then press Run again. A restart is not needed.")
    return p


def temp(name):
    folder = folder_paths.get_temp_directory()
    os.makedirs(folder, exist_ok=True)
    i = 1
    while os.path.exists(p := os.path.join(folder, f"gamedev3d_{i:05}_{name}")):
        i += 1
    open(p, "wb").close()
    return p


def worker(script, *args, model, options=None, program=None):
    """Runs workers/<script> and shows its progress on the node."""
    mm.unload_all_models()
    mm.soft_empty_cache()
    command = [sys.executable, "-s", os.path.join(HERE, "workers", script)] if program is None else program
    command += [str(a) for a in args] + ([] if options is None else [json.dumps(options)])
    env = dict(os.environ, GAMEDEV3D_DATA=DATA, PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1")
    p = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace", env=env,
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    lines = queue.Queue()
    threading.Thread(target=lambda: [lines.put(x) for x in p.stdout] + [lines.put(None)], daemon=True).start()
    bar, log, last = comfy.utils.ProgressBar(1000), [], ""
    try:
        while True:
            mm.throw_exception_if_processing_interrupted()
            try:
                line = lines.get(timeout=.3)
            except queue.Empty:
                continue
            if line is None:
                break
            if line.startswith("@@"):
                done, text = line[2:].rstrip().split(" ", 1)
                bar.update_absolute(int(float(done) * 1000), 1000)
                if text != last:
                    print(f"[gamedev3d] {text}")
                last = text
            else:
                log = log[-60:] + [line.rstrip()]
        p.wait()
    finally:
        if p.poll() is None:
            p.kill()
    if p.returncode:
        for line in reversed(log):
            if line.startswith("MISSING: "):
                need(line[9:], model=model)
            if line.startswith("ERROR: "):
                raise ValueError(line[7:])
        raise RuntimeError(f"{model} stopped with an error:\n" + "\n".join(log[-15:]))
    return log
