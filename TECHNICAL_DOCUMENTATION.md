# AI Transcription Studio — Technical Documentation

## 1. Overview

AI Transcription Studio is a Windows desktop application built with Python and PySide6. It captures audio from microphone or system sources, transcribes media using selectable cloud providers (OpenAI Whisper, Amazon Transcribe, AssemblyAI), generates Minutes of Meeting summaries, and exports transcripts in multiple formats.

- **Version**: 0.1.0
- **Python**: >= 3.12
- **Platform**: Windows 11 (primary target)
- **Company**: AVAKIO SOFTWARE
- **Status**: Active development

---

## 2. Architecture

### 2.1 Package Layout

```
transcription_studio/
├── __init__.py          # Package metadata, version string
├── __main__.py          # CLI entry point → ui.run()
├── models.py            # Data models (TranscriptSegment)
├── services.py          # Business logic (recording, transcription providers,
│                        #   media, summary)
├── ui.py                # PySide6 GUI (MainWindow, QThread workers, settings)
└── exporters.py         # TXT, SRT, DOCX export

launcher.py              # PyInstaller entry point (single-file Windows build)
build_windows.ps1        # Build script with FFmpeg, venv, PyInstaller
pyproject.toml           # Project metadata, dependencies, optional groups
tests/
├── test_models.py       # Model, timestamp, summary, media, metadata tests
└── test_exporters.py    # TXT, SRT, DOCX export tests
```

### 2.2 Entry Points

| Entry | Purpose |
|---|---|
| `python -m transcription_studio` | Development run |
| `transcription-studio` (console script) | Installed run via `pyproject.toml` scripts |
| `launcher.py` | PyInstaller single-file build |
| `dist\AI Transcription Studio.exe` | Packaged Windows executable |

---

## 3. Core Data Model

### `TranscriptSegment` (`models.py`)

```python
@dataclass(frozen=True)
class TranscriptSegment:
    start: float   # Start time in seconds
    end: float     # End time in seconds
    text: str      # Transcribed text
```

- **`timestamp` property**: Returns zero-padded `HH:MM:SS` string from `start`.
- **`format_timestamp(seconds)`**: Utility to format seconds → `HH:MM:SS`.

Segments are the universal data structure for transcripts, exports, and metadata persistence.

---

## 4. Services Layer

### 4.1 `RecordingService` (`services.py`)

Captures microphone audio using **SoundDevice**.

**Key details**:
- Sample rate: 16 kHz, mono, int16 PCM.
- Output: WAV via `wave` module, converted to MP3 via FFmpeg.
- Thread-safe frame buffering with `threading.Lock`.
- Audio level monitoring via numpy RMS (0.0 – 1.0).
- Supports pause/resume.
- **System loopback**: Raises `RuntimeError` when selected without a loopback-capable device (Stereo Mix or virtual audio cable required).

**Public API**:
- `list_input_devices()` → `list[str]`
- `start(source, input_device)`
- `pause()` / `resume()`
- `stop(output_path)` → writes WAV, converts to MP3, returns `Path`
- `abort()` — discards frames, cleans up streams

### 4.2 `TranscriptionService` (`services.py`) — OpenAI Provider

Uploads audio to **OpenAI Whisper API** (`whisper-1` model) for transcription (not translation).

**Parameters**:
- `api_key` — passed from settings (not env)
- `language` — optional language hint (e.g., `'el'` for Greek); `None` for auto-detect
- `on_segment` / `on_status` callbacks

**Flow**:
1. Extract audio if video format.
2. Split files > 20 MB into 480-second chunks via FFmpeg.
3. Upload each chunk to `client.audio.transcriptions.create(model="whisper-1", response_format="verbose_json", language=...)`.
4. Parse `response.segments` into `TranscriptSegment` list with time offset accumulation.
5. Yield segments via `on_segment` callback.
6. Clean up temporary/split files.

### 4.3 `AmazonTranscriptionService` (`services.py`) — Amazon Provider

Uses **AWS Transcribe** via boto3 (S3 upload → start job → poll → download result → cleanup).

**Parameters** (all passed from settings, not env):
- `access_key`, `secret_key` — IAM credentials (required)
- `session_token` — optional STS session token
- `region` — AWS region (e.g., `eu-central-1`)
- `bucket` — S3 bucket for uploads/outputs
- `language_code` — explicit language or `None` for auto-detect
- `language_options` — list of language codes for `IdentifyLanguage` narrowing

