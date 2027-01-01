from pathlib import Path
from threading import Event
from unittest import TestCase
from unittest.mock import Mock

from dictation.desktop_worker import DesktopWorker
from dictation.refinement import Refinement, RefinementError
from dictation.transcription import DEFAULT_MODEL, Transcription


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
        worker.command({"action": "start", "model": DEFAULT_MODEL, "refine": True})
        self.assertTrue(recording.wait(2))
        # Duplicate start cannot launch another recording.
        worker.command({"action": "start", "model": DEFAULT_MODEL, "refine": False})
        worker.command({"action": "stop"})
        self.assertTrue(completed.wait(2))
        worker.thread.join(2)
        self.assertEqual([m["event"] for m in messages],
                         ["recording", "transcribing", "refining", "result"])
        self.assertEqual(messages[-1]["text"], "Hello.")
        transcribe.assert_called_once_with(paths[0], model=DEFAULT_MODEL)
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
        transcribe.assert_called_once_with(paths[0], model=DEFAULT_MODEL, vocabulary="Whisper, Qwen")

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

    def run_dictation(self, worker, recording, completed, **settings):
        worker.command({"action": "start", **settings})
        self.assertTrue(recording.wait(2))
        worker.command({"action": "stop"})
        self.assertTrue(completed.wait(2))
        worker.thread.join(2)

    def test_gemini_success_actual_provider_and_original(self):
        worker, recording, completed, messages, _, _, local = self.make_worker()
        worker.gemini = Mock(return_value=Refinement("Hello!", 0.3))
        self.run_dictation(worker, recording, completed, provider="gemini",
                           gemini_key="fake-key", gemini_model="gemini-helium", style="structured")
        worker.gemini.assert_called_once_with("Um, hello.", "gemini-helium", "fake-key", style="structured")
        local.assert_not_called()
        result = messages[-1]
        self.assertEqual(result["raw_text"], "Um, hello.")
        self.assertEqual(result["text"], "Hello!")
        self.assertEqual(result["refinement_provider"], "gemini")
        self.assertEqual(result["refinement_model"], "gemini-helium")
        self.assertNotIn("fake-key", str(messages))

    def test_gemini_failure_falls_back_to_local_with_explanation(self):
        worker, recording, completed, messages, _, _, local = self.make_worker()
        worker.gemini = Mock(side_effect=RefinementError("Gemini unavailable."))
        self.run_dictation(worker, recording, completed, provider="gemini", gemini_key="fake-key")
        local.assert_called_once()
        result = messages[-1]
        self.assertEqual(result["text"], "Hello.")
        self.assertEqual(result["refinement_provider"], "local")
        self.assertIn("Gemini unavailable", result["fallback_reason"])
        self.assertIsNone(result["warning"])
        self.assertEqual([m["provider"] for m in messages if m["event"] == "refining"], ["gemini", "local"])

    def test_both_editors_fail_original_survives(self):
        worker, recording, completed, messages, *_ = self.make_worker(
            Mock(side_effect=RefinementError("Ollama unavailable.")))
        worker.gemini = Mock(side_effect=RefinementError("Gemini unavailable."))
        self.run_dictation(worker, recording, completed, provider="gemini")
        self.assertEqual(messages[-1]["text"], "Um, hello.")
        self.assertIsNone(messages[-1]["refinement_provider"])
        self.assertIn("Ollama unavailable", messages[-1]["warning"])

    def test_local_mode_never_calls_cloud_even_if_key_provided(self):
        worker, recording, completed, messages, _, _, local = self.make_worker()
        worker.gemini = Mock()
        self.run_dictation(worker, recording, completed, provider="local", gemini_key="fake-key")
        worker.gemini.assert_not_called()
        local.assert_called_once()
        self.assertEqual(messages[-1]["refinement_provider"], "local")

    def test_disabled_refinement_never_sends_to_cloud_or_local(self):
        worker, recording, completed, messages, _, _, local = self.make_worker()
        worker.gemini = Mock()
        self.run_dictation(worker, recording, completed, provider="gemini", refine=False)
        worker.gemini.assert_not_called()
        local.assert_not_called()
        self.assertEqual(messages[-1]["text"], "Um, hello.")

    def test_language_and_local_style_forwarded(self):
        worker, recording, completed, messages, paths, transcribe, local = self.make_worker()
        self.run_dictation(worker, recording, completed, language="mr", style="professional")
        transcribe.assert_called_once_with(paths[0], model=DEFAULT_MODEL, language="mr")
        local.assert_called_once_with("Um, hello.", "qwen3:4b", style="professional")

    def test_connection_test_uses_fixed_example_and_no_microphone(self):
        worker, recording, _, messages, _, transcribe, local = self.make_worker()
        worker.gemini = Mock(return_value=Refinement("This is a VoiceDock connection test.", 0.1))
        worker.command({"action": "test_gemini", "gemini_key": "fake-test-api-key", "gemini_model": "gemini-helium"})
        worker.thread.join(2)
        self.assertEqual(messages[-1]["event"], "gemini_test")
        self.assertTrue(messages[-1]["ok"])
        self.assertFalse(recording.is_set())
        transcribe.assert_not_called()
        local.assert_not_called()
        self.assertIn("connection test", worker.gemini.call_args.args[0])
        self.assertNotIn("fake-test-api-key", str(messages))
