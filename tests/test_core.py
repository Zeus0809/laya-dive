import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path[:0] = [str(Path(__file__).parent), str(Path(__file__).parent.parent / "core")]
from fakes import FakeEngines, FakeHost  # noqa: E402
from layadive import dev, facts, match, parse  # noqa: E402
from layadive.agent import Agent  # noqa: E402
from layadive.host import CALLS, Host, HostError  # noqa: E402


def agent(intents=None, **kw):
    host = FakeHost(kw.pop("elements", ()), kw.pop("confirm", True))
    a = Agent(host, FakeEngines(intents, **kw), {"project_roots": [], "editor": "Visual Studio Code"}, None)
    with mock.patch.object(facts, "projects", return_value={"laya-dive": "/p/laya-dive", "garden-planner": "/p/garden-planner"}), mock.patch.object(
        facts, "folders", return_value={"downloads": "/h/Downloads", "documents": "/h/Documents"}
    ):
        a.refresh()
    return a


class Steps(unittest.TestCase):
    def check(self, text, want):
        self.assertEqual(parse.steps(text), want)

    def test_splits_commands_not_phrases(self):
        self.check("Open Safari and go to GitHub.", ["Open Safari", "go to GitHub"])
        self.check("Open the laya dive project in VS Code, pull the remote branches and review the latest PR.",
                   ["Open the laya dive project in VS Code", "pull the remote branches", "review the latest PR"])  # fmt: skip
        self.check("Open Safari. Then close Telegram.", ["Open Safari", "close Telegram"])
        self.check("search for cats and dogs", ["search for cats and dogs"])

    def test_dictation_stays_whole(self):
        self.check("Type open the door and close the window.", ["Type open the door and close the window."])
        self.check("type hello there and press enter", ["type hello there", "press enter"])

    def test_switching_branches_is_not_guessed(self):
        a = agent({"": "task"})
        a.project = "/p/laya-dive"
        with mock.patch("layadive.dev.branches", return_value=["main", "login-fix"]):
            for said in ("switch to the login fix branch", "switch to main", "check out login fix"):
                self.assertEqual(a.resolve(said).kind, "git", said)
            self.assertFalse(a._names_branch("switch to safari"))

    def test_misheard_verbs(self):
        self.check("Quick Calculator", ["quit Calculator"])
        self.check("Clothes the window and poll the latest changes", ["close the window", "pull the latest changes"])
        self.check("Review PR 12", ["Review PR 12"])
        self.check("search for quick recipes", ["search for quick recipes"])

    def test_politeness_and_noise(self):
        self.check("Hey, can you please open Safari for me? Thanks.", ["open Safari"])
        self.check("[BLANK_AUDIO]", [])
        self.check("", [])


class Names(unittest.TestCase):
    def best(self, heard, names):
        found = match.rank(heard, names, 1, 0.78)
        return found[0][0] if found else None

    def test_mishearings(self):
        projects = ["laya-dive", "garden-planner", "photo-sorter", "tic-tac-toe", "js_examples"]
        for heard in ("laya dive", "Leia dive", "Layer dive", "laia-dive"):
            self.assertEqual(self.best(heard, projects), "laya-dive", heard)
        self.assertEqual(self.best("tic tac toe", projects), "tic-tac-toe")

    def test_partial_app_names(self):
        apps = ["Microsoft Word", "Microsoft Outlook", "Google Chrome", "Visual Studio Code", "Stickies"]
        self.assertEqual(self.best("word", apps), "Microsoft Word")
        self.assertEqual(self.best("chrome", apps), "Google Chrome")
        self.assertIsNone(self.best("photoshop", apps))

    def test_numbers(self):
        for said, want in {"set the volume to thirty percent": 30, "volume 45": 45, "half volume": 50, "thirty five": 35, "one hundred": 100}.items():
            self.assertEqual(parse.percent(said), want, said)
        self.assertEqual(parse.number("review pull request one hundred and twelve"), 112)
        self.assertIsNone(parse.number("review the latest pull request"))

    def test_only_real_domains_become_urls(self):
        self.assertEqual(facts.url_for("example dot com"), "https://example.com")
        for bad in ("safari", "file:///etc/passwd", "javascript:alert(1)", "my notes"):
            self.assertIsNone(facts.url_for(bad), bad)


