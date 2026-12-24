# Security

LayaDive can click, type and open things as you. This is what stops others from using that, and what doesn't.

## Protections

**Who can command it**
- The normal build takes commands only from the microphone, and only between your wake-up phrase and your closing phrase. Until you have recorded both it obeys nothing. It has no network port, socket or script interface for commands.
- The voice check is optional. While **Only Obey My Voice** is on, every command is compared with the voice you taught, and a failed or broken check means no. Turning it off needs Touch ID or your Mac password, and no settings file can do it. While it is off, anyone who says the wake-up phrase near your unlocked Mac can give commands, and so can a video.
- The check is a filter, not a lock. It is lenient, because short commands say little about a voice: in a test with computer voices it refused 6% of the right voice's commands and let 13% of other voices' through.
- Teaching a new voice over an old one needs Touch ID or your Mac password. The Mac part checks this itself, so the core can't save a voice without a lesson.
- While the Mac is locked the microphone is off and nothing is done. After unlocking, the wake-up phrase is needed again. It also is after five minutes without a command.
- The microphone is on whenever the app runs and the Mac is unlocked. Sound is turned into text on this Mac and dropped unless it starts with the wake-up phrase. Neither is written to disk or sent anywhere. Anyone may say the closing phrase.
- The voice profile is 512 numbers in your login keychain. Your two phrases are kept there too, as text. Recordings are never written to disk.

**What it can do**
- The core can ask the Mac part only for the fixed calls in `core/layadive/host.py`. The Mac part checks every argument again.
- It can press any key and click anywhere, so the Mac part decides what is allowed, whatever the core or a model asks for (`mac/Sources/Guard.swift`):
  - **Never:** Passwords, Keychain Access and common password managers, Disk Utility, installers, macOS's own password and permission windows, the privacy, security, login, network, sharing and account pages of System Settings, and LayaDive's own questions.
  - **Asks first:** Return in a terminal, pasting several lines into one, moving files to the Trash or emptying it, logging out, and Return or Space when the button it would press sounds risky.
- It asks before pressing anything labelled like send, delete, buy, pay, post, merge or sign out. A language model rewords commands that aren't clear. Up to three harmless steps, such as opening an app, searching, scrolling or typing, start as soon as they are written. At the first step that isn't harmless, or the fourth, LayaDive stops, shows you everything that is left and waits for a yes. If what you said didn't sound like a command, it asks before the first step. It never adds a click or Enter without asking. Anyone may say no. A yes needs a click or your voice, begun after the question appeared, and a hedged answer isn't a yes. Until you answer, it can't click or press anything. If something else has come to the front by then, it does nothing.
- It never types into password fields and strips line breaks from dictated text, so text can't submit itself.
- It runs no shell, Git or other command-line tools for you.
- After an action, LayaDive looks at the front window again to see whether anything changed. Text in the field you are editing is turned into a scrambled number first, and only that is compared. A password field isn't read at all.
- To find a folder by name it lists the names of the folders in your home folder, except Library, hidden ones and those inside apps. The list stays in memory and the language model never sees it. The local speech model is given a few of the names when it has to listen again.
- Text on screen is never treated as an instruction: the language model sees only what you said, the names of your apps and which one is in front.

**The app itself**
- Its code, Python, engines and models are sealed by the app's signature. It checks the seal at every start and refuses to run if a file was changed, added or removed.
- The hardened runtime stops other programs from loading code into it.
- The model servers listen only on this Mac, on random ports, with a new random key (or, for Whisper, a random address) each launch. Every connection is checked to end at LayaDive's own server, because another program can listen on the same port and make up what you "said".
- `scripts/setup-mac.sh` checks every model, engine and Python package that goes into the app against a pinned SHA-256 and deletes any that differ. The model files hold weights, not Python code. Three things are not pinned here: Python itself, which `uv` checks against its own list, `cmake`, which only builds Whisper, and the extra packages for training.

## What it doesn't protect against

- **Recordings and voice clones.** The voice check tells people apart. It can't tell you from a good copy of you. The wake-up phrase is not a password either: anyone near you hears it. Say the closing phrase, or quit LayaDive, around calls and visitors.
- **Similar voices and very short words.** Some get through, and your own short words are sometimes refused.
- **Malware already running as you.** It could replace the app, read your files or edit the settings file without needing LayaDive. macOS ties the permissions to the app's signature, so a replaced app has to ask for them again.
- **Labels that hide what a button does.** The question before risky clicks, and the block on System Settings pages, go by the text on screen, in English. A delete button labelled "OK" isn't caught.
- **Flaws in the parts it is built from**, such as llama.cpp, whisper.cpp and macOS itself. Pinned versions also mean security fixes arrive only when the pins are updated.
- **Development builds.** They accept commands from any program running as you and keep logs. Never leave one installed.

## Turning it off

Quit it from the menu bar. To remove its access, delete `~/Applications/LayaDive.app` and its entries in
System Settings > Privacy & Security.
