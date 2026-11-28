"""Used by GitHub's build: adds the downloads page and version.json to the website.

    python site_extras.py SITE_DIR

Reads BUILD_NUMBER and GITHUB_REPOSITORY from the environment. Not needed to play."""
import datetime
import html
import json
import os
import re
import sys

site = sys.argv[1] if len(sys.argv) > 1 else "site"
build = os.environ.get("BUILD_NUMBER", "0")
repo = os.environ.get("GITHUB_REPOSITORY", "saltyscruffy/Iron-Feud")
version = re.search(r'GAME_VERSION = "([^"]+)"', open("ironfeud.py", encoding="utf-8").read()).group(1)
date = datetime.datetime.now(datetime.timezone.utc).strftime("%d %b %Y")
rel = f"https://github.com/{repo}/releases/latest/download/"
apk = os.path.isfile(os.path.join(site, "IronFeud-Android.apk"))

notes = []
if os.path.isfile("CHANGES.md"):   # the newest section of CHANGES.md: what's new, in players' words
    sec = re.split(r"^## .*$", open("CHANGES.md", encoding="utf-8").read(), flags=re.M)
    if len(sec) > 1:
        notes = [ln.strip()[2:].strip() for ln in sec[1].splitlines() if ln.strip().startswith("- ")][:8]
json.dump({"version": version, "build": int(build) if build.isdigit() else 0, "date": date,
           "notes": notes, "downloads": "downloads.html"}, open(os.path.join(site, "version.json"), "w"))


def card(icon, title, sub, href, label, note):
    return f"""<div class="c"><div class="i">{icon}</div><div class="t"><b>{title}</b><span>{sub}</span></div>
<a class="b" href="{html.escape(href)}">{label}</a><p>{note}</p></div>"""


cards = [
    card("🌐", "Play in your browser", "Any computer, tablet or phone", "./", "▶ Play now",
         "Nothing to install. The first visit downloads about 10&nbsp;MB, then it starts quickly and works offline. "
         "On iPhone or iPad: <b>Share → Add to Home Screen</b> for an app icon."),
]
if apk:
    cards.append(card("🤖", "Android", "Phones and tablets", "IronFeud-Android.apk", "⬇ Download the app",
                      "Open the downloaded file and tap <b>Install</b>. If Android asks, allow installs from your browser. "
                      "It isn't from the Play Store, so Android may warn you - that's expected. "
                      "When there's a new version, uninstall the old one first if it won't install over it."))
cards += [
    card("🪟", "Windows", "Windows 10 and 11", rel + "IronFeud-Windows.zip", "⬇ Download for Windows",
         "Unzip it and run <b>IronFeud.exe</b> from inside the folder. If SmartScreen warns you, "
         "choose <b>More info → Run anyway</b>."),
    card("🍎", "Mac with Apple chip", "M1, M2, M3, M4 and newer", rel + "IronFeud-Mac-AppleSilicon.zip", "⬇ Download for Mac",
         "Unzip it, move <b>Iron Feud.app</b> to Applications, then right-click it and choose <b>Open</b> the first time."),
    card("🍏", "Mac with Intel chip", "Older Macs", rel + "IronFeud-Mac-Intel.zip", "⬇ Download for Intel Mac",
         "Not sure which Mac you have? Apple menu → <b>About This Mac</b>: it says <i>Chip: Apple…</i> or <i>Processor: Intel…</i>."),
]

page = f"""<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Download Iron Feud</title><link rel="icon" href="icon-192.png">
<style>
html{{background:#0d1014}}body{{margin:0;min-height:100vh;font:16px/1.45 system-ui,sans-serif;background:radial-gradient(circle at 50% 0,#2a2216,#0d1014 640px) no-repeat #0d1014;color:#e8e2d0}}
main{{max-width:620px;margin:0 auto;padding:34px 18px 60px}}
header{{text-align:center;margin-bottom:22px}}header img{{width:88px;border-radius:20px;box-shadow:0 10px 30px #0008}}
h1{{font:800 34px Georgia,serif;letter-spacing:.08em;color:#e8c77a;margin:10px 0 2px}}.v{{color:#a9a290;font-size:14px}}
.c{{background:rgba(20,24,31,.92);border:1px solid #3b3222;border-radius:14px;padding:14px 16px;margin:12px 0;display:grid;grid-template-columns:44px 1fr auto;gap:4px 12px;align-items:center}}
.i{{font-size:30px;grid-row:span 1}}.t b{{display:block;font-size:17px}}.t span{{color:#a9a290;font-size:14px}}
.b{{background:#b8862f;color:#fff;text-decoration:none;font-weight:700;padding:10px 14px;border-radius:10px;white-space:nowrap}}.b:hover{{background:#d19a38}}
.c p{{grid-column:1/-1;margin:6px 0 0;color:#bdb6a3;font-size:14px}}
.n{{display:block}}.n ul{{margin:8px 0 0;padding-left:20px;color:#d6cfbb;font-size:14px}}.n li{{margin:3px 0}}
footer{{text-align:center;color:#8a8473;font-size:13px;margin-top:26px}}footer a{{color:#e2b65a}}
@media(max-width:480px){{.c{{grid-template-columns:40px 1fr}}.b{{grid-column:1/-1;text-align:center}}}}
</style><main><header><img src="icon-192.png" alt=""><h1>IRON FEUD</h1>
<div class="v">Version {html.escape(version)} · build {html.escape(build)} · {date}</div></header>
{''.join(cards)}
{('<div class="c n"><div class="t"><b>What&#39;s new</b></div><ul>' + ''.join(f'<li>{html.escape(x)}</li>' for x in notes) + '</ul></div>') if notes else ''}
<footer>Found a bug or have an idea? Use <b>💬 Send feedback</b> in the game's menu.<br>
<a href="https://github.com/{html.escape(repo)}">Source on GitHub</a></footer></main></html>"""
open(os.path.join(site, "downloads.html"), "w", encoding="utf-8").write(page)
# the old Android link keeps working
open(os.path.join(site, "android.html"), "w").write('<!doctype html><meta http-equiv="refresh" content="0;url=downloads.html">'
                                                     '<a href="downloads.html">Download Iron Feud</a>')
print("site extras: version", version, "build", build, "android" if apk else "no android")
