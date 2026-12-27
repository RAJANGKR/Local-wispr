"""Local ASR adapter. The Whisper dependency stays behind a simple function."""

from dataclasses import dataclass
from pathlib import Path
from time import perf_counter
from typing import Callable, Any

DEFAULT_MODEL = "mlx-community/whisper-tiny"
SMALL_MODEL = "mlx-community/whisper-small-mlx"


@dataclass(frozen=True)
class Transcription:
    text: str
    language: str | None
    elapsed_seconds: float
    raw_text: str | None = None
    refinement_seconds: float | None = None
    refinement_error: str | None = None


def transcribe_audio(
    audio_path: Path,
    model: str = DEFAULT_MODEL,
    language: str | None = None,
    *,
    engine: Callable[..., dict[str, Any]] | None = None,
) -> Transcription:
    """Convert an audio file to text and measure the time spent in the engine."""
    if not audio_path.is_file():
        raise FileNotFoundError(f"Audio file not found: {audio_path}")

    started = perf_counter()
    if engine is None:
        import mlx_whisper
        engine = mlx_whisper.transcribe

    options: dict[str, Any] = {"path_or_hf_repo": model, "verbose": False, "task": "transcribe"}
    if language is not None:
        options["language"] = language
    result = engine(str(audio_path), **options)
    return Transcription(
        text=str(result["text"]).strip(),
        language=result.get("language"),
        elapsed_seconds=perf_counter() - started,
    )
