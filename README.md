# LayaDive

Control your Mac by voice, entirely on your Mac. Say your wake-up phrase, then what you want,
as many times as you like, then your closing phrase.

It is a local take on OpenAI's Skydive. [Laya](https://huggingface.co/convaiinnovations/laya), a small
open decision model, picks the action. [Whisper](https://github.com/ggml-org/whisper.cpp) turns speech
into text. Nothing you say or have on screen is sent to any server.

## What you can say

| | |
|---|---|
| Apps and folders | "open Safari", "quit Notes", "open my downloads folder", "open the tax return 2025 folder" |
| Web | "go to GitHub", "search for the weather in Berlin", "find an article about pancakes and open it", "go to Amazon and search for a USB-C cable", "play a video about sourdough on YouTube" |
| Screen | "click Learn more", "scroll down a little", "type see you at six" |
| Any key | "press command shift T", "option left three times", "press F5" |
| Any click | "double click the report", "right click", "command click the first link", "press and hold Record" |
| Mouse | "go right", "go up 2.5 inches", "go left 1 inch and up half an inch", "go all the way down", "hover over Help", "drag the report to Archive", "grab it", "let go" |
| Text | "select the word hello", "delete the last word", "go to the end of the line", "new line" |
| Menus | "open the File menu", "choose Export from the File menu" |
| Gestures | "mission control", "show the desktop", "next desktop", "switch app", "zoom in" |
| Files | "new folder", "go up a folder", "move this file to the trash" (asks first) |
| Windows and tabs | "put this window on the left", "top right corner", "make it wider", "maximize", "new tab", "undo" |
| Mac | "volume 20 percent", "mute", "dark mode", "lock the screen", "next song" |
| Projects | "open the website project" (in VS Code) |
| Several at once | "open Safari and go to GitHub" |

**When something has no name**, say "show numbers" and then the number, or "right click 12". For a spot that isn't a
control at all, say "show grid", close in with numbers from 1 to 9, then "click", "right click" or "grab it".

**Folder names** needn't be exact: say "tax return 2025" for `tax_return-2025`. If two folders share a name, the one inside the
Finder window in front wins, then the one nearest the top. You can also say "the letters folder in old".

**Distances** are real inches on the screen, or centimetres or pixels if you say so. A number alone means inches up to 20
and pixels above that.

**"Go" moves the mouse, "scroll" moves the page.** "Go down" is one inch down, and "go all the way down" is the edge of the
screen. "Move mouse down" works too. "Go to the top" and "go to the bottom" still mean the page.

The aim is that anything you can do with the keyboard and trackpad can be said, except what could harm the Mac:
passwords, security settings, disks and macOS's own permission questions are off limits, and risky steps ask first.

Commands said plainly are understood at once. When LayaDive isn't sure, a small local language model rewords what you
said into commands it knows, which takes about a second more. Harmless steps, such as scrolling, opening or typing,
start as soon as the model has written them. If it would click, close or press Enter, or there are more than three steps,
you are shown what is left first.

After each action LayaDive looks at the screen again. An orange question mark means it did what you said but saw nothing
change, for example because the page was already at the end. It never repeats an action by itself.

You can pause in the middle: "type in…" waits a few seconds for the words.

Commands are in English.

## Install

You need an Apple silicon Mac with macOS 14 or later, Xcode, and [uv](https://docs.astral.sh/uv/).

    scripts/setup-mac.sh     # downloads about 2 GB, each file checked against a known checksum
    scripts/build-mac.sh     # builds, signs and installs ~/Applications/LayaDive.app
    open ~/Applications/LayaDive.app

1. Allow the permissions macOS asks for: Accessibility, Screen Recording, Microphone and Automation.
2. Record your two phrases. LayaDive asks for them on the first start and does nothing until it has both. Say each one
   three times: the **wake-up phrase** starts it taking commands, the **closing phrase** stops it.
   Change them later from the menu bar icon.
3. Optional: choose **Teach My Voice…** and read out six sentences. From then on it obeys only you.
   Switch that off and on with **Only Obey My Voice**. While it is off, it obeys anyone who says the phrase, videos included.

A free Apple Development certificate (Xcode > Settings > Accounts) keeps the permissions across rebuilds.

**Choosing phrases:** two to six ordinary words that you don't otherwise say, such as "good morning, computer" and
"that's all for now". Invented names are misheard more often. You can say the phrase and a command in one breath.
In a test with computer voices, 5% of phrases were missed, and "hey later we can go…" was once taken for "hey Laya".

**The microphone stays on** while the app runs and the screen is unlocked, so macOS shows its orange dot. What you say
is turned into text on your Mac and dropped unless it starts with your phrase. LayaDive also stops taking commands by
itself after five minutes without one. A pause of about half a second ends a command, and Esc cancels it.

If your default microphone is a Bluetooth headset, LayaDive uses the Mac's own microphone instead, so
your music keeps playing at full quality.

## Speed

Measured on an M2 MacBook Pro with 24 GB, from the end of the command to the action being done. Add about half a
second, which is how long LayaDive waits to be sure you have finished:

| | |
|---|---|
| Close an app, spoken | 0.23 s |
| Open an app, spoken | 0.2 to 0.5 s, longer when the app itself starts slowly |
| Click something in Chrome | 0.13 s once the words are known |
| Open a project in VS Code | 0.45 s once the words are known |

Turning speech into text adds about 0.1 to 0.15 s. The app uses about 1.2 GB of memory, and about 2 GB
more while the language model is loaded. It loads when you say the wake-up phrase and is unloaded after ten idle minutes.

## Settings

`~/Library/Application Support/LayaDive/config.json`, all optional:

    {"project_roots": ["/path/to/more/projects"], "editor": "Visual Studio Code", "writer_model": "qwen2.5:7b"}

`writer_model` is the language model for unclear commands and long goals. The default is [Ternary Bonsai 4B](https://huggingface.co/prism-ml/Ternary-Bonsai-2-4B-gguf),
built into the app. The name of any model installed with Ollama works too.

## How it is put together

- `core/` is the shared part, in Python: understanding commands, choosing actions, the voice check.
- `mac/` is the Mac part, in Swift: microphone, screen, permissions, asking you.
- `windows/` describes what a Windows part must provide. **It isn't built yet**, and nothing here has been run on Windows.
- `training/` fine-tunes Laya on spoken commands. `evals/` scores it, the language model, the phrases and whole commands.

The two parts talk over a private pipe using the short list of calls in `core/layadive/host.py`.

    vendor/python/cpython-3.12.*/bin/python3.12 -B -m unittest discover -s tests
    scripts/build-mac.sh --dev && python3 scripts/try.py "open calculator" "?"

A development build accepts commands from any program on your Mac. Run `scripts/build-mac.sh` again afterwards.

Read [docs/SECURITY.md](docs/SECURITY.md) before relying on it.
