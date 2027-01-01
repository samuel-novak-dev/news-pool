"""Run with: python3 -m unittest"""
import json
import tempfile
import time
import unittest
from email.utils import formatdate
from pathlib import Path
from unittest import mock

import collect

NOW = time.time()
WORLD, SCIENCE, GERMANY = ({"name": n, "cat": c, "url": "x"} for n, c in (("Al Jazeera", "World"), ("Nature", "Science"), ("taz", "Germany")))


def item(title, link="https://a.org/1", date=None, text="Some text.", extra=""):
    return f"<item><title>{title}</title><link>{link}</link><description>{text}</description><pubDate>{date or formatdate(NOW - 600)}</pubDate>{extra}</item>"


class Parse(unittest.TestCase):
    def one(self, xml, feed=WORLD):
        found = collect.parse_feed(xml, feed, NOW)
        self.assertEqual(len(found), 1)
        return found[0]

    def test_markup_entities_and_tracking(self):
        got = self.one(item("Nicaragua&#8217;s reach", "http://a.org/x?utm_source=rss&amp;b=1", text="<![CDATA[<img src='a'/><br />Fear &amp; flight. [&hellip;]]]>"))
        self.assertEqual((got["t"], got["u"], got["a"]), ("Nicaragua’s reach", "https://a.org/x", "Fear & flight. …"))

    def test_soft_hyphens_and_taz_tail(self):
        got = self.one(item("Po&#173;li&#173;zei", text="Ein Satz. mehr..."), GERMANY)
        self.assertEqual((got["t"], got["a"]), ("Polizei", "Ein Satz."))

    def test_nature(self):
        xml = "<item rdf:about='https://n.com/a'><title><![CDATA[Old teeth]]></title><link>https://n.com/a</link><content:encoded><![CDATA[<p>Nature, Published online: 23 December 2026; <a href='x'>doi:10.1038/d1</a></p>The teeth say much.]]></content:encoded><dc:date>%s</dc:date></item>"
        day = time.strftime("%Y-%m-%d", time.gmtime(NOW - 9 * 86400))
        self.assertEqual(self.one(xml % day, SCIENCE)["a"], "The teeth say much.")

    def test_dates(self):
        self.assertEqual(collect.parse_date("2026-12-31T16:56:50+01:00"), collect.parse_date("Thu, 31 Dec 2026 15:56:50 +0000"))
        self.assertIsNone(collect.parse_date("soon"))

    def test_dropped(self):
        for xml in (item("Old", date=formatdate(NOW - 90000)), item("Match", extra="<category><![CDATA[Sport]]></category>"), item("Latest news bulletin | Morning"), item("", "https://a.org/2"), item("Bad link", "javascript:alert(1)")):
            self.assertEqual(collect.parse_feed(xml, WORLD, NOW), [])

    def test_permanent_promos_dropped(self):
        for title in ("Entdecken Sie das ZDF-Nachrichtenstudio", "Aktuelle Pressemitteilungen des ZDF"):
            self.assertEqual(collect.parse_feed(item(title), GERMANY, NOW), [], title)
        self.one(item("ZDF baut sein Nachrichtenstudio um"), GERMANY)


class Merge(unittest.TestCase):
    def story(self, title, name, link, age=0):
        return {"c": 0, "s": [name], "t": title, "u": link, "a": "", "at": int(NOW - age)}

    def test_same_event(self):
        got = collect.merge([self.story("Russia and Ukraine swap 700 prisoners before truce", "A", "https://a/1"), self.story("Russia, Ukraine swap 700 prisoners ahead of New Year truce", "B", "https://b/1", 60)])
        self.assertEqual([s["s"] for s in got], [["A", "B"]])

    def test_different_events_and_same_link(self):
        got = collect.merge([self.story("Russia and Ukraine swap 700 prisoners", "A", "https://a/1"), self.story("Russia and Ukraine accuse each other of breaches", "B", "https://b/1"), self.story("Other words entirely", "C", "https://a/1")])
        self.assertEqual(sorted(s["s"] for s in got), [["A", "C"], ["B"]])


class Main(unittest.TestCase):
    def test_one_broken_feed(self):
        def fetch(feed, now):
            return ([], "HTTPError: 403") if feed["name"] == "WSJ" else (collect.parse_feed(item(f"Story of {feed['name']}", f"https://a.org/{feed['name']}".replace(" ", "-")), feed, now), None)
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(collect, "fetch", fetch):
            collect.main(f"{folder}/p/news.json")
            got = json.loads(Path(f"{folder}/p/news.json").read_text("utf-8"))
        self.assertEqual(list(got["failed"]), ["WSJ"])
        self.assertEqual(len(got["stories"]), 21)

    def test_remembers_recent_stories_only(self):
        with tempfile.TemporaryDirectory() as folder:
            last = Path(folder, "last.json")
            last.write_text(json.dumps({"stories": [{"c": 0, "s": ["A"], "t": "New", "u": "https://a/1", "a": "", "at": NOW - 60}, {"c": 0, "s": ["A"], "t": "Old", "u": "https://a/2", "a": "", "at": NOW - 90000}]}))
            self.assertEqual([s["t"] for s in collect.remembered(last.as_uri(), NOW)], ["New"])
        self.assertEqual(collect.remembered(None, NOW), [])

    def test_all_broken_keeps_the_old_file(self):
        with mock.patch.object(collect, "fetch", lambda feed, now: ([], "down")), self.assertRaises(SystemExit):
            collect.main("/nonexistent/news.json")


if __name__ == "__main__":
    unittest.main()
