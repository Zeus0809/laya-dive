"""Where things live, per operating system, and the user's settings."""

import json
import os
import sys
from pathlib import Path


def data_dir():
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData/Local"))
    elif sys.platform == "darwin":
        base = Path.home() / "Library/Application Support"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share"))
    d = base / "LayaDive"
    d.mkdir(parents=True, exist_ok=True)
    if os.name == "posix":
        os.chmod(d, 0o700)  # nobody else's business
    return d


DEFAULTS = {
    "project_roots": [],  # extra folders to look for projects in
    "editor": "Visual Studio Code",
    "speech_model": "ggml-base.en.bin",
    "writer_model": "Ternary-Bonsai-2-4B-Q2_0.gguf",  # splits up long goals; the name of an installed Ollama model works too
    "speak_replies": True,
}


class Config(dict):
    def __init__(self):
        super().__init__(DEFAULTS)
        self.dir = data_dir()
        self.path = self.dir / "config.json"
        try:
            stored = json.loads(self.path.read_text())
            self.update({k: v for k, v in stored.items() if k in DEFAULTS})
        except (OSError, ValueError):
            pass

    def save(self):
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self, indent=2))
        os.replace(tmp, self.path)
