"""Used by GitHub's build: writes the build number and the website address into ironfeud.py,
so the game knows which build it is and where to look for a newer one. Not needed to play."""
import os

p = "ironfeud.py"
s = open(p, "rb").read().decode("utf-8")
n = os.environ.get("BUILD_NUMBER", "").strip()
site = os.environ.get("SITE_URL", "").strip()
if n:
    s = s.replace('BUILD = "dev"', f'BUILD = "{n}"', 1)
if site:
    s = s.replace('SITE_URL = ""', f'SITE_URL = "{site.rstrip("/")}/"', 1)
if os.path.isfile("voice/narration.json"):   # the recorded intro narration, built into the page
    import json
    clips = json.load(open("voice/narration.json", encoding="utf-8")).get("clips") or {}
    if clips and "/*VO*/null" in s:
        s = s.replace("/*VO*/null", json.dumps(clips, separators=(",", ":"), ensure_ascii=True).replace("</", "<\\/"), 1)
        print("narration:", len(clips), "clips")
if os.path.isfile("voice/index.json") and "/*VOIDX*/[]" in s:   # which lesson and story lines have a recording
    import json
    ids = json.load(open("voice/index.json"))
    s = s.replace("/*VOIDX*/[]", json.dumps(ids, separators=(",", ":")), 1)
    print("narration lines:", len(ids))
open(p, "wb").write(s.encode("utf-8"))
print("stamped build", n or "dev", "site", site or "(none)")
