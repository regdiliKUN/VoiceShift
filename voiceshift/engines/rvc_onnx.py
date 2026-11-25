"""RVC (Retrieval-based Voice Conversion) inference on ONNX Runtime + DirectML.

This is the "replace my voice with someone else's" engine: ContentVec extracts *what*
is said (speaker-independent content features), F0 keeps *how* it is sung/spoken,
and the RVC generator re-renders it with the target speaker's timbre.

Model files (put them in the package's `models` folder, or import in the GUI):
  models/contentvec/vec-768-layer-12.onnx   (v2 models; vec-256-layer-9.onnx for v1)
  models/rvc/<voice name>.onnx              (RVC model exported to ONNX by RVC-WebUI)
DirectML runs on any DX12 GPU (NVIDIA/AMD/Intel) without installing CUDA."""
from __future__ import annotations

import logging
import threading
from pathlib import Path

import numpy as np
import pyworld as pw

from ..audio_utils import fit_length, match_rms, resample
from ..paths import CONTENTVEC_DIR, RVC_DIR
from .base import ConvertParams, EngineError, Voice, VoiceEngine

log = logging.getLogger(__name__)

F0_MIN, F0_MAX = 50.0, 1100.0
MEL_MIN = 1127.0 * np.log(1.0 + F0_MIN / 700.0)
MEL_MAX = 1127.0 * np.log(1.0 + F0_MAX / 700.0)
SR16 = 16000
HOP16 = 160  # 10 ms frames at 16 kHz -> RVC frame rate


def _providers() -> list:
    import onnxruntime as ort
    avail = ort.get_available_providers()
    order = ["CUDAExecutionProvider", "DmlExecutionProvider", "CPUExecutionProvider"]
    return [p for p in order if p in avail]


def _session(path: Path):
    import onnxruntime as ort
    so = ort.SessionOptions()
    so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
    so.enable_mem_pattern = False          # required by DirectML
    so.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
    so.log_severity_level = 3
    try:
        return ort.InferenceSession(str(path), so, providers=_providers())
    except Exception as e:  # GPU provider failed -> retry on CPU rather than giving up
        log.warning("GPU session failed for %s (%s), falling back to CPU", path.name, e)
    try:
        return ort.InferenceSession(str(path), so, providers=["CPUExecutionProvider"])
    except Exception as e:
        raise EngineError(f"模型无法加载 ({path.name}): {str(e)[:160]}") from e


def quantize_f0(f0: np.ndarray) -> np.ndarray:
    mel = 1127.0 * np.log(1.0 + f0 / 700.0)
    voiced = mel > 0
    mel[voiced] = (mel[voiced] - MEL_MIN) * 254.0 / (MEL_MAX - MEL_MIN) + 1.0
    return np.clip(np.rint(mel), 1, 255).astype(np.int64)


def extract_f0(wav16: np.ndarray, frames: int, method: str) -> np.ndarray:
    x = wav16.astype(np.float64)
    if method == "harvest":
        f0, _ = pw.harvest(x, SR16, f0_floor=F0_MIN, f0_ceil=F0_MAX, frame_period=10.0)
    else:
        f0, t = pw.dio(x, SR16, f0_floor=F0_MIN, f0_ceil=F0_MAX, frame_period=10.0)
        f0 = pw.stonemask(x, f0, t, SR16)
    if len(f0) != frames:  # align to feature frames (nearest, keeps unvoiced = 0)
        idx = np.minimum((np.arange(frames) * len(f0) / frames).astype(np.int64), len(f0) - 1)
        f0 = f0[idx]
    return f0.astype(np.float32)


class RvcModel:
    def __init__(self, path: Path):
        self.path = path
        self.sess = _session(path)
        self.inputs = {i.name: i for i in self.sess.get_inputs()}
        self.has_f0 = "pitch" in self.inputs and "pitchf" in self.inputs
        phone = self.inputs.get("phone")
        if phone is None:
            raise EngineError(f"{path.name} 不是 RVC ONNX 模型 (缺少 phone 输入)")
        dim = phone.shape[-1]
        self.feat_dim = dim if isinstance(dim, int) else 768
        self.sr: int | None = None  # measured from first inference
        self.lock = threading.Lock()

    @property
    def provider(self) -> str:
        return self.sess.get_providers()[0].replace("ExecutionProvider", "")


