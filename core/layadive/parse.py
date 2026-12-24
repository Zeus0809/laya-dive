"""Turns a sentence into steps, and pulls the arguments out of a step. No model involved."""

import re

LEAD = re.compile(
    r"^(?:(?:hey|hi|ok|okay|um+|uh+|so|now|and|then|just|please|also|laya|computer|can you|could you|would you|will you|i want you to|"
    r"i(?:'d| would) like (?:you )?to|i want to|i need to|let's|go ahead and)\b[\s,]*)+",
    re.I,
)
TAIL = re.compile(r"(?:[\s,]*\b(?:please|for me|right now|now|thanks|thank you|real quick)\b)+[\s.!?]*$", re.I)
VERB = (
    r"(?:open|launch|start|close|quit|exit|kill|switch|go|take|show|hide|bring|pull|check|search|google|look|find|move|drag|drop|hover|release|highlight|delete|"
    r"(?:right|double|triple|middle|command|shift|option|control)[ -]?click|"
    r"put|snap|make|maximi[sz]e|minimi[sz]e|turn|set|mute|unmute|lock|click|press|tap|hit|select|type|write|enter|scroll|copy|paste|undo|"
    r"redo|save|play|pause|skip|resume|navigate|visit|load|run|give)"
)
SPLIT = re.compile(rf"\s*(?:[,;.]\s*(?:and\s+)?then\s+|\s+and\s+then\s+|\s+then\s+|[,;.]\s+(?:and\s+)?(?={VERB}\b)|\s+and\s+(?={VERB}\b))", re.I)
DICTATION = re.compile(r"^(?:type|write|enter|dictate|insert)\b", re.I)
AFTER_DICTATION = re.compile(r"\s*,?\s+(?:and\s+)?then\s+|\s*,?\s+and\s+(?=(?:press|hit)\s+(?:enter|return|tab|escape)\b)", re.I)


# Command verbs Whisper mistakes for everyday words, corrected only at the start of a step.
MISHEARD = [
    (re.compile(r"^(?:quick(?!\s+(?:look|note|time|action|start|access|search|open|tip))|quid|quits|quite)\s+(?=\w)", re.I), "quit "),
    (re.compile(r"^(?:clothes|clause|closed)\s+(?=\w)", re.I), "close "),
    (re.compile(r"^(?:opened|opening|hoping)\s+(?=\w)", re.I), "open "),
    # One movement said as two: "hold shift and click", "drag it and drop it on".
    (re.compile(r"\bhold(?: down)?(?: the)? (command|shift|option|control)(?: key)?(?: and|,) (?=(?:\w+[ -])?click)", re.I), r"\1 "),
    (re.compile(r"\bhold(?: down)?(?: the)? (command|shift|option|control)(?: key)?(?: and|,) (?:press|hit|tap) (?:the )?", re.I), r"press \1 "),
    (re.compile(r"^(drag .+?)(?: and|,) drop (?:it |them )?(?:on ?to|into|on|in|to) ", re.I), r"\1 to "),
]


def clean(text):
    text = re.sub(r"\[[^\]]*\]|\([^)]*\)|♪", " ", text)  # Whisper's [BLANK_AUDIO], (music)
    text = re.sub(r"\s+", " ", text).strip()
    text = LEAD.sub("", text)
    for pattern, right in MISHEARD:
        text = pattern.sub(right, text)
    return TAIL.sub("", text).strip(" ,;")


def steps(text):
    out, rest = [], clean(text)
    while rest:
        m = (AFTER_DICTATION if DICTATION.match(rest) else SPLIT).search(rest)
        if not m or m.start() == 0:
            out.append(rest)
            break
        out.append(rest[: m.start()])
        rest = rest[m.end() :]
    out = [clean(s) for s in out]
    out = [s if DICTATION.match(s) else s.rstrip(" .!?") for s in out]
    return [s for s in out if s]


