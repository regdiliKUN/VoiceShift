"""Run:  .venv\\Scripts\\python tests\\test_core.py"""
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import numpy as np
import pyworld as pw

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

import make_dummy_models  # noqa: E402
from voiceshift.audio_utils import read_wav_bytes, wav_bytes  # noqa: E402
from voiceshift.engines import ConvertParams, EngineError, RvcOnnxEngine, Voice  # noqa: E402
from voiceshift.realtime import Fifo, RealtimeStreamer, RtConfig  # noqa: E402
from voiceshift.router import HybridRouter  # noqa: E402

SR = 48000


def voiced(sec=2.0, f0=120.0, sr=SR):
    t = np.arange(int(sec * sr)) / sr
    x = sum(np.sin(2 * np.pi * f0 * k * t) / k for k in range(1, 25))
    return (0.3 * x / np.max(np.abs(x))).astype(np.float32)


def median_f0(x, sr):
    f0, _ = pw.dio(x.astype(np.float64), sr)
    f0 = f0[f0 > 0]
    return float(np.median(f0)) if len(f0) else 0.0


def test_world_pitch_and_formant():
    r = HybridRouter()
    x = voiced()
    y, sr = r.world.convert(x, SR, Voice("dsp", "female", ""), ConvertParams())
    assert sr == SR and len(y) == len(x)
    got = median_f0(y, sr)
    want = 120 * 2 ** (8 / 12)
    assert abs(got - want) / want < 0.05, (got, want)


def test_rvc_and_long_audio(tmp: Path):
    eng = RvcOnnxEngine(tmp / "rvc", tmp / "contentvec")
    ok, msg = eng.status()
    assert ok, msg
    v = Voice("rvc", "TestVoice", "")
    y, sr = eng.convert(voiced(3.0), SR, v, ConvertParams(pitch=12))
    assert sr == 40000, sr
    assert abs(len(y) - 3 * 40000) < 10
    print("   provider:", eng.provider_of(v))
    x = voiced(47.0)
    done = []
    y, sr = eng.convert(x, SR, v, ConvertParams(), progress=done.append)
    assert sr == SR and len(y) == len(x) and done[-1] == 1.0 and len(done) == 3, (len(y), done)
    assert np.all(np.isfinite(y))


class _Stub(BaseHTTPRequestHandler):
    """Minimal stand-in for server/server.py: echoes audio back at 40 kHz."""
    def log_message(self, *a):
        pass

    def _json(self, body):
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body.encode())

    def do_GET(self):
        if self.headers.get("Authorization") != "Bearer tok":
            self.send_response(401); self.end_headers(); return
        if self.path == "/v1/health":
            self._json('{"status":"ok","device":"stub","models":["CloudOnly"]}')
        else:
            self._json('{"models":["CloudOnly"]}')

    def do_POST(self):
        n = int(self.headers["Content-Length"])
        body = self.rfile.read(n)
        start = body.index(b"RIFF")
        x, sr = read_wav_bytes(body[start:])
        from voiceshift.audio_utils import resample
        out = wav_bytes(resample(x, sr, 40000), 40000)
        self.send_response(200)
        self.send_header("Content-Type", "audio/wav")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)


def test_router_failover(tmp: Path):
    srv = HTTPServer(("127.0.0.1", 0), _Stub)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    r = HybridRouter()
    r.rvc = RvcOnnxEngine(tmp / "rvc", tmp / "contentvec")
    r.local = [r.rvc, r.world]
    r.server.configure(f"http://127.0.0.1:{srv.server_port}", "tok")
    keys = {v.key: v for v in r.voices()}
    assert "rvc:CloudOnly" in keys and keys["rvc:CloudOnly"].where == "cloud"
    assert keys["rvc:TestVoice"].where == "local"

    cloud_voice = keys["rvc:CloudOnly"]
    assert r.pick(cloud_voice, realtime=True) is r.server       # local lacks it -> cloud
    y, sr = r.convert(voiced(1.0), SR, cloud_voice, ConvertParams())
    assert sr == 40000 and r.stats.kind == "cloud"

    r.mode = "local_only"
    try:
        r.pick(cloud_voice, realtime=True)
        raise AssertionError("expected EngineError")
    except EngineError as e:
        assert "仅本地" in str(e)

    r.mode = "cloud_first"                                        # cloud dsp works too
    y, _ = r.convert(voiced(1.0), SR, Voice("dsp", "female", ""), ConvertParams())
    assert r.stats.kind == "cloud"
    r.server.configure("http://127.0.0.1:9", "tok")              # cloud dies -> local
    y, _ = r.convert(voiced(1.0), SR, Voice("dsp", "female", ""), ConvertParams())
    assert r.stats.kind == "local" and r.stats.failovers >= 1
    srv.shutdown()


def test_fifo():
    f = Fifo(10)
    f.write(np.arange(8, dtype=np.float32))
    f.write(np.arange(8, 12, dtype=np.float32))   # overflow drops oldest 2
    out = np.empty(12, np.float32)
    f.read_into(out)
    assert list(out[:10]) == list(range(2, 12)) and not out[10:].any()


def _offline_streamer(router, voice, block_ms=300):
    st = RealtimeStreamer(router, RtConfig(None, None, block_ms=block_ms),
                          lambda: (voice, ConvertParams()))
    st.sr = st.out_sr = SR
    st.block = int(SR * block_ms / 1000)
    st.ctx, st.cf, st.search = int(SR * 0.5), int(SR * 0.06), int(SR * 0.012)
    st._prepare(voice)
    return st


def test_realtime_blocks(tmp: Path):
    r = HybridRouter()
    r.rvc = RvcOnnxEngine(tmp / "rvc", tmp / "contentvec")
    r.local = [r.rvc, r.world]
    for voice in (Voice("dsp", "female", ""), Voice("rvc", "TestVoice", "")):
        st = _offline_streamer(r, voice)
        x = voiced(4.0)
        hist = np.zeros(st.ctx + st.block + st.cf + st.search, np.float32)
        tail, outs, times = None, [], []
        for i in range(0, len(x) - st.block + 1, st.block):
            blk = x[i:i + st.block]
            hist = np.concatenate([hist[st.block:], blk])
            t0 = time.perf_counter()
            o, tail = st._process(hist, blk, tail, 270)
            times.append((time.perf_counter() - t0) * 1000)
            assert len(o) == st.block
            outs.append(o)
        y = np.concatenate(outs)
        jumps = np.max(np.abs(np.diff(y)))
        print(f"   {voice.backend}: per-block {np.median(times[1:]):.1f} ms "
              f"(block 300 ms), max sample jump {jumps:.3f}")
        assert np.median(times[1:]) < 270


def main():
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        (tmp / "rvc").mkdir()
        (tmp / "contentvec").mkdir()
        make_dummy_models.contentvec(tmp / "contentvec" / "vec-768-layer-12.onnx")
        make_dummy_models.rvc(tmp / "rvc" / "TestVoice.onnx")
        tests = [test_world_pitch_and_formant, test_fifo,
                 lambda: test_rvc_and_long_audio(tmp), lambda: test_router_failover(tmp),
                 lambda: test_realtime_blocks(tmp)]
        names = ["world", "fifo", "rvc", "router", "realtime"]
        failed = 0
        for name, t in zip(names, tests):
            try:
                t()
                print(f"PASS {name}")
            except Exception as e:
                failed += 1
                import traceback
                traceback.print_exc()
                print(f"FAIL {name}: {e}")
        print("ALL PASSED" if not failed else f"{failed} FAILED")
        return failed


if __name__ == "__main__":
    sys.exit(main())
