#!/usr/bin/env python3
"""Build a relocatable Apple Silicon development app from the installed Python runtime.

No downloads or model weights are copied. The bundle is for local testing
on compatible Macs; it is ad-hoc signed, not notarized.
"""
from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parent.parent
DIST = ROOT / "dist"
APP = DIST / "VoiceDock.app"
FRAMEWORK = Path(sys.base_prefix).resolve()
PYTHON_VERSION = f"{sys.version_info.major}.{sys.version_info.minor}"
SITE = Path(sys.prefix) / "lib" / f"python{PYTHON_VERSION}" / "site-packages"
MAGIC = {b"\xcf\xfa\xed\xfe", b"\xfe\xed\xfa\xcf", b"\xca\xfe\xba\xbe", b"\xbe\xba\xfe\xca", b"\xca\xfe\xba\xbf"}


def run(*args, **kwargs):
    return subprocess.run([str(arg) for arg in args], check=True, **kwargs)


def ignore_runtime(directory, names):
    # Tcl/Tk and IDLE are Python's graphical tooling; VoiceDock uses AppKit.
    return [name for name in names if name in {"__pycache__", "site-packages", "test", "idlelib", "tkinter"}
            or name.startswith("_tkinter.")]


def ignore_site(directory, names):
    return [name for name in names if name == "__pycache__" or name.startswith("__editable__")
            or name.startswith("local_dictation_lab-")]


def is_macho(path: Path) -> bool:
    if not path.is_file() or path.is_symlink():
        return False
    with path.open("rb") as file:
        return file.read(4) in MAGIC


def relocate_framework(runtime: Path):
    """Replace dependencies on the source Python framework with relative paths."""
    source = str(FRAMEWORK) + "/"
    changed = 0
    for path in runtime.rglob("*"):
        if not is_macho(path):
            continue
        listing = subprocess.run(["/usr/bin/otool", "-L", str(path)], capture_output=True, text=True)
        if listing.returncode:
            continue  # e.g. data file sharing a fat-binary magic prefix
        dependencies = {line.strip().split(" (compatibility version", 1)[0]
                        for line in listing.stdout.splitlines() if line.startswith("\t")}
        id_result = subprocess.run(["/usr/bin/otool", "-D", str(path)], capture_output=True, text=True)
        ids = {line.strip() for line in id_result.stdout.splitlines()[1:] if line.startswith(source)}
        edits = []
        if ids:
            edits.extend(["-id", "@rpath/" + path.name])
        for dependency in sorted(dependencies - ids):
            if dependency.startswith(source):
                bundled = runtime / dependency[len(source):]
                if not bundled.exists():
                    raise RuntimeError(f"Missing bundled library: {bundled}")
                relative = os.path.relpath(bundled, path.parent)
                edits.extend(["-change", dependency, "@loader_path/" + relative])
        if edits:
            run("/usr/bin/install_name_tool", *edits, path, stderr=subprocess.DEVNULL)
            run("/usr/bin/codesign", "--force", "--sign", "-", path)
            changed += 1
    print(f"Relocated and signed {changed} native runtime binaries.", flush=True)


def smoke_test(runtime: Path, scratch: Path):
    env = os.environ.copy()
    env.update({
        "PYTHONHOME": str(runtime), "PYTHONNOUSERSITE": "1",
        "PYTHONDONTWRITEBYTECODE": "1", "HF_HUB_OFFLINE": "1",
        "HF_HUB_DISABLE_TELEMETRY": "1",
        "NUMBA_CACHE_DIR": str(scratch / "numba"),
        "PATH": "/usr/bin:/bin:/usr/sbin:/sbin",
    })
    env.pop("PYTHONPATH", None)
    python = runtime / "bin" / f"python{PYTHON_VERSION}"
    code = """
import sys
from pathlib import Path
import ssl, wave, certifi
import dictation, numpy, scipy.signal, scipy.sparse.linalg, sounddevice
import importlib.util
assert Path(dictation.__file__).is_relative_to(Path(sys.prefix)), dictation.__file__
assert Path(numpy.__file__).is_relative_to(Path(sys.prefix)), numpy.__file__
assert Path(importlib.util.find_spec("mlx_whisper").origin).is_relative_to(Path(sys.prefix))
print('Embedded Python:', sys.executable)
ssl.create_default_context(cafile=certifi.where())
print('Embedded CPU dependencies and TLS trust store verified.')
try:
    import mlx_whisper
    print('Embedded MLX imported successfully.')
except ImportError as error:
    if "No Metal device available" not in str(error):
        raise
    print('Deferred live MLX check: this execution context has no Metal device.')
"""
    run(python, "-s", "-P", "-B", "-c", code, cwd=scratch, env=env)
    result = run(python, "-s", "-P", "-B", "-u", "-m", "dictation.desktop_worker",
                 input="", text=True, capture_output=True, cwd=scratch, env=env)
    if '"event": "ready"' not in result.stdout:
        raise RuntimeError("Embedded worker did not report ready.")
    print("Embedded worker IPC handshake passed.", flush=True)


def main():
    if PYTHON_VERSION != "3.13" or not (FRAMEWORK / "Python").is_file() or not SITE.is_dir():
        raise SystemExit("Run this script with the project's Python 3.13 framework virtual environment.")
    if APP.exists():
        raise SystemExit(f"{APP} already exists. Move that previous package elsewhere before rebuilding.")
    DIST.mkdir(exist_ok=True)
    run(ROOT / "scripts" / "build-desktop.sh", cwd=ROOT)
    with tempfile.TemporaryDirectory(prefix=".voicedock-package-", dir=DIST) as stage:
        stage = Path(stage)
        bundle = stage / "VoiceDock.app"
        shutil.copytree(ROOT / "build" / "VoiceDock.app", bundle, symlinks=True)
        runtime = bundle / "Contents" / "Resources" / "PythonRuntime"
        runtime.mkdir(parents=True)
        print("Copying Python standard library and native runtime…", flush=True)
        shutil.copy2(FRAMEWORK / "Python", runtime / "Python")
        (runtime / "bin").mkdir()
        # Python.org's bin/python is a launcher that delegates to this embedded
        # interpreter application. Bundle the actual interpreter instead.
        interpreter = FRAMEWORK / "Resources" / "Python.app" / "Contents" / "MacOS" / "Python"
        shutil.copy2(interpreter, runtime / "bin" / f"python{PYTHON_VERSION}")
        shutil.copytree(FRAMEWORK / "lib", runtime / "lib", symlinks=True, ignore=ignore_runtime)
        print("Copying installed dependency packages; excluding project links and bytecode caches…", flush=True)
        packages = runtime / "lib" / f"python{PYTHON_VERSION}" / "site-packages"
        shutil.copytree(SITE, packages, symlinks=True, ignore=ignore_site)
        shutil.copytree(ROOT / "dictation", packages / "dictation", symlinks=True, ignore=ignore_site)
        print("Relocating embedded library paths…", flush=True)
        relocate_framework(runtime)
        scratch = stage / "smoke-test"
        scratch.mkdir()
        smoke_test(runtime, scratch)
        print("Signing and verifying the complete app bundle…", flush=True)
        run("/usr/bin/codesign", "--force", "--sign", "-", bundle)
        run("/usr/bin/codesign", "--verify", "--strict", bundle)
        bundle.rename(APP)
    print(f"Packaged application: {APP}", flush=True)


if __name__ == "__main__":
    main()
