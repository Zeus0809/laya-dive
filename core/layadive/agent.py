"""Decides what each spoken step means and has the host do it.

Code works out the facts (which apps, projects and controls exist, and what the words could refer
to). Laya picks between the possibilities. The writer model is only used for
splitting up long goals, and what it proposes goes through the same narrow set of actions.
"""

import json
import re
import sys
import threading
import time
from contextlib import closing
from dataclasses import dataclass, field
from itertools import chain
from pathlib import Path

from . import facts, hands, match, parse
from .engines import EngineError
from .host import HostError
from .intents import element_request, intent_request

RISKY = re.compile(
    r"\b(?:send|delete|remove|erase|buy|pay|purchase|order|checkout|submit|post|publish|transfer|merge|approve|unsubscribe|"
    r"sign out|log out|empty|discard|reset|uninstall|confirm|deactivate|tweet|donate|withdraw)\b",
    re.I,
)
BROWSER = re.compile(r"^(?:open|launch|start|go to|switch to|show)(?: up)?(?: me)? (?:the |my |a )?(?:web |internet |default )?browser$", re.I)
POWER = re.compile(r"^(?:(?:shut ?down|restart|reboot|power (?:off|down)|turn off)(?: (?:the|my|this))? (?:mac|macbook|computer|laptop|machine|system)|shut ?down|restart|reboot|power off)$", re.I)
PRONOUN = re.compile(r"^(?:it|this|that|this one|that one|this app|the app|)$", re.I)
SURE = 0.45
COMMAND = re.compile(rf"^{parse.VERB}\b", re.I)
# Words that make a sentence one for the Mac even when Laya sees no command in it.
FOR_THE_MAC = re.compile(rf"^{parse.VERB}\b|\b(?:tabs?|windows?|browser|page|screen|apps?|folders?|bar|mouse|cursor|volume|website|scroll\w*)\b", re.I)
# Steps a language model may add without asking first: easily undone, and nothing is clicked, sent or closed.
HARMLESS = re.compile(
    r"^(?:open (?!.*\bproject\b)|go to |go back|go forward|search |scroll |type |new tab|(?:next|previous) tab|tab \d|refresh|clear the address bar|select |copy$|zoom |"
    r"volume |mute|unmute|play |pause|(?:next|previous) song|maximize|minimize|put this window|mission control|switch app|show )", re.I
)


class Unclear(Exception):
    """The words did not lead to one action. The message is shown to the user."""


class Refused(Unclear):
    """Understood, or beyond rewording: a language model could not help."""


@dataclass
class Action:
    kind: str
    label: str  # shown while it runs, in the past tense once it is done
    args: dict = field(default_factory=dict)
    say: bool = False


