"""Started by the host with its stdin and stdout connected: python -m layadive <engines> <models>"""

import base64
import queue
import sys
import threading
import time
from pathlib import Path

from . import parse
from .agent import Agent
from .config import Config
from .engines import EngineError, Engines
from .host import Host, HostError
from .voice import Voice

MAX_AUDIO = 16000 * 2 * 60 + 4096


def main():
    host = Host()
    sys.stdout = sys.stderr  # a stray print must not corrupt the protocol
    config = Config()
    engine_dir, model_dir = Path(sys.argv[1]), Path(sys.argv[2])
    engines = Engines(engine_dir, model_dir, config, log_dir=config.dir if "--dev" in sys.argv else None)
    voice = Voice(model_dir / "speaker-campplus-en.onnx", host)
    agent = Agent(host, engines, config, voice)
    jobs = queue.Queue()
    state = {"confirming": False, "busy": False, "ready": False, "unreadable": False}

    def ready():
        state["ready"] = True
        host.status("ready", "Ready", enrolled=voice.enrolled)

    def unreadable():
        state["ready"] = False
        host.status("error", "Your voice profile can't be read. Teach me your voice again, or turn off “Only Obey My Voice”", voice="unreadable")

    def boot():
        try:
            host.status("starting", "Loading models")
            t = threading.Thread(target=agent.refresh)
            t.start()
            engines.warm()
            t.join()
            try:
                voice.load()
            except (HostError, ValueError, KeyError):
                # A profile that cannot be read must not quietly mean "anyone may speak".
                state["unreadable"] = True
                if voice.wanted:
                    unreadable()
                    return
            ready()
        except (EngineError, HostError, OSError) as e:
            host.status("error", f"Could not start: {e}")

    def work():
        while True:
            job = jobs.get()
            state["busy"] = True
            try:
                job()
            except (EngineError, HostError) as e:
                host.status("error", str(e))
            except Exception as e:
                print(f"{type(e).__name__}: {e}", file=sys.stderr)
                host.status("error", "Something went wrong with that one")
            finally:
                state["busy"] = False

    def tidy():
        """Frees the writer's memory once it has been idle, whether or not anyone speaks again."""
        while True:
            time.sleep(60)
            if not state["busy"]:
                engines.rest()

    def on_speech(wav, started, wake=False):
        if wake and not voice.checking:
            return  # an open microphone is only for a voice we know
        text = agent.hear(wav, open_mic=wake)
        if wake:
            if text is None or not parse.WAKE.match(text):
                return  # someone else, or not talking to us: say nothing, keep nothing
            text = parse.WAKE.sub("", text)
        if text is None:
            host.status("error", "That didn't sound like you. You can turn this check off in the menu", voice="rejected")
            return
        host.status("heard", text, ms=round((time.monotonic() - started) * 1000))
        agent.run(text, started)

    def on_answer(wav, wake=False):
        """Speech while a yes/no question is open, or while a command is running."""
        if wake:
            return  # answers need the key held down
        try:
            text, owner = agent.listen(wav)
        except EngineError:
            return
        said = parse.clean(text or "")
        if state["confirming"]:
            # Anyone may stop something. Only the owner may let it happen.
            reply = parse.answer(text)
            if reply is False:
                host.status("answer", "", ok=False)
            elif reply:
                host.status("answer", "", ok=True) if owner else host.status("unverified", "I couldn't tell that was you. Click Yes, or say “yes, go ahead”")
        elif parse.STOP.match(said.rstrip(" .!")):
            agent.cancelled.set()
        elif said and owner:
            started = time.monotonic()
            jobs.put(lambda: agent.run(text, started))

    def enroll(wavs):
        try:
            voice.enroll(wavs)
            print(f"voice threshold {voice.threshold:.2f}", file=sys.stderr)
            state["ready"] = True
            host.status("ready", "I know your voice now", enrolled=True, say=True)
        except ValueError as e:
            host.status("error", str(e), voice="enroll_failed")

    threading.Thread(target=boot, daemon=True).start()
    threading.Thread(target=work, daemon=True).start()
    threading.Thread(target=tidy, daemon=True).start()
    try:
        for event in host.events():
            kind, now = event.get("event"), time.monotonic()
            if kind == "speech":
                wav = base64.b64decode(event.get("wav", ""))
                if not 0 < len(wav) <= MAX_AUDIO:
                    continue
                if not state["ready"]:
                    host.status("error", "Still loading, one moment")
                elif state["confirming"] or state["busy"]:
                    threading.Thread(target=on_answer, args=(wav, bool(event.get("wake"))), daemon=True).start()
                else:
                    jobs.put(lambda wav=wav, now=now, wake=bool(event.get("wake")): on_speech(wav, now, wake))
            elif kind == "text":  # the host only sends this in development builds
                jobs.put(lambda text=event["text"], now=now: agent.run(text, now))
            elif kind == "confirming":
                state["confirming"] = bool(event.get("on"))
            elif kind == "voice_check":
                voice.wanted = event.get("on") is not False
                if state["unreadable"] and not voice.enrolled:
                    unreadable() if voice.wanted else ready()
            elif kind == "cancel":
                agent.cancelled.set()
                agent.numbers = None  # Escape also clears the numbers or grid from the screen
            elif kind == "enroll":
                wavs = [base64.b64decode(w) for w in event.get("wavs", [])][:10]
                jobs.put(lambda wavs=wavs: enroll(wavs))
            elif kind == "quit":
                break
    finally:
        engines.stop()


main()
