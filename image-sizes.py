"""Adds an image size picker (up to Full HD / 2K / 4K) to colibri's chat page (used by AI-MENU.cmd).

colibri's page never sends a size, so every picture comes out at the default 768x512. This patches
ui/index.html of the installed runtime: a size and a Fast/Detailed picker under the message box.
Safe to run again: it always starts from the untouched copy (index.html.orig). A new colibri version
comes with a fresh page, and the menu patches that one too. If the page has changed too much, it is
left as it is.

The engine draws at most 2048 a side, and above about 1.4 megapixels its last stage no longer fits in
16 GB of VRAM and takes ~100 s instead of ~3 s. So:
  Fast      draws at most 1536x864 (1152x1152), the browser enlarges it to the chosen size
  Detailed  draws up to 2048x1152 (1536x1536), enlarged only above that
"""
import json
import os
import sys

from language import t

FAST, DETAILED = 1536 * 864, 2048 * 1152  # pixels drawn at most
DEFAULT = "1920x1080"
SIZES = [
    ("16:9", [("1024x576", ""), ("1536x864", ""), ("1920x1080", "Full HD"), ("2560x1440", "2K"), ("3840x2160", "4K")]),
    ("9:16", [("576x1024", ""), ("864x1536", ""), ("1080x1920", "Full HD"), ("1440x2560", "2K"), ("2160x3840", "4K")]),
    ("1:1", [("512x512", ""), ("1024x1024", ""), ("1536x1536", ""), ("2048x2048", "2K")]),
    ("3:2", [("768x512", "colibri default"), ("512x768", "")]),
]


def options():
    html = ""
    for ratio, sizes in SIZES:
        html += f'<optgroup label="{ratio}">'
        for size, name in sizes:
            label = size.replace("x", "×") + (f" · {name}" if name else "")
            html += f'<option value="{size}"{" selected" if size == DEFAULT else ""}>{label}</option>'
        html += "</optgroup>"
    return html


PICKER = f'''<div class="imgopts" id="imgOpts" data-noi18n>
        <label>{t("Size")} <select id="imgSize">{options()}</select></label>
        <label>{t("Quality")} <select id="imgQuality"><option value="fast">{t("Fast")}</option><option value="detailed">{t("Detailed")}</option></select></label>
        <span id="imgNote"></span>
      </div>
      '''

SCRIPT = '''/* image-sizes.py: the size picker. The engine draws multiples of 32 up to a pixel limit; the
   browser crops (1920x1088 to 1080) or enlarges to the size asked for. */
function imgPlan(){const [w,h]=$('#imgSize').value.split('x').map(Number),lim=$('#imgQuality').value==='detailed'?%d:%d;
  const k=w*h>lim?Math.sqrt(lim/(w*h)):1,snap=v=>k<1?Math.round(v*k/32)*32:Math.ceil(v/32)*32;
  return {w,h,dw:snap(w),dh:snap(h),up:k<1}}
function imgNote(){const p=imgPlan(),[w,h]=[p.w,p.h],big=w*h>%d;$('#imgQuality').disabled=!big;
  $('#imgNote').textContent=(p.up?`drawn at ${p.dw}×${p.dh}, then enlarged · `:'')+(p.dw*p.dh>%d?'about 2-3 min':'about 10-35 s')}
async function imgFinish(src,p){
  const im=new Image();await new Promise((ok,no)=>{im.onload=ok;im.onerror=()=>no(new Error('the image could not be read'));im.src=src});
  if(im.naturalWidth===p.w&&im.naturalHeight===p.h)return src;
  const c=document.createElement('canvas');c.width=p.w;c.height=p.h;const x=c.getContext('2d');x.imageSmoothingQuality='high';
  const s=Math.max(p.w/im.naturalWidth,p.h/im.naturalHeight),W=im.naturalWidth*s,H=im.naturalHeight*s;
  x.drawImage(im,(p.w-W)/2,(p.h-H)/2,W,H);
  const blob=await new Promise(ok=>c.toBlob(ok,'image/png'));if(!blob)throw new Error('the image could not be enlarged');
  return URL.createObjectURL(blob)}
{const s=$('#imgSize'),q=$('#imgQuality');if(ST.imgSize)s.value=ST.imgSize;if(!s.value)s.value='%s';if(ST.imgQuality)q.value=ST.imgQuality;
  s.onchange=q.onchange=()=>{ST.imgSize=s.value;ST.imgQuality=q.value;saveST();imgNote()};imgNote()}
''' % (DETAILED, FAST, FAST, FAST, DEFAULT)
for text in ("drawn at ", ", then enlarged · ", "about 2-3 min", "about 10-35 s", "the image could not be read", "the image could not be enlarged"):
    SCRIPT = SCRIPT.replace(text, t(text))

