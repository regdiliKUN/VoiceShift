from __future__ import annotations

from typing import Callable

from PySide6.QtCore import QObject, QRectF, QRunnable, Qt, QThreadPool, Signal
from PySide6.QtGui import QColor, QLinearGradient, QPainter
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QSlider, QVBoxLayout, QWidget)

from . import theme


def card(title: str | None = None) -> tuple[QFrame, QVBoxLayout]:
    f = QFrame()
    f.setObjectName("card")
    lay = QVBoxLayout(f)
    lay.setContentsMargins(18, 16, 18, 16)
    lay.setSpacing(10)
    if title:
        t = QLabel(title)
        t.setObjectName("h2")
        lay.addWidget(t)
    return f, lay


def muted(text: str, wrap: bool = True) -> QLabel:
    lb = QLabel(text)
    lb.setObjectName("muted")
    lb.setWordWrap(wrap)
    return lb


class LevelMeter(QWidget):
    """Horizontal dB meter (-60..0 dBFS) with peak hold."""

    def __init__(self, label: str):
        super().__init__()
        self.label = label
        self.db = -120.0
        self.peak = -120.0
        self.setMinimumHeight(26)

    def set_db(self, db: float):
        self.db = 0.6 * self.db + 0.4 * db if db < self.db else db  # fast attack, slow release
        self.peak = max(self.peak - 0.6, self.db)
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        lw = 34
        p.setPen(QColor(theme.MUTED))
        p.drawText(QRectF(0, 0, lw, h), Qt.AlignVCenter | Qt.AlignLeft, self.label)
        r = QRectF(lw, h / 2 - 5, w - lw - 2, 10)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#232836"))
        p.drawRoundedRect(r, 5, 5)
        frac = min(max((self.db + 60) / 60, 0), 1)
        if frac > 0:
            g = QLinearGradient(r.left(), 0, r.right(), 0)
            g.setColorAt(0, QColor(theme.ACCENT2))
            g.setColorAt(0.7, QColor(theme.ACCENT))
            g.setColorAt(1, QColor("#F43F5E"))
            p.setBrush(g)
            p.drawRoundedRect(QRectF(r.left(), r.top(), r.width() * frac, r.height()), 5, 5)
        pk = min(max((self.peak + 60) / 60, 0), 1)
        if pk > 0.01:
            p.setBrush(QColor("white"))
            p.drawRect(QRectF(r.left() + r.width() * pk - 1.5, r.top() - 2, 3, r.height() + 4))


class LabeledSlider(QWidget):
    """Slider with title and live value; `scale` maps int ticks to float values."""
    valueChanged = Signal(float)

    def __init__(self, title: str, lo: float, hi: float, value: float, scale: float = 1.0,
                 fmt: str = "{:+.0f}", tip: str = ""):
        super().__init__()
        self.scale, self.fmt = scale, fmt
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        top = QHBoxLayout()
        self.title = QLabel(title)
        self.val = QLabel()
        self.val.setObjectName("muted")
        top.addWidget(self.title)
        top.addStretch()
        top.addWidget(self.val)
        lay.addLayout(top)
        self.s = QSlider(Qt.Horizontal)
        self.s.setRange(int(lo / scale), int(hi / scale))
        self.s.valueChanged.connect(self._changed)
        lay.addWidget(self.s)
        if tip:
            self.setToolTip(tip)
        self.set_value(value)

    def _changed(self, v: int):
        self.val.setText(self.fmt.format(v * self.scale))
        self.valueChanged.emit(v * self.scale)

    def set_value(self, v: float):
        self.s.blockSignals(True)
        self.s.setValue(round(v / self.scale))
        self.s.blockSignals(False)
        self.val.setText(self.fmt.format(self.value()))

    def value(self) -> float:
        return self.s.value() * self.scale


class StatusDot(QLabel):
    def set(self, ok: bool | None, text: str):
        color = theme.OK if ok else (theme.MUTED if ok is None else theme.WARN)
        self.setText(f'<span style="color:{color}">●</span> {text}')


# ---------- background jobs ----------

class _Signals(QObject):
    done = Signal(object)
    failed = Signal(str)
    progress = Signal(float)


class Job(QRunnable):
    """Run fn in the global thread pool; callbacks are delivered on the GUI thread."""

    def __init__(self, fn: Callable, *args, with_progress: bool = False):
        super().__init__()
        self.fn, self.args, self.with_progress = fn, args, with_progress
        self.signals = _Signals()

    def run(self):
        try:
            if self.with_progress:
                res = self.fn(*self.args, progress=self.signals.progress.emit)
            else:
                res = self.fn(*self.args)
        except Exception as e:  # noqa: BLE001 - surfaced to the user
            import logging
            logging.getLogger(__name__).exception("background job failed")
            self.signals.failed.emit(str(e) or e.__class__.__name__)
        else:
            self.signals.done.emit(res)


_ALIVE: set[Job] = set()  # keep Python wrappers (and their signal objects) alive until finished


def run_bg(fn, *args, on_done=None, on_error=None, on_progress=None) -> Job:
    job = Job(fn, *args, with_progress=on_progress is not None)
    job.setAutoDelete(False)
    _ALIVE.add(job)
    job.signals.done.connect(lambda _: _ALIVE.discard(job))
    job.signals.failed.connect(lambda _: _ALIVE.discard(job))
    if on_done:
        job.signals.done.connect(on_done)
    if on_error:
        job.signals.failed.connect(on_error)
    if on_progress:
        job.signals.progress.connect(on_progress)
    QThreadPool.globalInstance().start(job)
    return job
