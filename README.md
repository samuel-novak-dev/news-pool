# news-pool

Collects news for the iPhone widget "Filtered News". Every 5 hours a GitHub Action reads every feed in `feeds.json`, pools the stories, merges repeats and publishes one file, `news.json`. The widget reads that file; Claude scores and filters the stories there.

- **Add or remove an outlet:** edit `feeds.json`. `cat` is the likely category: World, EU, Germany, Slovakia, AI or Science. Claude can move a story to another one.
- **Run it now:** Actions → Collect news → Run workflow. The log lists how many recent stories each feed gave, and which feeds failed.
- **Run it on your computer:** `python3 collect.py news.json`. It needs Python 3.11 or later and no packages. Tests: `python3 -m unittest`.

`news.json` is readable by anyone who has its address. It holds only published headlines, abstracts and links, and no personal data.

Stories stay for 24 hours, AI for 7 days and Science for 14 days (`HOURS` in `collect.py`).

GitHub can pause a scheduled workflow in a public repository after 60 days without a commit. It sends an email first, and one click turns it on again.
