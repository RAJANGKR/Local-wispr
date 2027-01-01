"""Line-delimited JSON bridge for the native desktop app (no network server)."""

import json
import os
import sys
import tempfile
from pathlib import Path
from threading import Event, Lock, Thread
from time import perf_counter

from .audio import record_audio_until_stop
from .gemini import DEFAULT_GEMINI_MODEL, refine_gemini, valid_model, valid_key
from .refinement import DEFAULT_REFINEMENT_MODEL, LOCAL_MODELS, STYLE_PROMPTS, RefinementError, refine_text
from .transcription import DEFAULT_MODEL, transcribe_recording, vocabulary_prompt

LANGUAGES = ("auto", "en", "hi", "mr")


class DesktopWorker:
    def __init__(self, emit, *, record=record_audio_until_stop,
                 transcribe=transcribe_recording, refine=refine_text, gemini=refine_gemini):
        self.emit = emit
        self.record = record
        self.transcribe = transcribe
        self.refine = refine
        self.gemini = gemini
        self.lock = Lock()
        self.stop = Event()
        self.active = False
        self.thread = None

    def command(self, message):
        action = message.get("action")
        if action == "stop":
            self.stop.set()
            return
        if action not in ("start", "test_gemini"):
            return
        with self.lock:
            if self.active:
                return
            if action == "test_gemini":
                model = message.get("gemini_model", DEFAULT_GEMINI_MODEL)
                key = message.get("gemini_key", "")
                if not valid_model(model) or not valid_key(key):
                    self.emit({"event": "gemini_test", "ok": False, "message": "Check API key and Gemini model ID."})
                    return
                self.active = True
                self.thread = Thread(target=self.test_gemini, args=(model, key), daemon=True)
                self.thread.start()
                return
            model = message.get("model", DEFAULT_MODEL)
            refinement = message.get("refine", True)
            refinement_model = message.get("refinement_model", DEFAULT_REFINEMENT_MODEL)
            vocabulary = message.get("vocabulary", "")
            provider = message.get("provider", "local")
            style = message.get("style", "clean")
            language = message.get("language", "auto")
            gemini_model = message.get("gemini_model", DEFAULT_GEMINI_MODEL)
            key = message.get("gemini_key", "") if provider == "gemini" and refinement else ""
            if (model != DEFAULT_MODEL or not isinstance(refinement, bool)
                    or refinement_model not in LOCAL_MODELS or provider not in ("local", "gemini")
                    or not isinstance(style, str) or style not in STYLE_PROMPTS or language not in LANGUAGES):
                self.emit({"event": "error", "message": "Unsupported model or dictation settings."})
                return
            try:
                vocabulary_prompt(vocabulary)
            except (ValueError, UnicodeError) as exc:
                self.emit({"event": "error", "message": str(exc)})
                return
            self.active = True
            self.stop.clear()
            self.thread = Thread(target=self.run, args=(
                model, refinement, vocabulary, refinement_model, provider, style,
                language, gemini_model, key), daemon=True)
            self.thread.start()

    def test_gemini(self, model, key):
        # Test only a fixed sample, never any saved or current dictation.
        try:
            self.gemini("Um, this is a VoiceDock connection test.", model, key, style="clean")
            payload = {"event": "gemini_test", "ok": True, "message": "Gemini connection and editing test passed."}
        except RefinementError as exc:
            payload = {"event": "gemini_test", "ok": False, "message": str(exc)}
        except Exception:
            payload = {"event": "gemini_test", "ok": False, "message": "Gemini test failed unexpectedly."}
        with self.lock:
            self.active = False
            self.emit(payload)

    def edit(self, text, provider, local_model, gemini_model, key, style):
        """Return the edited text, attempted timing and actual provider, or retain raw."""
        started = perf_counter()
        fallback = None
        if provider == "gemini":
            self.emit({"event": "refining", "provider": "gemini"})
            try:
                edited = self.gemini(text, gemini_model, key, style=style)
                return edited, perf_counter() - started, "gemini", gemini_model, None, None
            except RefinementError as exc:
                fallback = str(exc)
            except Exception:
                fallback = "Gemini refinement failed unexpectedly."
        self.emit({"event": "refining", "provider": "local"})
        try:
            options = {"style": style} if style != "clean" else {}
            edited = self.refine(text, local_model, **options)
            return edited, perf_counter() - started if fallback else edited.elapsed_seconds, "local", local_model, fallback, None
        except RefinementError as exc:
            return None, perf_counter() - started, None, None, fallback, str(exc)
        except Exception:
            return None, perf_counter() - started, None, None, fallback, "Local refinement failed unexpectedly."

    def run(self, model, refinement, vocabulary, refinement_model, provider,
            style, language, gemini_model, key):
        def wait_for_stop(finished, pump=None):
            # The recorder invokes this callback only after opening its input stream.
            self.emit({"event": "recording"})
            while not finished.is_set() and not self.stop.wait(0.05):
                if pump:
                    pump()

        try:
            with tempfile.TemporaryDirectory(prefix="voicedock-") as directory:
                preview = None
                def live(block):
                    nonlocal preview
                    if preview is None:
                        from .tiny_engine import Preview
                        preview = Preview(None if language == "auto" else language,
                                          lambda text: self.emit({"event": "preview", "text": text}))
                    preview.accept(block)

                kwargs = {"live": live} if self.record is record_audio_until_stop else {}
                try:
                    path = self.record(Path(directory) / "speech.wav", wait_for_stop, **kwargs)
                finally:
                    if preview is not None:
                        preview.close()
                self.emit({"event": "transcribing"})
                options = {"model": model}
                if vocabulary:
                    options["vocabulary"] = vocabulary
                if language != "auto":
                    options["language"] = language
                if preview is not None and preview.language:
                    options["language"] = preview.language
                result = self.transcribe(path, **options)
                raw = text = result.text
                warning = fallback = actual_provider = actual_model = None
                refinement_seconds = attempts = None
                if refinement and text:
                    edited, refinement_seconds, actual_provider, actual_model, fallback, warning = self.edit(
                        text, provider, refinement_model, gemini_model, key, style)
                    if edited is not None:
                        text = edited.text
                        attempts = edited.profile.attempts if edited.profile is not None else None
                payload = {"event": "result", "text": text, "raw_text": raw,
                           "language": result.language,
                           "engine_seconds": result.elapsed_seconds,
                           "refinement_seconds": refinement_seconds,
                           "refinement_model": actual_model,
                           "refinement_provider": actual_provider,
                           "refinement_attempts": attempts,
                           "fallback_reason": fallback, "warning": warning}
        except Exception as exc:
            payload = {"event": "error", "message": str(exc)}
        # Publish completion only after the temporary audio has been cleaned up.
        with self.lock:
            self.active = False
            self.emit(payload)


def main():
    # Keep the IPC stream separate from Whisper's diagnostic output.
    protocol = os.fdopen(os.dup(sys.stdout.fileno()), "w", encoding="utf-8")
    os.dup2(sys.stderr.fileno(), sys.stdout.fileno())
    os.environ["HF_HUB_OFFLINE"] = "1"

    def emit(message):
        protocol.write(json.dumps(message, ensure_ascii=True) + "\n")
        protocol.flush()

    worker = DesktopWorker(emit)
    emit({"event": "ready"})
    for line in sys.stdin:
        try:
            command = json.loads(line)
            if isinstance(command, dict):
                try:
                    worker.command(command)
                finally:
                    command.pop("gemini_key", None)
        except (ValueError, TypeError):
            continue
        finally:
            line = ""
    worker.stop.set()
    if worker.thread is not None:
        worker.thread.join(timeout=2)


if __name__ == "__main__":
    main()
