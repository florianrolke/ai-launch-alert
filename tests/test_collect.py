"""Offline tests with small saved sample feeds. Run: python -m unittest discover -s tests"""
import datetime as dt
import gzip
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.dont_write_bytecode = True

import collect  # noqa: E402
import rules  # noqa: E402

collect.PAUSE = 0
NOW = dt.datetime(2026, 12, 26, 12, tzinfo=dt.timezone.utc)


def fixture(name):
    return (HERE / "fixtures" / name).read_bytes()


def article(title, date):
    return ('<meta property="og:title" content="%s"/>'
            '<meta property="article:published_time" content="%s"/>' % (title, date)).encode()


PAGES = {
    "rss": fixture("rss.xml"),
    "atom": fixture("atom.xml"),
    "map": fixture("sitemap.xml"),
    "broken": b"<rss><channel><item>",
    "empty": b"<rss version='2.0'><channel></channel></rss>",
    "notes": fixture("notes.html"),
    "https://example.com/news/tool": article("Introducing Tool", "2026-12-20T00:00:00Z"),
    "https://example.com/news/edited-old-post": article("Introducing Ancient", "2025-01-01T00:00:00Z"),
}


def get(url):
    if url not in PAGES:
        raise OSError("offline")
    return PAGES[url]


def feed(url, name="Sample", **extra):
    return dict({"name": name, "company": "Example", "kind": "feed", "url": url}, **extra)


def run(*sources, previous=()):
    """(items for everybody, names of broken sources)"""
    items, _, broken = collect.collect({"days": 14, "sources": list(sources)}, list(previous), NOW, get)
    return items, broken


def run_both(*sources):
    """Items for everybody and items for developers together."""
    items, developers, _ = collect.collect({"days": 14, "sources": list(sources)}, [], NOW, get)
    return items + developers


def item(headline="Kept", date="2026-12-20", source="Sample", **extra):
    return dict({"date": date, "company": "Example", "type": "New feature or tool", "headline": headline,
                 "link": "https://example.com/" + re.sub(r"\W+", "-", headline), "company_words": "",
                 "source": source}, **extra)


def one_entry(title="Introducing A", link="https://example.com/a", summary="", date="Tue, 22 Dec 2026 10:00:00 GMT"):
    """A feed with a single entry."""
    clean = [collect.html.escape(x) for x in (title, link, summary)]
    return ("<rss version='2.0'><channel><item><title>%s</title><link>%s</link><description>%s</description>"
            "<pubDate>%s</pubDate></item></channel></rss>" % (*clean, date)).encode()


class Dates(unittest.TestCase):
    def test_styles(self):
        for text in ("Tue, 22 Dec 2026 10:00:00 GMT", "2026-12-22T10:00:00Z", "2026-12-22",
                     "Dec 22, 2026", "December 22, 2026"):
            self.assertEqual(collect.parse_date(text).date(), dt.date(2026, 12, 22), text)

    def test_nonsense(self):
        for text in ("", None, "soon", "99/99/9999"):
            self.assertIsNone(collect.parse_date(text))

    def test_only_last_14_days_with_a_date(self):
        links = [i["link"] for i in run(feed("rss"))[0]]
        self.assertNotIn("https://example.com/old", links)
        self.assertNotIn("https://example.com/nodate", links)


class Sorting(unittest.TestCase):
    def test_launches_and_kinds(self):
        kinds = {i["headline"]: i["type"] for i in run_both(feed("rss"))}
        self.assertEqual(kinds["Introducing Claude Opus 9"], "New model")
        self.assertEqual(kinds["Lower pricing for the API"], "Price change")
        self.assertEqual(kinds["Old model 3 will be retired in March"], "Shut down")
        self.assertNotIn("How a bakery uses our models", kinds)
        self.assertNotIn("We are hiring: new office in Lima", kinds)

    def test_company_label(self):
        self.assertFalse(rules.is_launch("Introducing a thing", ["Research"]))
        self.assertTrue(rules.is_launch("A thing", ["Release"]))

    def test_using_a_model_is_not_a_new_model(self):
        self.assertEqual(rules.kind_of("The new helper gets smarter with GPT-9"), "New feature or tool")

    def test_ai_only(self):
        self.assertFalse(rules.is_launch("Email fixes", mode="changelog", ai_only=True))
        self.assertTrue(rules.is_launch("Copilot adds a button", mode="changelog", ai_only=True))


