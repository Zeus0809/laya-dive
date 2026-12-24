"""The one seam between the shared core and an operating system.

A platform is a *host* program that starts this core as a child process and speaks JSON lines over
its stdin and stdout. `mac/` is the macOS host. A Windows host only has to implement CALLS; nothing
in the core changes. There is no network port or socket: only the parent process can talk to us.

Host -> core   {"event": "speech", "wav": <base64 16 kHz mono WAV>, "n": 12}   one phrase, whatever was said; n is echoed with a yes
               {"event": "phrase", "kind": "wake" | "close", "wav": ..., "restart": true}   a recording of one of the two phrases
               {"event": "sleep"}                            stop taking commands, as when the screen locks
               {"event": "text", "text": "open safari"}      development builds only
               {"event": "cancel"} | {"event": "confirming", "on": true} | {"event": "enroll", "wavs": [...]}
               {"event": "voice_check", "on": false}         obey any voice; on until the host says this
               {"reply": 7, "result": ...} | {"reply": 7, "error": "..."}
Core -> host   {"id": 7, "call": "open_app", "args": {"id": "com.apple.Safari"}}
               {"event": "status", "state": "done", "text": "Opened Safari", "ms": 212}
"""

import itertools
import json
import sys
import threading

# Everything the core may ask for. The host refuses any other call, checks every argument again,
# and has no call that runs a shell command or a script. It decides by itself what is off limits and what
# needs a yes from the user first, whoever asks.
CALLS = {
    "list_apps": "-> [{name, id, running, browser}]; browser: 'default', 'yes' or ''",
    "frontmost": "-> {name, id, title}",
    "open_app": "id",
    "quit_app": "id; asks the app to quit, never forces it",
    "open_path": "path[, app]; an existing folder, or a project folder opened in an editor",
    "open_url": "url; http and https only",
    "window": "action: left right top bottom top_left top_right bottom_left bottom_right wider narrower taller shorter next_display maximize center minimize close fullscreen next",
    "system": "action[, value]: volume mute unmute volume_up volume_down dark light toggle_dark lock sleep screenshot brightness_up brightness_down mission_control show_desktop app_windows",
    "media": "action: playpause next previous",
    "shortcut": "name[, times]: one of a fixed list (copy, line_end, new_folder, ...), so each system can use its own keys",
    "keys": "keys[, times]: any combination, the key last: [cmd, shift, t]",
    "pointer": "action: click double triple right middle hover hold down up[, id][, mods]; without an id, where the pointer is",
    "move": "x, y, unit: in or pt (inches as measured on the screen itself), [, edge: as far as this screen goes], or place: center left top_right ... -> {x, y} it really went, in the same unit",
    "drag": "target or x, y, unit[, source]; ids from elements; without a source, from where the pointer is",
    "overlay": "show: numbers (-> the numbered elements, in order), grid[, cell 1-9 to close in on], none",
    "menu": "name -> [{id, label, role}] of one menu in the menu bar",
    "select_text": "text, place: select before after; in the field being edited",
    "scroll": "direction: up down left right top bottom[, amount]; 1 is a normal swipe -> {marked}: how many things in the page `look` can check for having moved",
    "type_text": "text",
    "elements": "-> [{id, label, role}] of the front window",
    "look": "[deep][, fresh][, mark][, tabs][, id] -> what is in front now, to compare with an earlier look: {app, windows, title, frame, role, focus, value, moved}; moved is whether what was marked by scroll or by mark=true has moved, null if nothing was; with deep also every "
    "control (fresh=false: as of the last elements call), with tabs also how many tabs there are and which is in front, with an app's id also running",
    "press": "id from the last elements call; the host itself asks the user first if the label is risky",
    "confirm": "text -> bool; the host shows a question and waits for the user",
    "vault_get": "name -> text or null, from the system's protected storage",
    "vault_set": "name, text",
}


class HostError(Exception):
    """The host could not do it. The message is written for the user."""


class Host:
    def __init__(self, reader=None, writer=None):
        self.reader = reader or sys.stdin
        self.writer = writer or sys.stdout
        self._ids = itertools.count(1)
        self._waiting = {}
        self._lock = threading.Lock()

    def _send(self, message):
        line = json.dumps(message, ensure_ascii=False, separators=(",", ":"))
        with self._lock:
            self.writer.write(line + "\n")
            self.writer.flush()

    def call(self, name, /, timeout=8.0, **args):
        if name not in CALLS:
            raise HostError(f"unknown host call {name}")
        ident = next(self._ids)
        slot = {"done": threading.Event(), "message": None}
        self._waiting[ident] = slot
        self._send({"id": ident, "call": name, "args": args})
        try:
            if not slot["done"].wait(timeout):
                raise HostError("that took too long")
        finally:
            self._waiting.pop(ident, None)
        if slot["message"].get("error"):
            raise HostError(slot["message"]["error"])
        return slot["message"].get("result")

    def status(self, state, text="", **extra):
        self._send({"event": "status", "state": state, "text": text, **extra})

    def events(self):
        """Yields the host's events; replies are routed to whoever is waiting in `call`."""
        for line in self.reader:
            try:
                message = json.loads(line)
            except ValueError:
                continue
            if "reply" in message:
                slot = self._waiting.get(message["reply"])
                if slot:
                    slot["message"] = message
                    slot["done"].set()
            else:
                yield message
