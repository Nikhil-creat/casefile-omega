"""OCR for scanned documents and frame extraction for short videos (Tesseract and ffmpeg)."""
from __future__ import annotations

import base64
import io
import shutil
import subprocess
import tempfile
from pathlib import Path

from .vision_io import decode

MAX_VIDEO_BYTES = 5_000_000


class MediaUnavailable(RuntimeError):
    pass


def _run(args: list[str], **kw) -> subprocess.CompletedProcess:
    if not shutil.which(args[0]):
        raise MediaUnavailable(f"{args[0]} is not installed")
    try:
        return subprocess.run(args, capture_output=True, timeout=30, check=True, **kw)
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
        raise ValueError(f"{args[0]} could not process the file") from exc


def ocr(image_b64: str) -> str:
    try:
        image = decode({"png_b64": image_b64}).convert("L")  # validates, then we re-encode
    except OSError as exc:
        raise ValueError("not a readable image") from exc
    buffer = io.BytesIO()
    image.save(buffer, "PNG")
    return _run(["tesseract", "stdin", "stdout"], input=buffer.getvalue()).stdout.decode(errors="replace")[:20_000].strip()


def video_frames(video_b64: str, count: int = 4) -> list[str]:
    """Evenly spaced PNG frames from a short MP4 or WebM clip."""
    raw = base64.b64decode(video_b64, validate=True)
    if len(raw) > MAX_VIDEO_BYTES:
        raise ValueError("video too large")
    if raw[4:8] == b"ftyp":
        container = "mov"
    elif raw[:4] == b"\x1a\x45\xdf\xa3":
        container = "matroska"
    else:
        raise ValueError("only MP4 or WebM video is accepted")
    count = max(1, min(count, 8))
    with tempfile.TemporaryDirectory() as folder:
        source = Path(folder) / "clip"
        source.write_bytes(raw)
        # force the container and allow only local files, so a crafted file cannot make ffmpeg fetch URLs
        _run(["ffmpeg", "-nostdin", "-v", "error", "-protocol_whitelist", "file", "-f", container, "-i", str(source),
              "-t", "30", "-vf", "fps=2,scale=320:-2", "-frames:v", "60", f"{folder}/f%03d.png"])
        frames = sorted(Path(folder).glob("f*.png"))
        if not frames:
            raise ValueError("no frames in video")
        picked = [frames[i * len(frames) // count] for i in range(min(count, len(frames)))]
        return [base64.b64encode(f.read_bytes()).decode() for f in picked]
