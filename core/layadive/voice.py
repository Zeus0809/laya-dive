"""Only obeys the voice it was taught. The profile is a list of 512 numbers, not a recording."""

import json
import threading
import wave
from io import BytesIO

FLOOR, CEILING = 0.32, 0.55
# Short commands score lower than the lesson's sentences, so a cutoff taken from those refused a third of the
# owner's commands. Holding the key is protection of its own; an open microphone keeps the stricter cutoff.
KEY_HELD = 0.40


class Voice:
    """Compares speakers. `vault` is the host, which keeps the profile in protected storage."""

    def __init__(self, model_path, vault):
        self.model_path, self.vault = str(model_path), vault
        self.profile = None
        self.threshold, self.last = FLOOR, 0.0
        self.wanted = True  # the host turns this off when the user does; until it says so, the check is on
        self._extractor = None
        self._lock = threading.Lock()

    @property
    def enrolled(self):
        return self.profile is not None

    @property
    def checking(self):
        return self.enrolled and self.wanted

    def load(self):
        stored = self.vault.call("vault_get", name="voice")
        if stored:
            data = json.loads(stored)
            self.profile, self.threshold = data["profile"], float(data["threshold"])
        return self.enrolled

    def embed(self, wav):
        import numpy as np
        import sherpa_onnx

        with wave.open(BytesIO(wav)) as w:
            if w.getframerate() != 16000 or w.getnchannels() != 1 or w.getsampwidth() != 2:
                raise ValueError("expected 16 kHz mono 16-bit audio")
            x = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768
        x = trim(x, np)
        if len(x) < 4800:  # under 0.3 s there is no voice to compare
            return None
        while len(x) < 32000:  # short commands score more steadily when looped to 2 s
            x = np.concatenate([x, x])
        with self._lock:
            if self._extractor is None:
                self._extractor = sherpa_onnx.SpeakerEmbeddingExtractor(
                    sherpa_onnx.SpeakerEmbeddingExtractorConfig(model=self.model_path, num_threads=2, provider="cpu")
                )
            stream = self._extractor.create_stream()
            stream.accept_waveform(16000, x)
            stream.input_finished()
            v = np.array(self._extractor.compute(stream), dtype=np.float32)
        return (v / (np.linalg.norm(v) + 1e-9)).tolist()

    def enroll(self, wavs):
        """Learns from several phrases; refuses if they do not sound like one person."""
        vs = [v for v in (self.embed(w) for w in wavs) if v]
        if len(vs) < 3:
            raise ValueError("I need at least three clear phrases")
        # Each phrase against the average of the others: what a genuine command will look like.
        own = [dot(v, mean([u for j, u in enumerate(vs) if j != i])) for i, v in enumerate(vs)]
        if min(own) < FLOOR:
            raise ValueError("Those phrases sounded too different from each other. Try again somewhere quieter")
        profile, threshold = mean(vs), max(FLOOR, min(CEILING, min(own) - 0.12))
        self.vault.call("vault_set", name="voice", text=json.dumps({"profile": profile, "threshold": threshold}))
        self.profile, self.threshold = profile, threshold  # only once the host has allowed and saved it
        return self.threshold

    def similarity(self, wav):
        v = self.embed(wav)
        return dot(v, self.profile) if v and self.profile else 0.0

    def allows(self, wav, open_mic=False):
        self.last = self.similarity(wav)
        return self.last >= (self.threshold if open_mic else min(self.threshold, KEY_HELD))


def trim(x, np):
    """Cuts leading and trailing quiet."""
    if not len(x):
        return x
    frame = 320
    n = len(x) // frame
    if n < 2:
        return x
    level = np.sqrt((x[: n * frame].reshape(n, frame) ** 2).mean(axis=1))
    loud = np.nonzero(level > max(0.004, float(level.max()) * 0.08))[0]
    return x[max(0, loud[0] - 3) * frame : (loud[-1] + 4) * frame] if len(loud) else x[:0]


def dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def mean(vs):
    m = [sum(c) / len(vs) for c in zip(*vs)]
    size = sum(c * c for c in m) ** 0.5 or 1.0
    return [c / size for c in m]
