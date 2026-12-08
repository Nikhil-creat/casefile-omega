import base64
import io
import os
import shutil
import subprocess

import pytest
from PIL import Image, ImageDraw, ImageFont

from casefile import media
from casefile.queue import ClaimQueue
from casefile.synth import make_claim, scenario_suite

T = "tenant-a"


@pytest.mark.skipif(not shutil.which("tesseract"), reason="tesseract not installed")
def test_ocr_reads_a_rendered_report():
    img = Image.new("L", (900, 160), 255)
    ImageDraw.Draw(img).text((30, 50), "Insured fault 30 percent", fill=0, font=ImageFont.load_default(size=56))
    buf = io.BytesIO()
    img.save(buf, "PNG")
    assert "fault 30" in media.ocr(base64.b64encode(buf.getvalue()).decode()).lower()
    with pytest.raises(ValueError):
        media.ocr(base64.b64encode(b"nonsense").decode())


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg not installed")
def test_video_frames(tmp_path):
    clip = tmp_path / "c.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=duration=3:size=160x120:rate=10",
                    "-pix_fmt", "yuv420p", str(clip)], check=True)
    frames = media.video_frames(base64.b64encode(clip.read_bytes()).decode(), 4)
    assert len(frames) == 4 and len(set(frames)) > 1
    for bad in (b"#EXTM3U\nhttp://example.com/x.ts", b"\x00\x00\x00\x18ftypjunk"):
        with pytest.raises(ValueError):
            media.video_frames(base64.b64encode(bad).decode())


def outcomes(app, orchestrator):
    app.s.orchestrator = orchestrator
    out = []
    for name, claim, limits in scenario_suite():
        claim = {**claim, "tenant_id": f"{orchestrator}-t"}  # separate tenants keep fraud links identical
        r = app.submit(claim, tenant=claim["tenant_id"], limits=limits)
        if "path" in r:
            s = r["state"]
            out.append((name, r["terminal"], r["path"], r["usage"],
                        s["adjudication"] and s["adjudication"]["payable"]))
            assert app.replay(claim["tenant_id"], r["snapshots"][0]["snapshot_id"])["match"], name
    return out


def test_langgraph_matches_native_on_every_scenario(app):
    pytest.importorskip("langgraph")
    native, graph = outcomes(app, "native"), outcomes(app, "langgraph")
    assert len(native) >= 30 and native == graph


@pytest.mark.skipif(not os.getenv("TEST_REDIS_URL"), reason="needs Redis")
def test_stranded_job_is_recovered_only_after_heartbeat_expires(app):
    dead, alive = ClaimQueue(app), ClaimQueue(app)
    dead.put(make_claim(1), T)
    dead.redis.set(f"cf:worker:{dead.worker_id}", 1, ex=300)
    dead.redis.blmove("cf:queue", dead.active, 1, "RIGHT", "LEFT")  # taken, then the worker "crashes"
    assert alive.recover() == 0
    dead.redis.delete(f"cf:worker:{dead.worker_id}")
    assert alive.recover() == 1
    assert alive.work_one()["terminal"] == "ESCALATED_HITL"
