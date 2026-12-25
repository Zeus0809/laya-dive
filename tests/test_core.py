import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path[:0] = [str(Path(__file__).parent), str(Path(__file__).parent.parent / "core")]
from fakes import FakeEngines, FakeHost  # noqa: E402
from layadive import facts, hands, match, parse, peer  # noqa: E402
from layadive.agent import Agent  # noqa: E402
from layadive.host import CALLS, Host, HostError  # noqa: E402
from layadive.phrases import Phrases, Unusable  # noqa: E402
from layadive.voice import Voice  # noqa: E402


TREE = ["/h/Desktop/TRAVEL", "/h/Documents/tax_return-2025", "/h/Documents/tax_return-2024", "/h/Desktop/TRAVEL/Norwaystuff", "/h/Desktop/TRAVEL/job-search_v2", "/h/Desktop/TRAVEL/Letters",
        "/h/Documents/Old", "/h/Documents/Old/Letters", "/h/Documents/Old/chrome", "/h/Documents/Old/myCoolThing", "/h/Documents/Old/CV_final_FINAL"]  # fmt: skip


def agent(intents=None, **kw):
    host = FakeHost(kw.pop("elements", ()), kw.pop("confirm", True))
    a = Agent(host, FakeEngines(intents, **kw), {"project_roots": [], "editor": "Visual Studio Code"}, None)
    with mock.patch.object(facts, "projects", return_value={"laya-dive": "/p/laya-dive", "garden-planner": "/p/garden-planner"}), mock.patch.object(
        facts, "folders", return_value={"downloads": "/h/Downloads", "documents": "/h/Documents"}
    ), mock.patch.object(facts, "tree", return_value=[(p.rsplit("/", 1)[1], p) for p in TREE]):
        a.refresh()
    return a


class Steps(unittest.TestCase):
    def check(self, text, want):
        self.assertEqual(parse.steps(text), want)

    def test_splits_commands_not_phrases(self):
        self.check("Open Safari and go to GitHub.", ["Open Safari", "go to GitHub"])
        self.check("Open the laya dive project in VS Code, scroll down and right click the first link.",
                   ["Open the laya dive project in VS Code", "scroll down", "right click the first link"])  # fmt: skip
        self.check("Open Safari. Then close Telegram.", ["Open Safari", "close Telegram"])
        self.check("search for cats and dogs", ["search for cats and dogs"])

    def test_dictation_stays_whole(self):
        self.check("Type open the door and close the window.", ["Type open the door and close the window."])
        self.check("type hello there and press enter", ["type hello there", "press enter"])

    def test_only_computer_use(self):
        for intent in ("git", "review_pr"):
            a = agent({"": intent})
            a.run("pull the latest changes")
            self.assertEqual(a.host.acted, [])

    def test_click_words_are_not_guessed(self):
        a = agent({"": "system"}, elements=[{"id": 1, "label": "Settings", "role": "button"}, {"id": 2, "label": "Send", "role": "button"}])
        self.assertEqual(a.resolve("tap on settings").kind, "press")
        self.assertEqual(a.resolve("hit the send button").args, {"id": 2})
        self.assertEqual(a.resolve("press enter").kind, "shortcut")

    def test_misheard_verbs(self):
        self.check("Quick Calculator", ["quit Calculator"])
        self.check("Clothes the window and press enter", ["close the window", "press enter"])
        self.check("search for quick recipes", ["search for quick recipes"])

    def test_politeness_and_noise(self):
        self.check("Hey, can you please open Safari for me? Thanks.", ["open Safari"])
        self.check("[BLANK_AUDIO]", [])
        self.check("", [])


