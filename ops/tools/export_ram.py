"""Export RAM++ (swin_large_14m) to OpenVINO IR for aikey.vision_server.

Contract required by vision_server.Models (tags_dir):
  * files:  ram_plus.xml, ram_plus.bin, tags.json
  * input:  [1, 3, 384, 384] float32, RGB, 0..1, ImageNet mean/std (done by the server)
  * output: [1, 4585] per-tag *probabilities* (the official generate_tag logits + sigmoid)

The graph mirrors RAM_plus.generate_tag exactly: swin encoder -> image_proj ->
CLS/label-embed reweighting over 51 descriptions per class -> wordvec_proj ->
BERT tagging head (cross-attends the image) -> fc -> sigmoid.
"""
import json
import sys
from pathlib import Path

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F

ROOT = Path(__file__).resolve().parent
REPO = ROOT / "ramrepo/repo"
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(ROOT))

import tf_compat  # noqa: E402
tf_compat.install()

from ram.models import ram_plus  # noqa: E402
import sys as _sys  # noqa: E402
rp = _sys.modules["ram.models.ram_plus"]  # the parent package rebinds the name to the factory


class _HeadOnlyTokenizer:
    """RAM++ only needs the tagging head's vocab width (30522 BERT + [DEC]/[ENC]).

    We never run its captioning path, and transformers 5 removed the 4.x
    tokenizer properties init_tokenizer relies on. Feed the exact width instead.
    """

    enc_token_id = 101

    def __len__(self):
        return 30524


rp.init_tokenizer = lambda *args, **kwargs: _HeadOnlyTokenizer()

PRETRAINED = ROOT / "ramrepo/pretrained/ram_plus_swin_large_14m.pth"
TAG_EMBED = ROOT / "ramrepo/pretrained/ram_plus_tag_embedding_class_4585_des_51.pth"
DATA = REPO / "ram/data"
OUT = ROOT / "ramout"


class Tagger(nn.Module):
    """RAM_plus.generate_tag, truncated to sigmoid probabilities."""

    def __init__(self, model):
        super().__init__()
        self.m = model

    def forward(self, image):
        m = self.m
        image_embeds = m.image_proj(m.visual_encoder(image))
        image_atts = torch.ones(image_embeds.size()[:-1], dtype=torch.long)
        image_cls = image_embeds[:, 0, :]
        bs = image_embeds.shape[0]
        des_per_class = int(m.label_embed.shape[0] / m.num_class)

        image_cls = image_cls / image_cls.norm(dim=-1, keepdim=True)
        reweight_scale = m.reweight_scale.exp()
        logits_per_image = reweight_scale * image_cls @ m.label_embed.t()
        logits_per_image = logits_per_image.view(bs, -1, des_per_class)

        weight_normalized = F.softmax(logits_per_image, dim=2)
        reshaped = m.label_embed.view(-1, des_per_class, m.label_embed.shape[-1])
        label_embed_reweight = (weight_normalized.unsqueeze(-1) * reshaped.unsqueeze(0)).sum(dim=2)
        label_embed = F.relu(m.wordvec_proj(label_embed_reweight))

        tagging_embed = m.tagging_head(
            encoder_embeds=label_embed,
            encoder_hidden_states=image_embeds,
            encoder_attention_mask=image_atts,
            return_dict=False,
            mode="tagging",
        )
        logits = m.fc(tagging_embed[0]).squeeze(-1)
        return torch.sigmoid(logits)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    # The constructor loads the frozen tag embedding; the checkpoint overwrites it.
    assert TAG_EMBED.exists() and PRETRAINED.exists(), "weights missing"
    model = ram_plus(pretrained=str(PRETRAINED), image_size=384, vit="swin_l")
    model.eval()
    print("num_class", model.num_class, "label_embed", tuple(model.label_embed.shape))

    wrapper = Tagger(model).eval()
    dummy = torch.zeros(1, 3, 384, 384)
    with torch.no_grad():
        ref = wrapper(dummy).numpy().reshape(-1)
    print("torch out", ref.shape, "prob range", float(ref.min()), float(ref.max()))

    with torch.no_grad():
        traced = torch.jit.trace(wrapper, dummy, strict=False, check_trace=False)
        traced_out = traced(dummy).numpy().reshape(-1)
    print("traced drift (max abs):", float(np.max(np.abs(traced_out - ref))))

    import openvino as ov
    ov_model = ov.convert_model(traced, example_input=dummy)
    ov_model.reshape({ov_model.inputs[0].any_name: [1, 3, 384, 384]})
    ov.save_model(ov_model, str(OUT / "ram_plus.xml"), compress_to_fp16=True)

    core = ov.Core()
    compiled = core.compile_model(str(OUT / "ram_plus.xml"), "CPU")
    ov_out = np.asarray(compiled(dummy.numpy())[0]).reshape(-1)
    print("ov out", ov_out.shape, "max abs drift vs torch:", float(np.max(np.abs(ov_out - ref))))

    # ---- tags.json ----
    names = [line.strip() for line in (DATA / "ram_tag_list.txt").read_text(encoding="utf-8").splitlines() if line.strip()]
    thresholds = [float(line.strip()) for line in (DATA / "ram_tag_list_threshold.txt").read_text().splitlines() if line.strip()]
    assert len(names) == len(thresholds) == model.num_class, (len(names), len(thresholds), model.num_class)
    (OUT / "tags.json").write_text(json.dumps({"tags": names, "thresholds": thresholds}, ensure_ascii=False))
    print("tags.json", len(names), "tags; threshold range", min(thresholds), max(thresholds))

    # ---- what would fire on a real frame, both paths ----
    from PIL import Image
    from ram.transform import get_transform
    demo = sorted((REPO / "images/demo").glob("*.jpg"))[0]
    picture = Image.open(demo).convert("RGB")
    tensor = get_transform(image_size=384)(picture).unsqueeze(0)
    with torch.no_grad():
        p_torch = wrapper(tensor).numpy().reshape(-1)
    import numpy as _np
    pixels = _np.asarray(picture.resize((384, 384), Image.Resampling.BILINEAR), dtype=_np.float32) / 255.0
    pixels = (pixels - _np.array([0.485, 0.456, 0.406], _np.float32)) / _np.array([0.229, 0.224, 0.225], _np.float32)
    p_ov = _np.asarray(compiled(pixels.transpose(2, 0, 1)[None])[0]).reshape(-1)

    def fired(p):
        return [n for n, t, v in zip(names, thresholds, p) if v > t]

    a, b = set(fired(p_torch)), set(fired(p_ov))
    print("demo:", demo.name)
    print("  server-path tags:", sorted(b)[:12])
    print("  torch tags     :", sorted(a)[:12])
    print("  symmetric diff :", sorted(a ^ b))
    print("  files:", sorted(p.name for p in OUT.iterdir()))
    if abs(float(np.max(np.abs(ov_out - ref))) > 0.02):
        raise SystemExit("FAIL: IR drifted from torch")
    if a ^ b:
        raise SystemExit("FAIL: tag sets differ between torch and IR")


if __name__ == "__main__":
    main()
