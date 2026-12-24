"""Matches what was heard to the names of real things: apps, projects, folders, controls."""

import re
from difflib import SequenceMatcher

FILLER = {"the", "my", "a", "an", "app", "application", "please", "for", "me", "now", "of", "to", "up", "this", "that"}


def words(text):
    text = re.sub(r"([a-z])([A-Z])", r"\1 \2", text)
    return re.findall(r"[^\W_]+", text.lower())


def squash(text):
    return "".join(words(text))


def sound(text):
    """A rough phonetic key, so "leia dive" still finds "laya-dive"."""
    s = squash(text)
    for a, b in (("ph", "f"), ("ck", "k"), ("qu", "kw"), ("x", "ks"), ("gh", "g"), ("th", "t"), ("wh", "w")):
        s = s.replace(a, b)
    s = re.sub(r"c(?=[eiy])", "s", s).replace("c", "k").replace("z", "s").replace("v", "f").replace("d", "t").replace("b", "p")
    if not s:
        return ""
    head = "a" if s[0] in "aeiouy" else s[0]
    return re.sub(r"(.)\1+", r"\1", head + re.sub(r"[aeiouyhw]", "", s[1:]))


def score(heard, name):
    """0 to 1. Above 0.8 is safe to act on; exact matches score 1."""
    a, b = squash(heard), squash(name)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    wa = [w for w in words(heard) if w not in FILLER] or words(heard)
    wb = [w for w in words(name) if w not in FILLER] or words(name)
    if squash(" ".join(wa)) == squash(" ".join(wb)):
        return 0.98
    best = SequenceMatcher(None, "".join(wa), "".join(wb)).ratio() * 0.95
    sa, sb = set(wa), set(wb)
    if sa <= sb:  # "word" -> "Microsoft Word", "code" -> "Visual Studio Code"
        best = max(best, 0.82 + 0.12 * len(sa) / len(sb))
    elif sb <= sa and len("".join(wb)) > 3:
        best = max(best, 0.62 + 0.3 * len(sb) / len(sa))
    ka, kb = sound("".join(wa)), sound("".join(wb))
    if len(ka) > 1 and ka == kb:
        best = max(best, 0.86)
    return min(best, 0.97)


def rank(heard, names, limit=8, floor=0.0):
    scored = [(score(heard, n), i, n) for i, n in enumerate(names)]
    scored = [s for s in scored if s[0] > floor]
    scored.sort(key=lambda s: (-s[0], len(s[2]), s[1]))
    return [(n, s) for s, _, n in scored[:limit]]