class Page(unittest.TestCase):
    PAGE = [{"id": i, "label": label, "role": role} for i, (role, label) in enumerate([
        ("link", "Skip to main content"), ("link", "Merry Christmas 2026"), ("button", "Google apps"), ("link", "Pancake Wikipedia https://en.wikipedia.org › wiki › Pancake"),
        ("link", "Best pancakes Food https://food.example › pancakes"), ("link", "Images"), ("text", "Pancake")])]  # fmt: skip
    IT = {"find a wikipedia article about pancakes": "web_search"}

    def pressed(self, said, page=None, intents=None):
        a = agent(intents or self.IT, elements=self.PAGE if page is None else page)
        with mock.patch.object(a, "settle"), mock.patch.object(a.cancelled, "wait", return_value=False):
            a.run(said)
        return [c[1]["id"] for c in a.host.acted if c[0] == "press"], a

    def test_open_it_after_a_search(self):
        for said in ("open it", "open the article", "click the first result", "open the first link"):
            self.assertEqual(self.pressed("find a wikipedia article about pancakes and " + said)[0], [3], said)

    def test_searching_inside_a_site(self):
        video = [{"id": 8, "label": "Sourdough for beginners 12 minutes, 3 seconds", "role": "link"}]
        for said, want in (
            ("play a video about sourdough on youtube", ["search youtube for sourdough", "click the first video"]),
            ("watch miles davis on YouTube", ["search youtube for miles davis", "click the first video"]),
            ("go to amazon and search for a usb c cable", ["search amazon for a usb c cable"]),
            ("search GitHub for a markdown editor", ["search github for a markdown editor"]),
            ("find black holes on wikipedia", ["search wikipedia for black holes"]),
            ("open google maps and look up pharmacies", ["search google maps for pharmacies"]),
            ("play the video on youtube", ["play the video on youtube"]),
            ("open safari and search for cats", ["open safari", "search for cats"]),
            ("search for music on spotify", ["search for music on spotify"]),
        ):  # fmt: skip
            self.assertEqual(parse.sites(parse.steps(said), facts.SEARCHES), want, said)
        ids, a = self.pressed("play a video about sourdough on youtube", video)
        self.assertEqual(ids, [8])
        self.assertEqual(a.host.acted[0][1]["url"], "https://www.youtube.com/results?search_query=sourdough")
        self.assertEqual(self.pressed("search youtube for sourdough and play it", video)[0], [8])

    def test_goals_reach_the_planner_and_chatter_does_not(self):
        for scores, want in (({"task": 0.28, "shortcut": 0.16, "none": 0.05}, "task"), ({"open_app": 0.33, "task": 0.19, "none": 0.07}, "task"), ({"none": 0.4, "task": 0.05}, None),
                             ({"system": 0.37, "none": 0.33, "task": 0.03}, None), ({"type_text": 0.79, "task": 0.14, "none": 0.01}, "task")):  # fmt: skip
            a = agent()
            a.intent = lambda step, scores=scores: scores
            try:
                got = a.resolve("start a new note that says buy milk")
            except Exception:
                got = None
            self.assertEqual(got and got.kind, want, scores)

    def test_play_with_a_subject_is_not_the_play_key(self):
        a = agent({"": "media"})
        a.intent = lambda step: {"media": 0.97}
        for said in ("play", "play some music", "play it again now", "play the next one", "pause the music", "play the video"):
            self.assertEqual(a.resolve(said).kind, "media", said)
        for said in ("play the new miles davis album", "play a video about bread", "watch inception"):
            self.assertEqual(a.resolve(said).kind, "task", said)

    def test_it_means_nothing_without_a_search(self):
        self.assertEqual(self.pressed("open it")[0], [])

    def test_a_page_still_loading_is_not_guessed_at(self):
        self.assertEqual(self.pressed("find a wikipedia article about pancakes and open it", self.PAGE[:3])[0], [])

    def test_ads_are_not_opened(self):
        ids, a = self.pressed("find a wikipedia article about pancakes and open it", [*self.PAGE, {"id": 9, "label": "Sponsored results", "role": "text"}])
        self.assertEqual(ids, [])
        self.assertIn("ads", a.host.statuses[-1][1])

    def test_ordinals(self):
        page = [{"id": 1, "label": "Skip navigation", "role": "link"}, {"id": 2, "label": "Home", "role": "link"}, {"id": 3, "label": "Search", "role": "button"},
                {"id": 4, "label": "Sourdough for beginners 12 minutes, 3 seconds", "role": "link"}, {"id": 5, "label": "Bread 40 seconds", "role": "link"}]  # fmt: skip
        for said, want in (("click the first link", [2]), ("click the first button", [3]), ("play the first video", []), ("click the first video", [4]), ("click the second video", [5]),
                           ("click the last link", [5]), ("click the first bread video", [5]), ("click the third video", [])):  # fmt: skip
            self.assertEqual(self.pressed(said, page)[0], want, said)

    def test_the_browsers_old_tab_is_not_the_new_page(self):
        a, seen = agent(self.IT), []
        fronts = iter([{"id": "chrome", "title": "Old tab"}] * 3 + [{"id": "chrome", "title": "pancakes - Google Search"}])

        def front(name, **_):
            seen.append(next(fronts))
            return seen[-1]

        with mock.patch.object(a.host, "call", side_effect=front), mock.patch.object(a, "settle") as settle, mock.patch.object(a.cancelled, "wait", return_value=False):
            a.arrive({"id": "notes", "title": "Notes"})
        self.assertEqual(seen[-1]["title"], "pancakes - Google Search")
        settle.assert_called_once()

    def test_escape_while_a_page_loads(self):
        a = agent(self.IT, elements=self.PAGE)
        with mock.patch.object(a, "settle", side_effect=a.cancelled.set):
            a.run("find a wikipedia article about pancakes and open it")
        self.assertEqual([c[0] for c in a.host.acted], ["open_url"])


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
        self.assertEqual(a.engines.asked, [])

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
        """The writer may only propose steps from a short list; quitting apps is not on it."""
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


