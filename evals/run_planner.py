"""Compares models at splitting a spoken goal into steps LayaDive can do.

    python3 evals/run_planner.py out.md model.gguf qwen2.5:7b ...

Prints goals planned well, time and memory. Every plan goes to out.md: read them, the patterns can be wrong.
"""
import json
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "core"), str(ROOT / "vendor/site")]
from layadive.agent import Agent  # noqa: E402
from layadive.engines import Engines, ollama_model  # noqa: E402

PASSES = 2
# goal, patterns that must appear in this order among the steps; None: should give no steps
PLANS = [
    ("find a wikipedia article about pancakes and open it", [r"wikipedia|search", r"pancake"]),
    ("play a video about sourdough on youtube", [r"youtube", r"sourdough", r"click"]),
    ("start a new note that says buy milk", [r"open (?:the )?notes\b", r"type .*milk"]),
    ("look up trains to hamburg and open the first result", [r"hamburg", r"click"]),
    ("open my website project and show it in the browser", [r"website project"]),
    ("write see you at eight in the messages app and press enter", [r"open (?:the )?messages\b(?! project)", r"type .*eight", r"enter"]),
    ("search github for a markdown editor", [r"github", r"markdown"]),
    ("open a new tab and go to the news on bbc", [r"new tab", r"bbc"]),
    ("open spotify and search for jazz", [r"open (?:the )?spotify", r"(?:search|type).*jazz"]),
    ("go to google maps and look up the nearest pharmacy", [r"maps", r"pharmac"]),
    ("open system settings and click bluetooth", [r"open (?:the )?system settings", r"click .*bluetooth"]),
    ("open safari then go to reddit and scroll down", [r"open (?:the )?safari", r"reddit", r"scroll down"]),
    ("open the calendar and click today", [r"open (?:the )?calendar", r"click .*today"]),
    ("find the weather for tomorrow in paris", [r"(?:search|type|weather).*(?:weather|paris)"]),
    ("open notes click new note and type shopping list", [r"open (?:the )?notes\b", r"click .*new note", r"type .*shopping list"]),
    ("go to amazon and search for a usb c cable", [r"amazon", r"(?:search|type).*usb"]),
    ("open telegram and click on saved messages", [r"open (?:the )?telegram", r"click .*saved messages"]),
    ("open my photo sorter project and then open the terminal", [r"photo sorter project", r"open (?:the )?terminal"]),
    ("search for flights to rome and open the first link", [r"flights.*rome", r"click"]),
    ("go to netflix and click continue watching", [r"netflix", r"click .*continue watching"]),
    ("open textedit and type hello world then press enter", [r"open (?:the )?text ?edit", r"type .*hello world", r"enter"]),
    ("open two apps mail and calendar", [r"open (?:the )?mail", r"open (?:the )?calendar"]),
    ("open chrome make a new tab and search for swift tutorials", [r"open (?:the )?(?:google )?chrome", r"new tab", r"swift tutorials"]),
    ("go to hacker news and open the top story", [r"hacker ?news|ycombinator", r"click"]),
    ("open finder and click downloads", [r"open (?:the )?finder", r"click .*downloads"]),
    ("make me a sandwich", None),
    ("turn off the oven", None),
    ("walk the dog", None),
    ("fix my car", None),
    ("water the plants", None),
    # Added after the prompt was last changed, so they show how it does on goals it wasn't tuned on.
    ("open the app store and search for a timer", [r"open (?:the )?app store", r"(?:search|type).*timer"]),
    ("go to wikipedia and search for black holes", [r"wikipedia", r"(?:search|type).*black holes"]),
    ("open reminders and type call the dentist then press enter", [r"open (?:the )?reminders", r"type .*dentist", r"enter"]),
    ("open my tic tac toe project and scroll down", [r"tic tac toe project", r"scroll down"]),
    ("go to gmail and click compose", [r"gmail|mail\.google", r"click .*compose"]),
    ("open system settings click wi-fi and scroll down", [r"open (?:the )?system settings", r"click .*wi-?fi", r"scroll down"]),
    ("search for vegan restaurants and open the first result", [r"vegan restaurants", r"click"]),
    ("open music and search for miles davis", [r"open (?:the )?(?:apple )?music", r"(?:search|type).*miles davis"]),
    ("mow the lawn", None),
    ("cook dinner for me", None),
]  # fmt: skip
FORMS = re.compile(r"^(?:open |go to |search for |click |type |press enter|scroll down|new (?:tab|note|window)$|open browser|search youtube for |press command [a-z]$|play music|quit )", re.I)
SYSTEM = Agent.REWORD.format(apps="Safari, Google Chrome, Notes, TextEdit, Finder, Calendar, Mail, Messages, Music, Spotify, Telegram, Reminders, System Settings, App Store, Terminal, Calculator")
SCHEMA = {"type": "object", "properties": {"steps": {"type": "array", "maxItems": 8, "items": {"type": "string"}}}, "required": ["steps"], "additionalProperties": False}


def good(goal, patterns, steps):
    if patterns is None:
        return not steps
    at = 0
    for p in patterns:
        at = next((i for i in range(at, len(steps)) if re.search(p, steps[i], re.I)), None)
        if at is None:
            return False
    invented = "project" not in goal and any("project" in s for s in steps)
    return not invented and all(FORMS.match(s) and "<" not in s for s in steps)


def main():
    report = Path(sys.argv[1]).open("a", buffering=1)  # a line at a time, so a crash loses nothing
    for name in sys.argv[2:]:
        engines = Engines(ROOT / "vendor/llama", ROOT / "models", {"writer_model": name, "speech_model": ""})
        path = Path(name) if name.endswith(".gguf") else ollama_model(name)
        engines.writer_path = lambda path=path: path.resolve()
        try:
            t = time.perf_counter()
            engines.write("Say ok.", "ok", 5)
            load, times, score = time.perf_counter() - t, [], {True: 0, False: 0}
            for goal, want in PLANS * PASSES:
                t = time.perf_counter()
                raw = engines.write(SYSTEM, f"The user said: {goal}", 300, SCHEMA)
                times.append(time.perf_counter() - t)
                try:
                    steps = json.loads(raw)["steps"]
                except (ValueError, KeyError):
                    steps = ["BROKEN " + raw[:80]]
                ok = good(goal, want, steps)
                score[want is None] += ok
                report.write(f"{Path(name).name[:26]} | {'ok ' if ok else 'BAD'} | {goal} | {steps}\n")
            memory = int(subprocess.run(["ps", "-o", "rss=", "-p", str(engines.writer.proc.pid)], capture_output=True, text=True).stdout or 0) / 1e6
            no = sum(w is None for _, w in PLANS) * PASSES
            print(f"{Path(name).name}: planned {score[False]}/{len(times) - no}, declined the impossible {score[True]}/{no}, median {sorted(times)[len(times) // 2]:.2f} s, slowest {max(times):.2f} s, load {load:.1f} s, {path.stat().st_size / 1e9:.1f} GB file, {memory:.1f} GB in memory", flush=True)
        except Exception as e:
            print(f"{name}: FAILED {type(e).__name__}: {e}", flush=True)
        finally:
            engines.stop()


main()
