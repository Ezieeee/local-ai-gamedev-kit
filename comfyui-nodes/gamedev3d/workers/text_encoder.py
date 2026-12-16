"""LLM2Vec text encoder (Llama 3 8B, read in both directions) for Kimodo, in full 16 bit quality but with under 2 GB of video memory:
the layers come from the disk one after the other, every sentence goes through each, then the layer is dropped."""
import glob
import os

import torch
import torch.nn.functional as F
from safetensors import safe_open

DIM, HEADS, KV, LAYERS, THETA, EPS = 4096, 32, 8, 32, 500000., 1e-5
PARTS = {"q": "self_attn.q_proj", "k": "self_attn.k_proj", "v": "self_attn.v_proj", "o": "self_attn.o_proj",
         "gate": "mlp.gate_proj", "up": "mlp.up_proj", "down": "mlp.down_proj"}


class Files:
    """All tensors of a folder, read only when asked for."""

    def __init__(self, folder):
        self.at = {}
        for path in sorted(glob.glob(os.path.join(folder, "*.safetensors"))):
            f = safe_open(path, "pt")
            self.at.update({k: f for k in f.keys()})

    def get(self, name, device="cpu"):
        return self.at[name].get_tensor(name).to(device)


def rotate(x, cos, sin):
    a, b = x.chunk(2, -1)
    return x * cos + torch.cat([-b, a], -1) * sin


def norm(x, w):
    y = x.float()
    return (y * torch.rsqrt(y.pow(2).mean(-1, keepdim=True) + EPS)).to(x.dtype) * w


class TextEncoder:
    """Called like the encoder of Kimodo: list of texts -> (tensor [N, 1, 4096], lengths)."""

    def __init__(self, folder, device="cuda", progress=lambda x: None):
        self.folder, self.device, self.progress = folder, device, progress
        self.known = {}

    def to(self, *_):
        return self

    def eval(self):
        return self

    def __call__(self, texts):
        one = isinstance(texts, str)
        texts = [texts] if one else list(texts)
        self.known[""] = torch.zeros(DIM)                               # no text: free motion
        new = [t for t in dict.fromkeys(texts) if t not in self.known]
        if new:
            self.known.update(zip(new, self.encode(new)))
        out = torch.stack([self.known[t] for t in texts])[:, None].to(self.device)
        return (out[0], 1) if one else (out, [1] * len(texts))

    @torch.no_grad()
    def encode(self, texts):
        from tokenizers import Tokenizer
        tok = Tokenizer.from_file(os.path.join(self.folder, "tokenizer.json"))
        dev, dtype = self.device, torch.bfloat16
        base, loras = Files(self.folder), [Files(os.path.join(self.folder, x)) for x in ("mntp", "supervised")]
        table = base.get("model.embed_tokens.weight")
        xs, counts = [], []
        for t in texts:
            head = tok.encode("<|begin_of_text|><|start_header_id|>user<|end_header_id|>\n\n" + t.strip() + "<|eot_id|>", add_special_tokens=False).ids
            counts.append(len(tok.encode(t.strip() + "<|eot_id|>", add_special_tokens=False).ids))     # only these words go in the average
            xs.append(table[torch.tensor(head)].to(dev, dtype)[None])
        del table
        freq = 1 / THETA ** (torch.arange(0, DIM // HEADS, 2, device=dev).float() / (DIM // HEADS))
        for i in range(LAYERS):
            w = {}
            for k, part in PARTS.items():
                m = base.get(f"model.layers.{i}.{part}.weight", dev).float()
                for lora in loras:                                      # two small trained corrections, strength 32/16
                    a, b = (next(lora.get(n, dev).float() for n in lora.at if f"layers.{i}.{part}.lora_{x}." in n) for x in "AB")
                    m += 2. * (b @ a)
                w[k] = m.to(dtype)
            n1, n2 = (base.get(f"model.layers.{i}.{n}.weight", dev).to(dtype) for n in ("input_layernorm", "post_attention_layernorm"))
            for j, x in enumerate(xs):                                  # one by one: no padding, so the result never depends on the others
                T = x.shape[1]
                angle = torch.arange(T, device=dev).float()[:, None] * freq
                angle = torch.cat([angle, angle], -1)
                cos, sin = angle.cos().to(dtype), angle.sin().to(dtype)
                y = norm(x, n1)
                q, k, v = (F.linear(y, w[p]).view(1, T, -1, DIM // HEADS).transpose(1, 2) for p in "qkv")
                q, k = rotate(q, cos, sin), rotate(k, cos, sin)
                k, v = (z.repeat_interleave(HEADS // KV, 1) for z in (k, v))
                x = x + F.linear(F.scaled_dot_product_attention(q, k, v).transpose(1, 2).reshape(1, T, DIM), w["o"])
                y = norm(x, n2)
                xs[j] = x + F.linear(F.silu(F.linear(y, w["gate"])) * F.linear(y, w["up"]), w["down"])
            self.progress((i + 1) / LAYERS)
        last = base.get("model.norm.weight", dev).to(dtype)
        return [norm(x, last)[0, -n:].float().mean(0).cpu() for x, n in zip(xs, counts)]
