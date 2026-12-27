from pathlib import Path
import unittest
from unittest.mock import patch

from dictation.clipboard import copy_text
from dictation.cli import build_parser, run_session
from dictation.session import SessionMetrics, capture_and_transcribe
from dictation.transcription import Transcription


class SessionTests(unittest.TestCase):
    def test_temporary_audio_cleanup(self):
        captured: list[Path] = []

        def record(path: Path) -> Path:
            path.write_bytes(b"test audio")
            captured.append(path)
            return path

        def transcribe(path: Path) -> Transcription:
            self.assertEqual(path.read_bytes(), b"test audio")
            return Transcription("Hello.", "en", 0.5)

        result = capture_and_transcribe(record, transcribe)
        self.assertEqual(result.text, "Hello.")
        self.assertFalse(captured[0].exists())

    def test_temporary_audio_cleanup_after_failure(self):
        captured: list[Path] = []

        def record(path: Path) -> Path:
            path.write_bytes(b"test audio")
            captured.append(path)
            return path

        def failing_transcription(path: Path) -> Transcription:
            raise RuntimeError("Test inference failure")

        with self.assertRaises(RuntimeError):
            capture_and_transcribe(record, failing_transcription)
        self.assertFalse(captured[0].exists())

    def test_metrics_are_safe_for_empty_session_and_track_first_and_average(self):
        metrics = SessionMetrics()
        self.assertEqual(metrics.average_seconds, 0)
        metrics.add(Transcription("One", "en", 1.2))
        metrics.add(Transcription("Two", "en", 0.4))
        self.assertEqual(metrics.count, 2)
        self.assertEqual(metrics.first_seconds, 1.2)
        self.assertAlmostEqual(metrics.average_seconds, 0.8)

    def test_session_repeats_then_quits(self):
        args = build_parser().parse_args(["session", "--offline", "--copy"])
        results = [Transcription("One", "en", 1.2), Transcription("Two", "en", 0.4)]
        with (
            patch("sys.stdin.isatty", return_value=True),
            patch("builtins.input", side_effect=["", "", "q"]),
            patch("dictation.cli.dictate_once", side_effect=results) as dictate,
            patch("dictation.cli.emit_transcription") as emit,
            patch("sys.stderr"),
        ):
            self.assertEqual(run_session(args), 0)
            self.assertEqual(dictate.call_count, 2)
            self.assertEqual(emit.call_count, 2)
            emit.assert_called_with(results[1], copy=True, show_raw=False)

    def test_clipboard_copy_passes_text_without_shell(self):
        with patch("dictation.clipboard.subprocess.run") as run:
            copy_text("Hello; this is text.")
            run.assert_called_once_with(
                ["/usr/bin/pbcopy"], input="Hello; this is text.", text=True, check=True, timeout=5
            )
            run.reset_mock()
            copy_text(" ")
            run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
