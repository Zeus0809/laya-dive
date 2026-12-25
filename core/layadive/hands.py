"""Speech that names a key press or a pointer movement directly. No model involved.

`read(step)` returns (host call, arguments, what to say when done), or None when the words could mean
something else. Controls are still words here ("target"); the agent finds them on screen.
"""

import re

from .parse import ONES, TENS, number

MODS = {"command": "cmd", "cmd": "cmd", "control": "ctrl", "ctrl": "ctrl", "option": "alt", "opt": "alt", "alt": "alt", "shift": "shift", "function": "fn", "fn": "fn", "globe": "fn"}
KEYS = {
    "left": "left", "right": "right", "up": "up", "down": "down", "left arrow": "left", "right arrow": "right", "up arrow": "up", "down arrow": "down",
    "arrow left": "left", "arrow right": "right", "arrow up": "up", "arrow down": "down", "enter": "enter", "return": "enter", "escape": "escape", "esc": "escape",
    "tab": "tab", "space": "space", "space bar": "space", "spacebar": "space", "delete": "delete", "backspace": "delete", "back space": "delete", "forward delete": "forward_delete",
    "home": "home", "end": "end", "page up": "page_up", "page down": "page_down", "comma": ",", "period": ".", "dot": ".", "full stop": ".", "slash": "/", "forward slash": "/",
    "backslash": "\\", "back slash": "\\", "minus": "-", "dash": "-", "hyphen": "-", "plus": "+", "equals": "=", "equal": "=", "semicolon": ";", "colon": ":", "quote": "'", "apostrophe": "'",
    "backtick": "`", "back tick": "`", "tilde": "~", "left bracket": "[", "open bracket": "[", "right bracket": "]", "close bracket": "]", "question mark": "?",
}  # fmt: skip
# How Whisper writes single letters. Only after a modifier, where nothing but a key can follow.
LETTERS = {"see": "c", "sea": "c", "tea": "t", "tee": "t", "why": "y", "you": "u", "are": "r", "be": "b", "bee": "b", "queue": "q", "cue": "q", "oh": "o", "pee": "p", "pea": "p",
           "jay": "j", "kay": "k", "okay": "k", "ok": "k", "ex": "x", "zee": "z", "zed": "z", "double you": "w", "eye": "i", "gee": "g", "ess": "s", "vee": "v", "el": "l", "em": "m", "en": "n"}  # fmt: skip
NUM = "(?:" + "|".join([r"\d+", *TENS, *ONES]) + ")"
TIMES = re.compile(rf",?\s+(?:(once|twice|thrice)|({NUM}(?:[ -]{NUM})?)\s+times?)$", re.I)
MOD = "(?:" + "|".join(MODS) + ")"


def times(text):
    m = TIMES.search(text)
    if not m:
        return text, 1
    n = {"once": 1, "twice": 2, "thrice": 3}.get((m.group(1) or "").lower()) or number(m.group(2) or "1") or 1
    return text[: m.start()], max(1, min(n, 30))


def _key(words, after_modifier):
    if words in KEYS:
        return KEYS[words]
    if len(words) == 1 and words.isalnum():
        return words
    m = re.fullmatch(rf"f ?({NUM})", words)
    if m and 1 <= (number(m.group(1)) or 0) <= 12:
        return f"f{number(m.group(1))}"
    if words in ONES and ONES[words] < 10:
        return str(ONES[words])
    return LETTERS.get(words) if after_modifier else None


def keys(text):
    """["cmd", "shift", "t"] for "press command shift T", "Command+Shift+T", "hit option left"."""
    t = re.sub(r"(?<=\w)\s*[+–—-]\s*(?=\w)", " ", text.lower())
    t, pressed = re.subn(r"^(?:press|hit|push|use|do|tap)\s+(?:the\s+)?", "", t)
    tapped = text.lower().startswith("tap")  # "tap delete" is a button; "press delete" is the key
    t = re.sub(r"^(?:the )?(?:letter|number|key)\s+", "", t)
    named = bool(re.search(r"\s+(?:keys?|button)$", t)) or not t
    t = re.sub(r"\s+keys?$", "", t).strip(" .")
    mods, words = [], t.split()
    while words and (words[0] in MODS or (words[0] == "and" and mods)):
        if words[0] != "and":
            mods.append(MODS[words[0]])
        words.pop(0)
    key = _key(" ".join(words), bool(mods))
    if not key or not (mods or pressed):
        return None
    if not mods and (key in ("home", "end") or tapped) and not named:
        return None  # more likely a button that says Home
    return [*dict.fromkeys(mods), key]


