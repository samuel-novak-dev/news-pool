"""Read every feed in feeds.json, pool the stories, merge repeats, and write one news.json.

Standard library only. The widget scores and filters; this script only collects.
"""
import html
import json
import os
import re
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

CATS = ["World", "EU", "Germany", "Slovakia", "AI", "Science"]
HOURS = {"World": 24, "EU": 24, "Germany": 24, "Slovakia": 24, "AI": 168, "Science": 336}
AGENT = "news-pool/1.0 (personal feed reader)"
MAX_BYTES = 4_000_000
SKIP_TITLE = re.compile(r"^(Latest news bulletin|(Author|Publisher) Correction|Shooty:|Entdecken Sie das ZDF-Nachrichtenstudio|Aktuelle Pressemitteilungen des ZDF)", re.I)  # ZDF gives its 2 promos a fresh date in each reply
SKIP_TAG = {"sport", "sports", "tv shows", "lifestyle"}


def plain(text):
    """Feed markup to one line of plain text."""
    text = re.sub(r"<!\[CDATA\[|\]\]>", "", text)
    text = re.sub(r"<[^>]*>", " ", html.unescape(text))
    return re.sub(r"\s+", " ", html.unescape(text).replace("\u00ad", "")).strip()


def tag(item, name):
    found = re.search(rf"<{name}(?:\s[^>]*)?>(.*?)</{name}>", item, re.S)
    return found.group(1) if found else ""


def cut(text, size):
    if len(text) <= size:
        return text
    at = text.rfind(" ", 0, size)
    return re.sub(r"[\s,;:.–-]+$", "", text[: at if at > size / 2 else size - 1]) + "…"


def parse_date(text):
    """RSS dates (RFC 822) or ISO 8601. A bare day counts as noon UTC."""
    if re.fullmatch(r"\d{4}-\d\d-\d\d", text):
        text += "T12:00:00+00:00"
    try:
        date = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        try:
            date = parsedate_to_datetime(text)
        except (TypeError, ValueError):
            return None
    return (date if date.tzinfo else date.replace(tzinfo=timezone.utc)).timestamp()


def abstract(item, title):
    text = plain(tag(item, "description") or tag(item, "content:encoded"))
    text = re.sub(r"^Nature, Published online: [^;]*; ?doi: ?\S+ ?", "", text)
    text = re.sub(r" ?The post .{0,300} appeared first on .*$", "", text)
    text = re.sub(r" ?mehr ?(\.\.\.|…)$", "", text)
    text = re.sub(r"\[(…|\.\.\.|allAfrica)\]", "…", text).strip()
    return "" if text in (title, "…") else cut(text, 420)


def parse_feed(xml, feed, now):
    stories = []
    for item in re.findall(r"<item[\s>].*?</item>", xml, re.S):
        title = plain(tag(item, "title"))
        link = re.sub(r"[?#].*$", "", re.sub(r"^http:", "https:", plain(tag(item, "link"))))
        tags = {plain(t).lower() for t in re.findall(r"<category[^>]*>(.*?)</category>", item, re.S)}
        if not title or not re.match(r"https://[^/]+/.", link) or tags & SKIP_TAG or SKIP_TITLE.match(title):
            continue
        at = min(parse_date(plain(tag(item, "pubDate") or tag(item, "dc:date"))) or now, now)
        if now - at < HOURS[feed["cat"]] * 3600:
            stories.append({"c": CATS.index(feed["cat"]), "s": [feed["name"]], "t": cut(title, 150), "u": link, "a": abstract(item, title), "at": int(at)})
    return stories


def fetch(feed, now):
    for attempt in range(2):
        try:
            request = urllib.request.Request(feed["url"], headers={"User-Agent": AGENT, "Accept": "application/rss+xml, application/xml, text/xml, */*;q=0.5"})
            with urllib.request.urlopen(request, timeout=25) as reply:
                xml = reply.read(MAX_BYTES).decode(reply.headers.get_content_charset() or "utf-8", "replace")
            stories = parse_feed(xml, feed, now)
            return stories, None if "<item" in xml else "no items in the reply"
        except Exception as error:  # one broken feed must not stop the others
            problem = f"{type(error).__name__}: {error}"
            time.sleep(2)
    return [], problem


def words(title):
    return {w for w in re.findall(r"\w+", title.lower()) if len(w) > 3 or w.isdigit()}


def merge(stories):
    """Merge the same link, and titles that share most of their words within a day.

    This finds repeats in one language. Claude, in the widget, merges across languages.
    """
    kept, links = [], {}
    for story in sorted(stories, key=lambda s: -s["at"]):
        mine, twin = words(story["t"]), links.get(story["u"])
        for other, theirs in kept if not twin else []:
            shared = len(mine & theirs)
            if shared >= 4 and shared / min(len(mine), len(theirs)) >= 0.7 and abs(other["at"] - story["at"]) < 86400:
                twin = other
                break
        if twin:
            twin["s"] += [name for name in story["s"] if name not in twin["s"]]
            twin["a"] = twin["a"] or story["a"]
        else:
            kept.append((story, mine))
            twin = story
        links[story["u"]] = twin
    return [story for story, _ in kept]


def remembered(address, now):
    """The stories of the last file that are still recent. Short feeds drop a story after a few hours."""
    try:
        if not address:
            return []
        with urllib.request.urlopen(urllib.request.Request(address, headers={"User-Agent": AGENT}), timeout=25) as reply:
            old = json.loads(reply.read(MAX_BYTES))["stories"]
        return [s for s in old if now - s["at"] < HOURS[CATS[s["c"]]] * 3600]
    except Exception as error:  # the first run has no last file
        print(f"no last file: {type(error).__name__}: {error}")
        return []


def main(out):
    now, feeds = time.time(), json.loads(Path(__file__).with_name("feeds.json").read_text("utf-8"))
    with ThreadPoolExecutor(8) as pool:
        results = list(pool.map(lambda feed: fetch(feed, now), feeds))
    failed = {}
    for feed, (stories, problem) in zip(feeds, results):
        print(f"{feed['name']:17} {len(stories):4} recent" + (f"  FAILED {problem}" if problem else ""))
        if problem:
            failed[feed["name"]] = problem[:120]
    every = [story for stories, _ in results for story in stories]
    if not every:
        sys.exit("no feed gave a story, so the old file stays")
    old = remembered(os.environ.get("LAST_FILE"), now)
    pooled = merge(every + old)
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    Path(out).write_text(json.dumps({"at": int(now), "failed": failed, "stories": pooled}, ensure_ascii=False, separators=(",", ":")), "utf-8")
    print(f"{len(every)} recent stories and {len(old)} remembered, {len(pooled)} after merging, {Path(out).stat().st_size // 1000} KB")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "public/news.json")