**Flow**:
1. Create boto3 Session with explicit credentials.
2. Upload media to `s3://{bucket}/transcribe/{job_id}/{filename}`.
3. Start transcription job:
   - If `language_code` provided → `LanguageCode` param.
   - If `None` → `IdentifyLanguage=True` + optional `LanguageOptions`.
4. Poll `get_transcription_job` every 2s (max 240 attempts / 8 min timeout).
5. Download result JSON from S3 (`{job_id}.json`).
6. Parse `results.transcripts[0].transcript` into single `TranscriptSegment`.
7. **Cleanup**: Delete uploaded media and transcript JSON from S3 (best-effort, even on failure).

**IAM Permissions Required**:
- `transcribe:StartTranscriptionJob`, `transcribe:GetTranscriptionJob`
- `s3:PutObject`, `s3:GetObject`, `s3:DeleteObject` on bucket path `transcribe/*`

### 4.4 `AssemblyAITranscriptionService` (`services.py`) — AssemblyAI Provider

Uses the official **assemblyai** Python SDK for pre-recorded transcription with speaker diarization and language auto-detection.

**Parameters**:
- `api_key` — AssemblyAI API key (passed from settings)
- `language_code` — optional; if provided, disables auto-detection

**Flow**:
1. Set `aai.settings.api_key`.
2. Upload file via `transcriber.upload_file(path)`.
3. Transcribe with `TranscriptionConfig(speaker_labels=True, language_detection=True/False, language_code=...)`.
4. Parse `transcript.utterances` (preferred) or `transcript.words` into segments with speaker labels and millisecond timestamps (converted to seconds).
5. Emit segments via `on_segment` callback.

**Output format**: `SPK_A: text` with start/end timestamps per utterance.

**Authorization**: Raw API key in header (no `Bearer` prefix) — handled by SDK.

### 4.5 `MediaService` (`services.py`)

Handles media file operations.

- **Supported audio**: `.wav`, `.mp3`, `.flac`, `.m4a`, `.aac`, `.ogg`
- **Supported video**: `.mp4`, `.avi`, `.mov`, `.mkv`, `.webm`
- **FFmpeg discovery order**:
  1. `ffmpeg` in PATH
  2. WinGet package (`Gyan.FFmpeg.Shared_*`) under `%LOCALAPPDATA%`
  3. Bundled `ffmpeg.exe` beside the executable
- **`extract_audio(video_path)`**: Converts video to mono 16 kHz WAV.
- **`probe_duration(path)`**: Returns duration in seconds via FFmpeg probe.
- **`ffmpeg_available()`**: Boolean check.

### 4.6 `SummaryService` (`services.py`)

**Local summarization** (extractive):
- Removes stop words, ranks segments by term frequency.
- Returns top N segments with timestamps.

**Minutes of Meeting (MoM)** (via OpenAI):
- Model: `gpt-5.4-mini`
- Structured prompt requesting: title, attendees, discussion points, decisions, action items, open questions.
- Requires OpenAI API key.

---

## 5. GUI Layer (`ui.py`)

### 5.1 Framework

- **PySide6** (Qt for Python)
- Inline stylesheet dark theme in `apply_style()`.
- Gold accent color: `#f7c873`

### 5.2 MainWindow — Three Tabs

| Tab | Purpose |
|---|---|
| **Capture** | Select input source/device/project; record, pause, stop; view elapsed time and input level. |
| **Workspace** | Import media, browse recordings (search), transcribe, generate MoM, playback, export (TXT/SRT/DOCX), comment, delete. |
| **Settings** | Transcription service selector with provider-specific fields; MEDIA directory. |

### 5.3 Settings — Provider Visibility

When the user selects a transcription service (OpenAI / Amazon / AssemblyAI), only that provider's configuration fields are visible. Others are hidden including their labels.

**OpenAI settings**: API key
**Amazon settings**: Region, Bucket, Language, Language options, Multi-language detection checkbox, Access Key, Secret Key, Session Token
**AssemblyAI settings**: API key
**Common**: MEDIA directory (always visible)

All Save buttons show a confirmation QMessageBox.

### 5.4 Threading Model

