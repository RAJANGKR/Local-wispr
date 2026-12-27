"""Command-line entry point for local dictation."""

import argparse
from dataclasses import replace
import os
from pathlib import Path
import select
import sys
from threading import Event
from time import perf_counter

from .audio import MAX_SECONDS, record_audio, record_audio_until_stop, validate_duration
from .benchmark import benchmark_model, words
from .clipboard import copy_text
from .hotkey import HotkeyBridge
from .refinement import DEFAULT_REFINEMENT_MODEL, LOCAL_MODELS, RefinementError, refine_text
from .session import SessionMetrics, capture_and_transcribe
from .transcription import DEFAULT_MODEL, SMALL_MODEL, Transcription, transcribe_audio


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
    parser.add_argument("--vocabulary", default="", help="Comma-separated spelling hints for Whisper.")
    parser.add_argument("--offline", action="store_true",
                        help="Use cached/local Whisper weights only; never download models.")
    parser.add_argument("--refine", action="store_true", help="Edit the transcript using a local Ollama model.")
    parser.add_argument("--refine-model", choices=LOCAL_MODELS, default=DEFAULT_REFINEMENT_MODEL,
                        help="Local text-editing model (default: qwen3:4b).")
    parser.add_argument("--show-raw", action="store_true", help="Show the original transcript when refining.")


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
    output = hotkey.add_mutually_exclusive_group()
    output.add_argument("--copy", action="store_true", help="Copy each transcript to the clipboard.")
    output.add_argument("--paste", action="store_true", help="Insert into the original editable field, or copy if unavailable.")
    add_model_options(hotkey)

    refine = commands.add_parser("refine", help="Test local text refinement without a microphone.")
    refine.add_argument("text", help="The transcript to refine.")
    refine.add_argument("--refine-model", choices=LOCAL_MODELS, default=DEFAULT_REFINEMENT_MODEL)
    refine.add_argument("--profile", action="store_true", help="Show local model loading, prompt and generation timing.")

    benchmark = commands.add_parser("benchmark", help="Compare raw Whisper models on one WAV file.")
    benchmark.add_argument("audio", type=Path)
    benchmark.add_argument("--models", nargs="+", default=[DEFAULT_MODEL, SMALL_MODEL])
    benchmark.add_argument("--runs", type=int, choices=range(1, 6), default=2,
                           help="Calls per model (default: 2).")
    benchmark.add_argument("--language", help="Language code; omit for automatic detection.")
    benchmark.add_argument("--vocabulary", default="", help="Comma-separated spelling hints for Whisper.")
    benchmark.add_argument("--reference", help="Exact spoken words for optional word error rate.")
    benchmark.add_argument("--allow-download", action="store_true",
                           help="Allow Hugging Face downloads for uncached models (offline by default).")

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
    options = {"model": args.model, "language": args.language}
    if args.vocabulary:
        options["vocabulary"] = args.vocabulary
    result = transcribe_audio(path, **options)
    if not args.refine or not result.text:
        return result
    print("Refining with local Ollama...", file=sys.stderr, flush=True)
    started = perf_counter()
    try:
        edited = refine_text(result.text, args.refine_model)
        return replace(result, raw_text=result.text, text=edited.text,
                       refinement_seconds=edited.elapsed_seconds)
    except RefinementError as exc:
        return replace(result, refinement_error=str(exc),
                       refinement_seconds=perf_counter() - started)


def emit_transcription(result: Transcription, *, copy: bool = False, show_raw: bool = False) -> None:
    if show_raw and result.raw_text is not None:
        print(f"Raw transcript: {result.raw_text}", file=sys.stderr)
    if result.refinement_seconds is not None:
        label = "Refinement attempt" if result.refinement_error is not None else "Refinement"
        print(f"{label}: {result.refinement_seconds:.2f}s", file=sys.stderr)
    if result.refinement_error is not None:
        print(f"Refinement skipped: {result.refinement_error} Using raw transcript.", file=sys.stderr)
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
            emit_transcription(result, copy=args.copy, show_raw=args.show_raw)
    except KeyboardInterrupt:
        print("\nSession stopped.", file=sys.stderr)
    finally:
        print(f"Session summary: {metrics.count} completed | "
              f"Average engine time: {metrics.average_seconds:.2f}s", file=sys.stderr)
        if metrics.first_seconds is not None:
            print(f"First engine time: {metrics.first_seconds:.2f}s", file=sys.stderr)
    return 0