class Acting(unittest.TestCase):
    def do(self, text, intents=None, **kw):
        a = agent(intents, **kw)
        a.run(text)
        return a

    def test_open_and_quit(self):
        self.assertEqual(self.do("open safari", {"open safari": "open_app"}).host.acted, [("open_app", {"id": "id.Safari"})])
        self.assertEqual(self.do("close word", {"close word": "quit_app"}).host.acted, [("quit_app", {"id": "id.Microsoft Word"})])
        self.assertEqual(self.do("close it", {"close it": "quit_app"}).host.acted, [("quit_app", {"id": "id.Safari"})])

    def test_names_correct_the_kind(self):
        """Laya said app, but only a project has that name."""
        a = self.do("open leia dive", {"open leia dive": "open_app"})
        self.assertEqual(a.host.acted, [("open_path", {"path": "/p/laya-dive", "app": "Visual Studio Code"})])
        self.assertEqual(a.project, "/p/laya-dive")

    def test_conversation_does_nothing(self):
        self.assertEqual(self.do("he opened the window because it was hot").host.acted, [])

    def test_unknown_name_does_nothing_and_stops_the_rest(self):
        a = self.do("open photoshop and close telegram", {"open photoshop": "open_app", "close telegram": "quit_app"})
        self.assertEqual(a.host.acted, [])
        self.assertEqual(a.host.statuses[-1][0], "error")

    def test_unsure_does_nothing(self):
        a = agent()
        a.engines.decide = lambda r: {"intent": {"quit_app": 0.3, "open_app": 0.29}}
        a.run("word word")
        self.assertEqual(a.host.acted, [])

    def test_fixed_phrases_skip_the_model(self):
        a = self.do("Undo that.")
        self.assertEqual((a.host.acted, a.engines.asked), ([("shortcut", {"name": "undo"})], []))

    def test_volume(self):
        self.assertEqual(self.do("set the sound to thirty percent", {"set the sound to thirty percent": "system"}).host.acted, [("system", {"action": "volume", "value": 30})])

    ITEMS = [{"id": 1, "label": "Send", "role": "button"}, {"id": 2, "label": "Sent", "role": "link"}, {"id": 3, "label": "Settings", "role": "button"}, {"id": 4, "label": "Sign in with Google", "role": "button"}]  # fmt: skip

    def test_clicks_the_exact_label_without_asking(self):
        a = self.do("click settings", {"click settings": "click"}, elements=self.ITEMS)
        self.assertEqual(a.host.acted, [("press", {"id": 3})])
        self.assertEqual(len(a.engines.asked), 1)

    def test_click_on_something_absent(self):
        self.assertEqual(self.do("click banana", {"click banana": "click"}, elements=self.ITEMS).host.acted, [])

    def test_second_link(self):
        items = [{"id": i, "label": f"Story {w}", "role": "link"} for i, w in enumerate(("apple", "berry", "cherry"))]
        self.assertEqual(self.do("click the second link", {"click the second link": "click"}, elements=items).host.acted, [("press", {"id": 1})])

    def test_plan_needs_a_yes(self):
        plan = json.dumps({"steps": ["open Safari", "scroll down"]})
        intents = {"tidy my life": "task", "open Safari": "open_app"}
        self.assertEqual(self.do("tidy my life", intents, written=plan, confirm=False).host.acted, [])

    def test_plan_cannot_reach_other_actions(self):
        """The writer may only propose steps from a short list; quitting apps and git are not on it."""
        plan = json.dumps({"steps": ["quit telegram"]})
        a = agent({"tidy my life": "task", "quit telegram": "quit_app"}, written=plan)
        with mock.patch("time.sleep"):
            a.run("tidy my life")
        self.assertEqual(a.host.acted, [])

    def test_stops_between_steps(self):
        a = agent({"open safari": "open_app", "close telegram": "quit_app"})
        real = a.perform
        a.perform = lambda action, step: (real(action, step), a.cancelled.set())[0]
        a.run("open safari and close telegram")
        self.assertEqual([c[0] for c in a.host.acted], ["open_app"])


class WrongVoice(unittest.TestCase):
    def heard(self, voice):
        a = agent({"open safari": "open_app"}, text="open safari")
        a.voice = voice
        return a.hear(b"")

    def test_gate(self):
        v = mock.Mock(enrolled=True, last=0.0)
        v.allows.return_value = True
        self.assertEqual(self.heard(v), "open safari")
        v.allows.return_value = False
        self.assertIsNone(self.heard(v))
        v.allows.side_effect = RuntimeError("broken")
        self.assertIsNone(self.heard(v))


class Protocol(unittest.TestCase):
    def test_refuses_calls_outside_the_list(self):
        for name in ("shell", "run", "key", "applescript"):
            self.assertNotIn(name, CALLS)
            with self.assertRaises(HostError):
                Host(reader=[], writer=mock.Mock()).call(name)


class Git(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.remote, self.repo, self.other = root / "remote", root / "repo", root / "other"
        self.g(root, "init", "-q", "--template=", "--bare", "-b", "main", str(self.remote))
        self.g(root, "clone", "-q", "--template=", str(self.remote), str(self.other))
        self.commit(self.other, "one")
        self.g(self.other, "push", "-q", "origin", "HEAD:main")
        self.g(root, "clone", "-q", "--template=", str(self.remote), str(self.repo))

    def g(self, cwd, *args):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args], cwd=cwd, check=True, capture_output=True)

    def commit(self, cwd, name):
        (Path(cwd) / name).write_text(name)
        self.g(cwd, "add", "-A")
        self.g(cwd, "commit", "-q", "-m", name)

    def test_pull_fetch_status_and_switch(self):
        self.assertEqual(dev.git("pull", self.repo), "Already up to date.")
        self.commit(self.other, "two")
        self.g(self.other, "push", "-q", "origin", "HEAD:main", "HEAD:feature/login-form")
        self.assertEqual(dev.git("pull the remote branches", self.repo), "Fetched, 2 branches updated. Pulled the latest changes.")
        self.assertIn("two", [p.name for p in self.repo.iterdir()])
        self.assertEqual(dev.git("what branch am i on", self.repo), "You are on main")
        self.assertEqual(dev.git("check out the feature login form branch", self.repo), "Switched to feature/login-form.")
        (self.repo / "x").write_text("x")
        self.assertIn("1 changed file", dev.git("git status", self.repo))
        with self.assertRaises(dev.ToolError):
            dev.git("check out --orphan", self.repo)


if __name__ == "__main__":
    unittest.main()