BAR = r"{}(?:the )?(?:(?:browser|chrome|safari)'?s? )?(?:(?:address|url|location) (?:bar|line|field|box)|search (?:bar|line))(?: in (?:the )?(?:browser|chrome|safari))?"
# "the left tab", "switch to a tab left", "go to the tab that's left from the current tab"
TAB = r"(?:(?:go|switch|move|jump|change|next)\b[\w' ]*?)?(?:the |a |one )*(?:tabs? (?:(?:that's|that is|which is) )?(?:to |on )?(?:the )?{0}\b[\w' ]*|{0} tab)"
NTH = {"first": "one", "second": "two", "third": "three", "fourth": "four", "fifth": "five", "sixth": "six", "seventh": "seven", "eighth": "eight"}
GO_TAB = re.compile(rf"^(?:(?:go|switch|move|jump) to |open |show )?(?:the )?(?:tab (?:number )?(\w+)|({'|'.join(NTH)}) tab)$", re.I)
# Plain words for one shortcut. The host knows which keys do it on its system.
SAY = {
    "line_start": r"(?:go|move|jump)?(?: the cursor)?(?: to)? ?(?:the )?(?:start|beginning) of (?:the |this )?line",
    "line_end": r"(?:go|move|jump)?(?: the cursor)?(?: to)? ?(?:the )?end of (?:the |this )?line",
    "text_start": r"(?:go|move|jump)(?: the cursor)? to (?:the )?(?:start|beginning|top) of (?:the |this )?(?:text|document|file|note)",
    "text_end": r"(?:go|move|jump)(?: the cursor)? to (?:the )?(?:end|bottom) of (?:the |this )?(?:text|document|file|note)",
    "word_left": r"(?:go |move )?(?:back|left)(?: (?:a|one))? word|previous word",
    "word_right": r"(?:go |move )?(?:forward|right)(?: (?:a|one))? word|next word",
    "select_word_left": r"(?:select|highlight) (?:the )?(?:previous|last) word",
    "select_word_right": r"(?:select|highlight) (?:the )?(?:next) word",
    "select_to_line_start": r"(?:select|highlight) to (?:the )?(?:start|beginning) of (?:the |this )?line",
    "select_to_line_end": r"(?:select|highlight) to (?:the )?end of (?:the |this )?line",
    "select_to_start": r"(?:select|highlight) to (?:the )?(?:start|beginning|top)",
    "select_to_end": r"(?:select|highlight) to (?:the )?(?:end|bottom)",
    "select_line": r"(?:select|highlight) (?:the|this|current|the current) line",
    "delete_word": r"(?:delete|erase|remove) (?:(?:the|that) )?(?:last|previous )?\s?word",
    "delete_line": r"(?:delete|erase|remove|clear) (?:(?:the|this|that|the current) )?line",
    "new_line": r"new line|newline|line break|next line|new paragraph",
    "italic": r"(?:make (?:it|this|that) )?italics?", "bold": r"(?:make (?:it|this|that) )?bold", "underline": r"underline(?: (?:it|this|that))?",
    "hide_app": r"hide (?:this|the|this app|the app|it)", "hide_others": r"hide (?:the |all )?(?:others?|other apps|everything else)",
    "switch_app": r"switch apps?|(?:go (?:back )?to |switch (?:back )?to )?(?:the )?(?:last|previous) app",
    "spotlight": r"(?:open )?spotlight(?: search)?", "emoji": r"(?:open |show )?(?:the )?emojis?(?: picker| keyboard)?",
    "next_space": r"(?:(?:a )?swipe left|(?:go to |switch to )?(?:the )?next (?:space|desktop)|(?:move |go )?(?:one )?(?:space|desktop) (?:to the )?right)",
    "previous_space": r"(?:(?:a )?swipe right|(?:go to |switch to )?(?:the )?(?:previous|last) (?:space|desktop)|(?:move |go )?(?:one )?(?:space|desktop) (?:to the )?left)",
    "look_up": r"look up (?:this|that|the) word|define (?:this|that)(?: word)?", "force_quit_menu": r"(?:open |show )?(?:the )?force quit(?: menu| window)?",
    "address_bar": BAR.format(r"(?:(?:go to|click(?: on| in| into)?|select|focus(?: on)?|use) |on )?"), "clear_address_bar": BAR.format(r"(?:clear|empty|erase|delete) (?:out )?"),
    "previous_tab": TAB.format("left"), "next_tab": TAB.format("right"), "find_next": r"find (?:the )?next(?: one)?|next match",
    "zoom_reset": r"(?:actual|normal|reset) (?:size|zoom)|zoom reset|reset the zoom", "settings": r"(?:open )?(?:the )?(?:app|app's|this app's) (?:settings|preferences)",
    "back": r"(?:go )?(?:(?:one|a) page back|back (?:one|a) page)", "new_folder": r"(?:make |create )?(?:a )?new folder", "get_info": r"get info|show info", "duplicate": r"duplicate(?: (?:it|this|that|this file|the file))?",
    "trash": r"(?:move|put|throw|drag) (?:it|this|that|them|these|(?:this|the|that) (?:file|folder)|(?:these|the) files) (?:to|in|into) (?:the )?(?:trash|bin)|(?:delete|trash) (?:this|the|that|these|the selected) (?:files?|folders?)",
    "empty_trash": r"empty (?:the )?(?:trash|bin)", "folder_up": r"(?:go )?up (?:a|one) (?:folder|level)|(?:the )?(?:parent|enclosing) folder", "hidden_files": r"(?:show|hide) (?:the )?hidden files",
}  # fmt: skip
SAY = [(name, re.compile(p, re.I)) for name, p in SAY.items()]
DO = [
    (re.compile(p, re.I), call, args, label)
    for p, call, args, label in (
        (r"(?:open |show )?mission control|show (?:me )?all (?:my )?(?:open )?windows|swipe up", "system", {"action": "mission_control"}, "Mission Control"),
        (r"show (?:me )?(?:the |my )?desktop|(?:hide|clear) all windows", "system", {"action": "show_desktop"}, "Showed the desktop"),
        (r"app expos[eé]|show (?:me )?(?:all )?(?:this|the) app'?s? windows|swipe down", "system", {"action": "app_windows"}, "This app's windows"),
        (r"(?:show |turn on )?(?:the )?(?:numbers|labels)|number everything|what can i click", "overlay", {"show": "numbers"}, "Say a number"),
        (r"(?:show |turn on |open )?(?:the |a )?(?:mouse )?grid", "overlay", {"show": "grid"}, "Say 1 to 9, then “click”"),
        (r"(?:hide|remove|close|turn off|clear) (?:the )?(?:numbers|labels|grid|overlay)", "overlay", {"show": "none"}, "Hidden"),
        (r"(?:hold|press)(?: down)? (?:the )?(?:mouse|mouse button|trackpad)(?: down| button)?|mouse down|grab(?: (?:it|this|that))?|start dragging", "pointer", {"action": "down"}, "Holding"),
        (r"(?:let|let it) go|release(?: (?:it|the mouse|the mouse button))?|drop(?: it)?(?: here)?|mouse up|stop dragging", "pointer", {"action": "up"}, "Let go"),
    )
]
KIND = {"double": "double", "triple": "triple", "right": "right", "write": "right", "secondary": "right", "two finger": "right", "middle": "middle", "left": "click", "single": "click", "": "click"}
CLICK = re.compile(rf"^((?:{MOD}[ +-]+)*)(?:(double|triple|right|write|secondary|two[ -]finger|middle|left|single)[ -]?)?click(?:ed)?(?:\s+on)?(?:\s+(.+))?$", re.I)
HOVER = re.compile(r"^(?:hover(?: over| on)?|point (?:at|to)|(?:move|put) (?:the |my )?(?:mouse|cursor|pointer) (?:over|to|on|onto))\s+(.+)$", re.I)
HOLD = re.compile(r"^(?:long[ -]?(?:press|click)|press and hold|click and hold|force click)(?:\s+on)?(?:\s+(.+))?$", re.I)
# "go left 2 inches" is the mouse without naming it. "Go to the top" is the page, "go to the top edge" is not.
MOUSE = re.compile(r"^(?:go\s+(?!.*\b(?:top|bottom|upper|lower)\b(?! (?:edge|side|end|border|of (?:the |my )?(?:screen|display|monitor))\b))|(?:(?:move|nudge|shift|slide|push|bring|send|take|scoot)\s+)?(?:(?:the|my)\s+)?(?:(?:mouse(?: (?:cursor|pointer))?|cursor|pointer)\b\s*)?)", re.I)
DRAG_BY = re.compile(r"^drag\s+(?:(?:it|this|that)\s+)?", re.I)
DRAG = re.compile(r"^drag (.+?) (?:on ?to|into|to|over to|over) (.+)$", re.I)
SCROLL = re.compile(r"^scroll (?:the page )?(?:to the )?(up|down|left|right)\b\s*(.*)$", re.I)
SELECT = re.compile(r"^(?:(?:select|highlight) (?:the )?(?:words?|text|phrase|sentence)|highlight) (.+)$", re.I)
CARET = re.compile(r"^(?:put|place|move) (?:the |my )?(?:cursor|caret) (before|after) (?:the (?:words?|text) )?(.+)$", re.I)
MENU_ITEM = re.compile(r"^(?:click|choose|pick|select|open|use)(?: on)? (.+?) (?:from|in|under|on) (?:the )?(?!the menu)(\S+(?: \S+)?) menu$", re.I)
MENU = re.compile(r"^(?:open|show|click|click on|pull down) (?:the )?(\S+(?: \S+)?) menu$", re.I)
HERE = re.compile(r"^(?:here|there|it|this|that|right here)?$", re.I)
PLACES = {"middle": "center", "centre": "center", "center": "center"}
STEP = {"up": (0, -1), "down": (0, 1), "left": (-1, 0), "right": (1, 0)}


