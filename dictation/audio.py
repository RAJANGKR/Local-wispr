"""Capture microphone audio and write an uncompressed WAV file."""

from collections.abc import Callable
from math import gcd
from pathlib import Path
from threading import Event
import wave

SAMPLE_RATE = 16_000
CHANNELS = 1
SAMPLE_WIDTH = 2  # signed 16-bit PCM
MAX_SECONDS = 120


def read_recorded_pcm(path: Path):
    """Read our mono 16-bit WAV directly and return Whisper-ready float32 samples."""
    import numpy as np

    with wave.open(str(path), "rb") as source:
        if source.getnchannels() != CHANNELS or source.getsampwidth() != SAMPLE_WIDTH:
            raise ValueError("Expected a mono, 16-bit PCM recording.")
        rate = source.getframerate()
        frames = source.getnframes()
        if rate <= 0 or not 0 < frames <= rate * MAX_SECONDS:
            raise ValueError("Invalid or overlong microphone recording.")
        pcm = source.readframes(frames)
    if len(pcm) != frames * SAMPLE_WIDTH:
        raise ValueError("Incomplete microphone recording.")
    samples = np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768.0
    if rate != SAMPLE_RATE:
        from scipy.signal import resample_poly
        factor = gcd(rate, SAMPLE_RATE)
        samples = resample_poly(samples, SAMPLE_RATE // factor, rate // factor)
    return np.ascontiguousarray(samples, dtype=np.float32)


def validate_duration(seconds: float) -> None:
    if not 0 < seconds <= MAX_SECONDS:
        raise ValueError(f"Duration must be greater than 0 and at most {MAX_SECONDS} seconds.")


def write_pcm_wav(destination: Path, pcm: bytes, sample_rate: int = SAMPLE_RATE) -> None:
    """Wrap raw signed 16-bit mono PCM in a standard WAV container."""
    if not pcm or len(pcm) % SAMPLE_WIDTH:
        raise ValueError("Expected nonempty, complete 16-bit audio samples.")
    if sample_rate <= 0:
        raise ValueError("Sample rate must be positive.")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(destination), "wb") as wav:
        wav.setnchannels(CHANNELS)
        wav.setsampwidth(SAMPLE_WIDTH)
        wav.setframerate(sample_rate)
        wav.writeframes(pcm)


class PCMBuffer:
    """A preallocated, bounded buffer of signed 16-bit mono audio samples."""

    def __init__(self, sample_rate: int, max_seconds: float = MAX_SECONDS):
        validate_duration(max_seconds)
        frames = int(sample_rate * max_seconds)
        if sample_rate <= 0 or frames < 1:
            raise ValueError("Buffer must hold at least one sample.")
        self._data = bytearray(frames * SAMPLE_WIDTH)
        self._size = 0

    @property
    def full(self) -> bool:
        return self._size == len(self._data)

    def append(self, block: bytes | memoryview) -> None:
        """Copy microphone samples into the remaining buffer capacity."""
        view = memoryview(block).cast("B")
        if len(view) % SAMPLE_WIDTH:
            raise ValueError("Audio block contains an incomplete sample.")
        count = min(len(view), len(self._data) - self._size)
        self._data[self._size:self._size + count] = view[:count]
        self._size += count

    def to_bytes(self) -> bytes:
        # Read after the microphone stream has stopped.
        return bytes(memoryview(self._data)[:self._size])


def input_sample_rate(sd, device: int | None) -> int:
    """Prefer Whisper's sample rate, falling back to the native device rate."""
    try:
        sd.check_input_settings(device=device, channels=CHANNELS, dtype="int16",
                                samplerate=SAMPLE_RATE)
        return SAMPLE_RATE
    except sd.PortAudioError:
        return int(sd.query_devices(device, "input")["default_samplerate"])


def record_audio_until_stop(
    destination: Path,
    wait_for_stop: Callable[[Event], None],
    device: int | None = None,
    *, live=None,
) -> Path:
    """Capture audio until the caller requests a stop or the buffer is full."""
    import sounddevice as sd

    sample_rate = input_sample_rate(sd, device)
    buffer = PCMBuffer(sample_rate)
    finished = Event()
    overflowed = False

    def on_audio(indata, frames, time_info, status):
        # PortAudio calls this repeatedly on its audio thread. Do not run Whisper
        # or perform file I/O here: a slow callback can lose audio.
        nonlocal overflowed
        if status.input_overflow:
            overflowed = True
        buffer.append(indata)
        if buffer.full:
            raise sd.CallbackStop

    with sd.RawInputStream(
        samplerate=sample_rate,
        channels=CHANNELS,
        dtype="int16",
        device=device,
        callback=on_audio,
        finished_callback=finished.set,
    ):
        if live is None:
            wait_for_stop(finished)
        else:
            # Only the recorder writes, and publishes _size after copying bytes.
            # Read complete 160 ms frames outside PortAudio's callback thread.
            cursor = 0
            step = round(sample_rate * 0.16) * SAMPLE_WIDTH
            def pump():
                nonlocal cursor
                if buffer._size - cursor < step:
                    return
                block = bytes(buffer._data[cursor:cursor + step])
                cursor += step
                if sample_rate != SAMPLE_RATE:
                    import numpy as np
                    from scipy.signal import resample_poly
                    samples = np.frombuffer(block, dtype="<i2").astype(np.float32)
                    block = resample_poly(samples, 2560, len(samples)).clip(-32768, 32767).astype("<i2").tobytes()
                live(block)
            wait_for_stop(finished, pump)
        ended_early = finished.is_set() and not buffer.full

    if ended_early:
        raise RuntimeError("Microphone stream stopped unexpectedly. Please try again.")
    if overflowed:
        raise RuntimeError("Microphone input overflowed. Please try again.")
    write_pcm_wav(destination, buffer.to_bytes(), sample_rate)
    return destination


def record_audio(destination: Path, seconds: float = 5, device: int | None = None) -> Path:
    """Record a bounded clip. Import the microphone driver only when needed."""
    validate_duration(seconds)
    import sounddevice as sd

    sample_rate = input_sample_rate(sd, device)
    frames = round(seconds * sample_rate)
    if frames < 1:
        raise ValueError("Recording duration is shorter than one sample.")

    samples = sd.rec(frames, samplerate=sample_rate, channels=CHANNELS,
                     dtype="int16", device=device)
    try:
        sd.wait()
    finally:
        sd.stop()
    write_pcm_wav(destination, samples.astype("<i2", copy=False).tobytes(), sample_rate)
    return destination