def insert_or_copy(bridge: HotkeyBridge, result: Transcription, target_status: str) -> None:
    """Auto-insert only when the original field was captured; otherwise copy."""
    if not result.text.strip():
        return
    status = bridge.request("insert", text=result.text) if target_status == "captured" else target_status
    if status == "inserted":
        print("Inserted into the original text field.", file=sys.stderr)
        return
    if status == "paste_sent":
        print("Paste shortcut sent to the original text field. Transcript remains on clipboard.",
              file=sys.stderr)
        return
    if status == "uncertain":
        print("Insert outcome uncertain. Check the original field before pasting again.", file=sys.stderr)
        return
    try:
        copy_text(result.text)
        print(f"Automatic insertion unavailable ({status}); copied to clipboard instead.", file=sys.stderr)
    except Exception as exc:
        print(f"Automatic insertion unavailable ({status}); clipboard copy failed: {exc}", file=sys.stderr)

def run_hotkey(args: argparse.Namespace) -> int:
    metrics = SessionMetrics()
    with HotkeyBridge() as bridge:
        print("Global hotkey ready: Control+Shift+Space.", file=sys.stderr)
        print("Press once to start, again to stop. Return here and press Ctrl+C to quit.",
              file=sys.stderr)
        if args.paste:
            permission = bridge.request("authorize")
            if permission != "authorized":
                print("Accessibility permission is required for automatic insertion. "
                      "Grant it in System Settings; the clipboard remains a fallback.", file=sys.stderr)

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
                target_status = bridge.request("capture") if args.paste else "disabled"
                if args.paste and target_status != "captured":
                    print(f"Target not eligible for automatic insertion ({target_status}); "
                          "will copy the transcript.", file=sys.stderr)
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
                emit_transcription(result, copy=args.copy, show_raw=args.show_raw)
                if args.paste:
                    insert_or_copy(bridge, result, target_status)
        except KeyboardInterrupt:
            print("\nHotkey session stopped.", file=sys.stderr)
        finally:
            bridge.set_accepting(False)
            print(f"Session summary: {metrics.count} completed | "
                  f"Average engine time: {metrics.average_seconds:.2f}s", file=sys.stderr)
    return 0


def run_benchmark(args: argparse.Namespace) -> int:
    if not args.allow_download:
        os.environ["HF_HUB_OFFLINE"] = "1"
    if args.reference is not None and not words(args.reference):
        raise ValueError("Reference must contain at least one word.")
    print("Comparing raw Whisper transcripts; Qwen refinement is not used.")
    print("First-call timing can include model loading or downloads; repeat timing is separate.")
    failed = False
    for model in args.models:
        print(f"\n--- {model} ---", flush=True)
        try:
            result = benchmark_model(args.audio, model, runs=args.runs,
                                     language=args.language, reference=args.reference,
                                     vocabulary=args.vocabulary)
        except Exception as exc:
            failed = True
            print(f"Benchmark failed for {model}: {exc}", file=sys.stderr)
            continue
        first = result.runs[0]
        print(f"Audio: {result.audio_seconds:.2f}s | First call: {first.elapsed_seconds:.2f}s")
        if result.repeat_seconds is not None:
            print(f"Average repeat call: {result.repeat_seconds:.2f}s")
        print(f"Real-time factor: {result.realtime_factor:.3f}x (lower is faster)")
        if result.error_rate is not None:
            print(f"Mean word error rate: {result.error_rate:.1%} (lower is better)")
        for index, run in enumerate(result.runs, 1):
            print(f"Run {index} ({run.language or 'unknown'}): {run.text}")
    return int(failed)


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "benchmark":
            return run_benchmark(args)
        if args.command == "refine":
            try:
                edited = refine_text(args.text, args.refine_model)
                print(edited.text)
                print(f"Refinement: {edited.elapsed_seconds:.2f}s", file=sys.stderr)
                if args.profile and edited.profile:
                    profile = edited.profile
                    print(f"Editor requests: {profile.attempts}", file=sys.stderr)
                    for label, seconds in (("Model loading", profile.load_seconds),
                                           ("Prompt evaluation", profile.prompt_seconds),
                                           ("Token generation", profile.generation_seconds)):
                        print(f"{label}: {seconds:.3f}s" if seconds is not None
                              else f"{label}: unavailable", file=sys.stderr)
                    if profile.tokens_per_second is not None:
                        print(f"Output: {profile.output_tokens} tokens | {profile.tokens_per_second:.1f} tokens/s",
                              file=sys.stderr)
                return 0
            except RefinementError as exc:
                print(args.text)
                print(f"Refinement skipped: {exc}", file=sys.stderr)
                return 1
        if args.command == "devices":
            import sounddevice as sd
            print(sd.query_devices())
            return 0
        if args.command == "record":
            path = record_clip(args.output, args)
            print(f"Saved {path}")
            return 0
        if args.command == "transcribe":
            emit_transcription(transcribe_path(args.audio, args), show_raw=args.show_raw)
            return 0
        if args.command == "dictate":
            emit_transcription(dictate_once(args), copy=args.copy, show_raw=args.show_raw)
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
