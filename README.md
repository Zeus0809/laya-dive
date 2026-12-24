# LayaDive

Control your Mac by voice, entirely on your Mac. Hold **right ⌘**, say what you want, let go.

It is a local take on OpenAI's Skydive. [Laya](https://huggingface.co/convaiinnovations/laya), a small
open decision model, picks the action. [Whisper](https://github.com/ggml-org/whisper.cpp) turns speech
into text. Nothing you say or have on screen is sent to any server.

## What you can say

| | |
|---|---|
| Apps and folders | "open Safari", "quit Notes", "open my downloads folder" |
| Web | "go to GitHub", "search for the weather in Berlin" |
| Screen | "click Learn more", "scroll down", "type see you at six" |
| Windows and tabs | "put this window on the left", "maximize", "new tab", "undo" |
| Mac | "volume 20 percent", "mute", "dark mode", "lock the screen", "next song" |
| Code | "open the website project", "pull the latest changes", "switch to the login branch", "git status" |
| Pull requests | "review the latest pull request", "review pull request 12" |
| Several at once | "open the website project and then pull the latest changes" |

Longer goals are first split into steps by a local language model, and you are shown the steps before
anything happens. Reviews are saved as files and opened in VS Code. They are never posted.

Commands are in English.

## Install

You need an Apple silicon Mac with macOS 14 or later, Xcode, and [uv](https://docs.astral.sh/uv/).

    scripts/setup-mac.sh     # downloads about 800 MB, each file checked against a known checksum
    scripts/build-mac.sh     # builds, signs and installs ~/Applications/LayaDive.app
    open ~/Applications/LayaDive.app

1. Allow the permissions macOS asks for: Accessibility, Screen Recording, Microphone and Automation.
2. Choose **Teach My Voice…** from the menu bar icon and read out six phrases. From then on it obeys only you.
   Until you do this, it obeys anyone who holds the key.

A free Apple Development certificate (Xcode > Settings > Accounts) keeps the permissions across rebuilds.
Pull requests need the [GitHub CLI](https://cli.github.com), signed in. Reviews and long goals need
`ollama pull qwen2.5:7b`. Ollama itself doesn't have to be running.

**Hands-free mode** is off by default. Turn it on in the menu and start with "Computer, …". It keeps the
microphone on and works only once your voice is taught. Approving a question still needs the key.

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
| `git pull` / switch branch | 0.2 s / 0.1 s, plus the network |
| Review a small pull request | first feedback in 0.8 s, finished in 7.6 s |

Turning speech into text adds about 0.1 to 0.15 s. The app uses about 1.2 GB of memory, and about 5 GB
more while the review model is loaded. That model is unloaded after ten idle minutes.

## Settings

`~/Library/Application Support/LayaDive/config.json`, all optional:

    {"project_roots": ["/path/to/more/projects"], "editor": "Visual Studio Code", "writer_model": "qwen2.5:7b"}

## How it is put together

- `core/` is the shared part, in Python: understanding commands, choosing actions, Git, reviews, the voice check.
- `mac/` is the Mac part, in Swift: microphone, key, screen, permissions, asking you.
- `windows/` describes what a Windows part must provide. **It isn't built yet**, and nothing here has been run on Windows.
- `training/` fine-tunes Laya on spoken commands. `evals/` scores it.

The two parts talk over a private pipe using the short list of calls in `core/layadive/host.py`.

    vendor/python/cpython-3.12.*/bin/python3.12 -B -m unittest discover -s tests
    scripts/build-mac.sh --dev && python3 scripts/try.py "open calculator" "?"

A development build accepts commands from any program on your Mac. Run `scripts/build-mac.sh` again afterwards.

Read [docs/SECURITY.md](docs/SECURITY.md) before relying on it.
