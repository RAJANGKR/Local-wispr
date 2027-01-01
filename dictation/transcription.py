"""Local ASR adapter. The Whisper dependency stays behind a simple function."""

from dataclasses import dataclass
from pathlib import Path
import re
from time import perf_counter
from typing import Callable, Any

DEFAULT_MODEL = "tinyasr"
SMALL_MODEL = "mlx-community/whisper-small-mlx"
MAX_VOCABULARY_BYTES = 600
MAX_VOCABULARY_TERMS = 30


def vocabulary_prompt(vocabulary: str) -> str | None:
    """Build a short Whisper context from comma/newline-separated spelling hints."""
    if not isinstance(vocabulary, str) or len(vocabulary.encode("utf-8")) > MAX_VOCABULARY_BYTES:
        raise ValueError("Vocabulary must be text of at most 600 UTF-8 bytes.")
    entries = []
    seen = set()
    for entry in re.split(r"[,\n]", vocabulary):
        entry = " ".join(entry.split())
        if entry and entry.casefold() not in seen:
            if "<|" in entry or "|>" in entry:
                raise ValueError("Vocabulary cannot contain special token markers.")
            entries.append(entry)
            seen.add(entry.casefold())
    if len(entries) > MAX_VOCABULARY_TERMS:
        raise ValueError("Vocabulary supports up to 30 distinct terms.")
    # Whisper treats this as preceding text, not as an instruction to follow.
    return ", ".join(entries) + "." if entries else None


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
    vocabulary: str = "",
    recorded_pcm: bool = False,
    engine: Callable[..., dict[str, Any]] | None = None,
) -> Transcription:
    """Convert an audio file to text and measure the time spent in the engine."""
    if not audio_path.is_file():
        raise FileNotFoundError(f"Audio file not found: {audio_path}")

    prompt = vocabulary_prompt(vocabulary)
    started = perf_counter()
    if engine is None and model == DEFAULT_MODEL:
        from .tiny_engine import recognize
        text, code = recognize(audio_path, language, vocabulary)
        return Transcription(text.strip(), code, perf_counter() - started)
    if engine is None:
        import mlx_whisper
        engine = mlx_whisper.transcribe

    options: dict[str, Any] = {"path_or_hf_repo": model, "verbose": False, "task": "transcribe"}
    if language is not None:
        options["language"] = language
    if prompt:
        options["initial_prompt"] = prompt
    if recorded_pcm:
        from .audio import read_recorded_pcm
        audio = read_recorded_pcm(audio_path)
    else:
        audio = str(audio_path)
    result = engine(audio, **options)
    return Transcription(
        text=str(result["text"]).strip(),
        language=result.get("language"),
        elapsed_seconds=perf_counter() - started,
    )


def transcribe_recording(audio_path: Path, model: str = DEFAULT_MODEL,
                         vocabulary: str = "", language: str | None = None) -> Transcription:
    """Desktop recordings are already PCM; don't require an FFmpeg executable."""
    return transcribe_audio(audio_path, model=model, vocabulary=vocabulary, language=language, recorded_pcm=True)
