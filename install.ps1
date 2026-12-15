# Installs Wingsuit for the current user. No administrator rights needed.
# Everything goes into %USERPROFILE%\.wingsuit, plus one Start menu shortcut.
param(
    [string]$Target = (Join-Path $env:USERPROFILE '.wingsuit'),
    [switch]$NoShortcut
)
$ErrorActionPreference = 'Stop'
$repo = $PSScriptRoot
$models = Join-Path $Target 'models'
$base = 'https://github.com/k2-fsa/sherpa-onnx/releases/download'

function Invoke-Step([string]$What, [scriptblock]$Do) {
    Write-Host "  $What" -ForegroundColor Cyan
    & $Do
    if ($LASTEXITCODE) { throw "$What failed (exit code $LASTEXITCODE)" }
}

function Get-Model([string]$Path, [string]$Sha, [string]$Unpacked, [string]$RenameTo) {
    $name = Split-Path $Path -Leaf
    $final = if ($RenameTo) { $RenameTo } else { $Unpacked }
    if (Test-Path (Join-Path $models $final)) { Write-Host "  Already have $final"; return }
    Write-Host "  Downloading $name" -ForegroundColor Cyan
    $file = Join-Path $models $name
    # curl ships with Windows 10 and later. It resumes after a drop and gives up on a stalled connection.
    foreach ($try in 1..8) {
        & "$env:SystemRoot\System32\curl.exe" -fL -sS -C - --speed-limit 1000 --speed-time 20 -o $file "$base/$Path"
        if (-not $LASTEXITCODE) { break }
        Start-Sleep -Seconds 2
    }
    if ($LASTEXITCODE) { throw "Could not download $name. Check your connection and run this again; it continues where it stopped." }
    if ((Get-FileHash $file -Algorithm SHA256).Hash -ne $Sha) {
        Remove-Item -LiteralPath $file
        throw "$name did not match its checksum. Nothing from it was used. Please try again."
    }
    if ($name -like '*.tar.bz2') {
        # Not tar.exe: many Windows 10 versions cannot read bzip2 and hang instead of failing.
        & $python -c "import sys, tarfile; tarfile.open(sys.argv[1]).extractall(sys.argv[2], filter='data')" $file $models
        if ($LASTEXITCODE) { throw "Could not unpack $name" }
        Remove-Item -LiteralPath $file
        if ($RenameTo) { Rename-Item (Join-Path $models $Unpacked) $RenameTo }
    }
}

Write-Host "`nWingsuit`n" -ForegroundColor Yellow
New-Item -ItemType Directory -Force $models | Out-Null
$global:LASTEXITCODE = 0

$venv = Join-Path $Target 'venv'
$python = Join-Path $venv 'Scripts\python.exe'
$uv = (Get-Command uv -ErrorAction SilentlyContinue).Source
if (-not (Test-Path $python)) {
    if ($uv) {
        Invoke-Step 'Creating a private Python 3.13' { & $uv venv --quiet --python 3.13 $venv }
    } else {
        $found = $null
        if (Get-Command py -ErrorAction SilentlyContinue) {
            $found = '3.13', '3.12', '3.11' | Where-Object { (& py -0 2>$null) -match [regex]::Escape($_) } | Select-Object -First 1
        }
        if (-not $found) { throw 'Wingsuit needs Python 3.11 to 3.13. Install it with: winget install Python.Python.3.13  Then run this again.' }
        Invoke-Step "Creating a private Python $found" { & py "-$found" -m venv $venv }
    }
}
$req = Join-Path $repo 'requirements.txt'
if ($uv) { Invoke-Step 'Installing libraries' { & $uv pip install --quiet --link-mode=copy --python $python -r $req } }
else { Invoke-Step 'Installing libraries' { & $python -m pip install --quiet --disable-pip-version-check -r $req } }

Get-Model 'asr-models/silero_vad.onnx' '9e2449e1087496d8d4caba907f23e0bd3f78d91fa552479bb9c23ac09cbb1fd6' 'silero_vad.onnx'
Get-Model 'asr-models/sherpa-onnx-nemo-parakeet_tdt_transducer_110m-en-36000-int8.tar.bz2' 'f628312e9fdf8686374cb01a69425c41732529d540860311f16f37cbc32cfe9b' `
    'sherpa-onnx-nemo-parakeet_tdt_transducer_110m-en-36000-int8' 'speech-small'
Get-Model 'tts-models/vits-piper-en_US-ljspeech-medium.tar.bz2' '3dfb4b759d8be032a4903a9538d128b0fda2a06ab1de6cbc2d93a97e2dd83dba' `
    'vits-piper-en_US-ljspeech-medium'

if (-not $NoShortcut) {
    $link = (New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path ([Environment]::GetFolderPath('Programs')) 'Wingsuit.lnk'))
    $link.TargetPath = Join-Path $venv 'Scripts\pythonw.exe'
    $link.Arguments = '-m wingsuit.app'
    $link.WorkingDirectory = $repo
    $link.IconLocation = Join-Path $repo 'assets\wingsuit.ico'
    $link.Description = 'Voice control for Windows'
    $link.Save()
}
Write-Host "`nDone. Open Wingsuit from the Start menu, hold right Ctrl and talk." -ForegroundColor Green
Write-Host "For commands that need Claude, right-click the flyer and add an API key.`n"