| Thread | Purpose |
|---|---|
| `TranscriptionThread` | Routes to OpenAI/Amazon/AssemblyAI based on provider; passes credentials from settings |
| `DeviceDiscoveryThread` | Queries SoundDevice for input devices |
| `MediaImportThread` | Copies/imports media, extracts audio for video |
| `MomThread` | Calls `SummaryService.generate_mom()` |

### 5.5 Audio Playback

- `QMediaPlayer` + `QAudioOutput`
- Play/pause, stop, position slider, time display (`MM:SS / MM:SS`)

### 5.6 Single Instance Guard

- Uses `QSharedMemory("AITranscriptionStudioSingleton")`
- If creation fails: attempts to attach+detach stale segment (handles crashed prior instance), then retries creation
- Only blocks if a live instance truly holds the memory

### 5.7 State Management

`QSettings("AITranscriptionStudio", "AITranscriptionStudio")` persists:

| Key | Purpose |
|---|---|
| `transcription_service` | Selected provider (OpenAI/Amazon/AssemblyAI) |
| `openai_api_key` | OpenAI API key |
| `aws_region` | AWS region |
| `aws_transcribe_bucket` | S3 bucket |
| `aws_transcribe_language` | Default language code |
| `aws_language_options` | Comma-separated language codes for detection |
| `aws_detect_language` | "true"/"false" for IdentifyLanguage |
| `aws_access_key_id` | AWS access key |
| `aws_secret_access_key` | AWS secret key |
| `aws_session_token` | AWS session token (optional) |
| `assemblyai_api_key` | AssemblyAI API key |
| `media_directory` | Custom MEDIA root path |

Credentials are passed directly from settings to services — no runtime reliance on environment variables.

---

## 6. Metadata Persistence

Each media file has a sidecar JSON file:

```
Recording-2026_08_18-14_10_42.mp3
Recording-2026_08_18-14_10_42.mp3.json
```

**JSON schema**:

```json
{
  "project": "string",
  "comments": "string",
  "segments": [{"start": float, "end": float, "text": "string"}],
  "mom": "string",
  "created_at": "ISO-8601",
  "updated_at": "ISO-8601"
}
```

Functions:
- `save_media_metadata(path, project, comments, segments, mom)` — preserves `created_at`, updates `updated_at`.
- `load_media_metadata(path)` → `dict`.

---

## 7. Exporters

### 7.1 `write_text(segments, path)`

Plain text with timestamps:
```
[00:00:01]  Hello local world
```

### 7.2 `write_srt(segments, path)`

SubRip subtitles:
```
1
00:00:01,000 --> 00:00:03,000
Hello local world
```

### 7.3 `write_docx(segments, path)`

Word document via `python-docx`:
- Heading: "Transcript"
- Each segment: bold timestamp + normal text.

---

## 8. Project Organization

### 8.1 Projects

- Media organized under `MEDIA_ROOT / <ProjectName> /`.
- Projects are auto-discovered as subdirectories.
- Default project: `Default`.
- Project names sanitized (removes `<>:"/\|?*`).

### 8.2 Moving Media Directory

`move_media_structure(source, destination)`:
- Recursively moves project folders.
- Merges existing directories.
- Renames colliding files with `-1`, `-2`, etc. suffixes.
- Prevents moving into a subdirectory of itself.

---

## 9. Dependencies

### 9.1 Core (`pyproject.toml` dependencies)

| Package | Purpose |
|---|---|
| `PySide6 >= 6.7` | GUI framework |
| `openai >= 1.0` | Whisper API + MoM generation |
| `boto3 >= 1.34` | Amazon Transcribe + S3 |
| `assemblyai >= 0.36` | AssemblyAI SDK |
| `sounddevice >= 0.5` | Microphone recording |
| `soundcard >= 0.2` | System loopback (future) |
| `pydub >= 0.25` | Audio manipulation |
| `ffmpeg-python >= 0.2` | FFmpeg wrapper |
| `python-docx >= 1.1` | DOCX export |

### 9.2 Optional Groups

| Group | Packages |
|---|---|
| `ai` | `pyannote.audio`, `transformers`, `sentence-transformers` |
| `local` | `faster-whisper` |
| `dev` | `pytest >= 8.0` |
| `build` | `pyinstaller >= 6.10` |

---

## 10. Testing

```powershell
python -m pytest
```

**Coverage areas**:
- `test_models.py`: Timestamp formatting, segment model, local summarization ranking, media metadata timestamps, media directory migration.
- `test_exporters.py`: TXT/SRT file content, DOCX document creation.