class Hands(unittest.TestCase):
    """Everything a keyboard and a trackpad can do has a way to be said."""

    def test_any_key(self):
        for said, want in {
            "press command shift T": ["cmd", "shift", "t"], "Command + Shift + T": ["cmd", "shift", "t"], "Command-S": ["cmd", "s"], "press option left arrow": ["alt", "left"],
            "hit space": ["space"], "press F5": ["f5"], "press f five": ["f5"], "Control C": ["ctrl", "c"], "press command comma": ["cmd", ","], "command see": ["cmd", "c"],
            "press page down": ["page_down"], "press the down arrow": ["down"], "press the letter K": ["k"], "command option escape": ["cmd", "alt", "escape"], "press command one": ["cmd", "1"],
        }.items():  # fmt: skip
            self.assertEqual(hands.keys(said), want, said)
        for said in ("press the blue sign in link", "press home", "press play", "option", "shift the window left", "command center", "use safari", "k", "push harder", "control", "tap delete"):
            self.assertIsNone(hands.keys(said), said)

    def test_repeats(self):
        self.assertEqual(hands.read("press down three times")[1], {"keys": ["down"], "times": 3})
        self.assertEqual(hands.read("press tab twice")[1]["times"], 2)
        self.assertEqual(hands.read("press delete 500 times")[1]["times"], 30)

    def test_plain_words(self):
        for said, want in {
            "go to the end of the line": "line_end", "delete the last word": "delete_word", "select the next word": "select_word_right", "new line": "new_line", "switch app": "switch_app",
            "next desktop": "next_space", "move this file to the trash": "trash", "delete the selected files": "trash", "empty the trash": "empty_trash", "new folder": "new_folder",
        }.items():  # fmt: skip
            self.assertEqual(hands.read(said)[:2], ("shortcut", {"name": want, "times": 1}), said)

    def test_pointer(self):
        for said, want in {
            "right click": ("pointer", {"action": "right", "mods": []}), "double-click here": ("pointer", {"action": "double", "mods": []}),
            "right click on the report": ("pointer", {"action": "right", "mods": [], "target": "the report"}), "command click Learn more": ("pointer", {"action": "click", "mods": ["cmd"], "target": "Learn more"}),
            "hover over the menu": ("pointer", {"action": "hover", "mods": [], "target": "the menu"}), "press and hold Record": ("pointer", {"action": "hold", "target": "Record"}),
            "move the mouse left 50 pixels": ("move", {"x": -50, "y": 0, "unit": "pt"}), "move the mouse down a little": ("move", {"x": 0, "y": 0.25, "unit": "in"}),
            "move the mouse to the top right corner": ("move", {"place": "top_right"}), "move the cursor to the middle of the screen": ("move", {"place": "center"}),
            "drag it down a lot": ("drag", {"x": 0, "y": 4.5, "unit": "in"}), "drag photo one to Albums": ("drag", {"source": "photo one", "target": "Albums"}),
            "grab it": ("pointer", {"action": "down"}), "let go": ("pointer", {"action": "up"}), "show numbers": ("overlay", {"show": "numbers"}), "mouse grid": ("overlay", {"show": "grid"}),
            "scroll right": ("scroll", {"direction": "right", "amount": 1}), "scroll down a little": ("scroll", {"direction": "down", "amount": 0.4}),
            "select the words see you": ("select_text", {"text": "see you", "place": "select"}), "put the cursor after hello": ("select_text", {"text": "hello", "place": "after"}),
            "choose Export from the File menu": ("menu", {"item": "Export", "name": "File"}), "mission control": ("system", {"action": "mission_control"}),
        }.items():  # fmt: skip
            self.assertEqual(hands.read(said)[:2], want, said)

    def test_leaves_the_rest_alone(self):
        for said in ("click settings", "open safari", "search for drag racing", "scroll to the bottom", "write a letter", "select all", "turn it up", "close the tab", "move the window left",
                     "open the grid project", "delete", "go back", "type command s", "drop me a line", "it was a double click", "show me my documents folder"):  # fmt: skip
            self.assertIsNone(hands.read(said), said)

    def test_said_as_two(self):
        self.assertEqual(parse.steps("hold shift and click the last photo"), ["shift click the last photo"])
        self.assertEqual(parse.steps("drag the report and drop it on Archive"), ["drag the report to Archive"])

    ITEMS = [{"id": 7, "label": "Report", "role": "row"}, {"id": 8, "label": "Archive", "role": "row"}, {"id": 9, "label": "File", "role": "menu"}]

    def test_finds_what_was_named(self):
        def acted(said):
            a = agent(elements=self.ITEMS)
            a.run(said)
            return a.host.acted

        self.assertEqual(acted("right click the report"), [("pointer", {"action": "right", "mods": [], "id": 7})])
        self.assertEqual(acted("drag the report to archive"), [("drag", {"source": 7, "target": 8})])
        self.assertEqual(acted("open the file menu"), [("press", {"id": 9})])
        self.assertEqual(acted("right click the banana"), [])

    def test_numbers_and_grid(self):
        a = agent(elements=self.ITEMS)
        a.run("show numbers")
        self.assertEqual(a.numbers, [7, 8, 9])
        a.run("right click 2")
        self.assertEqual(a.host.acted[-1], ("pointer", {"action": "right", "mods": [], "id": 8}))
        self.assertIsNone(a.numbers)
        a.run("show numbers")
        a.run("three")
        self.assertEqual(a.host.acted[-1], ("press", {"id": 9}))
        a.run("show grid")
        a.run("five")
        self.assertEqual(a.host.acted[-1], ("overlay", {"show": "grid", "cell": 5}))
        a.run("click")
        self.assertEqual(a.host.acted[-1], ("pointer", {"action": "click", "mods": []}))

    def test_typing_is_never_a_key_press(self):
        a = agent({"type press command q": "type_text"})
        a.run("type press command q")
        self.assertEqual(a.host.acted, [("type_text", {"text": "press command q"})])


