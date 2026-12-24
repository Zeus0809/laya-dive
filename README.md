# LayaDive

Control your Mac by voice, entirely on your Mac. Hold **right ⌘**, say what you want, let go.

It is a local take on OpenAI's Skydive. [Laya](https://huggingface.co/convaiinnovations/laya), a small
open decision model, picks the action. [Whisper](https://github.com/ggml-org/whisper.cpp) turns speech
into text. Nothing you say or have on screen is sent to any server.

## What you can say

| | |
|---|---|
| Apps and folders | "open Safari", "quit Notes", "open my downloads folder" |
| Web | "go to GitHub", "search for the weather in Berlin", "find an article about pancakes and open it", "go to Amazon and search for a USB-C cable", "play a video about sourdough on YouTube" |
| Screen | "click Learn more", "scroll down a little", "type see you at six" |
| Any key | "press command shift T", "option left three times", "press F5" |
| Any click | "double click the report", "right click", "command click the first link", "press and hold Record" |
| Mouse | "hover over Help", "drag the report to Archive", "move the mouse left 50", "grab it", "let go" |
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

The aim is that anything you can do with the keyboard and trackpad can be said, except what could harm the Mac:
passwords, security settings, disks and macOS's own permission questions are off limits, and risky steps ask first.

Longer goals are first split into steps by a local language model, and you are shown the steps before
anything happens.

Commands are in English.

## Install

You need an Apple silicon Mac with macOS 14 or later, Xcode, and [uv](https://docs.astral.sh/uv/).

    scripts/setup-mac.sh     # downloads about 2 GB, each file checked against a known checksum
    scripts/build-mac.sh     # builds, signs and installs ~/Applications/LayaDive.app
    open ~/Applications/LayaDive.app

1. Allow the permissions macOS asks for: Accessibility, Screen Recording, Microphone and Automation.
2. Optional: choose **Teach My Voice…** from the menu bar icon and read out six phrases. From then on it obeys only you.
   Switch that off and on with **Only Obey My Voice**. While it is off, it obeys anyone who holds the key.

A free Apple Development certificate (Xcode > Settings > Accounts) keeps the permissions across rebuilds.

**Hands-free mode** is off by default. Turn it on in the menu and start with "Computer, …". It keeps the
microphone on and works only while **Only Obey My Voice** is on. Approving a question still needs the key.

If your default microphone is a Bluetooth headset, LayaDive uses the Mac's own microphone instead, so
your music keeps playing at full quality.

## Speed

Measured on an M2 MacBook Pro with 24 GB, from releasing the key to the action being done:

| | |
|---|---|
| Close an app, spoken | 0.23 s |
| Open an app, spoken | 0.2 to 0.5 s, longer when the app itself starts slowly |
| Click something in Chrome | 0.13 s once the words are known |
| Open a project in VS Code | 0.45 s once the words are known |

Turning speech into text adds about 0.1 to 0.15 s. The app uses about 1.2 GB of memory, and about 2 GB
more while the planning model is loaded. That model is unloaded after ten idle minutes.

## Settings

`~/Library/Application Support/LayaDive/config.json`, all optional:

    {"project_roots": ["/path/to/more/projects"], "editor": "Visual Studio Code", "writer_model": "qwen2.5:7b"}

`writer_model` splits up long goals. The default is [Ternary Bonsai 4B](https://huggingface.co/prism-ml/Ternary-Bonsai-2-4B-gguf),
built into the app. The name of any model installed with Ollama works too.

## How it is put together

- `core/` is the shared part, in Python: understanding commands, choosing actions, the voice check.
- `mac/` is the Mac part, in Swift: microphone, key, screen, permissions, asking you.
- `windows/` describes what a Windows part must provide. **It isn't built yet**, and nothing here has been run on Windows.
- `training/` fine-tunes Laya on spoken commands. `evals/` scores it and the planning model.

The two parts talk over a private pipe using the short list of calls in `core/layadive/host.py`.

    vendor/python/cpython-3.12.*/bin/python3.12 -B -m unittest discover -s tests
    scripts/build-mac.sh --dev && python3 scripts/try.py "open calculator" "?"

A development build accepts commands from any program on your Mac. Run `scripts/build-mac.sh` again afterwards.

Read [docs/SECURITY.md](docs/SECURITY.md) before relying on it.
