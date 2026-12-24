"""How many naturally worded commands end in the right action, and what does the writer model add?

    python3 evals/run_commands.py [writer model]

Uses the real models and a pretend Mac, so nothing is touched. Each line: what is said, then a pattern for what must be done
(calls joined by "; "), or "nothing". Each is tried with the quick path alone and with the writer model behind it.
"""

import json
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "core"), str(ROOT / "vendor/site"), str(ROOT / "tests")]
from fakes import FakeHost  # noqa: E402
from layadive.agent import Agent  # noqa: E402
from layadive.config import Config  # noqa: E402
from layadive.engines import Engines  # noqa: E402

CASES = """
switch to a tab left | shortcut previous_tab
go to the tab that's left from the current tab | shortcut previous_tab
clear the search bar | shortcut clear_address_bar$
focus on the URL line | shortcut address_bar$
type pancakes in the search bar in the browser | address_bar; type_text pancakes$
open Chrome browser | open_app Google Chrome$
go to tab one | shortcut tab_1$
I want to see what's in the tab next to this one | shortcut (next|previous)_tab$
make the letters on this page a bit bigger | shortcut zoom_in|keys
could you bring Telegram to the front | open_app Telegram$
get me to the end of this page | scroll bottom$
I'm done with this tab | shortcut close_tab$
bring back the tab I just closed | shortcut reopen_tab|keys cmd,shift,t
put the word bananas into the address field | address_bar; type_text bananas$
wipe the address bar and write weather in Lisbon | clear_address_bar; type_text weather in lisbon$
this song is terrible skip it | media next$
it's too loud in here | system volume_down$
take me to the BBC website | open_url .*bbc
I need a calculator | open_app Calculator$
go one page back | shortcut back$
load this page again | shortcut refresh$
start a fresh browser tab and look for cheap flights to Oslo | new_tab; open_url .*flights.*oslo
open my browser and go to wikipedia | open_app Google Chrome; open_url .*wikipedia
let me see all my windows | system (mission_control|app_windows)$
make this window take up the whole screen | window (maximize|fullscreen)$
move this window over to the right side | window right$
close whatever window is open | window close$
open up the notes app and write call mom | open_app Notes; type_text call mom$
find me a recipe for lentil soup | open_url .*lentil
scroll a bit further down | scroll down$
go back up to the start of the page | scroll top$
get rid of the text I have selected | shortcut delete$|keys delete
copy everything on this page | select_all; shortcut copy$
I want to listen to something, start the music | media playpause$
turn the sound all the way down | system (mute|volume 0)
set the sound to about a third | system volume 3\\d$
it's too bright switch to the dark theme | system dark$
which browser tabs do I have, go to the third one | shortcut tab_3$
open youtube and find videos about beekeeping | open_url .*youtube.*beekeeping
quit the calculator | quit_app Calculator$
hit enter for me | shortcut enter$|keys enter
get out of full screen | window fullscreen$
show me my downloads | open_path .*Downloads
take a picture of the screen | system screenshot$
jump to the address bar and type github.com then press enter | address_bar; type_text github.com; (shortcut|keys) enter$
that is a nice cup of tea | nothing
are you coming to the party on Saturday | nothing
I think she went home already | nothing
Christmas | nothing
yeah I know what you mean | nothing
he said the window seat was taken | nothing
can you pass me the salt | nothing
we should paint the kitchen | nothing
make me a sandwich | nothing
this app idea of yours is interesting | nothing
""".strip().splitlines()
# These two were looked at while tuning as well.
MORE = """
let's have a look at Telegram | open_app Telegram$
I don't need this tab anymore | shortcut close_tab$
hop over to the next tab please | shortcut next_tab$
show me the very top of this article | scroll top$
what's playing right now is boring, next one | media next$
everything on the screen looks tiny | shortcut zoom_in|keys
could you look up how tall Mount Everest is | open_url .*everest
bring up the calendar | open_app Calendar$
send this window to the left half of the screen | window left$
make it a little quieter | system volume_down$
mark all of the text | select_all$
undo what I just did | shortcut undo$
open a tab and go to reddit | new_tab; open_url .*reddit
fill in the address bar with example.org | address_bar; type_text example.org$
write good morning in the notes app | open_app Notes; type_text good morning$
hide this window for now | window minimize$|shortcut hide_app
I want to watch something about volcanoes on youtube | open_url .*youtube.*volcano
lock my Mac I'm leaving | system lock$
move on to the previous page in the browser | shortcut back$
reload this website | shortcut refresh$
pause the music for a second | media playpause$
where can I buy running shoes nearby | open_url .*running
show me the lower part of the page | scroll (down|bottom)$
start the messages app | open_app Messages$
close down the Notes application | quit_app Notes$
do you want to eat something | nothing
my sister bought a new window for the kitchen | nothing
it was raining all day | nothing
no I told him to call me later | nothing
the page he wrote was really good | nothing
""".strip().splitlines()
# Written after the last change to the rules and the prompt. Replace them once they have been used to tune anything.
HELD_OUT = """
switch over to Safari real quick | open_app Safari$
these letters are way too small for me | shortcut zoom_in|keys
I closed the wrong tab, get it back | shortcut reopen_tab|keys cmd,shift,t
take me back to the top of the page | scroll top$
raise the volume a touch | system volume_up$
look up the opening hours of the British Museum | open_url .*british.*museum
jump to the second tab | shortcut tab_2$
type hello world into the search bar | address_bar; type_text hello world$
go to youtube and search for piano lessons | open_url .*youtube.*piano
snap this window to the left side | window left$
could you start Mail for me | open_app Mail$
kill the sound | system mute$
let me read the bottom of this page | scroll (bottom|down)$
open the documents folder | open_path .*Documents
exit the Music app | quit_app Music$
turn on dark mode please it's late | system dark$
skip this track | media next$
open a new window | shortcut new_window$
highlight all and copy it | select_all; shortcut copy$
get me a map of Prague | open_url .*prague
she closed the door behind her | nothing
let's order pizza tonight | nothing
the new phone has a bigger screen | nothing
what time are you leaving tomorrow | nothing
""".strip().splitlines()
APPS = ["Safari", "Google Chrome", "Telegram", "Calculator", "Notes", "Music", "Calendar", "Mail", "Messages", "Reminders", "Finder", "System Settings", "Terminal", "Visual Studio Code", "Maps", "Photos"]


