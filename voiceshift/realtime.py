"""Low-latency realtime pipeline.

  mic ─► InputStream cb ─► queue ─► worker: [context | block] ─► router.convert ─►
  SOLA alignment + equal-power crossfade ─► FIFO ─► OutputStream cb ─► speakers / virtual cable
                                                 └► FIFO ─► monitor (headphones)

The audio callbacks never block or allocate much: all heavy work is on the worker thread.
Each block is converted together with `context` seconds of history so the model sees
enough left context; only the newest block is emitted. SOLA (synchronous overlap-add)
picks the splice offset with the best waveform continuity, which removes the clicks /
phase jumps you'd otherwise hear at block boundaries."""
from __future__ import annotations

import logging
import queue
import threading
import time
from dataclasses import dataclass
from typing import Callable

import numpy as np
import sounddevice as sd

from .audio_utils import (fade_curves, fit_length, peak_db, resample, rms_db, soft_limit,
                          sola_offset)
from .engines import ConvertParams, EngineError, Voice
from .router import HybridRouter

log = logging.getLogger(__name__)

# seconds of left context per voice backend (default: the configured context)
SHORT_CONTEXT = {"dsp": 0.12}


class Fifo:
    """Thread-safe float32 ring buffer. Reads never block: underrun -> zeros."""

    def __init__(self, capacity: int):
        self.buf = np.zeros(capacity, np.float32)
        self.r = self.w = self.size = 0
        self.lock = threading.Lock()
        self.underruns = self.overruns = 0

    def write(self, x: np.ndarray):
        with self.lock:
            cap = len(self.buf)
            n = len(x)
            if n >= cap:
                x, n = x[-cap:], cap
            overflow = self.size + n - cap
            if overflow > 0:  # drop the oldest audio: keep latency bounded (clock drift)
                self.r = (self.r + overflow) % cap
                self.size -= overflow
                self.overruns += 1
            first = min(n, cap - self.w)
            self.buf[self.w:self.w + first] = x[:first]
            self.buf[: n - first] = x[first:]
            self.w = (self.w + n) % cap
            self.size += n

    def read_into(self, out: np.ndarray):
        n = len(out)
        with self.lock:
            k = min(n, self.size)
            cap = len(self.buf)
            first = min(k, cap - self.r)
            out[:first] = self.buf[self.r:self.r + first]
            out[first:k] = self.buf[: k - first]
            self.r = (self.r + k) % cap
            self.size -= k
        if k < n:
            out[k:] = 0.0
            self.underruns += 1

    def clear(self):
        with self.lock:
            self.r = self.w = self.size = 0


@dataclass
class RtConfig:
    input_device: int | None
    output_device: int | None
    monitor_device: int | None = None
    block_ms: int = 300
    context_ms: int = 500
    crossfade_ms: int = 60
    threshold_db: float = -48.0
    gain_db: float = 0.0


@dataclass
class RtStats:
    in_db: float = -120.0
    out_db: float = -120.0
    proc_ms: float = 0.0
    latency_ms: float = 0.0
    engine: str = "-"
    kind: str = "-"
    sr: int = 0
    underruns: int = 0
    error: str = ""
    gated: bool = False


def _device_sr(dev: int | None, kind: str) -> int:
    info = sd.query_devices(dev, kind)
    for sr in (48000, 44100, int(info["default_samplerate"])):
        try:
            if kind == "input":
                sd.check_input_settings(dev, samplerate=sr, channels=1, dtype="float32")
            else:
                sd.check_output_settings(dev, samplerate=sr, channels=1, dtype="float32")
            return sr
        except Exception:
            continue
    return int(info["default_samplerate"])


