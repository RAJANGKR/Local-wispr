"""Reusable dictation pipeline and lightweight session metrics."""

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
import tempfile

from .transcription import Transcription


def capture_and_transcribe(
    record: Callable[[Path], Path],
    transcribe: Callable[[Path], Transcription],
) -> Transcription:
    """Record a temporary clip and transcribe it, even if called repeatedly."""
    with tempfile.TemporaryDirectory(prefix="local-dictation-") as directory:
        audio_path = record(Path(directory) / "speech.wav")
        return transcribe(audio_path)


@dataclass
class SessionMetrics:
    """Small in-memory summary; no transcripts or recordings are retained."""

    count: int = 0
    total_seconds: float = 0.0
    first_seconds: float | None = None

    def add(self, result: Transcription) -> None:
        if self.count == 0:
            self.first_seconds = result.elapsed_seconds
        self.count += 1
        self.total_seconds += result.elapsed_seconds

    @property
    def average_seconds(self) -> float:
        return self.total_seconds / self.count if self.count else 0.0
