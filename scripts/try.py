"""Drives a development build and prints what it did and how long it took.

    python3 scripts/try.py "open calculator" "close calculator"
    python3 scripts/try.py "open notes" "?"             "?" lists what is in front afterwards
    python3 scripts/try.py --say "hey laya" "open calculator" "that's all laya"     speaks each with `say` and sends the audio
    python3 scripts/try.py menu:both                    starts recording both phrases (also menu:wake, menu:close, menu:voice)

Spoken commands need the wake-up phrase first, as in real use. Typed ones don't.
"""

import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

LOGS = Path.home() / "Library/Logs/LayaDive"
LESSON = ["Open Safari and go to GitHub", "Close this window please", "Search for the weather this weekend",
          "Put this window on the left half", "Turn the volume down a little", "Click the search field and type hello"]  # fmt: skip


def speak(text, voice, n):
    wav = Path(tempfile.gettempdir()) / f"layadive-try-{n}.wav"
    subprocess.run(["say", "-v", voice, "-o", str(wav), "--data-format=LEI16@16000", text], check=True)
    return str(wav)


def send(message):
    fd = os.open(LOGS / "dev.fifo", os.O_WRONLY | os.O_NONBLOCK)
    os.write(fd, (json.dumps(message) + "\n").encode())
    os.close(fd)


END = {"ready", "done", "error", "idle", "inspect", "awake", "asleep", "phrase", "setup", "taught"}


def main():
    spoken = "--say" in sys.argv
    commands = [a for a in sys.argv[1:] if not a.startswith("--")]
    log = open(LOGS / "dev.jsonl")
    log.seek(0, os.SEEK_END)
    voice = "Samantha"
    answer = None
    for text in commands:
        if text == "?":  # show what is really in front
            message = {"inspect": True}
        elif text.startswith("voice:"):  # switch the `say` voice for what follows
            voice = text[6:]
            continue
        elif text.startswith("menu:"):
            send({"menu": text[5:]})
            continue
        elif text.startswith("answer:"):  # what to say to the next questions, in the current voice
            answer = text[7:]
            continue
        elif text.startswith("enroll:"):
            message = {"enroll": [speak(p, voice, i) for i, p in enumerate(LESSON)]}
        elif spoken:
            message = {"wav": speak(text, voice, "x")}
        else:
            message = {"event": "text", "text": text}
        start = time.monotonic()
        send(message)
        print(f"> {text}")
        steps, seen = None, 0
        while time.monotonic() - start < (6 if spoken else 90):
            line = log.readline()
            if not line:
                time.sleep(0.005)
                continue
            m = json.loads(line)
            if m["state"] == "inspect":
                print(f"  {m['app']} | {m.get('title', '')[:80]} | window {m.get('window')}{' FULL SCREEN' if m.get('fullscreen') else ''} | {m.get('count')} controls in {m.get('ms')} ms")
                print("    " + "\n    ".join(m.get("elements", [])[: int(os.environ.get("SHOW", 12))]))
                break
            took = (time.monotonic() - start) * 1000
            print(f"  {took:6.0f} ms  {m['state']:9} {m.get('text', '')[:150]}" + (f"  [decided in {m['decide_ms']} ms]" if "decide_ms" in m else ""))
            if m["state"] == "asking" and answer:
                time.sleep(0.3)
                send({"wav": speak(answer, voice, "answer")})
            if m["state"] in END:
                seen, steps = m.get("step", 1), m.get("of", 1)
                if m["state"] != "done" or seen >= steps:
                    break
        else:
            print("  gave up waiting")
        time.sleep(0.6)


main()
