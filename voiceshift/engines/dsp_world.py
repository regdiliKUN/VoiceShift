"""WORLD-vocoder engine: decomposes voice into F0 / spectral envelope / aperiodicity and
re-synthesises it. Unlike a naive pitch shifter, pitch and formant (vocal-tract size)
are controlled independently, so e.g. male->female sounds natural instead of chipmunky.
Runs fully offline on CPU, no model files needed."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pyworld as pw

from ..audio_utils import fit_length, resample
from .base import ConvertParams, Voice, VoiceEngine

FRAME_MS = 5.0


@dataclass(frozen=True)
class Preset:
    label: str
    pitch: float = 0.0
    formant: float = 0.0
    effect: str = ""          # "" | robot | whisper
    breath: float = 0.0       # 0..1 extra aperiodicity


PRESETS: dict[str, Preset] = {
    "natural": Preset("原声 (仅用滑块调节)"),
    "female": Preset("男声 → 女声", 8, 2.5),
    "male": Preset("女声 → 男声", -7, -2.5),
    "child": Preset("童声", 10, 4.5),
    "uncle": Preset("低沉大叔", -4, -1.5, breath=0.25),
    "monster": Preset("怪兽 / 巨人", -11, -5),
    "robot": Preset("机器人", 0, 0, effect="robot"),
    "whisper": Preset("耳语", 0, 1, effect="whisper"),
}


def warp_envelope(sp: np.ndarray, ratio: float) -> np.ndarray:
    """Stretch the spectral envelope along frequency (ratio>1 -> smaller vocal tract)."""
    if abs(ratio - 1.0) < 1e-3:
        return sp
    bins = sp.shape[1]
    src = np.arange(bins, dtype=np.float64) / ratio
    lo = np.clip(np.floor(src).astype(np.int64), 0, bins - 1)
    hi = np.clip(lo + 1, 0, bins - 1)
    frac = (src - lo)[None, :]
    out = sp[:, lo] * (1.0 - frac) + sp[:, hi] * frac
    if ratio < 1.0:  # bins beyond the source range: hold last value with mild decay
        edge = int(bins * ratio)
        out[:, edge:] = sp[:, -1:] * 0.5
    return np.ascontiguousarray(out)


class WorldEngine(VoiceEngine):
    id = "dsp_world"
    name = "WORLD 声码器 (本地 CPU)"
    kind = "local"
    backends = ("dsp",)
    realtime_capable = True

    def __init__(self, realtime_sr: int = 32000, offline_sr: int = 44100):
        self.realtime_sr = realtime_sr
        self.offline_sr = offline_sr

    def status(self):
        return True, "可用 (CPU，无需模型)"

    def voices(self):
        return [Voice("dsp", k, f"[声码器] {v.label}") for k, v in PRESETS.items()]

    def _convert(self, audio, sr, voice, p: ConvertParams):
        pre = PRESETS.get(voice.model, PRESETS["natural"])
        wsr = min(sr, self.realtime_sr if p.realtime else self.offline_sr)
        x = resample(audio, sr, wsr).astype(np.float64)
        if len(x) < wsr * 0.05:
            return audio, sr

        if p.f0_method == "harvest" and not p.realtime:
            f0, t = pw.harvest(x, wsr, f0_floor=60, f0_ceil=900, frame_period=FRAME_MS)
        else:
            f0, t = pw.dio(x, wsr, f0_floor=60, f0_ceil=900, frame_period=FRAME_MS)
            f0 = pw.stonemask(x, f0, t, wsr)
        sp = pw.cheaptrick(x, f0, t, wsr)
        ap = pw.d4c(x, f0, t, wsr)

        f0 = f0 * 2.0 ** ((pre.pitch + p.pitch) / 12.0)
        sp = warp_envelope(sp, 2.0 ** ((pre.formant + p.formant) / 12.0))
        if pre.effect == "robot":
            voiced = f0 > 0
            f0[voiced] = 110.0 * 2.0 ** (p.pitch / 12.0)
        elif pre.effect == "whisper":
            f0[:] = 0.0
            ap = np.ones_like(ap)
        if pre.breath > 0:
            ap = np.clip(ap + pre.breath * (1.0 - ap), 0.0, 1.0)

        y = pw.synthesize(f0, sp, ap, wsr, FRAME_MS)
        y = resample(y.astype(np.float32), wsr, sr)
        return fit_length(y, len(audio)), sr
