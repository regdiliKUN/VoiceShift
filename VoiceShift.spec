# PyInstaller spec - onedir build => portable "local package" folder with VoiceShift.exe
from PyInstaller.utils.hooks import collect_dynamic_libs

block_cipher = None
binaries = collect_dynamic_libs("onnxruntime") + collect_dynamic_libs("sounddevice")

a = Analysis(
    ["main.py"],
    pathex=["."],
    binaries=binaries,
    datas=[("assets/icon.ico", "assets"), ("assets/icon_256.png", "assets")],
    hiddenimports=["pyworld", "soundfile", "sounddevice", "_sounddevice_data"],
    excludes=["tkinter", "matplotlib", "PIL", "onnx", "IPython", "pytest", "fastapi", "uvicorn",
              "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.Qt3DCore",
              "PySide6.QtQml", "PySide6.QtQuick", "PySide6.QtMultimedia", "PySide6.QtPdf",
              "PySide6.QtNetwork", "PySide6.QtOpenGL", "PySide6.QtSql", "PySide6.QtTest",
              "PySide6.QtSvg", "PySide6.QtDBus",
"sympy"],
    noarchive=False,
)
pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)
exe = EXE(
    pyz, a.scripts, [], exclude_binaries=True, name="VoiceShift",
    icon="assets/icon.ico", console=False, version="version_info.txt",
    upx=False, contents_directory="runtime",
)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="VoiceShift")
