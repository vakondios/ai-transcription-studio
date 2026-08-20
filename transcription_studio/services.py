from __future__ import annotations

import threading
import time
import subprocess
import re
import tempfile
import wave
import os
import json
import shutil
from datetime import datetime
from pathlib import Path
from typing import Callable

from .models import TranscriptSegment
import uuid


def safe_project_name(name: str) -> str:
    cleaned = "".join(character for character in name.strip() if character not in '<>:/\\|?*"')
    return cleaned.strip(". ") or "Default"


def metadata_path(media_path: Path) -> Path:
    return media_path.with_suffix(media_path.suffix + ".json")


def save_media_metadata(
    media_path: Path,
    project: str,
    comments: str,
    segments: list[TranscriptSegment] | None = None,
    mom: str | None = None,
) -> None:
    existing = load_media_metadata(media_path)
    now = datetime.now().astimezone().isoformat(timespec="seconds")
    payload = {
        "project": project,
        "comments": comments,
        "segments": [{"start": item.start, "end": item.end, "text": item.text} for item in segments or []],
        "mom": existing.get("mom", "") if mom is None else mom,
        "created_at": existing.get("created_at", now),
        "updated_at": now,
    }
    metadata_path(media_path).write_text(json.dumps(payload, indent=2), encoding="utf-8")


