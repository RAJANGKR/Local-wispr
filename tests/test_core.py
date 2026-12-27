import sys
import tempfile
from types import SimpleNamespace
from pathlib import Path
import unittest
from unittest.mock import patch
import wave

from dictation.audio import PCMBuffer, read_recorded_pcm, record_audio_until_stop, validate_duration, write_pcm_wav
from dictation.cli import build_parser, main
from dictation.transcription import DEFAULT_MODEL, transcribe_audio, vocabulary_prompt


class AudioTests(unittest.TestCase):
    def test_read_recorded_pcm_normalizes_16_bit_samples(self):
        import numpy as np
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "pcm.wav"
            write_pcm_wav(path, b"\x00\x80\x00\x00\xff\x7f")
            samples = read_recorded_pcm(path)
            self.assertEqual(samples.dtype, np.float32)
            np.testing.assert_allclose(samples, [-1.0, 0.0, 32767 / 32768])

    def test_read_recorded_pcm_resamples_native_rate(self):
        import numpy as np
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "pcm.wav"
            write_pcm_wav(path, np.zeros(4800, dtype="<i2").tobytes(), sample_rate=48000)
            samples = read_recorded_pcm(path)
            self.assertEqual(len(samples), 1600)
            self.assertEqual(samples.dtype, np.float32)

    def test_wav_metadata_and_samples(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "test.wav"
            samples = b"\x00\x00\xff\x7f\x00\x80"
            write_pcm_wav(path, samples)
            with wave.open(str(path), "rb") as wav:
                self.assertEqual(wav.getnchannels(), 1)
                self.assertEqual(wav.getsampwidth(), 2)
                self.assertEqual(wav.getframerate(), 16000)
                self.assertEqual(wav.readframes(3), samples)

    def test_invalid_duration(self):
        for seconds in (0, -1, 121, float("nan"), float("inf")):
            with self.subTest(seconds=seconds):
                with self.assertRaises(ValueError):
                    validate_duration(seconds)

    def test_invalid_pcm(self):
        with self.assertRaises(ValueError):
            write_pcm_wav(Path("unused.wav"), b"\x00")


    def test_buffer_preserves_samples_across_chunks(self):
        buffer = PCMBuffer(sample_rate=4, max_seconds=1)
        buffer.append(b"\x01\x00\x02\x00")
        self.assertFalse(buffer.full)
        buffer.append(b"\x03\x00\x04\x00\x05\x00")
        self.assertTrue(buffer.full)
        self.assertEqual(buffer.to_bytes(), b"\x01\x00\x02\x00\x03\x00\x04\x00")

    def test_buffer_rejects_incomplete_sample(self):
        buffer = PCMBuffer(sample_rate=4, max_seconds=1)
        with self.assertRaises(ValueError):
            buffer.append(b"\x01")

    def test_interactive_capture_writes_callback_audio(self):
        # Simulate PortAudio: invoke its callback with two chunks of PCM.
        class FakeStream:
            def __init__(self, **kwargs):
                self.callback = kwargs["callback"]
                self.finished = kwargs["finished_callback"]

            def __enter__(self):
                for sample in (b"\x01\x00", b"\x02\x00"):
                    self.callback(sample, 1, None, SimpleNamespace(input_overflow=False))
                return self

            def __exit__(self, *args):
                self.finished()

        fake_sd = SimpleNamespace(
            check_input_settings=lambda **kwargs: None,
            RawInputStream=FakeStream,
            PortAudioError=RuntimeError,
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "stream.wav"
            with patch.dict(sys.modules, {"sounddevice": fake_sd}):
                record_audio_until_stop(path, lambda finished: self.assertFalse(finished.is_set()))
            with wave.open(str(path), "rb") as wav:
                self.assertEqual(wav.readframes(10), b"\x01\x00\x02\x00")
                self.assertEqual(wav.getframerate(), 16000)


class TranscriptionTests(unittest.TestCase):
    def test_desktop_pcm_path_passes_samples_not_a_file(self):
        import numpy as np
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "sample.wav"
            write_pcm_wav(path, b"\x00\x00")
            def engine(samples, **kwargs):
                self.assertIsInstance(samples, np.ndarray)
                self.assertEqual(len(samples), 1)
                return {"text": "Hello.", "language": "en"}
            result = transcribe_audio(path, recorded_pcm=True, engine=engine)
            self.assertEqual(result.text, "Hello.")

    def test_vocabulary_normalization(self):
        self.assertEqual(vocabulary_prompt(" Whisper, Qwen\nwhisper, C++ , MLX "), "Whisper, Qwen, C++, MLX.")
        self.assertIsNone(vocabulary_prompt(" , \n "))
        for value in ("a" * 601, ",".join(map(str, range(31))), "<|endoftext|>"):
            with self.assertRaises(ValueError):
                vocabulary_prompt(value)

    def test_vocabulary_reaches_whisper_initial_prompt(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "sample.wav"
            write_pcm_wav(path, b"\x00\x00")

            def engine(audio, **kwargs):
                self.assertEqual(kwargs["initial_prompt"], "Whisper, Qwen.")
                return {"text": "Whisper and Qwen.", "language": "en"}

            result = transcribe_audio(path, vocabulary="Whisper, Qwen", engine=engine)
            self.assertEqual(result.text, "Whisper and Qwen.")

    def test_adapter_passes_options_and_returns_text(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "sample.wav"
            write_pcm_wav(path, b"\x00\x00")

            def engine(audio, **kwargs):
                self.assertEqual(audio, str(path))
                self.assertEqual(kwargs["path_or_hf_repo"], DEFAULT_MODEL)
                self.assertEqual(kwargs["language"], "en")
                self.assertEqual(kwargs["task"], "transcribe")
                return {"text": "  Hello world.  ", "language": "en"}

            result = transcribe_audio(path, language="en", engine=engine)
            self.assertEqual(result.text, "Hello world.")
            self.assertEqual(result.language, "en")
            self.assertGreaterEqual(result.elapsed_seconds, 0)

    def test_missing_file_fails_before_importing_model(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(FileNotFoundError):
                transcribe_audio(Path(directory) / "missing.wav")


class CLITests(unittest.TestCase):
    def test_defaults_and_offline_flag(self):
        args = build_parser().parse_args(["dictate", "--offline"])
        self.assertEqual(args.seconds, 5)
        self.assertEqual(args.model, DEFAULT_MODEL)
        self.assertTrue(args.offline)

    def test_interactive_option(self):
        args = build_parser().parse_args(["dictate", "--interactive", "--offline"])
        self.assertTrue(args.interactive)
        self.assertTrue(args.offline)

    def test_interactive_and_fixed_duration_are_exclusive(self):
        with patch("sys.stderr"), self.assertRaises(SystemExit):
            build_parser().parse_args(["dictate", "--interactive", "--seconds", "5"])

    def test_invalid_recording_duration(self):
        self.assertEqual(main(["dictate", "--seconds", "0"]), 1)


if __name__ == "__main__":
    unittest.main()
