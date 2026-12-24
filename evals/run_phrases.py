"""How often is a recorded wake-up or closing phrase missed, and how often does other speech set it off?

    python3 evals/run_phrases.py heard.json     macOS only: the speech comes from its built-in voices

What was heard is kept in the file named, so a change to the matching can be scored again at once.

Each voice teaches each pair of phrases as the app does, then says them again at other speeds.
"""

import json
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "core"), str(ROOT / "vendor/site")]
from layadive import parse  # noqa: E402
from layadive.engines import Engines  # noqa: E402
from layadive.phrases import Phrases, Unusable  # noqa: E402

VOICES = ["Samantha", "Daniel", "Karen", "Moira", "Rishi", "Tessa"]
PAIRS = [("Hey Laya", "That's all, Laya"), ("Good morning computer", "Goodbye computer"), ("Wake up, buddy", "Go to sleep, buddy"), ("Okay Skydive", "Stop listening")]
AFTER = ["open Safari", "scroll down"]
HINT = "Quit Notes. Close the window. Open Safari, Google Chrome, Telegram, Notes, Finder."
TALK = """hey how are you doing today
good morning everyone thanks for joining
good morning mom
that's all for today
that's all I have
okay so let's get started
okay let's go
wake up it's already nine
go to sleep it's late
goodbye see you tomorrow
goodbye everyone
stop it that hurts
are you even listening
hey later we can go to the store
hey buddy what's up
the computer is broken again
I bought a new computer
we went skydiving last summer
stop the car
listen to this song
she told me about it yesterday
it's going to rain this afternoon
can you pass me the salt
the meeting was moved to thursday""".split("\n")


class Memory:
    def call(self, _, **a):
        return None


def listen(jobs):
    """Speaks and transcribes each job, without a hint (as while asleep) and with one (as while awake)."""
    engines = Engines(ROOT / "vendor/llama", ROOT / "models", {"speech_model": "ggml-base.en.bin"})
    engines.engine_dir = ROOT / "vendor/whisper-src/build/bin"
    hear = {}
    with tempfile.TemporaryDirectory() as tmp, ThreadPoolExecutor(4) as ex:

        def speak(job):
            n, (voice, rate, text) = job
            f = Path(tmp) / f"{n}.wav"
            subprocess.run(["say", "-v", voice, "-r", str(rate), "-o", str(f), "--data-format=LEI16@16000", text], check=True)
            return f.read_bytes()

        try:
            for job, wav in zip(jobs, ex.map(speak, enumerate(jobs))):
                hear[job] = (engines.transcribe(wav), engines.transcribe(wav, HINT))
        finally:
            engines.stop()
    return hear


def main():
    commands = [x.split("\t")[1] for x in (ROOT / "evals/intents.tsv").read_text().splitlines() if x]
    jobs = [(v, r, p) for v in VOICES for pair in PAIRS for p in pair for r in (165, 180, 195, 150, 215)]
    jobs += [(v, r, f"{w}, {a}") for v in VOICES for w, _ in PAIRS for a in AFTER for r in (175, 205)]
    others = [(v, 180, t) for v in VOICES[:3] for t in TALK] + [(VOICES[i % 6], 185, t) for i, t in enumerate(commands)]
    kept = Path(sys.argv[1])
    if not kept.exists():
        kept.write_text(json.dumps([[*k, *h] for k, h in listen(jobs + others).items()]))
    hear = {tuple(x[:3]): tuple(x[3:]) for x in json.loads(kept.read_text())}
    missed, total, false_wake, false_close, refused = [], 0, [], [], []
    for v in VOICES:
        for w, c in PAIRS:
            p = Phrases(Memory())
            try:
                for kind, text in (("wake", w), ("close", c)):
                    p.begin(kind)
                    for r in (165, 180, 195):
                        p.take(kind, hear[v, r, text])
            except Unusable as e:
                refused.append(f"{v}: {text!r}: {e}")
                continue
            for r in (150, 215):
                total += 2
                if p.wakes(hear[v, r, w][0]) != "":
                    missed.append(f"{v} wake {w!r}: {hear[v, r, w][0]!r}, taught {p.known['wake']}")
                if not p.closes(hear[v, r, c][1]):
                    missed.append(f"{v} close {c!r}: {hear[v, r, c][1]!r}, taught {p.known['close']}")
            for a in AFTER:
                for r in (175, 205):
                    total += 1
                    text = hear[v, r, f"{w}, {a}"][0]
                    if parse.clean(p.wakes(text) or "").lower().rstrip(".") != a.lower():
                        missed.append(f"{v} wake+command: {text!r} -> {p.wakes(text)!r}, taught {p.known['wake']}")
            for k in others:
                if p.wakes(hear[k][0]) is not None:
                    false_wake.append(f"{hear[k][0]!r} for {p.name('wake')!r}")
                if p.closes(hear[k][1]):
                    false_close.append(f"{hear[k][1]!r} for {p.name('close')!r}")
    pairs = len(VOICES) * len(PAIRS) - len(refused)
    print(f"taught {pairs} pairs; refused {len(refused)}")
    print(f"missed {len(missed)} of {total}; false wake-ups {len(false_wake)} and false closings {len(false_close)} of {pairs * len(others)} other sentences")
    for name, rows in (("refused", refused), ("missed", missed), ("false wake", false_wake), ("false close", false_close)):
        print(f"-- {name}", *rows[:25], sep="\n   ")


main()
