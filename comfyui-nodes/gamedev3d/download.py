"""Downloads the 3D, skeleton, motion, picture and effect models into ComfyUI's model folder. Start it with download-3d-models.cmd, or:
    python download.py                      asks what you want
    python download.py shape person text    these, without asking
    python download.py --check              reads every finished file again and compares the checksums
Only the standard library is used. An interrupted download continues where it stopped; every big file is checked (SHA-256)."""
import argparse
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
import zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))            # ComfyUI's own Python does not look next to the script
from language import t

HERE = os.path.dirname(os.path.abspath(__file__))
AGENT = {"User-Agent": "local-ai-gamedev-kit"}

# key: (title, what it is for, licence)
GROUPS = {
    "trellis": ("TRELLIS.2", "picture -> 3D model with texture. Everything else builds on it, so take this first.", "MIT (Microsoft); DINOv3 License (Meta) for the part that looks at the picture"),
    "shape": ("TripoSG + Direct3D-V3", "the better shape for characters: clean body, then the fine detail. Includes the normal map and the face finder.",
              "MIT, Apache-2.0; DINOv3 License (Meta) for the part that looks at the picture"),
    "person": ("Make-It-Animatable", "skeleton with 52 bones and skin weights for people.", "Apache-2.0, MIT"),
    "creature": ("UniRig", "skeleton for animals, monsters and robots. Their idle, walk, trot and run need nothing more.", "MIT; a part of its code is GPL-3.0"),
    "text": ("Kimodo + Llama 3", "write down a motion and the character does it.",
             "NVIDIA Open Model License: https://www.nvidia.com/en-us/agreements/enterprise-software/nvidia-open-model-license/\n"
             "                 Meta Llama 3 Community License: https://www.llama.com/llama3/license/"),
    "words": ("Z-Image-Turbo + Qwen3", "text -> picture -> 3D model, and the designer of the effects. No picture needed.", "Apache-2.0"),
    "vfx": ("Wan 2.2 5B", "text -> effect (fire, smoke, magic...) for Unreal and Unity. Needs the one above too.", "Apache-2.0"),
}

# source code of the models: not part of this kit, fetched from its authors at exactly the version that was tested
CODE = {
    "shape": [("triposg", "VAST-AI-Research/TripoSG", "fc5c40990181e2a756c4e0b1c2f4d6b5202faf8c", ("LICENSE", "NOTICE", "triposg/"), ())],
    "person": [("make-it-animatable", "jasongzy/Make-It-Animatable", "edbe5b8ddda1cc4b45e54b8ccf383a264591de29", ("LICENSE", "README.md", "__init__.py", "engine.py", "model.py", "models_ae.py", "util/"), ())],
    "creature": [("unirig", "VAST-AI-Research/UniRig", "6793c6640ff01c8fb389f3993434124bb43d2933", ("LICENSE", "src/"), ())],
    "text": [("kimodo", "nv-tlabs/kimodo", "e1c219c99b4b94ba48be1fb6a1cbc64ecee4c954", ("LICENSE", "kimodo/"), ("kimodo/assets/demo/", "/meshes/"))],
}
PACKAGES = ["trimesh==5.2.5", "timm==1.0.32", "diffusers==0.43.0"]          # pure Python, in a folder of their own: ComfyUI's packages stay as they are


def find_models():
    """ComfyUI\\models: this file sits in the kit (next to ComfyUI) or already in ComfyUI\\custom_nodes."""
    p = HERE
    while True:
        for q in (os.path.join(p, "models"), os.path.join(p, "ComfyUI", "ComfyUI", "models"), os.path.join(p, "ComfyUI", "models")):
            if os.path.isdir(os.path.join(q, "diffusion_models")):
                return q
        if os.path.dirname(p) == p:
            return None
        p = os.path.dirname(p)


def files_of(group, small):
    for repo, revision, path, target, size, sha, kind in MANIFEST:
        if kind == group or kind == group + (":small" if small else ":full"):
            yield repo, revision, path, target, size, sha