def _amount(text, little, normal, lot):
    if re.search(r"\b(?:little|bit|slightly|tiny|smidge)\b", text, re.I):
        return little
    return lot if re.search(r"\b(?:lot|far|much|way)\b", text, re.I) else normal


# Distances: "2.5 inches", "two and a half inches", "half an inch", "3 cm", "50 pixels", "a little".
PART = r"(?:half|quarter|third)"
QTY = rf"(?:\d+\s+\d/\d|\d/\d(?: of)?(?: an?)?|\d*\.\d+|three quarters(?: of)?(?: an?)?|(?:(?:{NUM}|a hundred|hundred)(?:[ -](?:and )?(?:{NUM}|hundred))*)(?: point (?:{NUM}))?(?: and (?:a |one )?{PART})?|(?:an? )?(?:one )?{PART}(?: of)?(?: an?)?|a couple(?: of)?|a few|an?)"
UNIT = r"(?:inch(?:es)?|in\b|centimet(?:er|re)s?|cms?\b|millimet(?:er|re)s?|mms?\b|pixels?|points?|px\b|pts?\b)"
VAGUE = r"(?:(?:just )?(?:a )?(?:little|tiny|wee)(?: bit)?|a bit|a smidge|slightly|(?:quite )?(?:a lot|far|way)|more|again|further|some more)"
WAY = r"(?:(?:over |straight |further )?(?:to |towards? )?(?:the )?(up|down|left|right|write)(?:wards?)?)"
FAR = rf"(?:(?:by|about|around|roughly|approximately|exactly|just|another|like)\s+)*(?:({VAGUE})|({QTY})(?:\s*({UNIT}))?(?:\s+(?:more|further))?)"
LEG = re.compile(rf"(?:{WAY}(?:\s+(?:by\s+)?{FAR})?|{FAR}\s+{WAY})(?=\s|$)", re.I)
THE_MOUSE = re.compile(r"^(?:move|nudge|shift|slide|push|bring|send|take|scoot) (?:the |my )?(?:mouse|cursor|pointer)\b", re.I)
GO_FAR = re.compile(r"^go\b(?=.*\b(?:up|down|left|right|write)\b).*\b(?:inch(?:es)?|centimet(?:er|re)s?|millimet(?:er|re)s?|cms?|mms?|pixels?)\b", re.I)
PER_INCH = {"c": 2.54, "m": 25.4}