class Folders(unittest.TestCase):
    def opened(self, text, front=None, laya="open_folder"):
        a = agent({text: laya})
        if front:
            real = a.host.call
            a.host.call = lambda name, /, timeout=0, **k: {"name": "Finder", "id": "com.apple.finder", "title": front} if name == "frontmost" else real(name, timeout, **k)
        a.run(text)
        return [c[1].get("path") or c[1].get("id") for c in a.host.acted]

    def test_names_as_they_are_said(self):
        for said, want in {
            "open the Norway stuff folder": "Desktop/TRAVEL/Norwaystuff", "Open Norway stuff": "Desktop/TRAVEL/Norwaystuff", "open norwaystuff folder": "Desktop/TRAVEL/Norwaystuff", "Open the Norway stuff-folder.": "Desktop/TRAVEL/Norwaystuff", 'Open the "Norway stuff" folder.': "Desktop/TRAVEL/Norwaystuff",
            "open the tax return 2025 folder": "Documents/tax_return-2025", "open tax return twenty twenty four": "Documents/tax_return-2024",
            "open the tax underscore return dash 2025 folder": "Documents/tax_return-2025", "show me the job search V2 folder": "Desktop/TRAVEL/job-search_v2",
            "go to the job search v two folder": "Desktop/TRAVEL/job-search_v2", "open my cool thing folder": "Documents/Old/myCoolThing", "open the CV final final folder": "Documents/Old/CV_final_FINAL",
            "open the folder travel": "Desktop/TRAVEL", "open the letter folder": "Desktop/TRAVEL/Letters", "open the letters folder in old": "Documents/Old/Letters", "open the letters folder": "Desktop/TRAVEL/Letters", "open my downloads folder": "Downloads",
        }.items():  # fmt: skip
            self.assertEqual(self.opened(said), ["/h/" + want], said)

    def test_the_window_in_front_comes_first(self):
        self.assertEqual(self.opened("open the letters folder", front="Old"), ["/h/Documents/Old/Letters"])

    def test_apps_keep_their_names(self):
        self.assertEqual(self.opened("open chrome", laya="open_app"), ["id.Google Chrome"])
        self.assertEqual(self.opened("open the chrome folder"), ["/h/Documents/Old/chrome"])

    def test_a_second_listen_with_the_names(self):
        for better, want in (("Open the tax return 2024 folder.", ["/h/Documents/tax_return-2024"]), ("Open the zebra folder.", [])):
            a, hints = agent(), []
            a.refreshed = float("inf")
            a.run("open the thanks retain folder", again=lambda hint, b=better: (hints.append(hint), b)[1])
            self.assertEqual([c[1]["path"] for c in a.host.acted], want)
            self.assertIn("tax return 2024", hints[0])

    def test_the_nearest_sound(self):
        self.assertEqual(self.opened("open the Norway-stiff folder"), ["/h/Desktop/TRAVEL/Norwaystuff"])

    def test_not_a_name(self):
        for said in ("open this folder", "open the selected folder", "open the second folder", "open the folder", "open the enclosing folder", "open the file in the letters folder", "open the folder options"):
            self.assertIsNone(agent()._folder_said(said), said)
        for said in ("open the folder called travel", "open the folder travel", "open the letters folder in old"):
            self.assertEqual(agent()._folder_said(said).kind, "open_path", said)

    def test_dictation_keeps_its_marks(self):
        for said in ('type my "old" folder is full', "type the sub-folder is empty", 'type open the "old" folder'):
            self.assertEqual(parse.steps(said), [said])

    def test_accents(self):
        self.assertGreater(match.folder_score("Müllabfuhr Verspätung", "mu\u0308llabfuhr_verspatung"), 0.97)

    def test_no_such_folder(self):
        with mock.patch.object(facts, "tree", return_value=[]), mock.patch.object(facts, "folders", return_value={}):
            self.assertEqual(self.opened("open the banana pancakes folder"), [])

    def test_the_tree(self):
        with tempfile.TemporaryDirectory() as t:
            for d in ("Desktop/TRAVEL/Norwaystuff", "Library/Secret", ".hidden/x", "Desktop/Thing.app/Contents", "Code/app/.git", "Code/app/src/deep", "Code/app/node_modules/left-pad"):
                (Path(t) / d).mkdir(parents=True)
            with mock.patch.object(facts, "HOME", Path(t)):
                self.assertEqual({str(Path(p).relative_to(t)) for _, p in facts.tree()}, {"Desktop", "Desktop/TRAVEL", "Desktop/TRAVEL/Norwaystuff", "Code", "Code/app", "Code/app/src"})


