from pathlib import Path

from transcription_studio.exporters import write_docx, write_srt, write_text
from transcription_studio.models import TranscriptSegment


# --- Plain text export ---


def test_text_export_contains_timestamp_and_text(tmp_path) -> None:
    segments = [TranscriptSegment(1, 3.5, "Hello local world")]
    text_path = write_text(segments, tmp_path / "transcript.txt")
    content = text_path.read_text()
    assert "[00:00:01] Hello local world" in content


def test_text_export_multiple_segments(tmp_path) -> None:
    segments = [
        TranscriptSegment(0, 2, "First segment"),
        TranscriptSegment(5, 8, "Second segment"),
        TranscriptSegment(3661, 3665, "After one hour"),
    ]
    text_path = write_text(segments, tmp_path / "transcript.txt")
    content = text_path.read_text()
    assert "[00:00:00]" in content
    assert "[00:00:05]" in content
    assert "[01:01:01]" in content
    assert "First segment" in content
    assert "Second segment" in content
    assert "After one hour" in content


def test_text_export_empty_segments(tmp_path) -> None:
    text_path = write_text([], tmp_path / "empty.txt")
    assert text_path.exists()
    assert text_path.read_text().strip() == ""


# --- SRT export ---


def test_srt_export_contains_timing(tmp_path) -> None:
    segments = [TranscriptSegment(1, 3.5, "Hello local world")]
    srt_path = write_srt(segments, tmp_path / "captions.srt")
    content = srt_path.read_text()
    assert "00:00:01,000 --> 00:00:03,000" in content or "00:00:01,000 --> 00:00:03,500" in content
    assert "Hello local world" in content


def test_srt_export_sequence_numbers(tmp_path) -> None:
    segments = [
        TranscriptSegment(0, 1, "First"),
        TranscriptSegment(2, 3, "Second"),
        TranscriptSegment(4, 5, "Third"),
    ]
    srt_path = write_srt(segments, tmp_path / "captions.srt")
    content = srt_path.read_text()
    lines = content.strip().split("\n")
    # SRT has sequence numbers starting at 1
    assert "1" in lines[0]


def test_srt_export_empty_segments(tmp_path) -> None:
    srt_path = write_srt([], tmp_path / "empty.srt")
    assert srt_path.exists()


# --- DOCX export ---


def test_docx_export_creates_a_document(tmp_path) -> None:
    path = write_docx([TranscriptSegment(1, 2, "Hello document")], tmp_path / "transcript.docx")
    assert path.exists()
    assert path.stat().st_size > 0


def test_docx_export_multiple_segments(tmp_path) -> None:
    segments = [
        TranscriptSegment(0, 1, "First paragraph"),
        TranscriptSegment(2, 3, "Second paragraph"),
        TranscriptSegment(4, 5, "Third paragraph"),
    ]
    path = write_docx(segments, tmp_path / "multi.docx")
    assert path.exists()
    assert path.stat().st_size > 0


def test_docx_export_empty_segments(tmp_path) -> None:
    path = write_docx([], tmp_path / "empty.docx")
    assert path.exists()


# --- Speaker-labeled segments (AssemblyAI format) ---


def test_text_export_with_speaker_labels(tmp_path) -> None:
    segments = [
        TranscriptSegment(0.5, 3.2, "SPK_A: Hello everyone"),
        TranscriptSegment(3.5, 6.0, "SPK_B: Hi there, welcome"),
    ]
    text_path = write_text(segments, tmp_path / "diarized.txt")
    content = text_path.read_text()
    assert "SPK_A: Hello everyone" in content
    assert "SPK_B: Hi there, welcome" in content


def test_srt_export_with_speaker_labels(tmp_path) -> None:
    segments = [
        TranscriptSegment(0.5, 3.2, "SPK_A: Hello everyone"),
        TranscriptSegment(3.5, 6.0, "SPK_B: Hi there"),
    ]
    srt_path = write_srt(segments, tmp_path / "diarized.srt")
    content = srt_path.read_text()
    assert "SPK_A: Hello everyone" in content
    assert "SPK_B: Hi there" in content
