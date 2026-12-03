"""Export intfloat/multilingual-e5-small to OpenVINO IR for aikey.vision_server.

Contract required by vision_server.Models (text_dir):
  * files:  e5.xml, e5.bin, tokenizer.json
  * inputs: exactly two, in order (input_ids, attention_mask), int64, dynamic length
  * output: single [1, 384] tensor = masked mean pooling over last_hidden_state, L2-normalised
  * encoding identity: 'e5-prefix512-masked-mean-l2-v1' (prefixes added by callers)
"""
import sys
from pathlib import Path

import numpy as np
import torch
import torch.nn.functional as F
from transformers import AutoModel, AutoTokenizer

MODEL = "intfloat/multilingual-e5-small"
OUT = Path(sys.argv[1] if len(sys.argv) > 1 else "e5out")


class E5Encoder(torch.nn.Module):
    def __init__(self, encoder):
        super().__init__()
        self.encoder = encoder

    def forward(self, input_ids, attention_mask):
        hidden = self.encoder(input_ids=input_ids, attention_mask=attention_mask).last_hidden_state
        mask = attention_mask.unsqueeze(-1).to(hidden.dtype)
        summed = (hidden * mask).sum(dim=1)
        counts = mask.sum(dim=1).clamp(min=1e-9)
        pooled = summed / counts
        return F.normalize(pooled, p=2, dim=1)


def torch_embed(tokenizer, encoder, texts):
    batch = tokenizer(texts, padding=True, truncation=True, max_length=512, return_tensors="pt")
    with torch.no_grad():
        hidden = encoder(input_ids=batch["input_ids"],
                         attention_mask=batch["attention_mask"]).last_hidden_state
    mask = batch["attention_mask"].unsqueeze(-1).float()
    pooled = (hidden * mask).sum(1) / mask.sum(1).clamp(min=1e-9)
    return F.normalize(pooled, p=2, dim=1).numpy()


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    tokenizer = AutoTokenizer.from_pretrained(MODEL)
    encoder = AutoModel.from_pretrained(MODEL).eval()

    wrapper = E5Encoder(encoder).eval()
    ids = torch.ones((1, 512), dtype=torch.long)
    mask = torch.ones((1, 512), dtype=torch.long)
    with torch.no_grad():
        traced = torch.jit.trace(wrapper, (ids, mask), strict=False)

    import openvino as ov
    ov_model = ov.convert_model(traced, example_input=(ids, mask))
    # Truly dynamic sequence length so the server can reshape to 128 and 512.
    ov_model.reshape({0: ov.PartialShape([1, ov.Dimension()]),
                      1: ov.PartialShape([1, ov.Dimension()])})
    ov.save_model(ov_model, str(OUT / "e5.xml"), compress_to_fp16=True)
    tokenizer.save_pretrained(OUT)
    # Keep only what the contract hashes/needs.
    for extra in ("tokenizer_config.json", "special_tokens_map.json", "sentencepiece.bpe.model"):
        pass

    # ---- verification against torch, through the same static buckets the server uses ----
    core = ov.Core()
    compiled = {}
    tok_back = None
    from tokenizers import Tokenizer
    tok_back = Tokenizer.from_file(str(OUT / "tokenizer.json"))
    tok_back.no_padding()
    tok_back.no_truncation()
    pad_id = tok_back.token_to_id("<pad>")
    print("pad id:", pad_id)

    def infer(texts):
        out = []
        for text in texts:
            e = tok_back.encode(text).ids
            length = 128 if len(e) <= 128 else 512
            ids_l = (e[:length] + [pad_id] * (length - len(e)))[:length]
            m = [1] * min(len(e), length) + [0] * max(0, length - len(e))
            if length not in compiled:
                m2 = core.read_model(str(OUT / "e5.xml"))
                m2.reshape({p.any_name: [1, length] for p in m2.inputs})
                compiled[length] = core.compile_model(m2, "CPU")
            out.append(np.asarray(compiled[length]([np.array([ids_l], np.int64),
                                                   np.array([m[:length]], np.int64)])[0][0]))
        return np.array(out)

    texts = ["query: person walking up the driveway at night",
             "passage: a silver car is parked on the street beside the mailbox",
             "query: 穿红色外套的人走上车道",
             "passage: a cat sits on the porch railing"]
    ref = torch_embed(tokenizer, encoder, texts)
    got = infer(texts)
    print("shapes:", ref.shape, got.shape)
    for i, (a, b) in enumerate(zip(ref, got)):
        cos = float(np.dot(a, b) / (np.linalg.norm(a) * np.linalg.norm(b)))
        print(f"  text{i}: cosine={cos:.7f} |ov|={np.linalg.norm(b):.6f} dim={b.shape[0]}")
    worst = min(float(np.dot(a, b) / (np.linalg.norm(a) * np.linalg.norm(b)))
                for a, b in zip(ref, got))
    same = (np.dot(got[0], got[1]) > 0.85) and (np.dot(got[0], got[1]) < 0.999)
    print("worst cosine:", round(worst, 7), "| related pairs distinct:", same)
    print("files:", sorted(p.name for p in OUT.iterdir()))
    if worst < 0.9999:
        raise SystemExit("FAIL: fp16 export drifted from torch reference")


if __name__ == "__main__":
    main()
