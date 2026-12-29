"""Explicit opt-in HTTPS transcript editor. Never uploads audio or history."""
from http.client import HTTPSConnection, HTTPException
import json
import re
import ssl
from time import perf_counter

from .refinement import (
    MAX_INPUT_BYTES, MAX_RESPONSE_BYTES, OUTPUT_SCHEMA, Refinement, RefinementError,
    RefinementProfile, editing_prompt, mask_protected_values, restore_protected_values,
    validate_edit,
)

GEMINI_HOST = "generativelanguage.googleapis.com"
DEFAULT_GEMINI_MODEL = "gemini-helium"
GEMINI_TIMEOUT = 12.0


def valid_model(model):
    return isinstance(model, str) and re.fullmatch(r"gemini-[a-z0-9][a-z0-9.-]{0,78}", model) is not None


def valid_key(key):
    # Restrict to printable token characters, not URLs or HTTP header syntax.
    return isinstance(key, str) and re.fullmatch(r"[A-Za-z0-9_.-]{10,512}", key) is not None


def gemini_request(text, model, key, prompt):
    if not valid_model(model):
        raise RefinementError("Invalid Gemini model ID.")
    if not valid_key(key):
        raise RefinementError("Gemini API key is missing or invalid. Check Settings.")
    # The embedded Python runtime may not have a system OpenSSL CA file;
    # certifi is bundled with the app. Verification is never disabled.
    import certifi
    config = {
        "responseMimeType": "application/json",
        "responseJsonSchema": OUTPUT_SCHEMA,
        "maxOutputTokens": 2048,
    }
    if model.startswith("gemini-2.5"):
        config["thinkingConfig"] = {"thinkingBudget": 0}
    elif model.startswith(("gemini-3", "gemini-4")) or model == DEFAULT_GEMINI_MODEL:
        config["thinkingConfig"] = {"thinkingLevel": "MINIMAL"}
    payload = {
        "systemInstruction": {"parts": [{"text": prompt}]},
        "contents": [{"role": "user", "parts": [{"text": text}]}],
        "generationConfig": config,
    }
    connection = None
    try:
        connection = HTTPSConnection(GEMINI_HOST, timeout=GEMINI_TIMEOUT,
                                     context=ssl.create_default_context(cafile=certifi.where()))
        connection.request(
            "POST", f"/v1beta/models/{model}:generateContent",
            body=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json", "x-goog-api-key": key},
        )
        response = connection.getresponse()
        if response.status != 200:
            hints = {
                400: "Check the API key, model ID and request settings.",
                401: "Check the API key.", 403: "Check API key permissions and account access.",
                404: "The selected model is unavailable. Check the model ID.",
                429: "Quota or rate limit reached. Try again later.",
            }
            hint = hints.get(response.status, "Try again later.")
            # Do not expose response bodies, which could contain sensitive info.
            raise RefinementError(f"Gemini HTTP {response.status}. {hint}")
        body = response.read(MAX_RESPONSE_BYTES + 1)
        if len(body) > MAX_RESPONSE_BYTES:
            raise RefinementError("Gemini response exceeded the size limit.")
        result = json.loads(body)
        candidates = result["candidates"]
        if len(candidates) != 1 or candidates[0].get("finishReason") != "STOP":
            raise RefinementError("Gemini response was blocked or incomplete.")
        parts = candidates[0]["content"]["parts"]
        edited = json.loads("".join(part["text"] for part in parts
                                    if not part.get("thought", False)))
        if not isinstance(edited, dict) or set(edited) != {"text"} or not isinstance(edited["text"], str):
            raise RefinementError("Gemini returned an unexpected output format.")
        return edited["text"]
    except (OSError, HTTPException) as exc:
        raise RefinementError("Gemini connection failed or timed out.") from None
    except (ValueError, KeyError, TypeError, AttributeError, IndexError):
        raise RefinementError("Gemini returned an invalid or blocked response.") from None
    finally:
        if connection is not None:
            connection.close()


def refine_gemini(text, model, key, *, style="clean"):
    text = text.strip()
    if not text:
        return Refinement("", 0.0)
    if len(text.encode("utf-8")) > MAX_INPUT_BYTES:
        raise RefinementError("Transcript is too long for the refinement limit.")
    started = perf_counter()
    # Mask known literal values before sending the transcript to the cloud.
    # The remainder can still contain personal/sensitive information.
    masked, prefix, values = mask_protected_values(text)
    if len(masked.encode("utf-8")) > MAX_INPUT_BYTES:
        raise RefinementError("Protected values exceeded the input limit.")
    prompt = editing_prompt(style)
    if values:
        prompt += (f"\nCopy opaque markers beginning with {prefix} verbatim, once each, "
                   "in original order. Do not interpret or change them.")
    candidate = gemini_request(masked, model, key, prompt)
    candidate = validate_edit(text, restore_protected_values(candidate, prefix, values))
    return Refinement(candidate, perf_counter() - started, RefinementProfile(1, None, None, None, None))
