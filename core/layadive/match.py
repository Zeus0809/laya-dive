"""Matches what was heard to the names of real things: apps, projects, folders, controls."""

import re
import unicodedata
from difflib import SequenceMatcher

FILLER = {"the", "my", "a", "an", "app", "application", "please", "for", "me", "now", "of", "to", "up", "this", "that"}


def words(text):
    text = re.sub(r"(?<=\w)['’](?=\w)", "", text)  # "master's" is "masters"
    # "Müllabfuhr" with or without its dots, however the disk or Whisper spells them.
    text = "".join(c for c in unicodedata.normalize("NFKD", text.replace("ß", "ss")) if not unicodedata.combining(c))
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


ONES = {w: str(i) for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split())}
TENS = {w: i for i, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split(), 2)}
MARK = re.compile(r"\b(?:underscore|under score|hyphen|dash|dot|period|space|slash)\b", re.I)


def digits(text):
    """ "tax twenty twenty five" -> "tax 20 25"."""
    out, tens = [], False
    for w in words(text):
        if tens and w in ONES and 0 < int(ONES[w]) < 10:
            out[-1] = out[-1][0] + ONES[w]
        else:
            out.append(ONES.get(w) or (f"{TENS[w]}0" if w in TENS else w))
        tens = w in TENS
    return " ".join(out)


def folder_score(heard, name):
    """Like `score`, for names people make up: "tax return twenty twenty five" is tax_return-2025, said with or without its marks."""
    ways = {heard, MARK.sub(" ", heard)}
    best = max(score(h, name) for h in ways if words(h)) if any(words(h) for h in ways) else 0.0
    if best < 0.97 and re.search(r"\d|" + "|".join([*ONES, *TENS]), f"{heard} {name}", re.I):
        plain = digits(name)
        best = max([best, *(score(digits(h), plain) for h in ways)])
    if best < 0.95 and any(len(squash(h)) > 3 and squash(h).rstrip("s") == squash(name).rstrip("s") for h in ways):
        best = 0.95  # "test" for "tests"
    return best


def like(heard, name):
    """0 to 1, by letters and by sound. Looser than `score`: enough to listen again for, not to act on."""
    return (SequenceMatcher(None, squash(heard), squash(name)).ratio() + SequenceMatcher(None, sound(heard), sound(name)).ratio()) / 2


def nearest(heard, names, limit=12, floor=0.5, within=0.12):
    """The names that sound most like what was heard as (likeness, name), leaving out any far behind the first."""
    found = sorted(((like(heard, n), n) for n in dict.fromkeys(names)), reverse=True)[:limit]
    return [(s, n) for s, n in found if s >= max(floor, found[0][0] - within)]


def rank(heard, names, limit=8, floor=0.0):
    scored = [(score(heard, n), i, n) for i, n in enumerate(names)]
    scored = [s for s in scored if s[0] > floor]
    scored.sort(key=lambda s: (-s[0], len(s[2]), s[1]))
    return [(n, s) for s, _, n in scored[:limit]]
