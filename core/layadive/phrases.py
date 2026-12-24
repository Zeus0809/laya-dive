"""The two phrases that start and stop the command loop, as the user recorded them.

Speech recognition rarely spells a made-up phrase the way its owner would, but it is fairly consistent.
So what is kept is how it heard each recording, and later speech is compared with that.
"""

import json
import re
from difflib import SequenceMatcher

from . import parse
from .match import sound

KINDS = ("wake", "close")
TAKES = 3  # recordings of each phrase
SAME = 0.72  # how alike two hearings must be to be one phrase; evals/run_phrases.py measures this
LEAD_IN = {"um", "uh", "so", "ok", "okay", "hey", "hi", "and"}
TOKEN = re.compile(r"[^\W_]+(?:['’][^\W_]+)*")
VERB = re.compile(rf"^{parse.VERB}\b", re.I)


class Unusable(ValueError):
    """Why a phrase can't be used. Shown to the user."""


def tokens(text):
    return [t.lower().replace("’", "'") for t in TOKEN.findall(text or "")]


def ratio(a, b):
    return SequenceMatcher(None, a, b, autojunk=False).ratio()


def alike(a, b):
    """0 to 1 for two lists of words. Every word has to fit: "that's all" is not "that's all, Laya"."""
    if not a or not b:
        return 0.0
    if len(a) != len(b):  # only the same letters split up another way, such as "sky dive"
        r = ratio("".join(a), "".join(b))
        return r if r >= 0.9 else 0.0
    each = [max(r := ratio(x, y), 0.85 if r >= 0.4 and sound(x) == sound(y) else 0.0) for x, y in zip(a, b)]
    return (min(each) + sum(each) / len(each)) / 2


class Phrases:
    def __init__(self, vault):
        self.vault = vault
        self.known = {}  # kind -> the ways it has been heard
        self.takes = {}  # kind -> hearings of the recordings so far, while one is being taught

    @property
    def missing(self):
        return [k for k in KINDS if not self.known.get(k)]

    def name(self, kind):
        return self.known[kind][0] if self.known.get(kind) else ""

    def load(self):
        stored = json.loads(self.vault.call("vault_get", name="phrases") or "{}")
        self.known = {k: [str(s) for s in stored[k]] for k in KINDS if stored.get(k)}

    # Teaching

    def begin(self, kind):
        self.takes[kind] = []

    def take(self, kind, hearings):
        """One recording, heard one or more ways. Returns how many are still needed."""
        hearings = [h for h in (re.sub(r"\s+", " ", x or "").strip(" .,!?") for x in hearings) if tokens(h)]
        if not hearings:
            raise Unusable("I didn't catch that")
        self._check(kind, hearings[0])
        takes = self.takes.setdefault(kind, [])
        if takes and not any(alike(tokens(a), tokens(b)) >= SAME for t in takes for a in t for b in hearings):
            # Whichever of the two was wrong, starting from the newest one gets there.
            self.takes[kind] = [hearings]
            raise Unusable(f"That sounded different: “{hearings[0]}”. Say it the same way each time")
        takes.append(hearings)
        if len(takes) < TAKES:
            return TAKES - len(takes)
        first = [t[0] for t in takes]
        best = max(first, key=lambda f: sum(alike(tokens(f), tokens(x)) for x in first))
        ways = list(dict.fromkeys([best, *(h for t in takes for h in t)]))
        saved = {**self.known, kind: ways}
        self.vault.call("vault_set", name="phrases", text=json.dumps(saved))
        self.known = saved  # only once the host has allowed and saved it
        self.takes.pop(kind)
        return 0

    def _check(self, kind, text):
        said = tokens(text)
        if len(said) < 2 or len("".join(said)) < 6:
            raise Unusable(f"“{text}” is too short. Use two words or more, or I'll hear it in ordinary talk")
        if len(said) > 6:
            raise Unusable("That's too long. Use two to six words")
        if kind == "wake" and VERB.match(text):
            raise Unusable(f"“{text}” sounds like a command. Pick something you wouldn't say otherwise")
        other = KINDS[1 - KINDS.index(kind)]
        if any(self._starts(said, tokens(w)) or alike(said, tokens(w)) >= SAME - 0.1 for w in self.known.get(other, ())):
            raise Unusable("That's too close to your other phrase")

    # Listening

    @staticmethod
    def _starts(said, phrase):
        """How many of the first words are the phrase, or 0."""
        best, n = 0.0, 0
        for k in range(max(1, len(phrase) - 1), min(len(said), len(phrase) + 1) + 1):
            s = alike(said[:k], phrase)
            if s > best:
                best, n = s, k
        return n if best >= SAME else 0

    def wakes(self, text):
        """What follows the wake-up phrase, "" if nothing does, None if the speech doesn't start with it."""
        spans = list(TOKEN.finditer(text or ""))
        said = [m.group().lower().replace("’", "'") for m in spans]
        for skip in range(0, 3):
            if skip and said[skip - 1 : skip] and said[skip - 1] not in LEAD_IN:
                break
            n = max((self._starts(said[skip:], tokens(w)) for w in self.known.get("wake", ())), default=0)
            if n:
                return text[spans[skip + n - 1].end() :].strip(" ,.!?:;()")
        return None

    def nearly_closes(self, text):
        """Close enough to be worth a second listen."""
        said = "".join(tokens(text))
        return any(ratio(said, "".join(tokens(w))) >= 0.6 for w in self.known.get("close", ()))

    def closes(self, text):
        """The closing phrase has to be all that was said, give or take politeness."""
        for said in (tokens(text), tokens(parse.TAIL.sub("", text or "")), [w for i, w in enumerate(tokens(text)) if i or w not in LEAD_IN]):
            if any(alike(said, tokens(w)) >= SAME for w in self.known.get("close", ())):
                return True
        return False
