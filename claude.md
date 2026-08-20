# CLAUDE.md

## Project Name

AI Transcription Studio

---

## Objective

A professional Python desktop application for recording, transcribing, summarizing, and exporting audio. Supports multiple transcription providers (cloud-based) and local recording from microphone or system audio.

---

## Tech Stack

### Language
- Python 3.12+

### GUI
- PySide6

### Transcription Services (selectable in Settings)
- **OpenAI** — Whisper API (cloud)
- **Amazon Transcribe** — AWS S3 upload + Transcribe job (cloud)
- **AssemblyAI** — Official Python SDK, pre-recorded with diarization and language auto-detect (cloud)

### Audio Processing
- FFmpeg (bundled with executable)
- Pydub

### Recording
- SoundDevice
- SoundCard

### Video Processing
- FFmpeg
- ffmpeg-python

### Export
- python-docx (DOCX)
- Plain text
- SRT subtitles

### Dependencies
- boto3 (Amazon)
- assemblyai (AssemblyAI SDK)
- openai (OpenAI SDK)

---

## Architecture

```
transcription_studio/
├── __main__.py        # Entry point
├── ui.py              # PySide6 GUI (MainWindow, threads, settings)
├── services.py        # TranscriptionService, AmazonTranscriptionService,
│                      #   AssemblyAITranscriptionService, RecordingService,
│                      #   MediaService, SummaryService
├── models.py          # TranscriptSegment dataclass
└── exporters.py       # write_text, write_srt, write_docx
```

### Key Classes

| Class | Purpose |
|-------|---------|
| `RecordingService` | Microphone/system audio capture via SoundDevice |
| `TranscriptionService` | OpenAI Whisper API transcription |
| `AmazonTranscriptionService` | AWS Transcribe (S3 upload → job → poll → download) |
| `AssemblyAITranscriptionService` | AssemblyAI SDK (upload → transcribe with diarization) |
| `MediaService` | FFmpeg probing, audio extraction, format support |
| `SummaryService` | Extractive summary + OpenAI MoM generation |
| `MainWindow` | Full GUI: Capture, Workspace, Settings tabs |

---

## Features

### Capture Tab
- Input source selection: Microphone / System audio (loopback) / Microphone + system audio
- Device selection dropdown
- Project management (create/select)
- Start / Pause / Stop and save controls
- Live input level meter
- Session timer

### Workspace Tab
- Recording list with search
- Audio playback (Play/Stop, position slider, time display)
- Generate Transcript button (uses selected provider)
- Generate MoM (Minutes of Meeting via OpenAI)
- Transcript / MoM / Comment tabs
- Export: plain text, SRT subtitles, DOCX document
- Delete recording
- Comment per recording with timestamps

### Settings Tab
- **Transcription service** selector (OpenAI / Amazon / AssemblyAI)
  - Only the selected provider's settings are visible
- **OpenAI**: API key
- **Amazon Transcribe**: Region, Bucket, Language, Language options (comma-separated), Multi-language detection checkbox, Access Key, Secret Key, Session Token (optional)
- **AssemblyAI**: API key
- **MEDIA directory**: configurable storage path

### Transcription Providers

#### OpenAI Whisper
- Uses `client.audio.transcriptions.create` (not translations)
- Supports optional language hint
- Chunked upload for files > 20MB
- API key passed from settings (not env)

#### Amazon Transcribe
- Uploads to S3, starts transcription job, polls for completion
- Supports `IdentifyLanguage=True` with `LanguageOptions` for multi-language
- Cleans up S3 objects after completion/failure
- Credentials: Access Key + Secret Key (session token optional)
- All params passed from settings directly

#### AssemblyAI
- Uses official `assemblyai` Python SDK
- `TranscriptionConfig` with `speaker_labels=True`, `language_detection=True`
- Returns speaker-labeled utterances with timestamps
- API key passed from settings

### Single Instance
- QSharedMemory guard prevents multiple instances
- Auto-recovers from stale segments (crashed prior instance)

### Build
- `build_windows.ps1` script
- Short-path venv at `C:\ai_ts_env` (avoids Windows long path issues)
- PyInstaller `--onefile --windowed`
- FFmpeg bundled beside executable
- Output: `dist/AI Transcription Studio.exe`

---

## UI Theme
- Dark theme with gold (#f7c873) accents
- Styled QMessageBox (dark background, gold text)
- Confirmation dialogs on all Save actions
- Copyright label: © AVAKIO SOFTWARE (bottom-right footer)

---

## Configuration Storage
- QSettings ("AITranscriptionStudio") for all credentials and preferences
- No reliance on environment variables at runtime; settings passed directly to services
- Env vars hydrated on startup as fallback only

---

## Recording Output
- Recordings saved as MP3 (converted from WAV via FFmpeg)
- Metadata stored as `.mp3.json` sidecar (project, comments, segments, MoM, timestamps)
- Organized by project subdirectories under MEDIA root

---

## Build & Run

```powershell
# Development
.venv\Scripts\python.exe -m transcription_studio

# Build executable
powershell -ExecutionPolicy Bypass -File build_windows.ps1

# Run executable
dist\AI Transcription Studio.exe
```
