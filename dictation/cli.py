"""Command-line entry point for local dictation."""

import argparse
import os
from pathlib import Path
import select
import sys
import tempfile
from threading import Event

from .audio import MAX_SECONDS, record_audio, record_audio_until_stop, validate_duration
from .transcription import DEFAULT_MODEL, transcribe_audio


def add_record_options(parser: argparse.ArgumentParser) -> None:
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--seconds", type=float, default=5,
                      help="Number of seconds to record (default: 5).")
    mode.add_argument("--interactive", action="store_true",
                      help="Record until you press Enter (up to 120 seconds).")
    parser.add_argument("--device", type=int, help="Optional microphone device index.")


def add_model_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--model", default=DEFAULT_MODEL,
                        help="A Hugging Face MLX model ID or local weights directory.")
    parser.add_argument("--language", help="Language code such as en or hi; omit for detection.")
    parser.add_argument("--offline", action="store_true",
                        help="Use cached/local weights only; never download models.")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Local speech-to-text on Apple Silicon.")
    commands = parser.add_subparsers(dest="command", required=True)

    record = commands.add_parser("record", help="Record a WAV file.")
    add_record_options(record)
    record.add_argument("--output", type=Path, default=Path("recordings/clip.wav"))

    transcribe = commands.add_parser("transcribe", help="Transcribe an existing audio file.")
    transcribe.add_argument("audio", type=Path)
    add_model_options(transcribe)

    dictate = commands.add_parser("dictate", help="Record, transcribe, then delete the audio.")
    add_record_options(dictate)
    add_model_options(dictate)

    commands.add_parser("devices", help="List available audio devices.")
    return parser



def wait_for_enter(finished: Event) -> None:
    """Wait for a terminal keypress without blocking audio or the duration limit."""
    while not finished.is_set():
        ready, _, _ = select.select([sys.stdin], [], [], 0.1)
        if ready:
            sys.stdin.readline()
            return


def record_clip(destination: Path, args: argparse.Namespace) -> Path:
    if args.interactive:
        if not sys.stdin.isatty():
            raise ValueError("Interactive recording requires a terminal.")
        print(f"Recording... Press Enter to stop (maximum {MAX_SECONDS}s).",
              file=sys.stderr, flush=True)
        return record_audio_until_stop(destination, wait_for_enter, args.device)

    validate_duration(args.seconds)
    print(f"Recording for {args.seconds:g} seconds. Speak now.", file=sys.stderr, flush=True)
    return record_audio(destination, args.seconds, args.device)

def run_transcription(path: Path, args: argparse.Namespace) -> int:
    if args.offline:
        os.environ["HF_HUB_OFFLINE"] = "1"
    result = transcribe_audio(path, model=args.model, language=args.language)
    print(result.text)
    print(f"Language: {result.language or 'unknown'} | Engine: {result.elapsed_seconds:.2f}s",
          file=sys.stderr)
    if not result.text:
        print("No speech recognized. Check the input audio.", file=sys.stderr)
    return 0


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "devices":
            import sounddevice as sd
            print(sd.query_devices())
            return 0
        if args.command == "record":
            path = record_clip(args.output, args)
            print(f"Saved {path}")
            return 0
        if args.command == "transcribe":
            return run_transcription(args.audio, args)
        if args.command == "dictate":
            # TemporaryDirectory also removes the audio if inference raises an exception.
            with tempfile.TemporaryDirectory(prefix="local-dictation-") as temp:
                path = record_clip(Path(temp) / "speech.wav", args)
                print("Transcribing locally...", file=sys.stderr)
                return run_transcription(path, args)
    except KeyboardInterrupt:
        print("\nCancelled.", file=sys.stderr)
        return 130
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
