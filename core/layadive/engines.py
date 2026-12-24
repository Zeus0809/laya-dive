"""The local model servers: Laya (decisions), Whisper (speech) and a writer (planning).

Each is a child process on 127.0.0.1 with a random port. The llama.cpp ones also get a random key
per launch, because a web page in the user's browser can reach localhost. Each connection is checked
to end at our own child process (peer.py). Nothing leaves the machine.
"""

import http.client
import json
import os
import re
import secrets
import socket
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

from . import peer

EXE = ".exe" if sys.platform == "win32" else ""


class EngineError(Exception):
    pass


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Server:
    """A model server that starts once, stays loaded, and dies with us."""

    def __init__(self, name, build_args, log_dir=None, key=True):
        self.name, self.build_args, self.log_dir = name, build_args, log_dir
        self.key = secrets.token_urlsafe(24) if key else None
        self.prefix = "" if key else "/" + secrets.token_urlsafe(24)  # whisper-server has no key, so its address is the secret
        self.proc = self.port = None
        self.lock = threading.RLock()
        self.local = threading.local()

    def start(self, wait=60.0):
        with self.lock:
            if self.proc and self.proc.poll() is None:
                return self
            self.port = free_port()
            args = self.build_args(self.port)
            env = {k: v for k, v in os.environ.items() if k in ("HOME", "PATH", "TMPDIR", "TEMP", "TMP", "SYSTEMROOT", "LOCALAPPDATA")}
            if self.key:
                env["LLAMA_API_KEY"] = self.key  # not on the command line, where `ps` shows it
            log = open(self.log_dir / f"{self.name}.log", "wb") if self.log_dir else subprocess.DEVNULL
            self.proc = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=log, stderr=log, env=env, cwd=str(Path(args[0]).parent))
            deadline = time.monotonic() + wait
            while time.monotonic() < deadline:
                if self.proc.poll() is not None:
                    raise EngineError(f"{self.name} stopped while starting")
                try:
                    status, _ = self._request("GET", "/health" if self.key else "/", None, {}, 2)
                    if status == 200:
                        return self
                except OSError:
                    pass
                except EngineError:
                    self.stop()
                    raise
                time.sleep(0.1)
            self.stop()
            raise EngineError(f"{self.name} did not start")

    def stop(self):
        with self.lock:
            if self.proc and self.proc.poll() is None:
                self.proc.terminate()
                try:
                    self.proc.wait(5)
                except subprocess.TimeoutExpired:
                    self.proc.kill()
            self.proc = None

    def _connect(self, timeout):
        # One kept-open connection per thread: a new one costs more than the parsing does.
        conn = getattr(self.local, "conn", None)
        if conn is None or getattr(self.local, "port", None) != self.port:
            conn = self.local.conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=timeout)
            self.local.port = self.port
        if conn.sock is None:
            conn.connect()  # before anything is sent, the key included
            if not self.proc or not peer.is_child(self.proc.pid, conn.sock):
                conn.close()
                self.local.conn = None
                raise EngineError(f"Another program is answering in place of {self.name}, so I stopped")
        if conn.sock:
            conn.sock.settimeout(timeout)
        return conn

    def _request(self, method, path, body, headers, timeout):
        conn = self._connect(timeout)
        if self.key:
            headers = {**headers, "Authorization": f"Bearer {self.key}"}
        try:
            conn.request(method, self.prefix + path, body, headers)
            r = conn.getresponse()
            return r.status, r.read()
        except (OSError, http.client.HTTPException) as e:
            conn.close()
            self.local.conn = None
            raise e if isinstance(e, OSError) else OSError(str(e)) from e

    def post(self, path, body, content_type="application/json", timeout=30.0):
        if not isinstance(body, bytes):
            body = json.dumps(body).encode()
        self.start()
        for attempt in (0, 1):
            try:
                status, data = self._request("POST", path, body, {"Content-Type": content_type}, timeout)
                break
            except TimeoutError:
                raise EngineError(f"{self.name} took too long") from None
            except OSError:
                if attempt:
                    raise EngineError(f"{self.name} is not answering") from None
        if status != 200:
            raise EngineError(f"{self.name} answered {status}: {data[:200].decode(errors='replace')}")
        return json.loads(data)

    def stream(self, path, body, timeout=30.0):
        """Yields the pieces of an answer as they are written. Closing the generator makes the server stop writing."""
        self.start()
        body, conn = json.dumps({**body, "stream": True}).encode(), None
        try:
            for attempt in (0, 1):
                try:
                    conn = self._connect(timeout)
                    conn.request("POST", self.prefix + path, body, {"Content-Type": "application/json", "Authorization": f"Bearer {self.key}"})
                    r = conn.getresponse()
                    break
                except (OSError, http.client.HTTPException):
                    if conn:
                        conn.close()
                    self.local.conn = None
                    if attempt:
                        raise
            if r.status != 200:
                raise EngineError(f"{self.name} answered {r.status}: {r.read(200).decode(errors='replace')}")
            for line in r:
                line = line.strip()
                if line == b"data: [DONE]":
                    break
                if line.startswith(b"data: "):
                    choice = (json.loads(line[6:]).get("choices") or [{}])[0]
                    if piece := (choice.get("delta") or {}).get("content"):
                        yield piece
        except (OSError, ValueError, http.client.HTTPException) as e:
            raise EngineError(f"{self.name} stopped answering") from e
        finally:
            if conn:
                conn.close()
            self.local.conn = None


