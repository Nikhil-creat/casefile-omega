"""PyTorch damage-severity CNN with Grad-CAM, plus image forensics.

The shipped weights are trained ONLY on synthetic renderings (see scripts/train_vision.py).
They demonstrate the pipeline; they are not a real-vehicle damage model.
"""
from __future__ import annotations

import io
from pathlib import Path

import numpy as np
import torch
from PIL import ExifTags, Image, ImageChops
from torch import nn

from .synth import SEVERITIES, png_b64
from .vision_io import decode


class DamageNet(nn.Module):
    def __init__(self, classes: int = 4):
        super().__init__()

        def block(i, o):
            return nn.Sequential(nn.Conv2d(i, o, 3, padding=1), nn.BatchNorm2d(o), nn.ReLU(), nn.MaxPool2d(2))

        self.features = nn.Sequential(block(3, 12), block(12, 24), block(24, 48))
        self.head = nn.Linear(96, classes)

    def forward(self, x):
        f = self.features(x)
        pooled = torch.cat([f.mean((2, 3)), f.amax((2, 3))], 1)
        return self.head(pooled), f


def to_tensor(img: Image.Image) -> torch.Tensor:
    a = np.asarray(img.convert("RGB").resize((96, 96)), dtype=np.float32) / 255.0
    a = (a - a.mean((0, 1), keepdims=True)) / 0.25
    return torch.from_numpy(a).permute(2, 0, 1).unsqueeze(0)


def phash(img: Image.Image) -> str:
    a = np.asarray(img.convert("L").resize((32, 32)), dtype=np.float64)
    n = np.arange(32)
    basis = np.cos(np.pi * (2 * n[None, :] + 1) * n[:, None] / 64)
    low = (basis @ a @ basis.T)[:8, :8].flatten()
    bits = low > np.median(low[1:])
    return f"{int(''.join('1' if b else '0' for b in bits), 2):016x}"


def forensics(img: Image.Image) -> list[str]:
    flags = []
    exif = img.getexif()
    software = str(exif.get(next(k for k, v in ExifTags.TAGS.items() if v == "Software"), ""))
    if any(s in software.lower() for s in ("photoshop", "gimp", "midjourney", "diffusion", "dall")):
        flags.append("exif_editing_software")
    rgb = img.convert("RGB")
    buf = io.BytesIO()
    rgb.save(buf, "JPEG", quality=90)
    diff = np.asarray(ImageChops.difference(rgb, Image.open(buf)).convert("L"), dtype=np.float32)
    h, w = diff.shape
    blocks = [diff[y:y + 16, x:x + 16].mean() for y in range(0, h - 15, 16) for x in range(0, w - 15, 16)]
    if blocks and max(blocks) > 12 and max(blocks) > 6 * (np.median(blocks) + 0.5):
        flags.append("ela_local_inconsistency")
    g = np.asarray(img.convert("L").resize((128, 128)), dtype=np.float32)
    spec = np.abs(np.fft.fftshift(np.fft.fft2(g - g.mean())))
    yy, xx = np.ogrid[-64:64, -64:64]
    ring = spec[(xx**2 + yy**2) > 24**2]
    if ring.max() > 60 * (ring.mean() + 1e-6) and ring.max() > 20000:
        flags.append("periodic_pattern_possible_screen_recapture")
    return flags


class VisionPipeline:
    def __init__(self, model_path: str):
        torch.set_num_threads(1)
        self.model = DamageNet()
        if not Path(model_path).exists():
            raise FileNotFoundError(f"vision weights missing: {model_path} (run scripts/train_vision.py)")
        self.model.load_state_dict(torch.load(model_path, map_location="cpu", weights_only=True))
        self.model.eval()

    def analyse(self, photo: dict) -> dict:
        img = decode(photo)
        x = to_tensor(img)
        with torch.enable_grad():
            x.requires_grad_(True)
            logits, features = self.model(x)
            features.retain_grad()
            probs = logits.softmax(1)[0]
            idx = int(probs.argmax())
            self.model.zero_grad(set_to_none=True)
            logits[0, idx].backward()
        weights = features.grad.mean((2, 3), keepdim=True)
        cam = torch.relu((weights * features).sum(1, keepdim=True))
        cam = torch.nn.functional.interpolate(cam, size=(96, 96), mode="bilinear", align_corners=False)[0, 0]
        cam = (cam / (cam.max() + 1e-8)).detach().numpy()
        ys, xs = np.where(cam > 0.5)
        bbox = [int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())] if len(xs) and idx else [0, 0, 0, 0]
        base = np.asarray(img.convert("RGB").resize((96, 96)), dtype=np.float32)
        heat = np.stack([np.clip(1.6 * cam, 0, 1), np.clip(1.6 * cam - .6, 0, 1), np.clip(.5 - cam, 0, 1)], -1) * 255
        alpha = (0.65 * cam)[..., None] if idx else 0
        overlay = Image.fromarray((base * (1 - alpha) + heat * alpha).astype("uint8"))
        return {
            "severity": SEVERITIES[idx], "confidence": round(float(probs[idx].detach()), 4), "bbox": bbox,
            "phash": phash(img), "forensic_flags": forensics(img),
            "original_png": png_b64(img.convert("RGB").resize((96, 96))), "overlay_png": png_b64(overlay),
        }
