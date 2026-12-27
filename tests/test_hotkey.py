import sys
from threading import Event
import unittest
from unittest.mock import MagicMock, patch

from dictation.cli import build_parser, run_hotkey
from dictation.hotkey import HotkeyBridge
from dictation.transcription import Transcription


class HotkeyTests(unittest.TestCase):
    def test_toggle_before_armed_is_ignored(self):
        bridge = HotkeyBridge()
        bridge._receive("toggle")
        bridge.set_accepting(True)
        finished = Event()
        finished.set()
        self.assertFalse(bridge.wait_for_toggle(finished))
        self.assertFalse(bridge._pending)

    def test_toggle_is_consumed_once(self):
        bridge = HotkeyBridge()
        bridge.set_accepting(True)
        bridge._receive("toggle")
        bridge._receive("toggle")
        self.assertTrue(bridge.wait_for_toggle())
        self.assertFalse(bridge._pending)

    def test_busy_state_discards_pending_and_new_toggles(self):
        bridge = HotkeyBridge()
        bridge.set_accepting(True)
        bridge._receive("toggle")
        bridge.set_accepting(False)
        bridge._receive("toggle")
        self.assertFalse(bridge._pending)

    def test_helper_handshake_and_eof_shutdown(self):
        # A simulated helper; no real keyboard registration.
        command = [
            sys.executable, "-u", "-c",
            "import sys; print('ready', flush=True); sys.stdin.read()",
        ]
        with HotkeyBridge(command) as bridge:
            self.assertTrue(bridge.alive)
            self.assertIsNone(bridge._process.poll())
        self.assertEqual(bridge._process.returncode, 0)

    def test_helper_exit_before_ready_raises(self):
        command = [sys.executable, "-c", "raise SystemExit(1)"]
        with self.assertRaisesRegex(RuntimeError, "did not start"):
            with HotkeyBridge(command):
                self.fail("Should not have entered")

    def test_cli_reuses_pipeline_for_hotkey(self):
        args = build_parser().parse_args(["hotkey", "--offline", "--copy"])
        bridge = MagicMock()
        bridge.wait_for_toggle.side_effect = [True, KeyboardInterrupt]
        outcome = Transcription("Hello", "en", 0.8)
        with (
            patch("dictation.cli.HotkeyBridge") as factory,
            patch("dictation.cli.capture_and_transcribe", return_value=outcome) as pipeline,
            patch("dictation.cli.emit_transcription") as emit,
            patch("sys.stderr"),
        ):
            factory.return_value.__enter__.return_value = bridge
            self.assertEqual(run_hotkey(args), 0)
            pipeline.assert_called_once()
            emit.assert_called_once_with(outcome, copy=True, show_raw=False)


if __name__ == "__main__":
    unittest.main()
