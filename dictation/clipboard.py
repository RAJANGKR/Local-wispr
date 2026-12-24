"""Explicit, opt-in copying to the macOS clipboard."""

import subprocess


def copy_text(text: str) -> None:
    """Use the system clipboard utility without shell interpolation."""
    if not text.strip():
        return
    subprocess.run(
        ["/usr/bin/pbcopy"], input=text, text=True, check=True, timeout=5
    )
