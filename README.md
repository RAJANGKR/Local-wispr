# Local Dictation Lab — Milestone 4

A small local speech-to-text prototype for an Apple Silicon Mac. The aim is to
understand each component of the audio-to-text pipeline before building a native
desktop app. This is an original project, not a copy of another application's UI.

## Setup

Prerequisites: Python 3.11+ (Python 3.13 recommended here), an Apple Silicon Mac, and FFmpeg on PATH.
The first setup needs internet to obtain dependencies and model weights.

```zsh
python3.13 -m venv .venv313
source .venv313/bin/activate
python -m pip install -e .
```

On macOS 27, Python 3.10 resolves to an older SciPy release whose native
PROPACK extension may be rejected by the dynamic loader. Use the new environment
with Python 3.13 and SciPy 1.17.1 or later. Keep the old environment until the
new one works.

To check the dependency before testing your microphone:

```zsh
python -c 'import scipy.sparse.linalg; import mlx_whisper; print("Imports OK")'
```

If microphone access is denied, enable it for your terminal in macOS System
Settings > Privacy & Security > Microphone.

## Try the pipeline

1. Record five seconds into a WAV file:

```zsh
python -m dictation record --seconds 5 --output recordings/clip.wav
```

2. Transcribe that file. The tiny multilingual model is downloaded on first use.

```zsh
python -m dictation transcribe recordings/clip.wav
```

3. Combine recording and inference. With the model already cached, explicitly
   disable model downloads; the temporary audio is removed after processing.

```zsh
python -m dictation dictate --seconds 8 --offline
```

4. For interactive recording, start speaking when prompted and press Enter to stop.
   The recorder automatically stops at 120 seconds.

```zsh
python -m dictation dictate --interactive --offline
```

5. Start a persistent session to dictate repeatedly without restarting Python:

```zsh
python -m dictation session --offline --copy
```

Press Enter to start, Enter again to stop, and type q at the idle prompt to
quit. MLX Whisper keeps the selected model cached by model path in the same
process; each new process must load it again. The optional `--copy` flag
copies each nonempty transcript to the clipboard, replacing its previous
contents. Omit the flag to preserve the clipboard. No audio is captured while
waiting for the start command.

6. Build the native global shortcut helper (requires the Xcode Command Line Tools):

```zsh
./scripts/build-hotkey.sh
python -m dictation hotkey --offline --copy
```

Switch to another app, press **Control+Shift+Space** to begin recording,
and press the same shortcut again to stop. Wait for transcription to finish,
then paste with Command+V. Return to the terminal and use Ctrl+C to quit.
The helper registers one specific shortcut instead of monitoring ordinary
keystrokes. No additional Python dependency is required. If the shortcut
cannot be registered, check that another app or macOS is not already using it.
The microphone permission still applies; automatic text insertion is not yet implemented.

7. Compare a larger multilingual model. Its first run needs a separate download.

```zsh
python -m dictation transcribe recordings/clip.wav --model mlx-community/whisper-small-mlx
```

Add `--language en` for English, `--language hi` for Hindi, or omit it for
language detection. Mixed-language recognition accuracy will vary.

If you need to choose a specific microphone:

```zsh
python -m dictation devices
python -m dictation dictate --seconds 5 --device 0
```

## Understand the code

- `audio.py`: microphone capture, bounded PCM buffering, streaming callbacks and WAV metadata.
- `transcription.py`: MLX Whisper adapter, model choice and elapsed-time measurement.
- `cli.py`: subcommands, validation, terminal events, temporary audio and explicit offline mode.
- `session.py`: reusable recording/transcription pipeline, cleanup and timing metrics.
- `clipboard.py`: explicit, local clipboard copying via macOS pbcopy.
- `native/HotkeyHelper.swift`: native global shortcut registration using the macOS event loop.
- `hotkey.py`: child-process lifecycle, line-based IPC and gating keyboard events during inference.
- `scripts/build-hotkey.sh`: compiles the Swift helper locally.
- `tests/`: audio, transcription, CLI, clipboard and session unit tests.

A 16 kHz, mono 16-bit recording contains 16,000 samples each second, with two bytes
per sample (32,000 bytes/s before the WAV header). The recorder falls back to the
device's native sample rate if 16 kHz is unsupported; Whisper's audio loader
handles conversion. Transcription is inference using existing pretrained weights,
not model training.

Test without downloading a model or accessing your microphone:

```zsh
python -m unittest discover -s tests -v
```

## Privacy and limitations

This milestone does not call a cloud inference API. Downloading model weights
requires internet once. The explicit offline flag prevents Hugging Face Hub model
downloads, assuming all necessary weights have already been cached.
The `record` command intentionally retains its WAV file; delete it when finished.
The `dictate` command uses temporary audio and cleans it up when it exits normally
or encounters an error; abrupt process termination can leave a temporary file.
Interactive recording captures microphone audio continuously until Enter or the
120-second limit. Transcription still happens after recording ends, not live.
The application provides a global shortcut and optional clipboard copying,
but does not yet automatically insert text into other apps or perform LLM rewriting.

## Next milestone

Compare tiny and small on five real dictations (English, Hindi/Hinglish, and
programming terms). Record inference time and manually check transcription errors.
Next, integrate reliable automatic text insertion, then a local text-refinement
provider.
