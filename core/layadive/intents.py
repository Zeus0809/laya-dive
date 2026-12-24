"""The commands LayaDive understands, worded exactly as Laya was fine-tuned on them.

Changing a key, a description or QUESTION means retraining (see training/README.md).
"""

INTENTS = {
    "open_app": "open an application",
    "quit_app": "quit an application",
    "open_folder": "open a folder",
    "open_website": "go to a website",
    "web_search": "search the web",
    "window": "move or resize the window",
    "system": "volume, dark mode, lock screen",
    "media": "music playback",
    "click": "click something on screen",
    "type_text": "type text",
    "scroll": "scroll the page",
    "shortcut": "copy, paste, undo, save, tabs",
    "open_project": "open a code project",
    "git": "git branches and updates",
    "review_pr": "review a pull request",
    "task": "a longer goal with several steps",
    "none": "not a command",
}
QUESTION = "Which kind of computer command did the user say?"
ELEMENT_QUESTION = "Which item on the screen does the user mean?"


def intent_request(text):
    return {
        "state": {"user_said": text},
        "questions": {"intent": {"type": "choice", "instructions": QUESTION, "criteria": INTENTS}},
    }


def element_request(text, labels):
    """`labels` maps an option key ("1", "2", ...) to what that control says on screen."""
    return {
        "state": {"user_said": text},
        "questions": {"item": {"type": "choice", "instructions": ELEMENT_QUESTION, "criteria": labels}},
    }