class Distances(unittest.TestCase):
    def test_how_far(self):
        for said, x, y in (
            ("move mouse right 2 inches", 2, 0), ("Move cursor left three inches.", -3, 0), ("move the mouse 2.5 inches down", 0, 2.5), ("move the cursor up by half an inch", 0, -0.5),
            ("move cursor right two and a half inches", 2.5, 0), ("move the mouse, right, 1 1/2 inches", 1.5, 0), ("move the mouse a quarter inch to the left", -0.25, 0), ("move mouse right to inches", 2, 0),
            ("move mouse write 4 inches", 4, 0), ("Move mouse-write 1.5 inches.", 1.5, 0), ("Move mouse-right ten inches.", 10, 0), ("Move cursor left to quarter-inch.", -0.25, 0), ("move the cursor right 5", 5, 0), ("move right 3 inches", 3, 0), ("move mouse down an inch", 0, 1), ("move the mouse 1-inch up", 0, -1), ("move cursor right", 1, 0),
            ("nudge the cursor a little to the left", -0.25, 0), ("move the mouse right 2 inches and up 1 inch", 2, -1), ("move the mouse 3 inches right and 2 inches down", 3, 2), ("move the mouse right 2\"", 2, 0),
            ("move the pointer left 5 centimeters", -1.969, 0), ("move the mouse three quarters of an inch down", 0, 0.75), ("move the cursor one point five inches up", 0, -1.5), ("move the mouse right 2 inches twice", 4, 0),
            ("shift the pointer over to the left by about 3 inches", -3, 0), ("move the mouse right a couple of inches", 2, 0), ("move the mouse down twelve inches", 0, 12), ("move mouse up 0.1 inches", 0, -0.1), ("Move the cursor down 3/4 of an inch.", 0, 0.75), ("move the cursor down three-quarters of an inch", 0, 0.75), ("Move cursor left and inch.", -1, 0),
        ):  # fmt: skip
            self.assertEqual(hands.read(said)[:2], ("move", {"x": x, "y": y, "unit": "in"}), said)
        self.assertEqual(hands.read("drag it right 2 inches")[:2], ("drag", {"x": 2, "y": 0, "unit": "in"}))
        self.assertEqual(hands.read("move the mouse left 120")[:2], ("move", {"x": -120, "y": 0, "unit": "pt"}))

    def test_all_the_way(self):
        for said, x, y in (
            ("move mouse all the way to the right", 1, 0), ("Move the cursor all the way up.", 0, -1), ("move mouse all the way down", 0, 1), ("move the mouse left all the way", -1, 0), ("move cursor all the way over to the left", -1, 0),
            ("move the mouse to the left edge of the screen", -1, 0), ("move the cursor to the top of the screen", 0, -1), ("move mouse to the bottom", 0, 1), ("move mouse to the far right", 1, 0), ("move mouse all the way to the write", 1, 0),
            ("move the cursor as far right as possible", 1, 0), ("move mouse to the right side of the screen", 1, 0), ("move the mouse all the way up and all the way to the left", -1, -1), ("move the mouse to the very bottom of the screen", 0, 1),
        ):  # fmt: skip
            self.assertEqual(hands.read(said)[:2], ("move", {"x": x * 60, "y": y * 60, "unit": "in", "edge": True}), said)
        for thing in ("cursor", "mouse"):
            for side, x, y in (("left", -1, 0), ("right", 1, 0), ("upper", 0, -1), ("top", 0, -1), ("lower", 0, 1), ("bottom", 0, 1)):
                for end in (" of the screen", ""):
                    said = f"Move the {thing} to the {side} edge{end}."
                    self.assertEqual(hands.read(said)[:2], ("move", {"x": x * 60, "y": y * 60, "unit": "in", "edge": True}), said)
        self.assertEqual(hands.read("move the mouse to the upper left corner")[1], {"place": "top_left"})
        self.assertEqual(hands.read("drag it all the way to the right")[1], {"x": 60, "y": 0, "unit": "in", "edge": True})
        self.assertEqual(hands.read("move mouse all the way to the top right corner")[1], {"place": "top_right"})
        self.assertEqual(hands.read("move mouse to the right")[1], {"x": 1, "y": 0, "unit": "in"})
        self.assertEqual(hands.read("scroll all the way down"), None)

    def test_go(self):
        for said, x, y in (
            ("go up", 0, -1), ("Go down.", 0, 1), ("go left", -1, 0), ("go right", 1, 0), ("go write", 1, 0), ("go to the left", -1, 0), ("go right 2 inches", 2, 0), ("Go right to inches.", 2, 0),
            ("go up half an inch", 0, -0.5), ("Go up half and inch.", 0, -0.5), ("go 3 inches down", 0, 3), ("go left 2 inches and up 1 inch", -2, -1), ("go down a little", 0, 0.25), ("go up twice", 0, -2), ("go left five", -5, 0),
        ):  # fmt: skip
            self.assertEqual(hands.read(said)[:2], ("move", {"x": x, "y": y, "unit": "in"}), said)
        for said, x, y in (
            ("go all the way up", 0, -1), ("Go all the way down.", 0, 1), ("go all the way left", -1, 0), ("go all the way right", 1, 0), ("go all the way to the right", 1, 0),
            ("go left all the way", -1, 0), ("go to the left edge", -1, 0), ("go to the top edge of the screen", 0, -1), ("go to the bottom of the screen", 0, 1), ("go to the lower edge", 0, 1), ("go all the way up and all the way to the left", -1, -1),
        ):  # fmt: skip
            self.assertEqual(hands.read(said)[:2], ("move", {"x": x * 60, "y": y * 60, "unit": "in", "edge": True}), said)
        # Said to the end, without asking the model.
        self.assertEqual([r[1].kind for r in agent().run("Go up 2 inches, then go all the way left and click")], ["move", "move", "pointer"])

    def test_go_somewhere_else(self):
        # Without the model, which once clicked something instead.
        for said, way in (("Go to the top.", "top"), ("go to the bottom", "bottom"), ("go down to the bottom", "bottom"), ("go up to the top", "top"), ("go to the bottom of the page", "bottom"), ("go all the way to the top", "top"), ("go all the way down to the bottom", "bottom"), ("go up all the way to the top", "top"), ("go to the very top", "top")):
            self.assertEqual(parse.exact(said), ("scroll", way), said)
            self.assertEqual(agent().run(said)[0][1].kind, "scroll", said)
        for said in ("go to the top", "go to the bottom", "go down to the bottom", "go all the way to the bottom of the page", "go to the top of the page", "go down the page", "go down 3 lines", "go left five words", "go up to the title", "go to the right side of the picture"):
            self.assertIsNone(hands.read(said), said)
        for said, name in (("go up a folder", "folder_up"), ("go left one word", "word_left"), ("go one tab to the right", "next_tab"), ("go to the end of the line", "line_end")):
            self.assertEqual(hands.read(said)[1]["name"], name, said)

    def test_other_things_that_move(self):
        for said in ("move left", "move the window right 2 inches", "move right", "move the cursor to the left of the picture", "right", "drag the photo right"):
            got = hands.read(said)
            self.assertFalse(got and got[0] in ("move", "drag") and "unit" in got[1], said)

    def test_half_heard_is_not_for_the_window(self):
        self.assertEqual(agent({"Move cursor left-eight and choose": "window"}).run("Move cursor left-eight and choose.")[0][1], None)
        self.assertEqual(agent({"Go left 1 inch and are 2 inches": "window"}).run("Go left 1 inch and are 2 inches.")[0][1], None)

    def test_a_pause_after_go(self):
        for first, then, whole in (("Go...", "up", "Go up"), ("Go all the way...", "left.", "Go all the way left.")):
            self.assertTrue(parse.HALF.match(parse.clean(first)), first)
            self.assertEqual(parse.joined(first, then), whole)
            self.assertEqual(hands.read(whole)[0], "move", whole)
        for said in ("go up", "go back", "go all the way down"):
            self.assertFalse(parse.HALF.match(said), said)

    def test_the_edge(self):
        a = agent()
        real = a.host.call
        a.host.call = lambda name, /, timeout=0, **k: (real(name, timeout, **k), {"x": 1.2, "y": 0})[1] if name == "move" else real(name, timeout, **k)
        a.run("move mouse right 5 inches")
        self.assertFalse(a.host.statuses[-1][2]["ok"])


class WrongVoice(unittest.TestCase):
    def heard(self, voice):
        a = agent({"open safari": "open_app"}, text="open safari")
        a.voice = voice
        text, owner = a.listen(b"")
        return text if owner else None

    def test_gate(self):
        v = mock.Mock(enrolled=True, last=0.0)
        v.allows.return_value = True
        self.assertEqual(self.heard(v), "open safari")
        v.allows.return_value = False
        self.assertIsNone(self.heard(v))
        v.allows.side_effect = RuntimeError("broken")
        self.assertIsNone(self.heard(v))

    def test_optional(self):
        v = Voice("none", None)
        self.assertFalse(v.checking)  # nothing taught
        v.profile, v.threshold = [1.0, 0.0], 0.55
        self.assertTrue(v.checking)  # on until the host says otherwise
        with mock.patch.object(v, "embed", return_value=[0.1, 0.99]):
            self.assertIsNone(self.heard(v))
            v.wanted = False
            self.assertEqual(self.heard(v), "open safari")

    def test_an_older_strict_profile_is_relaxed(self):
        v = Voice("none", None)
        v.profile, v.threshold = [1.0, 0.0], 0.55
        for score, want in ((0.45, True), (0.35, False)):
            with mock.patch.object(v, "embed", return_value=[score, 0.0]):
                self.assertEqual(v.allows(b""), want, score)


