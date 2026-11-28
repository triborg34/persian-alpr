"""Hezar (PyTorch) Persian CRNN readers — alternative OCR models.

Two checkpoints are offered:

* `hezarai/crnn-fa-license-plate-recognition-v2` — fine-tuned on Iranian plate
  crops. Measured on our reference set it matches the Platrix CRNN and fixes the
  one plate it used to drop (`81ی32244`), so it is a solid alternative.
* `hezarai/crnn-base-fa-v2` — general Persian printed-text CRNN. Works, but on
  plate crops it tends to add/skip digits; exposed for experiments, not default.

Unlike the ONNX readers these need `torch` + `hezar` (~1 GB of wheels), so the
engine imports them lazily and the dashboard marks the option unavailable when
the packages are missing.
"""
from __future__ import annotations

import os
import threading
from typing import List, Optional

import cv2
import numpy as np

from .reader import PlateRead, canonical

_LOCK = threading.Lock()


def hezar_available() -> bool:
    """Cheap probe: the readers import lazily so the ONNX path stays light."""
    import importlib.util

    return all(importlib.util.find_spec(m) is not None for m in ("hezar", "torch"))


class HezarPlateReader:
    """Same interface as `PlateReader`, backed by a Hezar CRNN checkpoint."""

    kind = "hezar"

    def __init__(self, repo_id: str, device: Optional[str] = None, local_dir: Optional[str] = None):
        if not hezar_available():
            raise RuntimeError("hezar/torch نصب نیست — pip install -r requirements-hezar.txt")
        from hezar.models import Model

        self.repo_id = repo_id
        self.local_dir = local_dir
        if local_dir and os.path.isdir(local_dir):
            # offline path: everything already on disk, no hub access
            self.model = Model.load(local_dir, load_locally=True)
        else:
            self.model = Model.load(repo_id)
        cfg = self.model.config
        self.id2label = dict(cfg.id2label)
        self.blank_id = int(cfg.blank_id)
        self.device = device or "cpu"

    # ------------------------------------------------------------------ utils
    def _to_tensor_image(self, crop_bgr: np.ndarray) -> np.ndarray:
        img = crop_bgr
        if img.ndim == 2:
            img = cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
        return img

    @staticmethod
    def _variants(crop: np.ndarray) -> List[np.ndarray]:
        """Plate-shaped hypotheses: as-is, brighter, vertical inset, top/bottom half.

        The halves matter for free-zone plates, which are printed on two lines
        (Persian above, Latin digits below).
        """
        h, w = crop.shape[:2]
        out = [crop]
        gamma = (crop.astype(np.float32) / 255.0) ** 1.25 * 255
        out.append(np.clip(gamma, 0, 255).astype(np.uint8))
        dy = int(h * 0.08)
        if h - 2 * dy > 12:
            out.append(crop[dy : h - dy, :])
        if h >= 40:
            out.append(crop[: h // 2 + 2, :])
            out.append(crop[h // 2 - 2 :, :])
        return out

    def _forward(self, crop_bgr: np.ndarray):
        """Run Hezar's own predict() so decoding/post-processing matches the
        checkpoint exactly (its CTC decode keeps letters a naive greedy pass
        drops), and take the score it returns as the confidence."""
        img = self._to_tensor_image(crop_bgr)
        try:
            out = self.model.predict(img, return_scores=True)
            item = out[0] if isinstance(out, (list, tuple)) else out
            # Hezar returns an Image2TextOutput object (attr access) or a plain dict
            if hasattr(item, "text"):
                text = str(getattr(item, "text") or "")
                score = float(getattr(item, "score", 0.0) or 0.0)
            elif isinstance(item, dict):
                text = str(item.get("text") or "")
                score = float(item.get("score", 0.0) or 0.0)
            else:
                text, score = str(item), 0.0
            return text, (score if score > 0 else (1.0 if text else 0.0))
        except Exception:
            return self._forward_manual(img)

    def _forward_manual(self, crop_bgr: np.ndarray):
        """Fallback: greedy CTC on the raw logits (no score support in old Hezar)."""
        import torch

        pre = self.model.preprocess(self._to_tensor_image(crop_bgr))
        with torch.no_grad():
            logits = self.model.forward(**pre)["logits"]
        step = logits[:, 0, :] if (logits.dim() == 3 and logits.shape[1] == 1) else logits[0]
        probs = torch.softmax(step.float(), dim=-1).cpu().numpy()
        ids = probs.argmax(axis=-1).tolist()[::-1]
        confs = probs.max(axis=-1).tolist()[::-1]
        chars, kept, prev = [], [], -1
        for t, idx in enumerate(ids):
            if idx != prev and idx != self.blank_id:
                chars.append(str(self.id2label.get(idx, "")))
                kept.append(float(confs[t]))
            prev = idx
        return "".join(chars), (float(np.mean(kept)) if kept else 0.0)

    # ------------------------------------------------------------------- api
    def read(self, crop_bgr: np.ndarray, variant: int = 0) -> PlateRead:
        img = crop_bgr if variant == 0 else self._variants(crop_bgr)[min(variant, 4)]
        raw, conf = self._forward(img)
        return PlateRead(text=canonical(raw), raw=raw, confidence=conf)

    def read_best(self, crop_bgr: np.ndarray, min_conf: float = 0.45) -> PlateRead:
        from .reader import parse_plate

        first = self.read(crop_bgr, 0)
        if parse_plate(first.text)["valid"] or first.confidence < min_conf:
            return first
        best = first
        for variant in range(1, 5):
            try:
                alt = self.read(crop_bgr, variant)
            except Exception:
                continue
            if parse_plate(alt.text)["valid"]:
                if not parse_plate(best.text)["valid"] or alt.confidence > best.confidence:
                    best = alt
                if parse_plate(best.text)["valid"] and best.confidence >= 0.8:
                    break
            elif alt.confidence > best.confidence + 0.05:
                best = alt
        return best

    @property
    def providers(self) -> list:
        return [f"hezar:{self.local_dir or self.repo_id}"]

    def close(self) -> None:
        self.model = None
