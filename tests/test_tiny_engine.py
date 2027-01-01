"""Exercise the same recording and event path as the app, without a live mic."""
import unittest
from unittest.mock import patch
from pathlib import Path
from threading import Event
import wave
from dictation.desktop_worker import DesktopWorker
from dictation.tiny_engine import ROOT, Preview, recognize

CLIP = Path(__file__).resolve().parents[1] / "recordings" / "benchmark.wav"


@unittest.skipUnless(CLIP.exists() and (ROOT / "en-ru-uk.gz").exists(), "needs local speech fixture and packs")
class OfflinePipeline(unittest.TestCase):
    def test_stream_and_final_pass(self):
        events = []
        done = Event()
        def emit(message):
            events.append(message)
            if message["event"] in ("result", "error"):
                done.set()

        class Input:
            def __init__(self, **kwargs):
                self.callback = kwargs["callback"]
            def __enter__(self):
                with wave.open(str(CLIP)) as wav:
                    while block := wav.readframes(2560):
                        self.callback(block, len(block)//2, None, type("Status", (), {"input_overflow": False})())
                return self
            def __exit__(self, *args):
                pass

        worker = DesktopWorker(emit)
        original = worker.emit
        def stop_after_preview(message):
            original(message)
            if message["event"] == "preview":
                worker.command({"action": "stop"})
        worker.emit = stop_after_preview
        with patch("sounddevice.RawInputStream", Input), patch("dictation.audio.input_sample_rate", return_value=16000):
            worker.command({"action": "start", "refine": False, "language": "en"})
            try:
                self.assertTrue(done.wait(12), "preview never appeared")
            finally:
                worker.command({"action": "stop"})
                worker.thread.join(5)
        stages = [m["event"] for m in events]
        self.assertEqual(stages, ["recording", "preview", "transcribing", "result"])
        self.assertIn("speech recognition", events[-1]["text"].lower())
        self.assertEqual(events[-1]["raw_text"], events[-1]["text"])

    def test_auto_and_terms(self):
        text, lang = recognize(CLIP, vocabulary="Whisper")
        self.assertEqual(lang, "en")
        self.assertIn("Whisper", text)

    def test_language_streams_open(self):
        for language in ("en", "hi", "mr"):
            stream = Preview(language, lambda _: None)
            try:
                stream.accept(bytes(5120))
            finally:
                stream.close()
