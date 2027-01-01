"""Offline TinyASR live drafts and an independent full-context final pass."""
from functools import lru_cache
import gzip
from pathlib import Path
import re
import sys

import tinyasr as asr

PACKS = {"en": "en-ru-uk", "hi": "hi-mr-ur", "mr": "hi-mr-ur"}
ROOT = Path(sys.prefix).parent / "TinyASR"
if not ROOT.is_dir():
    ROOT = Path(__file__).resolve().parents[1] / "build" / "TinyASR"


@lru_cache(maxsize=1)
def load(pack):
    return asr.Model(ROOT / (pack + ".gz"), vad=ROOT / "silero_vad.gz", offline=True, threads=3)


def stream_for(language, *, indic=False):
    if language:
        return load(PACKS[language]).stream(language=language)
    # The pinned Python binding exposes automatic detection only within one
    # pack. Its underlying detector can rank codes across packs. If English
    # cannot decode the chosen code, replay buffered speech into the Indic pack.
    model = load(PACKS["hi" if indic else "en"])
    detector = asr.NativeDetector(gzip.decompress((ROOT / "tinylid.gz").read_bytes()), model._vad, 3)
    codes = ["hi", "mr"] if indic else ["en", "hi", "mr"]
    return asr.Stream(model._native.stream(codes, detector))


class Preview:
    def __init__(self, language, publish):
        self.language = language
        self.publish = publish
        self.stream = stream_for(language)
        self.pending = []
        self.committed = []
        self.last = ""
        self.indic = False

    def accept(self, data=None):
        if data and not self.language:
            self.pending.append(data)
        try:
            events = self.stream.push(data) if data else self.stream.finish()
        except ValueError as exc:
            if self.language or self.indic or "does not have the language" not in str(exc):
                raise
            self.stream.close()
            self.indic = True
            self.stream = stream_for(None, indic=True)
            buffered, self.pending = self.pending, []
            for chunk in buffered:
                self.accept(chunk)
            if not data:
                self.accept()
            return
        draft = None
        for event in events:
            if isinstance(event, asr.Language):
                self.language = event.code
                self.pending.clear()
            elif isinstance(event, asr.Commit):
                self.committed.extend(event.words)
                draft = ()
            elif isinstance(event, asr.Partial):
                draft = event.open + event.tail
        if draft is not None:
            words = self.committed[-40:] + list(draft)
            text = "".join((" " if i and not w.join else "") + w.text for i, w in enumerate(words))
            if text and text != self.last:
                self.last = text
                self.publish(text[-180:])

    def close(self):
        self.stream.close()


def recognize(path, language=None, vocabulary=""):
    if language == "auto":
        language = None
    if language is None:
        from tinyasr._audio import chunks
        import numpy as np
        preview = Preview(None, lambda _: None)
        try:
            for block in chunks(path):
                pcm = (np.frombuffer(block, dtype="<f4").clip(-1, 1) * 32767).astype("<i2").tobytes()
                for i in range(0, len(pcm), 5120):
                    preview.accept(pcm[i:i+5120])
                    if preview.language:
                        break
                if preview.language:
                    break
            if not preview.language:
                preview.accept()
            language = preview.language or "en"
        finally:
            preview.close()
    if language not in PACKS:
        raise ValueError("Choose English, Hindi or Marathi.")
    result = load(PACKS[language]).transcribe(path, language=language)
    text = result.text
    # TinyASR has no initial prompt. Restore only exact case-insensitive terms.
    for term in re.split(r"[,\n]", vocabulary):
        term = term.strip()
        if term:
            text = re.sub(r"(?<!\w)" + re.escape(term) + r"(?!\w)", lambda _: term, text, flags=re.I)
    return text, language