OPEN = re.compile(
    r"^(?:open(?: up)?|launch|start(?: up)?|fire up|boot up|load(?: up)?|run|show(?: me)?|bring up|pull up|give me|get me(?: into| to)?|switch(?: over)? to|"
    r"swap to|jump (?:to|on)|focus(?: on)?|(?:go|head)(?: back)?(?: over)?(?: to| on)?|take me(?: back)? to|navigate to|visit|browse(?: to)?|"
    r"back to|use|let me see|let me look at|work on|start working on|find|get|see|check|i need|i want|what's in|where are|where is)\s+",
    re.I,
)
CLOSE = re.compile(
    r"^(?:force quit|quit|close(?: down| out(?: of)?)?|exit|kill(?: off)?|shut(?: down)?|stop|end|terminate|leave|turn off|get rid of|"
    r"(?:i'm |i am )?done with|we can close|make|get|i don't need)\s+",
    re.I,
)
SEARCH = re.compile(
    r"^(?:(?:can you )?(?:do a )?(?:web )?(?:search|google|look up|look for|find out|find me|find information on|find|check)"
    r"(?: (?:the web|the internet|online|google|on google|on the web))?(?: for| about)?|i want to know|see what you can find about|what is|who is)\s+",
    re.I,
)
SEARCH_TAIL = re.compile(r"\s+(?:on (?:google|the web|the internet)|online|in the browser)$", re.I)
TYPE = re.compile(r"^(?:type(?: out| in)?|write(?: down| out)?|enter|dictate|insert|put(?: in)?|fill in|say)(?: the (?:words?|text|following))?[\s:,]+", re.I)
CLICK = re.compile(r"^(?:click(?: on)?|press(?: on)?|tap(?: on)?|hit|select|choose|push|pick|tick|activate|use|check|go into|open|go to)\s+(?:the\s+|on\s+)?", re.I)
# Words that can only mean a control. "press" and "hit" also go with keys and media, which `exact` has already taken.
CLICK_ONLY = re.compile(r"^(?:click|tap)\b|^(?:press|hit|push)\b.*\b(?:button|link|icon|tab|checkbox|menu item)$", re.I)
CLICK_TAIL = re.compile(r"\s+(?:button|link|icon|tab|menu item|checkbox|option|field|item)$", re.I)
NOUN_TAIL = re.compile(
    r"\s+(?:apps?|applications?|folder|directory|website|web ?site|web ?page|page|project|repo(?:sitory)?|codebase|code|program|"
    r"down|open|to the front|out of here|go away|anymore|in finder|in (?:the )?(?:browser|editor|chrome|safari|cursor)|in (?:vs|v s|visual studio) ?code|in code)$",
    re.I,
)


def strip_nouns(text):
    text = text.strip(" .,!?")
    while True:
        cut = NOUN_TAIL.sub("", text).strip()
        if cut == text or not cut:
            return re.sub(r"^(?:the|my|our|a)\s+", "", text, flags=re.I)
        text = cut


def target_open(text):
    return strip_nouns(OPEN.sub("", text, count=1))


def target_close(text):
    return strip_nouns(CLOSE.sub("", text, count=1))


def target_search(text):
    return SEARCH_TAIL.sub("", SEARCH.sub("", text, count=1)).strip(" .,!?")


def sites(steps, names):
    """Searches inside a site, in the one form the agent knows: "search youtube for X".

    "Go to amazon", "search for a cable" is one search, and "play X on YouTube" is a search and a click.
    """
    site = "(" + "|".join(sorted((n.replace(" ", " ?") for n in names), key=len, reverse=True)) + r"|you tube|git ?hub)(?:\.com|\.org)?"
    known = {n.replace(" ", ""): n for n in names}

    def name(s):
        return known[s.lower().replace(" ", "")]

    forms = [
        (re.compile(rf"^(?:search|look (?:on|in)) (?:on |in )?{site} for (.+)$", re.I), 1, 2),
        (re.compile(rf"^(?:search|look|find|find me|look up|show me)(?: for)? (.+) (?:on|in) {site}$", re.I), 2, 1),
    ]
    play = re.compile(r"^(?:play|watch|put on)(?: me)? (.+) (?:on|from) you ?tube$", re.I)
    out = []
    for s in steps:
        m = play.match(s)
        if m and not NOTHING_NAMED.match(m.group(1)):
            what = re.sub(r"^(?:(?:a|an|the|some|any|that|first)\s+)*(?:(?:videos?|clips?)\s+(?:about|of|on|for|with|showing)\s+)?", "", m.group(1), flags=re.I)
            out += [f"search youtube for {what}", "click the first video"]
            continue
        for pattern, where, what in forms:
            if m := pattern.match(s):
                s = f"search {name(m.group(where))} for {m.group(what)}"
                break
        else:
            went = out and re.match(rf"^(?:go to|open|visit|navigate to) (?:the )?{site}(?: website| site)?$", out[-1], re.I)
            what = re.match(r"^(?:search|look)(?: (?:it|there))? for (.+)$|^look up (.+)$", s, re.I)
            if went and what:
                out.pop()
                s = f"search {name(went.group(1))} for {what.group(1) or what.group(2)}"
        out.append(s)
    return out


IN_SITE = re.compile(r"^search (.+?) for (.+)$")
# "play" and nothing in particular: the music keys. "play a video about bread" is not that.
NOTHING_NAMED = re.compile(
    r"^(?:(?:the|a|some|my|this|that|it|again|now|on|for|me|music|media|songs?|tracks?|tunes?|videos?|playback|playing|next|last|previous|current|one|"
    r"pause|please|thanks|menu|audio|podcast|movie|film|album|spotify|something|back|same|button)\b\s*)*$", re.I
)  # fmt: skip