class Screen(FakeHost):
    """A Mac whose screen changes only when `works`."""

    def __init__(self, works=True, **first):
        super().__init__()
        self.works, self.now = works, {"app": "id.Safari", "windows": 1, "title": "a", "frame": "f", "focus": "1", "role": "AXTextField", "value": "0", "moved": False, "tabs": "2 0", "deep": "0", "running": True, **first}

    def call(self, name, /, timeout=0, **args):
        out = super().call(name, timeout, **args)
        if name == "look":
            return dict(self.now)
        if name == "scroll":
            out = {"marked": 3}
        if name in ("scroll", "type_text", "shortcut", "press", "quit_app", "open_app") and self.works:
            self.now.update({"moved": True, "value": "1", "title": "b", "deep": "1", "running": name != "quit_app"})
            if name == "open_app":
                self.now["app"] = args["id"]
        return out


class Checking(unittest.TestCase):
    """Sent is not the same as done."""

    def said(self, text, laya=None, **screen):
        a = agent({text: laya} if laya else {})
        a.host, a.host.apps = Screen(**screen), a.apps
        a.run(text)
        return a, [(state, extra.get("ok"), words) for state, words, extra in a.host.statuses if state in ("done", "error")][-1]

    def test_what_worked_is_done(self):
        for text, laya in (("scroll down", None), ("type hello", None), ("new tab", None), ("open Notes", None), ("quit telegram", "quit_app")):
            self.assertEqual(self.said(text, laya)[1][:2], ("done", True), text)

    def test_what_left_no_trace_is_not_reported_as_done(self):
        for text, laya, want in (("scroll down", None, ("done", False)), ("new tab", None, ("done", False)), ("quit telegram", "quit_app", ("done", False)), ("type hello", None, ("done", False)), ("open Notes", None, ("error", None))):
            self.assertEqual(self.said(text, laya, works=False)[1][:2], want, text)

    def test_no_warning_when_tabs_cannot_be_counted(self):
        self.assertEqual(self.said("new tab", works=False, tabs="")[1][:2], ("done", True))

    def test_nothing_is_sent_twice(self):
        for text in ("scroll down", "type hello", "new tab"):
            self.assertEqual(len(self.said(text, works=False)[0].host.acted), 1, text)

    def test_no_text_field(self):
        self.assertIn("no text field", self.said("type hello", role="AXWebArea")[1][2])

    def test_a_later_step_does_not_follow_a_failure(self):
        a, _ = self.said("open Notes and type hello", works=False)
        self.assertEqual([c[0] for c in a.host.acted], ["open_app"])

    def test_closed_at_the_last_moment(self):
        a = agent()
        a.run("scroll down", still=lambda: False)
        self.assertEqual(a.host.acted, [])

    def test_a_host_that_cannot_look(self):
        a = agent()
        a.run("scroll down")
        self.assertTrue(a.host.statuses[-1][2]["ok"])


class AsItIsWritten(unittest.TestCase):
    def writing(self, steps, confirm=True, text="make things better", laya="shortcut"):
        """Notes what had been done by the time each step was written."""
        a = agent({text: laya, "open Notes": "open_app", "search for cheap flights": "web_search"})
        a.host.confirm, a.settle, a.arrive, seen = confirm, lambda *x: None, lambda *x: None, []

        def stream(*_, **__):
            yield '{"steps": ['
            for i, x in enumerate(steps):
                seen.append(len(a.host.acted))
                yield ("," if i else "") + json.dumps(x)[:3]
                yield json.dumps(x)[3:]
            yield "]}"

        a.engines.write_stream = stream
        a.run(text)
        return a, seen

    def test_starts_before_the_rest_is_written(self):
        a, seen = self.writing(["new tab", "zoom in", "scroll down"])
        self.assertEqual(seen, [0, 1, 2])
        self.assertEqual(len(a.host.acted), 3)
        self.assertFalse(any(c[0] == "confirm" for c in a.host.calls))

    def test_the_rest_waits_for_a_yes(self):
        steps = ["new tab", "zoom in", "press enter", "close tab"]
        a, _ = self.writing(steps, confirm=False)
        self.assertEqual([c[1]["name"] for c in a.host.acted], ["new_tab", "zoom_in"])
        self.assertEqual(next(c[1]["text"] for c in a.host.calls if c[0] == "confirm"), "Do this?\n1. press enter\n2. close tab")
        self.assertEqual(len(self.writing(steps)[0].host.acted), 4)

    def test_a_fourth_step_asks(self):
        a, _ = self.writing(["scroll down", "scroll up", "zoom in", "zoom out"], confirm=False)
        self.assertEqual(len(a.host.acted), 3)

    def test_talk_does_nothing_before_a_yes(self):
        a, _ = self.writing(["open browser", "scroll down"], confirm=False, text="she closed the window", laya="none")
        self.assertEqual(a.host.acted, [])

    def test_youtube_only_when_it_was_said(self):
        for text, site in (("look up cheap flights", None), ("find me a video of cheap flights", "youtube")):
            a, _ = self.writing(["search youtube for cheap flights"], text=text)
            self.assertEqual(a.host.acted[0][1]["url"], facts.search_url("cheap flights", site) if site else facts.search_url("cheap flights"))

    def test_stopping_also_stops_what_is_not_written_yet(self):
        a = agent({"make things better": "shortcut"})
        a.settle = a.arrive = lambda *x: None

        def stream(*_, **__):
            yield '{"steps": ["new tab",'
            a.cancelled.set()  # the closing phrase, or Escape
            yield '"zoom in","close tab"]}'

        a.engines.write_stream = stream
        a.run("make things better")
        self.assertEqual([c[1]["name"] for c in a.host.acted], ["new_tab"])
        self.assertFalse(any(c[0] == "confirm" for c in a.host.calls))

    def test_a_site_waits_for_its_search(self):
        a, _ = self.writing(["go to youtube", "search for pianos"])
        self.assertEqual([c[1]["url"] for c in a.host.acted], [facts.search_url("pianos", "youtube")])