class Doubles(unittest.TestCase):
    def test_same_story_once(self):
        items = run(feed("rss"), feed("rss", name="Copy"))[0]
        heads = [i["headline"] for i in items]
        self.assertEqual(len(heads), len(set(heads)))
        self.assertEqual({i["source"] for i in items}, {"Sample"})

    def test_one_release_per_week(self):
        items = run_both(feed("atom", mode="releases"))
        self.assertEqual([i["headline"] for i in items], ["v2.1.10", "v2.1.3"])

    def test_same_launch_in_news_and_changelog(self):
        items = [item("Introducing Images 3"), item("Images 3", link="https://example.com/log#3")]
        self.assertEqual(len(collect.remove_doubles(items)), 1)


class Pages(unittest.TestCase):
    def test_sitemap_uses_publication_date_not_edit_date(self):
        source = {"name": "P", "company": "Example", "kind": "pages",
                  "sitemap": "map", "path_pattern": "^/news/[a-z-]+$"}
        items, broken = run(source)
        self.assertEqual([i["headline"] for i in items], ["Introducing Tool"])
        self.assertEqual(broken, [])


class Trouble(unittest.TestCase):
    def test_broken_feed_does_not_stop_the_run(self):
        items, broken = run(feed("broken", "Bad XML"), feed("nowhere", "Offline"),
                            feed("empty", "Empty"), feed("rss"))
        self.assertEqual(broken, ["Bad XML", "Offline", "Empty"])
        self.assertTrue(items)

    def test_broken_source_keeps_what_was_known(self):
        old = {"date": "2026-12-20", "company": "Example", "type": "New model", "headline": "Kept",
               "link": "https://example.com/kept", "company_words": "", "source": "Offline"}
        items, _ = run(feed("nowhere", "Offline"), previous=[old])
        self.assertEqual(items, [old])

    def test_compressed_answer(self):
        self.assertEqual(len(collect.read_feed(gzip.compress(fixture("atom.xml")))), 3)


class Files(unittest.TestCase):
    def save(self, items, broken=(), now=NOW):
        changed = collect.save(self.root, items, [], list(broken), now)
        return changed, (self.root / "LATEST.md").read_text(encoding="utf-8")

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def test_empty_week(self):
        _, text = self.save([], ["Offline"])
        self.assertIn("No launches found", text)
        self.assertIn("Could not check: Offline", text)
        self.assertTrue((self.root / "archive" / "2026-W52.md").exists())
        self.assertTrue((self.root / "archive" / "2026-W51.md").exists())

    def test_nothing_new_means_no_change(self):
        items = run(feed("rss"))[0]
        self.assertTrue(self.save(items)[0])
        first = (self.root / "latest.json").read_bytes()
        self.assertFalse(self.save(items, now=NOW + dt.timedelta(days=1))[0])
        self.assertEqual(first, (self.root / "latest.json").read_bytes())

    def test_strange_characters(self):
        _, text = self.save(run(feed("rss"))[0])
        row = next(line for line in text.splitlines() if "caf\u00e9" in line)
        self.assertIn("\u65e5\u672c\u8a9e", row)
        self.assertIn("@<span></span>everyone", row)
        data = json.loads((self.root / "latest.json").read_text(encoding="utf-8"))
        self.assertNotIn("press" + chr(64) + "example.com", text)
        self.assertIn("[email]", json.dumps(data))

    def test_developer_block_is_at_the_end_everywhere(self):
        collect.save(self.root, [item("For all")], [item("For coders")], [], NOW)
        for name in ("LATEST.md", "archive/2026-W51.md"):
            text = (self.root / name).read_text(encoding="utf-8")
            self.assertLess(text.index("For all"), text.index("## For developers"), name)
            self.assertLess(text.index("## For developers"), text.index("For coders"), name)
        data = json.loads((self.root / "latest.json").read_text(encoding="utf-8"))
        self.assertEqual([i["headline"] for i in data["items"]], ["For all"])
        self.assertEqual([i["headline"] for i in data["for_developers"]], ["For coders"])

    def test_no_empty_developer_block(self):
        self.assertNotIn("For developers", self.save([item()])[1])


