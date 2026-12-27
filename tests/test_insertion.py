import sys
import unittest
from unittest.mock import MagicMock, patch

from dictation.cli import build_parser, insert_or_copy, run_hotkey
from dictation.hotkey import HotkeyBridge
from dictation.transcription import Transcription


class InsertionTests(unittest.TestCase):
    def setUp(self):
        self.result = Transcription("Hello, world.\nनमस्ते", "en", 0.5)

    def test_native_protocol_round_trip_with_unicode(self):
        # Simulate replies from Swift without requiring desktop permissions.
        program = (
            "import sys,json\n"
            "print('ready', flush=True)\n"
            "for line in sys.stdin:\n"
            "    p=json.loads(line)\n"
            "    if p['action']=='capture': status='captured'\n"
            "    elif p.get('text')=='Hello, world.\\nनमस्ते': status='inserted'\n"
            "    else: status='unsupported'\n"
            "    print('reply\\t'+str(p['id'])+'\\t'+status, flush=True)\n"
        )
        with HotkeyBridge([sys.executable, "-u", "-c", program]) as bridge:
            self.assertEqual(bridge.request("capture"), "captured")
            self.assertEqual(bridge.request("insert", text=self.result.text), "inserted")

    def test_success_does_not_touch_clipboard(self):
        bridge = MagicMock()
        bridge.request.return_value = "inserted"
        with patch("dictation.cli.copy_text") as copy, patch("sys.stderr"):
            insert_or_copy(bridge, self.result, "captured")
        bridge.request.assert_called_once_with("insert", text=self.result.text)
        copy.assert_not_called()

    def test_targeted_paste_does_not_copy_twice(self):
        bridge = MagicMock()
        bridge.request.return_value = "paste_sent"
        with patch("dictation.cli.copy_text") as copy, patch("sys.stderr"):
            insert_or_copy(bridge, self.result, "captured")
        bridge.request.assert_called_once_with("insert", text=self.result.text)
        copy.assert_not_called()

    def test_changed_focus_copies_to_clipboard(self):
        bridge = MagicMock()
        bridge.request.return_value = "focus_changed"
        with patch("dictation.cli.copy_text") as copy, patch("sys.stderr"):
            insert_or_copy(bridge, self.result, "captured")
        copy.assert_called_once_with(self.result.text)

    def test_no_permission_does_not_send_insert_command(self):
        bridge = MagicMock()
        with patch("dictation.cli.copy_text") as copy, patch("sys.stderr"):
            insert_or_copy(bridge, self.result, "permission")
        bridge.request.assert_not_called()
        copy.assert_called_once_with(self.result.text)

    def test_uncertain_outcome_does_not_retry(self):
        bridge = MagicMock()
        bridge.request.return_value = "uncertain"
        with patch("dictation.cli.copy_text") as copy, patch("sys.stderr"):
            insert_or_copy(bridge, self.result, "captured")
        bridge.request.assert_called_once()
        copy.assert_not_called()

    def test_empty_text_does_not_insert(self):
        bridge = MagicMock()
        with patch("dictation.cli.copy_text") as copy:
            insert_or_copy(bridge, Transcription("", "en", 0.5), "captured")
        bridge.request.assert_not_called()
        copy.assert_not_called()

    def test_paste_mode_captures_before_pipeline(self):
        args = build_parser().parse_args(["hotkey", "--offline", "--paste"])
        bridge = MagicMock()
        bridge.wait_for_toggle.side_effect = [True, KeyboardInterrupt]
        bridge.request.side_effect = ["authorized", "captured", "inserted"]
        with (
            patch("dictation.cli.HotkeyBridge") as factory,
            patch("dictation.cli.capture_and_transcribe", return_value=self.result) as pipeline,
            patch("dictation.cli.emit_transcription") as emit,
            patch("sys.stderr"),
        ):
            factory.return_value.__enter__.return_value = bridge
            self.assertEqual(run_hotkey(args), 0)
            pipeline.assert_called_once()
            emit.assert_called_once_with(self.result, copy=False, show_raw=False)
            self.assertEqual([call.args[0] for call in bridge.request.call_args_list],
                             ["authorize", "capture", "insert"])


if __name__ == "__main__":
    unittest.main()