class FirstRealSession(unittest.TestCase):
    """What was said in the first test with a real voice, and went wrong."""

    def test_tabs_and_the_address_bar(self):
        for said, name in (
            ("Switch to a tab left", "previous_tab"), ("Go to the tab that's left from the current tab", "previous_tab"), ("the right tab", "next_tab"), ("go one tab to the right", "next_tab"),
            ("Go to tab 1", "tab_1"), ("switch to the third tab", "tab_3"), ("go to tab two", "tab_2"), ("Clear the search bar", "clear_address_bar"),
            ("Clear the browser's search bar", "clear_address_bar"), ("Focus on the search bar", "address_bar"), ("The browser's search bar", "address_bar"), ("Focus on the URL line", "address_bar"),
            ("A swipe left", "next_space"), ("Click out", "escape"),
        ):  # fmt: skip
            got = hands.read(said)
            self.assertEqual((got and got[0], got and got[1]["name"]), ("shortcut", name), said)

    def test_these_stay_what_they_were(self):
        for said in ("close the tab", "click the first tab", "click the left button", "put this window on the left", "search for the left tab", "open tableau", "close the left tab", "tab"):
            got = hands.read(said)
            self.assertFalse(got and got[0] == "shortcut" and "tab" in got[1]["name"], said)

    def test_a_wrong_guess_does_not_scroll(self):
        a = agent({"Go to the tabular view": "scroll"})
        a.run("Go to the tabular view")
        self.assertEqual(a.host.acted, [])

    def test_halves(self):
        for text in ("Type in...", "Type in", "Clear.", "Focus.", "Search for", "Open the...", "Click on"):
            self.assertTrue(parse.HALF.match(parse.clean(text)), text)
        for text in ("Click.", "Close tab", "Scroll down", "Type in Christmas", "Paste", "Undo"):
            self.assertFalse(parse.HALF.match(parse.clean(text)), text)
        for first, then, want in (
            ("Type in...", "Christmas.", "Type in Christmas."), ("Clear.", "The browser's search bar.", "Clear The browser's search bar."), ("Focus.", "On the URL line.", "Focus On the URL line."),
            ("Open the...", "Scroll down.", None), ("Search for", "never mind", None), ("Type in", "close the door", "Type in close the door"),
        ):  # fmt: skip
            self.assertEqual(parse.joined(first, then), want)

    def test_the_language_model_steps_in(self):
        """It may reword what the quick path didn't get. Anything clicked, or guessed from talk, asks first."""
        for said, laya, steps, confirm, acted, asked in (
            ("make the letters bigger", "none", ["zoom in"], True, [("shortcut", {"name": "zoom_in", "times": 1})], False),
            ("make the letters bigger", "none", ["zoom in"], False, [("shortcut", {"name": "zoom_in", "times": 1})], False),
            ("open the thing with the learn more", "shortcut", ["click Learn more"], False, [], True),
            ("she closed the window", "none", ["close the window"], False, [], True),
            ("it was raining all day", "none", ["open browser"], True, [], False),
            ("shut down the computer", "none", ["quit Safari"], True, [], False),
        ):
            a = agent({said: laya}, written=json.dumps({"steps": steps}))
            a.host.confirm = confirm
            a.settle = lambda *x: None
            a.run(said)
            did = [(n, {k: v for k, v in x.items()}) for n, x in a.host.acted]
            self.assertEqual([n for n, _ in did], [n for n, _ in acted], said)
            self.assertEqual(any(c[0] == "confirm" for c in a.host.calls), asked, said)

    def test_names(self):
        self.assertEqual(parse.clean("Open chat, UPT."), "Open chat gpt.")
        a = agent()
        next(x for x in a.apps if x["name"] == "Google Chrome")["browser"] = "default"
        for said in ("Open Browser", "open the browser", "open my web browser"):
            a.run(said)
            self.assertEqual(a.host.acted[-1], ("open_app", {"id": "id.Google Chrome"}), said)
        b = agent({"Open Chrome browser": "open_app", "Close Chrome browser": "quit_app"})
        b.run("Open Chrome browser.")
        b.run("Close Chrome browser.")
        self.assertEqual(b.host.acted, [("open_app", {"id": "id.Google Chrome"}), ("quit_app", {"id": "id.Google Chrome"})])

    def test_typing_into_a_place(self):
        for said, want in (
            ("Type pancakes in the search bar in the browser.", ["go to the search bar", "Type pancakes"]), ("type in black holes into the address bar", ["go to the address bar", "type in black holes"]),
            ("put hello in the message box", ["click the message box", "type hello"]), ("type meet me in the lobby", ["type meet me in the lobby"]), ("type in the search bar", ["type in the search bar"]),
            ("fill in the address bar with example.org", ["go to the address bar", "type example.org"]), ("write good morning in the notes app", ["open notes", "write good morning"]),
        ):  # fmt: skip
            self.assertEqual(parse.steps(said), want, said)
        a = agent()
        self.assertEqual(a.engines.asked, [])
        for x in a.apps:
            x["browser"] = {"Google Chrome": "default"}.get(x["name"], "")
        a.run("Type pancakes in the search bar in the browser")
        self.assertEqual(a.host.acted, [("open_app", {"id": "id.Google Chrome"}), ("shortcut", {"name": "address_bar", "times": 1}), ("type_text", {"text": "pancakes"})])


