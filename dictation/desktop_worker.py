"""Line-delimited JSON bridge for the native desktop app (no network server)."""

import json
import os
import sys
import tempfile
from pathlib import Path
from threading import Event, Lock, Thread

from .audio import record_audio_until_stop
from .refinement import DEFAULT_REFINEMENT_MODEL, RefinementError, refine_text
from .transcription import DEFAULT_MODEL, SMALL_MODEL, transcribe_audio


class DesktopWorker:
    def __init__(self, emit, *, record=record_audio_until_stop,
                 transcribe=transcribe_audio, refine=refine_text):
        self.emit = emit
        self.record = record
        self.transcribe = transcribe
        self.refine = refine
        self.lock = Lock()
        self.stop = Event()
        self.active = False
        self.thread = None

    def command(self, message):
        action = message.get("action")
        if action == "stop":
            self.stop.set()
            return
        if action != "start":
            return
        model = message.get("model", SMALL_MODEL)
        refinement = message.get("refine", True)
        with self.lock:
            if self.active:
                return
            if model not in (DEFAULT_MODEL, SMALL_MODEL) or not isinstance(refinement, bool):
                self.emit({"event": "error", "message": "Unsupported model settings."})
                return
            self.active = True
            self.stop.clear()
            self.thread = Thread(target=self.run, args=(model, refinement), daemon=True)
            self.thread.start()

    def run(self, model, refinement):
        def wait_for_stop(finished):
            while not finished.is_set() and not self.stop.wait(0.05):
                pass

        try:
            with tempfile.TemporaryDirectory(prefix="voicedock-") as directory:
                self.emit({"event": "recording"})
                path = self.record(Path(directory) / "speech.wav", wait_for_stop)
                self.emit({"event": "transcribing"})
                result = self.transcribe(path, model=model)
                text = result.text
                warning = None
                refinement_seconds = None
                if refinement and text:
                    self.emit({"event": "refining"})
                    try:
                        edited = self.refine(text, DEFAULT_REFINEMENT_MODEL)
                        text = edited.text
                        refinement_seconds = edited.elapsed_seconds
                    except RefinementError as exc:
                        warning = str(exc)
                payload = {"event": "result", "text": text,
                           "language": result.language,
                           "engine_seconds": result.elapsed_seconds,
                           "refinement_seconds": refinement_seconds,
                           "warning": warning}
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
                worker.command(command)
        except (ValueError, TypeError):
            continue
    worker.stop.set()
    if worker.thread is not None:
        worker.thread.join(timeout=2)


if __name__ == "__main__":
    main()
