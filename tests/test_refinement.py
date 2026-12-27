import json
from pathlib import Path
import unittest
from unittest.mock import MagicMock, patch

from dictation.cli import build_parser, transcribe_path
from dictation.refinement import (
    DEFAULT_REFINEMENT_MODEL, Refinement, RefinementError, local_request,
    refine_text, require_local_model, validate_edit,
)
from dictation.transcription import Transcription


class RefinementTests(unittest.TestCase):
    def test_protocol_payload_and_structured_output(self):
        raw = "Um, let's meet at 6 pm, okay."
        installed = {"models": [{"name": DEFAULT_REFINEMENT_MODEL, "size": 2_500_000_000}]}
        completed = {"done": True, "done_reason": "stop",
                     "message": {"content": json.dumps({"text": "Let's meet at 6 pm."})}}
        with patch("dictation.refinement.local_request", side_effect=[installed, completed]) as request:
            result = refine_text(raw)
        self.assertEqual(result.text, "Let's meet at 6 pm.")
        payload = request.call_args_list[1].args[2]
        self.assertFalse(payload["stream"])
        self.assertFalse(payload["think"])
        self.assertEqual(payload["messages"][1]["content"], raw)
        self.assertEqual(payload["format"]["required"], ["text"])

    def test_server_is_loopback_only(self):
        response = MagicMock()
        response.status = 200
        response.read.return_value = b'{"models":[]}'
        with patch("dictation.refinement.HTTPConnection") as connection:
            connection.return_value.getresponse.return_value = response
            self.assertEqual(local_request("GET", "/api/tags"), {"models": []})
        connection.assert_called_once_with("127.0.0.1", 11434, timeout=20.0)
        connection.return_value.close.assert_called_once()

    def test_cloud_tag_rejected_without_network(self):
        with patch("dictation.refinement.local_request") as request:
            with self.assertRaises(RefinementError):
                require_local_model("qwen:cloud")
        request.assert_not_called()

    def test_remote_metadata_rejected(self):
        with patch("dictation.refinement.local_request", return_value={
            "models": [{"name": DEFAULT_REFINEMENT_MODEL, "size": 100, "remote_host": "example.invalid"}]
        }):
            with self.assertRaises(RefinementError):
                require_local_model(DEFAULT_REFINEMENT_MODEL)

    def test_missing_model_does_not_trigger_download(self):
        with patch("dictation.refinement.local_request", return_value={"models": []}) as request:
            with self.assertRaisesRegex(RefinementError, "not installed"):
                refine_text("Hello")
        request.assert_called_once_with("GET", "/api/tags")

    def test_changed_numbers_or_links_are_rejected(self):
        with self.assertRaises(RefinementError):
            validate_edit("Meet at 6 pm.", "Meet at 7 pm.")
        with self.assertRaises(RefinementError):
            validate_edit("Visit https://example.com", "Visit https://example.org")

    def test_empty_or_large_rewrite_is_rejected(self):
        for candidate in ("", "a" * 500):
            with self.assertRaises(RefinementError):
                validate_edit("Hello.", candidate)

    def test_truncated_or_malformed_output_is_rejected(self):
        cases = [
            {"done": True, "done_reason": "length", "message": {"content": "{}"}},
            {"done": True, "message": {"content": "not JSON"}},
            {"done": True, "message": {"content": '{"result":"Hello"}'}},
        ]
        for response in cases:
            with self.subTest(response=response):
                with patch("dictation.refinement.require_local_model"), patch(
                    "dictation.refinement.local_request", return_value=response
                ), self.assertRaises(RefinementError):
                    refine_text("Hello.")

    def test_refinement_is_opt_in(self):
        args = build_parser().parse_args(["transcribe", "clip.wav"])
        original = Transcription("Um, hello.", "en", 1.0)
        with patch("dictation.cli.transcribe_audio", return_value=original), patch("dictation.cli.refine_text") as refine:
            self.assertEqual(transcribe_path(Path("clip.wav"), args), original)
        refine.assert_not_called()

    def test_refinement_success_retains_raw_and_timing(self):
        args = build_parser().parse_args(["transcribe", "clip.wav", "--refine"])
        original = Transcription("Um, hello.", "en", 1.0)
        with patch("dictation.cli.transcribe_audio", return_value=original), patch(
            "dictation.cli.refine_text", return_value=Refinement("Hello.", 0.4)
        ), patch("sys.stderr"):
            result = transcribe_path(Path("clip.wav"), args)
        self.assertEqual(result.text, "Hello.")
        self.assertEqual(result.raw_text, original.text)
        self.assertEqual(result.elapsed_seconds, 1.0)
        self.assertEqual(result.refinement_seconds, 0.4)

    def test_failure_preserves_raw_transcript(self):
        args = build_parser().parse_args(["transcribe", "clip.wav", "--refine"])
        original = Transcription("Um, hello.", "en", 1.0)
        with patch("dictation.cli.transcribe_audio", return_value=original), patch(
            "dictation.cli.refine_text", side_effect=RefinementError("Ollama offline")
        ), patch("sys.stderr"):
            result = transcribe_path(Path("clip.wav"), args)
        self.assertEqual(result.text, original.text)
        self.assertEqual(result.refinement_error, "Ollama offline")


if __name__ == "__main__":
    unittest.main()
