"""Desktop shortcut (.lnk) creation. The shortcut's target is the exe inside the portable
package, so Explorer's "打开文件所在的位置" jumps straight to the package folder."""
from __future__ import annotations

import base64
import ctypes
import subprocess
import sys
from ctypes import wintypes
from pathlib import Path

from . import APP_NAME_CN

CSIDL_DESKTOPDIRECTORY = 0x10


def desktop_dir() -> Path:
    """Real desktop path (handles OneDrive / redirected desktops)."""
    buf = ctypes.create_unicode_buffer(wintypes.MAX_PATH)
    ctypes.windll.shell32.SHGetFolderPathW(None, CSIDL_DESKTOPDIRECTORY, None, 0, buf)
    return Path(buf.value)


def shortcut_path(name: str = APP_NAME_CN) -> Path:
    return desktop_dir() / f"{name}.lnk"


def launch_target() -> tuple[Path, str]:
    """(exe, arguments) for this installation; dev runs use pythonw + main.py."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable), ""
    root = Path(__file__).resolve().parent.parent
    pyw = Path(sys.executable).with_name("pythonw.exe")
    return pyw, f'"{root / "main.py"}"'


def _q(s: str | Path) -> str:
    return "'" + str(s).replace("'", "''") + "'"  # PowerShell single-quote escaping


def create_shortcut(target: Path | None = None, args: str | None = None, icon: Path | None = None,
                    name: str = APP_NAME_CN) -> Path:
    if target is None:
        target, args = launch_target()
    dev_root = Path(__file__).resolve().parent.parent
    packaged = not args  # packaged exe: no script argument
    if icon is None:
        icon = target if packaged else dev_root / "assets" / "icon.ico"
    lnk = shortcut_path(name)
    workdir = target.parent if packaged else dev_root
    ps = (
        f"$s=(New-Object -ComObject WScript.Shell).CreateShortcut({_q(lnk)});"
        f"$s.TargetPath={_q(target)};$s.Arguments={_q(args or '')};"
        f"$s.WorkingDirectory={_q(workdir)};$s.IconLocation={_q(f'{icon},0')};"
        f"$s.Description={_q('VoiceShift 声变 - AI 变声器')};$s.Save()"
    )
    enc = base64.b64encode(ps.encode("utf-16-le")).decode()
    subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-EncodedCommand", enc],
                   check=True, capture_output=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return lnk


def reveal_in_explorer(path: Path) -> None:
    if path.is_file():
        subprocess.Popen(["explorer", "/select,", str(path)])
    else:
        subprocess.Popen(["explorer", str(path)])
