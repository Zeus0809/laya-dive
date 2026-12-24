"""Decides what each spoken step means and has the host do it.

Code works out the facts (which apps, projects and controls exist, and what the words could refer
to). Laya picks between the possibilities. The writer model is only used for
splitting up long goals, and what it proposes goes through the same narrow set of actions.
"""

import re
import sys
import threading
import time
from dataclasses import dataclass, field

from . import facts, hands, match, parse
from .engines import EngineError
from .host import HostError
from .intents import element_request, intent_request

RISKY = re.compile(
    r"\b(?:send|delete|remove|erase|buy|pay|purchase|order|checkout|submit|post|publish|transfer|merge|approve|unsubscribe|"
    r"sign out|log out|empty|discard|reset|uninstall|confirm|deactivate|tweet|donate|withdraw)\b",
    re.I,
)
POWER = re.compile(r"^(?:(?:shut ?down|restart|reboot|power (?:off|down)|turn off)(?: (?:the|my|this))? (?:mac|macbook|computer|laptop|machine|system)|shut ?down|restart|reboot|power off)$", re.I)
PRONOUN = re.compile(r"^(?:it|this|that|this one|that one|this app|the app|)$", re.I)
SURE = 0.45


class Unclear(Exception):
    """The words did not lead to one action. The message is shown to the user."""


@dataclass
class Action:
    kind: str
    label: str  # shown while it runs, in the past tense once it is done
    args: dict = field(default_factory=dict)
    say: bool = False


