from pathlib import Path
from threading import Event
from unittest import TestCase
from unittest.mock import Mock

from dictation.desktop_worker import DesktopWorker
from dictation.refinement import Refinement, RefinementError
from dictation.transcription import SMALL_MODEL, Transcription


class DesktopWorkerTests(TestCase):
    def make_worker(self, refinement=None):
        recording = Event()
        completed = Event()
        messages = []
        paths = []

        def emit(message):
            messages.append(message)
            if message["event"] in ("result", "error"):
                completed.set()

        def record(path, wait):
            paths.append(path)
            path.write_bytes(b"test audio")
            recording.set()
            wait(Event())
            return path

        transcribe = Mock(return_value=Transcription("Um, hello.", "en", 0.5))
        refine = refinement or Mock(return_value=Refinement("Hello.", 0.2))
        worker = DesktopWorker(emit, record=record, transcribe=transcribe, refine=refine)
        return worker, recording, completed, messages, paths, transcribe, refine

    def test_start_stop_and_refinement_events(self):
        worker, recording, completed, messages, paths, transcribe, refine = self.make_worker()
        worker.command({"action": "start", "model": SMALL_MODEL, "refine": True})
        self.assertTrue(recording.wait(2))
        # Duplicate start cannot launch another recording.
        worker.command({"action": "start", "model": SMALL_MODEL, "refine": False})
        worker.command({"action": "stop"})
        self.assertTrue(completed.wait(2))
        worker.thread.join(2)
        self.assertEqual([m["event"] for m in messages],
                         ["recording", "transcribing", "refining", "result"])
        self.assertEqual(messages[-1]["text"], "Hello.")
        transcribe.assert_called_once_with(paths[0], model=SMALL_MODEL)
        self.assertFalse(paths[0].exists())
        self.assertFalse(worker.active)

    def test_refinement_failure_keeps_raw_text_and_can_repeat(self):
        worker, recording, completed, messages, paths, _, _ = self.make_worker(
            Mock(side_effect=RefinementError("Cannot reach Ollama."))
        )
        for _ in range(2):
            recording.clear()
            completed.clear()
            worker.command({"action": "start"})
            self.assertTrue(recording.wait(2))
            worker.command({"action": "stop"})
            self.assertTrue(completed.wait(2))
            worker.thread.join(2)
            self.assertEqual(messages[-1]["text"], "Um, hello.")
            self.assertIn("Cannot reach", messages[-1]["warning"])
        self.assertTrue(all(not path.exists() for path in paths))

    def test_invalid_model_rejected_without_recording(self):
        worker, recording, completed, messages, *_ = self.make_worker()
        worker.command({"action": "start", "model": "remote"})
        self.assertTrue(completed.is_set())
        self.assertFalse(recording.is_set())
        self.assertEqual(messages[-1]["event"], "error")

    def test_vocabulary_forwarded_to_transcriber(self):
        worker, recording, completed, messages, paths, transcribe, _ = self.make_worker()
        worker.command({"action": "start", "refine": False, "vocabulary": "Whisper, Qwen"})
        self.assertTrue(recording.wait(2))
        worker.command({"action": "stop"})
        self.assertTrue(completed.wait(2))
        worker.thread.join(2)
        transcribe.assert_called_once_with(paths[0], model=SMALL_MODEL, vocabulary="Whisper, Qwen")

    def test_invalid_vocabulary_rejected_before_recording(self):
        worker, recording, completed, messages, *_ = self.make_worker()
        worker.command({"action": "start", "vocabulary": ["invalid"]})
        self.assertTrue(completed.is_set())
        self.assertFalse(recording.is_set())
        self.assertEqual(messages[-1]["event"], "error")

    def test_selected_refinement_model_is_used(self):
        worker, recording, completed, messages, _, _, refine = self.make_worker()
        worker.command({"action": "start", "refinement_model": "qwen3:1.7b"})
        self.assertTrue(recording.wait(2))
        worker.command({"action": "stop"})
        self.assertTrue(completed.wait(2))
        worker.thread.join(2)
        refine.assert_called_once_with("Um, hello.", "qwen3:1.7b")
        self.assertEqual(messages[-1]["refinement_model"], "qwen3:1.7b")

    def test_microphone_open_failure_does_not_announce_recording(self):
        worker, recording, completed, messages, paths, transcribe, _ = self.make_worker()
        worker.record = Mock(side_effect=RuntimeError("Microphone unavailable."))
        worker.command({"action": "start"})
        self.assertTrue(completed.wait(2))
        worker.thread.join(2)
        self.assertEqual([m["event"] for m in messages], ["error"])
        self.assertIn("Microphone unavailable", messages[-1]["message"])
        transcribe.assert_not_called()
        self.assertFalse(worker.active)