def target_type(text):
    return TYPE.sub("", text, count=1).strip()


# "the first result", "the second YouTube video", "the last button"
ORDINAL = re.compile(
    r"^(?:the )?(first|second|third|fourth|fifth|last|top)(?: (?:(.+) )?(one|link|result|video|article|story|post|button|tab|field|checkbox|item|option)s?)?$", re.I
)
# What was just searched for, pointed at instead of named: "find an article about pancakes and open it"
FOUND = re.compile(r"^(?:click(?: on)?|tap(?: on)?|open(?: up)?|go to|read|play|watch|choose|select)\s+(?:it|that|that one|this|(?:the|that) (?:article|page|result|link|video|site|website))$", re.I)


def target_click(text):
    named = CLICK.sub("", text, count=1).strip(" .,!?")
    return named if ORDINAL.match(named) else CLICK_TAIL.sub("", named).strip(" .,!?")


ONES = {w: i for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split())}
TENS = {w: (i + 2) * 10 for i, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split())}
FRACTION = {"half": 50, "full": 100, "max": 100, "maximum": 100, "quarter": 25}


def number(text):
    """The first number said, in digits or words up to 999, else None."""
    m = re.search(r"\d+", text)
    if m:
        return int(m.group())
    total = current = None
    for w in re.findall(r"[a-z]+", text.lower()):
        if w in ONES:
            current = (current or 0) + ONES[w]
        elif w in TENS:
            current = (current or 0) + TENS[w]
        elif w == "hundred":
            total, current = (current or 1) * 100, 0
        elif w != "and" and current is not None:
            break
    return None if total is None and current is None else (total or 0) + (current or 0)


def percent(text):
    n = number(text)
    if n is None:
        n = next((v for k, v in FRACTION.items() if re.search(rf"\b{k}\b", text, re.I)), None)
    return None if n is None else max(0, min(100, n))


def _table(*rows):
    return [(re.compile(p, re.I), v) for p, v in rows]


WINDOW = _table(
    (r"\b(?:exit|leave|full) ?-?full ?screen|full ?-?screen", "fullscreen"),
    (r"maximi[sz]e|fill|(?:whole|entire) screen|full size|enlarge|bigger|expand|as big", "maximize"),
    (r"minimi[sz]e|hide|tuck|out of the way|\baway\b", "minimize"),
    (r"cent(?:er|re)|middle", "center"),
    (r"(?:top|upper) ?-?left", "top_left"), (r"(?:top|upper) ?-?right", "top_right"), (r"(?:bottom|lower) ?-?left", "bottom_left"), (r"(?:bottom|lower) ?-?right", "bottom_right"),
    (r"(?:other|next|second) (?:display|screen|monitor)", "next_display"),
    (r"wider", "wider"), (r"narrower", "narrower"), (r"taller", "taller"), (r"shorter", "shorter"),
    (r"\bleft\b", "left"), (r"\bright\b", "right"), (r"\btop\b|\bupper\b", "top"), (r"\bbottom\b|\blower\b", "bottom"),
    (r"next window|switch windows?|other window", "next"),
    (r"\bclose\b", "close"),
    (r"smaller|shrink|restore", "center"),
)  # fmt: skip
SYSTEM = _table(
    (r"\bunmute|sound (?:back )?on\b", "unmute"),
    (r"\bmute|silence|sound off|turn (?:the )?(?:sound|volume) off|no sound", "mute"),
    (r"(?:turn off|disable|exit|leave) dark|light (?:mode|theme)|\bgo light", "light"),
    (r"dark", "dark"),
    (r"screen ?shot|capture", "screenshot"),
    (r"\block\b", "lock"),
    (r"\bsleep|display off|turn off (?:the )?(?:display|screen|monitor)", "sleep"),
    (r"dim|(?:bright\w*|screen).*(?:down|lower|less)|(?:lower|less|reduce).*bright|darker", "brightness_down"),
    (r"bright", "brightness_up"),
    (r"loud(?!er)|too loud", "volume_down"),
    (r"louder|(?:volume|sound|it|up).*\bup\b|turn up|raise|increase|crank|can't hear|higher", "volume_up"),
    (r"quiet|down|lower|decrease|reduce|softer", "volume_down"),
)  # fmt: skip
MEDIA = _table(
    (r"next|skip|don't like|ahead", "next"),
    (r"previous|last|go back|back a", "previous"),
    (r"play|pause|resume|stop|continue|unpause|start|music", "playpause"),
)
SCROLL = _table(
    (r"\b(?:to|at)? ?(?:the )?(?:very )?top\b", "top"),
    (r"\bbottom\b|all the way down|\bend\b", "bottom"),
    (r"\bup\b|back up", "up"),
    (r"", "down"),
)
SHORTCUT = _table(
    (r"\bcopy", "copy"), (r"paste", "paste"), (r"\bcut\b", "cut"), (r"redo", "redo"), (r"undo|take that back|how it was", "undo"),
    (r"select (?:all|everything)", "select_all"), (r"\bsave", "save"),
    (r"(?:reopen|restore).*tab", "reopen_tab"), (r"new tab|open (?:a |another )?tab", "new_tab"), (r"clos\w+ .*tab", "close_tab"),
    (r"next tab", "next_tab"), (r"(?:previous|last) tab", "previous_tab"),
    (r"refresh|reload", "refresh"), (r"go back|\bback\b", "back"), (r"forward", "forward"), (r"new window", "new_window"),
    (r"new (?:document|file|note)", "new"), (r"\bfind\b", "find"), (r"\bprint", "print"), (r"zoom in", "zoom_in"), (r"zoom out", "zoom_out"),
    (r"\bdelete|backspace|erase", "delete"), (r"enter|return", "enter"), (r"escape", "escape"), (r"space", "space"), (r"\btab\b", "tab"),
    (r"\bbold", "bold"),
)  # fmt: skip


