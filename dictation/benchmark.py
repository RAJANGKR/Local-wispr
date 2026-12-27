"""Compare speech recognizers on exactly the same audio."""

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from statistics import mean
import unicodedata
import wave

from .transcription import Transcription, transcribe_audio


def words(text: str) -> list[str]:
    """Normalize case and punctuation, preserving Unicode letters and marks."""
    text = unicodedata.normalize("NFKC", text).casefold()
    return "".join(" " if unicodedata.category(c).startswith("P") else c
                   for c in text).split()


def word_error_rate(reference: str, hypothesis: str) -> float:
    """Minimum word insertions, deletions and substitutions / reference words."""
    expected, actual = words(reference), words(hypothesis)
    if not expected:
        raise ValueError("Reference must contain at least one word.")

    # Dynamic programming: one row per reference word; only keep the last row.
    previous = list(range(len(actual) + 1))
    for i, expected_word in enumerate(expected, 1):
        current = [i]
        for j, actual_word in enumerate(actual, 1):
            current.append(min(
                previous[j] + 1,  # deletion
                current[j - 1] + 1,  # insertion
                previous[j - 1] + (expected_word != actual_word),  # substitution
            ))
        previous = current
    return previous[-1] / len(expected)


@dataclass(frozen=True)
class BenchmarkResult:
    model: str
    runs: tuple[Transcription, ...]
    audio_seconds: float
    error_rate: float | None

    @property
    def repeat_seconds(self) -> float | None:
        return mean(run.elapsed_seconds for run in self.runs[1:]) if len(self.runs) > 1 else None

    @property
    def realtime_factor(self) -> float:
        # Use repeat timings when available, otherwise the only measurement.
        seconds = self.repeat_seconds
        return (self.runs[0].elapsed_seconds if seconds is None else seconds) / self.audio_seconds


def wav_duration(path: Path) -> float:
    with wave.open(str(path), "rb") as audio:
        duration = audio.getnframes() / audio.getframerate()
    if duration <= 0:
        raise ValueError("Benchmark requires a nonempty WAV recording.")
    return duration


def benchmark_model(
    path: Path,
    model: str,
    *,
    runs: int = 2,
    language: str | None = None,
    reference: str | None = None,
    vocabulary: str = "",
    engine: Callable[..., Transcription] = transcribe_audio,
) -> BenchmarkResult:
    if not 1 <= runs <= 5:
        raise ValueError("Benchmark runs must be between 1 and 5.")
    duration = wav_duration(path)
    if reference is not None and not words(reference):
        raise ValueError("Reference must contain at least one word.")
    options = {"model": model, "language": language}
    if vocabulary:
        options["vocabulary"] = vocabulary
    results = tuple(engine(path, **options) for _ in range(runs))
    error_rate = None if reference is None else mean(
        word_error_rate(reference, result.text) for result in results
    )
    return BenchmarkResult(model, results, duration, error_rate)
