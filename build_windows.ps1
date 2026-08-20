$ErrorActionPreference = "Stop"

function Ensure-FFmpeg {
    Write-Host "Checking for FFmpeg..."
    $ffmpeg = Get-Command ffmpeg -ErrorAction SilentlyContinue
    if ($ffmpeg) { return $ffmpeg.Source }

    # Try winget shared build (smallest dependency footprint)
    Write-Host "FFmpeg not found. Attempting winget install (Gyan.FFmpeg.LGPL.Shared)..."
    try {
        winget install --id Gyan.FFmpeg.LGPL.Shared --exact --accept-package-agreements --accept-source-agreements --silent | Out-Null
        $ffmpeg = Get-Command ffmpeg -ErrorAction SilentlyContinue
        if ($ffmpeg) { return $ffmpeg.Source }
    } catch {
        Write-Warning "winget install failed: $_"
    }

    # Fallback: download portable essentials build
    $ffmpegDir = Join-Path $PSScriptRoot ".tools\\ffmpeg"
    $ffmpegBin = Join-Path $ffmpegDir "bin"
    $ffmpegExe = Join-Path $ffmpegBin "ffmpeg.exe"
    if (-not (Test-Path $ffmpegExe)) {
        Write-Host "Downloading portable FFmpeg essentials build..."
        New-Item -ItemType Directory -Force -Path $ffmpegDir | Out-Null
        $zipPath = Join-Path $ffmpegDir "ffmpeg.zip"
        $url = "https://www.gyan.dev/ffmpeg/builds/ffmpeg-6.1.1-essentials_build.zip"
        Invoke-WebRequest -Uri $url -OutFile $zipPath -UseBasicParsing
        Write-Host "Extracting FFmpeg..."
        Expand-Archive -Path $zipPath -DestinationPath $ffmpegDir -Force
        Remove-Item $zipPath -Force
        $extracted = Get-ChildItem -Directory $ffmpegDir | Where-Object { Test-Path (Join-Path $_.FullName "bin/ffmpeg.exe") } | Select-Object -First 1
        if (-not $extracted) { throw "FFmpeg archive did not contain bin/ffmpeg.exe" }
        Move-Item -Force (Join-Path $extracted.FullName "bin") $ffmpegDir
        Remove-Item -Recurse -Force $extracted.FullName
    }

    if (-not (Test-Path $ffmpegExe)) { throw "FFmpeg not found after download" }
    $env:PATH = "$ffmpegBin;$env:PATH"
    return $ffmpegExe
}

$ffmpegPath = Ensure-FFmpeg
Write-Host "Using FFmpeg at $ffmpegPath"

# Use a short-path virtual environment to avoid Windows path length limits
$venvRoot = "C:\ai_ts_env"
$venvPython = Join-Path $venvRoot "Scripts\python.exe"
$venvPip = Join-Path $venvRoot "Scripts\pip.exe"

if (-not (Test-Path $venvPython)) {
    Write-Host "Creating short-path venv at $venvRoot"
    python -m venv $venvRoot
}

& $venvPython -m pip install --upgrade pip wheel
& $venvPip install -e ".[build]"
& $venvPython -m PyInstaller `
    --noconfirm `
    --clean `
    --name "AI Transcription Studio" `
    --onefile `
    --windowed `
    --version-file "version_info.txt" `
    --icon "app_icon.ico" `
    --exclude-module torch `
    --exclude-module torchaudio `
    --exclude-module torchvision `
    --exclude-module tensorflow `
    --exclude-module transformers `
    --exclude-module pyannote `
    --exclude-module pytest `
    launcher.py

# Ship FFmpeg beside the executable for runtime discovery
if (Test-Path $ffmpegPath) {
    $distDir = Join-Path $PSScriptRoot "dist"
    Copy-Item -Force $ffmpegPath (Join-Path $distDir "ffmpeg.exe")
}

Write-Host "Build complete: dist\AI Transcription Studio.exe"
