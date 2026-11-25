"""Hybrid compute router: decides per request whether a voice runs on this PC or in
the cloud, and fails over automatically.

route modes:
  local_first  - use local GPU/CPU; if unavailable or it errors -> cloud
  cloud_first  - use cloud; if offline / errors -> local
  local_only / cloud_only
In realtime, if the active engine keeps missing the latency budget the router demotes
it and promotes the other side (e.g. a laptop on battery -> cloud GPU)."""
from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass

from .engines import (ConvertParams, ElevenLabsEngine, EngineError, RvcOnnxEngine,
                      SelfHostedEngine, Voice, VoiceEngine, WorldEngine)

log = logging.getLogger(__name__)

MODES = {
    "local_first": "本地优先 (云端兜底)",
    "cloud_first": "云端优先 (本地兜底)",
    "local_only": "仅本地",
    "cloud_only": "仅云端",
}


@dataclass
class RouteStats:
    engine: str = "-"
    kind: str = "-"
    last_ms: float = 0.0
    avg_ms: float = 0.0
    failovers: int = 0
    last_error: str = ""


class HybridRouter:
    def __init__(self):
        self.world = WorldEngine()
        self.rvc = RvcOnnxEngine()
        self.server = SelfHostedEngine()
        self.eleven = ElevenLabsEngine()
        self.local: list[VoiceEngine] = [self.rvc, self.world]
        self.cloud: list[VoiceEngine] = [self.server, self.eleven]
        self.mode = "local_first"
        self.fallback = True
        self.stats = RouteStats()
        self._lock = threading.Lock()
        self._slow_strikes = 0
        self._demoted: set[str] = set()

    # ---------- catalogue ----------
    def voices(self) -> list[Voice]:
        """Merge local and cloud voice lists; the same RVC name on both sides -> 'both'."""
        merged: dict[str, Voice] = {}
        for eng in self.local + self.cloud:
            for v in eng.voices():
                old = merged.get(v.key)
                where = v.where if old is None or old.where == v.where else "both"
                merged[v.key] = Voice(v.backend, v.model, v.label, where)
        order = {"rvc": 0, "elevenlabs": 1, "dsp": 2}
        return sorted(merged.values(), key=lambda v: (order.get(v.backend, 9), v.label))

    # ---------- selection ----------
    def candidates(self, voice: Voice, realtime: bool) -> list[VoiceEngine]:
        local = [e for e in self.local if e.supports(voice)]
        cloud = [e for e in self.cloud if e.supports(voice)]
        if self.mode == "local_only":
            chain = local
        elif self.mode == "cloud_only":
            chain = cloud
        elif self.mode == "cloud_first":
            chain = cloud + (local if self.fallback else [])
        else:
            chain = local + (cloud if self.fallback else [])
        if realtime:
            chain = [e for e in chain if e.realtime_capable]
        return chain

    def _usable(self, eng: VoiceEngine, voice: Voice) -> bool:
        if eng is self.rvc:
            ok, _ = eng.status()
            return ok and any(f.stem == voice.model for f in eng.model_files())
        return eng.status()[0] if eng.kind == "cloud" else True

    def pick(self, voice: Voice, realtime: bool) -> VoiceEngine:
        for eng in self.candidates(voice, realtime):
            if self._usable(eng, voice):
                return eng
        raise EngineError(self._why_none(voice, realtime))

    def _why_none(self, voice: Voice, realtime: bool) -> str:
        if voice.backend == "elevenlabs" and realtime:
            return "ElevenLabs 仅支持文件转换，实时变声请选择 RVC 或声码器音色"
        if self.mode == "local_only" and voice.where == "cloud":
            return "该音色只在云端，当前为『仅本地』模式"
        if self.mode == "cloud_only" and voice.where == "local":
            return "该音色只在本地，当前为『仅云端』模式"
        return "没有可用的计算节点：请检查本地模型或云端连接"

    def reset_session(self):
        self._demoted.clear()
        self._slow_strikes = 0
        self.stats = RouteStats()

    # ---------- execution ----------
    def convert(self, audio, sr, voice: Voice, p: ConvertParams, budget_ms: float | None = None,
                progress=None, chain: list[VoiceEngine] | None = None):
        """`chain` lets the realtime loop resolve candidates once per session instead of
        once per block (candidate resolution may hit the network for cloud voice lists)."""
        if chain is None:
            chain = self.candidates(voice, p.realtime)
        chain = [e for e in chain if self._cheap_ok(e, voice)]
        # engines demoted for being too slow in this realtime session go to the back
        chain.sort(key=lambda e: e.id in self._demoted)
        if not chain:
            raise EngineError(self._why_none(voice, p.realtime))
        last_err: Exception | None = None
        for i, eng in enumerate(chain):
            t0 = time.perf_counter()
            try:
                out = eng.convert(audio, sr, voice, p, progress=progress)
            except EngineError as e:
                last_err = e
            except Exception as e:  # unexpected engine crash: log, keep failing over
                log.exception("engine %s crashed", eng.id)
                last_err = EngineError(f"{eng.name} 出错: {e}")
            else:
                self._record(eng, (time.perf_counter() - t0) * 1000, budget_ms, failed_over=i > 0)
                return out
            with self._lock:
                self.stats.last_error = str(last_err)
            if not self.fallback:
                break
        raise last_err or EngineError("转换失败")

    def _cheap_ok(self, eng: VoiceEngine, voice: Voice) -> bool:
        # avoid a network round trip per realtime block: only local file checks here
        if eng is self.rvc:
            return (eng.rvc_dir / f"{voice.model}.onnx").exists()
        if eng is self.server:
            return self.server.configured()
        if eng is self.eleven:
            return self.eleven.configured()
        return True

    def _record(self, eng: VoiceEngine, ms: float, budget_ms, failed_over: bool):
        with self._lock:
            s = self.stats
            if s.engine != eng.name:
                s.avg_ms = ms
            s.engine, s.kind, s.last_ms = eng.name, eng.kind, ms
            s.avg_ms = 0.8 * s.avg_ms + 0.2 * ms
            if failed_over:
                s.failovers += 1
            if budget_ms and self.mode in ("local_first", "cloud_first") and self.fallback:
                self._slow_strikes = self._slow_strikes + 1 if ms > budget_ms else 0
                if self._slow_strikes >= 8:   # ~2-3 s of consistent overrun
                    log.warning("%s too slow (%.0f ms > %.0f ms), demoting", eng.id, ms, budget_ms)
                    self._demoted.add(eng.id)
                    self._slow_strikes = 0