class RvcOnnxEngine(VoiceEngine):
    id = "rvc_onnx"
    name = "RVC 音色替换 (本地 GPU)"
    kind = "local"
    backends = ("rvc",)
    realtime_capable = True
    max_segment_sec = 20.0

    def __init__(self, rvc_dir: Path = RVC_DIR, vec_dir: Path = CONTENTVEC_DIR):
        self.rvc_dir, self.vec_dir = rvc_dir, vec_dir
        self._models: dict[str, RvcModel] = {}
        self._vec: dict[int, object] = {}
        self._load_lock = threading.Lock()
        self._rng = np.random.default_rng(1234)

    # ---------- discovery ----------
    def model_files(self) -> list[Path]:
        return sorted(self.rvc_dir.glob("*.onnx")) if self.rvc_dir.exists() else []

    def vec_file(self, dim: int) -> Path | None:
        if not self.vec_dir.exists():
            return None
        files = sorted(self.vec_dir.glob("*.onnx"))
        want = "768" if dim == 768 else "256"
        return next((f for f in files if want in f.name), files[0] if files else None)

    def status(self):
        n = len(self.model_files())
        if n == 0:
            return False, "未找到 RVC 模型 (models/rvc/*.onnx)"
        if self.vec_file(768) is None:
            return False, "缺少 ContentVec 特征模型 (models/contentvec/*.onnx)"
        try:
            prov = _providers()[0].replace("ExecutionProvider", "")
        except Exception as e:
            return False, f"ONNX Runtime 不可用: {e}"
        return True, f"可用 · {n} 个音色 · 加速: {prov}"

    def voices(self):
        return [Voice("rvc", f.stem, f"[AI 音色] {f.stem}") for f in self.model_files()]

    # ---------- loading ----------
    def _model(self, name: str) -> RvcModel:
        m = self._models.get(name)
        if m is not None:
            return m
        with self._load_lock:
            if name not in self._models:
                path = self.rvc_dir / f"{name}.onnx"
                if not path.exists():
                    raise EngineError(f"本地没有音色模型: {name}")
                self._models.clear()  # keep only one generator resident (VRAM)
                self._models[name] = RvcModel(path)
            return self._models[name]

    def _vec_session(self, dim: int):
        s = self._vec.get(dim)
        if s is None:
            with self._load_lock:
                if dim not in self._vec:
                    f = self.vec_file(dim)
                    if f is None:
                        raise EngineError("缺少 ContentVec 特征模型 (models/contentvec)")
                    self._vec[dim] = _session(f)
                s = self._vec[dim]
        return s

    def warmup(self, voice: Voice) -> None:
        if voice.backend == "rvc":
            self.convert(np.zeros(SR16, np.float32), SR16, voice, ConvertParams(realtime=True))

    # ---------- inference ----------
    def _features(self, wav16: np.ndarray, dim: int) -> np.ndarray:
        sess = self._vec_session(dim)
        inp = sess.get_inputs()[0]
        feats = sess.run(None, {inp.name: wav16[None, None, :].astype(np.float32)})[0]
        feats = np.asarray(feats, dtype=np.float32)
        if feats.ndim == 3 and feats.shape[1] == dim and feats.shape[2] != dim:
            feats = feats.transpose(0, 2, 1)          # [1, dim, T] -> [1, T, dim]
        return np.repeat(feats, 2, axis=1)            # 20 ms -> 10 ms frames

    def _convert(self, audio, sr, voice, p: ConvertParams):
        model = self._model(voice.model)
        wav16 = resample(audio, sr, SR16)
        if len(wav16) < SR16 // 10:
            return np.zeros_like(audio), sr
        feats = self._features(wav16, model.feat_dim)
        frames = feats.shape[1]

        feed = {
            "phone": feats,
            "phone_lengths": np.array([frames], dtype=np.int64),
            "ds": np.array([int(p.speaker_id)], dtype=np.int64),
        }
        if model.has_f0:
            f0 = extract_f0(wav16, frames, "dio" if p.realtime else p.f0_method)
            f0 *= 2.0 ** (p.pitch / 12.0)
            feed["pitch"] = quantize_f0(f0.copy())[None, :]
            feed["pitchf"] = f0[None, :]
        with model.lock:  # numpy Generator is not thread-safe: draw noise under the lock
            feed["rnd"] = self._rng.standard_normal((1, 192, frames), dtype=np.float32)
            feed = {k: v for k, v in feed.items() if k in model.inputs}
            y = model.sess.run(None, feed)[0]
        y = np.asarray(y, dtype=np.float32).reshape(-1)
        if model.sr is None:  # frames are 10 ms -> samples/frame*100 = sample rate
            raw = len(y) / frames * 100.0
            model.sr = min((32000, 40000, 44100, 48000), key=lambda s: abs(s - raw))
            log.info("RVC model %s sample rate detected: %d", voice.model, model.sr)

        y = fit_length(y, int(round(len(audio) / sr * model.sr)))
        if p.rms_mix > 0:
            y = match_rms(y, resample(audio, sr, model.sr), p.rms_mix)
        return y, model.sr

    def provider_of(self, voice: Voice) -> str:
        m = self._models.get(voice.model)
        return m.provider if m else ""