def have(models, entry):
    p = os.path.join(models, entry[3])
    return os.path.isfile(p) and os.path.getsize(p) == entry[4]


def digest(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while block := f.read(1 << 22):
            h.update(block)
    return h.hexdigest()


def fetch(models, entry):
    repo, revision, path, target, size, sha = entry
    target = os.path.join(models, target)
    os.makedirs(os.path.dirname(target), exist_ok=True)
    part, url = target + ".part", f"https://huggingface.co/{repo}/resolve/{revision}/{path}"
    for attempt in range(8):
        done = os.path.getsize(part) if os.path.exists(part) else 0
        if done > size:
            os.remove(part)
            done = 0
        try:
            if done < size:
                r = urllib.request.urlopen(urllib.request.Request(url, headers=AGENT | ({"Range": f"bytes={done}-"} if done else {})), timeout=60)
                if done and r.status != 206:
                    done = 0
                begin, start, shown = done, time.time(), 0
                with r, open(part, "ab" if done else "wb") as f:
                    while block := r.read(1 << 20):
                        f.write(block)
                        done += len(block)
                        if time.time() - shown > .5:
                            shown = time.time()
                            speed = (done - begin) / max(shown - start, .1)
                            print(f"\r   {done / 1e9:6.2f} / {size / 1e9:.2f} GB   {speed / 1e6:5.0f} MB/s   {(size - done) / max(speed, 1) / 60:4.0f} {t('min left')} ", end="", flush=True)
            if done != size:
                raise OSError(f"{done} of {size} bytes")
            if sha and digest(part) != sha:
                os.remove(part)
                raise OSError("the checksum is wrong, starting this file again")
            os.replace(part, target)
            print("\r" + " " * 70 + "\r", end="")
            return
        except urllib.error.HTTPError as e:
            if e.code in (401, 403, 404):
                raise SystemExit(f"\nERROR: {url}\nanswered {e.code}. The file was moved or closed by its owner. Please open an issue in the kit's repository.")
            print(f"\n   {e}; {t('trying again')}")
        except OSError as e:                                            # no network, time-out, short file
            print(f"\n   {e}; {t('trying again')}")
        time.sleep(min(60, 3 * 2 ** attempt))
    raise SystemExit("ERROR: the download did not finish. Start it again later, it continues from here.")


def fetch_code(data, name, repo, commit, keep, skip):
    target, mark = os.path.join(data, "_code", name), os.path.join(data, "_code", name, "VERSION.txt")
    if os.path.isfile(mark) and open(mark).read().strip() == commit:
        return
    print(f"   {t('source code')}: github.com/{repo}")
    with urllib.request.urlopen(urllib.request.Request(f"https://codeload.github.com/{repo}/zip/{commit}", headers=AGENT), timeout=120) as r:
        z = zipfile.ZipFile(io.BytesIO(r.read()))
    new = target + ".new"
    shutil.rmtree(new, ignore_errors=True)
    for item in z.infolist():
        path = item.filename.split("/", 1)[-1]
        if item.is_dir() or not path.startswith(keep) or any(s in path for s in skip) or ".." in path.split("/"):
            continue
        p = os.path.join(new, *path.split("/"))
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with z.open(item) as a, open(p, "wb") as b:
            shutil.copyfileobj(a, b)
    with open(os.path.join(new, "VERSION.txt"), "w") as f:
        f.write(commit + "\n")
    shutil.rmtree(target, ignore_errors=True)
    os.replace(new, target)


def fetch_packages(data):
    target = os.path.join(data, "_packages")
    missing = [p for p in PACKAGES if not os.path.isdir(os.path.join(target, p.replace("==", "-") + ".dist-info"))]
    if missing:
        print("   " + t("Python packages") + ": " + ", ".join(missing))
        r = subprocess.run([sys.executable, "-m", "pip", "install", "--quiet", "--disable-pip-version-check", "--no-deps", "--upgrade", "--only-binary", ":all:", "--target", target, *missing])
        if r.returncode:
            raise SystemExit("ERROR: pip could not install the packages (see above).")


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("what", nargs="*", help=", ".join(GROUPS) + " or all")
    a.add_argument("--small", action="store_true", help="8 bit versions for graphics cards with less than 12 GB (TRELLIS.2, Direct3D-V3)")
    a.add_argument("--check", action="store_true", help="compare the checksums of everything that is there")
    a.add_argument("--models", help="ComfyUI's models folder, if it is not found by itself")
    a = a.parse_args()
    models = a.models or find_models()
    if not models or not os.path.isdir(models):
        raise SystemExit("ERROR: ComfyUI was not found. Unpack it next to this kit first (see README), or use --models.")
    if a.check:
        bad = 0
        for repo, _, path, target, size, sha, _ in MANIFEST:
            p = os.path.join(models, target)
            if os.path.isfile(p):
                ok = os.path.getsize(p) == size and (not sha or digest(p) == sha)
                bad += not ok
                print("OK   " if ok else "BAD  ", target)
        raise SystemExit(f"{bad} bad file(s): delete them and download again." if bad else 0)

    if a.what:
        chosen = list(GROUPS) if "all" in a.what else a.what
        if set(chosen) - set(GROUPS):
            raise SystemExit("Choose from: " + ", ".join(GROUPS) + ", all")
    else:
        print("\n" + t("Models for the 3D and VFX workflows. Folder: {folder}", folder=models) + "\n")
        for i, (key, (title, use, licence)) in enumerate(GROUPS.items(), 1):
            entries = list(files_of(key, a.small))
            left = sum(e[4] for e in entries if not have(models, e))
            print(f"  {i}  {title:22} {t('installed') if not left else f'{left / 1e9:.1f} GB':>10}   {t(use)}\n{'':17}{t('Licence')}: {licence}\n")
        print("  A  " + t("everything") + "\n\n" + t("For a first try: 1 2 3. Each licence is an agreement between you and the owner of the model; by downloading you accept it."))
        answer = input("\n" + t("Which ones? (numbers with spaces, A, or Enter to leave): ")).replace(",", " ").upper().split()
        if not answer:
            return
        keys = list(GROUPS)
        if "A" in answer:
            chosen = keys
        elif all(x.isdigit() and 1 <= int(x) <= len(keys) for x in answer):
            chosen = [keys[int(x) - 1] for x in answer]
        else:
            raise SystemExit(t("Only the numbers above or A."))

    data = os.path.join(models, "gamedev3d")
    todo = {e[3]: e for k in chosen for e in files_of(k, a.small) if not have(models, e)}
    need = sum(e[4] for e in todo.values())
    started = sum(os.path.getsize(p) for e in todo.values() if os.path.exists(p := os.path.join(models, e[3]) + ".part"))
    free = shutil.disk_usage(models).free
    if need - started > free - 5e9:
        raise SystemExit(t("ERROR: {need} GB are needed and only {free} GB are free on this drive.", need=round(need / 1e9), free=round(free / 1e9)))
    for key in chosen:
        print(f"\n{GROUPS[key][0]}")
        if key not in ("trellis", "words", "vfx"):
            fetch_packages(data)
        for c in CODE.get(key, ()):
            fetch_code(data, *c)
        for e in files_of(key, a.small):
            if have(models, e):
                continue
            print(f"   {os.path.basename(e[2])}  ({e[4] / 1e9:.2f} GB)")
            fetch(models, e)
        print("   " + t("ready"))
    print("\n" + t("READY. ComfyUI does not have to be restarted for the models."))


with open(os.path.join(HERE, "models.json"), encoding="utf-8") as f:
    MANIFEST = [(m["repo"], m["revision"], x["path"], x["to"], x["size"], x.get("sha256"), x.get("set", m["set"])) for m in json.load(f) for x in m["files"]]

if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\n" + t("Stopped. Start it again and it continues from here."))