def load_media_metadata(media_path: Path) -> dict:
    try:
        return json.loads(metadata_path(media_path).read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def move_media_structure(source: Path, destination: Path) -> None:
    source = source.resolve()
    destination = destination.resolve()
    if source == destination or not source.exists():
        return
    if destination.is_relative_to(source):
        raise ValueError("The new MEDIA directory cannot be inside the current MEDIA directory.")
    destination.mkdir(parents=True, exist_ok=True)

    for item in source.iterdir():
        target = destination / item.name
        if item.is_dir() and target.exists() and target.is_dir():
            move_media_structure(item, target)
            item.rmdir()
        elif target.exists():
            suffix = 1
            candidate = target.with_name(f"{target.stem}-{suffix}{target.suffix}")
            while candidate.exists():
                suffix += 1
                candidate = target.with_name(f"{target.stem}-{suffix}{target.suffix}")
            shutil.move(str(item), str(candidate))
        else:
            shutil.move(str(item), str(target))


class RecordingService:
    def __init__(self) -> None:
        self._stream = None
        self._loopback_stream = None
        self._loopback_thread: threading.Thread | None = None
        self._stop_event = threading.Event()
        self._paused = False
        self._loopback_error: str | None = None
        self._frames: list[bytes] = []
        self._lock = threading.Lock()
        self.sample_rate = 16_000
        self.channels = 1
        self._level = 0.0

    @staticmethod
    def list_input_devices() -> list[str]:
        try:
            import sounddevice
            return [
                str(device["name"])
                for device in sounddevice.query_devices()
                if device["max_input_channels"] > 0
            ]
        except (ImportError, OSError):
            return []

    @property
    def level(self) -> float:
        return self._level

    @property
    def available(self) -> bool:
        try:
            import sounddevice  # noqa: F401
        except ImportError:
            return False
        return MediaService.ffmpeg_available()

    def start(self, source: str, input_device: str | None = None) -> None:
        if not self.available:
            raise RuntimeError("SoundDevice is not installed. Install the project dependencies first.")
        import sounddevice

        self._frames.clear()
        self._stop_event.clear()
        self._paused = False
        self._loopback_error = None

        def callback(indata, _frames, _time, status) -> None:
            if status or self._paused:
                self._level = 0.0
                return
            import numpy
            buf = bytes(indata)
            arr = numpy.frombuffer(buf, dtype=numpy.int16)
            self._level = min(1.0, float(numpy.abs(arr).mean()) / 32768)
            with self._lock:
                self._frames.append(buf)

        if source in {"System audio (loopback)", "Microphone + system audio"}:
            raise RuntimeError(
                "System loopback is unavailable with the installed Windows audio driver. "
                "Choose Microphone, or choose a Stereo Mix input for system audio."
            )

        if source in {"Microphone", "Microphone + system audio"}:
            self._stream = sounddevice.RawInputStream(
                samplerate=self.sample_rate,
                channels=self.channels,
                dtype="int16",
                device=input_device,
                callback=callback,
            )
            self._stream.start()

    def pause(self) -> None:
        self._paused = True
        if self._stream is not None:
            self._stream.stop()
        if self._loopback_stream is not None:
            self._loopback_stream.stop()

    def resume(self) -> None:
        self._paused = False
        if self._stream is not None:
            self._stream.start()
        if self._loopback_stream is not None:
            self._loopback_stream.start()

    def stop(self, output_path: Path) -> Path:
        self._stop_event.set()
        self._level = 0.0
        if self._stream is not None:
            self._stream.stop()
            self._stream.close()
            self._stream = None
        if self._loopback_stream is not None:
            self._loopback_stream.stop()
            self._loopback_stream.close()
            self._loopback_stream = None
        if self._loopback_thread is not None:
            self._loopback_thread.join(timeout=2)
            self._loopback_thread = None
        if self._loopback_error:
            raise RuntimeError(f"System audio capture failed: {self._loopback_error}")
        output_path.parent.mkdir(parents=True, exist_ok=True)

        descriptor, temporary_name = tempfile.mkstemp(suffix=".wav")
        os.close(descriptor)
        temporary_wav = Path(temporary_name)
        try:
            with wave.open(str(temporary_wav), "wb") as output:
                output.setnchannels(self.channels)
                output.setsampwidth(2)
                output.setframerate(self.sample_rate)
                with self._lock:
                    output.writeframes(b"".join(self._frames))

            ffmpeg = MediaService.ffmpeg_path()
            if ffmpeg is None:
                raise RuntimeError(
                    "FFmpeg is required to save recordings as MP3. Install FFmpeg and add it to PATH."
                )
            subprocess.run(
                [
                    ffmpeg,
                    "-y",
                    "-i",
                    str(temporary_wav),
                    "-ac",
                    "1",
                    "-ar",
                    "16000",
                    "-c:a",
                    "libmp3lame",
                    "-q:a",
                    "2",
                    str(output_path),
                ],
                check=True,
                capture_output=True,
                text=True,
            )
        except (OSError, subprocess.CalledProcessError) as error:
            detail = error.stderr[-400:] if isinstance(error, subprocess.CalledProcessError) else str(error)
            raise RuntimeError(f"Could not save MP3 recording: {detail}") from error
        finally:
            temporary_wav.unlink(missing_ok=True)

        return output_path

    def abort(self) -> None:
        self._stop_event.set()
        self._level = 0.0
        if self._stream is not None:
            try:
                self._stream.stop()
                self._stream.close()
            except Exception:
                pass
            self._stream = None
        if self._loopback_stream is not None:
            try:
                self._loopback_stream.stop()
                self._loopback_stream.close()
            except Exception:
                pass
            self._loopback_stream = None
        if self._loopback_thread is not None:
            self._loopback_thread.join(timeout=2)
            self._loopback_thread = None
        self._loopback_error = None


class TranscriptionService:
    def transcribe(
        self,
        media_path: Path,
        model_name: str = "base",
        on_segment: Callable[[TranscriptSegment], None] | None = None,
        on_status: Callable[[str], None] | None = None,
        language: str | None = None,
        api_key: str | None = None,
    ) -> list[TranscriptSegment]:
        if on_status:
            on_status("Preparing media")
        prepared_path = MediaService.extract_audio(media_path) if media_path.suffix.lower() in MediaService.video_extensions else media_path
        split_chunks: list[Path] = []
        try:
            api_key = api_key or os.getenv("OPENAI_API_KEY")
            if not api_key:
                raise RuntimeError("OPENAI_API_KEY is not set. Add your OpenAI API key to the environment before transcribing.")
            try:
                from openai import OpenAI
            except ImportError as error:
                raise RuntimeError("The OpenAI package is not installed. Install the project dependencies first.") from error

            chunk_paths = [prepared_path]
            if prepared_path.stat().st_size > 20 * 1024 * 1024:
                if on_status:
                    on_status("Splitting large audio file")
                split_chunks = self._split_audio(prepared_path)
                chunk_paths = split_chunks

            all_segments: list[TranscriptSegment] = []
            time_offset = 0.0
            total_parts = len(chunk_paths)

            for index, chunk_path in enumerate(chunk_paths):
                if on_status:
                    on_status(f"Transcribing part {index + 1} of {total_parts}")

                client = OpenAI(api_key=api_key)
                if on_status:
                    on_status("Transcribing audio with Whisper")
                with chunk_path.open("rb") as audio_file:
                    response = client.audio.transcriptions.create(
                        model="whisper-1",
                        file=audio_file,
                        response_format="verbose_json",
                        language=language,
                    )
                chunk_results: list[TranscriptSegment] = []
                for segment in getattr(response, "segments", None) or []:
                    item = TranscriptSegment(float(segment.start), float(segment.end), segment.text.strip())
                    chunk_results.append(item)
                    if on_segment:
                        on_segment(item)
                if not chunk_results:
                    text = getattr(response, "text", "").strip()
                    if text:
                        chunk_results.append(TranscriptSegment(0, 0, text))
                        if on_segment:
                            on_segment(chunk_results[0])

                for segment in chunk_results:
                    adjusted = TranscriptSegment(
                        segment.start + time_offset,
                        segment.end + time_offset,
                        segment.text,
                    )
                    all_segments.append(adjusted)

                time_offset += MediaService.probe_duration(chunk_path)

            if on_status:
                on_status("Transcription complete")
            return all_segments
        finally:
            for chunk in split_chunks:
                chunk.unlink(missing_ok=True)
            if prepared_path != media_path:
                prepared_path.unlink(missing_ok=True)


class AmazonTranscriptionService:
    def transcribe(
        self,
        media_path: Path,
        language_code: str | None = None,
        on_status: Callable[[str], None] | None = None,
        access_key: str | None = None,
        secret_key: str | None = None,
        session_token: str | None = None,
        region: str | None = None,
        bucket: str | None = None,
        language_options: list[str] | None = None,
        translation_target_language: str | None = None,
    ) -> list[TranscriptSegment]:
        if on_status:
            on_status("Preparing Amazon Transcribe request")
        try:
            import boto3
        except ImportError as error:
            raise RuntimeError("boto3 is not installed. Install boto3 to use Amazon Transcribe.") from error

        region = region or os.getenv("AWS_REGION") or os.getenv("AWS_DEFAULT_REGION")
        if not region:
            raise RuntimeError("AWS_REGION is not set. Configure AWS credentials and region for Amazon Transcribe.")
        bucket = bucket or os.getenv("AWS_TRANSCRIBE_BUCKET")
        if not bucket:
            raise RuntimeError("AWS_TRANSCRIBE_BUCKET is not set. Provide an S3 bucket for Amazon Transcribe uploads.")

        language = language_code or os.getenv("AWS_TRANSCRIBE_LANGUAGE_CODE", "en-US")
        media_format = media_path.suffix.lower().lstrip(".") or "mp3"
        access_key = access_key or os.getenv("AWS_ACCESS_KEY_ID")
        secret_key = secret_key or os.getenv("AWS_SECRET_ACCESS_KEY")
        session_token = session_token or os.getenv("AWS_SESSION_TOKEN")
        if not access_key or not secret_key:
            raise RuntimeError("AWS credentials are not set. Provide access key and secret key for Amazon Transcribe.")

        session_kwargs = dict(
            aws_access_key_id=access_key,
            aws_secret_access_key=secret_key,
            region_name=region,
        )
        if session_token:
            session_kwargs["aws_session_token"] = session_token

        session = boto3.session.Session(**session_kwargs)
        s3_client = session.client("s3")
        transcribe = session.client("transcribe")

        job_id = f"ts-{uuid.uuid4().hex}"
        key = f"transcribe/{job_id}/{media_path.name}"
        transcript_key = f"{job_id}.json"

        if on_status:
            on_status("Uploading to S3 for Amazon Transcribe")
        s3_client.upload_file(str(media_path), bucket, key)

        media_uri = f"s3://{bucket}/{key}"
        if on_status:
            on_status("Starting Amazon Transcribe job")
        start_kwargs = dict(
            TranscriptionJobName=job_id,
            MediaFormat=media_format,
            Media={"MediaFileUri": media_uri},
            OutputBucketName=bucket,
        )

        if language:
            start_kwargs["LanguageCode"] = language
        else:
            start_kwargs["IdentifyLanguage"] = True
            if language_options:
                start_kwargs["LanguageOptions"] = language_options

        # Optional: if user wants translation, enable IdentifyLanguage and specify TargetLanguageCode
        if translation_target_language:
            start_kwargs.pop("LanguageCode", None)
            start_kwargs["IdentifyLanguage"] = True
            start_kwargs["TargetLanguageCode"] = translation_target_language

        transcribe.start_transcription_job(**start_kwargs)

        status = None
        attempts = 0
        while True:
            response = transcribe.get_transcription_job(TranscriptionJobName=job_id)
            status = response["TranscriptionJob"]["TranscriptionJobStatus"]
            if status in {"COMPLETED", "FAILED"}:
                break
            attempts += 1
            if attempts > 240:
                raise RuntimeError("Amazon Transcribe job timed out.")
            time.sleep(2)

        if status == "FAILED":
            reason = response["TranscriptionJob"].get("FailureReason", "Unknown error")
            # Cleanup even on failure
            try:
                s3_client.delete_object(Bucket=bucket, Key=key)
                s3_client.delete_object(Bucket=bucket, Key=transcript_key)
            except Exception:
                pass
            raise RuntimeError(f"Amazon Transcribe failed: {reason}")

        fd, temp_name = tempfile.mkstemp(suffix=".json")
        os.close(fd)
        local_json = Path(temp_name)
        try:
            s3_client.download_file(bucket, transcript_key, str(local_json))
            data = json.loads(local_json.read_text(encoding="utf-8"))
            transcripts = data.get("results", {}).get("transcripts", [])
            if not transcripts:
                print("Amazon Transcribe: no transcripts found in result")
                return []
            text = transcripts[0].get("transcript", "").strip()
            if not text:
                print("Amazon Transcribe: transcript text empty")
                return []
            print(f"Amazon Transcribe: received transcript length={len(text)}")
            return [TranscriptSegment(0.0, 0.0, text)]
        finally:
            local_json.unlink(missing_ok=True)
            # Best-effort cleanup of uploaded media and transcript JSON in S3
            try:
                s3_client.delete_object(Bucket=bucket, Key=key)
            except Exception:
                pass
            try:
                s3_client.delete_object(Bucket=bucket, Key=transcript_key)
            except Exception:
                pass


class AssemblyAITranscriptionService:
    def transcribe(
        self,
        media_path: Path,
        language_code: str | None = None,
        on_segment: Callable[[TranscriptSegment], None] | None = None,
        on_status: Callable[[str], None] | None = None,
        api_key: str | None = None,
    ) -> list[TranscriptSegment]:
        if on_status:
            on_status("Uploading to AssemblyAI")
        try:
            import assemblyai as aai
        except ImportError as error:
            raise RuntimeError("assemblyai package is not installed. Install dependencies.") from error

        api_key = api_key or os.getenv("ASSEMBLYAI_API_KEY")
        if not api_key:
            raise RuntimeError("ASSEMBLYAI_API_KEY is not set.")

        aai.settings.api_key = api_key
        transcriber = aai.Transcriber()

        try:
            upload_url = transcriber.upload_file(str(media_path))
        except Exception as exc:
            raise RuntimeError(f"AssemblyAI upload failed: {exc}") from exc

        if on_status:
            on_status("Submitting AssemblyAI job")

        try:
            config = aai.TranscriptionConfig(
                speaker_labels=True,
                language_detection=False if language_code else True,
                language_code=language_code if language_code else None,
            )
            transcript = transcriber.transcribe(upload_url, config)
        except Exception as exc:
            raise RuntimeError(f"AssemblyAI transcription failed: {exc}") from exc

        if transcript.status != "completed":
            raise RuntimeError(f"AssemblyAI job not completed: {transcript.status}")

        segments: list[TranscriptSegment] = []

        utterances = getattr(transcript, "utterances", None) or []
        if utterances:
            for utt in utterances:
                start = float(getattr(utt, "start", 0.0) or 0.0) / 1000.0
                end = float(getattr(utt, "end", 0.0) or 0.0) / 1000.0
                speaker = getattr(utt, "speaker", None)
                text = getattr(utt, "text", "").strip()
                if not text:
                    continue
                label = f"SPK_{speaker}" if speaker is not None else ""
                body = f"{label}: {text}" if label else text
                seg = TranscriptSegment(start, end, body)
                segments.append(seg)
                if on_segment:
                    on_segment(seg)

        if not segments:
            words = getattr(transcript, "words", None) or []
            for w in words:
                start = float(getattr(w, "start", 0.0) or 0.0) / 1000.0
                end = float(getattr(w, "end", 0.0) or 0.0) / 1000.0
                speaker = getattr(w, "speaker", None)
                text = getattr(w, "text", "").strip()
                if not text:
                    continue
                label = f"SPK_{speaker}" if speaker is not None else ""
                body = f"{label}: {text}" if label else text
                seg = TranscriptSegment(start, end, body)
                segments.append(seg)
                if on_segment:
                    on_segment(seg)

        if on_status:
            on_status("Transcription complete")
        return segments

    def _split_audio(self, path: Path) -> list[Path]:
        ffmpeg = MediaService.ffmpeg_path()
        if ffmpeg is None:
            raise RuntimeError(
                "FFmpeg is required to split large audio files. Install FFmpeg and add it to PATH."
            )
        ext = path.suffix
        output_pattern = str(path.parent / f"{path.stem}_part_%03d{ext}")
        subprocess.run(
            [
                ffmpeg,
                "-y",
                "-i",
                str(path),
                "-f",
                "segment",
                "-segment_time",
                "480",
                "-c",
                "copy",
                output_pattern,
            ],
            check=True,
            capture_output=True,
            text=True,
        )
        return sorted(path.parent.glob(f"{path.stem}_part_*{ext}"))


class SummaryService:
    stop_words = {
        "a", "an", "and", "are", "as", "at", "be", "by", "for", "from", "has", "in",
        "is", "it", "of", "on", "or", "that", "the", "this", "to", "was", "we", "with",
    }

    @classmethod
    def summarize(cls, segments: list[TranscriptSegment], limit: int = 5) -> str:
        if not segments:
            return ""
        words = [
            word.lower()
            for segment in segments
            for word in re.findall(r"[A-Za-z0-9']+", segment.text)
            if word.lower() not in cls.stop_words
        ]
        frequencies = {word: words.count(word) for word in set(words)}
        ranked = sorted(
            enumerate(segments),
            key=lambda item: sum(frequencies.get(word.lower(), 0) for word in re.findall(r"[A-Za-z0-9']+", item[1].text)),
            reverse=True,
        )
        selected = sorted((index for index, _segment in ranked[:limit]))
        return "\n\n".join(f"[{segments[index].timestamp}]  {segments[index].text}" for index in selected)

    @staticmethod
    def generate_mom(segments: list[TranscriptSegment]) -> str:
        api_key = os.getenv("OPENAI_API_KEY")
        if not api_key:
            raise RuntimeError("OPENAI_API_KEY is not set. Save your API key in Settings before generating a MoM.")
        try:
            from openai import OpenAI
        except ImportError as error:
            raise RuntimeError("The OpenAI package is not installed. Install the project dependencies first.") from error
        transcript = "\n".join(f"[{segment.timestamp}] {segment.text}" for segment in segments)
        prompt = (
            "Prepare professional Minutes of Meeting from this transcript. Include a short title, "
            "date or timing if available, attendees only if explicitly mentioned, key discussion points, "
            "decisions, action items with owners and due dates when stated, and open questions. "
            "Do not invent facts. Use clear Markdown headings and bullet lists.\n\nTranscript:\n"
            + transcript
        )
        client = OpenAI(api_key=api_key)
        response = client.responses.create(model="gpt-5.4-mini", input=prompt, store=False)
        return response.output_text.strip()


class MediaService:
    audio_extensions = {".wav", ".mp3", ".flac", ".m4a", ".aac", ".ogg"}
    video_extensions = {".mp4", ".avi", ".mov", ".mkv", ".webm"}

    @staticmethod
    def is_supported(path: Path) -> bool:
        return path.suffix.lower() in MediaService.audio_extensions | MediaService.video_extensions

    @staticmethod
    def ffmpeg_available() -> bool:
        return MediaService.ffmpeg_path() is not None

    @staticmethod
    def ffmpeg_path() -> str | None:
        from shutil import which

        discovered = which("ffmpeg")
        if discovered:
            return discovered
        local_app_data = os.getenv("LOCALAPPDATA")
        if local_app_data:
            matches = sorted(Path(local_app_data).glob("Microsoft\\WinGet\\Packages\\Gyan.FFmpeg.Shared_*\\ffmpeg-*\\bin\\ffmpeg.exe"))
            if matches:
                return str(matches[-1])
        bundled = Path(sys.executable).parent / "ffmpeg.exe"
        if bundled.exists():
            return str(bundled)
        return None

    @staticmethod
    def extract_audio(video_path: Path) -> Path:
        ffmpeg = MediaService.ffmpeg_path()
        if ffmpeg is None:
            raise RuntimeError("FFmpeg is required to extract voice from WebM/video files. Install FFmpeg and add it to PATH.")
        descriptor, temporary_name = tempfile.mkstemp(suffix=".wav")
        Path(temporary_name).unlink(missing_ok=True)
        try:
            subprocess.run(
                [
                    ffmpeg, "-y", "-i", str(video_path), "-map", "0:a:0", "-vn",
                    "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", temporary_name,
                ],
                check=True,
                capture_output=True,
                text=True,
            )
        except (OSError, subprocess.CalledProcessError) as error:
            Path(temporary_name).unlink(missing_ok=True)
            detail = error.stderr[-400:] if isinstance(error, subprocess.CalledProcessError) else str(error)
            raise RuntimeError(f"FFmpeg could not extract audio: {detail}") from error
        finally:
            import os
            os.close(descriptor)
        return Path(temporary_name)

    @staticmethod
    def probe_duration(path: Path) -> float:
        ffmpeg = MediaService.ffmpeg_path()
        if ffmpeg is None:
            raise RuntimeError("FFmpeg is required to inspect media duration.")
        try:
            result = subprocess.run(
                [ffmpeg, "-i", str(path)],
                capture_output=True,
                text=True,
                check=False,
            )
        except (OSError, subprocess.CalledProcessError) as error:
            raise RuntimeError(f"Could not inspect media duration: {error}") from error
        match = re.search(r"Duration: (\d+):(\d+):(\d+)\.(\d+)", result.stderr)
        if not match:
            return 0.0
        hours, minutes, seconds, centiseconds = match.groups()
        return int(hours) * 3600 + int(minutes) * 60 + int(seconds) + int(centiseconds) / 100