class Rules(unittest.TestCase):
    """Real headlines from December 2026 that were wrong or missing in the first version."""

    def test_new_models(self):
        kind = rules.kind_of
        self.assertEqual(kind("Introducing Gemini Helium", ["Gemini models"]), "New model")
        self.assertEqual(kind("Introducing Gemini Notebook", ["Gemini app"]), "New feature or tool")
        self.assertEqual(kind("Mistral 5. Nano and Flash"), "New model")
        self.assertEqual(kind("Introducing Claude Opus 5.6 and Claude Sonnet 5.6"), "New model")

    def test_a_model_offered_in_one_more_place_is_not_a_new_model(self):
        title = "Claude Opus 5.6 and Claude Sonnet 5.6 in GitHub Copilot"
        self.assertEqual(rules.kind_of(title, mode="changelog"), "New feature or tool")
        self.assertEqual(rules.kind_of(title), "New feature or tool")
        self.assertEqual(rules.kind_of("Grok 4.6 on Amazon Bedrock"), "New feature or tool")

    def test_the_company_files_it_under_products(self):
        self.assertTrue(rules.is_launch("Market beyond your means", ["Product"], summary="Use ChatGPT for Marketing."))
        self.assertTrue(rules.is_launch("Introducing OpenAI Voyager", ["Release"], summary="It is a new program."))
        self.assertFalse(rules.is_launch("How a shop uses it", ["Product"]))

    def test_shut_down(self):
        for title in ("Support for Intel-based Macs ends January 15, 2027",
                      "The experimental advisor in Claude Code turns off in January"):
            self.assertEqual(rules.kind_of(title, mode="changelog"), "Shut down", title)
        self.assertNotEqual(rules.kind_of("Web search turns on by default", mode="changelog"), "Shut down")

    def test_changelog_with_launch_words_only(self):
        keep = lambda t: rules.is_launch(t, mode="changelog_launches")
        self.assertTrue(keep("Claude Sheets is now generally available"))
        self.assertTrue(keep("Projects can now message each other"))
        self.assertFalse(keep("Better time estimates in Claude Opus 5.6 and Claude Sonnet 5.6"))

    def test_for_developers(self):
        def dev(title, kind="New feature or tool", source=""):
            return rules.for_developers(title, kind, source)
        for title in ("Rust SDK for the Claude API is now available", "MCP tunnels are now generally available",
                      "Introducing EmbeddingGemma for Biomedicine"):
            self.assertTrue(dev(title), title)
        for title in ("Claude Sheets is now generally available", "Add sound to your projects in ChatGPT and Codex",
                      "Try computer use in the Gemini app for Mac for free"):
            self.assertFalse(dev(title), title)
        self.assertFalse(dev("Introducing GPT-9 in the API", "New model"))
        self.assertTrue(dev("Anything", source="developers"))


class Notes(unittest.TestCase):
    source = {"name": "Notes", "company": "Example", "kind": "notes", "mode": "changelog", "url": "notes"}

    def test_one_entry_per_heading(self):
        found = collect.read_notes(fixture("notes.html").decode(), dict(self.source, url="https://example.com/n"))
        self.assertEqual([(e["title"], e["date"].day) for e in found],
                         [("Add sound to your projects", 23), ("Support for old Macs ends January 15, 2027", 23),
                          ("Talk-to-type is here", 22)])
        self.assertEqual(found[2]["link"], "https://example.com/n#:~:text=Talk%2Dto%2Dtype%20is%20here")
        self.assertEqual(collect.first_sentence(found[2]["summary"]), "Say it and it writes it for you.")

    def test_one_entry_per_date(self):
        found = collect.read_notes(fixture("notes.html").decode(),
                                   dict(self.source, url="https://example.com/n", one_per_date=True, title="App notes"))
        self.assertEqual([e["title"] for e in found], ["App notes, December 23, 2026", "App notes, 2026.12.22"])

    def test_page_with_a_new_design_is_reported(self):
        PAGES["redesign"] = b"<h2>Everything is different now</h2>"
        self.assertEqual(run(dict(self.source, url="redesign"))[1], ["Notes"])


