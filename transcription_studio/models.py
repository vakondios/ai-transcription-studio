from dataclasses import dataclass
from datetime import timedelta


@dataclass(frozen=True)
class TranscriptSegment:
    start: float
    end: float
    text: str

    @property
    def timestamp(self) -> str:
        return str(timedelta(seconds=int(self.start))).rjust(8, "0")


def format_timestamp(seconds: float) -> str:
    whole_seconds = max(0, int(seconds))
    hours, remainder = divmod(whole_seconds, 3600)
    minutes, seconds = divmod(remainder, 60)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}"
