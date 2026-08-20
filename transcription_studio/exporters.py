from pathlib import Path

from .models import TranscriptSegment, format_timestamp


def write_srt(segments: list[TranscriptSegment], path: Path) -> Path:
    lines = []
    for index, segment in enumerate(segments, start=1):
        lines.extend([
            str(index),
            f"{format_timestamp(segment.start)},000 --> {format_timestamp(segment.end)},000",
            segment.text,
            "",
        ])
    path.write_text("\n".join(lines), encoding="utf-8")
    return path


def write_text(segments: list[TranscriptSegment], path: Path) -> Path:
    content = "\n\n".join(f"[{segment.timestamp}] {segment.text}" for segment in segments)
    path.write_text(content + ("\n" if content else ""), encoding="utf-8")
    return path


def write_docx(segments: list[TranscriptSegment], path: Path) -> Path:
    try:
        from docx import Document
    except ImportError as error:
        raise RuntimeError("python-docx is not installed. Install the project dependencies first.") from error

    document = Document()
    document.add_heading("Transcript", level=1)
    for segment in segments:
        paragraph = document.add_paragraph()
        paragraph.add_run(f"[{segment.timestamp}] ").bold = True
        paragraph.add_run(segment.text)
    document.save(path)
    return path