class TwoPhrases(unittest.TestCase):
    def taught(self, wake="Hey, Laya.", close="That's all, Laya."):
        p = Phrases(FakeHost())
        for kind, said in (("wake", wake), ("close", close)):
            p.begin(kind)
            self.assertEqual([p.take(kind, [said]) for _ in range(3)], [2, 1, 0])
        return p

    def test_nothing_works_until_both_are_taught(self):
        p = Phrases(FakeHost())
        self.assertEqual(p.missing, ["wake", "close"])
        self.assertIsNone(p.wakes("hey laya"))
        self.assertFalse(p.closes("that's all laya"))
        self.assertEqual(self.taught().missing, [])

    def test_wakes(self):
        p = self.taught()
        for said, rest in (("Hey Laya!", ""), ("hey, Leia", ""), ("Hey Laya, open Safari.", "open Safari"), ("Um, hey Laya. Scroll down", "Scroll down")):
            self.assertEqual(p.wakes(said), rest, said)
        for said in ("", "hey", "Laya", "hey you", "open Safari", "hey later we can go", "I said hey Laya to her", "Thank you."):
            self.assertIsNone(p.wakes(said), said)

    def test_closes_only_as_the_whole_sentence(self):
        p = self.taught()
        for said in ("That's all, Laya.", "thats all Leia", "Okay, that's all Laya", "That's all, Laya. Thanks."):
            self.assertTrue(p.closes(said), said)
        for said in ("that's all", "that's all I wanted to say to Laya", "hey laya", "type that's all laya", ""):
            self.assertFalse(p.closes(said), said)

    def test_refuses_phrases_that_would_misfire(self):
        p = self.taught()
        for kind, said in (("wake", "Computer"), ("wake", "go on"), ("wake", "open Safari"), ("wake", "one two three four five six seven"), ("wake", ""),
                           ("wake", "that's all Laya"), ("close", "hey Laya"), ("close", "hey Laya stop")):  # fmt: skip
            p.begin(kind)
            with self.assertRaises(Unusable, msg=said):
                p.take(kind, [said])

    def test_recordings_must_agree(self):
        p = Phrases(FakeHost())
        p.begin("wake")
        self.assertEqual(p.take("wake", ["dog barking outside"]), 2)
        with self.assertRaises(Unusable):
            p.take("wake", ["good morning laya"])
        self.assertEqual([p.take("wake", [x]) for x in ("good morning Leia", "good morning laya")], [1, 0])

    def test_kept_between_launches_and_only_if_saved(self):
        p = self.taught()
        again = Phrases(p.vault)
        again.load()
        self.assertEqual((again.missing, again.wakes("hey laya")), ([], ""))
        with mock.patch.object(p.vault, "call", side_effect=HostError("not teaching")):
            p.begin("wake")
            with self.assertRaises(HostError):
                [p.take("wake", ["good morning computer"]) for _ in range(3)]
        self.assertEqual(p.name("wake"), "Hey, Laya")


class Protocol(unittest.TestCase):
    def test_refuses_calls_outside_the_list(self):
        for name in ("shell", "run", "key", "applescript"):
            self.assertNotIn(name, CALLS)
            with self.assertRaises(HostError):
                Host(reader=[], writer=mock.Mock()).call(name)



class Doubts(unittest.TestCase):
    def test_only_a_clear_yes_is_a_yes(self):
        for s in ("yes", "Yes, go ahead.", "Okay.", "sure", "please do", "um yes"):
            self.assertIs(parse.answer(s), True, s)
        for s in ("no", "No, stop.", "cancel", "nope"):
            self.assertIs(parse.answer(s), False, s)
        for s in ("do it later", "yes no wait", "yeah don't", "yesterday", "maybe", "", None, "yes but not that one"):
            self.assertIsNone(parse.answer(s), s)

    def test_repeats_and_held_keys(self):
        self.assertEqual(parse.steps("hold shift and press right three times"), ["press shift right three times"])
        self.assertEqual(hands.read("press shift right three times")[1], {"keys": ["shift", "right"], "times": 3})
        self.assertEqual(parse.steps("quick look"), ["quick look"])
        self.assertEqual(parse.steps("quick notes"), ["quick notes"])
        self.assertIsNone(hands.read("drag the window to the left"))
        self.assertEqual(hands.read("drag the slider to the right")[1], {"source": "the slider", "x": 200, "y": 0})
        self.assertIsNone(hands.read("highlight this"))


    def test_counts_and_power(self):
        a = agent()
        a.run("undo three times")
        a.run("page down twice")
        self.assertEqual([c for c in a.host.calls if c[0] in ("shortcut", "scroll")], [("shortcut", {"name": "undo", "times": 3}), ("scroll", {"direction": "down", "amount": 2})])
        for s in ("restart my mac", "shut down the computer", "reboot"):
            self.assertIn("Apple menu", a.run(s)[0][2])


class Impostors(unittest.TestCase):
    def test_a_connection_must_end_at_our_child(self):
        s = mock.Mock()
        s.getpeername.return_value, s.getsockname.return_value = ("127.0.0.1", 5000), ("127.0.0.1", 6000)
        for held, expected in (([(5000, 6000)], True), ([(5000, 6001)], False), ([], False)):
            with mock.patch.object(peer, "_libproc", object()), mock.patch.object(peer, "connections", return_value=held):
                self.assertIs(peer.is_child(1, s, wait=0.01), expected)

    def test_a_voice_the_host_refuses_to_save_is_not_used(self):
        vault = mock.Mock()
        vault.call.side_effect = HostError("no lesson")
        v = Voice("none", vault)
        with mock.patch.object(v, "embed", return_value=[1.0, 0.0]), self.assertRaises(HostError):
            v.enroll([b""] * 4)
        self.assertFalse(v.enrolled)


if __name__ == "__main__":
    unittest.main()
