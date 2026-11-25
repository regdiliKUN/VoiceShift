"""Persistent settings stored as JSON inside the portable package."""
from __future__ import annotations

import json
import logging
from dataclasses import asdict, dataclass, field, fields

from .paths import DATA_DIR

log = logging.getLogger(__name__)
SETTINGS_FILE = DATA_DIR / "settings.json"


@dataclass
class Settings:
    # voice selection
    voice_backend: str = "dsp"          # dsp | rvc | elevenlabs
    voice_model: str = "female"         # preset id / model name / voice id
    pitch: float = 0.0                  # semitones
    formant: float = 0.0                # semitones of spectral-envelope shift
    speaker_id: int = 0
    f0_method: str = "dio"              # dio (fast) | harvest (quality)
    rms_mix: float = 0.5                # 0 = model loudness, 1 = follow input loudness

    # routing: local_first | cloud_first | local_only | cloud_only
    route_mode: str = "local_first"
    fallback: bool = True

    # realtime
    input_device: int | None = None
    output_device: int | None = None
    monitor_device: int | None = None
    monitor_enabled: bool = False
    block_ms: int = 300
    context_ms: int = 500
    crossfade_ms: int = 60
    threshold_db: float = -48.0
    output_gain_db: float = 0.0

    # cloud
    server_url: str = ""
    server_token: str = ""
    eleven_api_key: str = ""
    eleven_model: str = "eleven_multilingual_sts_v2"

    # misc
    shortcut_asked: bool = False
    extra: dict = field(default_factory=dict)

    @classmethod
    def load(cls) -> "Settings":
        try:
            raw = json.loads(SETTINGS_FILE.read_text("utf-8"))
        except FileNotFoundError:
            return cls()
        except Exception:  # corrupt file -> keep defaults, don't crash the app
            log.exception("settings file unreadable, using defaults")
            return cls()
        known = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in raw.items() if k in known})

    def save(self) -> None:
        SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = SETTINGS_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(asdict(self), ensure_ascii=False, indent=2), "utf-8")
        tmp.replace(SETTINGS_FILE)  # atomic on Windows/NTFS
