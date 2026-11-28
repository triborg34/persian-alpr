"""Image-quality enhancement for plate crops.

Surveillance (gate/road) cameras are grayscale, low-contrast and often
motion-blurred. The reader was trained on real Iranian plate characters, so we
only need to normalise the crop: upscale, local contrast (CLAHE), mild sharpen.
"""
from __future__ import annotations

import cv2
import numpy as np

READER_W, READER_H = 128, 32


def to_gray(img: np.ndarray) -> np.ndarray:
    if img.ndim == 3:
        return cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    return img


def enhance_plate(crop_bgr: np.ndarray) -> np.ndarray:
    """Return an enhanced grayscale crop, ready for the CRNN reader."""
    g = to_gray(crop_bgr)
    if g.size == 0:
        return g

    h, w = g.shape[:2]
    # Upscale small crops so characters have enough pixels for the reader.
    scale = max(1.0, min(6.0, 96.0 / max(1, h)))
    if scale > 1.0:
        g = cv2.resize(g, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_CUBIC)

    # Local contrast normalisation (handles night / overexposed gates).
    clahe = cv2.createCLAHE(clipLimit=2.5, tileGridSize=(8, 8))
    g = clahe.apply(g)

    # Unsharp mask to recover edges lost to blur.
    blur = cv2.GaussianBlur(g, (0, 0), 1.0)
    g = cv2.addWeighted(g, 1.6, blur, -0.6, 0)

    # Normalise mean/std so the reader sees a consistent input range.
    g = g.astype(np.float32)
    g = (g - g.mean()) / (g.std() + 1e-6) * 32.0 + 128.0
    return np.clip(g, 0, 255).astype(np.uint8)


def reader_input(crop_bgr: np.ndarray, variant: int = 0) -> np.ndarray:
    """Enhanced crop -> (1, 1, 32, 128) float32 tensor in [0, 1].

    variant 0 is the default pipeline; 1 and 2 are cheap perturbations used as a
    second opinion when the first read does not decode to a valid plate layout.
    """
    if variant == 1:
        # brighter/darker response: helps thin strokes survive a dark gate image
        g = to_gray(crop_bgr)
        h, w = g.shape[:2]
        s = max(1.0, min(4.0, 96.0 / max(1, h)))
        if s > 1.0:
            g = cv2.resize(g, (int(w * s), int(h * s)), interpolation=cv2.INTER_CUBIC)
        g = cv2.createCLAHE(clipLimit=1.5, tileGridSize=(8, 8)).apply(g)
        lut = np.array([((i / 255.0) ** 1.25) * 255 for i in range(256)]).astype(np.uint8)
        g = cv2.LUT(g, lut)
    elif variant == 2:
        # slight vertical inset: drops border/frame pixels that can swallow a glyph
        g = to_gray(crop_bgr)
        h, w = g.shape[:2]
        dy = int(h * 0.08)
        g = g[dy : h - dy, :] if h - 2 * dy > 10 else g
        g = enhance_plate(cv2.cvtColor(g, cv2.COLOR_GRAY2BGR) if g.ndim == 2 else g)
    else:
        g = enhance_plate(crop_bgr)
    g = cv2.resize(g, (READER_W, READER_H), interpolation=cv2.INTER_AREA)
    x = g.astype(np.float32) / 255.0
    return x[None, None, :, :]
