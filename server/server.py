"""VoiceShift cloud node - deploy on any GPU box (AutoDL / RunPod / 阿里云 / 自己的服务器).

It runs the very same engines as the desktop app, so a voice model can live on both
sides and the desktop router can move work between your PC and the cloud.

    pip install -r requirements.txt
    set VOICESHIFT_TOKEN=your-secret          (Linux: export VOICESHIFT_TOKEN=...)
    python server.py --host 0.0.0.0 --port 8765 --models ./models

models/ layout is identical to the desktop package:
    models/contentvec/vec-768-layer-12.onnx
    models/rvc/<voice>.onnx
On Linux install onnxruntime-gpu (CUDA) instead of onnxruntime-directml."""
from __future__ import annotations

import argparse
import hmac
import os
import sys
from pathlib import Path

# reuse the desktop engines: bundled copy next to this file (release) or the source tree (dev)
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import uvicorn  # noqa: E402
from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, UploadFile  # noqa: E402
from fastapi.concurrency import run_in_threadpool  # noqa: E402
from fastapi.responses import Response  # noqa: E402

from voiceshift.audio_utils import read_wav_bytes, wav_bytes  # noqa: E402
from voiceshift.engines import ConvertParams, EngineError, RvcOnnxEngine, Voice, WorldEngine  # noqa: E402
from voiceshift.engines.rvc_onnx import _providers  # noqa: E402

MAX_UPLOAD = 50 * 1024 * 1024
app = FastAPI(title="VoiceShift Cloud Node", version="1.0")
TOKEN = os.environ.get("VOICESHIFT_TOKEN", "")
rvc: RvcOnnxEngine
world = WorldEngine()


def auth(authorization: str = Header(default="")):
    if TOKEN and not hmac.compare_digest(authorization, f"Bearer {TOKEN}"):
        raise HTTPException(401, "bad token")


@app.get("/v1/health", dependencies=[Depends(auth)])
def health():
    return {"status": "ok", "device": _providers()[0].replace("ExecutionProvider", ""),
            "models": [f.stem for f in rvc.model_files()]}


@app.get("/v1/models", dependencies=[Depends(auth)])
def models():
    return {"models": [f.stem for f in rvc.model_files()]}


@app.post("/v1/convert", dependencies=[Depends(auth)])
async def convert(
    audio: UploadFile = File(...), backend: str = Form("rvc"), model: str = Form(...),
    pitch: float = Form(0.0), formant: float = Form(0.0), speaker_id: int = Form(0),
    f0_method: str = Form("dio"), rms_mix: float = Form(0.5), realtime: int = Form(0),
):
    data = await audio.read(MAX_UPLOAD + 1)
    if len(data) > MAX_UPLOAD:
        raise HTTPException(413, "audio too large")
    try:
        x, sr = read_wav_bytes(data)
    except Exception:
        raise HTTPException(400, "audio must be WAV")
    eng = {"rvc": rvc, "dsp": world}.get(backend)
    if eng is None:
        raise HTTPException(400, f"unknown backend {backend}")
    p = ConvertParams(pitch, formant, speaker_id, f0_method, rms_mix, bool(realtime))
    try:  # inference is CPU/GPU bound -> thread pool keeps the event loop responsive
        y, out_sr = await run_in_threadpool(eng.convert, x, sr, Voice(backend, model, model), p)
    except EngineError as e:
        raise HTTPException(404 if "没有" in str(e) else 500, str(e))
    return Response(wav_bytes(y, out_sr), media_type="audio/wav")


def main():
    global rvc, TOKEN
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--models", default=str(Path(__file__).resolve().parent / "models"))
    ap.add_argument("--token", default=TOKEN)
    a = ap.parse_args()
    TOKEN = a.token
    root = Path(a.models)
    rvc = RvcOnnxEngine(root / "rvc", root / "contentvec")
    if not TOKEN:
        print("WARNING: VOICESHIFT_TOKEN not set - anyone who can reach this port can use it")
    print(f"models: {root}  ·  {rvc.status()[1]}")
    uvicorn.run(app, host=a.host, port=a.port, log_level="info")


if __name__ == "__main__":
    main()
