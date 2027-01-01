"""Fetch the pinned, compressed TinyASR packs for the desktop build."""
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from tinyasr import _models
import hashlib, subprocess

root = Path(__file__).resolve().parents[1] / "build" / "TinyASR"
root.mkdir(exist_ok=True, parents=True)

def fetch(name):
    asset = _models.ASSETS[name]
    path = root / (name + ".gz")
    def valid(file):
        return file.is_file() and file.stat().st_size == asset["size"] and hashlib.sha256(file.read_bytes()).hexdigest() == asset["sha256"]
    if not valid(path):
        tmp = path.with_suffix(".part")
        subprocess.run(["curl", "-fsSL", "--proto", "=https", "--retry", "2", "--max-time", "120", asset["url"], "-o", str(tmp)], check=True)
        if not valid(tmp):
            raise ValueError("Invalid download: " + name)
        tmp.replace(path)
    print("Verified", path.name, path.stat().st_size, flush=True)

with ThreadPoolExecutor(4) as pool:
    list(pool.map(fetch, ["en-ru-uk", "hi-mr-ur", "silero_vad", "tinylid"]))
