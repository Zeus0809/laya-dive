"""Decides what each spoken step means and has the host do it.

Code works out the facts (which apps, projects and controls exist, and what the words could refer
to). Laya picks between the possibilities. The writer model is only used for reviews and for
splitting up long goals, and what it proposes goes through the same narrow set of actions.
"""

import re
import sys
import threading
import time
from dataclasses import dataclass, field

from . import dev, facts, match, parse
from .engines import EngineError
from .host import HostError
from .intents import element_request, intent_request

RISKY = re.compile(
    r"\b(?:send|delete|remove|erase|buy|pay|purchase|order|checkout|submit|post|publish|transfer|merge|approve|unsubscribe|"
    r"sign out|log out|empty|discard|reset|uninstall|confirm|deactivate|tweet|donate|withdraw)\b",
    re.I,
)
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
        self.project = None
        self.cancelled = threading.Event()
        self.refreshed = 0.0
        self._ahead = None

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

    def hear(self, wav):
        """Returns what was said, or None if the speaker is not the enrolled one."""
        text, owner = self.listen(wav)
        return text if owner else None

    def listen(self, wav):
        """Returns what was said and whether the enrolled speaker said it."""
        verdict = {}
        check = None
        if self.voice and self.voice.enrolled:  # not a setting: a file any program can edit must not turn this off

            def verify():
                try:
                    verdict["ok"] = self.voice.allows(wav)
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
        steps = parse.steps(text)
        if not steps:
            self.host.status("idle")
            return []
        results = []
        for i, step in enumerate(steps):
            if self.cancelled.is_set():
                self.host.status("done", "Stopped")
                break
            t = time.monotonic()
            try:
                self.host.status("thinking", step, step=i + 1, of=len(steps))
                action = self.resolve(step, first=i == 0)
                if action is None:
                    self.host.status("idle", f"Heard: {step}")
                    results.append((step, None, None))
                    continue
                decided = time.monotonic()
                done = self.perform(action, step) or action.label
                now = time.monotonic()
                self.host.status("done", done, say=action.say, ms=round((now - (started if i == 0 else t)) * 1000), decide_ms=round((decided - t) * 1000), step=i + 1, of=len(steps))
                results.append((step, action, done))
            except (Unclear, HostError, EngineError, dev.ToolError) as e:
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
        known = parse.exact(step)
        if known:
            return self._simple(*known)
        if self._names_branch(step):
            return self._git(step)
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
        return self._table("media", parse.MEDIA, step)

    def _scroll(self, step):
        return self._table("scroll", parse.SCROLL, step)

    def _shortcut(self, step):
        return self._table("shortcut", parse.SHORTCUT, step)

    def _type_text(self, step):
        text = parse.target_type(step)
        if not text:
            raise Unclear("Type what?")
        return Action("type_text", "Typed it", {"text": text})

    def _click(self, step):
        heard = parse.target_click(step)
        items = [e for e in self._elements() if e.get("label")]
        if not items:
            raise Unclear("I can't read any controls in this window")
        item = self.choose(step, heard, items)
        if not item:
            raise Unclear(f"I can't see “{heard}” on screen")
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

    def choose(self, step, heard, items):
        m = re.match(r"(?:the )?(first|second|third|fourth|fifth|last|top)\b\s*(link|button|result|option|tab|item|one)?", heard, re.I)
        if m and not any(match.score(heard, e["label"]) > 0.9 for e in items):
            want = (m.group(2) or "").lower()
            pool = [e for e in items if want in ("", "one", "item", "option") or (want == "result" and e["role"] == "link") or want in e["role"].lower()]
            i = self.ORDINAL[m.group(1).lower()]
            return pool[i] if len(pool) > max(i, 0) else None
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

    def _repo(self):
        if self.project:
            return self.project
        title = self.host.call("frontmost").get("title") or ""
        name = next((n for n in sorted(self.projects, key=len, reverse=True) if n.lower() in title.lower()), None)
        if not name:
            raise Unclear("Open a project first, so I know which repository you mean")
        self.project = self.projects[name]
        return self.project

    def _in_repo(self, step):
        """"pull the latest in my website project" names the repository itself."""
        m = re.search(r"\b(?:in|for|of|on)\s+(?:the |my )?(.+?)(?:\s+(?:project|repo|repository))?$", step, re.I)
        if m:
            name, s = self._pick(m.group(1), list(self.projects), 0.85)
            if name:
                self.project = self.projects[name]
        return self._repo()

    def _names_branch(self, step):
        """"switch to X" can mean an app, a project or a branch. What exists settles it, not a guess."""
        m = parse.SWITCH.match(step)
        if not m:
            return False
        if re.search(r"\bbranch\b", step, re.I):
            return True
        if not self.project:
            return False
        try:
            branch = self._pick(m.group(1), dev.branches(self.project), 0.9)[1]
        except dev.ToolError:
            return False
        others = [a["name"] for a in self.apps] + list(self.projects) + list(facts.SITES)
        return branch > self._pick(m.group(1), others)[1]

    def _git(self, step):
        return Action("git", "Git", {"cwd": self._in_repo(step), "text": step}, say=True)

    def _review_pr(self, step):
        return Action("review_pr", "Review", {"cwd": self._in_repo(step), "text": step}, say=True)

    def _task(self, step):
        return Action("task", "Plan", {"goal": step})

    # Doing

    def perform(self, action, step):
        kind, a = action.kind, action.args
        if kind == "git":
            self.host.status("working", "Running git")
            return dev.git(a["text"], a["cwd"])
        if kind == "review_pr":
            text, path = dev.review(a["text"], a["cwd"], self.engines, self.config.dir / "reviews", lambda s: self.host.status("working", s))
            if path:
                self.host.call("open_path", path=path, app=self.config["editor"])
            return text
        if kind == "task":
            return self.plan(a["goal"])
        if kind == "open_project":
            self.project = a["path"]
            self.host.call("open_path", **a)
            return None
        self.host.call(kind, timeout=40 if kind == "press" else 12, **a)
        if kind in ("open_app", "quit_app"):
            for app in self.apps:
                if app["id"] == a["id"]:
                    app["running"] = kind == "open_app"
        return None

    PLANNER = (
        "Split the user's goal into short spoken commands for a Mac. Use only these forms: 'open <app>', 'go to <website>', "
        "'search for <words>', 'click <visible label>', 'type <text>', 'press enter', 'scroll down', 'new tab', 'open the <name> project'. "
        "At most 8 steps, in order. Return no steps if the goal cannot be done this way."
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
        steps = [parse.clean(s)[:300] for s in steps if isinstance(s, str) and parse.clean(s)]
        if not steps:
            raise Unclear("I couldn't break that down into steps I can do")
        if not self.host.call("confirm", timeout=60, text="Do this?\n" + "\n".join(f"{i + 1}. {s}" for i, s in enumerate(steps))):
            return "Okay, I won't"
        for i, s in enumerate(steps):
            if self.cancelled.is_set():
                return "Stopped"
            self.host.status("working", s, step=i + 1, of=len(steps))
            action = self.resolve_planned(s)
            self.perform(action, s)
            if action.kind in ("open_url", "press", "open_app"):
                self.settle()
        return "Finished: " + goal[:80]

    def resolve_planned(self, step):
        action = None
        for _ in range(4):  # pages take a moment to show the control a step names
            try:
                action = self.resolve(step)
                break
            except Unclear as e:
                problem = e
                time.sleep(0.7)
        else:
            raise problem
        if action is None or action.kind not in self.PLAN_KINDS:
            raise Unclear(f"I can't do the step “{step}”")
        return action

    def settle(self, longest=2.5):
        """Waits until the front window stops changing."""
        end, last = time.monotonic() + longest, None
        while time.monotonic() < end:
            time.sleep(0.25)
            now = [(e["label"], e["role"]) for e in self.host.call("elements", timeout=6)]
            if now and now == last:
                return
            last = now
