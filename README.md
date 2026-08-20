# AI Transcription Studio

A professional Windows desktop application for recording, transcribing, summarizing, and exporting audio. Supports multiple cloud transcription providers with speaker diarization and multi-language detection.

## Features

- **Audio capture**: microphone recording with live level meter, pause/resume, session timer
- **Three transcription providers** (selectable in Settings):
  - **OpenAI Whisper API** — with optional language hints and chunked upload for large files
  - **Amazon Transcribe** — S3-backed jobs with multi-language auto-detection (`IdentifyLanguage` + `LanguageOptions`)
  - **AssemblyAI** — speaker diarization/labels, automatic language detection, utterance-level timestamps
- **Minutes of Meeting** generation via OpenAI
- **Exports**: plain text, SRT subtitles, DOCX documents
- **Workspace**: import audio/video, search recordings, playback with position slider, comments per recording
- **Projects**: organize recordings into named project folders
- **Persistent settings**: all credentials and preferences stored locally (QSettings)
- **Single-instance guard**: prevents accidental multiple launches
- **Self-contained executable**: FFmpeg bundled beside the exe

## Screenshots

### Capture
Record from microphone or system audio with live input level and session timer.

![Capture tab](docs/screenshots/capture.png)

### Workspace
Browse recordings, generate transcripts and Minutes of Meeting, play back audio, and export.

![Workspace tab](docs/screenshots/workspace.png)

### Settings
Select the transcription provider and configure credentials — only the selected provider's fields are shown.

![Settings tab](docs/screenshots/settings.png)

## Quick start (development)

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
python -m transcription_studio
```

FFmpeg is required for video import and audio conversion. The build script installs it automatically; for development, install it via winget or add it to PATH.

## Configuration

Open the **Settings** tab in the app. Select your transcription service, then fill in only that provider's fields:

| Provider | Required settings |
|---|---|
| OpenAI | API key |
| Amazon Transcribe | Region, S3 bucket, Access Key, Secret Key (Session Token optional). Optional: Language, Language options (e.g. `el-GR,en-US`), Enable multi-language detection |
| AssemblyAI | API key |

All values are saved locally in the user profile via QSettings (Windows registry under `HKCU\Software\AITranscriptionStudio`) — no environment variables are needed. The **MEDIA directory** setting controls where recordings are stored.

> Note: Audio is uploaded to the selected cloud provider for transcription.

## Layout

- **Capture**: choose microphone, system loopback, or mixed input; control recording.
- **Workspace**: import audio/video, generate transcripts and MoM, playback, comment, export, delete.
- **Settings**: provider selection and credentials, media directory.

## Tests

```powershell
python -m pytest
```

39 tests cover models, timestamps, summaries, provider parameter validation, media handling, metadata, and exporters.

## Windows packaging

Build a single-file executable from PowerShell:

```powershell
.\build_windows.ps1
```

The script will:
1. Ensure FFmpeg is available (winget install or portable download).
2. Create/reuse a short-path venv at `C:\ai_ts_env` (avoids Windows long-path issues with PySide6).
3. Install dependencies and run PyInstaller (`--onefile --windowed`) with the app icon and version metadata.
4. Copy `ffmpeg.exe` beside the executable.

Output: `dist\AI Transcription Studio.exe`

The exe includes copyright/product metadata (see `version_info.txt`) and the application icon (`app_icon.ico`).

## License

MIT License — © 2026 AVAKIO SOFTWARE. See [LICENSE](LICENSE).