# "all the way to the right", "left all the way", "to the bottom of the screen", "to the far left", "as far up as possible"
SIDE = r"(upper|lower|up|down|left|right|write|top|bottom)(?:wards?|most)?"
END = r"(?:edge|side|end|border)"
EDGE = re.compile(
    rf"^(?:(?:all the way|fully|completely)(?: over| across)?(?: to)?(?: the)?(?: very| far)? {SIDE}(?: {END})?|(?:over |up |down )?to (?:the )?(?:(?:very|far|extreme) {SIDE}(?: {END})?|{SIDE} {END}|(top|bottom))|"
    rf"(?:over )?(?:to the )?{SIDE} (?:all the way|as far as (?:possible|you can|it goes)|(?:un)?til(?:l)? the {END}|to the {END})|as far (?:to the )?{SIDE} as (?:possible|you can|it goes))(?: (?:of|on) (?:the |my )?(?:screen|display|monitor))?$",
    re.I,
)


def _quantity(words):
    w = words.lower().strip()
    m = re.match(r"(?:(\d+)\s+)?(\d)/(\d)\b", w)
    if m:
        return int(m.group(1) or 0) + int(m.group(2)) / max(1, int(m.group(3)))
    if re.fullmatch(r"\d*\.\d+", w):
        return float(w)
    if w.startswith("a couple"):
        return 2
    if w == "a few":
        return 3
    part = 0.75 if w.startswith("three quarters") else 0.5 if "half" in w else 0.25 if "quarter" in w else 1 / 3 if "third" in w else 0
    whole = re.split(rf"\s+and (?:a |one )?{PART}", w)[0] if " and " in w else "" if part else w
    if " point " in whole:
        a, b = whole.split(" point ")
        return (number(a) or 0) + (number(b) or 0) / 10 ** len(str(number(b) or 0))
    n = number(whole) if whole else 0
    return (1 if n is None else n) + part


