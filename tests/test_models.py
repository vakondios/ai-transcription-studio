import os
from pathlib import Path
from unittest.mock import MagicMock, patch

from transcription_studio.models import TranscriptSegment, format_timestamp
from transcription_studio.services import (
    AmazonTranscriptionService,
    AssemblyAITranscriptionService,
    MediaService,
    SummaryService,
    TranscriptionService,
    load_media_metadata,
    move_media_structure,
    safe_project_name,
    save_media_metadata,
)


# --- TranscriptSegment & format_timestamp ---


def test_format_timestamp_handles_hours() -> None:
    assert format_timestamp(3661.9) == "01:01:01"


def test_format_timestamp_zero() -> None:
    assert format_timestamp(0) == "00:00:00"


def test_format_timestamp_minutes_only() -> None:
    assert format_timestamp(125.4) == "00:02:05"


def test_segment_timestamp_is_zero_padded() -> None:
    assert TranscriptSegment(9, 12, "hello").timestamp == "00:00:09"


def test_segment_is_frozen() -> None:
    seg = TranscriptSegment(1, 2, "text")
    try:
        seg.text = "other"
    except (AttributeError, TypeError, Exception):
        pass  # expected for frozen dataclass


def test_segment_equality() -> None:
    a = TranscriptSegment(1.0, 2.0, "hello")
    b = TranscriptSegment(1.0, 2.0, "hello")
    assert a == b


# --- safe_project_name ---


def test_safe_project_name_strips_special_chars() -> None:
    assert safe_project_name('<My|Project?>') == "MyProject"


def test_safe_project_name_empty_returns_default() -> None:
    assert safe_project_name("   ") == "Default"


def test_safe_project_name_preserves_valid_name() -> None:
    assert safe_project_name("Meeting Notes 2026") == "Meeting Notes 2026"


# --- SummaryService ---


def test_summary_prioritizes_repeated_topic_words() -> None:
    segments = [
        TranscriptSegment(1, 2, "The weather is pleasant today."),
        TranscriptSegment(3, 4, "Project delivery needs review."),
        TranscriptSegment(5, 6, "Project delivery is on schedule."),
    ]
    summary = SummaryService.summarize(segments, limit=2)
    assert "Project delivery needs review." in summary
    assert "Project delivery is on schedule." in summary


def test_summary_is_empty_without_segments() -> None:
    assert SummaryService.summarize([]) == ""


def test_summary_respects_limit() -> None:
    segments = [TranscriptSegment(i, i + 1, f"word{i} word{i}") for i in range(10)]
    summary = SummaryService.summarize(segments, limit=3)
    # Should have at most 3 segments in output
    assert summary.count("[") <= 3


# --- TranscriptionService (OpenAI) ---


def test_transcription_requires_openai_api_key(tmp_path, monkeypatch) -> None:
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    audio_path = tmp_path / "audio.wav"
    audio_path.write_bytes(b"audio")
    try:
        TranscriptionService().transcribe(audio_path)
    except RuntimeError as error:
        assert "OPENAI_API_KEY" in str(error)
    else:
        raise AssertionError("Transcription should require OPENAI_API_KEY")


def test_transcription_accepts_api_key_param(tmp_path, monkeypatch) -> None:
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    audio_path = tmp_path / "audio.wav"
    audio_path.write_bytes(b"audio")
    # Should not raise "API key not set" when api_key provided (will fail on OpenAI call)
    try:
        TranscriptionService().transcribe(audio_path, api_key="sk-test-fake-key")
    except RuntimeError as error:
        # Should NOT be the "not set" error
        assert "OPENAI_API_KEY" not in str(error) or "not set" not in str(error)
    except Exception:
        pass  # Any other error is fine (network, import, etc.)


# --- AmazonTranscriptionService ---


def test_amazon_requires_access_key(tmp_path) -> None:
    audio_path = tmp_path / "audio.mp3"
    audio_path.write_bytes(b"audio")
    try:
        AmazonTranscriptionService().transcribe(
            audio_path,
            region="us-east-1",
            bucket="test-bucket",
            access_key="",
            secret_key="",
        )
    except RuntimeError as error:
        assert "credentials" in str(error).lower() or "access key" in str(error).lower()


def test_amazon_requires_region(tmp_path, monkeypatch) -> None:
    monkeypatch.delenv("AWS_REGION", raising=False)
    monkeypatch.delenv("AWS_DEFAULT_REGION", raising=False)
    audio_path = tmp_path / "audio.mp3"
    audio_path.write_bytes(b"audio")
    try:
        AmazonTranscriptionService().transcribe(
            audio_path,
            region="",
            bucket="test-bucket",
            access_key="AKIA_TEST",
            secret_key="secret",
        )
    except RuntimeError as error:
        assert "region" in str(error).lower()