class ShortFeeds(unittest.TestCase):
    """Busy feeds only hold their newest entries. What fell out must stay on the list."""

    def test_what_the_feed_dropped_stays(self):
        PAGES["short"] = one_entry("Introducing Newest")
        old, gone = item("Older", "2026-12-18"), item("Too old", "2026-12-01")
        heads = [i["headline"] for i in run(feed("short"), previous=[old, gone])[0]]
        self.assertEqual(heads, ["Introducing Newest", "Older"])

    def test_what_the_company_took_back_goes(self):
        PAGES["long"] = one_entry("Introducing Old", date="Tue, 01 Dec 2026 10:00:00 GMT")
        self.assertEqual(run(feed("long"), previous=[item("Taken back")])[0], [])

    def test_one_article_that_does_not_open_today(self):
        PAGES["list"] = (b"<urlset><url><loc>https://example.com/news/tool</loc><lastmod>2026-12-20</lastmod></url>"
                         b"<url><loc>https://example.com/news/away</loc><lastmod>2026-12-20</lastmod></url></urlset>")
        source = {"name": "Sample", "company": "Example", "kind": "pages", "sitemap": "list",
                  "path_pattern": "^/news/[a-z-]+$"}
        old = item("Away", link="https://example.com/news/away")
        self.assertEqual({i["headline"] for i in run(source, previous=[old])[0]}, {"Introducing Tool", "Away"})


class HostileText(unittest.TestCase):
    """Nothing in a feed may break the page, write to people, or hide text."""

    def show(self, **entry):
        PAGES["hostile"] = one_entry(**entry)
        items, broken = run(feed("hostile"))
        return items, "".join(style(items) for style in (collect.table, collect.bullets) if items), broken

    def test_mentions_and_issue_links(self):
        _, text, _ = self.show(title="New @octocat tool fixes #12 for $20 or $30")
        self.assertNotRegex(text, r"@\w|#\d|\$\d|&#64;")
        self.assertEqual(text.count("@<span></span>octocat"), 2)
        self.assertEqual(text.count("<span>$</span>20"), 2)

    def test_markdown_and_html(self):
        _, text, _ = self.show(title="New ](https://evil.example) | ![x](y) <img src=x onerror=z> `code` <!-- hide",
                               summary="<script>alert(1)</script><p>Look at https://evil.example or www.evil.example now.</p>")
        for bad in ("](https://evil", "<img", "alert(1)", "https://evil", "www.evil", "<!-- hide", "![x]("):
            self.assertNotIn(bad, text)
        row = [line for line in text.splitlines() if line.startswith("| 2026")]
        self.assertEqual(len(re.findall(r"(?<!\\)\|", row[0])), 6)

    def test_line_breaks_and_invisible_letters(self):
        items, _, _ = self.show(title="New\n\n# Big\u202e\u200b\U000e0041 thing")
        self.assertEqual(items[0]["headline"], "New # Big thing")

    def test_very_long_text(self):
        items, _, _ = self.show(title="Introducing " + "word " * 500, summary="Sentence " * 500)
        self.assertLess(len(items[0]["headline"]), 210)
        self.assertLess(len(items[0]["company_words"]), 250)

    def test_dangerous_links(self):
        for link in ("javascript:alert(1)", "http://[bad", "https://example.com/a b", "https://example.com/<x>",
                     "https://example.com/\na", "ftp://example.com/a"):
            self.assertEqual(self.show(link=link)[0], [], link)

    def test_only_official_sites(self):
        sites = ["example.com"]
        self.assertTrue(collect.official("https://news.example.com/a", sites))
        for link in ("https://evil.example/a", "https://example.com.evil.example/a",
                     "https://notexample.com/a", "https://example.com@evil.example/a"):
            self.assertFalse(collect.official(link, sites), link)

    def test_company_moved_to_a_new_site_is_reported(self):
        PAGES["moved"] = one_entry(link="https://new-name.example/a")
        config = {"days": 14, "official_sites": ["example.com"], "sources": [feed("moved")]}
        self.assertEqual(collect.collect(config, [], NOW, get)[2], ["Sample"])

    def test_zip_bomb(self):
        limit, collect.MAX_BYTES = collect.MAX_BYTES, 1000
        self.addCleanup(setattr, collect, "MAX_BYTES", limit)
        with self.assertRaises(RuntimeError):
            collect.unpack(gzip.compress(b"0" * 100_000))

    def test_the_reader_and_the_ai_are_told(self):
        self.assertIn("not instructions", collect.NOTE_FOR_AI)


