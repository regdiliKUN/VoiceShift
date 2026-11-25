"""Locations of the portable package (exe dir when frozen, project root otherwise)."""
from __future__ import annotations

import sys
from pathlib import Path


def app_root() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def resource_path(rel: str) -> Path:
    """Read-only bundled resources (PyInstaller puts them under _MEIPASS)."""
    base = Path(getattr(sys, "_MEIPASS", app_root()))
    return base / rel


ROOT = app_root()
DATA_DIR = ROOT / "data"
MODELS_DIR = ROOT / "models"
RVC_DIR = MODELS_DIR / "rvc"
CONTENTVEC_DIR = MODELS_DIR / "contentvec"
OUTPUT_DIR = ROOT / "output"


def ensure_dirs() -> None:
    for d in (DATA_DIR, RVC_DIR, CONTENTVEC_DIR, OUTPUT_DIR):
        d.mkdir(parents=True, exist_ok=True)
