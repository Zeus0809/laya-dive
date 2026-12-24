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
from .phrases import KINDS, TAKES, Phrases, Unusable
from .voice import Voice

MAX_AUDIO = 16000 * 2 * 60 + 4096
SHORT = 16000 * 2 * 4
WAIT = 8  # seconds an unfinished command waits
FORGOTTEN = 300  # seconds without a command after which it stops by itself


def main():
    host = Host()
    sys.stdout = sys.stderr  # a stray print must not corrupt the protocol
    config = Config()
    engine_dir, model_dir = Path(sys.argv[1]), Path(sys.argv[2])
    engines = Engines(engine_dir, model_dir, config, log_dir=config.dir if "--dev" in sys.argv else None)
    voice = Voice(model_dir / "speaker-campplus-en.onnx", host)
    agent = Agent(host, engines, config, voice)
    phrases = Phrases(host)
    ears, jobs = queue.Queue(), queue.Queue()  # what to listen to, in order, and what to do about it
    state = {"confirming": False, "running": False, "ready": False, "unreadable": False, "awake": False, "active": 0.0, "half": None}

    def ready():
        """Nothing is obeyed until both phrases have been recorded."""
        if phrases.missing:
            state["ready"] = False
            host.status("setup", missing=phrases.missing, enrolled=voice.enrolled)
            return
        state["ready"] = True
        host.status("ready", "Ready", enrolled=voice.enrolled, wake=phrases.name("wake"), close=phrases.name("close"))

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
                phrases.load()
            except (HostError, ValueError, TypeError, AttributeError):
                pass  # then they have to be recorded again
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

    def loop(jobs, flag=None):
        while True:
            job = jobs.get()
            if flag:
                state[flag] = True
            try:
                job()
            except (EngineError, HostError) as e:
                host.status("error", str(e))
            except Exception as e:
                print(f"{type(e).__name__}: {e}", file=sys.stderr)
                host.status("error", "Something went wrong with that one")
            finally:
                if flag:
                    state[flag] = False

    def wake():
        state["awake"], state["active"] = True, time.monotonic()
        threading.Thread(target=agent.prepare, daemon=True).start()
        host.status("awake", "Listening for commands", close=phrases.name("close"))

    def sleep(text="Stopped listening for commands", quiet=False):
        """Ends the command loop, and with it whatever is running or waiting."""
        was, state["awake"], state["half"] = state["awake"], False, None
        agent.cancelled.set()
        agent.numbers = None
        while not jobs.empty():
            try:
                jobs.get_nowait()
            except queue.Empty:
                break
        if state["confirming"]:
            host.status("answer", "", ok=False)
        if was or not quiet:
            host.status("asleep", text, wake=phrases.name("wake"), quiet=quiet)

    def tidy():
        while True:
            time.sleep(5)
            if state["running"] or state["confirming"]:
                continue
            engines.rest()  # frees the writer's memory once it has been idle
            if state["awake"] and time.monotonic() - state["active"] > FORGOTTEN:
                sleep("Stopped listening after 5 quiet minutes")

    def silent(text):
        return not parse.clean(text) or bool(parse.NOISE.match(parse.clean(text)))

    def again(wav, kind):
        """Listens once more, expecting the phrase. Whisper spells an invented word right far more often when told
        of it, but then tends to leave the phrase out when a command follows, so this is only the second try."""
        return engines.transcribe(wav, phrases.name(kind) + ".")

    def on_speech(wav, started, n=None):
        """Everything the microphone picks up comes through here, one phrase at a time."""
        awake = state["awake"]
        text, owner = agent.listen(wav, hinted=awake)
        print(f"heard {text!r} in {len(wav) / 32000:.1f} s, awake {awake}", file=sys.stderr)  # thrown away outside development builds
        if not awake:
            if silent(text):
                return  # told what to expect, Whisper would "hear" the phrase in a cough or a key click
            rest = phrases.wakes(text)
            if rest is None and len(wav) < SHORT:
                rest = phrases.wakes(again(wav, "wake"))
            if rest is None:
                return  # not talking to us: say nothing, keep nothing
            if not owner:
                host.status("idle", "That didn't sound like you")
                return
            wake()
            if not silent(rest):
                do(rest, started, wav)
            return
        if phrases.closes(text) or (phrases.nearly_closes(text) and len(wav) < SHORT and phrases.closes(again(wav, "close"))):  # anyone may stop it
            sleep()
            return
        if state["confirming"]:
            # Anyone may say no. Only the owner may let something happen.
            reply = parse.answer(text)
            if reply is False:
                host.status("answer", "", ok=False)
            elif reply:
                host.status("answer", "", ok=True, n=n) if owner else host.status("unverified", "I couldn't tell that was you. Click Yes, or say “yes, go ahead”")
            return
        if state["half"] and parse.STOP.match(parse.clean(text).rstrip(" .!")):
            state["half"] = None
            host.status("idle", "Okay")
            return
        if state["running"] and parse.STOP.match(parse.clean(text).rstrip(" .!")):
            agent.cancelled.set()
            return
        rest = phrases.wakes(text)  # said again out of habit
        if rest == "":
            wake()
            return
        text = text if rest is None else rest
        if silent(text):
            return
        if not owner:
            host.status("idle", "That didn't sound like you")
            return
        do(text, started, wav)

    def do(text, started, wav=None):
        """Queues a command. One broken off by a pause ("type in...") waits a few seconds for its other half."""
        half, state["half"] = state["half"], None
        if half and started - half[1] < WAIT:
            text, wav = parse.joined(half[0], text) or text, None
        if parse.HALF.match(parse.clean(text)):
            state["half"] = (text, started)
            host.status("heard", parse.clean(text).rstrip(" .,!?…-") + "…")
            return
        host.status("heard", text, ms=round((time.monotonic() - started) * 1000))

        def job():
            # Not if it was closed while this was waiting.
            if any(action for _, action, _ in agent.run(text, started, still=lambda: state["awake"], again=wav and (lambda hint: engines.transcribe(wav, hint)))):
                state["active"] = time.monotonic()

        jobs.put(job)

    def on_phrase(kind, wav, restart):
        """A recording of the wake-up or closing phrase."""
        if state["awake"]:
            sleep(quiet=True)
        if restart:
            phrases.begin(kind)
        heard = [engines.transcribe(wav, h) for h in ("", agent.hint())]  # asleep it is heard without a hint, awake with one
        try:
            left = phrases.take(kind, heard)
        except Unusable as e:
            host.status("phrase", str(e), kind=kind, left=TAKES - len(phrases.takes.get(kind, ())), ok=False)
            return
        host.status("phrase", phrases.name(kind) if not left else heard[0].strip(" .,!?"), kind=kind, left=left, ok=True)
        if not left:
            ready()

    def enroll(wavs):
        try:
            voice.enroll(wavs)
            print(f"voice threshold {voice.threshold:.2f}", file=sys.stderr)
            state["unreadable"] = False
            host.status("taught", "I know your voice now", enrolled=True)
            ready()
        except ValueError as e:
            host.status("error", str(e), voice="enroll_failed")

    threading.Thread(target=boot, daemon=True).start()
    threading.Thread(target=loop, args=(ears,), daemon=True).start()
    threading.Thread(target=loop, args=(jobs, "running"), daemon=True).start()
    threading.Thread(target=tidy, daemon=True).start()
    try:
        for event in host.events():
            kind, now = event.get("event"), time.monotonic()
            if kind == "speech":
                wav = base64.b64decode(event.get("wav", ""))
                if not 0 < len(wav) <= MAX_AUDIO:
                    continue
                if state["ready"]:
                    ears.put(lambda wav=wav, now=now, n=event.get("n"): on_speech(wav, now, n))
            elif kind == "phrase":
                which, wav = event.get("kind"), base64.b64decode(event.get("wav", ""))
                if which in KINDS and 0 < len(wav) <= MAX_AUDIO:
                    ears.put(lambda which=which, wav=wav, restart=bool(event.get("restart")): on_phrase(which, wav, restart))
            elif kind == "sleep":  # the screen was locked
                sleep(quiet=True)
            elif kind == "text":  # the host only sends this in development builds
                jobs.put(lambda text=event["text"], now=now: agent.run(text, now))
            elif kind == "confirming":
                state["confirming"] = bool(event.get("on"))
            elif kind == "voice_check":
                voice.wanted = event.get("on") is not False
                if state["unreadable"]:
                    unreadable() if voice.wanted else ready()
            elif kind == "cancel":
                agent.cancelled.set()
                agent.numbers = None  # Escape also clears the numbers or grid from the screen
            elif kind == "enroll":
                wavs = [base64.b64decode(w) for w in event.get("wavs", [])][:10]
                ears.put(lambda wavs=wavs: enroll(wavs))
            elif kind == "quit":
                break
    finally:
        engines.stop()


main()
