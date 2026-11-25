"""Renders every page of the main window to PNG (headless UI check, no desktop control)."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
out = Path(sys.argv[1] if len(sys.argv) > 1 else ROOT / "snapshots")
out.mkdir(parents=True, exist_ok=True)

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QFont

from voiceshift.gui.main_window import MainWindow
from voiceshift.gui.theme import QSS

app = QApplication(sys.argv)
app.setFont(QFont("Microsoft YaHei UI", 10))
app.setStyleSheet(QSS)
w = MainWindow()
w.show()


def shoot(i=0):
    if i >= w.stack.count():
        app.quit()
        return
    w.nav.setCurrentRow(i)
    QTimer.singleShot(400, lambda: (w.grab().save(str(out / f"page{i}.png")), shoot(i + 1)))


QTimer.singleShot(2500, shoot)
app.exec()
print("saved to", out)