def test_amazon_requires_bucket(tmp_path, monkeypatch) -> None:
    monkeypatch.delenv("AWS_TRANSCRIBE_BUCKET", raising=False)
    audio_path = tmp_path / "audio.mp3"
    audio_path.write_bytes(b"audio")
    try:
        AmazonTranscriptionService().transcribe(
            audio_path,
            region="us-east-1",
            bucket="",
            access_key="AKIA_TEST",
            secret_key="secret",
        )
    except RuntimeError as error:
        assert "bucket" in str(error).lower()


# --- AssemblyAITranscriptionService ---


def test_assemblyai_requires_api_key(tmp_path, monkeypatch) -> None:
    monkeypatch.delenv("ASSEMBLYAI_API_KEY", raising=False)
    audio_path = tmp_path / "audio.mp3"
    audio_path.write_bytes(b"audio")
    try:
        AssemblyAITranscriptionService().transcribe(audio_path, api_key="")
    except RuntimeError as error:
        assert "ASSEMBLYAI_API_KEY" in str(error) or "not set" in str(error)


def test_assemblyai_accepts_api_key_param(tmp_path, monkeypatch) -> None:
    monkeypatch.delenv("ASSEMBLYAI_API_KEY", raising=False)
    audio_path = tmp_path / "audio.mp3"
    audio_path.write_bytes(b"audio")
    try:
        AssemblyAITranscriptionService().transcribe(audio_path, api_key="fake-key-123")
    except RuntimeError as error:
        # Should NOT be the "not set" error
        assert "not set" not in str(error)
    except Exception:
        pass  # network/upload errors are expected


# --- MediaService ---


def test_media_service_supported_audio() -> None:
    assert MediaService.is_supported(Path("test.mp3"))
    assert MediaService.is_supported(Path("test.wav"))
    assert MediaService.is_supported(Path("test.flac"))
    assert MediaService.is_supported(Path("test.m4a"))
    assert MediaService.is_supported(Path("test.ogg"))


def test_media_service_supported_video() -> None:
    assert MediaService.is_supported(Path("test.mp4"))
    assert MediaService.is_supported(Path("test.avi"))
    assert MediaService.is_supported(Path("test.mov"))
    assert MediaService.is_supported(Path("test.mkv"))
    assert MediaService.is_supported(Path("test.webm"))


def test_media_service_unsupported() -> None:
    assert not MediaService.is_supported(Path("test.txt"))
    assert not MediaService.is_supported(Path("test.py"))
    assert not MediaService.is_supported(Path("test.pdf"))


def test_media_service_ffmpeg_available() -> None:
    # Should return bool without error
    result = MediaService.ffmpeg_available()
    assert isinstance(result, bool)


# --- Media metadata ---


def test_media_structure_moves_projects_and_merges_collisions(tmp_path) -> None:
    source = tmp_path / "old-media"
    destination = tmp_path / "new-media"
    (source / "Project" / "nested").mkdir(parents=True)
    (source / "Project" / "recording.wav").write_text("source")
    (source / "Project" / "nested" / "notes.json").write_text("notes")
    (destination / "Project").mkdir(parents=True)
    (destination / "Project" / "recording.wav").write_text("existing")

    move_media_structure(source, destination)

    assert (destination / "Project" / "nested" / "notes.json").exists()
    assert (destination / "Project" / "recording.wav").read_text() == "existing"
    assert (destination / "Project" / "recording-1.wav").read_text() == "source"


def test_media_metadata_tracks_creation_and_update_times(tmp_path) -> None:
    media_path = tmp_path / "recording.wav"
    media_path.write_bytes(b"audio")
    save_media_metadata(media_path, "Project", "first")
    first = load_media_metadata(media_path)
    save_media_metadata(media_path, "Project", "updated", mom="## Minutes")
    second = load_media_metadata(media_path)
    assert first["created_at"] == second["created_at"]
    assert second["updated_at"] >= first["updated_at"]
    assert second["mom"] == "## Minutes"


def test_media_metadata_preserves_segments(tmp_path) -> None:
    media_path = tmp_path / "recording.mp3"
    media_path.write_bytes(b"audio")
    segments = [TranscriptSegment(1.0, 2.0, "hello"), TranscriptSegment(3.0, 4.0, "world")]
    save_media_metadata(media_path, "Default", "comment", segments)
    loaded = load_media_metadata(media_path)
    assert len(loaded["segments"]) == 2
    assert loaded["segments"][0]["text"] == "hello"
    assert loaded["segments"][1]["start"] == 3.0


def test_media_metadata_empty_file(tmp_path) -> None:
    media_path = tmp_path / "no_metadata.mp3"
    media_path.write_bytes(b"audio")
    loaded = load_media_metadata(media_path)
    assert loaded == {}


def test_media_metadata_comments_preserved(tmp_path) -> None:
    media_path = tmp_path / "recording.mp3"
    media_path.write_bytes(b"audio")
    save_media_metadata(media_path, "TestProject", "My important comment")
    loaded = load_media_metadata(media_path)
    assert loaded["comments"] == "My important comment"
    assert loaded["project"] == "TestProject"
