"""CNN + Grad-CAM worker (internal network only)."""
import hmac
import os

from fastapi import FastAPI, Header, HTTPException

from casefile.config import Settings
from casefile.vision import VisionPipeline

app = FastAPI(title="casefile-vision")
pipeline = VisionPipeline(Settings().model_path)
TOKEN = os.environ["INTERNAL_TOKEN"]


@app.get("/healthz")
def healthz():
    return {"status": "ok"}


@app.post("/analyse")
def analyse(photo: dict, x_internal_token: str = Header(default="")):
    if not hmac.compare_digest(x_internal_token, TOKEN):
        raise HTTPException(401)
    try:
        return pipeline.analyse(photo)
    except (ValueError, OSError) as exc:
        raise HTTPException(422, str(exc)) from exc
