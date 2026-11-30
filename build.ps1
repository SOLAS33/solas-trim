# Builds dist\SolasTrim.exe: one file, no install, no console window.
# Needs Python 3.11+ and PyInstaller (python -m pip install --user pyinstaller).
$ErrorActionPreference = 'Continue'   # native tools write progress to stderr
$root = $PSScriptRoot
Set-Location $root
python tests\test_trim.py
if ($LASTEXITCODE -ne 0) { throw 'Tests failed; not building.' }
New-Item -ItemType Directory -Force "$root\build" | Out-Null
python tools\make_icon.py "$root\build\icon.ico"
python -m PyInstaller --noconfirm --clean --onefile --windowed --name SolasTrim `
  --icon "$root\build\icon.ico" --version-file "$root\version.txt" `
  --add-data "$root\solas_trim\ui;solas_trim\ui" `
  --distpath "$root\dist" --workpath "$root\build\pyi" --specpath "$root\build" `
  "$root\run.py"
if ($LASTEXITCODE -ne 0) { throw 'PyInstaller failed.' }
$h = (Get-FileHash "$root\dist\SolasTrim.exe" -Algorithm SHA256).Hash.ToLower()
"$h  SolasTrim.exe" | Set-Content "$root\dist\SolasTrim.exe.sha256" -Encoding ascii
"Built dist\SolasTrim.exe  sha256 $h"
