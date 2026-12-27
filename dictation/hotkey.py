"""Bridge between the native macOS hotkey helper and Python dictation."""

import json
from pathlib import Path
import subprocess
from threading import Condition, Event, Thread
from time import time
from collections.abc import Sequence

HELPER = Path(__file__).resolve().parent.parent / "build" / "hotkey-helper"


class HotkeyBridge:
    """Exchange hotkey events and correlated JSON commands over local pipes."""

    def __init__(self, command: Sequence[str] | None = None):
        self.command = list(command) if command is not None else [str(HELPER)]
        self._condition = Condition()
        self._ready = False
        self._closed = False
        self._accepting = False
        self._pending = False
        self._next_id = 0
        self._waiting_id: int | None = None
        self._reply: str | None = None
        self._process: subprocess.Popen[str] | None = None
        self._reader: Thread | None = None

    def _receive(self, message: str) -> None:
        with self._condition:
            if message == "ready":
                self._ready = True
            elif message == "toggle" and self._accepting:
                # Coalesce repeated events. Never queue requests during inference.
                self._pending = True
            elif message.startswith("reply\t"):
                parts = message.split("\t", 2)
                if len(parts) == 3 and parts[1] == str(self._waiting_id):
                    self._reply = parts[2]
            self._condition.notify_all()

    def _read_events(self) -> None:
        assert self._process is not None and self._process.stdout is not None
        try:
            for line in self._process.stdout:
                self._receive(line.strip())
        finally:
            with self._condition:
                self._closed = True
                self._condition.notify_all()

    def __enter__(self):
        try:
            self._process = subprocess.Popen(
                self.command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                text=True, bufsize=1,
            )
        except FileNotFoundError as exc:
            raise RuntimeError("Hotkey helper not built. Run ./scripts/build-hotkey.sh.") from exc
        self._reader = Thread(target=self._read_events, daemon=True)
        self._reader.start()
        try:
            with self._condition:
                self._condition.wait_for(lambda: self._ready or self._closed, timeout=5)
                if not self._ready or self._closed:
                    raise RuntimeError("Hotkey helper did not start. Check the terminal for errors.")
        except BaseException:
            self.close()
            raise
        return self

    def set_accepting(self, enabled: bool) -> None:
        with self._condition:
            self._accepting = enabled
            self._pending = False
            self._condition.notify_all()

    def wait_for_toggle(self, finished: Event | None = None) -> bool:
        """Return True on a shortcut, False if recording has reached its limit."""
        with self._condition:
            while True:
                if self._closed:
                    raise RuntimeError("Hotkey helper stopped unexpectedly.")
                if finished is not None and finished.is_set():
                    return False
                if self._pending:
                    self._pending = False
                    return True
                self._condition.wait(timeout=0.1)

    def request(self, action: str, *, text: str | None = None) -> str:
        """Send one request, and accept only the reply with the matching ID."""
        with self._condition:
            if self._closed or self._process is None or self._process.stdin is None:
                return "unavailable"
            if self._waiting_id is not None:
                raise RuntimeError("A native request is already in flight.")
            self._next_id += 1
            self._waiting_id = self._next_id
            self._reply = None
            payload = {"id": self._waiting_id, "action": action, "deadline": time() + 3.0}
            if text is not None:
                payload["text"] = text
            try:
                self._process.stdin.write(json.dumps(payload, ensure_ascii=True) + "\n")
                self._process.stdin.flush()
                self._condition.wait_for(lambda: self._reply is not None or self._closed, timeout=3.0)
                if self._reply is not None:
                    return self._reply
                # An insertion request may have reached the field before its reply
                # was lost. The caller must not automatically retry it.
                return "uncertain" if action == "insert" else "unavailable"
            except (OSError, ValueError):
                return "uncertain" if action == "insert" else "unavailable"
            finally:
                self._waiting_id = None
                self._reply = None

    @property
    def alive(self) -> bool:
        with self._condition:
            return not self._closed

    def close(self) -> None:
        process = self._process
        if process is None:
            return
        if process.stdin is not None:
            process.stdin.close()  # EOF is the native helper's shutdown signal.
        try:
            process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            process.terminate()
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
        if self._reader is not None:
            self._reader.join(timeout=2)
        if process.stdout is not None:
            process.stdout.close()

    def __exit__(self, exc_type, exc_value, traceback) -> None:
        self.close()