class Agent:
    def __init__(self, host, engines, config, voice=None):
        self.host, self.engines, self.config, self.voice = host, engines, config, voice
        self.apps, self.projects, self.folders, self.tree = [], {}, {}, []
        self.cancelled = threading.Event()
        self.doubt = False  # the last action went through, but nothing on screen shows it
        self.remark = None
        self.again = None
        self.assist = True  # off only to measure what the writer model adds
        self.refreshed = 0.0
        self._ahead = None
        self.numbers = None  # ids by spoken number while numbers are on screen, or "grid"
        self.searched = False  # the last thing this utterance did was a web search

    # Facts

    def refresh(self):
        self.apps = self.host.call("list_apps", timeout=15)
        self.projects = facts.projects(self.config["project_roots"])
        self.folders = facts.folders()
        self.tree = facts.tree()
        self.refreshed = time.monotonic()

    def hint(self):
        """Names Whisper would otherwise misspell."""
        names = [a["name"] for a in self.apps if a.get("running")][:12] + list(self.projects)[:20]
        # Whisper leans towards words it has just "heard", so this names the verbs as well.
        return "Quit Notes. Close the window. Open " + ", ".join(names) + "." if names else ""

    # From speech to steps

    def listen(self, wav, hinted=True):
        """Returns what was said and whether the enrolled speaker said it.

        Without the hint while asleep: given one, Whisper sometimes "hears" it in plain noise.
        """
        verdict = {}
        check = None
        if self.voice and self.voice.checking:  # switched off only by the host, never by a file any program can edit

            def verify():
                try:
                    verdict["ok"] = self.voice.allows(wav)
                    print(f"voice match {self.voice.last:.2f}", file=sys.stderr)  # thrown away outside development builds
                except Exception:
                    verdict["ok"] = False  # a check that breaks must not let anyone in

            check = threading.Thread(target=verify)
            check.start()
        text = self.engines.transcribe(wav, self.hint() if hinted else "")
        if check:
            check.join()
        return text, not check or bool(verdict.get("ok"))

    def run(self, text, started=None, still=lambda: True, again=None):
        """Carries out everything in one utterance. Returns the results, for tests and logs.

        `again(hint)` listens to the same words once more, told what to expect.
        """
        self.again = again
        started = started or time.monotonic()
        self.cancelled.clear()
        if not still():  # asked only now, or a stop that came just before the line above would be lost
            return []
        steps = parse.sites(parse.steps(text), facts.SEARCHES)
        if not steps:
            self.host.status("idle")
            return []
        results, self.searched, before = [], False, None
        for i, step in enumerate(steps):
            if self.cancelled.is_set():
                self.host.status("done", "Stopped")
                break
            t, action = time.monotonic(), None
            try:
                self.host.status("thinking", step, step=i + 1, of=len(steps))
                if before and self._on_page(step):
                    self.arrive(before)
                    if self.cancelled.is_set():
                        self.host.status("done", "Stopped")
                        break
                    action = self.patiently(step)
                else:
                    action = self.resolve(step, first=i == 0)
                if action is None:
                    if self.assist and FOR_THE_MAC.search(step) and self._reworded(steps[i:], results, unsure=not COMMAND.match(step)):
                        break
                    self.host.status("idle", f"Heard: {step}")
                    results.append((step, None, None))
                    continue
                decided = time.monotonic()
                before = self.host.call("frontmost") if action.kind == "open_url" and i + 1 < len(steps) else None
                done = self.perform(action, step) or action.label
                now = time.monotonic()
                self.host.status("done", done, say=action.say, ok=not self.doubt, ms=round((now - (started if i == 0 else t)) * 1000), decide_ms=round((decided - t) * 1000), step=i + 1, of=len(steps))
                results.append((step, action, done))
            except (Unclear, HostError, EngineError) as e:
                if self.assist and action is None and isinstance(e, Unclear) and not isinstance(e, Refused) and self._reworded(steps[i:], results):
                    break
                self.host.status("error", str(e))
                results.append((step, None, str(e)))
                break  # later steps usually depend on this one
        if time.monotonic() - self.refreshed > 60:
            threading.Thread(target=self._quiet_refresh, daemon=True).start()
        return results

    def prepare(self):
        """Loads the writer and has it read its instructions, so the first unclear command isn't the slow one."""
        try:
            self.engines.write(self._instructions(), "The user said: hello", 20, self.STEPS)
        except (EngineError, OSError):
            pass  # commands the quick path knows still work

    def _reworded(self, steps, results, unsure=False):
        """What the quick path didn't understand is put to the writer model, which answers in commands the quick path knows."""
        t, goal = time.monotonic(), ". ".join(steps)
        self.host.status("working", "Thinking it over")
        front = self.host.call("frontmost")["name"]
        did = []
        try:
            with closing(self._written(f"App in front: {front}\nThe user said: {goal}")) as found:
                first = next(found, None)
                if first is None or first.lower() == steps[0].lower() or self.cancelled.is_set():
                    return False
                done = self._carry_out(chain([first], found), unsure, self.REWORD_KINDS, did)
        except EngineError:
            if not did:
                return False
            self.host.status("error", "I only got part of that done: " + ", ".join(did)[:120])
            results.append((goal, None, "partly"))
            return True
        except (Unclear, HostError) as e:
            self.host.status("error", str(e))
            results.append((goal, None, str(e)))
            return True
        self.host.status("done", done or ", ".join(did)[:120], ok=not self.doubt, ms=round((time.monotonic() - t) * 1000), step=1, of=1)
        results.append((goal, Action("task", "Reworded", {"steps": did}), done))
        return True

    def _quiet_refresh(self):
        try:
            self.refresh()
            self.engines.rest()
        except (HostError, OSError):
            pass

    # Deciding

    def intent(self, step):
        return self.engines.decide(intent_request(step))["intent"]

    def resolve(self, step, first=True):
        if POWER.match(step):
            raise Refused("I don't shut down or restart the Mac. Use the Apple menu")
        if self.numbers:
            n = hands.spoken_number(step)
            if n is not None:
                return self._numbered(n, step)
        known = parse.exact(step)
        if known:
            return self._simple(*known)
        once, n = hands.times(step)
        known = parse.exact(once) if n > 1 else None
        if known and known[0] in ("shortcut", "scroll"):  # "undo three times", "page down twice"
            return self._simple(*known, **({"times": n} if known[0] == "shortcut" else {"amount": min(n, 10)}))
        said = hands.read(step)
        if said:
            action = self._by_hand(step, *said)
            if action:
                return action
        elif hands.THE_MOUSE.match(step) or hands.GO_FAR.match(step):
            raise Refused("I didn't get how far to move the mouse. Say it like “go right 2 inches”")  # never the window instead
        if BROWSER.match(step):
            return self._open(step, "open_app")
        folder = self._folder_said(step)
        if folder:
            return folder
        named = self._plainly_named(step)
        if named:
            return named
        if re.match(r"type\b" if first else r"(?:type|write)\b", step, re.I):
            return self._type_text(step)
        if self.searched and parse.FOUND.match(step):
            step = f"click the first {'video' if self.searched == 'youtube' else 'result'}"
        inside = parse.IN_SITE.match(step)
        if inside and inside.group(1) in facts.SEARCHES:
            return Action("open_url", f"Searched {self.SPELLED.get(inside.group(1), inside.group(1).title())} for {inside.group(2)}", {"url": facts.search_url(inside.group(2), inside.group(1))})
        if parse.CLICK_ONLY.match(step) or self._ordinal(step):
            self._ahead = None
            return self._click(step)
        # Reading the screen takes as long as deciding, so when a click is likely both start at once.
        self._ahead = self._prefetch() if parse.CLICK.match(step) else None
        ranked = list(self.intent(step).items())
        problem = None
        if self.assist and first and ranked[0][0] in self.LOOSE and len(step.split()) > self.LONG:
            raise Unclear(f"I'm not sure what you meant by “{step}”")
        for name, p in ranked[:3]:
            if p < 0.05 or (problem is None and p < SURE and name != "none"):
                break
            if name == "none":
                if problem is None:
                    return None
                break
            try:
                return getattr(self, "_" + name)(step)
            except Unclear as e:
                problem = problem or e
        # A goal in the user's own words fits no single command well. The plan is shown and asked about first.
        chance = dict(ranked)
        if problem is None and chance.get("task", 0) >= 0.15 and chance["task"] > chance.get("none", 0):
            return self._task(step)
        raise problem or Unclear(f"I'm not sure what you meant by “{step}”")

    # Laya picks these by a word or two, which in a long sentence is often the wrong word.
    LOOSE = {"shortcut", "scroll"}
    LONG = 4

    def _simple(self, kind, value, /, **extra):
        words = {
            "maximize": "Maximized", "minimize": "Minimized", "center": "Centered", "fullscreen": "Toggled full screen", "close": "Closed the window",
            "next": "Next window" if kind == "window" else "Next track", "previous": "Previous track", "playpause": "Play or pause", "volume": f"Volume {extra.get('value')}%",
            "dark": "Dark mode", "light": "Light mode", "lock": "Locked", "sleep": "Display off", "screenshot": "Screenshot saved to the Desktop",
        }  # fmt: skip
        if kind == "window" and value in ("left", "right", "top", "bottom"):
            label = f"Window {value}"
        elif kind == "scroll":
            label = f"Scrolled {'to the ' if value in ('top', 'bottom') else ''}{value}"
        else:
            label = words.get(value, value.replace("_", " ").capitalize())
        key = {"scroll": "direction", "shortcut": "name"}.get(kind, "action")
        return Action(kind, label, {key: value, **extra})

    def _pick(self, heard, names, floor=0.78):
        found = match.rank(heard, names, 1, floor)
        return found[0] if found else (None, 0.0)

    def _named(self, step, prefer):
        """Finds what "open X" refers to. Laya's choice of kind breaks ties; the names decide."""
        heard = parse.target_open(step)
        if not heard:
            raise Unclear("Open what?")
        url = facts.url_for(heard)
        if url:
            return "open_website", url.removeprefix("https://"), url
        best = None
        sure = 0.0
        for kind, names in (("open_app", [a["name"] for a in self.apps]), ("open_folder", list(self.folders)), ("open_website", list(facts.SITES)), ("open_project", list(self.projects))):
            name, s = self._pick(heard, names)
            if name and (best is None or s + (0.1 if kind == prefer else 0) > best[0]):
                best = (s + (0.1 if kind == prefer else 0), kind, name)
                sure = s
        # Folders further down only count when nothing better known has the name: "open Chrome" is the app, whatever folders there are.
        if sure < 0.85:
            found = self._folder(heard, max(sure, 0.86))
            if found:
                return "open_path", *found
        if not best:
            raise Unclear(f"I can't find “{heard}”")
        return best[1], best[2], None

    def _plainly_named(self, step):
        """ "Open Safari", "switch over to Notes": with the exact name of an app there is nothing to decide."""
        m = re.match(r"^(?:open(?: up)?|launch|start(?: up)?|switch(?: over| back)? to|go(?: back)? to|bring up|pull up|bring)\s+(?:the )?(.+?)(?: app)?(?: to the front| up)?$", step, re.I)
        app = m and next((a for a in self.apps if a["name"].lower() == m.group(1).lower()), None)
        if not app or m.group(1).lower() in self.folders or m.group(1).lower() in facts.SITES or m.group(1).lower() in (p.lower() for p in self.projects):
            return None
        return Action("open_app", f"Opened {app['name']}", {"id": app["id"]})

    def _open(self, step, prefer):
        if BROWSER.match(step):
            app = next((a for a in self.apps if a.get("browser") == "default"), None)
            if app:
                return Action("open_app", f"Opened {app['name']}", {"id": app["id"]})
        kind, name, url = self._named(step, prefer)
        if kind == "open_path":
            return Action("open_path", f"Opened {name}", {"path": url})
        if kind == "open_app":
            app = next(a for a in self.apps if a["name"] == name)
            return Action("open_app", f"Opened {name}", {"id": app["id"]})
        if kind == "open_folder":
            return Action("open_path", f"Opened {name}", {"path": self.folders[name]})
        if kind == "open_website":
            return Action("open_url", f"Opened {name}", {"url": url or "https://" + facts.SITES[name]})
        return Action("open_project", f"Opened {name}", {"path": self.projects[name], "app": self.config["editor"]})

    A_FOLDER = re.compile(r"\b(?:folder|directory)\b", re.I)
    # "Open this folder", "the second folder", "the file in the letters folder", "the folder options": not a folder's name.
    NO_NAME = re.compile(r"^(?:(?:the |an? )?(?:this|that|it|folder|directory|new|other|same|selected|highlighted|current|parent|enclosing|containing|first|second|third|fourth|fifth|last|next|previous)(?: one)?|the|an?|.*\b(?:files?|documents?|pictures?|photos?|items?) (?:in|inside|from|of) .*)?$", re.I)
    ENDS = re.compile(r"\b(?:folder|directory)(?:,? (?:called|named|in|inside|inside of|from|under|within) .+)?[ .!?]*$|\b(?:folder|directory) (?!options|settings|menu|view|icon|window|actions?)[^ ].*$", re.I)
    INSIDE = re.compile(r"^(.+?)(?: (?:folder|directory))?,? (?:in|inside|inside of|from|under|within) (?:the |my )?(.+?)(?: (?:folder|directory))?$", re.I)

    def _folder(self, heard, floor):
        """The folder that was named, as (what to call it, path), or None.

        Said joined or apart, with or without its underscores, it is the same name. Among equals the one in the Finder
        window in front wins, then the one nearest the top.
        """
        known = [*((n, p) for n, p in self.folders.items()), *self.tree]
        front = self.host.call("frontmost")
        here = front["title"] if front["id"] == "com.apple.finder" else None

        def best(words, among):
            found = [(round(s + (0.02 if here and Path(p).parent.name == here else 0), 2), -i, n, p) for i, (n, p) in enumerate(among) if (s := match.folder_score(words, n)) >= floor]
            return max(found, default=None)

        whole, inside = best(heard, known), self.INSIDE.match(heard)
        if inside and (not whole or whole[0] < 0.95):
            above = {p for n, p in known if match.folder_score(inside.group(2), n) >= max(floor, 0.86)}
            whole = best(inside.group(1), [(n, p) for n, p in known if any(str(q) in above for q in Path(p).parents)]) or whole
        if not whole:
            return None
        path = Path(whole[3])
        shown = whole[2] if whole[2] in self.folders else path.name
        return shown if path.parent == facts.HOME or whole[2] in self.folders else f"{shown}, in {path.parent.name}", str(path)

    def _folder_said(self, step):
        """ "Open the Norway stuff folder": said to be a folder, so nothing else has to be considered."""
        if not self.A_FOLDER.search(step) or not parse.OPEN.match(step):
            return None
        heard = parse.target_folder(step)
        if self.NO_NAME.match(heard) or not self.ENDS.search(step):
            return None
        found = self._folder(heard, 0.8)
        if not found and time.monotonic() - self.refreshed > 2:  # it may be new
            self.tree, self.folders = facts.tree(), facts.folders()
            found = self._folder(heard, 0.8)
        if not found:
            found = self._sounds_like(heard)
        if not found:
            raise Refused(f"I can't find a folder called “{heard}”")
        return Action("open_path", f"Opened {found[0]}", {"path": found[1]})

    def _sounds_like(self, heard):
        """Whisper writes a German or made-up name as the nearest English, so the folder that sounds most like it is meant.

        Between several it listens again, told their names: it often gets it then, but leans towards any name it is given.
        """
        near = match.nearest(heard, [*self.folders, *(n for n, _ in self.tree)])
        if not near or near[0][0] < 0.55:
            return None
        if self.again and len(near) > 1:
            text = self.again(" ".join(f"Open the {' '.join(match.words(n))} folder." for _, n in reversed(near)))
            for said in parse.steps(text):
                if self.A_FOLDER.search(said) and parse.OPEN.match(said):
                    name, s = self._pick(parse.target_folder(said), [n for _, n in near], 0.9)
                    if name:
                        return self._folder(name, 0.95)
        clear = near[0][0] >= 0.72 and (len(near) == 1 or near[0][0] - near[1][0] >= 0.04)
        return self._folder(near[0][1], 0.95) if clear else None

    def _open_app(self, step):
        return self._open(step, "open_app")

    def _open_folder(self, step):
        return self._open(step, "open_folder")

    def _open_website(self, step):
        return self._open(step, "open_website")

    def _open_project(self, step):
        return self._open(step, "open_project")

    def _quit_app(self, step):
        heard = parse.target_close(step)
        if PRONOUN.match(heard):
            front = self.host.call("frontmost")
            return Action("quit_app", f"Quit {front['name']}", {"id": front["id"]})
        running = [a for a in self.apps if a.get("running")] or self.apps
        name, _ = self._pick(heard, [a["name"] for a in running])
        if not name:
            name, _ = self._pick(heard, [a["name"] for a in self.apps])
            if not name:
                raise Unclear(f"I can't find an app called “{heard}”")
        return Action("quit_app", f"Quit {name}", {"id": next(a["id"] for a in self.apps if a["name"] == name)})

    def _web_search(self, step):
        query = parse.target_search(step)
        if not parse.ASKING.search(step):
            raise Unclear(f"I'm not sure what you meant by “{step}”")
        if not query:
            raise Unclear("Search for what?")
        return Action("open_url", f"Searched for {query}", {"url": facts.search_url(query)})

    def _table(self, kind, table, step):
        value = parse.lookup(table, step)
        if not value:
            raise Unclear(f"I'm not sure what you meant by “{step}”")
        return self._simple(kind, value)

    def _window(self, step):
        if not re.search(r"\b(?:windows?|half|side|screen|snap|dock|tile|put|move|corner|it|this|maxi\w+|mini\w+|fill|bigger|smaller|cent(?:er|re)\w*|wider|narrower|taller|shorter|hide|display|monitor|size|shrink|enlarge|expand)\b", step, re.I):
            raise Unclear(f"I'm not sure what you meant by “{step}”")
        return self._table("window", parse.WINDOW, step)

    def _system(self, step):
        level = parse.percent(step)
        if level is not None and not re.search(r"bright|screen", step, re.I):
            return self._simple("system", "volume", value=level)
        return self._table("system", parse.SYSTEM, step)

    def _media(self, step):
        named = re.match(r"^(?:play|watch|put on|listen to) (.+)$", step, re.I)
        if named and not parse.NOTHING_NAMED.match(named.group(1)):
            return self._task(step)  # a particular thing to play, not the play key
        return self._table("media", parse.MEDIA, step)

    def _scroll(self, step):
        return self._table("scroll", parse.SCROLL, step)

    def _shortcut(self, step):
        return self._table("shortcut", parse.SHORTCUT, step)

    def _type_text(self, step):
        if not parse.TYPE.match(step):
            return self._task(step)  # "start a new note that says buy milk" is not itself the text
        text = parse.target_type(step)
        if not text:
            raise Refused("Type what?")
        return Action("type_text", "Typed it", {"text": text})

    def _numbered(self, n, step):
        if self.numbers == "grid":
            return Action("overlay", "Say another number, or “click”", {"show": "grid", "cell": n})
        if not 1 <= n <= len(self.numbers):
            raise Refused(f"There's no number {n}")
        return Action("press", f"Clicked {n}", {"id": self.numbers[n - 1]})

    def _by_hand(self, step, call, args, label):
        """Finds the controls that a spoken key press or pointer movement names."""
        if call == "menu":
            items = self._elements()
            menu = next((e for e in items if e["role"] == "menu" and match.score(args["name"], e["label"]) > 0.85), None)
            if not menu:
                return None  # not a menu here: "open the lunch menu" is a search or a link
            if "item" not in args:
                return Action("press", f"Opened {menu['label']}", {"id": menu["id"]})
            found = self._find(step, args["item"], self.host.call("menu", name=menu["label"]))
            return Action("press", f"Chose {found['label'][:60]}", {"id": found["id"]})
        args = dict(args)
        spots = {"pointer": ["target"], "drag": ["source", "target"]}.get(call, [])
        named = [k for k in spots if k in args]
        if named:
            n = {k: hands.spoken_number(args[k]) if isinstance(self.numbers, list) else None for k in named}
            items = [e for e in self._elements() if e.get("label")] if any(v is None for v in n.values()) else []
            for k in named:
                words = args.pop(k)
                if n[k] is not None:
                    if not 1 <= n[k] <= len(self.numbers):
                        raise Refused(f"There's no number {n[k]}")
                    args["id" if call == "pointer" else k] = self.numbers[n[k] - 1]
                elif not (call == "drag" and k == "source" and hands.HERE.match(words)):
                    args["id" if call == "pointer" else k] = self._find(step, parse.target_click("click " + words), items)["id"]
        return Action(call, label, args)

    def _find(self, step, heard, items):
        if not items:
            raise Refused("I can't read any controls in this window")
        item = self.choose(step, heard, items)
        if not item:
            raise Refused(f"I can't see “{heard}” on screen")
        return item

    def _click(self, step):
        item = self._find(step, parse.target_click(step), [e for e in self._elements() if e.get("label")])
        return Action("press", f"Clicked {item['label'][:60]}", {"id": item["id"]})

    def _prefetch(self):
        box = {"at": time.monotonic()}

        def read():
            try:
                box["items"] = self.host.call("elements", timeout=6)
            except HostError as e:
                box["error"] = e

        box["thread"] = threading.Thread(target=read, daemon=True)
        box["thread"].start()
        return box

    def _elements(self):
        box, self._ahead = self._ahead, None
        if box is None:
            return self.host.call("elements", timeout=6)
        box["thread"].join()
        if "error" in box:
            raise box["error"]
        return box["items"]

    ORDINAL = {"first": 0, "second": 1, "third": 2, "fourth": 3, "fifth": 4, "last": -1, "top": 0}
    SKIP = re.compile(r"^(?:skip (?:to|navigation)\b|accessibility (?:help|links))", re.I)
    RESULT = re.compile(r"https?://| › ")  # a search result's link carries its address
    LENGTH = re.compile(r"\b\d+ (?:second|minute|hour)s?\b", re.I)  # a video's link says how long it is
    AD = re.compile(r"^(?:sponsored|ads?)\b.{0,20}$", re.I)

    @staticmethod
    def _ordinal(step):
        return parse.CLICK.match(step) and (m := parse.ORDINAL.match(parse.target_click(step))) and m.group(3)

    SPELLED = {"youtube": "YouTube", "github": "GitHub", "ebay": "eBay"}

    def _on_page(self, step):
        """Does this step need the page the last one opened?"""
        return bool(parse.CLICK_ONLY.match(step) or self._ordinal(step) or (self.searched and parse.FOUND.match(step)))

    def _nth(self, m, items):
        """The first result, the second video. None rather than a guess when the page shows no such thing."""
        words, kind = (m.group(2) or "").lower(), (m.group(3) or "one").lower()
        pool = [e for e in items if not self.SKIP.match(e["label"])]
        results = [e for e in pool if e["role"] == "link" and self.RESULT.search(e["label"])]
        if self.searched == "google" or (results and kind in ("result", "link", "one")):
            if any(e["role"] == "text" and self.AD.match(e["label"]) for e in items):
                raise Refused("Some of these are ads. Say the name of the one you want, or “show numbers”")
            pool = results
        elif kind == "video":
            pool = [e for e in pool if e["role"] == "link" and self.LENGTH.search(e["label"])]
        elif kind in ("article", "story", "post"):
            pool = [e for e in pool if e["role"] == "link" and len(e["label"].split()) >= 4]
        elif kind not in ("one", "item", "option"):
            pool = [e for e in pool if e["role"] == ("link" if kind == "result" else kind)]
        for w in words.split():
            if w not in ("search", "google", "web"):
                pool = [e for e in pool if w in e["label"].lower()]
        i = self.ORDINAL[m.group(1).lower()]
        return pool[i] if len(pool) > max(i, 0) else None

    def choose(self, step, heard, items):
        m = parse.ORDINAL.match(heard)
        if m and not any(match.score(heard, e["label"]) > 0.9 for e in items):
            return self._nth(m, items)
        by_label = {}
        for e in items:
            by_label.setdefault(e["label"][:80], e)
        near = match.rank(heard, list(by_label), 10, 0.3)
        if not near:
            return None
        if near[0][1] >= 0.98 and (len(near) == 1 or near[1][1] < 0.9):
            return by_label[near[0][0]]
        options = {str(i + 1): label for i, (label, _) in enumerate(near)}
        if len(options) == 1:
            return by_label[near[0][0]] if near[0][1] >= 0.6 else None
        answer = self.engines.decide(element_request(step, options))["item"]
        key, p = next(iter(answer.items()))
        said = dict(near)[options[key]]
        return by_label[options[key]] if p >= SURE and said >= 0.45 else None

    def _git(self, step):
        """Laya was trained to tell these apart, so they are recognised and declined, not mistaken for something else."""
        raise Refused("I only control your Mac. I don't run Git or review pull requests")

    _review_pr = _git

    def _task(self, step):
        return Action("task", "Plan", {"goal": step})

    # Doing

    def perform(self, action, step):
        kind, a, self.doubt = action.kind, action.args, False
        if kind == "task":
            return self.plan(a["goal"])
        if kind == "open_project":
            self.host.call("open_path", timeout=15, **a)
            return None
        if kind == "shortcut" and "address_bar" in a["name"]:
            browsers = {x["id"]: x["browser"] for x in self.apps if x.get("browser")}
            if browsers and self.host.call("frontmost")["id"] not in browsers:
                self.host.call("open_app", timeout=15, id=next((i for i, b in browsers.items() if b == "default"), next(iter(browsers))))
        # Anything the host may have to ask about first gets as long as the question stays open.
        slow = {"drag": 75}.get(kind, 40) if kind in ("press", "pointer", "drag", "keys", "shortcut", "type_text") else 15
        check = self._check(kind, a)
        out = self.host.call(kind, timeout=slow, **a)
        problem = check and check(out)
        if kind == "overlay":
            self.numbers = [e["id"] for e in out] if a["show"] == "numbers" else "grid" if a["show"] == "grid" else None
            if self.numbers == []:
                raise Refused("I can't find anything to number here")
        elif kind in ("press", "pointer", "drag", "open_app", "open_url", "open_path", "quit_app") and a.get("action") != "hover":
            self.numbers = None
        if kind not in ("scroll", "window"):
            url = a["url"] if kind == "open_url" else ""
            self.searched = next((s for s in ("google", "youtube") if url.startswith(facts.search_url("", s))), False)
        if kind in ("open_app", "quit_app"):
            for app in self.apps:
                if app["id"] == a["id"]:
                    app["running"] = kind == "open_app"
        return problem

    # Checking. A call that went through only shows that the keys or clicks were sent, not that anything came of them.

    # Shortcuts that always change something one can see. The rest (copy, save) leave no trace to check.
    VISIBLE = {"new_tab", "close_tab", "reopen_tab", "next_tab", "previous_tab", "new_window", "back", "paste", "delete", "delete_word", "delete_line", "zoom_in", "zoom_out", "new_folder", "folder_up"}
    EDITABLE = {"AXTextField", "AXTextArea", "AXComboBox", "AXSearchField"}

    def _look(self, **how):
        try:
            seen = self.host.call("look", timeout=4, **how)
        except HostError:
            return None
        return seen if isinstance(seen, dict) else None

    def _changed(self, before, parts, longest, **how):
        """Looks again until one of `parts` differs from before. False when the time runs out."""
        end = time.monotonic() + longest
        while True:
            now = self._look(**how)
            if now is None or any(now.get(p) != before.get(p) for p in parts):
                return True  # changed, or impossible to tell
            if time.monotonic() >= end:
                return False
            if self.cancelled.wait(0.04):
                return True  # stopped, so there is nothing to report

    def _check(self, kind, a):
        """Looks at the screen before an action. Returns a function that looks again afterwards: it raises when the action
        clearly failed, and returns a remark, with `doubt` set, when there is simply no sign of it."""
        everything = ("app", "windows", "title", "frame", "focus", "value", "moved")
        name = a.get("name") or a.get("action")

        def doubt(text):
            self.doubt = True
            return text

        if kind == "scroll":

            def scrolled(before):
                if isinstance(before, dict) and before.get("marked") and not self._changed({"moved": False}, ("moved",), 0.7):
                    return doubt("Nothing moved. It's already at the end, or this part doesn't scroll")

            return scrolled
        if kind == "move" and "x" in a:

            def moved(went):
                if not isinstance(went, dict) or not a.get("unit") or a.get("edge"):
                    return None
                near = 0.05 if a["unit"] == "in" else 6
                if any(abs(went[k] - a[k]) > near for k in "xy"):
                    return doubt("The edge of the screen was in the way")

            return moved
        if kind == "type_text":
            before = self._look()
            if not before or not before.get("app"):
                return None

            def typed(_):
                if before.get("role") in self.EDITABLE and "value" in before:
                    if not self._changed(before, ("value", "app", "focus"), 0.8):
                        return doubt("I typed it, but I can't see the text")  # some editors don't show theirs to other apps
                elif before.get("role") in ("AXWebArea", "AXWindow", "AXButton", "AXLink"):
                    return doubt("I typed it, but no text field is selected. Click into one first")

            return typed
        if (kind == "shortcut" and name in self.VISIBLE) or (kind == "window" and name in ("close", "next")):
            tabs = {"tabs": True} if "tab" in name else {}
            before = self._look(mark=True, **tabs)
            if not before or not before.get("app"):
                return None
            if tabs and not before.get("tabs"):
                return None  # the tab bar can't be read, and one empty tab looks like another
            zoom = kind == "shortcut" and name.startswith("zoom")
            return lambda _: None if self._changed(before, (*everything, "tabs"), 0.7 if zoom else 1.0, **tabs) else doubt("I did that, but nothing changed on screen")
        if kind == "press" or (kind == "pointer" and name in ("click", "double") and "id" in a):
            before = self._look(deep=True, fresh=False, mark=True)
            if not before or not before.get("app"):
                return None

            def pressed(_):
                # The quick look first; reading every control takes longer.
                if self._changed(before, everything, 0.35) or self._changed(before, ("deep", *everything), 1.0, deep=True):
                    return None
                return doubt("I clicked it, but nothing changed on screen")

            return pressed
        if kind == "open_app":

            def opened(_):
                now = self._look()
                if now and now.get("app") != a["id"]:
                    raise Refused("It's opening, but it hasn't come to the front yet")

            return opened
        if kind == "quit_app":

            def gone(_):
                if self._look(id=a["id"]) and not self._changed({"running": True}, ("running",), 2.0, id=a["id"]):
                    return doubt("I asked it to quit, but it's still open. It may be asking about unsaved work")

            return gone
        return None

    REWORD = (
        "You turn what someone said to their Mac into commands. Speech recognition may have misheard a word. Answer with the fewest steps that do it, each in exactly one of these forms:\n"
        "open <app> | open the <name> folder | open the <name> project (only if they say project) | open browser | quit <app> | go to <website> | search for <words> | search youtube for <words> (only if they want a video) | "
        "new tab | close tab | reopen tab | next tab | previous tab | tab 3 | go to the address bar | clear the address bar | go back | go forward | refresh | "
        "click <name of a button or link> | type <words> | press enter | press escape | press delete | press command F | scroll down | scroll up | scroll to the top | scroll to the bottom | "
        "select all | copy | paste | undo | save | volume 30 percent | volume up | volume down | mute | play music | next song | "
        "maximize | minimize | close the window | put this window on the left | full screen | switch app | show all windows | show the desktop | dark mode | lock the screen | take a screenshot | zoom in | show numbers\n"
        "Do only what was asked, and add nothing: no pressing enter unless they said so. A named app is opened with open <app>. If it is just talk, a question to a person, or something these commands can't do, answer with no steps.\n"
        "Examples:\n"
        "make the text on this page larger -> zoom in\n"
        "I'd like to read the news on BBC -> go to bbc.com\n"
        "get rid of what's in the address field and put cats there -> clear the address bar; type cats\n"
        "I can't hear anything -> volume up\n"
        "that's a bit loud -> volume down\n"
        "return to where this article begins -> scroll to the top\n"
        "I closed a tab by accident -> reopen tab\n"
        "find a video about sourdough on youtube and play it -> search youtube for sourdough; click the first video\n"
        "make a note saying buy milk -> open Notes; press command N; type buy milk\n"
        "feed the cat -> no steps\n"
        "the tab before this one -> previous tab\n"
        "bring me back to where I was -> go back\n"
        "I think she is coming on Friday -> no steps\n"
        "Installed apps: {apps}"
    )
    PLAN_KINDS = {"keys", "open_app", "open_path", "open_url", "open_project", "press", "type_text", "scroll", "shortcut", "window"}

    REWORD_KINDS = PLAN_KINDS | {"quit_app", "system", "media", "keys", "overlay"}

    def plan(self, goal):
        self.host.status("working", "Planning")
        did = []
        with closing(self._written(f"The user said: {goal}")) as found:
            first = next(found, None)
            if first is None:
                raise Unclear("I couldn't break that down into steps I can do")
            if self.cancelled.is_set():
                return "Stopped"
            return self._carry_out(chain([first], found), not COMMAND.match(goal), self.PLAN_KINDS, did) or "Finished: " + goal[:80]

    def _instructions(self):
        return self.REWORD.format(apps=", ".join(a["name"] for a in self.apps))

    STEPS = {"type": "object", "properties": {"steps": {"type": "array", "maxItems": 8, "items": {"type": "string"}}}, "required": ["steps"], "additionalProperties": False}

    def _written(self, said):
        """Yields each step the writer proposes as soon as it has finished writing it."""
        # Only what the user said goes in: nothing on screen can add a step.
        text, taken, held = "", 0, []
        with closing(self.engines.write_stream(self._instructions(), said, 300, self.STEPS)) as pieces:
            for piece in pieces:
                text += piece
                start = re.search(r'"steps"\s*:\s*\[', text)
                if not start or '"' not in piece:
                    continue
                whole = re.findall(r'"(?:[^"\\]|\\.)*"', text[start.end() :])
                for raw in whole[taken:8]:
                    try:
                        step = parse.clean(json.loads(raw))[:150]
                    except ValueError:
                        continue
                    if not re.search(r"\w", step):
                        continue
                    if not re.search(r"you ?tube|video|watch|clip", said, re.I):
                        step = re.sub(r"^search youtube for", "search for", step, flags=re.I)  # the model likes it too much
                    held = parse.sites([*held, step], facts.SEARCHES)
                    # "go to amazon" may turn into a search there, so it waits for the step after it.
                    keep = 1 if parse.opens_site(held[-1], facts.SEARCHES) else 0
                    yield from held[: len(held) - keep]
                    held = held[len(held) - keep :]
                taken = max(taken, len(whole))
        yield from held

    def _carry_out(self, steps, ask, kinds, did):
        """Does the steps a model proposes, each as soon as it is there. Returns None when all are done, else what to say.

        Harmless ones start at once. From the first that isn't, or the fourth, the rest is shown and asked about.
        `did` collects the steps that were done.
        """
        steps, self.doubt, self.remark = iter(steps), False, None
        for s in steps:
            if self.cancelled.is_set():
                return "Stopped"
            if ask or len(did) >= 3 or not HARMLESS.match(s):
                rest = [s, *steps]
                if self.cancelled.is_set():
                    return "Stopped"
                if not self.host.call("confirm", timeout=60, text="Do this?\n" + "\n".join(f"{i + 1}. {x}" for i, x in enumerate(rest))):
                    return "Okay, I won't" if not did else "Okay, I stopped there"
                return self._carry_on(rest, kinds, did)
            self._one(s, kinds, did)
        return self._finished()

    def _carry_on(self, steps, kinds, did):
        for s in steps:
            if self.cancelled.is_set():
                return "Stopped"
            self._one(s, kinds, did)
        return self._finished()

    def _finished(self):
        self.doubt = bool(self.remark)
        return "Stopped" if self.cancelled.is_set() else self.remark

    def _one(self, step, kinds, did):
        self.host.status("working", step, step=len(did) + 1)
        action = self.resolve_planned(step, kinds)
        if self.cancelled.is_set():
            return
        before = self.host.call("frontmost") if action.kind == "open_url" else None
        remark = self.perform(action, step)
        did.append(step)
        if self.doubt:
            self.remark = f"“{step}”: {remark}"
        if before:
            self.arrive(before)
        elif action.kind in ("press", "open_app"):
            self.settle()

    def patiently(self, step):
        """Pages take a moment to show the control a step names."""
        for i in range(4):
            try:
                return self.resolve(step)
            except Unclear:
                if i == 3 or self.cancelled.wait(0.7):
                    raise

    def resolve_planned(self, step, kinds):
        action = self.patiently(step)
        if action is None or action.kind not in kinds:
            raise Unclear(f"I can't do the step “{step}”")
        return action

    def arrive(self, before, longest=4.0):
        """Waits until a page that was just opened has replaced what was in front, then until it is still."""
        now = self.host.call("frontmost")
        if now["id"] != before["id"]:
            # The browser came forward, perhaps still showing its old tab. That page must not be mistaken for the new one.
            before, longest = now, 1.5
        end = time.monotonic() + longest
        while time.monotonic() < end and self.host.call("frontmost") == before:
            if self.cancelled.wait(0.1):
                return
        self.settle()

    def settle(self, longest=2.5):
        """Waits until the front window stops changing."""
        end, last = time.monotonic() + longest, None
        while time.monotonic() < end:
            if self.cancelled.wait(0.25):
                return
            now = [(e["label"], e["role"]) for e in self.host.call("elements", timeout=6)]
            if now and now == last:
                return
            last = now
