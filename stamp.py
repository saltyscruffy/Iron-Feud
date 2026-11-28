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
open(p, "wb").write(s.encode("utf-8"))
print("stamped build", n or "dev", "site", site or "(none)")