---

## 11. Windows Packaging

### 11.1 Build Script (`build_windows.ps1`)

**Steps**:
1. **Ensure-FFmpeg**: Checks PATH → tries winget install → downloads portable build to `.tools/ffmpeg`.
2. **Create short-path venv** at `C:\ai_ts_env` (avoids Windows long path limits with PySide6).
3. **Install dependencies**: `pip install -e ".[build]"` in the short-path venv.
4. **PyInstaller build**:
   - `--noconfirm --clean`
   - `--onefile --windowed`
   - Excludes: `torch`, `torchaudio`, `torchvision`, `tensorflow`, `transformers`, `pyannote`, `pytest`
   - Entry point: `launcher.py`
5. **Bundle FFmpeg**: Copies `ffmpeg.exe` to `dist/` beside the executable.

**Output**: `dist\AI Transcription Studio.exe`

### 11.2 Run

```powershell
powershell -ExecutionPolicy Bypass -File build_windows.ps1
```

### 11.3 Packaging Notes

- FFmpeg is bundled beside the executable for runtime discovery.
- No environment variables required — all credentials stored in QSettings.
- Short-path venv avoids PySide6 long-path installation failures.
- Build size: ~380 MB (includes PySide6, boto3/botocore, assemblyai, numpy).

---

## 12. External Services

### 12.1 FFmpeg

Required for: audio extraction from video, large file splitting, WAV→MP3 conversion.

Discovery order:
1. `ffmpeg` in PATH.
2. WinGet-installed `Gyan.FFmpeg.Shared_*` under `%LOCALAPPDATA%\Microsoft\WinGet\Packages\`.
3. `ffmpeg.exe` in same directory as the running executable.

### 12.2 OpenAI API

- Transcription: `whisper-1` model, `audio.transcriptions.create`, verbose JSON response.
- MoM generation: `gpt-5.4-mini` model via `responses.create`.
- API key stored in QSettings and passed to services.

### 12.3 Amazon Transcribe

- Requires: S3 bucket, IAM credentials (access key + secret key), region.
- Optional: session token, language options for multi-language detection.
- Supports `IdentifyLanguage=True` with `LanguageOptions` constraint.
- Files cleaned from S3 after job completion.

### 12.4 AssemblyAI

- Requires: API key (from https://www.assemblyai.com/dashboard).
- Uses official Python SDK (`assemblyai` package).
- Features: speaker diarization (`speaker_labels=True`), automatic language detection.
- Returns utterance-level segments with speaker labels and millisecond-precision timestamps.

---

## 13. UI Theme & Branding

- Dark background: `#101820`
- Panel background: `#162027` / `#182832`
- Gold accent: `#f7c873` (titles, active buttons, checkbox labels)
- Muted text: `#b4c4cc`
- Status pill: green on dark (`#9fe2c8` on `#204c4b`)
- Active buttons: gold background with dark text
- QMessageBox: dark background, gold text, gold buttons
- Copyright footer (right-aligned): `© AVAKIO SOFTWARE`
- Button spacing: 10px between controls

---

## 14. Known Limitations

| Limitation | Detail |
|---|---|
| System loopback | Requires Stereo Mix or virtual audio cable; raises error otherwise |
| Amazon multi-language | `IdentifyLanguage` detects dominant language only (not per-segment switching) |
| Real-time transcription | Not implemented; transcription is post-recording |
| Local transcription | Faster-Whisper adapter optional, not wired by default |
| Platform | Windows-focused; no macOS/Linux packaging |
| Bundle size | ~380 MB due to PySide6 + AWS SDK |

---

## 15. Development

### 15.1 Setup

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
```

### 15.2 Run

```powershell
python -m transcription_studio
```

### 15.3 Test

```powershell
python -m pytest
```

### 15.4 Build Executable

```powershell
powershell -ExecutionPolicy Bypass -File build_windows.ps1
```

---

## 16. Future Work

- [ ] Speaker diarization for OpenAI/Amazon (currently AssemblyAI only)
- [ ] Real-time/streaming transcription
- [ ] Local Faster-Whisper integration (offline mode)
- [ ] System audio loopback via virtual audio cable auto-setup
- [ ] Cross-platform packaging (macOS, Linux)
- [ ] Per-segment language tagging for mixed-language audio
- [ ] Configurable speech models per provider
- [ ] Transcript editing in the Workspace tab