class Mac(FakeHost):
    def call(self, name, /, timeout=0, **args):
        out = super().call(name, timeout, **args)
        if name == "list_apps":
            return [{"name": n, "id": n, "running": n in APPS[:5], "browser": {"Google Chrome": "default", "Safari": "yes"}.get(n, "")} for n in APPS]
        return {"name": "Google Chrome", "id": "Google Chrome", "title": "x"} if name == "frontmost" else out


def did(host):
    out = []
    for name, a in host.acted:
        v = a.get("name") or a.get("action") or a.get("id") or a.get("url") or a.get("path") or a.get("text") or a.get("direction") or a.get("show") or ",".join(a.get("keys", []))
        out.append(f"{name} {v}" + (f" {a['value']}" if "value" in a else ""))
    return "; ".join(out) or "nothing"


def main():
    engines = Engines(ROOT / "vendor/llama", ROOT / "models", Config())
    if len(sys.argv) > 1:
        engines.config["writer_model"] = sys.argv[1]
    elements = [{"id": i, "role": r, "label": n} for i, (r, n) in enumerate([("link", "Learn more"), ("button", "Sign in"), ("link", "Contact us"), ("text", "Welcome")])]
    try:
        for assist, cases in ((True, CASES + MORE), (False, HELD_OUT), (True, HELD_OUT)):
            right, wrong, slow = 0, [], []
            for line in cases:
                said, want = (x.strip() for x in line.split(" | "))
                host = Mac(elements)
                a = Agent(host, engines, Config())
                a.refresh()
                a.assist, a.settle, a.arrive = assist, lambda *x: None, lambda *x: None
                if assist and not slow:
                    a.prepare()
                t = time.monotonic()
                results = a.run(said)
                slow.append((time.monotonic() - t, any(r[1] and r[1].label == "Reworded" for r in results) or any(s[1] == "Thinking it over" for s in host.statuses)))
                got = did(host)
                ok = got == "nothing" if want == "nothing" else re.search(want, got, re.I)
                right += bool(ok)
                asked = " (asked first)" if any(c[0] == "confirm" for c in host.calls) else ""
                if not ok:
                    wrong.append(f"{said!r} -> {got}{asked}   {json.dumps([r[1].args for r in results if r[1] and r[1].label == 'Reworded'])}")
            helped = sorted(t for t, h in slow if h)
            print(f"{'with' if assist else 'without'} the writer model: {right} of {len(cases)}{' held-out' if cases is HELD_OUT else ''}" + (f"; it was asked {len(helped)} times, median {helped[len(helped) // 2]:.2f} s, longest {helped[-1]:.2f} s" if helped else ""))
            print(*("   " + w for w in wrong), sep="\n")
    finally:
        engines.stop()


main()
