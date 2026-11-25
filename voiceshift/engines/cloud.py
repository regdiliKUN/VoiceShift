"""Cloud engines.

* SelfHostedEngine  - talks to `server/server.py` running on your own cloud GPU
                      (AutoDL / RunPod / 阿里云 ...). Same RVC models as local, so the
                      router can move a voice between your PC and the cloud transparently.
* ElevenLabsEngine  - commercial Speech-to-Speech API (high quality voice replacement
                      with their voice library / your cloned voice; file mode only)."""
from __future__ import annotations

import logging
import threading
import time

import numpy as np
import requests

from ..audio_utils import read_wav_bytes, resample, wav_bytes
from .base import ConvertParams, EngineError, Voice, VoiceEngine

log = logging.getLogger(__name__)


class _HttpEngine(VoiceEngine):
    kind = "cloud"
    cache_ttl = 60.0

    def __init__(self):
        self._http = requests.Session()      # keep-alive: crucial for realtime chunks
        self._voices: list[Voice] = []
        self._voices_at = 0.0
        self._lock = threading.Lock()

    def _get(self, url, **kw):
        try:
            r = self._http.get(url, timeout=kw.pop("timeout", 8), **kw)
        except requests.RequestException as e:
            raise EngineError(f"网络错误: {e.__class__.__name__}") from e
        self._raise_for(r)
        return r

    def _post(self, url, timeout, **kw):
        try:
            r = self._http.post(url, timeout=timeout, **kw)
        except requests.Timeout as e:
            raise EngineError("云端请求超时") from e
        except requests.RequestException as e:
            raise EngineError(f"网络错误: {e.__class__.__name__}") from e
        self._raise_for(r)
        return r

    @staticmethod
    def _raise_for(r: requests.Response):
        if r.status_code in (401, 403):
            raise EngineError("云端鉴权失败，请检查密钥 / Token")
        if r.status_code >= 400:
            try:
                detail = r.json().get("detail")
            except Exception:
                detail = r.text[:200]
            raise EngineError(f"云端返回错误 {r.status_code}: {detail}")

    def voices(self):
        if time.monotonic() - self._voices_at < self.cache_ttl:
            return self._voices
        with self._lock:
            try:
                self._voices = self._fetch_voices() if self.configured() else []
            except EngineError as e:
                log.info("voice list unavailable: %s", e)
                self._voices = []
            self._voices_at = time.monotonic()
        return self._voices

    def invalidate(self):
        self._voices_at = 0.0

    def configured(self) -> bool:
        return False

    def _fetch_voices(self) -> list[Voice]:
        return []


class SelfHostedEngine(_HttpEngine):
    id = "cloud_server"
    name = "自建云端 GPU 服务器"
    backends = ("rvc", "dsp")
    realtime_capable = True

    def __init__(self, url: str = "", token: str = ""):
        super().__init__()
        self.configure(url, token)

    def configure(self, url: str, token: str):
        self.url = url.strip().rstrip("/")
        self._http.headers.pop("Authorization", None)
        if token:
            self._http.headers["Authorization"] = f"Bearer {token.strip()}"
        self.invalidate()

    def configured(self):
        return bool(self.url)

    def health(self) -> dict:
        if not self.url:
            raise EngineError("未配置服务器地址")
        return self._get(f"{self.url}/v1/health", timeout=5).json()

    def status(self):
        if not self.url:
            return False, "未配置服务器地址"
        try:
            h = self.health()
        except EngineError as e:
            return False, str(e)
        return True, f"在线 · {h.get('device', '?')} · {len(h.get('models', []))} 个音色"

    def _fetch_voices(self):
        data = self._get(f"{self.url}/v1/models").json()
        return [Voice("rvc", m, f"[AI 音色] {m}", "cloud") for m in data.get("models", [])]

    def supports(self, voice):
        if voice.backend == "dsp":
            return True
        return voice.backend == "rvc" and any(v.model == voice.model for v in self.voices())

    def _convert(self, audio, sr, voice, p: ConvertParams):
        # 16 kHz upload is enough for content+F0 and quarters the bandwidth vs 48 kHz
        up_sr = 16000 if voice.backend == "rvc" else min(sr, 32000)
        data = {
            "backend": voice.backend, "model": voice.model, "pitch": p.pitch,
            "formant": p.formant, "speaker_id": p.speaker_id,
            "f0_method": "dio" if p.realtime else p.f0_method,
            "rms_mix": p.rms_mix, "realtime": int(p.realtime),
        }
        files = {"audio": ("in.wav", wav_bytes(resample(audio, sr, up_sr), up_sr), "audio/wav")}
        r = self._post(f"{self.url}/v1/convert", timeout=10 if p.realtime else 600,
                       data=data, files=files)
        return read_wav_bytes(r.content)


class ElevenLabsEngine(_HttpEngine):
    id = "elevenlabs"
    name = "ElevenLabs 语音转换 (云端)"
    backends = ("elevenlabs",)
    realtime_capable = False
    max_segment_sec = 120.0
    API = "https://api.elevenlabs.io/v1"
    OUT_SR = 24000

    def __init__(self, api_key: str = "", model_id: str = "eleven_multilingual_sts_v2"):
        super().__init__()
        self.configure(api_key, model_id)

    def configure(self, api_key: str, model_id: str = "eleven_multilingual_sts_v2"):
        self.api_key = api_key.strip()
        self.model_id = model_id or "eleven_multilingual_sts_v2"
        self._http.headers["xi-api-key"] = self.api_key
        self.invalidate()

    def configured(self):
        return bool(self.api_key)

    def status(self):
        if not self.api_key:
            return False, "未填写 API Key"
        try:
            n = len(self._fetch_voices())
        except EngineError as e:
            return False, str(e)
        return True, f"已连接 · {n} 个可用声音"

    def _fetch_voices(self):
        data = self._get(f"{self.API}/voices").json()
        return [Voice("elevenlabs", v["voice_id"], f"[ElevenLabs] {v.get('name', v['voice_id'])}", "cloud")
                for v in data.get("voices", [])]

    def supports(self, voice):
        return voice.backend == "elevenlabs" and self.configured()

    def _convert(self, audio, sr, voice, p):
        files = {"audio": ("in.wav", wav_bytes(resample(audio, sr, 22050), 22050), "audio/wav")}
        r = self._post(
            f"{self.API}/speech-to-speech/{voice.model}",
            params={"output_format": f"pcm_{self.OUT_SR}"},
            data={"model_id": self.model_id, "remove_background_noise": "false"},
            files=files, timeout=300,
        )
        pcm = np.frombuffer(r.content, dtype="<i2").astype(np.float32) / 32768.0
        return pcm, self.OUT_SR
