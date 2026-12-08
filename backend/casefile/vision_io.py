"""Safe image decoding, importable without PyTorch."""
from __future__ import annotations

import base64
import io

from PIL import Image

from .synth import SEVERITIES, render_photo

MAX_PIXELS = 12_000_000


def decode(photo: dict) -> Image.Image:
    if photo.get("png_b64"):
        img = Image.open(io.BytesIO(base64.b64decode(photo["png_b64"], validate=True)))
        if img.width * img.height > MAX_PIXELS:
            raise ValueError("image too large")
        img.load()
        return img
    spec = photo.get("synthetic")
    if not spec or spec.get("severity") not in SEVERITIES or not isinstance(spec.get("seed"), int):
        raise ValueError("photo needs png_b64 or a valid synthetic spec")
    return render_photo(spec["severity"], spec["seed"])


def check_photo(photo: dict) -> None:
    decode(photo)


class RemoteVision:
    def __init__(self, url: str, token: str):
        import httpx

        self.client = httpx.Client(base_url=url, headers={"x-internal-token": token}, timeout=20)

    def analyse(self, photo: dict) -> dict:
        res = self.client.post("/analyse", json=photo)
        if res.status_code == 422:
            raise ValueError("undecodable image")
        res.raise_for_status()
        return res.json()