# (text in colibri's page, what replaces it): each must be there exactly once
EDITS = [
    ('.app[data-mode="image"] .imgopts{display:flex}',
     '.app[data-mode="image"] .imgopts,.imgopts.on{display:flex}'),
    ('<div class="hint"><span id="hintText">',
     PICKER + '<div class="hint"><span id="hintText">'),
    ("function renderPlus(){",
     "function renderPlus(){$('#imgOpts').classList.toggle('on',drawsImages());"),
    ("const PNGS=new WeakMap();\n",
     "const PNGS=new WeakMap();\n" + SCRIPT),
    ("body={model,prompt:u.content,n:1,response_format:'b64_json'};",
     "plan=imgPlan(),body={model,prompt:u.content,n:1,response_format:'b64_json',size:plan.dw+'x'+plan.dh};"),
    ("const png='data:image/png;base64,'+b64,c=j.colibri||{};",
     "const png=await imgFinish('data:image/png;base64,'+b64,plan),c=j.colibri||{};"),
    # the conversation is kept in the browser's small storage: a large picture goes there reduced
    ("a.image=await toJpeg(png);",
     "a.image=await(Math.max(plan.w,plan.h)>1280?shrink:toJpeg)(png);"),
    ("a.imageInfo={width:c.width||null,height:c.height||null,",
     "a.imageInfo={width:plan.w,height:plan.h,from:plan.up?plan.dw+'×'+plan.dh:null,"),
    ("if(f.width&&f.height)bits.push(f.width+'×'+f.height);",
     "if(f.width&&f.height)bits.push(f.width+'×'+f.height);if(f.from)bits.push('" + t("enlarged from ") + "'+f.from);"),
]
MARK = "image-sizes.py"


def read(path):
    with open(path, encoding="utf-8", newline="") as f:
        return f.read()


def write(path, text):
    with open(path + ".tmp", "w", encoding="utf-8", newline="") as f:
        f.write(text)
    os.replace(path + ".tmp", path)


def main():
    home = os.path.join(os.environ["LOCALAPPDATA"], "colibri")
    try:
        launcher = json.loads(read(os.path.join(home, "setup.json")))["launcher"]
        page = os.path.join(os.path.dirname(launcher), "ui", "index.html")
        now = read(page)
        original = read(page + ".orig") if MARK in now else now
    except (OSError, ValueError, KeyError) as error:
        print(t("  Image sizes: not added ({error}).", error=error))
        return
    text = original
    for old, new in EDITS:
        old, new = (s.replace("\n", "\r\n") if "\r\n" in original else s for s in (old, new))
        if text.count(old) != 1:
            print(t("  Image sizes: not added, this colibri version has a different page (it works without it)."))
            return
        text = text.replace(old, new)
    if text != now:
        if original is now:
            write(page + ".orig", original)
        write(page, text)
    print(t("  Image sizes: Full HD / 2K / 4K picker is in the chat page."))


if __name__ == "__main__":
    sys.exit(main())
