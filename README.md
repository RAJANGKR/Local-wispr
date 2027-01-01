# VoiceDock 0.4.0 — offline TinyASR

The Mac app uses TinyASR for live drafts and a full-context pass after stop.
Only the final transcript enters optional Gemini or local Qwen editing, history
and insertion. No audio is sent to either text editor. Select English, Hindi
or Marathi for faster first words. Auto selects one language per recording.
Vocabulary restores matching terms' capitalization. Cancel via Overview or
the menu bar to discard a session. A 10-second microphone close timeout
restarts the worker if closing stalls.

## Build on Apple Silicon

Use Python 3.13, the Swift command line tools and the local project directory.

```sh
python3.13 -m venv .venv313
source .venv313/bin/activate
python -m pip install -e .
python scripts/fetch-tinyasr.py
python scripts/package-desktop.py
```

The independent tinyasr 0.3.0 wheel includes a native Rust engine. The fetch
script checks the two recognizers, Silero voice detector and TinyLID language
detector against the wheel's pinned sizes and digests. Only setup needs internet.
The packaged app includes all four assets. For development keep build/TinyASR.
The adapter uses the pinned wheel's internal detector API for cross-pack language
selection. Recheck this if upgrading the wheel. Optional legacy Whisper CLI
models require the legacy extra and separate downloads.

Quit VoiceDock, replace the copy in Applications with dist/VoiceDock.app, then
run scripts/finish-tinyasr.sh to verify installed assets and remove the shared
Hugging Face Whisper Tiny and Small caches. Other applications using those
exact caches would have to download them again.

## Earlier development milestones

The following historical notes describe earlier Whisper builds. For today's
installation use the instructions above.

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
transcript on failure. If the first output changes, removes, adds, or reorders
protected literal numbers, URLs or email addresses, the client retries once
with unique placeholders for those values, restores them in Python, and
validates the result again. If that still fails, the raw transcript is used.
The retry may add latency, and failed refinement time is included in new
desktop history metrics; rejected edits are marked as Whisper-only.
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

## Milestone 9 — custom vocabulary

In VoiceDock Settings, enter names and technical terms in the Custom
vocabulary field, separated by commas or new lines. The list is optional,
persisted in UserDefaults and limited to 30 distinct terms and 600 UTF-8
bytes by the Python worker. It is passed to Whisper as its initial prompt,
not a search-and-replace rule or text-refinement instruction. Hints can help
recognize names but can also bias recognition toward words you did not say;
test on varied clips and leave the field empty when no hints are useful.

Use the same existing recording to compare recognition with and without hints:

```zsh
python -m dictation benchmark recordings/benchmark.wav --models mlx-community/whisper-small-mlx --reference "I am building a local speech recognition application using Whisper and Qwen."
python -m dictation benchmark recordings/benchmark.wav --models mlx-community/whisper-small-mlx --reference "I am building a local speech recognition application using Whisper and Qwen." --vocabulary "Whisper, Qwen, Ollama, speech recognition"
```

Quit VoiceDock before reopening a rebuilt development bundle. History and
settings stay in the same application preferences domain across normal app
restarts and system reboots; a separate database is not necessary for the
current capped history. Larger history and indexed queries may justify
SQLite later.

## Milestone 10 — floating recording indicator

When a desktop dictation starts, a small, click-through AppKit panel appears
near the bottom of the display under the pointer. It shows microphone opening,
recording elapsed time, transcription and optional refinement, followed by a
brief copy/insertion status or warning. The timer starts when the worker
actually opens the input stream. It does not display transcript text.

`native/RecordingIndicator.swift` builds the SwiftUI status view and its
non-activating NSPanel. The panel never requests keyboard focus or handles
mouse events, so it is designed to preserve the original editable-field
target. Settings includes a toggle to hide it. The actual placement and
behaviour in other apps (especially full-screen spaces) need desktop testing.

Quit VoiceDock, reopen the rebuilt bundle, then click into a TextEdit
document and press Control+Shift+Space. Check the indicator and repeat the
shortcut to stop. Verify the final text, and then check History. Closing the
dashboard should leave the global shortcut and indicator available.
Meeting transcription and other extras remain out of scope.

## Milestone 11 — latency profiling and model choice

New saved dictations show separate Whisper and Qwen elapsed times, plus the
retry count when a successful edit required two attempts. Existing history
remains readable. VoiceDock Settings now offers the installed Qwen3 4B model
by default, or the optional Qwen3 1.7B model for a speed/quality comparison.
The smaller model must be downloaded explicitly before selecting it:

```zsh
ollama pull qwen3:1.7b
```

No model is downloaded by the desktop app. Both selections use the same
structured-output, local-model verification, validation and fallback logic.
Smaller models may be faster, but may also follow editing instructions less
reliably. Compare the same input before changing the default.

To profile a text-only edit with the installed model:

```zsh
python -m dictation refine "Um hey, can we meet tomorrow at 6 pm?" --profile
```

The profiler separates server model-loading, prompt-evaluation and token-
generation durations. It also reports output tokens per second and counts
completed editor requests. Timings are summed across a successful protected
value retry; total wall-clock time includes additional local overhead.
Server metrics are marked unavailable if missing. A repeated prompt may
benefit from Ollama's caches, so repeat timings are not cold-start timings.

Quit and reopen the rebuilt VoiceDock bundle to use the new settings.

## Milestone 12 — startup and login items