def travel(text, verb, normal):
    """How far to go: {"x", "y", "unit"}, right and down being positive, or None when that isn't all the words say.

    A bare number up to 20 is inches, since nobody asks for 3 pixels; above that it is points.
    """
    t = re.sub(r"[,;]", " ", text.lower()).replace("”", '"').replace("″", '"')
    t = re.sub(r"(?<=\d)\s*\"", " inches", t)
    t = re.sub(r"(?<=\w)-(?=inch|centi|milli|pixel|point|half|quarters?\b|an?\b)", " ", t)
    t = re.sub(r"(?<=(?:left|down) )and inch\b|(?<=(?:right|write) )and inch\b|(?<=up )and inch\b", "an inch", t)
    t = re.sub(r"\b(half|quarter|of) and inch\b", r"\1 an inch", t)
    # Whisper writes "to inches" for "two inches", and "right to" for "right two".
    t = re.sub(rf"\b(?:to|too)(?=\s+(?:and a {PART} )?(?:inch|centi|cm|milli))", "two", t)
    t = re.sub(rf"\bfor(?=\s+(?:and a {PART} )?(?:inch|centi|cm|milli))", "four", t)
    t = re.sub(rf"\bto (?=(?:a |an )?(?:{PART}|three quarters)\b)", "", t)
    t = re.sub(r"\b(mouse|cursor|pointer|up|down|left|right|write)-(?=\w)", r"\1 ", t)
    t = re.sub(r"\s+", " ", t).strip()
    m = verb.match(t)
    rest, x, y, unit, said = t[m.end() :] if m else t, 0.0, 0.0, None, False
    named = bool(m) and bool(re.search(r"mouse|cursor|pointer|drag|^go\b", m.group()))
    ends = [EDGE.match(re.sub(r"^then ", "", part)) for part in rest.split(" and ")]
    if named and all(ends):
        for e in ends:
            way = next(g for g in e.groups() if g)
            dx, dy = STEP[{"write": "right", "top": "up", "upper": "up", "bottom": "down", "lower": "down"}.get(way, way)]
            x, y = x or dx * 60.0, y or dy * 60.0  # further than any screen goes; the host stops at the edge of this one
        return {"x": x, "y": y, "unit": "in", "edge": True}
    while rest:
        leg = LEG.match(rest)
        if not leg:
            return None
        way, vague, q, u, vague2, q2, u2, way2 = leg.groups()
        way, q, u, vague = (way or way2).replace("write", "right"), q or q2, (u or u2 or "").strip(), vague or vague2
        if q:
            n = _quantity(q)
            kind = "pt" if u.startswith("p") or (not u and n > 20) else "in"
            n /= PER_INCH.get(u[:1], 1) if kind == "in" else 1
        elif vague and re.search(r"little|bit|tiny|wee|smidge|slightly", vague):
            n, kind = normal / 4, "in"
        else:
            n, kind = normal * (3 if vague and re.search(r"lot|far\b|way", vague) else 1), "in"
        if unit and kind != unit:
            return None
        unit, said = kind, said or bool(u)
        x, y = x + STEP[way][0] * n, y + STEP[way][1] * n
        rest = re.sub(r"^\s*(?:(?:and|then)\s+)*", "", rest[leg.end() :])
    if not unit or not (named or said):
        return None
    limit = 4000 if unit == "pt" else 60
    return {"x": round(max(-limit, min(limit, x)), 3), "y": round(max(-limit, min(limit, y)), 3), "unit": unit}