def lookup(table, text):
    return next((value for pattern, value in table if pattern.search(text)), None)


# Said exactly like this there is nothing to decide, so these skip the model.
EXACT = {}
for phrase, value in {
    "scroll down|page down": ("scroll", "down"), "scroll up|page up": ("scroll", "up"), "scroll to the top": ("scroll", "top"),
    "scroll to the bottom": ("scroll", "bottom"), "copy|copy that|copy this": ("shortcut", "copy"), "paste|paste that|paste it": ("shortcut", "paste"),
    "undo|undo that": ("shortcut", "undo"), "redo|redo that": ("shortcut", "redo"), "save|save it|save this": ("shortcut", "save"),
    "select all": ("shortcut", "select_all"), "new tab|open a new tab|open new tab": ("shortcut", "new_tab"),
    "close tab|close this tab|close the tab": ("shortcut", "close_tab"), "next tab": ("shortcut", "next_tab"), "previous tab": ("shortcut", "previous_tab"),
    "refresh|reload|refresh the page": ("shortcut", "refresh"), "press enter|hit enter|press return|hit return": ("shortcut", "enter"),
    "press escape": ("shortcut", "escape"), "press tab": ("shortcut", "tab"), "mute": ("system", "mute"), "unmute": ("system", "unmute"),
    "volume up|louder|turn it up": ("system", "volume_up"), "volume down|quieter|turn it down": ("system", "volume_down"),
    "dark mode": ("system", "dark"), "light mode": ("system", "light"), "take a screenshot|screenshot": ("system", "screenshot"),
    "play|pause|play music|pause the music": ("media", "playpause"), "next song|next track|skip": ("media", "next"),
    "previous song|previous track": ("media", "previous"), "maximize|maximise": ("window", "maximize"), "minimize|minimise": ("window", "minimize"),
    "zoom in": ("shortcut", "zoom_in"), "zoom out": ("shortcut", "zoom_out"), "go back": ("shortcut", "back"), "go forward": ("shortcut", "forward"),
    "full screen": ("window", "fullscreen"), "left half": ("window", "left"), "right half": ("window", "right"),
}.items():  # fmt: skip
    for p in phrase.split("|"):
        EXACT[p] = value


def exact(text):
    return EXACT.get(re.sub(r"[^\w' ]", "", text.lower()).strip())


YES = re.compile(r"^(?:yes|yeah|yep|yup|sure|confirm|confirmed|do it|go ahead|ok|okay|correct|please do)\b", re.I)
NO = re.compile(r"^(?:no|nope|cancel|stop|don't|do not|never ?mind|abort)\b", re.I)
DOUBT = re.compile(r"\b(?:no|not|don't|do not|never|wait|stop|cancel|hold on|later|unless|but)\b", re.I)


def answer(text):
    """True or False for a reply to a yes/no question, None when it is neither. Any doubt is not a yes."""
    said = re.sub(r"^\W+", "", text or "")
    if NO.match(said) or NO.match(clean(said)):
        return False
    if YES.match(said) or YES.match(clean(said)):
        return None if DOUBT.search(said) else True
    return None


# How Whisper writes the wake word. Only used in hands-free mode.
WAKE = re.compile(r"^\W*(?:(?:hey|ok|okay)\W+)?(?:computer|laya|leia|layla|leya)\b[\s,.!:]*", re.I)
STOP = re.compile(r"^(?:stop|cancel|abort|never ?mind|halt|forget it)$", re.I)
