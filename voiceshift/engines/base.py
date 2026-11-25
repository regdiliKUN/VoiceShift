"""Engine contract. Every engine converts mono float32 audio -> mono float32 audio."""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass

import numpy as np


class EngineError(RuntimeError):
    """Raised for user-facing failures (missing model, bad key, network...)."""


@dataclass(frozen=True)
class Voice:
    backend: str        # dsp | rvc | elevenlabs
    model: str          # preset id / model file stem / cloud voice id
    label: str
    where: str = "local"  # local | cloud | both

    @property
    def key(self) -> str:
        return f"{self.backend}:{self.model}"


@dataclass
class ConvertParams:
    pitch: float = 0.0
    formant: float = 0.0
    speaker_id: int = 0
    f0_method: str = "dio"
    rms_mix: float = 0.5
    realtime: bool = False


class VoiceEngine(ABC):
    id: str = "base"
    name: str = "base"
    kind: str = "local"            # local | cloud
    backends: tuple[str, ...] = ()  # voice backends this engine can execute
    realtime_capable: bool = True
    max_segment_sec: float = 0.0    # >0: long audio is split into segments of this size

    @abstractmethod
    def status(self) -> tuple[bool, str]:
        """(available, human readable message)."""

    def voices(self) -> list[Voice]:
        return []

    def supports(self, voice: Voice) -> bool:
        return voice.backend in self.backends

    def warmup(self, voice: Voice) -> None:
        """Load models ahead of time so the first realtime block is not slow."""

    @abstractmethod
    def _convert(self, audio: np.ndarray, sr: int, voice: Voice, p: ConvertParams) -> tuple[np.ndarray, int]:
        ...

    def convert(self, audio: np.ndarray, sr: int, voice: Voice, p: ConvertParams,
                progress=None) -> tuple[np.ndarray, int]:
        seg = self.max_segment_sec
        if p.realtime or seg <= 0 or len(audio) <= seg * sr * 1.2:
            out = self._convert(audio, sr, voice, p)
            if progress:
                progress(1.0)
            return out
        return self._convert_long(audio, sr, voice, p, progress)

    def _convert_long(self, audio, sr, voice, p, progress):
        """Overlapping segments with equal-power crossfade, keeps GPU memory bounded."""
        from ..audio_utils import fade_curves, fit_length, resample

        seg, ov = int(self.max_segment_sec * sr), int(0.5 * sr)
        starts = list(range(0, len(audio), seg))
        out_chunks: list[np.ndarray] = []
        out_sr = sr
        tail = None
        for i, s in enumerate(starts):
            chunk = audio[max(0, s - ov): s + seg]
            y, out_sr = self._convert(chunk, sr, voice, p)
            y = fit_length(resample(y, out_sr, sr), len(chunk))
            lead = min(ov, s)  # samples of overlap at the front of this chunk
            if tail is not None and lead > 0:
                fin, fout = fade_curves(lead)
                y[:lead] = y[:lead] * fin + tail[-lead:] * fout
                out_chunks[-1] = out_chunks[-1][:-lead]
            out_chunks.append(y)
            tail = y
            if progress:
                progress((i + 1) / len(starts))
        return np.concatenate(out_chunks)[: len(audio)], sr
