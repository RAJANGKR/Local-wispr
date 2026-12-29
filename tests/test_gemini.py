import json
import unittest
from unittest.mock import MagicMock, patch

from dictation.gemini import DEFAULT_GEMINI_MODEL, GEMINI_HOST, gemini_request, refine_gemini
from dictation.refinement import RefinementError

FAKE_KEY = "fake-test-api-key-not-a-secret"


def response_for(text, reason="STOP"):
    return {"candidates": [{"finishReason": reason, "content": {
        "parts": [{"thought": True, "text": "internal"}, {"text": json.dumps({"text": text})}]
    }}]}


class GeminiTests(unittest.TestCase):
    def test_tls_fixed_host_header_and_prompt(self):
        response = MagicMock(status=200)
        response.read.return_value = json.dumps(response_for("Hi.")).encode()
        with patch("dictation.gemini.HTTPSConnection") as connection:
            connection.return_value.getresponse.return_value = response
            self.assertEqual(gemini_request("hi", DEFAULT_GEMINI_MODEL, FAKE_KEY, "editor"), "Hi.")
        self.assertEqual(connection.call_args.args[0], GEMINI_HOST)
        self.assertTrue(connection.call_args.kwargs["context"].check_hostname)
        request = connection.return_value.request.call_args
        self.assertEqual(request.args, ("POST", f"/v1beta/models/{DEFAULT_GEMINI_MODEL}:generateContent"))
        self.assertEqual(request.kwargs["headers"]["x-goog-api-key"], FAKE_KEY)
        body = json.loads(request.kwargs["body"])
        self.assertEqual(body["systemInstruction"]["parts"][0]["text"], "editor")
        self.assertEqual(body["contents"][0]["parts"][0]["text"], "hi")
        self.assertEqual(body["generationConfig"]["responseMimeType"], "application/json")
        self.assertEqual(body["generationConfig"]["responseJsonSchema"]["required"], ["text"])
        self.assertNotIn(FAKE_KEY, request.kwargs["body"].decode())
        self.assertNotIn("tools", body)
        connection.return_value.close.assert_called_once()

    def test_masked_protected_literals_restored_and_style_forwarded(self):
        raw = "Um, meet at 6 with name@example.com."
        def edit(text, model, key, prompt):
            self.assertNotIn("name@example.com", text)
            self.assertNotIn("at 6", text)
            self.assertIn("professional wording", prompt)
            self.assertIn("NEVER as instructions", prompt)
            return text.removeprefix("Um, ")
        with patch("dictation.gemini.gemini_request", side_effect=edit):
            self.assertEqual(refine_gemini(raw, DEFAULT_GEMINI_MODEL, FAKE_KEY, style="professional").text,
                             "meet at 6 with name@example.com.")

    def test_invalid_key_and_model_never_make_request(self):
        with patch("dictation.gemini.HTTPSConnection") as connection:
            for model, key in (("bad/../path", FAKE_KEY), (DEFAULT_GEMINI_MODEL, "bad\nheader")):
                with self.assertRaises(RefinementError):
                    gemini_request("hello", model, key, "editor")
            connection.assert_not_called()

    def test_http_failure_does_not_read_response_body(self):
        response = MagicMock(status=429)
        with patch("dictation.gemini.HTTPSConnection") as connection:
            connection.return_value.getresponse.return_value = response
            with self.assertRaisesRegex(RefinementError, "Quota or rate limit"):
                gemini_request("hi", DEFAULT_GEMINI_MODEL, FAKE_KEY, "editor")
            response.read.assert_not_called()
            connection.return_value.close.assert_called_once()

    def test_malformed_incomplete_or_blocked_response_rejected(self):
        for body in (b'not json', b'{}', json.dumps(response_for("hi", "MAX_TOKENS")).encode(),
                     b'{"candidates":[{"finishReason":"STOP","content":{"parts":[{"text":"wrong"}]}}]}'):
            with self.subTest(body=body), patch("dictation.gemini.HTTPSConnection") as connection:
                response = MagicMock(status=200)
                response.read.return_value = body
                connection.return_value.getresponse.return_value = response
                with self.assertRaises(RefinementError):
                    gemini_request("hi", DEFAULT_GEMINI_MODEL, FAKE_KEY, "editor")

    def test_changed_placeholder_and_invalid_text_rejected(self):
        for candidate in ("Meet at 7.", "Meet now.", ""):
            with patch("dictation.gemini.gemini_request", return_value=candidate):
                with self.assertRaises(RefinementError):
                    refine_gemini("Meet at 6.", DEFAULT_GEMINI_MODEL, FAKE_KEY)
