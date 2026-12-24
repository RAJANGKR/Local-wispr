"""Command-line entry point for local dictation."""

import argparse
import os
from pathlib import Path
import select
import sys
from threading import Event

from .audio import MAX_SECONDS, record_audio, record_audio_until_stop, validate_duration
from .clipboard import copy_text
from .hotkey import HotkeyBridge
from .session import SessionMetrics, capture_and_transcribe
from .transcription import DEFAULT_MODEL, Transcription, transcribe_audio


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
    dictate.add_argument("--copy", action="store_true", help="Copy the transcript to the clipboard.")

    session = commands.add_parser("session", help="Repeat dictation in one persistent process.")
    session.add_argument("--device", type=int, help="Optional microphone device index.")
    session.add_argument("--copy", action="store_true", help="Copy each transcript to the clipboard.")
    session.set_defaults(interactive=True)
    add_model_options(session)

    hotkey = commands.add_parser("hotkey", help="Toggle recording anywhere with Control+Shift+Space.")
    hotkey.add_argument("--device", type=int, help="Optional microphone device index.")
    hotkey.add_argument("--copy", action="store_true", help="Copy each transcript to the clipboard.")
    add_model_options(hotkey)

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


def transcribe_path(path: Path, args: argparse.Namespace) -> Transcription:
    if args.offline:
        os.environ["HF_HUB_OFFLINE"] = "1"
    return transcribe_audio(path, model=args.model, language=args.language)


def emit_transcription(result: Transcription, *, copy: bool = False) -> None:
    print(result.text, flush=True)
    print(f"Language: {result.language or 'unknown'} | Engine: {result.elapsed_seconds:.2f}s",
          file=sys.stderr)
    if not result.text:
        print("No speech recognized. Check the input audio.", file=sys.stderr)
    elif copy:
        try:
            copy_text(result.text)
            print("Copied to clipboard.", file=sys.stderr)
        except Exception as exc:
            print(f"Clipboard copy failed: {exc}", file=sys.stderr)


def dictate_once(args: argparse.Namespace) -> Transcription:
    def transcribe(path: Path) -> Transcription:
        print("Transcribing locally...", file=sys.stderr)
        return transcribe_path(path, args)

    return capture_and_transcribe(lambda path: record_clip(path, args), transcribe)


def run_session(args: argparse.Namespace) -> int:
    if not sys.stdin.isatty():
        raise ValueError("A dictation session requires a terminal.")
    metrics = SessionMetrics()
    print("Session ready. The process stays alive between dictations.", file=sys.stderr)
    try:
        while True:
            try:
                command = input("Press Enter to start recording, or type q to quit: ").strip().lower()
            except EOFError:
                break
            if command == "q":
                break
            if command:
                continue
            try:
                result = dictate_once(args)
            except Exception as exc:
                print(f"Dictation failed: {exc}", file=sys.stderr)
                continue
            metrics.add(result)
            print(f"Dictation #{metrics.count}", file=sys.stderr)
            emit_transcription(result, copy=args.copy)
    except KeyboardInterrupt:
        print("\nSession stopped.", file=sys.stderr)
    finally:
        print(f"Session summary: {metrics.count} completed | "
              f"Average engine time: {metrics.average_seconds:.2f}s", file=sys.stderr)
        if metrics.first_seconds is not None:
            print(f"First engine time: {metrics.first_seconds:.2f}s", file=sys.stderr)
    return 0


def run_hotkey(args: argparse.Namespace) -> int:
    metrics = SessionMetrics()
    with HotkeyBridge() as bridge:
        print("Global hotkey ready: Control+Shift+Space.", file=sys.stderr)
        print("Press once to start, again to stop. Return here and press Ctrl+C to quit.",
              file=sys.stderr)

        def wait_for_stop(finished: Event) -> None:
            bridge.wait_for_toggle(finished)
            bridge.set_accepting(False)

        def record(path: Path) -> Path:
            return record_audio_until_stop(path, wait_for_stop, args.device)

        def transcribe(path: Path) -> Transcription:
            bridge.set_accepting(False)
            print("Transcribing locally...", file=sys.stderr, flush=True)
            return transcribe_path(path, args)

        try:
            while True:
                bridge.set_accepting(True)
                print("Idle — waiting for shortcut.", file=sys.stderr, flush=True)
                bridge.wait_for_toggle()
                print(f"Recording... Press shortcut to stop (max {MAX_SECONDS}s).",
                      file=sys.stderr, flush=True)
                try:
                    result = capture_and_transcribe(record, transcribe)
                except Exception as exc:
                    bridge.set_accepting(False)
                    if not bridge.alive:
                        raise
                    print(f"Dictation failed: {exc}", file=sys.stderr)
                    continue
                metrics.add(result)
                emit_transcription(result, copy=args.copy)
        except KeyboardInterrupt:
            print("\nHotkey session stopped.", file=sys.stderr)
        finally:
            bridge.set_accepting(False)
            print(f"Session summary: {metrics.count} completed | "
                  f"Average engine time: {metrics.average_seconds:.2f}s", file=sys.stderr)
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
            emit_transcription(transcribe_path(args.audio, args))
            return 0
        if args.command == "dictate":
            emit_transcription(dictate_once(args), copy=args.copy)
            return 0
        if args.command == "session":
            return run_session(args)
        if args.command == "hotkey":
            return run_hotkey(args)
    except KeyboardInterrupt:
        print("\nCancelled.", file=sys.stderr)
        return 130
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