VoiceDock Settings includes **Launch VoiceDock at login**. Registration uses
Apple's `ServiceManagement.SMAppService.mainApp` API. It is not enabled by the
build script or on startup: you choose whether to register it. The toggle
reflects macOS registration status, including pending approval or failure.
Use Open Login Items settings to review or approve it yourself.

You may also disable **Show dashboard when app launches** to leave VoiceDock
available from the menu bar without opening its window. The app starts the
Python worker but does not access the microphone until you begin dictation.
Ollama must still be running separately for optional refinement.

The app is still a development bundle that requires the existing project
directory and Python environment. macOS may require reapproval after a
rebuild or relocation. Turn automatic startup off before moving or deleting
the development app. A real logout/login test is needed to verify registration.

Run the native login-item controller tests (mock service, no actual system
settings changed):

```zsh
./scripts/test-desktop.sh
```

## Milestone 13 — packaged personal Mac application

Build a separate app bundle that includes the Python 3.13 interpreter,
standard library, installed dependency packages and dictation backend:

```zsh
source .venv313/bin/activate
python scripts/package-desktop.py
```

This creates `dist/VoiceDock.app` without replacing the development app in
`build/`. It copies the local Python environment's dependencies, excluding
the editable project reference, bytecode caches and unused Tcl/Tk/IDLE.
It relocates framework library references, checks the embedded interpreter
and worker protocol, and ad-hoc signs the bundle. It refuses to overwrite
an existing packaged app. There are no dependency or model downloads.

The packaged app uses its own Python runtime regardless of where the app
bundle is located. The desktop recording adapter directly reads mono 16-bit
PCM WAV and resamples it to 16 kHz with SciPy, so it does not depend on
the system FFmpeg executable. FFmpeg remains a dependency of the CLI's
general file transcription path.

Quit the development app, then test the package:

```zsh
open dist/VoiceDock.app
```

For personal installation, quit VoiceDock and drag the packaged app from
`dist/` into Applications in Finder. Keep only one VoiceDock process running.
Only after testing the installed app should you try enabling Launch VoiceDock
at login. macOS may request new microphone or Accessibility approval.

The app reuses the existing Hugging Face model cache and local Ollama server
instead of copying multi-gigabyte weights. On another Mac you would need to
download the Whisper models and install/configure Ollama for refinement.
This is an Apple Silicon, ad-hoc signed personal package, not a notarized
installer or a tested cross-machine distribution. If the build session lacks
Metal access, GPU inference must be tested separately on the actual desktop.

### VoiceDock application icon

The original mint waveform icon is rendered by `scripts/render-icon.swift`
using Core Graphics. Its transparent 1024-pixel PNG and multi-resolution
macOS ICNS file live in `native/assets/`. Regenerate them if the artwork changes:

```zsh
./scripts/build-icon.sh
```

The desktop build copies the ICNS into the app's Resources directory and
registers it through `CFBundleIconFile` in Info.plist. The packaged build
inherits this icon; no additional image-generation dependencies are needed.

## Milestone 14 — hybrid refinement and everyday dictation

VoiceDock 0.3.0 keeps microphone capture and Whisper recognition local.
The desktop app defaults to local Qwen refinement; choose Gemini explicitly in
Settings → Text refinement to use online editing instead. If the cloud request
fails (including missing API key, network failure, quota, blocked or invalid
output), VoiceDock tries the selected local Ollama model. If both fail, it
returns the original Whisper transcript and shows the actual fallback outcome.

### Configure Gemini

1. Create an API key at https://aistudio.google.com/api-keys (check model
   availability and free-tier limits for your project).
2. In VoiceDock → Settings → Text refinement, turn refinement on and select
   **Gemini (online, with local fallback)**.
3. Paste the API key into the secure field and click **Save key**. It is
   stored in your macOS Keychain, never the project or UserDefaults.
4. The default model is `gemini-helium`; replace the model ID in Settings
   if your project requires another compatible Gemini model.
5. Click **Test Gemini** to verify a real edit with a fixed sample sentence.
   Only then test a normal dictation.

Gemini is not fully local. Only the current transcript, with known literal
numbers, URLs and email addresses replaced by reversible placeholders, is sent
to Google's HTTPS endpoint. The rest of the transcript may contain personal
information. No audio or saved history is sent. Google's free tier has quotas;
content may be used to improve products under its terms. Use local mode for
confidential dictation. See https://ai.google.dev/gemini-api/docs/pricing.
VoiceDock does not enable billing, download models, or automatically upload
anything when local mode is selected.

Additional features:
- Language picker: auto-detection, English, Hindi, Marathi; Whisper still runs
  on-device. Language selection is not translation and accuracy varies.
- Natural, professional and structured writing styles for both editors.
- Raw Whisper transcript available beneath new refined history entries, with
  Copy original; export saved final transcripts as a local UTF-8 text file.
  Existing history is preserved; older entries have no saved raw transcript.

The new HTTPS adapter is `dictation/gemini.py`; the existing worker routes
requests and validates outputs. `native/GeminiCredentials.swift` uses Apple's
Security framework and sends the key only through the private worker pipe.
The bundled certifi CA store verifies the TLS connection. No new model weights
or paid SDK are required.

Test with `python -m unittest discover -s tests` and
`./scripts/test-desktop.sh`, then rebuild the personal app using
`python scripts/package-desktop.py`. The live Gemini and Microphone/Metal
checks require the installed app, user permissions, internet for Gemini and
the user's own key.
