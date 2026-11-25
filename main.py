"""VoiceShift 声变 - entry point (native Qt window, no browser)."""
import ctypes
import logging
import sys
import traceback
from logging.handlers import RotatingFileHandler


def _setup_logging():
    from voiceshift.paths import DATA_DIR, ensure_dirs
    ensure_dirs()
    h = RotatingFileHandler(DATA_DIR / "voiceshift.log", maxBytes=2_000_000, backupCount=2, encoding="utf-8")
    logging.basicConfig(level=logging.INFO, handlers=[h],
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")


def _selftest() -> int:
    """`VoiceShift.exe --selftest`: verifies the frozen package's native deps load and run."""
    import numpy as np
    from voiceshift.engines import ConvertParams, Voice, WorldEngine
    from voiceshift.engines.rvc_onnx import _providers
    from voiceshift.paths import DATA_DIR
    from voiceshift.realtime import list_devices
    t = np.arange(48000) / 48000
    x = (0.3 * np.sin(2 * np.pi * 150 * t)).astype(np.float32)
    y, _ = WorldEngine().convert(x, 48000, Voice("dsp", "female", ""), ConvertParams())
    ins, outs = list_devices()
    report = (f"world ok {len(y)} samples\nonnx providers {_providers()}\n"
              f"devices in={len(ins)} out={len(outs)}\n")
    (DATA_DIR / "selftest.txt").write_text(report, "utf-8")
    return 0


def main():
    _setup_logging()
    if "--selftest" in sys.argv:
        sys.exit(_selftest())
    # own taskbar identity -> taskbar shows our icon instead of python's
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("VoiceShift.Desktop.1")
    except Exception:
        pass

    from PySide6.QtGui import QFont, QIcon
    from PySide6.QtWidgets import QApplication, QMessageBox

    from voiceshift.gui.main_window import MainWindow
    from voiceshift.gui.theme import QSS
    from voiceshift.paths import resource_path

    app = QApplication(sys.argv)
    app.setApplicationName("VoiceShift")
    app.setWindowIcon(QIcon(str(resource_path("assets/icon.ico"))))
    app.setFont(QFont("Microsoft YaHei UI", 10))
    app.setStyleSheet(QSS)

    def excepthook(t, v, tb):
        logging.getLogger("crash").error("".join(traceback.format_exception(t, v, tb)))
        QMessageBox.critical(None, "VoiceShift 出错", f"{t.__name__}: {v}\n\n详情见 data/voiceshift.log")
    sys.excepthook = excepthook

    win = MainWindow()
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
