from __future__ import annotations

import logging
import os
import shutil
import time
from pathlib import Path

import numpy as np
from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices, QIcon, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QFileDialog, QFormLayout,
                               QFrame, QGridLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
                               QListWidget, QListWidgetItem, QMainWindow, QMessageBox, QProgressBar,
                               QPushButton, QScrollArea, QSpinBox, QStackedWidget, QTableWidget,
                               QTableWidgetItem, QVBoxLayout, QWidget)

from .. import APP_NAME_CN, __version__
from ..audio_utils import load_audio
from ..config import Settings
from ..engines import ConvertParams, EngineError, Voice
from ..paths import CONTENTVEC_DIR, OUTPUT_DIR, ROOT, RVC_DIR, resource_path
from ..realtime import RealtimeStreamer, RtConfig, default_devices, list_devices
from ..router import MODES, HybridRouter
from .. import shortcut
from .widgets import LabeledSlider, LevelMeter, StatusDot, card, muted, run_bg

log = logging.getLogger(__name__)
WHERE = {"local": "本地", "cloud": "云端", "both": "本地+云端"}


def scroll_page(inner: QWidget) -> QScrollArea:
    sa = QScrollArea()
    sa.setWidgetResizable(True)
    inner.setObjectName("page")
    sa.setWidget(inner)
    return sa