class Engines:
    def __init__(self, engine_dir, model_dir, config, log_dir=None):
        self.engine_dir, self.model_dir, self.config = Path(engine_dir), Path(model_dir), config
        tuned = self.model_dir / "laya-dive-q8.gguf"
        self.laya_model = tuned if tuned.exists() else self.model_dir / "Laya-Q8_0.gguf"
        self.laya = Server("laya", self._laya_args, log_dir)
        self.whisper = Server("whisper", self._whisper_args, log_dir, key=False)
        self.writer = Server("writer", self._writer_args, log_dir)
        self.writer_used = 0.0

    def _llama(self, port):
        return [str(self.engine_dir / f"llama-server{EXE}"), "--host", "127.0.0.1", "--port", str(port), "-ngl", "99", "--offline", "--no-ui"]

    def _laya_args(self, port):
        return [*self._llama(port), "-m", str(self.laya_model), "-ub", "2048", "-b", "2048"]

    def _whisper_args(self, port):
        model = self.model_dir / Path(self.config["speech_model"]).name
        return [str(self.engine_dir / f"whisper-server{EXE}"), "-m", str(model), "--host", "127.0.0.1", "--port", str(port), "-t", "4", "-nt", "--request-path", self.whisper.prefix]

    def _writer_args(self, port):
        # Without --cache-ram 0 the server keeps up to 8 GB of earlier prompts.
        return [*self._llama(port), "-m", str(self.writer_path()), "-c", "16384", "-np", "1", "--cache-ram", "0"]

    def writer_path(self):
        """A file in the models folder, or the name of a model installed with Ollama."""
        name = self.config["writer_model"]
        return self.model_dir / Path(name).name if name.endswith(".gguf") else ollama_model(name)

    def warm(self):
        """Loads the two models every command needs, side by side, and runs each once."""
        errors = []

        def go(f):
            try:
                f()
            except Exception as e:  # reported by the caller as one message
                errors.append(str(e))

        threads = [threading.Thread(target=go, args=(f,)) for f in (self._warm_laya, self._warm_whisper)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        if errors:
            raise EngineError("; ".join(errors))

    def _warm_laya(self):
        from .intents import intent_request

        self.decide(intent_request("open safari"))

    def _warm_whisper(self):
        import io
        import wave

        buf = io.BytesIO()
        with wave.open(buf, "wb") as w:
            w.setparams((1, 2, 16000, 0, "NONE", ""))
            w.writeframes(b"\0\0" * 16000)
        self.transcribe(buf.getvalue())

    def decide(self, request):
        """One Laya call: {question: {choice: probability, ...}} best first."""
        answers = self.laya.post("/v1/systemone", request, timeout=10)["answers"]
        return {k: dict(sorted(a["probabilities"].items(), key=lambda kv: -kv[1])) for k, a in answers.items()}

    def transcribe(self, wav, hint=""):
        b = uuid.uuid4().hex
        parts = [f'--{b}\r\nContent-Disposition: form-data; name="file"; filename="a.wav"\r\nContent-Type: audio/wav\r\n\r\n'.encode() + wav + b"\r\n"]
        for name, value in (("response_format", "json"), ("temperature", "0"), ("prompt", hint)):
            if value:
                parts.append(f'--{b}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode())
        out = self.whisper.post("/inference", b"".join(parts) + f"--{b}--\r\n".encode(), f"multipart/form-data; boundary={b}")
        return re.sub(r"\s+", " ", out.get("text", "")).strip()

    def _writing(self, system, user, max_tokens, schema):
        body = {"messages": [{"role": "system", "content": system}, {"role": "user", "content": user}], "temperature": 0, "max_tokens": max_tokens,
                "chat_template_kwargs": {"enable_thinking": False}}  # newer models think aloud first unless told not to
        if schema:
            body["response_format"] = {"type": "json_schema", "json_schema": {"name": "out", "strict": True, "schema": schema}}
        return body

    def write_stream(self, system, user, max_tokens=700, schema=None):
        self.writer_used = time.monotonic()
        yield from self.writer.stream("/v1/chat/completions", self._writing(system, user, max_tokens, schema), timeout=60)
        self.writer_used = time.monotonic()

    def write(self, system, user, max_tokens=700, schema=None):
        self.writer_used = time.monotonic()
        out = self.writer.post("/v1/chat/completions", self._writing(system, user, max_tokens, schema), timeout=240)
        self.writer_used = time.monotonic()
        return out["choices"][0]["message"]["content"].strip()

    def rest(self, idle=600):
        """Frees the writer's ~2 GB when nobody has asked it anything for a while."""
        if self.writer.proc and time.monotonic() - self.writer_used > idle:
            self.writer.stop()

    def stop(self):
        for s in (self.laya, self.whisper, self.writer):
            s.stop()


def ollama_model(tag):
    """The GGUF behind an installed Ollama model, so Ollama itself need not be running."""
    name, _, version = tag.partition(":")
    if not re.fullmatch(r"[\w.-]+", name) or not re.fullmatch(r"[\w.-]*", version):
        raise EngineError(f"bad model name {tag}")
    root = Path(os.environ.get("OLLAMA_MODELS") or Path.home() / ".ollama/models")
    try:
        manifest = json.loads((root / "manifests/registry.ollama.ai/library" / name / (version or "latest")).read_text())
        digest = next(x["digest"] for x in manifest["layers"] if x["mediaType"].endswith("image.model"))
    except (OSError, ValueError, StopIteration, KeyError):
        raise EngineError(f"the planning model {tag} is not installed; run: ollama pull {tag}") from None
    return root / "blobs" / digest.replace(":", "-")