class RealtimeStreamer:
    def __init__(self, router: HybridRouter, cfg: RtConfig,
                 params_fn: Callable[[], tuple[Voice, ConvertParams]]):
        self.router, self.cfg, self.params_fn = router, cfg, params_fn
        self.stats = RtStats()
        self.bypass = False
        self._running = threading.Event()
        self._in_q: queue.Queue[np.ndarray] = queue.Queue(maxsize=200)
        self._streams: list[sd.Stream] = []
        self._worker: threading.Thread | None = None

    # ---------- lifecycle ----------
    def start(self):
        c = self.cfg
        self.sr = _device_sr(c.input_device, "input")
        self.out_sr = _device_sr(c.output_device, "output")
        self.block = int(self.sr * c.block_ms / 1000)
        self.ctx = int(self.sr * c.context_ms / 1000)
        self.cf = int(self.sr * c.crossfade_ms / 1000)
        self.search = int(self.sr * 0.012)  # 12 ms SOLA search window
        self.stats = RtStats(sr=self.sr)
        self.router.reset_session()

        voice, _ = self.params_fn()
        self._prepare(voice)  # raises EngineError before any device is opened

        cap = self.out_sr * 2
        self.out_fifo = Fifo(cap)
        self.mon_fifo = Fifo(cap) if c.monitor_device is not None else None
        self._running.set()
        self._worker = threading.Thread(target=self._loop, name="rt-worker", daemon=True)
        self._worker.start()

        try:
            ins = sd.InputStream(device=c.input_device, samplerate=self.sr, channels=1,
                                 dtype="float32", blocksize=0, latency="low", callback=self._in_cb)
            outs = sd.OutputStream(device=c.output_device, samplerate=self.out_sr, channels=1,
                                   dtype="float32", blocksize=0, latency="low",
                                   callback=self._make_out_cb(self.out_fifo))
            self._streams = [ins, outs]
            if self.mon_fifo is not None:
                self.mon_sr = _device_sr(c.monitor_device, "output")
                self._streams.append(sd.OutputStream(
                    device=c.monitor_device, samplerate=self.mon_sr, channels=1, dtype="float32",
                    blocksize=0, latency="low", callback=self._make_out_cb(self.mon_fifo)))
            for s in self._streams:
                s.start()
        except Exception:
            self.stop()
            raise
        self._dev_latency_ms = sum(s.latency for s in self._streams[:2]) * 1000

    def stop(self):
        self._running.clear()
        for s in self._streams:
            try:
                s.stop()
                s.close()
            except Exception:
                pass
        self._streams = []
        if self._worker and self._worker.is_alive():
            self._worker.join(timeout=3)
        self._worker = None

    @property
    def running(self) -> bool:
        return self._running.is_set()

    def _prepare(self, voice: Voice):
        self._voice_key = voice.key
        self._chain = self.router.candidates(voice, realtime=True)
        eng = self.router.pick(voice, realtime=True)
        eng.warmup(voice)

    # ---------- audio callbacks (realtime thread: keep tiny) ----------
    def _in_cb(self, indata, frames, t, status):
        try:
            self._in_q.put_nowait(indata[:, 0].copy())
        except queue.Full:
            pass

    @staticmethod
    def _make_out_cb(fifo: Fifo):
        def cb(outdata, frames, t, status):
            fifo.read_into(outdata[:, 0])
        return cb

    # ---------- worker ----------
    def _loop(self):
        pending: list[np.ndarray] = []
        n_pending = 0
        hist = np.zeros(self.ctx + self.block + self.cf + self.search, np.float32)
        prev_tail: np.ndarray | None = None
        gain = 10 ** (self.cfg.gain_db / 20)
        budget = self.cfg.block_ms * 0.9
        while self._running.is_set():
            try:
                chunk = self._in_q.get(timeout=0.2)
            except queue.Empty:
                continue
            pending.append(chunk)
            n_pending += len(chunk)
            if n_pending < self.block:
                continue
            data = np.concatenate(pending)
            block, rest = data[: self.block], data[self.block:]
            pending, n_pending = ([rest], len(rest)) if len(rest) else ([], 0)

            hist = np.concatenate([hist[self.block:], block])
            t0 = time.perf_counter()
            out, prev_tail = self._process(hist, block, prev_tail, budget)
            proc = (time.perf_counter() - t0) * 1000

            out = soft_limit(out * gain) if gain != 1.0 else soft_limit(out)
            self._emit(out)
            st = self.stats
            st.in_db, st.out_db = peak_db(block), peak_db(out)
            st.proc_ms = 0.7 * st.proc_ms + 0.3 * proc if st.proc_ms else proc
            st.latency_ms = (self.cfg.block_ms + st.proc_ms + self.cfg.crossfade_ms
                             + getattr(self, "_dev_latency_ms", 0))
            st.underruns = self.out_fifo.underruns
            rs = self.router.stats
            st.engine, st.kind = rs.engine, rs.kind

    def _process(self, hist, block, prev_tail, budget):
        if self.bypass:
            self.stats.gated = False
            return block.copy(), None
        gated = rms_db(block) < self.cfg.threshold_db
        self.stats.gated = gated
        if gated:  # noise gate: don't let the model hallucinate on silence/noise
            out = np.zeros(self.block, np.float32)
            if prev_tail is not None:  # fade the previous tail out instead of cutting
                _, fout = fade_curves(len(prev_tail))
                out[: len(prev_tail)] = prev_tail * fout
            return out, None

        voice, params = self.params_fn()
        params.realtime = True
        try:
            if voice.key != self._voice_key:
                self._prepare(voice)
            # frame-local DSP needs little history; neural models get the full context
            extra = SHORT_CONTEXT.get(voice.backend)
            window = hist if extra is None else hist[-(self.block + self.cf + self.search
                                                       + int(self.sr * extra)):]
            y, ysr = self.router.convert(window, self.sr, voice, params, budget_ms=budget,
                                         chain=self._chain)
            self.stats.error = ""
        except EngineError as e:
            self.stats.error = str(e)
            return np.zeros(self.block, np.float32), None

        y = fit_length(resample(y, ysr, self.sr), len(window))
        seg = y[-(self.block + self.cf + self.search):]
        if prev_tail is None:
            off = self.search
            out = seg[off: off + self.block].copy()
        else:
            off = sola_offset(prev_tail, seg, self.search)
            fin, fout = fade_curves(self.cf)
            out = seg[off: off + self.block].copy()
            out[: self.cf] = out[: self.cf] * fin + prev_tail * fout
        return out, seg[off + self.block: off + self.block + self.cf].copy()

    def _emit(self, out: np.ndarray):
        self.out_fifo.write(resample(out, self.sr, self.out_sr))
        if self.mon_fifo is not None:
            self.mon_fifo.write(resample(out, self.sr, self.mon_sr))


def list_devices() -> tuple[list[tuple[int, str]], list[tuple[int, str]]]:
    """(inputs, outputs) as (index, label). Prefers MME + WASAPI, hides duplicates."""
    hostapis = sd.query_hostapis()
    wanted = {"MME", "Windows WASAPI", "Windows DirectSound"}
    ins, outs = [], []
    for i, d in enumerate(sd.query_devices()):
        api = hostapis[d["hostapi"]]["name"]
        if api not in wanted:
            continue
        tag = {"MME": "MME", "Windows WASAPI": "WASAPI", "Windows DirectSound": "DS"}[api]
        label = f"{d['name']}  ·  {tag}"
        if d["max_input_channels"] > 0:
            ins.append((i, label))
        if d["max_output_channels"] > 0:
            outs.append((i, label))
    return ins, outs


def default_devices() -> tuple[int | None, int | None]:
    try:
        i, o = sd.default.device
        return (i if i is not None and i >= 0 else None, o if o is not None and o >= 0 else None)
    except Exception:
        return None, None