class VoicePanel(QWidget):
    """Voice picker + conversion parameters. Two instances (live / file) share Settings."""

    def __init__(self, win: "MainWindow"):
        super().__init__()
        self.win, self.s = win, win.settings
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        row = QHBoxLayout()
        self.combo = QComboBox()
        self.combo.setMinimumWidth(280)
        self.combo.currentIndexChanged.connect(self._pick)
        refresh = QPushButton("刷新")
        refresh.setToolTip("重新扫描本地模型并拉取云端音色列表")
        refresh.clicked.connect(win.refresh_voices)
        row.addWidget(QLabel("目标音色"))
        row.addWidget(self.combo, 1)
        row.addWidget(refresh)
        lay.addLayout(row)
        self.where = muted("")
        lay.addWidget(self.where)

        grid = QGridLayout()
        grid.setHorizontalSpacing(24)
        self.pitch = LabeledSlider("音调 (半音)", -24, 24, self.s.pitch,
                                   tip="男→女一般 +8~+12，女→男 -8~-12；AI 音色按目标人声音域调")
        self.formant = LabeledSlider("共振峰 / 声道 (半音)", -12, 12, self.s.formant, 0.5, "{:+.1f}",
                                     tip="仅声码器音色：改变声音『体型』，正值更年轻/更细，负值更厚重")
        self.rms = LabeledSlider("响度跟随", 0, 100, self.s.rms_mix * 100, 1, "{:.0f}%",
                                 tip="AI 音色输出音量跟随你说话的轻重")
        self.pitch.valueChanged.connect(lambda v: self._set("pitch", v))
        self.formant.valueChanged.connect(lambda v: self._set("formant", v))
        self.rms.valueChanged.connect(lambda v: self._set("rms_mix", v / 100))
        grid.addWidget(self.pitch, 0, 0)
        grid.addWidget(self.formant, 0, 1)
        grid.addWidget(self.rms, 1, 0)
        f0box = QHBoxLayout()
        self.f0 = QComboBox()
        self.f0.addItem("DIO (快速)", "dio")
        self.f0.addItem("Harvest (高质量，仅文件)", "harvest")
        self.f0.setCurrentIndex(1 if self.s.f0_method == "harvest" else 0)
        self.f0.currentIndexChanged.connect(lambda _: self._set("f0_method", self.f0.currentData()))
        self.sid = QSpinBox()
        self.sid.setRange(0, 255)
        self.sid.setValue(self.s.speaker_id)
        self.sid.setToolTip("多说话人模型的说话人编号，单人模型保持 0")
        self.sid.valueChanged.connect(lambda v: self._set("speaker_id", v))
        f0box.addWidget(QLabel("音高算法"))
        f0box.addWidget(self.f0, 1)
        f0box.addWidget(QLabel("说话人 ID"))
        f0box.addWidget(self.sid)
        w = QWidget()
        w.setLayout(f0box)
        grid.addWidget(w, 1, 1)
        lay.addLayout(grid)

    def _set(self, k, v):
        setattr(self.s, k, v)
        self.win.panel_changed(self)

    def _pick(self, i):
        v: Voice | None = self.combo.itemData(i)
        if v is None:
            return
        self.s.voice_backend, self.s.voice_model = v.backend, v.model
        self._where(v)
        self.win.panel_changed(self)

    def _where(self, v: Voice):
        hint = {"dsp": "传统声码器变声：音调与共振峰独立可调，CPU 即可实时",
                "rvc": "AI 音色替换：把你的声音换成模型里这个人的音色",
                "elevenlabs": "ElevenLabs 云端换声：效果最好，仅支持文件转换"}[v.backend]
        self.where.setText(f"运行位置：{WHERE[v.where]}  ·  {hint}")
        self.formant.setEnabled(v.backend == "dsp")

    def set_voices(self, voices: list[Voice]):
        self.combo.blockSignals(True)
        self.combo.clear()
        sel = 0
        for i, v in enumerate(voices):
            tag = "" if v.where == "local" else f"  ({WHERE[v.where]})"
            self.combo.addItem(v.label + tag, v)
            if v.backend == self.s.voice_backend and v.model == self.s.voice_model:
                sel = i
        self.combo.setCurrentIndex(sel)
        self.combo.blockSignals(False)
        if voices:
            self._pick(sel)

    def sync(self):
        """Reflect Settings changes made by the other panel."""
        for i in range(self.combo.count()):
            v = self.combo.itemData(i)
            if v.backend == self.s.voice_backend and v.model == self.s.voice_model:
                self.combo.blockSignals(True)
                self.combo.setCurrentIndex(i)
                self.combo.blockSignals(False)
                self._where(v)
        self.pitch.set_value(self.s.pitch)
        self.formant.set_value(self.s.formant)
        self.rms.set_value(self.s.rms_mix * 100)
        for w, val in ((self.sid, self.s.speaker_id),):
            w.blockSignals(True)
            w.setValue(val)
            w.blockSignals(False)
        self.f0.blockSignals(True)
        self.f0.setCurrentIndex(1 if self.s.f0_method == "harvest" else 0)
        self.f0.blockSignals(False)


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.settings = Settings.load()
        self.router = HybridRouter()
        self.router.mode, self.router.fallback = self.settings.route_mode, self.settings.fallback
        self._apply_cloud_settings()
        self.voices: list[Voice] = []
        self.streamer: RealtimeStreamer | None = None
        self.panels: list[VoicePanel] = []
        self._save_timer = QTimer(self, singleShot=True, interval=600, timeout=self.settings.save)

        self.setWindowTitle(f"{APP_NAME_CN}  ·  AI 变声器")
        self.setWindowIcon(QIcon(str(resource_path("assets/icon.ico"))))
        self.resize(1120, 760)
        self.setMinimumSize(940, 640)

        root = QWidget(objectName="root")
        h = QHBoxLayout(root)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(0)
        h.addWidget(self._sidebar())
        self.stack = QStackedWidget()
        h.addWidget(self.stack, 1)
        self.setCentralWidget(root)

        for build in (self._page_live, self._page_file, self._page_models, self._page_compute, self._page_about):
            self.stack.addWidget(scroll_page(build()))
        self.nav.currentRowChanged.connect(self.stack.setCurrentIndex)
        self.nav.setCurrentRow(0)

        self.meter_timer = QTimer(self, interval=60, timeout=self._tick)
        self.refresh_devices()
        self.refresh_voices()
        self.refresh_status()
        QTimer.singleShot(800, self._first_run)

    # ================= layout =================
    def _sidebar(self):
        f = QFrame(objectName="sidebar")
        f.setFixedWidth(210)
        v = QVBoxLayout(f)
        v.setContentsMargins(0, 18, 0, 14)
        brand = QHBoxLayout()
        brand.setContentsMargins(18, 0, 10, 10)
        logo = QLabel()
        logo.setPixmap(QPixmap(str(resource_path("assets/icon_256.png"))).scaled(
            34, 34, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        brand.addWidget(logo)
        name = QLabel("VoiceShift<br><span style='font-size:11px;color:#8E95A6;font-weight:400'>声变 · AI 变声器</span>")
        name.setObjectName("brand")
        brand.addWidget(name, 1)
        v.addLayout(brand)
        self.nav = QListWidget(objectName="nav")
        for t in ("🎙  实时变声", "📁  文件转换", "🧬  音色库", "☁  算力与云端", "⚙  设置与关于"):
            self.nav.addItem(QListWidgetItem(t))
        v.addWidget(self.nav, 1)
        self.side_local = StatusDot()
        self.side_cloud = StatusDot()
        for w in (self.side_local, self.side_cloud):
            w.setContentsMargins(18, 0, 10, 0)
            w.setObjectName("muted")
            v.addWidget(w)
        ver = muted(f"v{__version__}")
        ver.setContentsMargins(18, 6, 0, 0)
        v.addWidget(ver)
        return f

    def _header(self, lay, title, sub):
        t = QLabel(title, objectName="h1")
        lay.addWidget(t)
        lay.addWidget(muted(sub))

    def _page_live(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(28, 24, 28, 24)
        lay.setSpacing(14)
        self._header(lay, "实时变声", "对着麦克风说话，变换后的声音实时输出；输出选择虚拟声卡即可在 QQ / 微信 / Discord / 游戏 / 直播中使用。")

        c, cl = card("音色与参数")
        self.live_panel = VoicePanel(self)
        self.panels.append(self.live_panel)
        cl.addWidget(self.live_panel)
        lay.addWidget(c)

        c, cl = card("音频设备")
        form = QFormLayout()
        form.setHorizontalSpacing(14)
        self.in_dev, self.out_dev, self.mon_dev = QComboBox(), QComboBox(), QComboBox()
        self.mon_on = QCheckBox("同时监听到")
        self.mon_on.setChecked(self.settings.monitor_enabled)
        self.mon_on.toggled.connect(lambda b: self._set("monitor_enabled", b))
        mon = QHBoxLayout()
        mon.addWidget(self.mon_on)
        mon.addWidget(self.mon_dev, 1)
        form.addRow("麦克风输入", self.in_dev)
        form.addRow("变声输出", self.out_dev)
        form.addRow("耳机监听", self._wrap(mon))
        cl.addLayout(form)
        cl.addWidget(muted("提示：要在聊天/游戏软件里使用，请安装 VB-Audio Virtual Cable，"
                           "这里把『变声输出』选为 CABLE Input，聊天软件的麦克风选 CABLE Output。"))
        for cb, key in ((self.in_dev, "input_device"), (self.out_dev, "output_device"),
                        (self.mon_dev, "monitor_device")):
            cb.currentIndexChanged.connect(lambda _, cb=cb, key=key: self._set(key, cb.currentData()))
        lay.addWidget(c)

        c, cl = card("延迟与降噪")
        g = QGridLayout()
        g.setHorizontalSpacing(24)
        self.block = LabeledSlider("处理块 (ms)", 100, 1000, self.settings.block_ms, 10, "{:.0f} ms",
                                   tip="越小延迟越低，但对算力要求越高；云端建议 ≥ 400 ms")
        self.ctx = LabeledSlider("上下文 (ms)", 100, 1500, self.settings.context_ms, 50, "{:.0f} ms",
                                 tip="模型额外参考的历史音频，越大越稳定、越吃算力")
        self.gate = LabeledSlider("噪声门 (dB)", -80, -20, self.settings.threshold_db, 1, "{:.0f} dB",
                                  tip="低于此音量视为静音，不送入模型，避免底噪被变成怪声")
        self.gain = LabeledSlider("输出增益 (dB)", -12, 12, self.settings.output_gain_db, 1, "{:+.0f} dB")
        for sl, key in ((self.block, "block_ms"), (self.ctx, "context_ms"),
                        (self.gate, "threshold_db"), (self.gain, "output_gain_db")):
            sl.valueChanged.connect(lambda v, key=key: self._set(key, int(v) if key.endswith("ms") else v))
        g.addWidget(self.block, 0, 0)
        g.addWidget(self.ctx, 0, 1)
        g.addWidget(self.gate, 1, 0)
        g.addWidget(self.gain, 1, 1)
        cl.addLayout(g)
        cl.addWidget(muted("延迟/噪声门在下次『开始』时生效；音色、音调等参数实时生效。"))
        lay.addWidget(c)

        c, cl = card()
        row = QHBoxLayout()
        self.start_btn = QPushButton("▶  开始变声", objectName="primary")
        self.start_btn.setMinimumWidth(190)
        self.start_btn.clicked.connect(self.toggle_live)
        self.bypass = QCheckBox("原声对比")
        self.bypass.setToolTip("临时关闭变声，直接输出原声，便于对比")
        self.bypass.toggled.connect(lambda b: setattr(self.streamer, "bypass", b) if self.streamer else None)
        row.addWidget(self.start_btn)
        row.addSpacing(10)
        row.addWidget(self.bypass)
        row.addStretch()
        meters = QVBoxLayout()
        self.m_in, self.m_out = LevelMeter("输入"), LevelMeter("输出")
        meters.addWidget(self.m_in)
        meters.addWidget(self.m_out)
        row.addLayout(meters, 2)
        cl.addLayout(row)
        self.live_stat = muted("就绪")
        cl.addWidget(self.live_stat)
        lay.insertWidget(2, c)  # controls + meters right under the title: no scrolling needed
        lay.addStretch()
        return w

    def _page_file(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(28, 24, 28, 24)
        lay.setSpacing(14)
        self._header(lay, "文件转换", "把录音 / 配音 / 歌声文件整段换成目标音色。文件模式可使用更高质量的音高算法和 ElevenLabs 云端声音。")
        c, cl = card("音色与参数")
        self.file_panel = VoicePanel(self)
        self.panels.append(self.file_panel)
        cl.addWidget(self.file_panel)
        lay.addWidget(c)

        c, cl = card("输入文件")
        row = QHBoxLayout()
        self.file_edit = QLineEdit()
        self.file_edit.setPlaceholderText("选择或拖入 wav / flac / mp3 / ogg 文件")
        b = QPushButton("浏览…")
        b.clicked.connect(self._pick_file)
        row.addWidget(self.file_edit, 1)
        row.addWidget(b)
        cl.addLayout(row)
        self.file_info = muted("")
        cl.addWidget(self.file_info)
        lay.addWidget(c)
        self.setAcceptDrops(True)

        c, cl = card()
        row = QHBoxLayout()
        self.conv_btn = QPushButton("✨  开始转换", objectName="primary")
        self.conv_btn.clicked.connect(self.convert_file)
        self.play_src = QPushButton("▶ 试听原声")
        self.play_out = QPushButton("▶ 试听结果")
        self.stop_play = QPushButton("■ 停止")
        self.open_out = QPushButton("打开输出文件夹")
        self.play_src.clicked.connect(lambda: self._play(self.file_edit.text()))
        self.play_out.clicked.connect(lambda: self._play(self.last_output))
        self.stop_play.clicked.connect(self._stop_play)
        self.open_out.clicked.connect(lambda: shortcut.reveal_in_explorer(
            Path(self.last_output) if self.last_output else OUTPUT_DIR))
        self.play_out.setEnabled(False)
        row.addWidget(self.conv_btn)
        row.addStretch()
        for x in (self.play_src, self.play_out, self.stop_play, self.open_out):
            row.addWidget(x)
        cl.addLayout(row)
        self.progress = QProgressBar()
        self.progress.setRange(0, 1000)
        self.progress.setValue(0)
        self.progress.setTextVisible(False)
        cl.addWidget(self.progress)
        self.file_stat = muted("")
        cl.addWidget(self.file_stat)
        lay.addWidget(c)
        lay.addStretch()
        self.last_output = ""
        return w

    def _page_models(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(28, 24, 28, 24)
        lay.setSpacing(14)
        self._header(lay, "音色库", "AI 音色基于 RVC（检索式语音转换）：每个 .onnx 模型就是一个人的声音。本地与云端服务器可放同名模型，算力路由会自动选择在哪运行。")

        c, cl = card("运行状态")
        self.st_vec = StatusDot()
        self.st_rvc = StatusDot()
        cl.addWidget(self.st_vec)
        cl.addWidget(self.st_rvc)
        row = QHBoxLayout()
        for text, fn in (("导入音色模型 (.onnx)", self._import_rvc), ("导入 ContentVec 特征模型", self._import_vec),
                         ("打开模型文件夹", lambda: shortcut.reveal_in_explorer(RVC_DIR)),
                         ("刷新", self.refresh_voices)):
            b = QPushButton(text)
            b.clicked.connect(fn)
            row.addWidget(b)
        row.addStretch()
        cl.addLayout(row)
        lay.addWidget(c)

        c, cl = card("音色列表")
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["音色", "类型", "运行位置"])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setMinimumHeight(240)
        cl.addWidget(self.table)
        lay.addWidget(c)

        c, cl = card("如何获得 AI 音色")
        cl.addWidget(muted(
            "1. 特征模型（只需一次）：下载 ContentVec 的 ONNX 版本 vec-768-layer-12.onnx，点上方『导入 ContentVec』。\n"
            "2. 音色模型：用 RVC-WebUI 训练自己的声音（约 10 分钟干净录音即可），或使用已获授权的社区模型，"
            "在 RVC-WebUI 的『导出 Onnx』页导出为 .onnx 后导入。\n"
            "3. 零样本换声：只有一段参考音频、不想训练时，可在云端服务器接入 Seed-VC 等零样本模型，"
            "或在『算力与云端』中使用 ElevenLabs 声音克隆。\n"
            "⚠ 请仅使用你本人或已获授权的声音，勿用于冒充他人、诈骗等违法用途。"))
        lay.addWidget(c)
        lay.addStretch()
        return w

    def _page_compute(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(28, 24, 28, 24)
        lay.setSpacing(14)
        self._header(lay, "算力与云端", "本地 GPU 与云端 GPU 协同：选择路由策略，本地出错或跟不上实时节奏时自动切到另一侧。")

        c, cl = card("算力路由")
        row = QHBoxLayout()
        self.route = QComboBox()
        for k, v in MODES.items():
            self.route.addItem(v, k)
        self.route.setCurrentIndex(list(MODES).index(self.settings.route_mode))
        self.route.currentIndexChanged.connect(self._route_changed)
        self.fallback = QCheckBox("失败或过慢时自动切换")
        self.fallback.setChecked(self.settings.fallback)
        self.fallback.toggled.connect(self._route_changed)
        row.addWidget(QLabel("策略"))
        row.addWidget(self.route, 1)
        row.addWidget(self.fallback)
        cl.addLayout(row)
        self.st_local = StatusDot()
        cl.addWidget(self.st_local)
        lay.addWidget(c)

        c, cl = card("自建云端 GPU 服务器")
        cl.addWidget(muted("把本程序目录下的 server/ 部署到任意带 GPU 的云主机（AutoDL / RunPod / 阿里云等），"
                           "放入同样的模型即可。实时变声建议服务器与你的延迟 < 80 ms。"))
        form = QFormLayout()
        self.srv_url = QLineEdit(self.settings.server_url)
        self.srv_url.setPlaceholderText("例如 http://123.45.67.89:8765")
        self.srv_tok = QLineEdit(self.settings.server_token)
        self.srv_tok.setEchoMode(QLineEdit.Password)
        self.srv_tok.setPlaceholderText("服务器启动时设置的 VOICESHIFT_TOKEN")
        form.addRow("服务器地址", self.srv_url)
        form.addRow("访问令牌", self.srv_tok)
        cl.addLayout(form)
        row = QHBoxLayout()
        b = QPushButton("保存并测试连接")
        b.clicked.connect(self._test_server)
        self.st_server = StatusDot()
        row.addWidget(b)
        row.addWidget(self.st_server, 1)
        cl.addLayout(row)
        lay.addWidget(c)

        c, cl = card("ElevenLabs 语音转换（可选）")
        cl.addWidget(muted("商业云服务，支持其声音库与你自己克隆的声音，仅用于文件转换。API Key 只保存在本机。"))
        form = QFormLayout()
        self.el_key = QLineEdit(self.settings.eleven_api_key)
        self.el_key.setEchoMode(QLineEdit.Password)
        self.el_model = QLineEdit(self.settings.eleven_model)
        form.addRow("API Key", self.el_key)
        form.addRow("模型 ID", self.el_model)
        cl.addLayout(form)
        row = QHBoxLayout()
        b = QPushButton("保存并获取声音列表")
        b.clicked.connect(self._test_eleven)
        self.st_eleven = StatusDot()
        row.addWidget(b)
        row.addWidget(self.st_eleven, 1)
        cl.addLayout(row)
        lay.addWidget(c)
        lay.addStretch()
        return w

    def _page_about(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(28, 24, 28, 24)
        lay.setSpacing(14)
        self._header(lay, "设置与关于", f"{APP_NAME_CN} v{__version__}")
        c, cl = card("程序位置")
        cl.addWidget(muted(f"本地包体：{ROOT}"))
        row = QHBoxLayout()
        b1 = QPushButton("创建桌面快捷方式")
        b1.clicked.connect(self._make_shortcut)
        b2 = QPushButton("打开程序所在位置")
        b2.clicked.connect(lambda: shortcut.reveal_in_explorer(ROOT))
        b3 = QPushButton("打开日志")
        b3.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(ROOT / "data" / "voiceshift.log"))))
        for b in (b1, b2, b3):
            row.addWidget(b)
        row.addStretch()
        cl.addLayout(row)
        lay.addWidget(c)
        c, cl = card("技术方案")
        cl.addWidget(muted(
            "• AI 音色替换：RVC v2（ContentVec 内容特征 + F0 音高 + 目标说话人生成器），ONNX Runtime DirectML 加速，"
            "N 卡 / A 卡 / 核显均可用，无需安装 CUDA。\n"
            "• 声码器变声：WORLD 声码器分解基频 / 频谱包络 / 非周期成分，音调与共振峰独立调节，纯 CPU。\n"
            "• 实时管线：上下文窗口 + SOLA 波形对齐 + 等功率交叉淡化，消除分块拼接的爆音；噪声门防止静音段乱叫。\n"
            "• 混合算力：本地 / 云端优先级路由，出错自动切换；实时模式下持续超出延迟预算会自动降级到另一侧。\n"
            "• 云端：自建 GPU 节点（同一套引擎）或 ElevenLabs Speech-to-Speech。"))
        lay.addWidget(c)
        lay.addStretch()
        return w

    @staticmethod
    def _wrap(layout):
        w = QWidget()
        layout.setContentsMargins(0, 0, 0, 0)
        w.setLayout(layout)
        return w

    # ================= state =================
    def _set(self, key, value):
        setattr(self.settings, key, value)
        self._save_timer.start()

    def panel_changed(self, src: VoicePanel):
        for p in self.panels:
            if p is not src:
                p.sync()
        self._save_timer.start()

    def current_voice(self) -> Voice:
        s = self.settings
        for v in self.voices:
            if v.backend == s.voice_backend and v.model == s.voice_model:
                return v
        return Voice(s.voice_backend, s.voice_model, s.voice_model)

    def current_params(self, realtime: bool) -> ConvertParams:
        s = self.settings
        return ConvertParams(pitch=s.pitch, formant=s.formant, speaker_id=s.speaker_id,
                             f0_method=s.f0_method, rms_mix=s.rms_mix, realtime=realtime)

    def _apply_cloud_settings(self):
        s = self.settings
        self.router.server.configure(s.server_url, s.server_token)
        self.router.eleven.configure(s.eleven_api_key, s.eleven_model)

    def refresh_voices(self):
        def done(voices):
            self.voices = voices
            for p in self.panels:
                p.set_voices(voices)
            self._fill_table()
            self.refresh_status()
        run_bg(self.router.voices, on_done=done, on_error=lambda e: self.toast(f"刷新音色失败：{e}"))

    def _fill_table(self):
        kinds = {"dsp": "声码器预设", "rvc": "AI 音色 (RVC)", "elevenlabs": "ElevenLabs"}
        self.table.setRowCount(len(self.voices))
        for r, v in enumerate(self.voices):
            for col, text in enumerate((v.label.split("] ", 1)[-1], kinds[v.backend], WHERE[v.where])):
                self.table.setItem(r, col, QTableWidgetItem(text))

    def refresh_status(self):
        rvc_ok, rvc_msg = self.router.rvc.status()
        vec = self.router.rvc.vec_file(768)
        self.st_vec.set(vec is not None, f"ContentVec 特征模型：{vec.name if vec else '未安装'}")
        self.st_rvc.set(rvc_ok, f"本地 AI 音色：{rvc_msg}")
        try:
            from ..engines.rvc_onnx import _providers
            prov = _providers()[0].replace("ExecutionProvider", "")
        except Exception:
            prov = "不可用"
        gpu = prov in ("Dml", "CUDA")
        self.st_local.set(gpu, f"本地算力：{'GPU · ' + prov if gpu else 'CPU'} · 声码器可用 · {rvc_msg}")
        self.side_local.set(gpu, f"本地 {'GPU' if gpu else 'CPU'}")
        self.side_cloud.set(None, "云端 检测中…")

        def cloud_status():
            return self.router.server.status(), self.router.eleven.status()

        def show(res):
            (s_ok, s_msg), (e_ok, e_msg) = res
            self.st_server.set(s_ok if self.settings.server_url else None, s_msg)
            self.st_eleven.set(e_ok if self.settings.eleven_api_key else None, e_msg)
            any_cfg = self.settings.server_url or self.settings.eleven_api_key
            self.side_cloud.set((s_ok or e_ok) if any_cfg else None,
                                "云端 在线" if (s_ok or e_ok) else ("云端 离线" if any_cfg else "云端 未配置"))
        run_bg(cloud_status, on_done=show)

    def refresh_devices(self):
        ins, outs = list_devices()
        di, do = default_devices()
        s = self.settings

        def fill(cb: QComboBox, items, want, default, allow_none=False):
            cb.blockSignals(True)
            cb.clear()
            if allow_none:
                cb.addItem("（不监听）", None)
            for idx, label in items:
                cb.addItem(label, idx)
            pos = cb.findData(want if want is not None else default)
            cb.setCurrentIndex(max(pos, 0))
            cb.blockSignals(False)
        fill(self.in_dev, ins, s.input_device, di)
        fill(self.out_dev, outs, s.output_device, do)
        fill(self.mon_dev, outs, s.monitor_device, None, allow_none=True)
        s.input_device, s.output_device = self.in_dev.currentData(), self.out_dev.currentData()

    # ================= realtime =================
    def toggle_live(self):
        if self.streamer and self.streamer.running:
            self._stop_live()
            return
        s = self.settings
        cfg = RtConfig(s.input_device, s.output_device,
                       s.monitor_device if s.monitor_enabled else None,
                       s.block_ms, s.context_ms, s.crossfade_ms, s.threshold_db, s.output_gain_db)
        st = RealtimeStreamer(self.router, cfg, lambda: (self.current_voice(), self.current_params(True)))
        st.bypass = self.bypass.isChecked()
        self.start_btn.setEnabled(False)
        self.start_btn.setText("加载模型中…")
        self.live_stat.setText("正在准备音色与设备…")

        def started(_):
            self.streamer = st
            self.start_btn.setEnabled(True)
            self.start_btn.setText("■  停止变声")
            self.start_btn.setProperty("active", True)
            self._repolish(self.start_btn)
            self.meter_timer.start()

        def failed(msg):
            self.start_btn.setEnabled(True)
            self.start_btn.setText("▶  开始变声")
            self.live_stat.setText(f"启动失败：{msg}")
            QMessageBox.warning(self, "无法开始变声", msg)
        run_bg(st.start, on_done=started, on_error=failed)

    def _stop_live(self):
        if self.streamer:
            self.streamer.stop()
        self.meter_timer.stop()
        self.m_in.set_db(-120)
        self.m_out.set_db(-120)
        self.start_btn.setText("▶  开始变声")
        self.start_btn.setProperty("active", False)
        self._repolish(self.start_btn)
        self.live_stat.setText("已停止")

    def _tick(self):
        st = self.streamer
        if not st:
            return
        s = st.stats
        self.m_in.set_db(s.in_db)
        self.m_out.set_db(s.out_db)
        where = {"local": "本地", "cloud": "云端"}.get(s.kind, "-")
        warn = ""
        if s.error:
            warn = f"   ⚠ {s.error}"
        elif s.proc_ms > self.settings.block_ms * 0.9:
            warn = "   ⚠ 算力跟不上，建议增大处理块或切换云端"
        state = "原声直通" if st.bypass else ("静音(噪声门)" if s.gated else "变声中")
        self.live_stat.setText(
            f"{state} · 引擎 {s.engine} ({where}) · 处理 {s.proc_ms:.0f} ms · "
            f"总延迟 ≈ {s.latency_ms:.0f} ms · {s.sr // 1000} kHz{warn}")

    @staticmethod
    def _repolish(w):
        w.style().unpolish(w)
        w.style().polish(w)

    # ================= file =================
    def _pick_file(self):
        f, _ = QFileDialog.getOpenFileName(self, "选择音频", "", "音频 (*.wav *.flac *.mp3 *.ogg *.m4a);;所有文件 (*)")
        if f:
            self._set_file(f)

    def _set_file(self, f):
        self.file_edit.setText(f)
        try:
            import soundfile as sf
            info = sf.info(f)
            self.file_info.setText(f"{info.duration:.1f} 秒 · {info.samplerate} Hz · {info.channels} 声道")
        except Exception:
            self.file_info.setText("无法读取该文件格式，请转为 wav / flac")

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        urls = e.mimeData().urls()
        if urls:
            self.nav.setCurrentRow(1)
            self._set_file(urls[0].toLocalFile())

    def convert_file(self):
        src = self.file_edit.text().strip()
        if not src or not os.path.exists(src):
            QMessageBox.information(self, "提示", "请先选择要转换的音频文件")
            return
        voice, params = self.current_voice(), self.current_params(False)
        self.conv_btn.setEnabled(False)
        self.progress.setValue(0)
        self.file_stat.setText(f"正在转换为「{voice.label}」…")
        t0 = time.perf_counter()

        def work(progress):
            x, sr = load_audio(src)
            y, ysr = self.router.convert(x, sr, voice, params, progress=progress)
            OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
            safe = "".join(ch for ch in voice.model if ch.isalnum() or ch in "-_")[:40] or voice.backend
            out = OUTPUT_DIR / f"{Path(src).stem}_{safe}_{time.strftime('%H%M%S')}.wav"
            import soundfile as sf
            sf.write(out, np.clip(y, -1, 1), ysr, subtype="PCM_16")
            return str(out), len(x) / sr

        def done(res):
            out, dur = res
            self.last_output = out
            self.conv_btn.setEnabled(True)
            self.play_out.setEnabled(True)
            self.progress.setValue(1000)
            rs = self.router.stats
            sec = time.perf_counter() - t0
            self.file_stat.setText(f"完成 · {dur:.1f} 秒音频用时 {sec:.1f} 秒 · 引擎 {rs.engine} · 已保存：{out}")

        def failed(msg):
            self.conv_btn.setEnabled(True)
            self.file_stat.setText(f"转换失败：{msg}")
        run_bg(work, on_done=done, on_error=failed,
               on_progress=lambda f: self.progress.setValue(int(f * 1000)))

    def _play(self, path):
        if not path or not os.path.exists(path):
            return
        import sounddevice as sd
        x, sr = load_audio(path)
        dev = self.settings.monitor_device if self.settings.monitor_device is not None else None
        try:
            sd.play(x, sr, device=dev)
        except Exception as e:
            self.toast(f"播放失败：{e}")

    @staticmethod
    def _stop_play():
        import sounddevice as sd
        sd.stop()

    # ================= models =================
    def _import_rvc(self):
        files, _ = QFileDialog.getOpenFileNames(self, "导入 RVC 音色模型", "", "RVC ONNX 模型 (*.onnx)")
        self._copy_models(files, RVC_DIR)

    def _import_vec(self):
        files, _ = QFileDialog.getOpenFileNames(self, "导入 ContentVec 特征模型", "", "ONNX (*.onnx)")
        self._copy_models(files, CONTENTVEC_DIR)

    def _copy_models(self, files, dest: Path):
        if not files:
            return
        dest.mkdir(parents=True, exist_ok=True)

        def work():
            for f in files:
                shutil.copy2(f, dest / Path(f).name)
            return len(files)
        run_bg(work, on_done=lambda n: (self.toast(f"已导入 {n} 个模型"), self.refresh_voices()),
               on_error=lambda e: QMessageBox.warning(self, "导入失败", e))

    # ================= compute / cloud =================
    def _route_changed(self, *_):
        self.settings.route_mode = self.route.currentData()
        self.settings.fallback = self.fallback.isChecked()
        self.router.mode, self.router.fallback = self.settings.route_mode, self.settings.fallback
        self._save_timer.start()

    def _test_server(self):
        self.settings.server_url = self.srv_url.text().strip()
        self.settings.server_token = self.srv_tok.text().strip()
        self._apply_cloud_settings()
        self.settings.save()
        self.st_server.set(None, "连接中…")
        self.refresh_voices()

    def _test_eleven(self):
        self.settings.eleven_api_key = self.el_key.text().strip()
        self.settings.eleven_model = self.el_model.text().strip()
        self._apply_cloud_settings()
        self.settings.save()
        self.st_eleven.set(None, "连接中…")
        self.refresh_voices()

    # ================= misc =================
    def _make_shortcut(self):
        try:
            lnk = shortcut.create_shortcut()
        except Exception as e:
            QMessageBox.warning(self, "创建失败", str(e))
            return
        self.toast(f"已创建：{lnk}")

    def _first_run(self):
        import sys
        s = self.settings
        if not getattr(sys, "frozen", False) or s.shortcut_asked:
            return
        s.shortcut_asked = True
        s.save()
        if shortcut.shortcut_path().exists():
            return
        if QMessageBox.question(self, "创建快捷方式", "是否在桌面创建 VoiceShift 声变 的快捷方式？") == QMessageBox.Yes:
            self._make_shortcut()

    def toast(self, msg: str):
        self.statusBar().showMessage(msg, 5000)

    def closeEvent(self, e):
        if self.streamer:
            self.streamer.stop()
        self.settings.save()
        super().closeEvent(e)