def _far(go, n):
    """ "2.5 in right" """
    if go.get("edge"):
        return "to the " + " and ".join(w for v, a, b in ((go["y"], "bottom", "top"), (go["x"], "right", "left")) if v for w in [a if v > 0 else b]) + " edge"
    out = []
    for v, plus, minus in ((go["x"], "right", "left"), (go["y"], "down", "up")):
        if v:
            out.append(f"{round(abs(v) * n, 2):g} {'in' if go['unit'] == 'in' else 'points'} {plus if v > 0 else minus}")
    return ", ".join(out)


def _place(words):
    m = re.fullmatch(r"(?:the )?(?:(top|bottom|upper|lower)[ -]?)?(left|right|middle|cent(?:er|re))?(?: ?(?:corner|edge|side))?(?: of (?:the )?screen)?", words.strip(), re.I)
    if not m or not (m.group(1) or m.group(2)) or not re.search(r"corner|edge|side|screen|middle|cent", words, re.I):
        return None
    v = {"upper": "top", "lower": "bottom"}.get((m.group(1) or "").lower(), (m.group(1) or "").lower())
    h = (m.group(2) or "").lower()
    h = PLACES.get(h, h)
    if h == "center":
        return v or "center"
    return "_".join(x for x in (v, h) if x)


def read(step):
    text, n = times(step.strip(" .!?"))
    if re.fullmatch(r"click (?:out|away|outside)(?: of (?:it|this|that))?", text, re.I):
        return "shortcut", {"name": "escape", "times": 1}, "Escape"
    m = CLICK.match(text)
    if m:
        mods = [MODS[w] for w in re.findall(r"[a-z]+", m.group(1).lower())]
        kind = KIND[re.sub("-", " ", (m.group(2) or "").lower())]
        target = m.group(3) or ""
        if kind == "click" and n == 2:
            kind = "double"
        if HERE.match(target):
            return "pointer", {"action": kind, "mods": mods}, f"{kind.capitalize()}{'-click' if kind != 'click' else 'ed'}"
        if kind == "click" and not mods:
            return None  # an ordinary click, which has its own path
        return "pointer", {"action": kind, "mods": mods, "target": target}, f"{kind.capitalize()}{'-clicked' if kind != 'click' else 'ed'}"
    m = HOLD.match(text)
    if m:
        return "pointer", {"action": "hold", **({} if HERE.match(m.group(1) or "") else {"target": m.group(1)})}, "Pressed and held"
    k = keys(text)
    if k:
        shown = {"cmd": "⌘", "alt": "⌥", "ctrl": "⌃", "shift": "⇧", "fn": "fn "}
        return "keys", {"keys": k, "times": n}, "Pressed " + "".join(shown.get(x, x.replace("_", " ").upper()) for x in k) + (f" ×{n}" if n > 1 else "")
    for pattern, call, args, label in DO:
        if pattern.fullmatch(text):
            return call, dict(args), label
    m = GO_TAB.match(text)
    if m:
        i = number(NTH.get((m.group(2) or "").lower()) or re.sub(r"^to$", "two", m.group(1) or "", flags=re.I)) or 0
        if 1 <= i <= 8:
            return "shortcut", {"name": f"tab_{i}"}, f"Tab {i}"
    for name, pattern in SAY:
        if pattern.fullmatch(text):
            return "shortcut", {"name": name, "times": n}, name.replace("_", " ").capitalize()
    # "delete the last three words", "go left five words"
    m = re.fullmatch(rf"(?:delete|erase) (?:the )?(?:last|previous) ({NUM}) words", text, re.I)
    if m:
        return "shortcut", {"name": "delete_word", "times": min(number(m.group(1)), 30)}, "Deleted"
    m = CARET.match(text)
    if m:
        return "select_text", {"text": m.group(2), "place": m.group(1).lower()}, "Moved the cursor"
    m = SELECT.match(text)
    if m and not HERE.match(m.group(1)):
        return "select_text", {"text": m.group(1), "place": "select"}, "Selected"
    if THE_MOUSE.match(text) and re.search(r"\bcorner\b", text, re.I):
        text = re.sub(r"\ball the way (?:over |up |down )?(?=to )", "", text, flags=re.I)  # a corner has its own place
    go = travel(text, MOUSE, 1)
    if go:
        return "move", {**go, "x": go["x"] * n, "y": go["y"] * n}, "Moved " + _far(go, n)
    m = HOVER.match(text)
    if m:
        place = _place(m.group(1))
        return ("move", {"place": place}, "Moved the mouse") if place else ("pointer", {"action": "hover", "mods": [], "target": m.group(1)}, "Pointing")
    go = travel(text, DRAG_BY, 1.5) if DRAG_BY.match(text) else None
    if go:
        return "drag", {**go, "x": go["x"] * n, "y": go["y"] * n}, "Dragged " + _far(go, n)
    m = DRAG.match(text)
    if m and re.fullmatch(r"(?:the |this |my )?window", m.group(1), re.I):
        return None  # arranging windows has its own commands
    way = m and re.fullmatch(r"(?:the )?(left|right)", m.group(2), re.I)
    if way:  # a slider: "drag the volume to the right"
        x, y = STEP[way.group(1).lower()]
        return "drag", {"source": m.group(1), "x": x * 200, "y": y * 200}, "Dragged"
    if m:
        return "drag", {"source": m.group(1), "target": m.group(2)}, "Dragged"
    m = SCROLL.match(text)
    if m and not re.search(r"\b(?:top|bottom|end|all the way)\b", text, re.I):
        rest = m.group(2)
        pages = re.search(rf"({NUM}) (?:pages?|screens?)", rest, re.I)
        much = number(pages.group(1)) * 1.4 if pages else _amount(re.sub(r"\d+", "", rest), 0.4, 1, 3)
        return "scroll", {"direction": m.group(1).lower(), "amount": min(much * n, 10)}, f"Scrolled {m.group(1).lower()}"
    m = MENU_ITEM.match(text)
    if m:
        return "menu", {"item": m.group(1), "name": m.group(2)}, f"Chose {m.group(1)}"
    m = MENU.match(text)
    if m:
        return "menu", {"name": m.group(1)}, f"Opened {m.group(1)}"
    return None


def spoken_number(step):
    """A step that is only a number, as when numbers or the grid are on screen."""
    m = re.fullmatch(rf"(?:(?:click|press|tap|choose|pick|select|go to)(?: on)? )?(?:number |cell |square )?({NUM}(?:[ -](?:and )?{NUM})*)", step.strip(" .!?"), re.I)
    return number(m.group(1).replace("-", " ")) if m else None
