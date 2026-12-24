"""Writes the synthetic commands Laya is fine-tuned on. Deterministic for a given seed.

    python training/make_data.py build/train.jsonl [--rows 1500]

Names are generic on purpose: nothing about the user's own machine goes into the model. Anything
in evals/intents.tsv is left out, so the eval never scores a sentence the model was trained on.
"""

import json
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "core"))
from layadive.intents import element_request, intent_request  # noqa: E402

APPS = """Safari|Chrome|Firefox|Slack|Discord|Spotify|Notes|Mail|Calendar|Messages|Photos|Music|Terminal|Finder|Zoom
|Microsoft Teams|Word|Excel|PowerPoint|Outlook|Notion|Figma|Preview|Reminders|Maps|WhatsApp|Signal|Docker|Xcode|Cursor
|VS Code|IntelliJ|TextEdit|System Settings|Activity Monitor|App Store|FaceTime|Photoshop|Obsidian|Steam|Blender|Keynote
|Pages|Numbers|Stickies|Voice Memos|Podcasts|Books|VLC|OBS|Postman|Clock|Weather|Telegram|Calculator""".replace("\n", "").split("|")
FOLDERS = """downloads|documents|desktop|pictures|movies|music|applications|home|projects|screenshots|invoices|recipes|trash
|work|photos from italy|taxes|school""".replace("\n", "").split("|")
SITES = """youtube|github|gmail|reddit|wikipedia|amazon|twitter|linkedin|netflix|google maps|hacker news|stack overflow
|the new york times|google drive|chat gpt|bbc.com|apple.com|ebay|facebook|instagram|google docs|figma.com|twitch""".replace("\n", "").split("|")
TOPICS = """pizza near me|the best running shoes|how to tie a tie|python list comprehension|flights to rome|train times
|who won the game last night|what time it is in tokyo|cheap hotels in paris|a banana bread recipe|the population of canada
|noise cancelling headphones|how tall is mount everest|the news|a good dentist|rust vs go|symptoms of a cold|movie times
|used bikes|the capital of peru|when does daylight saving start|swiftui layout guide""".replace("\n", "").split("|")
PROJECTS = """website|my app|the api|weather dashboard|todo app|blog|portfolio|chat bot|the backend|the frontend|game engine
|photo gallery|shop|mobile app|data pipeline|landing page|budget tracker|notes server""".replace("\n", "").split("|")
BRANCHES = "main|master|develop|feature login|the release branch|staging|fix header|my old branch".split("|")
BUTTONS = """send|submit|ok|cancel|sign in|log in|next|continue|save|search|settings|the menu|profile|add to cart|download
|the first link|the second result|the blue button|accept|close|share|reply|the search bar|more options|new message|edit
|the checkbox|inbox|compose|play|the third one|the plus icon|filter|the top link|done|back|learn more|the dropdown""".replace("\n", "").split("|")
TEXTS = """hello there|see you tomorrow|thanks for your help|i will be ten minutes late|happy birthday|meeting at three
|please find attached the report|dear sir or madam|yes that works for me|to be or not to be|my address is main street five
|let us talk on monday|sounds good|function add a b|buy milk and eggs|open the door|close enough|i love it""".replace("\n", "").split("|")
NUMS = "ten|twenty|25|forty|50|sixty|75|eighty|full|half|a third".split("|")
PEOPLE = "anna|tom|my boss|sarah|mum|the team|david|lena".split("|")

