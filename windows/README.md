# Windows host (not built yet)

The shared core in `core/` already runs on Windows as far as its own code goes: it has no macOS
calls, picks its data folder per system, and starts `llama-server.exe` / `whisper-server.exe`.
None of that has been tested on Windows. What is missing is the host, the program that owns the
microphone, the tray icon and the screen.

A host starts the core and answers the calls listed in `core/layadive/host.py`:

    python -I -B core/run.py <engines folder> <models folder>

It sends and receives JSON lines on the core's stdin and stdout. `mac/Sources` is the reference.

| Call | macOS uses | Likely Windows equivalent |
|---|---|---|
| `elements`, `press`, `window` | Accessibility API | UI Automation |
| `look` | Accessibility API; compares what is in front before and after an action | UI Automation |
| `type_text`, `shortcut`, `keys`, `media` | CGEvent | SendInput; `shortcut` names use Windows' own keys |
| `pointer`, `move`, `drag`, `scroll` | CGEvent | SendInput |
| `overlay` | a transparent panel | a layered, click-through window |
| `menu`, `select_text` | Accessibility API | UI Automation (ExpandCollapse, TextPattern) |
| `list_apps`, `open_app` | app bundles, NSWorkspace | Start menu entries, ShellExecute |
| `quit_app` | terminate request | WM_CLOSE, never TerminateProcess |
| `system` | CoreAudio, System Events | Core Audio (IAudioEndpointVolume), registry theme key |
| `vault_get`, `vault_set` | Keychain | DPAPI / Credential Manager |

Rules a host must keep, because the core relies on them:

- check every argument again and refuse any call not in the list
- ask the user before pressing a control whose label matches the risky words
- refuse the places listed under "Never" in `docs/SECURITY.md`, and their Windows counterparts (Credential Manager, UAC, Windows Security, Disk Management)
- never let a click or key press answer the host's own question
- do nothing while the screen is locked, and save a voice (`vault_set`) only after a lesson, with Windows Hello if one is already known
- send `{"event": "voice_check", "on": false}` only if the user turned the voice check off, with Windows Hello
- ignore its own key presses when watching for Escape
- keep the microphone open while the screen is unlocked, cut the sound into phrases (`mac/Sources/Mic.swift`) and send each as `speech`; on lock, close it and send `sleep`
- on the status `setup`, record the missing phrases and send each as `phrase`; save them (`vault_set`) only then

In the core, `peer.py` must check with `GetExtendedTcpTable` that a model server's port belongs to our child process. Until then that check passes everything on Windows.
- accept a spoken yes only from speech that began after the question appeared, by the `n` sent with it
- strip line breaks from typed text, and never type into a password field

`awlevin/typesafe-computer-use` has an experimental Windows adapter worth reading first.