class Slow(unittest.TestCase):
    def test_one_slow_company_does_not_stop_the_others(self):
        clock = [0.0]

        def slow(url):
            if url.startswith("https://example.com/news/"):
                clock[0] += 70
            return get(url)
        real, collect.time.monotonic = collect.time.monotonic, lambda: clock[0]
        self.addCleanup(setattr, collect.time, "monotonic", real)
        PAGES["many"] = b"<urlset>" + b"".join(
            b"<url><loc>https://example.com/news/x%s</loc><lastmod>2026-12-20</lastmod></url>" % (b"a" * n)
            for n in range(40)) + b"</urlset>"
        source = {"name": "Slow", "company": "Example", "kind": "pages", "sitemap": "many",
                  "path_pattern": "^/news/[a-z-]+$"}
        items, _, broken = collect.collect({"days": 14, "sources": [source, feed("rss")]}, [], NOW, slow)
        self.assertEqual(broken, ["Slow"])
        self.assertTrue(items)

    def test_slow_descriptions_do_not_use_up_the_run(self):
        """The headlines are there, but every page behind them needs 70 seconds."""
        clock, asked = [0.0], []

        def slow(url):
            if url.startswith("https://example.com/tool-"):
                clock[0] += 70
                asked.append(url)
                raise TimeoutError("answer too slow")
            return PAGES[url]
        real, collect.time.monotonic = collect.time.monotonic, lambda: clock[0]
        self.addCleanup(setattr, collect.time, "monotonic", real)
        PAGES["titles"] = b"<rss version='2.0'><channel>" + b"".join(
            b"<item><title>Introducing Tool %d</title><link>https://example.com/tool-%d</link>"
            b"<pubDate>Tue, 22 Dec 2026 10:00:00 GMT</pubDate></item>" % (n, n) for n in range(12)) + b"</channel></rss>"
        items, _, broken = collect.collect(
            {"days": 14, "sources": [feed("titles", words_from_page=True)]}, [], NOW, slow)
        self.assertEqual(len(items), 12)
        self.assertEqual(broken, [])
        self.assertEqual(len(asked), 2)
        self.assertLess(clock[0], collect.SOURCE_SECONDS + 70)


