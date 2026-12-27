import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from dictation.audio import write_pcm_wav
from dictation.benchmark import benchmark_model, word_error_rate
from dictation.cli import main
from dictation.transcription import DEFAULT_MODEL, SMALL_MODEL, Transcription


class BenchmarkTests(unittest.TestCase):
    def test_word_error_rate(self):
        self.assertEqual(word_error_rate("Hello, WORLD!", "hello world"), 0)
        self.assertEqual(word_error_rate("one two three four", "one five four extra"), 0.75)
        self.assertEqual(word_error_rate("one", "one two three"), 2)
        self.assertEqual(word_error_rate("नमस्ते दुनिया!", "नमस्ते दुनिया"), 0)
        self.assertEqual(word_error_rate("hello", ""), 1)
        with self.assertRaises(ValueError):
            word_error_rate("!", "hello")

    def test_same_file_and_separate_timing(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "clip.wav"
            write_pcm_wav(path, b"\0\0" * 32000)  # two seconds
            engine = Mock(side_effect=[
                Transcription("Hello world", "en", 2),
                Transcription("Hello", "en", 0.5),
                Transcription("Hello world", "en", 1),
            ])
            result = benchmark_model(path, DEFAULT_MODEL, runs=3,
                                     reference="Hello world", language="en", engine=engine)
            self.assertEqual(engine.call_count, 3)
            for call in engine.call_args_list:
                self.assertEqual(call.args, (path,))
                self.assertEqual(call.kwargs, {"model": DEFAULT_MODEL, "language": "en"})
            self.assertEqual(result.audio_seconds, 2)
            self.assertEqual(result.repeat_seconds, 0.75)
            self.assertEqual(result.realtime_factor, 0.375)
            self.assertAlmostEqual(result.error_rate, 1 / 6)

    def test_single_run_without_reference(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "clip.wav"
            write_pcm_wav(path, b"\0\0" * 16000)
            result = benchmark_model(path, DEFAULT_MODEL, runs=1,
                                     engine=Mock(return_value=Transcription("Hello", "en", 0.5)))
            self.assertIsNone(result.error_rate)
            self.assertIsNone(result.repeat_seconds)
            self.assertEqual(result.realtime_factor, 0.5)

    def test_cli_default_offline_and_reports_failure(self):
        engine = Mock(side_effect=RuntimeError("model not cached"))
        with patch.dict(os.environ, {}, clear=True), patch("dictation.cli.benchmark_model", engine), \
                patch("builtins.print"):
            self.assertEqual(main(["benchmark", "clip.wav"]), 1)
            self.assertEqual(os.environ["HF_HUB_OFFLINE"], "1")
        self.assertEqual([call.args[1] for call in engine.call_args_list],
                         [DEFAULT_MODEL, SMALL_MODEL])


if __name__ == "__main__":
    unittest.main()
