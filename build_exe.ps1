# Builds dist\RepoBuilder.exe, which people can run without installing Python.
#   powershell -ExecutionPolicy Bypass -File build_exe.ps1
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot

$py = 'build\venv\Scripts\python.exe'
if (-not (Test-Path $py)) { python -m venv build\venv }
& $py -m pip install --quiet --disable-pip-version-check -r requirements.txt pyinstaller
if ($LASTEXITCODE) { throw 'Installing the build tools failed.' }

# check.py is added as a file too: developer mode hands out its text.
& $py -m PyInstaller --noconfirm --clean --onefile --console --name RepoBuilder `
    --distpath dist --workpath build\work --specpath build `
    --add-data "$PSScriptRoot\static;static" --add-data "$PSScriptRoot\check.py;." `
    --exclude-module httpx --exclude-module tkinter --log-level WARN launcher.py
if ($LASTEXITCODE) { throw 'Building the .exe failed.' }
Get-Item dist\RepoBuilder.exe | Select-Object FullName, Length