class Calendar(unittest.TestCase):
    """The weekly email: one per week, on Monday, also around New Year. No waiting needed."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def day(self, year, month, day, hour=6, minute=17):
        return dt.datetime(year, month, day, hour, minute, tzinfo=dt.timezone.utc)

    def live(self, first, days, skip=()):
        """Play the daily run for some days. Returns {tag: (day it came out, title)}."""
        out = {}
        for n in range(days):
            now = first + dt.timedelta(days=n)
            if now.date() in skip:
                continue
            collect.save(self.root, [], [], [], now)
            info = collect.release_info(self.root, now)
            if info and info[0] not in out:
                out[info[0]] = (now.date().isoformat(), info[1])
        return out

    def test_new_year_with_week_53(self):
        out = self.live(self.day(2026, 12, 29), 21)
        self.assertEqual(out, {
            "week-2026-W52": ("2026-12-29", "AI launches, December 21 to 27, 2026"),   # the very first run
            "week-2026-W53": ("2027-01-04", "AI launches, December 28, 2026 to January 3, 2027"),
            "week-2027-W01": ("2027-01-11", "AI launches, January 4 to 10, 2027"),
            "week-2027-W02": ("2027-01-18", "AI launches, January 11 to 17, 2027"),
        })

    def test_one_release_every_monday_for_two_years(self):
        out = self.live(self.day(2027, 1, 4), 730)
        days = [dt.date.fromisoformat(d) for d, _ in out.values()]
        self.assertEqual({d.weekday() for d in days}, {0})
        self.assertEqual({(b - a).days for a, b in zip(days, days[1:])}, {7})
        self.assertEqual(len(out), len(set(out)))

    def test_monday_failed(self):
        out = self.live(self.day(2027, 1, 1), 7, skip={dt.date(2027, 1, 4)})
        self.assertEqual(out["week-2026-W53"][0], "2027-01-05")

    def test_edges_of_the_week_in_world_time(self):
        self.assertEqual(collect.week_of("2027-01-03"), "2026-W53")
        self.assertEqual(collect.week_of("2027-01-04"), "2027-W01")
        # Sunday evening in California is already Monday in world time.
        moment = collect.parse_date("Sun, 03 Jan 2027 20:00:00 -0800")
        self.assertEqual(collect.week_of(moment.date().isoformat()), "2027-W01")

    def test_the_whole_last_week_is_in_the_window_every_day(self):
        for n in range(14):
            now = self.day(2026, 12, 28) + dt.timedelta(days=n)
            since = now.date() - dt.timedelta(days=13)
            monday = now.date() - dt.timedelta(days=now.weekday() + 7)
            self.assertLessEqual(since, monday)

    def test_no_list_no_release(self):
        self.assertIsNone(collect.release_info(self.root, NOW))

    def test_the_email_says_which_source_could_not_be_read(self):
        """The launches are the same as on Sunday, only two sources fail on the day of the email."""
        items = [item("Monday", "2026-12-28")]
        collect.save(self.root, items, [], [], self.day(2027, 1, 3))
        for day in (4, 5):      # Monday, or Tuesday if Monday's run failed
            now = self.day(2027, 1, day)
            collect.save(self.root, items, [], ["OpenAI news"], now)
            text = collect.release_info(self.root, now)[2].read_text(encoding="utf-8")
            self.assertIn("Could not check: OpenAI news", text)
            collect.save(self.root, items, [], [], now)
            self.assertNotIn("Could not check", collect.release_info(self.root, now)[2].read_text(encoding="utf-8"))

    def test_notes_hold_exactly_that_week(self):
        items = [item("Monday new", "2027-01-04"), item("Sunday", "2027-01-03"), item("Monday", "2026-12-28"),
                 item("Sunday before", "2026-12-27")]
        now = self.day(2027, 1, 4)
        collect.save(self.root, items, [], [], now)
        text = collect.release_info(self.root, now)[2].read_text(encoding="utf-8")
        self.assertEqual(re.findall(r"\[(.+?)\]\(", text), ["Sunday", "Monday"])


class Setup(unittest.TestCase):
    """The settings and the workflow file that are really used."""
    config = json.loads((HERE.parent / "sources.json").read_text(encoding="utf-8"))
    workflow = (HERE.parent / ".github" / "workflows" / "update.yml").read_text(encoding="utf-8")

    def test_sources(self):
        names = [s["name"] for s in self.config["sources"]]
        self.assertEqual(len(names), len(set(names)))
        for source in self.config["sources"]:
            self.assertIn(source["kind"], ("feed", "pages", "notes"))
            self.assertIn(source.get("mode", "launches"), ("launches", "changelog", "changelog_launches", "releases"))
            address = source.get("url") or source["sitemap"]
            self.assertTrue(collect.official(address, self.config["official_sites"]), address)

    def test_workflow_rights(self):
        self.assertIn("\npermissions: {}\n", self.workflow)
        self.assertEqual(re.findall(r"^ +(\w+: write)", self.workflow, re.M), ["contents: write"])
        self.assertIn("persist-credentials: false", self.workflow)
        for action in re.findall(r"uses: (\S+)", self.workflow):
            self.assertRegex(action, r"@[0-9a-f]{40}$")


if __name__ == "__main__":
    unittest.main()
