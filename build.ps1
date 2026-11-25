# Builds the portable package into .\release\VoiceShift and creates the desktop shortcut.
#   powershell -ExecutionPolicy Bypass -File build.ps1 [-NoShortcut]
param([switch]$NoShortcut)
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
$py = ".\.venv\Scripts\python.exe"

& $py tools\make_icon.py
& $py tests\test_core.py
if ($LASTEXITCODE -ne 0) { throw "tests failed" }

& $py -m PyInstaller VoiceShift.spec --noconfirm --clean --distpath release --workpath build\pyi
if ($LASTEXITCODE -ne 0) { throw "pyinstaller failed" }

$pkg = Join-Path $PSScriptRoot "release\VoiceShift"
# user-facing folders + cloud node sources next to the exe
New-Item -ItemType Directory -Force "$pkg\models\rvc", "$pkg\models\contentvec", "$pkg\output", "$pkg\data" | Out-Null
Copy-Item -Recurse -Force server "$pkg\server"
New-Item -ItemType Directory -Force "$pkg\server\voiceshift\engines" | Out-Null
Copy-Item -Force voiceshift\__init__.py, voiceshift\audio_utils.py, voiceshift\paths.py "$pkg\server\voiceshift\"
Copy-Item -Force voiceshift\engines\*.py "$pkg\server\voiceshift\engines\"
Copy-Item -Force README.md "$pkg\README.md"
Set-Content -Encoding utf8 -Path "$pkg\models\README.txt" -Value "rvc\         <- RVC voice models (*.onnx)`r`ncontentvec\  <- ContentVec (vec-768-layer-12.onnx)"

if (-not $NoShortcut) {
  & $py -c "import sys; sys.path.insert(0,'.'); from pathlib import Path; from voiceshift.shortcut import create_shortcut; print(create_shortcut(Path(r'$pkg\VoiceShift.exe'), ''))"
}
"{0:N0} MB  ->  $pkg" -f ((Get-ChildItem $pkg -Recurse | Measure-Object Length -Sum).Sum / 1MB)