class Agent:
    def __init__(self, host, engines, config, voice=None):
        self.host, self.engines, self.config, self.voice = host, engines, config, voice
        self.apps, self.projects, self.folders = [], {}, {}
        self.cancelled = threading.Event()
        self.refreshed = 0.0
        self._ahead = None
        self.numbers = None  # ids by spoken number while numbers are on screen, or "grid"
        self.searched = False  # the last thing this utterance did was a web search

    # Facts

    def refresh(self):
        self.apps = self.host.call("list_apps", timeout=15)
        self.projects = facts.projects(self.config["project_roots"])
        self.folders = facts.folders()
        self.refreshed = time.monotonic()

    def hint(self):
        """Names Whisper would otherwise misspell."""
        names = [a["name"] for a in self.apps if a.get("running")][:12] + list(self.projects)[:20]
        # Whisper leans towards words it has just "heard", so this names the verbs as well.
        return "Quit Notes. Close the window. Open " + ", ".join(names) + "." if names else ""

    # From speech to steps

    def hear(self, wav, open_mic=False):
        """Returns what was said, or None if the speaker is not the enrolled one."""
        text, owner = self.listen(wav, open_mic)
        return text if owner else None

    def listen(self, wav, open_mic=False):
        """Returns what was said and whether the enrolled speaker said it."""
        verdict = {}
        check = None
        if self.voice and self.voice.checking:  # switched off only by the host, never by a file any program can edit

            def verify():
                try:
                    verdict["ok"] = self.voice.allows(wav, open_mic)
                    print(f"voice match {self.voice.last:.2f}", file=sys.stderr)  # thrown away outside development builds
                except Exception:
                    verdict["ok"] = False  # a check that breaks must not let anyone in

            check = threading.Thread(target=verify)
            check.start()
        text = self.engines.transcribe(wav, self.hint())
        if check:
            check.join()
        return text, not check or bool(verdict.get("ok"))

    def run(self, text, started=None):
        """Carries out everything in one utterance. Returns the results, for tests and logs."""
        started = started or time.monotonic()
        self.cancelled.clear()
        steps = parse.sites(parse.steps(text), facts.SEARCHES)
        if not steps:
            self.host.status("idle")
            return []
        results, self.searched, before = [], False, None
        for i, step in enumerate(steps):
            if self.cancelled.is_set():
                self.host.status("done", "Stopped")
                break
            t = time.monotonic()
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
                    self.host.status("idle", f"Heard: {step}")
                    results.append((step, None, None))
                    continue
                decided = time.monotonic()
                before = self.host.call("frontmost") if action.kind == "open_url" and i + 1 < len(steps) else None
                done = self.perform(action, step) or action.label
                now = time.monotonic()
                self.host.status("done", done, say=action.say, ms=round((now - (started if i == 0 else t)) * 1000), decide_ms=round((decided - t) * 1000), step=i + 1, of=len(steps))
                results.append((step, action, done))
            except (Unclear, HostError, EngineError) as e:
                self.host.status("error", str(e))
                results.append((step, None, str(e)))
                break  # later steps usually depend on this one
        if time.monotonic() - self.refreshed > 60:
            threading.Thread(target=self._quiet_refresh, daemon=True).start()
        return results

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
            raise Unclear("I don't shut down or restart the Mac. Use the Apple menu")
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
        for kind, names in (("open_app", [a["name"] for a in self.apps]), ("open_folder", list(self.folders)), ("open_website", list(facts.SITES)), ("open_project", list(self.projects))):
            name, s = self._pick(heard, names)
            if name and (best is None or s + (0.1 if kind == prefer else 0) > best[0]):
                best = (s + (0.1 if kind == prefer else 0), kind, name)
        if not best:
            raise Unclear(f"I can't find “{heard}”")
        return best[1], best[2], None

    def _open(self, step, prefer):
        kind, name, url = self._named(step, prefer)
        if kind == "open_app":
            app = next(a for a in self.apps if a["name"] == name)
            return Action("open_app", f"Opened {name}", {"id": app["id"]})
        if kind == "open_folder":
            return Action("open_path", f"Opened {name}", {"path": self.folders[name]})
        if kind == "open_website":
            return Action("open_url", f"Opened {name}", {"url": url or "https://" + facts.SITES[name]})
        return Action("open_project", f"Opened {name}", {"path": self.projects[name], "app": self.config["editor"]})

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
        if not query:
            raise Unclear("Search for what?")
        return Action("open_url", f"Searched for {query}", {"url": facts.search_url(query)})

    def _table(self, kind, table, step):
        value = parse.lookup(table, step)
        if not value:
            raise Unclear(f"I'm not sure what you meant by “{step}”")
        return self._simple(kind, value)

    def _window(self, step):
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
            raise Unclear("Type what?")
        return Action("type_text", "Typed it", {"text": text})

    def _numbered(self, n, step):
        if self.numbers == "grid":
            return Action("overlay", "Say another number, or “click”", {"show": "grid", "cell": n})
        if not 1 <= n <= len(self.numbers):
            raise Unclear(f"There's no number {n}")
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
                        raise Unclear(f"There's no number {n[k]}")
                    args["id" if call == "pointer" else k] = self.numbers[n[k] - 1]
                elif not (call == "drag" and k == "source" and hands.HERE.match(words)):
                    args["id" if call == "pointer" else k] = self._find(step, parse.target_click("click " + words), items)["id"]
        return Action(call, label, args)

    def _find(self, step, heard, items):
        if not items:
            raise Unclear("I can't read any controls in this window")
        item = self.choose(step, heard, items)
        if not item:
            raise Unclear(f"I can't see “{heard}” on screen")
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
                raise Unclear("Some of these are ads. Say the name of the one you want, or “show numbers”")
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
        raise Unclear("I only control your Mac. I don't run Git or review pull requests")

    _review_pr = _git

    def _task(self, step):
        return Action("task", "Plan", {"goal": step})

    # Doing

    def perform(self, action, step):
        kind, a = action.kind, action.args
        if kind == "task":
            return self.plan(a["goal"])
        if kind == "open_project":
            self.host.call("open_path", timeout=15, **a)
            return None
        # Anything the host may have to ask about first gets as long as the question stays open.
        slow = {"drag": 75}.get(kind, 40) if kind in ("press", "pointer", "drag", "keys", "shortcut", "type_text") else 15
        out = self.host.call(kind, timeout=slow, **a)
        if kind == "overlay":
            self.numbers = [e["id"] for e in out] if a["show"] == "numbers" else "grid" if a["show"] == "grid" else None
            if self.numbers == []:
                raise Unclear("I can't find anything to number here")
        elif kind in ("press", "pointer", "drag", "open_app", "open_url", "open_path", "quit_app") and a.get("action") != "hover":
            self.numbers = None
        if kind not in ("scroll", "window"):
            url = a["url"] if kind == "open_url" else ""
            self.searched = next((s for s in ("google", "youtube") if url.startswith(facts.search_url("", s))), False)
        if kind in ("open_app", "quit_app"):
            for app in self.apps:
                if app["id"] == a["id"]:
                    app["running"] = kind == "open_app"
        return None

    PLANNER = (
        "Split the user's goal into short spoken commands for a Mac. Write every step like one of these examples: 'open Safari', "
        "'go to github.com', 'search for pasta recipes', 'click Sign in', 'type hello', 'press enter', 'scroll down', 'new tab'. "
        "Only when the user says project: 'open the website project'. At most 8 steps, in order, using the user's own words and "
        "adding nothing they didn't ask for. If it is not something done on a computer, return no steps."
    )
    PLAN_KINDS = {"open_app", "open_path", "open_url", "open_project", "press", "type_text", "scroll", "shortcut", "window"}

    def plan(self, goal):
        self.host.status("working", "Planning")
        schema = {"type": "object", "properties": {"steps": {"type": "array", "maxItems": 8, "items": {"type": "string"}}}, "required": ["steps"], "additionalProperties": False}
        import json

        # Only what the user said goes in: nothing on screen can add a step.
        try:
            steps = json.loads(self.engines.write(self.PLANNER, goal, 300, schema))["steps"][:8]
        except (ValueError, KeyError):
            steps = []
        steps = parse.sites([parse.clean(s)[:150] for s in steps if isinstance(s, str) and parse.clean(s)], facts.SEARCHES)
        if not steps:
            raise Unclear("I couldn't break that down into steps I can do")
        if self.cancelled.is_set():
            return "Stopped"
        if not self.host.call("confirm", timeout=60, text="Do this?\n" + "\n".join(f"{i + 1}. {s}" for i, s in enumerate(steps))):
            return "Okay, I won't"
        for i, s in enumerate(steps):
            if self.cancelled.is_set():
                return "Stopped"
            self.host.status("working", s, step=i + 1, of=len(steps))
            action = self.resolve_planned(s)
            if self.cancelled.is_set():
                return "Stopped"
            before = self.host.call("frontmost") if action.kind == "open_url" else None
            self.perform(action, s)
            if before:
                self.arrive(before)
            elif action.kind in ("press", "open_app"):
                self.settle()
        return "Finished: " + goal[:80]

    def patiently(self, step):
        """Pages take a moment to show the control a step names."""
        for i in range(4):
            try:
                return self.resolve(step)
            except Unclear:
                if i == 3 or self.cancelled.wait(0.7):
                    raise

    def resolve_planned(self, step):
        action = self.patiently(step)
        if action is None or action.kind not in self.PLAN_KINDS:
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