T = {
    "open_app": """open {a}|launch {a}|start {a}|start up {a}|open up {a}|switch to {a}|go to {a}|bring up {a}|show me {a}|run {a}
|i want to use {a}|i need {a}|jump to {a}|get {a} open|pull up {a}|open the {a} app|focus {a}|give me {a}|back to {a}|can i have {a}
|let's use {a}|bring {a} to the front|boot up {a}|get me into {a}|go back to {a}|swap to {a}|{a}""",
    "quit_app": """quit {a}|close {a}|exit {a}|kill {a}|shut {a}|shut {a} down|close down {a}|stop {a}|end {a}|i'm done with {a}
|turn off {a}|get {a} out of here|close the {a} app|leave {a}|terminate {a}|close out of {a}|i don't need {a} anymore|kill off {a}
|force quit {a}|make {a} go away|close {a} please|we can close {a}""",
    "open_folder": """open {f}|open my {f} folder|open the {f} folder|show {f}|show me my {f}|go to my {f}|what's in my {f}|open {f} in finder
|let me see the {f} folder|take me to {f}|browse my {f}|show the files in {f}|find my {f} folder|pull up my {f} folder|bring up the {f} folder
|jump to my {f} folder|let me look at my {f}|where are my {f}""",
    "open_website": """go to {s}|open {s}|take me to {s}|visit {s}|show me {s}|open the {s} website|load {s}|navigate to {s}|bring up {s}|browse to {s}
|go on {s}|let's go to {s}|open {s} in the browser|i want to check {s}|open {s} in chrome|get me to {s}|go over to {s}|jump on {s}""",
    "web_search": """search for {t}|google {t}|look up {t}|search the web for {t}|find {t} online|search {t}|find out {t}|look for {t} on google
|can you google {t}|do a search for {t}|web search {t}|look up {t} online|find me {t}|search google for {t}|i want to know {t}|check {t} online
|see what you can find about {t}|find information on {t}""",
    "window": """move this window to the left|move the window right|left half|right half|maximize|maximize the window|make it fill the screen
|full screen|make it full screen|exit full screen|minimise the window|hide this window|center the window|put the window in the middle
|close this window|close the window|window to the left|make the window bigger|make this window smaller|snap left|tile it right
|put it on the right side of the screen|send this window to the left side|top half|bottom half|next window|switch windows|restore the window
|let the window take the whole screen|window on the right please|shrink this window|move it to the other half|expand this window
|use the left half of the screen|tuck this window away|get this window out of the way|enlarge the window|put this one on the left""",
    "system": """volume up|volume down|turn it up|turn the volume down|louder|quieter|mute|unmute|make it quieter|set volume to {n}|volume {n}
|turn up the sound|turn the sound off|dark mode|light mode|turn on dark mode|turn off dark mode|go dark|make everything dark|lock the screen
|lock my mac|lock the computer|sleep|put the mac to sleep|turn off the display|take a screenshot|screenshot|grab a screenshot of this
|brightness up|make the screen brighter|dim the screen|lower the volume|raise the volume|a bit louder please|too loud|i can't hear it
|silence|switch to light mode|change to the dark theme|capture the screen|sound off|sound on|set the sound to {n} percent|crank it up""",
    "media": """play|pause|play music|pause the song|stop the music|next song|next track|previous song|skip|skip this one|go back a song
|play the next one|resume|resume the music|keep playing|play it again|stop playing|continue the music|play some music|last track
|unpause|pause it|pause the video|play the video|next one please|skip ahead|i don't like this song|start the music""",
    "click": """click {b}|click on {b}|press {b}|tap {b}|press the {b} button|click the {b} button|hit {b}|select {b}|choose {b}|push {b}
|pick {b}|tap on the {b} button|click the {b} link|go into {b}|hit the {b} link|can you click {b}|open the {b} menu|tick {b}|use the {b} button
|check {b}|activate {b}""",
    "type_text": """type {x}|write {x}|enter {x}|type out {x}|write down {x}|type in {x}|put in {x}|dictate {x}|insert {x}|type the words {x}
|write the following {x}|please type {x}|fill in {x}|enter the text {x}|can you write {x}|put {x} in here|say {x} in the text box""",
    "scroll": """scroll down|scroll up|page down|page up|go down|go up|scroll to the bottom|scroll to the top|keep scrolling|scroll a bit more
|further down|move down the page|top of the page|bottom of the page|scroll|scroll down a lot|down a little|up a bit|show me what's below
|go to the end of the page|back to the top|a little further down|scroll halfway down|go all the way down""",
    "shortcut": """copy|copy this|paste|paste that|cut this|undo|undo it|redo|redo that|save|save this|save it|select all|select everything
|new tab|open new tab|close tab|close this tab|next tab|previous tab|reopen the last tab|refresh|refresh the page|reload|go back|go forward
|new window|find on this page|print this|zoom in|zoom out|delete that|press enter|press escape|hit return|hit the space bar|press tab
|copy the selection|take that back|reload this page|save my work|put it back how it was|new document|bold this|press command s""",
    "open_project": """open the {p} project|open {p} in vs code|open {p} in the editor|open my {p} code|load the {p} project|open the {p} repo|open {p} in code
|bring up the {p} project|let's work on {p}|open the {p} codebase|switch to the {p} project|start working on {p}|open the {p} repository
|show me the code for {p}|open {p} in cursor|i want to code on {p}|pull up the {p} repo in vs code|get the {p} project open""",
    "git": """pull|git pull|pull the latest changes|fetch all branches|fetch|git fetch|git status|what's the git status|which branch is this
|checkout {g}|switch to branch {g}|switch to the {g} branch|check out {g}|pull from remote|update the repo|sync with origin|get the latest code
|list the branches|show me the branches|what changed in the repo|any uncommitted changes|go to branch {g}|pull {g}|show the last commits
|show recent commits|bring the branch up to date|download the remote branches|are there new commits|what have i changed|update my branch from remote""",
    "review_pr": """review the pr|review the pull request|review pr {k}|review pull request number {k}|check the latest pr|look at the open pull request
|summarise pull request {k}|what's in the pull request|tell me about pr {k}|go over the pull request|code review pr {k}|do a code review
|is pr {k} ready to merge|give me a review of the newest pr|find bugs in the pull request|explain the changes in pr {k}|read through pull request {k}
|any problems with the open pr|list the open pull requests|show me the open prs|what do you think of the latest pull request""",
    "task": """find {t} and send it to {w}|send {w} a message saying {x}|message {w} that {x}|email {w} about {t}|book a table for two tonight
|plan my trip and put it in my calendar|add a meeting with {w} tomorrow at three|reply to {w} saying {x}|set up a new note with my shopping list
|download the newest invoice and rename it|compare prices for {t} and pick the cheapest|create an event for friday called {t}
|clean up my downloads folder by file type|write an email to {w} and say {x}|find the last file {w} sent me and open it
|order {t} for me|fill out this form with my details|make a presentation about {t}|remind me to call {w} at five|text {w} {x}
|collect the numbers from this page into a spreadsheet|find a video about {t} and play it|start a zoom call and invite {w}""",
    "none": """i had a nice day|what a lovely morning|she told me about it yesterday|okay cool|thank you|thanks|never mind|hmm let me think
|that's funny|i don't know|yeah i agree|we went to the beach last weekend|are you coming to dinner|he said it was fine|sorry i was on the phone
|the food was really good|good morning|how are you|see you later|i'm so tired|no way|um|uh so anyway|i think we should wait|you know what i mean
|did you see the match|my sister is visiting next week|it will rain later|that's what i told him|let's talk about it at lunch|hello|bye|right
|he opened the window because it was hot|we closed the shop early|i clicked with her right away|the train was late again|what did she say
|i was going to say something|can you hear me mum|the kids are at school|{w} is late again|{w} said {x}|i told {w} that {x}|i saw {w} yesterday
|they moved to a bigger house|that project took forever|i sent the letter last week|the music at the party was great|it was too loud in there
|do you want some coffee|no i meant the other one|oh wow|sounds like a plan|let me call you back|i forgot my keys|he runs every morning""",
}
PRE = ["", "", "", "", "", "please ", "can you ", "could you ", "hey ", "okay ", "now ", "um ", "just ", "and "]
POST = ["", "", "", "", "", "", " please", " for me", " now", " thanks"]
LABELS = """Send|Submit|OK|Cancel|Sign in|Log in|Next|Continue|Save|Search|Settings|Menu|Profile|Add to cart|Download|Accept all|Close|Share
|Reply|More options|New message|Edit|Inbox|Compose|Play|Filter|Done|Back|Learn more|Home|Issues|Pull requests|Actions|Wiki|Insights|Code
|Sent|Drafts|Spam|Archive|Delete|Forward|Mark as read|Notifications|Help|About|Contact|Pricing|Docs|Blog|Careers|Privacy|Terms|Sign up
|Forgot password|Remember me|Upload|Export|Import|Print|Rename|Duplicate|Move to trash|Zoom in|Zoom out|Full screen|Mute|Unmute|Subscribe
|Follow|Like|Comment|Attach file|Insert image|Bold|Italic|Add event|Today|Week|Month|Trending|Library|History|Preferences|Account""".replace("\n", "").split("|")


