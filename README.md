# Local Dictation Lab — Milestone 8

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
The microphone permission still applies.

7. Enable automatic text insertion (optional):

```zsh
./scripts/build-hotkey.sh
python -m dictation hotkey --offline --paste
```

Grant Accessibility permission if prompted in System Settings > Privacy &
Security > Accessibility. Click an editable field (try TextEdit first), press
the shortcut, dictate, then press it again. The native helper captures the
original focused field before recording and rechecks the application, field,
and caret/selection range when available before inserting text directly.
Direct Accessibility insertion is attempted first. When the original text
field supports editing but not direct insertion, the helper copies the text
and sends a Command+V event specifically to that application's process, only
after rechecking focus. This second method replaces the clipboard contents;
it can report that the paste event was sent, not guarantee delivery. Secure
fields, known terminal apps, changed focus, and unsupported fields fall back
to manual clipboard copying. Uncertain insertions are not retried. No Return
key is sent and no form is submitted. Test with TextEdit first.

8. Optional: refine transcriptions using a locally downloaded Ollama model.

In a separate terminal, start Ollama with cloud features disabled. Quit any
existing Ollama server first if port 11434 is already in use:

```zsh
OLLAMA_NO_CLOUD=1 ollama serve
```

In your project terminal, download a local model once (requires internet):

```zsh
ollama pull qwen3:4b
```

Test just the editor, then enable it for real dictation:

```zsh
python -m dictation refine "Um hey, can we meet tomorrow at 6 pm?"
python -m dictation hotkey --offline --paste --refine --show-raw
```

For a smaller model, pull `qwen3:1.7b` and select it with
`--refine-model qwen3:1.7b`. No Python package or API key is needed.
The Python client calls `127.0.0.1:11434` directly, verifies an installed
supported local model tag, requests structured JSON, and falls back to the raw
transcript on failure or if validation detects changed numbers or links.
Keep Ollama in local-only mode. The editor can still make subtle semantic
mistakes; compare against the raw text when accuracy matters.
It does not reconstruct words the speech recognizer got wrong.

9. Compare a larger multilingual model. Its first run needs a separate download.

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
- `native/HotkeyHelper.swift`: native global shortcut registration and request dispatch.
- `native/TextInsertion.swift`: permission check, safe focused-field tracking and Accessibility text insertion.
- `hotkey.py`: child-process lifecycle, line-based IPC and gating keyboard events during inference.
- `refinement.py`: loopback HTTP client, local Ollama prompt, structured output and validation.
- `benchmark.py`: compare transcription accuracy and first/repeat inference latency using the same WAV file.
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
The application provides a global shortcut, clipboard fallback, native
text insertion and opt-in local LLM rewriting. Ollama must be configured
with cloud features disabled and a locally downloaded model for offline rewriting.

## Milestone 7 — choose a speech recognizer with measurements

Record an identical input for both models. Read the following sentence aloud:

```zsh
python -m dictation record --seconds 10 --output recordings/benchmark.wav
python -m dictation benchmark recordings/benchmark.wav --reference "I am building a local speech recognition application using Whisper and Qwen." --allow-download
```

The benchmark is offline by default. Use `--allow-download` only to cache any
missing model, then omit that flag for subsequent measurements. No Ollama
refinement is performed, so the comparison isolates speech recognition.
By default each model runs twice on the same file. The first call may include
loading and downloads; repeat calls give a better indication of ongoing
latency. These are wall-clock timings, not guaranteed cold-start measurements.
Real-time factor is inference seconds divided by audio seconds (below 1 means
faster than real time); it uses repeat time if available.
Word error rate (WER) compares transcripts with the exact spoken reference
using word insertions, deletions and substitutions. Case and punctuation
are normalized; the score is not a semantic-quality metric.
Without `--reference`, compare the model outputs manually.
Use `--models mlx-community/whisper-tiny` to test only the cached tiny model.

Repeat on five real dictations (English, Hindi/Hinglish and programming terms).
The benchmark does not save reports; your deliberately recorded WAV file
remains on disk until you remove it. Avoid sensitive content in test clips or
shell commands.

Whisper Small is the desktop default based on the initial English sample;
Tiny remains selectable. More speech samples are needed to validate accuracy.

## Milestone 8 — VoiceDock native desktop app

Quit any running terminal hotkey session before launching VoiceDock: only one
process can register Control+Shift+Space. From the project directory:

```zsh
./scripts/build-desktop.sh
open build/VoiceDock.app
```

Keep Ollama running in local-only mode for optional Qwen refinement. The app
launches the existing `.venv313/bin/python` interpreter, so keep the development
app in the project's `build/` directory. It does not install dependencies or
download models. The existing CLI remains available.

- **Overview**: start/stop dictation, current status, recent text and saved-history
  metrics.
- **History**: search, copy, delete, or clear locally saved transcripts.
- **Settings**: choose Whisper Small or Tiny, switch Qwen refinement and
  automatic insertion on/off, and disable future history saving.
- **Menu bar**: open the dashboard, start/stop recording, or quit. Closing the
  window does not close the app.

For microphone access, grant the app permission when macOS prompts you.
For automatic insertion, open Settings in VoiceDock and click Check
Accessibility permission, then grant VoiceDock under System Settings >
Privacy & Security > Accessibility. Recording started from the dashboard or
menu bar copies the result. For automatic insertion, focus an editable field
in another app and use the global shortcut twice. If the original field changes,
the app falls back to the clipboard.

### Native architecture

- `native/DesktopApp.swift`: SwiftUI dashboard, AppKit window and menu-bar item.
- `native/DesktopBackend.swift`: state machine, global shortcut, persistent
  Python process, local JSON-line IPC, and bounded local transcript history.
- `dictation/desktop_worker.py`: recording and AI inference on a worker thread;
  sends status and result events to Swift.

History is stored on this Mac in the app's UserDefaults domain
(`local.dictation.voicedock`), capped at 250 entries. It is not separately
encrypted by the app. Saving is on by default; switch it off in Settings for
future dictations and use Clear history to remove existing saved text. Audio
files remain temporary; closing the app abruptly can leave a temporary file.
The development bundle is ad-hoc signed, not notarized or independently
installable. It uses the same on-device inference and clipboard safeguards as
the CLI.

The next steps are testing real recording/insertion on the native UI, adding
custom vocabulary, and measuring end-to-end latency. Meeting transcription
and other extras are intentionally out of scope for this milestone.
