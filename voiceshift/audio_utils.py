"""Small, allocation-conscious DSP helpers shared by engines and the realtime loop."""
from __future__ import annotations

import io
from functools import lru_cache
from math import gcd

import numpy as np
import soundfile as sf
from scipy.signal import resample_poly


def to_mono(x: np.ndarray) -> np.ndarray:
    x = np.asarray(x, dtype=np.float32)
    return x.mean(axis=1) if x.ndim == 2 else x


def resample(x: np.ndarray, sr_in: int, sr_out: int) -> np.ndarray:
    if sr_in == sr_out or len(x) == 0:
        return x.astype(np.float32, copy=False)
    g = gcd(int(sr_in), int(sr_out))
    return resample_poly(x, sr_out // g, sr_in // g).astype(np.float32)


def fit_length(x: np.ndarray, n: int) -> np.ndarray:
    if len(x) == n:
        return x
    if len(x) > n:
        return x[:n]
    return np.pad(x, (0, n - len(x)))


def rms_db(x: np.ndarray) -> float:
    if len(x) == 0:
        return -120.0
    r = float(np.sqrt(np.mean(np.square(x, dtype=np.float32))))
    return 20.0 * np.log10(max(r, 1e-6))


def peak_db(x: np.ndarray) -> float:
    if len(x) == 0:
        return -120.0
    return 20.0 * np.log10(max(float(np.max(np.abs(x))), 1e-6))


@lru_cache(maxsize=16)
def fade_curves(n: int) -> tuple[np.ndarray, np.ndarray]:
    """Equal-power fade-in / fade-out windows (cached; they are reused every block)."""
    t = np.linspace(0.0, np.pi / 2, n, dtype=np.float32)
    fin = np.sin(t) ** 2
    return fin, 1.0 - fin


def sola_offset(prev_tail: np.ndarray, seg: np.ndarray, search: int) -> int:
    """Offset in [0, search] where `seg` best continues `prev_tail` (normalised xcorr)."""
    n = len(prev_tail)
    if search <= 0 or n == 0:
        return 0
    window = seg[: n + search]
    # cross-correlation at every candidate offset, normalised by the window energy
    num = np.correlate(window, prev_tail, mode="valid")[: search + 1]
    energy = np.convolve(np.square(window), np.ones(n, dtype=np.float32), mode="valid")[: search + 1]
    score = num / np.sqrt(energy + 1e-8)
    return int(np.argmax(score))


def match_rms(out: np.ndarray, ref: np.ndarray, rate: float, hop: int = 480) -> np.ndarray:
    """Blend output loudness envelope toward reference envelope (rate 0..1)."""
    if rate <= 0 or len(out) < hop * 2 or len(ref) == 0:
        return out
    ref = fit_length(ref, len(out))

    def env(x: np.ndarray) -> np.ndarray:
        frames = len(x) // hop
        e = np.sqrt(np.mean(x[: frames * hop].reshape(frames, hop) ** 2, axis=1) + 1e-8)
        return np.interp(np.arange(len(x)), np.arange(frames) * hop + hop / 2, e).astype(np.float32)

    e_out, e_ref = env(out), env(ref)
    gain = np.power(e_ref / np.maximum(e_out, 1e-4), rate)
    return (out * np.clip(gain, 0.0, 4.0)).astype(np.float32)


def soft_limit(x: np.ndarray, knee: float = 0.8) -> np.ndarray:
    """Bit-exact below `knee`, smooth tanh saturation above it (never exceeds 1.0).
    Only samples over the knee are touched, so quiet passages keep unity gain."""
    a = np.abs(x)
    over = a > knee
    if not over.any():
        return x
    y = x.copy()
    r = 1.0 - knee
    y[over] = np.sign(x[over]) * (knee + r * np.tanh((a[over] - knee) / r))
    return y


# ---------- wav <-> bytes (cloud transport) ----------

def wav_bytes(x: np.ndarray, sr: int) -> bytes:
    buf = io.BytesIO()
    sf.write(buf, np.clip(x, -1, 1), sr, format="WAV", subtype="PCM_16")
    return buf.getvalue()


def read_wav_bytes(data: bytes) -> tuple[np.ndarray, int]:
    x, sr = sf.read(io.BytesIO(data), dtype="float32", always_2d=False)
    return to_mono(x), int(sr)


def load_audio(path: str) -> tuple[np.ndarray, int]:
    x, sr = sf.read(path, dtype="float32", always_2d=False)
    return to_mono(x), int(sr)