def fill(rng, s):
    return s.format_map(
        {
            "a": rng.choice(APPS), "f": rng.choice(FOLDERS), "s": rng.choice(SITES), "t": rng.choice(TOPICS), "p": rng.choice(PROJECTS),
            "g": rng.choice(BRANCHES), "b": rng.choice(BUTTONS), "x": rng.choice(TEXTS), "n": rng.choice(NUMS), "w": rng.choice(PEOPLE),
            "k": rng.choice("3|12|45|7|101|two|five|nineteen".split("|")),
        }
    )


def dress(rng, s, plain):
    """Speech-to-text output: sometimes cased and punctuated, sometimes not."""
    if not plain:
        s = rng.choice(PRE) + s + rng.choice(POST)
    if rng.random() < 0.6:
        return s.lower()
    s = s[0].upper() + s[1:]
    return s + rng.choice([".", ".", "?", ""])


def norm(s):
    return s.lower().strip(" .?!")


def main():
    out = Path(sys.argv[1])
    rows = int(sys.argv[sys.argv.index("--rows") + 1]) if "--rows" in sys.argv else 1500
    rng = random.Random(7)
    held_out = {norm(line.split("\t")[1]) for line in (ROOT / "evals/intents.tsv").read_text().splitlines()}
    items, seen = [], set()
    per = int(rows * 0.8) // len(T)
    for intent, block in T.items():
        templates = block.replace("\n", "").split("|")
        want, tries = per * 2 if intent == "none" else per, 0
        got = 0
        while got < want and tries < 5000:
            text = dress(rng, fill(rng, templates[tries % len(templates)]), plain=intent == "none")
            tries += 1
            if norm(text) in seen or norm(text) in held_out:
                continue
            seen.add(norm(text))
            req = intent_request(text)
            items.append({"state": req["state"], "questions": req["questions"], "gold": {"intent": {"probabilities": {intent: 1.0}}}})
            got += 1
    verbs = ["click {}", "click on {}", "press {}", "press the {} button", "tap {}", "hit {}", "open {}", "select {}", "choose {}", "the {} button", "go to {}"]
    while len(items) < rows:
        labels = rng.sample(LABELS, rng.randint(3, 10))
        gold = rng.randrange(len(labels))
        said = labels[gold].lower()
        words = said.split()
        if len(words) > 1 and rng.random() < 0.3:
            said = rng.choice(words)
            if sum(said in w.lower().split() for w in labels) > 1:
                continue
        req = element_request(dress(rng, rng.choice(verbs).format(said), False), {str(i + 1): v for i, v in enumerate(labels)})
        items.append({"state": req["state"], "questions": req["questions"], "gold": {"item": {"probabilities": {str(gold + 1): 1.0}}}})
    rng.shuffle(items)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("".join(json.dumps(i) + "\n" for i in items))
    print(len(items), "rows ->", out)


main()
