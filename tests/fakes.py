"""A pretend computer and a pretend Laya, so tests touch nothing real."""

import threading


class FakeHost:
    def __init__(self, elements=(), confirm=True):
        self.calls, self.statuses, self.elements, self.confirm = [], [], list(elements), confirm
        self.vault = {}

    def call(self, name, /, timeout=0, **args):
        self.calls.append((name, args))
        if name == "list_apps":
            names = ["Safari", "Google Chrome", "Telegram", "Microsoft Word", "Visual Studio Code", "Calculator", "Postman", "Notes", "Music", "zoom.us"]
            return [{"name": n, "id": "id." + n, "running": n in ("Safari", "Telegram", "Microsoft Word")} for n in names]
        if name == "frontmost":
            opened = [a["url"] for n, a in self.calls if n == "open_url"]
            return {"name": "Safari", "id": "id.Safari", "title": opened[-1] if opened else "agent.py — laya-dive"}
        if name in ("elements", "menu") or (name == "overlay" and args["show"] == "numbers"):
            return self.elements
        if name == "confirm":
            return self.confirm
        if name == "vault_get":
            return self.vault.get(args["name"])
        if name == "vault_set":
            self.vault[args["name"]] = args["text"]
        return None

    def status(self, state, text="", **extra):
        self.statuses.append((state, text, extra))

    @property
    def acted(self):
        quiet = {"list_apps", "frontmost", "elements", "confirm", "vault_get", "vault_set", "look"}
        return [c for c in self.calls if c[0] not in quiet]


class FakeEngines:
    """Answers with the intent a test names for each sentence."""

    def __init__(self, intents=None, item="1", written="", text=""):
        self.intents, self.item, self.written, self.text = intents or {}, item, written, text
        self.asked = []
        self.lock = threading.Lock()

    def decide(self, request):
        self.asked.append(request)
        if "item" in request["questions"]:
            return {"item": {self.item: 0.9}}
        name = self.intents.get(request["state"]["user_said"], "none")
        return {"intent": {name: 0.97, "none": 0.01}}

    def write(self, system, user, max_tokens=0, schema=None):
        self.asked.append(user)
        return self.written

    def write_stream(self, *a, **k):
        text = self.write(*a, **k)
        for i in range(0, len(text), 7):
            yield text[i : i + 7]

    def transcribe(self, wav, hint=""):
        return self.text

    def rest(self):
        pass
