#!/usr/bin/env python3
"""
Iron Feud (home edition)
------------------------
Four kingdoms of little Ironlings fight over an island. Each kingdom is commanded by
an AI model (Claude, OpenAI, Grok, a local Ollama model...) or by a built-in bot.
On a set day a dragon egg appears: carry it home, keep it for some days, and your
kingdom gets a dragon.

Standard library only (Python 3.9+). No pip installs needed.

    python ironfeud.py                 # opens the viewer at http://localhost:8765
    python ironfeud.py --headless      # just runs a game in the terminal
    python ironfeud.py --config my.json --seed 42

On first run a ironfeud_config.json is written next to this file. Edit it to
choose models and set safety limits. API keys are read from environment
variables (or a .env file next to this script).
"""

import argparse
import base64
import gzip
import math
import json
import os
import random
import re
import secrets
import sys
import threading
import time
import traceback
import urllib.error
import urllib.request
from collections import deque
import heapq
try:
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
except ImportError:   # a stripped-down Python (the web version) may lack the web server: the page only needs the handler
    ThreadingHTTPServer = None

    class BaseHTTPRequestHandler:
        def send_response(self, code, message=None):
            self._hb = [f"HTTP/1.1 {code} OK"]

        def send_header(self, k, v):
            self._hb.append(f"{k}: {v}")

        def end_headers(self):
            self.wfile.write(("\r\n".join(self._hb) + "\r\n\r\n").encode("latin-1"))

# When packaged as IronFeud.exe (PyInstaller), keep config, keys and logs next to the .exe
if getattr(sys, "frozen", False) and sys.platform == "darwin":
    # the Mac app: macOS may run a downloaded app from a read-only spot, so settings, keys and saves live in Documents
    HERE = os.path.join(os.path.expanduser("~"), "Documents", "Iron Feud")
    os.makedirs(HERE, exist_ok=True)
elif getattr(sys, "frozen", False):
    HERE = os.path.dirname(os.path.abspath(sys.executable))
else:
    HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(HERE, "ironfeud_config.json")
ENV_PATH = os.path.join(HERE, ".env")

# --------------------------------------------------------------------------
# Config
# --------------------------------------------------------------------------

DEFAULT_CONFIG = {
    "_readme": "provider: 'bot' (free, built-in), 'anthropic', or 'openai' (any OpenAI-compatible API: OpenAI, xAI/Grok, Ollama, LM Studio, OpenRouter). api_key_env names the environment variable holding the key.",
    "map_size": 16,
    "villages": 8,
    "max_days": 200,
    "turn_timer": 0,
    "eggs": True,
    "egg_day": 40,
    "win_domination": True,
    "domination_share": 60,
    "domination_days": 10,
    "win_wonder": True,
    "wonder_cost": 350,
    "wonder_days": 20,
    "hatch_days": 12,
    "turn_delay_seconds": 0.6,
    "max_output_tokens": 1500,
    "max_ai_calls_per_kingdom": 250,
    "request_timeout_seconds": 120,
    "allow_phones": False,
    "siege_blocks_training": True,
    "autosave_days": 5,
    "mode": "standard",
    "map_type": "continent",
    "liege": -1,
    "tribute_percent": 25,
    "rebel_hold_days": 10,
    "difficulty": "normal",
    "quests": True,
    "vassals": True,
    "barbarians": True,
    "world_events": True,
    "seasons": True,
    "seed": 0,
    "kingdoms": [
        {"name": "Caesar", "civ": "romans", "color": "#b3261e", "provider": "bot", "model": "",
         "base_url": "", "api_key_env": ""},
        {"name": "Boudica", "civ": "britons", "color": "#2b6cb0", "provider": "bot", "model": "",
         "base_url": "", "api_key_env": ""},
        {"name": "Genghis Khan", "civ": "mongols", "color": "#e07b00", "provider": "bot", "model": "",
         "base_url": "", "api_key_env": ""},
        {"name": "Cleopatra", "civ": "egyptians", "color": "#1aa39a", "provider": "bot", "model": "",
         "base_url": "", "api_key_env": ""},
    ],
}

# The civilizations a kingdom can be. The capital bonus only works while the kingdom holds its own capital.
CIVS = {
    "romans":    dict(people="Romans", leader="Caesar", full="Julius Caesar", color="#b3261e", capital="Roma",
                      bonus="Forum: the capital earns +1 star every third day"),
    "britons":   dict(people="Britons", leader="Boudica", full="Boudica", color="#2b6cb0", capital="Camulodunum",
                      bonus="Hillfort: Ironlings defending the capital get x2 (x2.2 behind walls) instead of x1.5"),
    "mongols":   dict(people="Mongols", leader="Genghis Khan", full="Genghis Khan", color="#e07b00", capital="Karakorum",
                      bonus="Great Stables: knights and horsemen trained in the capital cost 3 stars (once Stables are researched)"),
    "egyptians": dict(people="Egyptians", leader="Cleopatra", full="Cleopatra", color="#1aa39a", capital="Alexandria",
                      bonus="Granary of the Nile: the capital gives +2 food"),
    "franks":    dict(people="Franks", leader="Charlemagne", full="Charlemagne", color="#6d3fc0", capital="Aachen",
                      bonus="Cathedral: Ironlings in the capital heal 5 a day (instead of 3)"),
    "norse":     dict(people="Norse", leader="Harald", full="Harald Hardrada", color="#3a3f47", capital="Trondheim",
                      bonus="Longhouse: warriors trained in the capital cost 1 star (instead of 2)"),
    "japanese":  dict(people="Japanese", leader="Nobunaga", full="Oda Nobunaga", color="#d6336c", capital="Kyoto",
                      bonus="Castle: the capital starts the game with its walls built"),
    "persians":  dict(people="Persians", leader="Cyrus", full="Cyrus the Great", color="#2f9e44", capital="Pasargadae",
                      bonus="Satrapies: defenders and archers trained in the capital cost 1 star less"),
}
CIVS["barbarians"] = dict(people="Barbarians", leader="Barbarians", full="the barbarian warbands", color="#5a4632",
                          capital="-", bonus="Raiders from the wild camps. They serve no kingdom and attack everyone.")
CIVS["undead"] = dict(people="Undead", leader="The Lich", full="the restless dead", color="#6f8a3c",
                      capital="-", bonus="The dead never stop coming. They grow stronger and more numerous every few days.")
CIV_ORDER = ["romans", "britons", "mongols", "egyptians", "franks", "norse", "japanese", "persians"]
OLD_DEFAULT_NAMES = {"claude", "openai", "meta", "grok", "gemini", "mistral", "deepseek", "qwen",
                     "kingdom a", "kingdom b", "kingdom c", "kingdom d"}


def load_dotenv(path):
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k, v = k.strip(), v.strip().strip('"').strip("'")
            os.environ.setdefault(k, v)


PROVIDERS = ("bot", "anthropic", "openai", "human")
MAP_TYPES = ("continent", "isles", "two_shores", "highlands", "king_hill", "delta", "frozen", "pangaea", "custom")
MAP_NAMES = {"continent": "The Continent", "isles": "The Isles", "two_shores": "Two Shores", "highlands": "Highlands",
             "king_hill": "King of the Hill", "delta": "River Delta", "frozen": "Frozen North", "pangaea": "Pangaea Rising", "custom": "Custom map"}
WINTER_EVERY, WINTER_LENGTH = 20, 5   # Frozen North: a 5-day winter every 20 days
SEASON_LENGTH = 10       # other maps: spring, summer, autumn and winter, 10 days each
SEASONS = ("spring", "summer", "autumn", "winter")
SEASON_NOTE = {"spring": "🌸 SPRING: fresh grass and blossom. Normal food.",
               "summer": "☀ SUMMER: the harvest is in - every kingdom gets a quarter more food.",
               "autumn": "🍂 AUTUMN: the leaves turn. Normal food - stock up before the winter.",
               "winter": "❄ WINTER: a third less food, ships and warships move 1 less in the rough seas, and merchants stay in port."}
BRIDGE_DAYS = (30, 60)                # Pangaea Rising: land bridges rise on these days
HOLY_INCOME, HOLY_WEIGHT = 5, 3       # King of the Hill: the Holy City pays +5 stars and counts as 3 cities
HILL_DAYS = 20                        # ... and whoever holds it this many days in a row wins (no wonders on that map)
TEAM_DOMINATION = 75   # a team needs at least this share of the cities to win by domination   # one big island, or The Isles (every kingdom on its own island)


def clean_config(d):
    """Validate and clamp a config dict (from the file or the Settings screen)."""
    def num(key, lo, hi, typ=int):
        try:
            v = typ(d.get(key, DEFAULT_CONFIG[key]))
        except (TypeError, ValueError):
            v = DEFAULT_CONFIG[key]
        return max(lo, min(hi, v))
    out = {"_readme": DEFAULT_CONFIG["_readme"]}
    out["map_size"] = num("map_size", 12, 64)
    out["villages"] = num("villages", 0, 120)
    out["max_days"] = num("max_days", 20, 1000)
    out["turn_timer"] = num("turn_timer", 0, 3600)   # seconds a human has for a turn (0 = no limit)
    out["eggs"] = bool(d.get("eggs", True))
    out["egg_day"] = num("egg_day", 1, out["max_days"])
    out["win_domination"] = bool(d.get("win_domination", True))
    out["domination_share"] = num("domination_share", 30, 100)
    out["domination_days"] = num("domination_days", 1, 100)
    out["win_wonder"] = bool(d.get("win_wonder", True))
    out["wonder_cost"] = num("wonder_cost", 5, 10000)
    out["wonder_days"] = num("wonder_days", 1, 100)
    out["hatch_days"] = num("hatch_days", 1, 50)
    out["turn_delay_seconds"] = num("turn_delay_seconds", 0.0, 10.0, float)
    out["max_output_tokens"] = num("max_output_tokens", 200, 8000)
    out["max_ai_calls_per_kingdom"] = num("max_ai_calls_per_kingdom", 0, 5000)
    out["request_timeout_seconds"] = num("request_timeout_seconds", 10, 600)
    out["allow_phones"] = bool(d.get("allow_phones", False))
    relay = str(d.get("relay_url") or "").strip().rstrip("/")
    out["relay_url"] = relay if re.match(r"^https?://[\w.-]+(:\d+)?(/[\w./-]*)?$", relay) else ""   # the online relay, remembered
    out["siege_blocks_training"] = bool(d.get("siege_blocks_training", True))
    out["autosave_days"] = num("autosave_days", 1, 100)
    out["mode"] = d.get("mode") if d.get("mode") in ("rebellion", "zombie") else "standard"
    out["map_type"] = d.get("map_type") if d.get("map_type") in MAP_TYPES else "continent"
    if out["map_type"] == "king_hill":   # the Holy City replaces the wonder
        out["win_wonder"] = False
    if out["map_type"] == "isles":   # The Isles is a death match: no wonders, no domination - only conquest
        out["win_wonder"] = False
        out["win_domination"] = False
    if out["mode"] == "zombie":   # an endurance test: survive to the day limit, nothing else
        out["win_wonder"] = out["win_domination"] = False
        if out["map_type"] in ("isles", "pangaea"):
            out["map_type"] = "continent"
    if out["map_type"] == "custom":
        cm = clean_custom_map(d.get("custom_map"))
        if cm:
            out["custom_map"] = cm
            out["map_size"] = cm["size"]
            out["villages"] = len(cm["villages"])
        else:
            out["map_type"] = "continent"
    out["lesson"] = d.get("lesson") if d.get("lesson") in LESSONS else None
    out["liege"] = num("liege", -1, 7)
    out["tribute_percent"] = num("tribute_percent", 0, 75)
    out["rebel_hold_days"] = num("rebel_hold_days", 1, 100)
    out["quests"] = bool(d.get("quests", True))
    out["vassals"] = bool(d.get("vassals", True))
    out["barbarians"] = bool(d.get("barbarians", True))
    out["world_events"] = bool(d.get("world_events", True))
    out["seasons"] = bool(d.get("seasons", True))
    out["difficulty"] = d.get("difficulty") if d.get("difficulty") in ("easy", "normal", "hard") else "normal"
    out["seed"] = num("seed", 0, 999999999)
    ks, names = [], set()
    for kc in (d.get("kingdoms") or [])[:8]:
        if not isinstance(kc, dict):
            continue
        name = re.sub(r"[^\w \-]", "", str(kc.get("name", "")).strip())[:20] or f"Kingdom {len(ks) + 1}"
        while name.lower() in names:
            name += "+"
        names.add(name.lower())
        color = str(kc.get("color", "#888888"))
        if not re.fullmatch(r"#[0-9a-fA-F]{6}", color):
            color = "#888888"
        prov = kc.get("provider", "bot") if kc.get("provider") in PROVIDERS or (d.get("lesson") in LESSONS and kc.get("provider") == "dummy") else "bot"
        used = {k2["civ"] for k2 in ks}
        civ = kc.get("civ") if kc.get("civ") in CIV_ORDER and kc.get("civ") not in used else None
        if civ is None:
            civ = next(c2 for c2 in CIV_ORDER if c2 not in used)
        if name.lower().rstrip("+") in OLD_DEFAULT_NAMES:   # kingdoms used to be named after AI labs
            name, color = CIVS[civ]["leader"], CIVS[civ]["color"]
            names.add(name.lower())
        env = re.sub(r"[^A-Za-z0-9_]", "", str(kc.get("api_key_env", "")))[:60]
        kd = dict(name=name, civ=civ, color=color, provider=prov, model=str(kc.get("model", ""))[:120],
                  base_url=str(kc.get("base_url", "")).strip()[:300], api_key_env=env)
        try:
            tm = int(kc.get("team")) if kc.get("team") not in (None, "") else None
        except (TypeError, ValueError):
            tm = None
        if tm is not None and 1 <= tm <= 4:
            kd["team"] = tm
        for f in ("people", "hero", "capital"):   # your own names for the civilization, its hero and its capital
            v = re.sub(r"[^\w \-'.]", "", str(kc.get(f) or "")).strip()[:30]
            if v:
                kd[f] = v
        ks.append(kd)
    if len(ks) < 2:
        raise ValueError("You need at least 2 kingdoms.")
    if out["mode"] == "zombie":
        for kd in ks:   # all the living stand together
            kd["team"] = 1
        out["vassals"] = False
        out["barbarians"] = True
    elif out["mode"] == "rebellion" or len({kd.get("team") for kd in ks if kd.get("team")}) < 2 \
            or any(not kd.get("team") for kd in ks):
        for kd in ks:   # teams need every kingdom on a team, and at least two teams (and no Rebellion)
            kd.pop("team", None)
    else:
        out["vassals"] = False   # team games are team against team: no vassal kingdoms
    out["kingdoms"] = ks
    if out["liege"] >= len(ks):
        out["liege"] = -1
    return out


def save_config(cfg, path):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2)


def save_env_keys(keys, path):
    """Store API keys in the .env file next to the game (only on this PC). Empty values are ignored."""
    keys = {k: v.strip() for k, v in keys.items() if re.fullmatch(r"[A-Za-z0-9_]+", k or "") and str(v).strip()}
    if not keys:
        return
    lines = []
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            lines = f.read().splitlines()
    seen = set()
    for n, line in enumerate(lines):
        k = line.split("=", 1)[0].strip()
        if k in keys:
            lines[n] = f"{k}={keys[k]}"
            seen.add(k)
    lines += [f"{k}={v}" for k, v in keys.items() if k not in seen]
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    for k, v in keys.items():
        os.environ[k] = v


def load_config(path):
    old = os.path.join(os.path.dirname(path) or ".", "blobwars_config.json")   # the game used to be called Blob Wars
    if not os.path.exists(path) and os.path.exists(old):
        import shutil
        shutil.copyfile(old, path)
        print(f"Carried your settings over from {old}")
    if not os.path.exists(path):
        with open(path, "w", encoding="utf-8") as f:
            json.dump(DEFAULT_CONFIG, f, indent=2)
        print(f"Created {path} - all kingdoms start as the free bot. Use the Settings button in the game to add AI models.")
    try:
        with open(path, encoding="utf-8") as f:
            cfg = json.load(f)
        merged = dict(DEFAULT_CONFIG)
        merged.update(cfg)
        return clean_config(merged)
    except (ValueError, OSError) as e:
        print(f"Problem with {path}: {e}\nUsing the default settings instead (fix them in the Settings screen).")
        return clean_config(DEFAULT_CONFIG)


# --------------------------------------------------------------------------
# Game rules
# --------------------------------------------------------------------------

# Rebellion mode: how strong the liege's empire starts
LIEGE_SHARE = 0.6          # share of the neutral villages the liege rules at the start (the closest ones)
LIEGE_WALLS = 0.75         # chance each of those villages starts with walls
LIEGE_STARS = 25
JOIN_BELOW = 45           # a vassal with loyalty under this joins a rebellion
LOYAL_FROM = 70           # ...and one with at least this much fights for the empire
LIEGE_ARMY = ("knight", "warrior", "archer", "defender", "warrior", "archer")

GAME_VERSION = "3.5"
BUILD = "dev"          # GitHub's build fills in the build number, so players can be told when a newer one is out
SITE_URL = ""          # ... and the website address, where version.json and the downloads page live
DEFAULT_RELAY = "https://ironfeud-relay.onrender.com"     # the relay friends play through, and where feedback is sent (set once it's live)
CRASHES = []           # the last few things that went wrong, for the crash report


def note_crash(where):
    """Something went wrong: keep the details for a report instead of letting the game die."""
    tb = traceback.format_exc()
    traceback.print_exc()
    last = [ln for ln in tb.strip().splitlines() if ln.strip()][-1:] or ["unknown error"]
    CRASHES.append(dict(n=(CRASHES[-1]["n"] + 1) if CRASHES else 1, t=time.strftime("%Y-%m-%d %H:%M:%S"),
                        where=where, msg=last[0][:300], tb=tb[-5000:], version=GAME_VERSION, build=BUILD))
    del CRASHES[:-8]
SAVE_VERSION = 8


def migrate_save(d):
    """Bring an older save up to date. Each future change to the save format adds a step here,
    so a campaign started on an older version keeps working after an update."""
    v = int(d.get("save_version", 0))
    if v > SAVE_VERSION:
        raise ValueError("This save was made by a newer version of the game - please update.")
    if v < 2:   # 1.3 -> 1.4: resources, farms and ruins were added
        d["resources"], d["farms"], d["ruins"] = [], [], []
        v = 2
    if v < 3:   # 1.4 -> 1.5: civilizations, rivers and the Rebellion mode
        d.setdefault("diplomacy", None)
        for n, kd in enumerate(d.get("kingdoms", [])):
            kd.setdefault("civ", CIV_ORDER[n % len(CIV_ORDER)])
        for c in d.get("cities", []):
            if c.get("capital_of") is not None:
                c.setdefault("civ", d["kingdoms"][c["capital_of"]]["civ"])
        v = 3
    if v < 4:   # 1.6 -> 1.7: missions, quests and Ironling ranks
        d.setdefault("quest_state", None)
        v = 4
    if v < 5:   # 1.7 -> 1.8: Lords and vassal kingdoms (new diplomacy fields start empty)
        v = 5
    if v < 6:   # 1.8 -> 1.9: horsemen, barbarians and world events (an old game simply has none)
        d.setdefault("wild", None)
        v = 6
    if v < 7:   # 2.1 -> 2.2: names, heroes, builders, resources, research and relics (filled in on load)
        d.setdefault("eco", None)
        v = 7
    d["save_version"] = SAVE_VERSION
    return d


SAVE_DIR = os.path.join(HERE, "saves")


def list_saves():
    out = []
    if os.path.isdir(SAVE_DIR):
        for fn in os.listdir(SAVE_DIR):
            if fn.endswith(".json"):
                path = os.path.join(SAVE_DIR, fn)
                try:
                    with open(path, encoding="utf-8") as f:
                        d = json.load(f)
                    out.append(dict(name=fn[:-5], day=d.get("day"), saved_at=d.get("saved_at"), over=d.get("over"),
                                    map=d.get("N"), kingdoms=[k["name"] for k in d.get("kingdoms", [])],
                                    mtime=os.path.getmtime(path)))
                except (OSError, ValueError, KeyError):
                    continue
    return sorted(out, key=lambda x: -x["mtime"])


def safe_save_name(name):
    name = re.sub(r"[^A-Za-z0-9 _\-]", "", str(name or "")).strip()[:40]
    return name or time.strftime("game-%Y%m%d-%H%M")


def write_save(snapshot, name):
    os.makedirs(SAVE_DIR, exist_ok=True)
    path = os.path.join(SAVE_DIR, safe_save_name(name) + ".json")
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(snapshot, f)
    os.replace(tmp, path)   # never leaves a half-written save behind
    return path


MAP_DIR = os.path.join(HERE, "maps")
MAP_CHARS = set("~.f^r")


def clean_custom_map(m):
    """A map from the map editor, checked and tidied: square terrain of known tiles, cities and resources on the map."""
    if not isinstance(m, dict):
        return None
    try:
        rows = [str(r) for r in m.get("terrain") or []]
        n = len(rows)
        if not 8 <= n <= 64 or any(len(r) != n or set(r) - MAP_CHARS for r in rows):
            return None
        inb = lambda p: isinstance(p, (list, tuple)) and len(p) >= 2 and 0 <= int(p[0]) < n and 0 <= int(p[1]) < n
        caps = [[int(p[0]), int(p[1])] for p in (m.get("capitals") or []) if inb(p)][:8]
        vil = [[int(p[0]), int(p[1])] for p in (m.get("villages") or []) if inb(p) and [int(p[0]), int(p[1])] not in caps][:120]
        res = []
        for r in m.get("resources") or []:
            if inb(r) and len(r) >= 3 and r[2] in ("fish", "fruit", "ore"):
                res.append([int(r[0]), int(r[1]), r[2]])
        name = re.sub(r"[^\w '!-]", "", str(m.get("name") or "My map"))[:40].strip() or "My map"
        return dict(name=name, size=n, terrain=rows, capitals=caps, villages=vil, resources=res[:400],
                    author=re.sub(r"[^\w '-]", "", str(m.get("author") or ""))[:30])
    except (TypeError, ValueError):
        return None


def list_maps():
    out = []
    if os.path.isdir(MAP_DIR):
        for fn in os.listdir(MAP_DIR):
            if fn.endswith(".json"):
                try:
                    with open(os.path.join(MAP_DIR, fn), encoding="utf-8") as f:
                        m = clean_custom_map(json.load(f))
                    if m:
                        out.append(dict(file=fn[:-5], name=m["name"], size=m["size"], capitals=len(m["capitals"]),
                                        villages=len(m["villages"]), mtime=os.path.getmtime(os.path.join(MAP_DIR, fn))))
                except (OSError, ValueError):
                    continue
    return sorted(out, key=lambda x: -x["mtime"])


def read_map(name):
    with open(os.path.join(MAP_DIR, safe_save_name(name) + ".json"), encoding="utf-8") as f:
        return clean_custom_map(json.load(f))


def write_map(m):
    m = clean_custom_map(m)
    if not m:
        raise ValueError("that map isn't valid")
    os.makedirs(MAP_DIR, exist_ok=True)
    path = os.path.join(MAP_DIR, safe_save_name(m["name"]) + ".json")
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        json.dump(m, f)
    os.replace(path + ".tmp", path)
    return safe_save_name(m["name"])


def random_map_for_editor(size, kind, seed=None):
    """A ready-made island for the map editor to start from."""
    size = max(12, min(64, int(size)))
    kind = kind if kind in MAP_TYPES and kind != "custom" else "continent"
    cfg = clean_config(dict(DEFAULT_CONFIG, map_size=size, villages=max(4, size * size // 50), map_type=kind,
                            barbarians=False, quests=False))
    g = Game(cfg, seed or random.randrange(1, 10**9))
    return dict(name=MAP_NAMES.get(kind, "My map"), size=g.N, terrain=["".join(r) for r in g.terrain],
                capitals=[[c["x"], c["y"]] for c in g.cities if c["capital_of"] is not None],
                villages=[[c["x"], c["y"]] for c in g.cities if c["capital_of"] is None and not c.get("holy")],
                resources=[[p[0], p[1], r["kind"]] for p, r in sorted(g.resources.items())])


REPLAY_DIR = os.path.join(HERE, "replays")
FEEDBACK_DIR = os.path.join(HERE, "feedback")


def write_feedback(d):
    """A tester's note, kept as a text file in the feedback folder next to the game."""
    os.makedirs(FEEDBACK_DIR, exist_ok=True)
    kind = re.sub(r"[^a-z]", "", str(d.get("kind") or "note"))[:10] or "note"
    name = time.strftime("%Y-%m-%d %H%M%S") + f" {kind}"
    with open(os.path.join(FEEDBACK_DIR, name + ".txt"), "w", encoding="utf-8") as f:
        f.write(str(d.get("text") or "")[:20000])
    return name


def write_replay(game, name=None):
    r = game.replay_file()
    if not r:
        return None
    os.makedirs(REPLAY_DIR, exist_ok=True)
    who = game.kingdoms[game.winner]["name"] if game.over and game.winner is not None and game.winner < len(game.kingdoms) else ""
    nm = safe_save_name(name or f"{time.strftime('%Y-%m-%d %H%M')} {r.get('map_name') or ''} {('- ' + who + ' won') if who else ''}")
    path = os.path.join(REPLAY_DIR, nm + ".json")
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        json.dump(r, f, separators=(",", ":"))
    os.replace(path + ".tmp", path)
    return nm


def list_replays():
    out = []
    if os.path.isdir(REPLAY_DIR):
        for fn in os.listdir(REPLAY_DIR):
            if fn.endswith(".json"):
                p2 = os.path.join(REPLAY_DIR, fn)
                out.append(dict(name=fn[:-5], size=os.path.getsize(p2), mtime=os.path.getmtime(p2)))
    return sorted(out, key=lambda x: -x["mtime"])


def read_save(name):
    with open(os.path.join(SAVE_DIR, safe_save_name(name) + ".json"), encoding="utf-8") as f:
        return json.load(f)

UNIT_TYPES = {
    #            hp  atk def move range cost
    "warrior": dict(hp=14, atk=2, df=2, move=1, rng=1, cost=2),          # sturdy, must stand next to its target
    "archer":  dict(hp=8, atk=2, df=1, move=2, rng=3, cost=3,
                    fire_after_move=False),                               # shoots 3 tiles, but not in a turn it moved
    "horseman": dict(hp=14, atk=2, df=2, move=3, rng=1, cost=4),        # a warrior on a horse: same fight, rides 3
    "knight":  dict(hp=12, atk=3, df=1, move=2, rng=1, cost=5),
    "defender": dict(hp=15, atk=1, df=3, move=1, rng=1, cost=4),
    "warship": dict(hp=18, atk=3, df=2.5, move=3, rng=2, cost=6, naval=True, name="Warship",
                    desc="sails 3 and shoots 2 tiles; trained at a city with a harbour (6 stars + 2 wood); never leaves the water"),
    "scout_ship": dict(hp=10, atk=0, df=1, move=5, rng=1, cost=4, naval=True, scout=True, name="Scout ship",
                       desc="sails 5 and sees 4 tiles, but can't fight; trained at a harbour city (4 stars + 1 wood)"),
    "zombie":  dict(hp=8, atk=1.5, df=0.8, move=1, rng=1, cost=None, undead=True, name="Zombie",
                    desc="slow and weak alone, but there are always more"),
    "ghoul":   dict(hp=9, atk=2.5, df=1.2, move=2, rng=1, cost=None, undead=True, name="Ghoul",
                    desc="a fast, hungry dead thing that runs down stragglers"),
    "abomination": dict(hp=26, atk=4, df=3, move=1, rng=1, cost=None, undead=True, name="Abomination",
                        desc="a hulking mass of the dead that smashes walls and towers"),
    "merchant": dict(hp=14, atk=0, df=2, move=4, rng=1, cost=None, naval=True, scout=True, auto=True, name="Merchant ship",
                     desc="a trading ship that sails on its own between harbours and brings home stars; raid an enemy's for plunder"),
    "kraken":  dict(hp=30, atk=4, df=2.5, move=2, rng=1, cost=None, naval=True, monster=True, name="Kraken",
                    desc="a sea monster that drags boats and ships under; a bounty is paid for its head"),
    "monk":    dict(hp=9, atk=0.5, df=1, move=2, rng=1, cost=4, healer=True, name="Monk",
                    desc="heals an Ironling next to it by 25-90% of its health each turn; needs Faith (research)"),
    "builder": dict(hp=8, atk=0.5, df=1, move=2, rng=1, cost=2, builder=True,
                    desc="doesn't fight; walls, towers, farms, harvests, camps and wonders need a Builder working on site"),
    "hero":    dict(hp=20, atk=3.5, df=3, move=2, rng=1, cost=None, name="Hero",
                    desc="your civilization's named Hero: half strength until your first secret mission is done"),
    "dragon":  dict(hp=24, atk=4, df=2.5, move=3, rng=2, cost=None),  # hatched only, flies
}
# Each civilization has one special troop that only it can train (in any of its cities). Special troops never gain ranks.
UNIQUE_UNITS = {
    "legionary":    dict(civ="romans", name="Legionary", hp=17, atk=2.5, df=2.5, move=1, rng=1, cost=4,
                         desc="a better-armoured warrior with a big scutum shield"),
    "woad_raider":  dict(civ="britons", name="Woad Raider", hp=13, atk=3, df=1, move=2, rng=1, cost=3, forest_walk=True,
                         desc="hits hard and moves through forests without stopping, but has little armour"),
    "horse_archer": dict(civ="mongols", name="Keshig Horse Archer", hp=11, atk=2.5, df=1, move=3, rng=2, cost=4,
                         desc="rides 3 tiles and can move AND shoot (range 2) in the same turn"),
    "chariot":      dict(civ="egyptians", name="Chariot Archer", hp=13, atk=2.5, df=1.5, move=2, rng=2, cost=5, no_forest=True,
                         desc="a fast archery platform: moves and shoots (range 2), but can't enter forests"),
    "paladin":      dict(civ="franks", name="Paladin", hp=16, atk=3, df=2, move=2, rng=1, cost=8, heal_bonus=2,
                         desc="Charlemagne's heavy cavalry: strong, well armoured and heals 2 extra each day"),
    "berserker":    dict(civ="norse", name="Berserker", hp=14, atk=3, df=1, move=2, rng=1, cost=3, rage=1,
                         desc="+1 attack in a rage when below half health; little armour"),
    "samurai":      dict(civ="japanese", name="Samurai", hp=13, atk=3.5, df=1.5, move=2, rng=2, cost=5, ranged_atk=2,
                         desc="katana up close (attack 3.5) or bow at range 2 (attack 2); less armour"),
    "immortal":     dict(civ="persians", name="Immortal", hp=15, atk=2, df=3, move=1, rng=1, cost=6, heal_bonus=2,
                         desc="wicker shield, spear and bow; recovers 2 extra health every day, anywhere"),
}
for _k, _v in UNIQUE_UNITS.items():
    UNIT_TYPES[_k] = dict(_v, unique=True)
UNIT_NAMES = {k: v.get("name", k.capitalize()) for k, v in UNIT_TYPES.items()}
TRAINABLE = [k for k, v in UNIT_TYPES.items() if v["cost"] is not None and not v.get("unique")]


# ---------------- 2.2: names, heroes, builders, resources, research and relics ----------------
# Every Ironling gets a name from its people. Repeats get a number ("Marcus II").
PERSON_NAMES = {
    "romans": ["Marcus", "Lucius", "Gaius", "Titus", "Quintus", "Decimus", "Aulus", "Servius", "Publius", "Gnaeus",
               "Flavius", "Cassius", "Junius", "Valeria", "Livia", "Octavia", "Aurelia", "Cornelia", "Septimus", "Sextus",
               "Tullius", "Varro", "Brutus", "Drusus", "Fabia", "Claudia", "Nero", "Otho", "Crispus", "Felix"],
    "britons": ["Bran", "Cadoc", "Elwyn", "Gwyn", "Rhodri", "Owain", "Tegid", "Cerdic", "Morcant", "Talorc",
                "Brigid", "Rhiannon", "Elen", "Gwenna", "Cara", "Enid", "Morwen", "Cador", "Dyfed", "Idris",
                "Tristan", "Garan", "Arthfael", "Bryn", "Cynan", "Eira", "Nia", "Rhys", "Siona", "Urien"],
    "mongols": ["Temur", "Batu", "Jochi", "Chagatai", "Bortu", "Arslan", "Khasar", "Mukhali", "Jebe", "Bayan",
                "Toregene", "Khutulun", "Alaqai", "Sorghag", "Oyun", "Altan", "Bataar", "Chuluun", "Ganbold", "Khulan",
                "Mongke", "Nogai", "Orda", "Sukh", "Tolui", "Yesui", "Berke", "Dorj", "Erdene", "Khatan"],
    "egyptians": ["Ahmose", "Kha", "Imhotep", "Seti", "Paser", "Amenemhat", "Djedi", "Horemheb", "Intef", "Kawab",
                  "Nefertari", "Hatshepsut", "Meritamun", "Tiye", "Nebet", "Isetnofret", "Ankhu", "Bek", "Hori", "Menna",
                  "Nakht", "Panehsy", "Rekhmire", "Senenmut", "Tauret", "Wenamun", "Bastet", "Neith", "Sitre", "Tuya"],
    "franks": ["Pepin", "Clovis", "Childeric", "Ogier", "Turpin", "Oliver", "Ganelon", "Thierry", "Bertrand", "Rainier",
               "Bertha", "Gisela", "Rotrude", "Adela", "Hildegard", "Clotilde", "Arnulf", "Baldwin", "Carloman", "Drogo",
               "Eudes", "Gerard", "Hugo", "Lothar", "Odo", "Raoul", "Theudis", "Aude", "Emma", "Ermengarde"],
    "norse": ["Bjorn", "Leif", "Sigurd", "Ivar", "Ulf", "Halfdan", "Erik", "Gunnar", "Thorvald", "Olaf",
              "Freydis", "Astrid", "Sigrid", "Ingrid", "Gudrun", "Hilda", "Ragna", "Arne", "Egil", "Finn",
              "Hakon", "Knut", "Orm", "Rolf", "Sten", "Torstein", "Vidar", "Brynja", "Eira", "Thora"],
    "japanese": ["Hiroshi", "Takeshi", "Kenji", "Masashi", "Nobu", "Saburo", "Tadashi", "Yoshi", "Haruki", "Ichiro",
                 "Tomoe", "Akiko", "Chiyo", "Hana", "Kaede", "Sakura", "Yuki", "Daisuke", "Goro", "Hideo",
                 "Jiro", "Kaito", "Makoto", "Renji", "Shiro", "Taro", "Ume", "Ayame", "Fuyu", "Mitsu"],
    "persians": ["Darius", "Kurush", "Arash", "Bahram", "Farhad", "Kaveh", "Mehrdad", "Parviz", "Rostam", "Shahin",
                 "Atossa", "Roxana", "Parisa", "Shirin", "Mitra", "Artunis", "Ardashir", "Babak", "Dariush", "Esfandiar",
                 "Hormoz", "Jamshid", "Khosrow", "Narses", "Sohrab", "Vahid", "Anahita", "Laleh", "Roshan", "Yasmin"],
    "barbarians": ["Grak", "Ulfgar", "Morgh", "Skarn", "Vrok", "Hrolf", "Brak", "Thurg", "Kragg", "Dorn",
                   "Gurza", "Rukka", "Snarl", "Vask", "Zog", "Harn", "Wulf", "Krom", "Ogg", "Rask"],
}
DRAGON_NAMES = ["Ignis", "Fafnir", "Smaragd", "Vermithrax", "Ember", "Tiamat"]

# Each civilization starts with a named Hero. Until the kingdom completes its first secret mission the Hero fights
# at half strength (attack and defence); after that, full power. A fallen Hero returns to the capital later.
CIV_HEROES = {"romans": "Scipio", "britons": "Caratacus", "mongols": "Subutai", "egyptians": "Thutmose",
              "franks": "Roland", "norse": "Ragnar", "japanese": "Yoshitsune", "persians": "Rostam"}
HERO_WEAK = 0.5
HERO_RETURN_DAYS = 15

# Builders: walls, towers, farms, harvests, camps and wonders are projects that only move forward on days a Builder
# of yours stands on site (in that city's 3x3 area, or next to the camp site) with no enemy next to it.
BUILD_DAYS = dict(harvest=1, farm=1, wall=1, tower=1, camp=2, wonder=3, hut=1, harbour=2)
WONDER_STONE, WONDER_IRON = 8, 4   # materials a wonder needs on a 16x16 map (more on bigger maps)


def wonder_terms(cfg):
    """A wonder's price, materials, Builder days and how long it must stand - all grow with the size of the island."""
    n = int(cfg.get("map_size", 16))
    m = max(1.0, (n / 16) ** 0.85)
    return dict(cost=int(round(int(cfg["wonder_cost"]) * m / 10) * 10), stone=int(round(WONDER_STONE * m)),
                iron=int(round(WONDER_IRON * m)), hold=int(cfg["wonder_days"]) + max(0, (n - 16) * 3 // 4), build=4 + n // 10)
SCOUT_WOOD = 1
HEAL_MIN, HEAL_MAX = 0.25, 0.9   # a monk heals this share of the patient's full health (random)
ARMY_CAP_BASE = 12        # hard troop limit: 12 + the map size (28 on a 16x16 map) ...
MAX_BUILDERS = 4          # ... and never more than 4 Builders
HARBOUR_COST = 5          # one harbour per city, on a shore tile in its area (needs Sailing)
BOAT_MOVE = 3             # troops in boats sail 3 tiles
SHIP_HOLD = {"warship": 3}
FIRE_CHANCE = 0.35        # a warship's fire pots set a ship ablaze...
FIRE_DAYS, FIRE_DAMAGE = 2, 2   # ...and it burns for 2 days, losing 2 health each day
MERCHANT_FIRST = 8        # merchant ships start sailing from day 8
MERCHANT_PLUNDER = 6      # stars for sinking an enemy merchant ship
MERCHANT_EVERY = 10       # a lost merchant ship is replaced after 10 days   # a warship carries up to 3 troops; a troop boat carries just the one troop in it
BOAT_DEFENCE = 0.6        # ...but defend badly while afloat
WARSHIP_WOOD = 2
# Treaties (Standard mode): peace between two kingdoms and their vassals
TREATY_MIN_DAYS = 10      # a treaty can't be ended sooner without breaking your oath
OFFER_DAYS = 3            # an offer of peace stands this long
OATH_DAYS, OATH_FINE = 20, 15   # an oathbreaker pays a fine and nobody will treat with it for a while
GRUDGE_DECAY = 0.96      # kingdoms remember wrongs, but slowly forgive: a grudge loses 4% a day
GRUDGE_HOLD = 10         # a bot holding a grudge this big won't make peace with you
DEMAND_DAYS = 3          # a bot's demand for tribute stands this long
DEMAND_TREATY = 10       # paying it buys a treaty of at least this many days
CIV_VOICE = {   # how each leader talks: an oath, what they call their people, and a note for AI models
    "romans": ("By Jupiter", "the Senate and People of Rome", "proud, formal and lawyerly; talks of Rome, the Senate, legions and honour"),
    "britons": ("By the old gods", "my tribes", "fierce and defiant; talks of the land, the tribes and freedom"),
    "mongols": ("By the Eternal Blue Sky", "my riders", "blunt, confident and terse; talks of the steppe, horses and conquest"),
    "egyptians": ("By Ra", "the Two Lands", "regal, clever and silky; talks of the Nile, gold and the gods"),
    "franks": ("By God and Saint Denis", "my knights", "pious and chivalrous; talks of faith, oaths and knights"),
    "norse": ("By Odin's eye", "my jarls", "boisterous and fatalistic; talks of the sea, feasts and glory"),
    "japanese": ("On my honour", "my samurai", "cold, precise and ambitious; talks of honour, discipline and uniting the land"),
    "persians": ("By Ahura Mazda", "the realm of the King of Kings", "magnanimous and grand; talks of tolerance, roads and empire"),
}
TALK_DEALS = ("none", "peace", "gift", "attack", "tribute")

# Resource sites: lumber (forest), quarries (next to mountains) and iron mines (rarer, between the kingdoms).
# A Builder puts a camp on a site; the camp then gives its owner 1 of that resource every day.
SITES = {"lumber": dict(res="wood", cost=2, name="Lumber camp"),
         "quarry": dict(res="stone", cost=2, name="Quarry"),
         "mine": dict(res="iron", cost=4, name="Iron mine")}
RES_NAMES = ("wood", "stone", "iron")
HUT_COST, MAX_HUTS_PER_CITY = 2, 2   # fishing huts: next to fish = +1 food; next to water only = 50% chance of +1 food each day
ORE_IRON_EVERY = 3   # a harvested ore field gives 1 iron every 3 days

# Research, done at your capital with stars plus wood, stone or iron. One research per day.
TECH = {
    "weapons": dict(name="Weapons", tiers=["Wooden", "Stone", "Iron", "Steel"],
                    cost=[None, (5, {"stone": 3}), (8, {"iron": 3}), (12, {"iron": 4, "wood": 3})],
                    gives="+0.5 attack for every Ironling, each tier"),
    "armour": dict(name="Armour", tiers=["Cloth", "Leather", "Chain mail", "Plate"],
                   cost=[None, (5, {"wood": 3}), (8, {"iron": 3}), (12, {"iron": 5})],
                   gives="+0.5 defence for every Ironling, each tier"),
    "masonry": dict(name="Masonry", tiers=["Timber walls", "Stone walls"], cost=[None, (6, {"stone": 4})],
                    gives="walls hold 24 instead of 15 (standing walls are strengthened at once)"),
    "farming": dict(name="Farming", tiers=["Fields", "Irrigation"], cost=[None, (5, {"wood": 3})],
                    gives="every farm gives 2 food instead of 1"),
    "stables": dict(name="Stables", tiers=["No stables", "Stables"], cost=[None, (4, {"wood": 3})],
                    gives="unlocks horsemen and knights (a knight also needs 1 iron)"),
    "faith": dict(name="Faith", tiers=["No monks", "Faith"], cost=[None, (6, {"stone": 2})],
                  gives="train Monks, who heal an Ironling next to them by 25-90% of its health every turn"),
    "sailing": dict(name="Sailing", tiers=["No boats", "Sailing"], cost=[None, (5, {"wood": 4})],
                    gives="Builders can raise harbours: troops board boats there, and harbour cities train warships"),
}
STONE_WALL_HP = 24
RESEARCH_PER_CITY = 3   # extra stars per research step for every city beyond the third

# Legendary relics: they sleep on the map until mid-game, then wake. Only a Hero (5+ victories), a Lord or a
# civilization's named Hero can claim one, by starting its turn on the relic and spending that turn there.
# If the carrier dies, the relic drops where it fell.
RELICS = {
    "excalibur": dict(name="Excalibur", site="a sword stuck in a stone", gives="+2 attack"),
    "aegis":     dict(name="Aegis Shield", site="a ruined temple", gives="+2 defence"),
    "fleece":    dict(name="Golden Fleece", site="a sacred grove", gives="fully healed every day"),
    "sandals":   dict(name="Winged Sandals", site="a mountain shrine", gives="+1 move"),
    "bow":       dict(name="Bow of Odysseus", site="a sunken ship on the shore", gives="+1 range, and shoots after moving"),
    "horn":      dict(name="Horn of Roland", site="an old battlefield", gives="Ironlings next to the carrier get +1 attack"),
    "crown":     dict(name="Iron Crown", site="a forgotten throne", gives="the kingdom earns +1 star per city each day (max +6)"),
    "kusanagi":  dict(name="Kusanagi", site="a shrine by the sea", gives="+1 attack, and every blow also hits the enemies next to the target for half"),
}
RELICS["idol"] = dict(name="Idol of Cthulhu", site="the Drowned Altar",
                      gives="sea monsters spare your Ironlings, and every enemy next to the carrier loses 2 health each morning")
RELIC_ORDER = ["excalibur", "aegis", "fleece", "sandals", "bow", "horn", "crown", "kusanagi"]


def roman(n):
    return {2: "II", 3: "III", 4: "IV", 5: "V", 6: "VI", 7: "VII", 8: "VIII", 9: "IX"}.get(n, str(n))


def unique_of(civ):
    return next((k for k, v in UNIQUE_UNITS.items() if v["civ"] == civ), None)


def eff_atk(u, dist):
    """A unit's attack right now: ranks, a samurai's bow at range, a berserker's rage."""
    s = UNIT_TYPES[u["type"]]
    a = s.get("ranged_atk", s["atk"]) if dist > 1 else s["atk"]
    if s.get("rage") and u["hp"] < s["hp"] / 2:
        a += s["rage"]
    return a + u.get("atk_bonus", 0)

WATER, PLAINS, FOREST, MOUNTAIN, RIVER = "~", ".", "f", "^", "r"
ICE = "i"                # Frozen North: frozen rivers and lakes
ICE_STEP = 0.5           # each step onto ice uses only half a move - troops slide a long way
ICE_DAMAGE = 1           # crossing ice costs this much health (it never kills)

VILLAGE_NAMES = ["Ashford", "Brackenridge", "Coldwater", "Dunmore", "Eastwick", "Fernhill", "Greystone", "Hawksmoor",
                 "Ironbridge", "Kingsbury", "Larkhill", "Millbrook", "Northgate", "Oakhaven", "Ravenscar", "Stonebridge",
                 "Thornbury", "Whitecliff", "Wolfden", "Yarrowby", "Blackwater", "Highmoor", "Elderglen", "Foxley",
                 "Glenmoor", "Harrowgate", "Kettlewell", "Marrowby", "Netherby", "Redcastle", "Silverdale", "Wyvernholt",
                 "Briarwood", "Crowhurst", "Deepdale", "Embersby", "Goldmere", "Hollowmere", "Lindenfield", "Moorcross"]
VILLAGE_FIRST = ["Ash", "Black", "Bram", "Cold", "Crow", "Dun", "Elder", "Fern", "Gold", "Grey", "Hawk", "High",
                 "Iron", "Kings", "Lark", "Mill", "Oak", "Raven", "Red", "Stone", "Thorn", "White", "Wolf", "Wyn"]
VILLAGE_LAST = ["ford", "bury", "wick", "mere", "ham", "dale", "moor", "gate", "holt", "by", "stead", "well"]
CAPITAL_INCOME, VILLAGE_INCOME = 3, 1
START_STARS = 5
VISION = 2

# City area, walls and towers
CITY_RADIUS = 1          # city area = the 3x3 block around the city
WALL_COST, WALL_HP = 5, 15
TOWER_COST, TOWER_HP, TOWER_ATK, TOWER_RANGE = 6, 12, 2, 2
MAX_TOWERS_PER_CITY = 2

# Resources, farms and ruins
RESOURCES = {   # cost to harvest, food it gives, stars per day it gives
    "fruit": dict(cost=2, food=1, stars=0),
    "fish":  dict(cost=3, food=1, stars=0),
    "ore":   dict(cost=4, food=0, stars=1),
}
FARM_COST, FARM_FOOD = 3, 1

# Ironling ranks: victories (enemy Ironlings destroyed, cities captured) needed, and what each rank gives
RANKS = [("Recruit", 0), ("Veteran", 2), ("Hero", 5), ("Lord", 8)]   # Veteran +1 attack, Hero +1 defence, Lord +1 attack again

# Vassal kingdoms (Standard mode): grant one of your villages to a Lord and it becomes a kingdom that serves you
MAX_VASSALS = 4             # per kingdom
MAX_KINGDOMS = 12
GRANT_TRIBUTE = 20          # % of a granted vassal's income it pays you
SURRENDER_TRIBUTE = 35      # % paid by a kingdom that surrendered, or a crushed breakaway
INDEPENDENCE_DAYS = 20      # a breakaway vassal that holds its seat this long is free for good
REVOKE_COOLDOWN = 20
REVOKE_BELOW = 40           # you can only take a village back from a vassal whose loyalty is under this
LORD_NAMES = ["Aldric", "Brannoc", "Cedric", "Dunstan", "Edric", "Fenwick", "Godric", "Hereward", "Ivo", "Jory",
              "Kenric", "Leofric", "Merrick", "Norbert", "Osric", "Percival", "Roderick", "Swithin", "Tancred", "Ulric",
              "Wystan", "Alys", "Brienne", "Edith", "Isolde", "Matilda", "Rowena", "Sybil"]

# Island quests (public) and secret missions (one per kingdom at a time)
QUEST_FIRST_DAY, QUEST_GAP = 6, 4        # first quest appears on day 6; a new one 4 days after the last ends
HILL_HOLD_DAYS = 3

# Barbarians: wild camps that send out raiders against every kingdom
CAMP_HP = 15
CAMP_SPAWN_EVERY = 5         # days between raiders from one camp
CAMP_MAX_RAIDERS = 3         # raiders alive per camp
BARB_LEASH = 7               # raiders hunt within this many tiles of their camp
# Zombie Siege: every living kingdom stands together against graves that never stop giving up their dead
ZOMBIE_WAVE_EVERY = 4        # a wave rises from every grave this often
ZOMBIE_GRAVE_EVERY = 16      # and a new grave opens this often
ZOMBIE_GRAVE_HP = 20
ZOMBIE_FIRST_WAVE = 4
WAVE_GROWTH = 2.0
GRAVE_SEALED_DAYS = 12       # a sealed grave sleeps this long, then the dead push it open again
# The end-of-game summary keeps these moments
MOMENT_RE = re.compile(r"captured the capital|The kingdom of .* has fallen|started building a WONDER|completed a WONDER|SLEW THE KRAKEN|CTHULHU IS PLEASED|"
                       r"OVERRAN|DECLARED INDEPENDENCE|SURRENDERS|HATCHED|hatched|EARTH SHAKES|tore up|PEACE:|WAR:|OATHBREAKER|"
                       r"DOMINATION|holds the Holy City|GAME OVER")
# The deep: krakens, fortunes and the Drowned Altar
KRAKEN_FIRST = 25            # the first kraken may rise on this day
KRAKEN_EVERY = 20            # days between krakens rising
KRAKEN_BOUNTY = 20           # + day // 5 stars for slaying one
FORTUNE_FIRST = 8
FORTUNE_DAYS = 15            # a fortune lies there this long before it's gone
FORTUNES = {"wreck": "a shipwreck washed ashore", "caravan": "a lost merchant caravan", "treasure": "a buried treasure mound"}
ALTAR_PRICE = 3              # Ironlings Cthulhu wants before he gives up his Idol
# World events: something happens to the whole island every couple of weeks
EVENT_FIRST_DAY = 12
EVENTS = {"gold_rush": "🌍 GOLD RUSH! For 5 days every city gives +1 star a day.",
          "drought": "🌍 DROUGHT! For 4 days every kingdom has 2 less food (troop limits shrink - watch for hunger).",
          "plague": "🌍 PLAGUE! Every Ironling standing in a city loses 4 health.",
          "festival": "🌍 HARVEST FESTIVAL! Every Ironling is fully healed, and vassals grow more loyal.",
          "uprising": "🌍 BARBARIAN UPRISING! A new barbarian camp has appeared."}
ATTRITION_DAMAGE = 3       # daily damage to each excess Ironling away from home when over the troop limit

# Defence balance (tuned with bot-only test games)
CITY_GUARD = 1.5         # defence multiplier for your Ironlings garrisoned in your own village or capital
WALLED_GUARD = 1.7       # ... when that city's walls stand
FOREST_COVER = 1.3       # in the trees
HOME_GROUND = 1.1        # anywhere else inside your own city areas
HILLFORT_EXTRA = 0.5     # Britons, in their own capital
HEAL_CITY, HEAL_FIELD, HEAL_SIEGE = 3, 1, 1   # daily healing: own city / elsewhere / own city under siege
FLANK_BONUS = [0.0, 0.0, 0.20, 0.40]   # attack bonus by how many of your Ironlings surround the target (1, 2, 3+)
SIEGE_BLOCKS_TRAINING = True           # default for the "siege_blocks_training" setting


def cheb(a, b):
    return max(abs(a[0] - b[0]), abs(a[1] - b[1]))


NEIGH8 = [(-1, -1), (0, -1), (1, -1), (-1, 0), (1, 0), (-1, 1), (0, 1), (1, 1)]


class Game:
    def __init__(self, cfg, seed=None):
        self.cfg = json.loads(json.dumps(cfg))   # own copy: granting vassals adds kingdoms to it
        self.seed = seed if seed is not None else random.randrange(1, 10**9)
        self.rng = random.Random(self.seed)
        self.N = int(cfg["map_size"])
        self.day = 0
        self.over = False
        self.winner = None
        self.next_unit_id = 1
        self.events = []      # dicts: day, text, who (list of kingdom idx)
        self.strikes = []     # the last few attacks (who hit whom, from where) so the viewer animates the right Ironling; not saved
        self.strike_n = 0
        self.terrain = []
        self.cities = []      # dicts: x, y, owner (idx or None), capital_of (idx or None), name
        self.units = {}       # id -> dict
        self.towers = {}      # id -> dict: id, x, y, owner, hp, city (x,y)
        self.upos, self.tpos, self.cpos = {}, {}, {}
        self.resources = {}   # (x,y) -> {"kind": fruit/fish/ore, "done": harvested?}
        self.farms = set()    # (x,y) tiles with a farm
        self.ruins = set()    # (x,y) unexplored ruins
        self.next_tower_id = 1
        self.win_reason = None
        self.dom_streak = [0] * len(cfg["kingdoms"])
        self.waiting_for = None              # kingdom idx of a human whose turn it is
        self.human_done = threading.Event()  # set when the human presses End turn
        self.aborted = False
        self.last_human = None
        self.egg = None      # dict: x, y, carrier (unit id or None), nest_owner, nest_days, hatched
        self.kingdoms = []
        for i, kc in enumerate(self.cfg["kingdoms"]):
            self.kingdoms.append(dict(
                idx=i, name=kc["name"], civ=kc.get("civ") or CIV_ORDER[i % len(CIV_ORDER)],
                color=kc.get("color", "#888"), alive=True,
                stars=START_STARS, notes="", inbox=[], explored=set(), known_cities={},
                last_thoughts="", calls=0, in_tokens=0, out_tokens=0, errors=0,
                cfg=kc, fell_on_day=None,
            ))
        self.team = [kc.get("team") for kc in self.cfg["kingdoms"]]
        self.map_type = self.cfg.get("map_type", "continent")
        self.lesson = self.cfg.get("lesson")
        if self.lesson:
            self._make_lesson()
        elif self.map_type == "custom" and self.cfg.get("custom_map"):
            self._make_custom()
        elif self.map_type in ("isles", "pangaea"):
            self._make_isles()
            if self.map_type == "pangaea":
                self._plan_bridges()
        else:
            self._make_map()
            self._place_islets()
        self.eco_load(None, fresh=True)
        self.dip_load(None)
        self.wild_load(None)
        if self.lesson:
            self._lesson_finish()
        for k in self.kingdoms:
            if not self.lesson:
                self._spawn_hero(k["idx"])
        if self.map_type in ("isles", "pangaea") or getattr(self, "custom_sea", False):   # island kingdoms start out knowing the sea, with a harbour at home
            for k in self.kingdoms:
                k["tech"]["sailing"] = 1
                k["res"]["wood"] += 2
                cap = self.capital_of(k["idx"])
                hs = sorted(q for q in cap["area"] if q != (cap["x"], cap["y"]) and self.terrain[q[1]][q[0]] in (PLAINS, FOREST)
                            and q not in self.resources and q not in self.sites and any(
                                self.inb((q[0] + dx, q[1] + dy)) and self.terrain[q[1] + dy][q[0] + dx] == WATER
                                for dx, dy in NEIGH8)) if cap else []
                if not hs and cap:   # make room: a shore tile is cleared for the harbour
                    hs = sorted(q for q in cap["area"] if q != (cap["x"], cap["y"]) and self.terrain[q[1]][q[0]] in (PLAINS, FOREST)
                                and any(self.inb((q[0] + dx, q[1] + dy)) and self.terrain[q[1] + dy][q[0] + dx] == WATER
                                        for dx, dy in NEIGH8))
                    for q in hs[:1]:
                        self.resources.pop(q, None)
                        self.sites.pop(q, None)
                if hs:
                    self.harbours[hs[0]] = {}
        for a in range(len(self.kingdoms)):
            for b in range(a + 1, len(self.kingdoms)):
                if self.team[a] and self.team[a] == self.team[b]:
                    self._make_peace(a, b)   # team-mates never fight
        if cfg.get("mode") == "rebellion":
            self._setup_rebellion()
        self.quest_load(None)
        if self.lesson and LESSONS[self.lesson].get("quest"):
            self.quest = dict(kind="treasure", start=0, end=30, prize=15, at=list(LESSONS[self.lesson]["quest"]))
        if cfg.get("quests", True):
            for k in self.kingdoms:
                self._new_mission(k["idx"])
        if cfg.get("barbarians", True):
            self._setup_barbarians()
        for k in self.kingdoms:
            self._update_knowledge(k)

    # ---------------- saving and loading ----------------
    def to_save(self):
        """Everything needed to carry on this game later, as plain JSON."""
        kings = []
        for k in self.kingdoms:
            kd = {key: val for key, val in k.items() if key not in ("explored", "known_cities")}
            kd["explored"] = sorted([list(p) for p in k["explored"]])
            kd["known_cities"] = [[p[0], p[1], info] for p, info in k["known_cities"].items()]
            kings.append(kd)
        st = self.rng.getstate()
        return dict(
            save_version=SAVE_VERSION, game_version=GAME_VERSION, saved_at=time.strftime("%Y-%m-%d %H:%M"),
            cfg=self.cfg, seed=self.seed, rng=[st[0], list(st[1]), st[2]], N=self.N, day=self.day,
            over=self.over, winner=self.winner, win_reason=self.win_reason, dom_streak=self.dom_streak,
            next_unit_id=self.next_unit_id, next_tower_id=self.next_tower_id, last_human=self.last_human,
            terrain=["".join(r) for r in self.terrain],
            cities=[dict(c, area=[list(p) for p in c["area"]]) for c in self.cities],
            units=[dict(u, start=list(u["start"])) for u in self.units.values()],
            towers=[dict(t, city=list(t["city"])) for t in self.towers.values()],
            egg=self.egg, events=self.events[-400:], kingdoms=kings,
            resources=[[p[0], p[1], r["kind"], r["done"]] for p, r in self.resources.items()],
            farms=sorted([list(p) for p in self.farms]), ruins=sorted([list(p) for p in self.ruins]),
            diplomacy=self.dip_save(), quest_state=self.quest_save(), wild=self.wild_save(), eco=self.eco_save(),
            history=getattr(self, "history", [])[-1000:], moments=getattr(self, "moments", []),
            replay=getattr(self, "replay", None), hill=getattr(self, "hill", None), fresh=getattr(self, "fresh", False),
        )

    @classmethod
    def from_save(cls, d):
        d = migrate_save(d)
        g = cls.__new__(cls)
        g.cfg = d["cfg"]
        g.seed, g.N, g.day = d["seed"], d["N"], d["day"]
        g.rng = random.Random()
        r = d["rng"]
        g.rng.setstate((r[0], tuple(r[1]), r[2]))
        g.over, g.winner, g.win_reason = d["over"], d["winner"], d["win_reason"]
        g.history, g.moments = d.get("history") or [], d.get("moments") or []
        g.replay = d.get("replay")
        g.fresh = bool(d.get("fresh"))
        if d.get("hill"):
            g.hill = dict(d["hill"])   # King of the Hill: how long the Holy City has been held
        g.dom_streak = list(d["dom_streak"])
        g.next_unit_id, g.next_tower_id = d["next_unit_id"], d["next_tower_id"]
        g.terrain = [list(row) for row in d["terrain"]]
        g.cities = []
        for c in d["cities"]:
            c = dict(c)
            c["area"] = [tuple(p) for p in c["area"]]
            g.cities.append(c)
        g.area_of = {p: c for c in g.cities for p in c["area"]}
        g.units = {}
        for u in d["units"]:
            u = dict(u)
            u["start"] = tuple(u["start"])
            g.units[u["id"]] = u
        g.towers = {}
        for t in d["towers"]:
            t = dict(t)
            t["city"] = tuple(t["city"])
            g.towers[t["id"]] = t
        g.egg = d["egg"]
        g.events = list(d["events"])
        g.resources = {(x, y): dict(kind=kind, done=done) for x, y, kind, done in d.get("resources", [])}
        g.farms = {tuple(p) for p in d.get("farms", [])}
        g.ruins = {tuple(p) for p in d.get("ruins", [])}
        g.kingdoms = []
        for i, kd in enumerate(d["kingdoms"]):
            k = dict(kd)
            k["explored"] = {tuple(p) for p in kd["explored"]}
            k["known_cities"] = {(x, y): info for x, y, info in kd["known_cities"]}
            k["cfg"] = g.cfg["kingdoms"][i]
            g.kingdoms.append(k)
        g.waiting_for = None
        g.human_done = threading.Event()
        g.aborted = False
        g.last_human = d.get("last_human")
        g.wild_load(d.get("wild"))
        g.dip_load(d.get("diplomacy"))
        g.quest_load(d.get("quest_state"))
        g.rebuild_indexes()
        g.team = [kc.get("team") for kc in g.cfg["kingdoms"]] + [None] * (len(g.kingdoms) - len(g.cfg["kingdoms"]))
        g.map_type = g.cfg.get("map_type", "continent")
        g.eco_load(d.get("eco"))
        if d.get("eco") is None:   # an older save: everyone gets their named Hero now
            for k in g.kingdoms:
                if k["alive"]:
                    g._spawn_hero(k["idx"])
        if g.cfg.get("quests", True) and not any(g.missions):   # a save from before missions existed
            for k in g.kingdoms:
                if k["alive"]:
                    g._new_mission(k["idx"])
        return g


    # ---------------- 2.2: names, heroes, builders, resource sites, research and relics ----------------
    def eco_load(self, d, fresh=False):
        """d is the saved 'eco' block (None for a new game or a save from before 2.2)."""
        old_save = d is None and not fresh
        d = d or {}
        self.sites = {tuple(map(int, k2.split(","))): dict(v) for k2, v in (d.get("sites") or {}).items()}
        self.relics = {k2: dict(v) for k2, v in (d.get("relics") or {}).items()}
        self.relic_day = int(d.get("relic_day") or (120 if int(self.cfg.get("max_days", 200)) >= 400 else 40))
        self.relics_awake = bool(d.get("awake"))
        self.huts = {tuple(map(int, k2.split(","))): dict(v) for k2, v in (d.get("huts") or {}).items()}
        self.harbours = {tuple(map(int, k2.split(","))): dict(v) for k2, v in (d.get("harbours") or {}).items()}
        if d.get("bridges") is not None:
            self.bridges = d["bridges"]
        self.altar = d.get("altar")
        for k in self.kingdoms:
            self._eco_kingdom(k, all_stables=old_save)
        if not d.get("placed"):
            self._place_sites()
            self._place_relics()
            if not old_save:
                self._place_altar()
            if old_save:   # a game saved before 2.2: name everyone and call the heroes
                for u in sorted(self.units.values(), key=lambda u: u["id"]):
                    if not u.get("name"):
                        self._name_unit(u)

    def _eco_kingdom(self, k, all_stables=False):
        k.setdefault("res", {r: 0 for r in RES_NAMES})
        t = k.setdefault("tech", {})
        for b in TECH:
            t.setdefault(b, 0)
        if all_stables:
            t["stables"] = max(1, t["stables"])   # older saves keep their horsemen
        k.setdefault("names", {})

    def eco_save(self):
        return dict(sites={f"{p[0]},{p[1]}": s for p, s in self.sites.items()}, relics=self.relics,
                    relic_day=self.relic_day, awake=self.relics_awake, placed=True,
                    huts={f"{p[0]},{p[1]}": h for p, h in self.huts.items()},
                    harbours={f"{p[0]},{p[1]}": h for p, h in self.harbours.items()},
                    bridges=getattr(self, "bridges", None), altar=getattr(self, "altar", None))

    # ---- names and heroes
    def _name_unit(self, u):
        k = self.kingdoms[u["owner"]]
        if u["type"] == "dragon":
            u["name"] = DRAGON_NAMES[u["id"] % len(DRAGON_NAMES)]
            return
        pool = PERSON_NAMES.get(k.get("civ")) or PERSON_NAMES["barbarians"]
        used = k.setdefault("names", {})
        base = pool[(sum(used.values()) * 11 + k["idx"] * 3) % len(pool)]
        used[base] = used.get(base, 0) + 1
        u["name"] = base if used[base] == 1 else f"{base} {roman(used[base])}"

    def hero_name(self, i):
        return self.kingdoms[i]["cfg"].get("champion") or CIV_HEROES.get(self.kingdoms[i]["civ"], "Champion")

    def hero_ready(self, i):
        return not self.cfg.get("quests", True) or self.missions_done[i] >= 1

    def hero_unit(self, i):
        hid = self.kingdoms[i].get("hero_id")
        u = self.units.get(hid) if hid else None
        return u if u and u.get("hero") and u["owner"] == i else None

    def _spawn_hero(self, i):
        if self.kingdoms[i]["civ"] not in CIV_HEROES or self.is_barb(i):
            return None
        cap = self.capital_of(i)
        if not cap or cap["owner"] != i:
            return None
        spots = [(cap["x"] + dx, cap["y"] + dy) for dx, dy in NEIGH8] + [(cap["x"], cap["y"])]
        spots = [p for p in spots if self.passable(p, False) and not self.unit_at(p) and not self.tower_at(p)
                 and not (self.city_at(p) and self.city_at(p)["owner"] != i)]
        if not spots:
            return None
        u = self._spawn(i, "hero", spots[0])
        u["name"], u["hero"] = self.hero_name(i), True
        self.kingdoms[i]["hero_id"] = u["id"]
        self.kingdoms[i]["hero_back"] = None
        return u

    # ---- fighting strength (ranks, research, relics, a hero still finding its strength)
    def tech_bonus(self, i, branch):
        if i is None:
            return 0.0
        if self.is_barb(i):
            return min(2, self.day // 45) * 0.5   # raiders arm themselves as the years go by
        return self.kingdoms[i].get("tech", {}).get(branch, 0) * 0.5

    def _weak(self, u):
        return bool(u.get("hero")) and not self.hero_ready(u["owner"])

    def horn_near(self, u):
        h = self.relics.get("horn")
        if not h or h.get("carrier") is None or h["carrier"] == u["id"]:
            return False
        c = self.units.get(h["carrier"])
        return bool(c and c["owner"] == u["owner"] and cheb((c["x"], c["y"]), (u["x"], u["y"])) <= 1)

    def atk_of(self, u, dist=1):
        s = UNIT_TYPES[u["type"]]
        a = eff_atk(u, dist)
        if not s.get("builder"):
            a += self.tech_bonus(u["owner"], "weapons")
        r = u.get("relic")
        a += 2 if r == "excalibur" else 1 if r == "kusanagi" else 0
        if s.get("undead"):
            a += self.undead_bonus()
        if self.horn_near(u):
            a += 1
        return a * HERO_WEAK if self._weak(u) else a

    def df_of(self, u):
        s = UNIT_TYPES[u["type"]]
        d = s["df"] + u.get("df_bonus", 0)
        if not s.get("builder"):
            d += self.tech_bonus(u["owner"], "armour")
        if u.get("relic") == "aegis":
            d += 2
        if s.get("undead"):
            d += self.undead_bonus() / 2
        return d * HERO_WEAK if self._weak(u) else d

    def counter_of(self, u):
        """How hard a defender strikes back (its defence stat plus its weapons)."""
        s = UNIT_TYPES[u["type"]]
        c = s["df"] + (0 if s.get("builder") else self.tech_bonus(u["owner"], "weapons"))
        return c * HERO_WEAK if self._weak(u) else c

    def move_of(self, u):
        m = UNIT_TYPES[u["type"]]["move"] + (1 if u.get("relic") == "sandals" else 0)
        if self.winter() and m > 1 and u["type"] != "dragon" and not UNIT_TYPES[u["type"]].get("naval"):
            m -= 1   # deep snow
        if self.season() == "winter" and m > 1 and UNIT_TYPES[u["type"]].get("naval"):
            m -= 1   # rough winter seas
        return m

    def rng_of(self, u):
        return UNIT_TYPES[u["type"]]["rng"] + (1 if u.get("relic") == "bow" else 0)

    def shoots_after_move(self, u):
        return u.get("relic") == "bow" or UNIT_TYPES[u["type"]].get("fire_after_move", True)

    # ---- resource sites
    def _place_sites(self):
        """Lumber, quarries and iron mines. Own random stream, so maps keep their shape."""
        rr = random.Random(self.seed * 104729 + 5)
        N, t = self.N, self.terrain
        caps = [(c["x"], c["y"]) for c in self.cities if c["capital_of"] is not None]
        def near_mtn(p):
            return any(self.inb((p[0] + dx, p[1] + dy)) and t[p[1] + dy][p[0] + dx] == MOUNTAIN for dx, dy in NEIGH8)
        def free(p):
            return (self.inb(p) and t[p[1]][p[0]] in (PLAINS, FOREST) and not self.city_at(p) and p not in self.resources
                    and p not in self.ruins and p not in self.farms and p not in self.sites and not self.tower_at(p))
        # fair starts: a lumber camp and a quarry site in or right next to every capital's area
        for k in self.kingdoms:
            cap = self.capital_of(k["idx"])
            if not cap:
                continue
            cp = (cap["x"], cap["y"])
            for kind in ("lumber", "quarry"):
                ring = [(cp[0] + dx, cp[1] + dy) for dy in range(-2, 3) for dx in range(-2, 3)]
                ring = [q for q in ring if free(q) and cheb(q, cp) >= 1]
                ring.sort(key=lambda q: (cheb(q, cp), rr.random()))
                if ring:
                    q = ring[0]
                    if kind == "lumber":
                        t[q[1]][q[0]] = FOREST
                    self.sites[q] = dict(kind=kind, owner=None, camp=False, build=None)
        # more lumber and quarries scattered round the island
        cells = [(x, y) for y in range(N) for x in range(N)]
        rr.shuffle(cells)
        for p in cells:
            if not free(p) or any(cheb(p, q) < 2 for q in self.sites) or any(cheb(p, q) < 3 for q in caps):
                continue
            if t[p[1]][p[0]] == FOREST and rr.random() < 0.07:
                self.sites[p] = dict(kind="lumber", owner=None, camp=False, build=None)
            elif near_mtn(p) and rr.random() < 0.08:
                self.sites[p] = dict(kind="quarry", owner=None, camp=False, build=None)
        # iron: rare, out in the wild, fairly between the kingdoms (about one mine for every two kingdoms)
        land = self.main_land()
        want = max(1, (len(caps) + 1) // 2) + (1 if N >= 40 else 0)
        mines = []
        def fair(p):
            d = sorted(cheb(p, q) for q in caps)
            return d[0] - 2 * ((d[1] - d[0]) if len(d) > 1 else 0) + (2 if near_mtn(p) else 0)
        for _ in range(want):
            cands = [p for p in land if free(p) and all(cheb(p, q) >= 4 for q in caps)
                     and all(cheb(p, (c["x"], c["y"])) >= 2 for c in self.cities) and all(cheb(p, m) >= 6 for m in mines)]
            if not cands:
                break
            cands.sort(key=lambda p: (-fair(p), p))
            p = rr.choice(cands[:max(2, len(cands) // 6)])
            self.sites[p] = dict(kind="mine", owner=None, camp=False, build=None)
            mines.append(p)

    def site_city(self, p):
        """The city whose 3x3 area holds this site, if any."""
        return self.city_reaching(p)

    # ---- research
    def research_cost(self, i, branch):
        """Bigger kingdoms pay more stars for research: +2 for every city beyond the third."""
        lvl = self.kingdoms[i]["tech"][branch]
        T = TECH[branch]
        if lvl >= len(T["tiers"]) - 1:
            return None
        stars, need = T["cost"][lvl + 1]
        stars += RESEARCH_PER_CITY * max(0, len(self.cities_of(i)) - 3)
        if any(k["alive"] and k["idx"] != i and not self.is_barb(k["idx"]) and k.get("tech", {}).get(branch, 0) > lvl
               for k in self.kingdoms):
            stars = (stars + 1) // 2   # ideas spread: a tier someone else already knows costs half the stars
            need = {r: max(1, n - 1) for r, n in need.items()}
        return stars, need

    def research_block(self, i, branch):
        k = self.kingdoms[i]
        if branch not in TECH:
            return f"unknown research '{branch}' (weapons, armour, masonry, farming, stables)"
        cost = self.research_cost(i, branch)
        if cost is None:
            return f"{TECH[branch]['name']} is fully researched"
        if not self.cities_of(i):
            return "you need a city to research in"
        if k.get("research_day") == self.day:
            return "you already researched something today"
        stars, need = cost
        miss = [f"{n - k['res'].get(r, 0)} {r}" for r, n in need.items() if k["res"].get(r, 0) < n]
        if k["stars"] < stars:
            miss.insert(0, f"{stars - k['stars']} stars")
        return ("not enough: need " + ", ".join(miss) + " more") if miss else None

    def act_research(self, i, branch):
        branch = str(branch).lower().strip()
        branch = {"armor": "armour", "weapon": "weapons", "stable": "stables", "walls": "masonry"}.get(branch, branch)
        e = self.research_block(i, branch)
        if e:
            return e
        k = self.kingdoms[i]
        stars, need = self.research_cost(i, branch)
        k["stars"] -= stars
        for r, n in need.items():
            k["res"][r] -= n
        k["tech"][branch] += 1
        k["research_day"] = self.day
        T = TECH[branch]
        if branch == "masonry":
            for c in self.cities_of(i):
                if c["wall"] > 0:
                    c["wall"] = min(STONE_WALL_HP, c["wall"] + STONE_WALL_HP - WALL_HP)
        self.log(f"🔬 {k['name']} researched {T['name']}: {T['tiers'][k['tech'][branch]]} ({T['gives']}).", (i,))
        return None

    def hut_kind(self, p):
        """'fish' if fish lie next to it, 'water' if only water does, otherwise 'dry' (a hut there catches nothing)."""
        near = [(p[0] + dx, p[1] + dy) for dx, dy in NEIGH8 if self.inb((p[0] + dx, p[1] + dy))]
        if any((self.resources.get(q) or {}).get("kind") == "fish" for q in near):
            return "fish"
        if any(self.terrain[q[1]][q[0]] in (WATER, RIVER) for q in near):
            return "water"
        return "dry"

    def hut_food(self, p):
        k = self.hut_kind(p)
        return 1 if k == "fish" or (k == "water" and self.huts.get(p, {}).get("lucky")) else 0

    def city_size(self, c):
        """1 (a hamlet) to 5 (a great town): grows with the farms, huts and harvests round it and the days it's held in peace."""
        dev = sum(1 for p in c["area"] if p in self.farms or p in self.huts or (p in self.resources and self.resources[p]["done"]))
        return max(1, min(5, 1 + dev // 2 + c.get("held", 0) // 15 + (1 if c["capital_of"] is not None else 0)))

    def harbour_of(self, c):
        return next((p for p in c["area"] if p in self.harbours), None)

    def my_harbour(self, i, p):
        return p in self.harbours and (self.area_of.get(p) or {}).get("owner") == i

    def harbour_spot_ok(self, i, p):
        c = self.area_of.get(p)
        if not c or c["owner"] != i:
            return "a harbour must go inside the area of one of your cities"
        if not self.kingdoms[i]["tech"].get("sailing"):
            return "harbours need Sailing (research it at your capital)"
        if self.harbour_of(c):
            return f"{c['name']} already has a harbour"
        if p == (c["x"], c["y"]) or self.terrain[p[1]][p[0]] not in (PLAINS, FOREST):
            return "a harbour needs a plains or forest tile on the shore"
        if not any(self.inb((p[0] + dx, p[1] + dy)) and self.terrain[p[1] + dy][p[0] + dx] == WATER for dx, dy in NEIGH8):
            return "a harbour must be next to the sea"
        if self.unit_at(p) or self.tower_at(p) or p in self.farms or p in self.resources or p in self.sites \
                or p in self.ruins or p in self.huts:
            return "tile occupied"
        return None

    def can_board(self, i, p):
        """Troops board boats from your harbour, or from any shore tile in the area of a city that has your harbour."""
        if p in self.harbours and (self.area_of.get(p) or {}).get("owner") == i:
            return True
        c = self.area_of.get(p)
        return bool(c and c["owner"] == i and self.harbour_of(c) and self.terrain[p[1]][p[0]] != WATER and any(
            self.inb((p[0] + dx, p[1] + dy)) and self.terrain[p[1] + dy][p[0] + dx] == WATER for dx, dy in NEIGH8))

    def afloat(self, u):
        return self.terrain[u["y"]][u["x"]] == WATER and u["type"] != "dragon" and not UNIT_TYPES[u["type"]].get("naval")

    def _sea_reach(self, u, start, mv, land_ok):
        """Tiles reachable by sea: through water (1 per tile), plus landing on a shore tile (ends the move)."""
        used, out = {start: 0}, set()
        q = deque([start])
        while q:
            p = q.popleft()
            if used[p] >= mv:
                continue
            for dx, dy in NEIGH8:
                n = (p[0] + dx, p[1] + dy)
                if not self.inb(n) or n in used or self.blocked_for(u, n):
                    continue
                o = self.unit_at(n)
                if o and o["owner"] != u["owner"]:
                    continue
                if self.terrain[n[1]][n[0]] == WATER:
                    used[n] = used[p] + 1
                    q.append(n)
                    out.add(n)
                elif land_ok and self.passable(n, False) and self.terrain[p[1]][p[0]] == WATER:
                    out.add(n)   # step ashore
        return out

    def huts_in(self, c):
        return [p for p in c["area"] if p in self.huts]

    def hut_spot_ok(self, i, p):
        c = self.area_of.get(p)
        if not c or c["owner"] != i:
            return "a fishing hut must go inside the area of one of your cities"
        if p == (c["x"], c["y"]):
            return "a fishing hut goes beside the city, not on it"
        if self.terrain[p[1]][p[0]] not in (PLAINS, FOREST):
            return "a fishing hut needs a plains or forest tile (on the shore)"
        if self.unit_at(p) or self.tower_at(p) or p in self.farms or p in self.resources or p in self.sites \
                or p in self.ruins or p in self.huts or p in self.harbours:
            return "tile occupied"
        if len(self.huts_in(c)) >= MAX_HUTS_PER_CITY:
            return f"max {MAX_HUTS_PER_CITY} fishing huts per city"
        return None

    def wall_max(self, i):
        return STONE_WALL_HP if i is not None and self.kingdoms[i].get("tech", {}).get("masonry") else WALL_HP

    def farm_food(self, i):
        return FARM_FOOD + (1 if self.kingdoms[i].get("tech", {}).get("farming") else 0)

    def warship_spot(self, c):
        h = self.harbour_of(c) if c else None
        if not h:
            return None
        spots = [(h[0] + dx, h[1] + dy) for dx, dy in NEIGH8]
        spots = [p for p in spots if self.inb(p) and self.terrain[p[1]][p[0]] == WATER and not self.unit_at(p)]
        return min(spots) if spots else None

    def train_block(self, i, typ, c=None):
        k = self.kingdoms[i]
        if typ == "builder" and sum(1 for u in self.units_of(i) if u["type"] == "builder") >= MAX_BUILDERS:
            return f"at most {MAX_BUILDERS} Builders"
        if typ == "monk" and not k["tech"].get("faith"):
            return "monks need Faith (research it at your capital)"
        if typ == "scout_ship":
            if not k["tech"].get("sailing"):
                return "ships need Sailing"
            if c is not None and not self.harbour_of(c):
                return "only a city with a harbour can build ships"
            if k["res"].get("wood", 0) < SCOUT_WOOD:
                return f"a scout ship needs {SCOUT_WOOD} wood"
            if c is not None and not self.warship_spot(c):
                return "no free water next to the harbour"
            return None
        if typ == "warship":
            if not k["tech"].get("sailing"):
                return "warships need Sailing"
            if c is not None and not self.harbour_of(c):
                return "only a city with a harbour can train warships"
            if k["res"].get("wood", 0) < WARSHIP_WOOD:
                return f"a warship needs {WARSHIP_WOOD} wood"
            if c is not None and not self.warship_spot(c):
                return "no free water next to the harbour"
            return None
        if typ in ("horseman", "knight") and not k["tech"].get("stables"):
            return f"{typ}s need Stables (research it at your capital)"
        if typ == "knight" and k["res"].get("iron", 0) < 1:
            return "a knight needs 1 iron (build an iron mine)"
        return None

    # ---- builders and projects
    def builder_on_site(self, i, c, pos, used=()):
        for u in sorted(self.units_of(i), key=lambda u: u["id"]):
            if not UNIT_TYPES[u["type"]].get("builder") or u["id"] in used:
                continue
            q = (u["x"], u["y"])
            if (c is not None and cheb(q, (c["x"], c["y"])) <= 1) or cheb(q, tuple(pos)) <= 1:
                return u
        return None

    def _besieged(self, u):
        return any(self.hostile(o["owner"], u["owner"]) and cheb((o["x"], o["y"]), (u["x"], u["y"])) <= 1
                   for o in self.units.values())

    def _start_camp(self, i, pos):
        k = self.kingdoms[i]
        s = self.sites.get(pos)
        if not s:
            return "there is no lumber, quarry or iron site there"
        if s["camp"]:
            return "that site already has a camp" + (" (capture it by standing on it)" if s["owner"] not in (None, i) else "")
        if s.get("build"):
            return "a camp is already being built there"
        c = self.site_city(pos)
        if c is not None and c["owner"] != i:
            return f"that site belongs to {c['name']} - take the city first"
        o = self.unit_at(pos)
        if o and o["owner"] != i:
            return "an enemy stands on the site"
        cost = SITES[s["kind"]]["cost"]
        if k["stars"] < cost:
            return f"a {SITES[s['kind']]['name'].lower()} costs {cost} stars"
        if c is not None:
            if c.get("project"):
                pr = c["project"]
                return f"{c['name']} is already building a {pr['kind']} ({pr['left']} days of work left)"
            if not self.builder_on_site(i, c, pos):
                return "you need a Builder standing in this city's area to build here"
            k["stars"] -= cost
            c["project"] = dict(kind="camp", at=list(pos), left=BUILD_DAYS["camp"], total=BUILD_DAYS["camp"], owner=i)
        else:
            b = self.builder_on_site(i, None, pos)
            if not b:
                return "you need a Builder standing on or next to the site"
            k["stars"] -= cost
            s["build"] = dict(owner=i, left=BUILD_DAYS["camp"], total=BUILD_DAYS["camp"])
        self.log(f"🔨 {k['name']} started a {SITES[s['kind']]['name'].lower()} at {list(pos)}.", (i,))
        return None

    def _finish_project(self, c, pr):
        """Returns False if the project can't finish yet (its tile is blocked)."""
        i, pos, kind = pr["owner"], tuple(pr["at"]), pr["kind"]
        k = self.kingdoms[i]
        if kind == "wall":
            c["wall"] = self.wall_max(i)
            self.log(f"🧱 {k['name']} finished the walls of {c['name']}.", (i,))
        elif kind == "tower":
            if self.unit_at(pos) or self.tower_at(pos):
                return False
            t = dict(id=self.next_tower_id, x=pos[0], y=pos[1], owner=i, hp=TOWER_HP, city=(c["x"], c["y"]))
            self.towers[t["id"]] = t
            self.tpos[pos] = t
            self.next_tower_id += 1
            self.log(f"🗼 {k['name']} finished a tower at {list(pos)} by {c['name']}.", (i,))
        elif kind == "harvest":
            res = self.resources.get(pos)
            if res:
                res["done"] = True
                g = RESOURCES[res["kind"]]
                self.log(f"🌾 {k['name']} harvested {res['kind']} by {c['name']} (+{g['food']} food, +{g['stars']} stars/day).", (i,))
        elif kind == "hut":
            if self.unit_at(pos) and self.unit_at(pos)["owner"] != i:
                return False
            self.huts[pos] = dict(lucky=False)
            hk = self.hut_kind(pos)
            self.log(f"🛖 {k['name']} built a fishing hut at {list(pos)} by {c['name']} " + (
                "- fish nearby: +1 food" if hk == "fish" else "- open water: a 50/50 chance of +1 food each day" if hk == "water"
                else "- but there's no water next to it, so it catches nothing") + ".", (i,))
        elif kind == "harbour":
            if (self.unit_at(pos) and self.unit_at(pos)["owner"] != i) or self.harbour_of(c):
                return False
            self.harbours[pos] = {}
            self.log(f"⚓ {k['name']} finished a harbour at {list(pos)} by {c['name']}: troops can board boats there, "
                     f"and {c['name']} can train warships.", (i,))
        elif kind == "farm":
            self.farms.add(pos)
            self.log(f"🌾 {k['name']} finished a farm by {c['name']} (+{self.farm_food(i)} food).", (i,))
        elif kind == "camp":
            s = self.sites.get(pos)
            if s:
                s.update(camp=True, owner=i, build=None)
                self.log(f"⛏ {k['name']} opened a {SITES[s['kind']]['name'].lower()} by {c['name']} "
                         f"(+1 {SITES[s['kind']]['res']} a day).", (i,))
        elif kind == "wonder":
            c["wonder"] = dict(owner=i, day=self.day)
            for kk in self.kingdoms:   # everyone learns where the wonder stands
                kk["known_cities"][pos] = dict(owner=i, capital_of=i, name=c["name"], seen=self.day,
                                               wall=c["wall"], towers=len(self.towers_in(c)))
            self.log(f"!!! {k['name']} completed a WONDER in its capital at {list(pos)}! They win in "
                     f"{wonder_terms(self.cfg)['hold']} days unless that capital is captured. !!!", range(len(self.kingdoms)))
        return True

    def _projects_day(self):
        used = set()
        for c in self.cities:
            pr = c.get("project")
            if not pr:
                continue
            if pr["owner"] != c["owner"]:
                c["project"] = None   # the city changed hands: the work is lost
                continue
            if pr["left"] > 0:
                b = self.builder_on_site(pr["owner"], c, pr["at"], used)
                if not b or self._besieged(b):
                    continue
                used.add(b["id"])
                pr["left"] -= 1
            if pr["left"] <= 0 and self._finish_project(c, pr):
                c["project"] = None
        for p, s in self.sites.items():
            pr = s.get("build")
            if not pr:
                continue
            i = pr["owner"]
            if not self.kingdoms[i]["alive"]:
                s["build"] = None
                continue
            b = self.builder_on_site(i, None, p, used)
            if not b or self._besieged(b):
                continue
            o = self.unit_at(p)
            if o and o["owner"] != i:
                continue
            used.add(b["id"])
            pr["left"] -= 1
            if pr["left"] <= 0:
                s.update(camp=True, owner=i, build=None)
                self.log(f"⛏ {self.kingdoms[i]['name']} opened a {SITES[s['kind']]['name'].lower()} at {list(p)} "
                         f"(+1 {SITES[s['kind']]['res']} a day).", (i,))

    def _sites_day(self):
        for p, s in sorted(self.sites.items()):
            if not s["camp"]:
                continue
            c = self.site_city(p)
            if c is not None:
                s["owner"] = c["owner"]   # a camp inside a city's area always belongs to that city
            else:
                u = self.unit_at(p)
                if u and u["owner"] != s["owner"]:
                    if self.is_barb(u["owner"]):
                        if s["owner"] is not None:
                            self.log(f"🔥 Barbarians overran the {SITES[s['kind']]['name'].lower()} at {list(p)}.", (s["owner"],))
                        s["owner"] = None
                    elif s["owner"] is None or not self.kingdoms[s["owner"]]["alive"] or self.hostile(u["owner"], s["owner"]):
                        old = s["owner"]
                        s["owner"] = u["owner"]
                        self.log(f"⛏ {self.kingdoms[u['owner']]['name']} took the {SITES[s['kind']]['name'].lower()} "
                                 f"at {list(p)}" + (f" from {self.kingdoms[old]['name']}" if old is not None else "") + ".",
                                 (u["owner"],) + ((old,) if old is not None else ()))
            o = s["owner"]
            if o is not None and (not self.kingdoms[o]["alive"] or self.is_barb(o)):
                s["owner"] = o = None
            if o is not None:
                r = SITES[s["kind"]]["res"]
                self.kingdoms[o]["res"][r] = self.kingdoms[o]["res"].get(r, 0) + 1
        if self.day % ORE_IRON_EVERY == 0:   # a kingdom with harvested ore also gets a little iron (1 every 3 days)
            for k in self.kingdoms:
                if k["alive"] and not self.is_barb(k["idx"]) and any(
                        (self.resources.get(q) or {}).get("kind") == "ore" and self.resources[q]["done"]
                        for c in self.cities_of(k["idx"]) for q in self.reach_of(c)):
                    k["res"]["iron"] += 1

    # ---- relics
    def _place_relics(self):
        rr = random.Random(self.seed * 31337 + 3)
        caps = [(c["x"], c["y"]) for c in self.cities if c["capital_of"] is not None]
        if not caps:
            return
        t = self.terrain
        land = self.main_land()
        n = min(len(RELIC_ORDER), max(3, self.N // 6))
        keys = RELIC_ORDER[1:]
        rr.shuffle(keys)
        keys = ["excalibur"] + keys[:n - 1]   # Excalibur is always out there somewhere
        def near(p, ch):
            return any(self.inb((p[0] + dx, p[1] + dy)) and t[p[1] + dy][p[0] + dx] == ch for dx, dy in NEIGH8)
        want = {"sandals": lambda p: near(p, MOUNTAIN), "bow": lambda p: near(p, WATER),
                "kusanagi": lambda p: near(p, WATER), "fleece": lambda p: t[p[1]][p[0]] == FOREST,
                "excalibur": lambda p: t[p[1]][p[0]] == PLAINS}
        placed = []
        def fair(p):
            d = sorted(cheb(p, q) for q in caps)
            return d[0] - 2 * ((d[1] - d[0]) if len(d) > 1 else 0)
        for key in keys:
            base = [p for p in land if t[p[1]][p[0]] in (PLAINS, FOREST) and not self.city_at(p)
                    and p not in self.area_of and p not in self.resources and p not in self.sites and p not in self.ruins
                    and all(cheb(p, q) >= 4 for q in caps) and all(cheb(p, (c["x"], c["y"])) >= 2 for c in self.cities)
                    and all(cheb(p, q) >= 5 for q in placed)]
            if not base:
                base = [p for p in land if t[p[1]][p[0]] in (PLAINS, FOREST) and not self.city_at(p)
                        and p not in self.sites and p not in self.resources and all(cheb(p, q) >= 3 for q in caps + placed)]
            if not base:
                continue
            good = [p for p in base if want.get(key, lambda p: True)(p)] or base
            good.sort(key=lambda p: (-fair(p), p))
            p = rr.choice(good[:max(2, len(good) // 4)])
            self.relics[key] = dict(x=p[0], y=p[1], carrier=None, home=True)
            placed.append(p)

    def relic_at(self, p):
        for key, r in self.relics.items():
            if r["carrier"] is None and (r["x"], r["y"]) == tuple(p):
                return key
        return None

    def can_claim(self, u):
        return bool(u.get("hero")) or (self.rank_of(u) >= 2 and not self.is_barb(u["owner"])
                                       and not UNIT_TYPES[u["type"]].get("unique"))

    def act_claim(self, u):
        key = self.relic_at((u["x"], u["y"]))
        if not key:
            return "no relic here"
        if not self.relics_awake:
            return f"the relics are still asleep - they wake on day {self.relic_day}"
        if u["moved"] or u["acted"]:
            return "claiming takes a whole turn: start the turn on the relic and don't move"
        if not self.can_claim(u):
            return "only a Hero (5 victories), a Lord or your named Hero can claim a relic"
        if u.get("relic"):
            return "this Ironling already carries a relic"
        self.relics[key].update(carrier=u["id"], home=False, x=u["x"], y=u["y"])
        u["relic"] = key
        u["acted"] = u["moved"] = True
        R = RELICS[key]
        self.log(f"✨ {u.get('name', 'An Ironling')} of {self.kingdoms[u['owner']]['name']} claimed {R['name']}! "
                 f"({R['gives']})", range(len(self.kingdoms)))
        return None

    def _relics_day(self):
        everyone = range(len(self.kingdoms))
        if self.relics and not self.relics_awake and self.day >= self.relic_day:
            self.relics_awake = True
            where = "; ".join(f"{RELICS[k2]['name']} at [{r['x']},{r['y']}]" for k2, r in self.relics.items())
            self.log(f"✨ THE LEGENDS AWAKEN! The relics can now be claimed by Heroes, Lords and named Heroes: {where}.", everyone)
        for key, r in self.relics.items():
            u = self.units.get(r["carrier"]) if r["carrier"] is not None else None
            if r["carrier"] is not None and not u:
                r["carrier"] = None
            if u and key == "fleece":
                u["hp"] = UNIT_TYPES[u["type"]]["hp"]
            if u and key == "idol":   # the Idol's dread: every enemy next to its keeper withers
                for o in list(self.units.values()):
                    if self.hostile(u["owner"], o["owner"]) and cheb((o["x"], o["y"]), (u["x"], u["y"])) <= 1 and o["hp"] > 1:
                        o["hp"] = max(1, o["hp"] - 2)

    def relics_public(self, i=None):
        out = []
        for key, r in self.relics.items():
            R = RELICS[key]
            d = dict(key=key, name=R["name"], site=R["site"], gives=R["gives"], x=r["x"], y=r["y"],
                     carrier=r["carrier"], home=r["home"], awake=self.relics_awake)
            if i is not None and not self.relics_awake and (r["x"], r["y"]) not in self.kingdoms[i]["explored"]:
                continue
            if i is not None and r["carrier"] is not None:
                cu = self.units.get(r["carrier"])
                if cu and cu["owner"] != i and (cu["x"], cu["y"]) not in self.visible(i):
                    d.update(x=None, y=None)
                d["owner"] = cu["owner"] if cu else None
            elif r["carrier"] is not None:
                cu = self.units.get(r["carrier"])
                d["owner"] = cu["owner"] if cu else None
            out.append(d)
        return out

    def eco_day(self):
        """Start of each day: projects move on, camps produce, heroes return, relics wake, fishing huts try their luck."""
        for p in sorted(self.huts):
            self.huts[p]["lucky"] = self.rng.random() < 0.5
        self._projects_day()
        self._sites_day()
        self._relics_day()
        for k in self.kingdoms:
            i = k["idx"]
            if k["alive"] and k.get("hero_back") and self.day >= k["hero_back"] and not self.hero_unit(i):
                u = self._spawn_hero(i)
                if u:
                    u["moved"] = u["acted"] = True
                    self.log(f"⚔ {u['name']} has recovered and returns to the capital of {k['name']}.", (i,))

    def people(self, i):
        return self.kingdoms[i]["cfg"].get("people") or CIVS[self.kingdoms[i]["civ"]]["people"]

    def hero(self, i):
        return self.kingdoms[i]["cfg"].get("hero") or CIVS[self.kingdoms[i]["civ"]]["full"]

    # ---------------- Ironling ranks, secret missions and island quests ----------------
    def quest_load(self, d):
        n = len(self.kingdoms)
        d = d or {}
        self.stats = d.get("stats") or [dict(kills=0, captures=0, ruins=0, taken={}) for _ in range(n)]
        self.missions = d.get("missions") or [None] * n
        self.missions_done = d.get("missions_done") or [0] * n
        self.quest = d.get("quest")              # the island quest running now, or None
        self.next_quest_day = d.get("next_quest_day", QUEST_FIRST_DAY)
        self.quests_done = d.get("quests_done", 0)
        self.last_quest_spot = d.get("last_spot")

    def quest_save(self):
        return dict(stats=self.stats, missions=self.missions, missions_done=self.missions_done, quest=self.quest,
                    next_quest_day=self.next_quest_day, quests_done=self.quests_done, last_spot=self.last_quest_spot)

    @staticmethod
    def rank_of(u):
        xp = u.get("xp", 0)
        return 3 if xp >= RANKS[3][1] else 2 if xp >= RANKS[2][1] else 1 if xp >= RANKS[1][1] else 0

    def _victory_for(self, u, why):
        """An Ironling won a fight or took a city: it gains experience and may rise in rank."""
        if u is None or u["id"] not in self.units or self.is_barb(u["owner"]) or UNIT_TYPES[u["type"]].get("unique") \
                or u.get("hero") or UNIT_TYPES[u["type"]].get("builder"):
            return   # barbarians and special troops never rise in rank
        before = self.rank_of(u)
        u["xp"] = u.get("xp", 0) + 1
        after = self.rank_of(u)
        if after > before:
            if after == 2:
                u["df_bonus"] = u.get("df_bonus", 0) + 1
            else:
                u["atk_bonus"] = u.get("atk_bonus", 0) + 1
            u["hp"] = UNIT_TYPES[u["type"]]["hp"]
            extra = ("+1 defence" if after == 2 else "+1 attack") + ", fully healed"
            if after == 3 and self.vassals_on():
                extra += " - grant a Lord one of your villages and it rules there as your vassal"
            self.log(f"{self.kingdoms[u['owner']]['name']} {u['type']}#{u['id']} {why} and is now a "
                     f"{RANKS[after][0].upper()}! ({extra})", (u["owner"],))

    def _kill_credit(self, owner, victim_owner):
        if owner is not None and victim_owner is not None and owner != victim_owner:
            self.stats[owner]["kills"] += 1

    # ---- secret missions
    def _mission_kinds(self, i):
        n = len(self.kingdoms)
        foes = [j for j in range(n) if j != i and self.kingdoms[j]["alive"] and self.hostile(i, j) and self.cities_of(j)
                and not self.is_barb(j)]
        big = self.N >= 32
        walls = sum(1 for c in self.cities_of(i) if c["wall"] > 0)
        towers = sum(1 for t in self.towers.values() if t["owner"] == i)
        heroes = sum(1 for u in self.units_of(i) if self.rank_of(u) >= 2)
        # targets that need real work from where the kingdom stands now
        kinds = [("slayer", 6 if not big else 8), ("conqueror", 2 if not big else 3),
                 ("food", self.food(i) + 2), ("army", max(8, len(self.units_of(i)) + 4)),
                 ("treasury", max(50, self.kingdoms[i]["stars"] + 35)), ("towers", towers + 2)]
        if walls < len(self.cities_of(i)) and len(self.cities_of(i)) >= 2:
            kinds.append(("walls", min(len(self.cities_of(i)), walls + 2)))
        if heroes == 0:
            kinds.append(("hero", 1))
        if len(self.ruins) >= 2:
            kinds.append(("explorer", 2))
        if foes:
            kinds.append(("rival", self.rng.choice(foes)))
        return kinds

    def _new_mission(self, i):
        recent = self.stats[i].setdefault("recent", [])
        kinds = [kd for kd in self._mission_kinds(i) if kd[0] not in recent] or self._mission_kinds(i)
        kind, val = self.rng.choice(kinds)
        st = self.stats[i]
        m = dict(kind=kind, need=1 if kind == "rival" else val, target=val if kind == "rival" else None,
                 base={"slayer": st["kills"], "conqueror": st["captures"], "explorer": st["ruins"],
                       "rival": st["taken"].get(str(val), 0) if kind == "rival" else 0}.get(kind, 0),
                 since=self.day)
        self.missions[i] = m
        recent.append(kind)
        del recent[:-3]   # no repeats of the last three kinds

    def mission_text(self, m):
        if not m:
            return ""
        n, k = m["need"], m["kind"]
        return {"slayer": f"Destroy {n} enemy Ironlings",
                "conqueror": f"Capture {n} cities",
                "explorer": f"Explore {n} ruins",
                "walls": f"Have walls standing in {n} of your cities",
                "food": f"Reach {n} food",
                "army": f"Command {n} Ironlings at once",
                "treasury": f"Hold {n} stars at once",
                "hero": "Raise a Hero (an Ironling with 5 victories)",
                "towers": f"Have {n} towers standing",
                "rival": f"Take a city from {self.kingdoms[m['target']]['name']}" if m.get("target") is not None else "?"}[k]

    def mission_progress(self, i):
        m = self.missions[i]
        if not m:
            return 0, 1
        st, k = self.stats[i], m["kind"]
        have = {"slayer": lambda: st["kills"] - m["base"],
                "conqueror": lambda: st["captures"] - m["base"],
                "explorer": lambda: st["ruins"] - m["base"],
                "walls": lambda: sum(1 for c in self.cities_of(i) if c["wall"] > 0),
                "food": lambda: self.food(i),
                "army": lambda: len(self.units_of(i)),
                "treasury": lambda: self.kingdoms[i]["stars"],
                "hero": lambda: sum(1 for u in self.units_of(i) if self.rank_of(u) >= 2),
                "towers": lambda: sum(1 for t in self.towers.values() if t["owner"] == i),
                "rival": lambda: st["taken"].get(str(m["target"]), 0) - m["base"]}[k]()
        return max(0, min(have, m["need"])), m["need"]

    def _reward_spot(self, i):
        cap = self.capital_of(i)
        cities = ([cap] if cap and cap["owner"] == i else []) + self.cities_of(i)
        for c in cities:
            for p in [(c["x"], c["y"])] + list(c["area"]):
                if self.passable(p, False) and not self.unit_at(p) and not self.tower_at(p) and \
                        (not self.city_at(p) or self.city_at(p)["owner"] == i):
                    return p
        return None

    def _check_missions(self):
        for k in self.kingdoms:
            i = k["idx"]
            m = self.missions[i]
            if not k["alive"] or not m:
                continue
            if m["kind"] == "rival" and not self.kingdoms[m["target"]]["alive"]:
                self._new_mission(i)
                continue
            have, need = self.mission_progress(i)
            if have >= need:
                gain = 5
                k["stars"] += gain
                self.missions_done[i] += 1
                hu = self.hero_unit(i)
                if self.missions_done[i] == 1 and hu:
                    self.log(f"⚔ {hu['name']} has proven worthy and fights at FULL POWER from now on!", (i,))
                extra = ""
                spot = self._reward_spot(i)
                if spot:
                    u = self._spawn(i, "knight", spot)
                    u["xp"], u["atk_bonus"] = RANKS[1][1], 1
                    u["moved"] = u["acted"] = True
                    extra = " and a Veteran knight"
                self.log(f"{k['name']} completed a secret mission: {self.mission_text(m)}! Reward: {gain} stars{extra}.", (i,))
                self.log(f"{k['name']} completed a secret mission.", [j for j in range(len(self.kingdoms)) if j != i])
                self._new_mission(i)

    # ---- island quests
    def _quest_spot(self):
        caps = [(c["x"], c["y"]) for c in self.cities if c["capital_of"] is not None]
        land = self.main_land()
        cands = [p for p in land if self.terrain[p[1]][p[0]] in (PLAINS, FOREST) and not self.city_at(p)
                 and not self.tower_at(p) and not self.unit_at(p) and p not in self.ruins and p not in self.farms
                 and p not in self.resources and not any(p in c["area"] for c in self.cities)
                 and p not in self.sites and not self.relic_at(p)]
        if not cands:
            return None
        # fair and central: not next to anyone's capital, about as far from the two nearest capitals, in the middle of things
        def fair(p):
            d = sorted(cheb(p, q) for q in caps)
            return -(sum(d) / len(d)) - 2 * (d[1] - d[0] if len(d) > 1 else 0)
        cands = [p for p in cands if min(cheb(p, q) for q in caps) >= 3] or cands
        cands.sort(key=fair, reverse=True)
        last = self.last_quest_spot
        top = [p for p in cands[:max(2, len(cands) // 5)] if not last or cheb(p, last) >= 3] or cands[:1]
        p = self.rng.choice(top)
        self.last_quest_spot = list(p)
        return p

    def _start_quest(self):
        everyone = range(len(self.kingdoms))
        kind = self.rng.choice(["bounty", "treasure", "hill"])
        prize = 15 + self.day // 8
        if kind == "bounty":
            self.quest = dict(kind=kind, start=self.day, end=self.day + 10, prize=prize,
                              base=[st["kills"] for st in self.stats])
            self.log(f"📜 QUEST - Bounty hunt: the kingdom that destroys the most enemy Ironlings in the next 10 days "
                     f"(at least 2) wins {prize} stars.", everyone)
        else:
            p = self._quest_spot()
            if not p:
                return
            if kind == "treasure":
                self.quest = dict(kind=kind, start=self.day, end=self.day + 15, prize=prize, at=list(p))
                self.log(f"📜 QUEST - Lost treasure: a chest has washed up at {list(p)}. The first Ironling to reach it "
                         f"claims {prize} stars.", everyone)
            else:
                prize += 10
                self.quest = dict(kind=kind, start=self.day, end=self.day + 15, prize=prize, at=list(p), holder=None, held=0)
                self.log(f"📜 QUEST - King of the hill: plant your banner at {list(p)}. The first kingdom to keep an "
                         f"Ironling there for {HILL_HOLD_DAYS} days in a row wins {prize} stars, and that Ironling rises in rank.",
                         everyone)

    def _end_quest(self, winners, text):
        q = self.quest
        everyone = range(len(self.kingdoms))
        for w in winners:
            self.kingdoms[w]["stars"] += q["prize"] // len(winners)
        self.log(f"📜 {text}", everyone)
        self.quest = None
        self.quests_done += 1
        self.next_quest_day = self.day + QUEST_GAP

    def _quest_day(self):
        """Runs at the start of each day."""
        if not self.cfg.get("quests", True):
            return
        q = self.quest
        if q is None:
            if self.day >= self.next_quest_day:
                self._start_quest()
            return
        names = [k["name"] for k in self.kingdoms]
        if q["kind"] == "hill":
            u = self.unit_at(tuple(q["at"]))
            o = u["owner"] if u and not self.is_barb(u["owner"]) else None
            if o is None or o != q["holder"]:
                q["holder"], q["held"] = o, (1 if o is not None else 0)
            else:
                q["held"] += 1
            if o is not None and q["held"] >= HILL_HOLD_DAYS:
                for _ in range(RANKS[1][1]):
                    self._victory_for(u, "held the hill")
                return self._end_quest([o], f"{names[o]} held the hill for {HILL_HOLD_DAYS} days and wins {q['prize']} stars!")
        if q["kind"] == "bounty" and self.day >= q["end"]:
            got = [-1 if self.is_barb(i) else self.stats[i]["kills"] - (q["base"][i] if i < len(q["base"]) else 0)
                   for i in range(len(self.kingdoms))]
            best = max(got)
            if best >= 2:
                w = [i for i, g in enumerate(got) if g == best and self.kingdoms[i]["alive"]]
                return self._end_quest(w, f"The bounty hunt is over: {' and '.join(names[i] for i in w)} destroyed "
                                          f"{best} enemy Ironlings and {'share' if len(w) > 1 else 'win'} {q['prize']} stars!")
            return self._end_quest([], "The bounty hunt is over - nobody earned the bounty.")
        if self.day >= q["end"]:
            what = "chest sank back into the sea" if q["kind"] == "treasure" else "hill went unclaimed"
            return self._end_quest([], f"Quest over: the {what}.")

    def _quest_step(self, u, p):
        """An Ironling stepped on a tile: maybe it found the quest treasure."""
        q = self.quest
        if q and q["kind"] == "treasure" and tuple(q["at"]) == p and not self.is_barb(u["owner"]):
            self._end_quest([u["owner"]], f"{self.kingdoms[u['owner']]['name']} found the lost treasure and claims "
                                          f"{q['prize']} stars!")

    def quest_public(self, i=None):
        """What everyone can see about the running quest (i: the kingdom asking, for its own standing)."""
        q = self.quest
        if not q:
            return None
        names = [k["name"] for k in self.kingdoms]
        out = dict(kind=q["kind"], prize=q["prize"], days_left=max(0, q["end"] - self.day), at=q.get("at"))
        if q["kind"] == "bounty":
            got = [-1 if self.is_barb(j) else self.stats[j]["kills"] - (q["base"][j] if j < len(q["base"]) else 0)
                   for j in range(len(self.kingdoms))]
            best = max(got)
            out["text"] = f"Bounty hunt: most enemy Ironlings destroyed (at least 2) wins {q['prize']}★"
            out["leader"] = [names[j] for j, g in enumerate(got) if g == best and best > 0]
            out["score"] = best
            if i is not None:
                out["mine"] = got[i]
        elif q["kind"] == "treasure":
            out["text"] = f"Lost treasure at {q['at']}: first Ironling there claims {q['prize']}★"
        else:
            out["text"] = (f"King of the hill at {q['at']}: hold it {HILL_HOLD_DAYS} days in a row for {q['prize']}★")
            out["holder"] = names[q["holder"]] if q.get("holder") is not None else None
            out["held"] = q.get("held", 0)
        return out

    def quest_text(self, i):
        lines = []
        qp = self.quest_public(i)
        if qp:
            t = f"  {qp['text']} ({qp['days_left']} days left)"
            if qp["kind"] == "bounty":
                t += f" - leader: {', '.join(qp['leader']) or 'nobody yet'} ({qp['score']}); you: {qp.get('mine', 0)}"
            if qp["kind"] == "hill" and qp.get("holder"):
                t += f" - held by {qp['holder']} for {qp['held']} day(s)"
            lines.append(t)
        else:
            lines.append("  no island quest right now")
        m = self.missions[i] if self.cfg.get("quests", True) else None
        if m:
            have, need = self.mission_progress(i)
            lines.append(f"  YOUR SECRET MISSION: {self.mission_text(m)} - progress {have}/{need}. "
                         f"Reward: 5 stars and a Veteran knight. Only you know it.")
        return "\n".join(lines)

    # ---------------- barbarians and world events ----------------
    def wild_load(self, d):
        d = d or {}
        self.barb = d.get("barb")
        self.camps = d.get("camps") or {}        # "x,y" -> {hp, cd}
        self.event = d.get("event")              # the world event now, or None
        self.next_event_day = d.get("next_event_day", EVENT_FIRST_DAY)
        self.kraken_next = d.get("kraken_next", KRAKEN_FIRST)
        self.fortunes = {tuple(map(int, k2.split(","))): dict(v) for k2, v in (d.get("fortunes") or {}).items()}
        self.next_fortune = d.get("next_fortune", FORTUNE_FIRST)

    def wild_save(self):
        return dict(barb=self.barb, camps=self.camps, event=self.event, next_event_day=self.next_event_day,
                    kraken_next=self.kraken_next, next_fortune=self.next_fortune,
                    fortunes={f"{p[0]},{p[1]}": f for p, f in self.fortunes.items()})

    def is_barb(self, i):
        return i is not None and i == self.barb

    # ---------------- 3.0: the deep - krakens, fortunes and the Drowned Altar ----------------
    def _open_sea(self):
        """Water tiles with no land within 2 - where krakens rise."""
        N, T = self.N, self.terrain
        return [(x, y) for y in range(N) for x in range(N) if T[y][x] == WATER and all(
            not self.inb((x + dx, y + dy)) or T[y + dy][x + dx] == WATER for dx in range(-2, 3) for dy in range(-2, 3))]

    def _sea_day(self):
        if self.barb is None or self.day < self.kraken_next:
            return
        sea = self._open_sea()
        n_water = sum(row.count(WATER) for row in self.terrain)
        most = (1 if n_water >= 120 else 0) + (1 if n_water >= 450 else 0) + (1 if self.map_type in ("isles", "pangaea") else 0)
        alive = [u for u in self.units_of(self.barb) if u["type"] == "kraken"]
        if len(alive) >= most or not sea:
            self.kraken_next = self.day + 5
            return
        free = [p for p in sea if not self.unit_at(p) and all(cheb(p, (u["x"], u["y"])) >= 4 for u in self.units.values())]
        if not free:
            return
        p = self.rng.choice(free)
        k = self._spawn(self.barb, "kraken", p)
        k["moved"] = k["acted"] = True
        self.kraken_next = self.day + KRAKEN_EVERY
        self.log(f"🐙 A KRAKEN rises from the deep at {list(p)}! It drags boats and ships under. "
                 f"Bounty for slaying it: {KRAKEN_BOUNTY + self.day // 5} stars.", range(len(self.kingdoms)))

    def _bounty(self, victim, killer):
        if victim["type"] == "merchant" and killer is not None and not self.is_barb(killer):
            self.kingdoms[killer]["stars"] += MERCHANT_PLUNDER
            self.log(f"💰 {self.kingdoms[killer]['name']} sank a merchant ship of {self.kingdoms[victim['owner']]['name']} "
                     f"and seized {MERCHANT_PLUNDER} stars of cargo!", range(len(self.kingdoms)))
        if victim["type"] == "kraken" and killer is not None and not self.is_barb(killer):
            gain = KRAKEN_BOUNTY + self.day // 5
            self.kingdoms[killer]["stars"] += gain
            self.log(f"🐙 {self.kingdoms[killer]['name']} SLEW THE KRAKEN and claims the bounty of {gain} stars!",
                     range(len(self.kingdoms)))

    def idol_holder(self):
        """The kingdom whose Ironling carries the Idol of Cthulhu (sea monsters spare it)."""
        r = self.relics.get("idol") if hasattr(self, "relics") else None
        u = self.units.get(r["carrier"]) if r and r.get("carrier") is not None else None
        return u["owner"] if u else None

    def _fortune_day(self):
        if not self.cfg.get("world_events", True):
            return
        for p in [p for p, f in self.fortunes.items() if f["until"] <= self.day]:
            del self.fortunes[p]
        if self.day < self.next_fortune:
            return
        self.next_fortune = self.day + self.rng.randint(8, 12)
        kind = self.rng.choice(sorted(FORTUNES))
        T = self.terrain
        def shore(p):
            return any(self.inb((p[0] + dx, p[1] + dy)) and T[p[1] + dy][p[0] + dx] == WATER for dx, dy in NEIGH8)
        land = [p for p in sorted(self.main_land()) if T[p[1]][p[0]] in (PLAINS, FOREST) and not self.city_at(p)
                and not self.unit_at(p) and not self.camp_at(p) and not self.tower_at(p) and p not in self.ruins
                and p not in self.fortunes and not self.relic_at(p) and (not self.altar or (self.altar["x"], self.altar["y"]) != p)
                and all(cheb(p, (c["x"], c["y"])) >= 2 for c in self.cities)]
        if kind == "wreck":
            land = [p for p in land if shore(p)] or land
        if not land:
            return
        p = self.rng.choice(land)
        self.fortunes[p] = dict(kind=kind, until=self.day + FORTUNE_DAYS)
        self.log(f"💰 FORTUNE: {FORTUNES[kind]} at {list(p)}! The first Ironling there finds out what it holds - "
                 f"gold, nothing at all, or trouble. Gone in {FORTUNE_DAYS} days.", range(len(self.kingdoms)))

    def _open_fortune(self, u, p):
        f = self.fortunes.pop(p)
        nm, kind, r = self.kingdoms[u["owner"]]["name"], f["kind"], self.rng.random()
        everyone = range(len(self.kingdoms))
        if r < 0.5:
            gain = (8 if kind != "treasure" else 12) + self.day // 4
            self.kingdoms[u["owner"]]["stars"] += gain
            what = {"wreck": "a chest of coins in the wreck", "caravan": "the merchants' strongbox",
                    "treasure": "a hoard of old gold"}[kind]
            self.log(f"💰 {nm} found {what} at {list(p)}: +{gain} stars!", everyone)
        elif r < 0.75:
            what = {"wreck": "the wreck had already been picked clean", "caravan": "the carts were empty",
                    "treasure": "the mound held nothing but bones"}[kind]
            self.log(f"💰 {nm} searched {FORTUNES[kind]} at {list(p)} - {what}.", everyone)
        else:
            spots = [(p[0] + dx, p[1] + dy) for dx, dy in NEIGH8]
            spots = [q for q in spots if self.passable(q, False) and not self.unit_at(q) and not self.city_at(q)
                     and not self.camp_at(q) and not self.tower_at(q)]
            n = 0
            if self.barb is not None:
                for q in spots[:2]:
                    a = self._spawn(self.barb, "zombie" if self.zombie_mode() else "warrior", q)
                    a["moved"] = a["acted"] = True
                    n += 1
            if not n:
                u["hp"] = max(1, u["hp"] - 4)
            self.log(f"💰 It was a TRAP! {nm}'s Ironling was ambushed at {list(p)}" +
                     (f" by {'the dead' if self.zombie_mode() else 'bandits'}!" if n else " and badly hurt!"), everyone)

    def deep_text(self, i):
        k, out = self.kingdoms[i], []
        fs = [f"[{p[0]},{p[1]}] {FORTUNES[f['kind']]} ({f['until'] - self.day} days left)" for p, f in sorted(self.fortunes.items())]
        if fs:
            out.append("FORTUNES: " + "; ".join(fs))
        kr = [u for u in self.units.values() if u["type"] == "kraken" and (u["x"], u["y"]) in self.visible(i)]
        if kr:
            out.append("KRAKENS IN SIGHT: " + " ".join(f"[{u['x']},{u['y']}] hp {u['hp']}/30" for u in kr)
                       + (" (they spare you - you hold the Idol)" if self.idol_holder() == i else ""))
        a = getattr(self, "altar", None)
        if a and (a["x"], a["y"]) in k["explored"]:
            out.append(f"THE DROWNED ALTAR: [{a['x']},{a['y']}] - " + ("silent; its Idol is out in the world" if a["risen"] else
                       f"your offerings {a['offered'].get(str(i), 0)}/{ALTAR_PRICE}; best of any kingdom "
                       f"{max(a['offered'].values() or [0])}/{ALTAR_PRICE}"))
        return ("\n".join(out) + "\n\n") if out else ""

    def _place_altar(self):
        rr = random.Random(self.seed * 7919 + 11)
        caps = [(c["x"], c["y"]) for c in self.cities if c["capital_of"] is not None]
        T = self.terrain
        def shore(p):
            return sum(1 for dx, dy in NEIGH8 if self.inb((p[0] + dx, p[1] + dy)) and T[p[1] + dy][p[0] + dx] == WATER)
        cands = [p for p in self.main_land() if T[p[1]][p[0]] in (PLAINS, FOREST) and shore(p) >= 3 and not self.city_at(p)
                 and p not in self.area_of and p not in self.resources and p not in self.sites and p not in self.ruins
                 and not self.relic_at(p) and all(cheb(p, q) >= 5 for q in caps)]
        if not cands or not caps:
            self.altar = None
            return
        def fair(p):
            d = sorted(cheb(p, q) for q in caps)
            return -(d[1] - d[0] if len(d) > 1 else 0), p
        cands.sort(key=fair)
        p = rr.choice(cands[:max(2, len(cands) // 5)])
        self.altar = dict(x=p[0], y=p[1], offered={}, risen=False)

    def act_sacrifice(self, u):
        a = getattr(self, "altar", None)
        if not a:
            return "there is no Drowned Altar on this map"
        if cheb((u["x"], u["y"]), (a["x"], a["y"])) > 1:
            return "stand on or next to the Drowned Altar to make an offering"
        s = UNIT_TYPES[u["type"]]
        if self.is_barb(u["owner"]) or s.get("naval") or s.get("builder") or u.get("hero"):
            return "the altar wants an ordinary Ironling (not a Builder, ship or Hero)"
        if u["acted"]:
            return "unit already acted"
        if a["risen"]:
            return "Cthulhu has already given up his Idol - the altar is silent now"
        i, nm = u["owner"], self.kingdoms[u["owner"]]["name"]
        here = (u["x"], u["y"])
        self._kill(u)
        a["offered"][str(i)] = a["offered"].get(str(i), 0) + 1
        n = a["offered"][str(i)]
        everyone = range(len(self.kingdoms))
        if n < ALTAR_PRICE:
            self.log(f"🕯 {nm} gave an Ironling to the Drowned Altar ({n}/{ALTAR_PRICE}). Something vast stirs beneath the waves...", everyone)
            return None
        a["risen"] = True
        pos = (a["x"], a["y"])
        heirs = [o for o in self.units_of(i) if not UNIT_TYPES[o["type"]].get("naval") and not UNIT_TYPES[o["type"]].get("builder")
                 and not o.get("relic") and cheb((o["x"], o["y"]), pos) <= 2]
        heir = min(heirs, key=lambda o: (cheb((o["x"], o["y"]), pos), o["id"])) if heirs else None
        self.relics["idol"] = dict(x=pos[0], y=pos[1], carrier=None, home=False)
        if heir:
            self.relics["idol"].update(carrier=heir["id"], x=heir["x"], y=heir["y"])
            heir["relic"] = "idol"
        self.log(f"🐙 CTHULHU IS PLEASED. The Idol of Cthulhu rises from the Drowned Altar " +
                 (f"into the hands of {self.uname(heir)} of {nm}!" if heir else f"for {nm} - it lies on the altar at {list(pos)}.") +
                 " Sea monsters will spare its keepers, and its enemies wither beside it.", everyone)
        return None

    def zombie_mode(self):
        return getattr(self, "mode", "") == "zombie"

    def undead_bonus(self):
        """The dead grow stronger as the siege goes on."""
        return 0.5 * (self.day // 25) if self.zombie_mode() else 0

    def _place_grave(self):
        caps = [(c["x"], c["y"]) for c in self.cities if c["capital_of"] is not None]
        graves = [tuple(map(int, k2.split(","))) for k2 in self.camps]
        base = [p for p in self.main_land() if self.terrain[p[1]][p[0]] in (PLAINS, FOREST) and not self.city_at(p)
                and not self.unit_at(p) and not self.tower_at(p) and p not in self.resources and p not in self.farms
                and not any(p in c["area"] for c in self.cities if c["owner"] is not None)
                and p not in self.sites and not self.relic_at(p) and not self.camp_at(p)]
        cands = []
        for dc, dg in ((6, 4), (4, 3), (3, 2), (2, 1)):
            cands = [p for p in base if all(cheb(p, q) >= dc for q in caps) and all(cheb(p, q) >= dg for q in graves)]
            if cands:
                break
        if not cands:
            return None
        # graves open out in the wilds, far from the living: the furthest quarter of the island
        cands.sort(key=lambda p: -min([cheb(p, q) for q in caps] or [0]))
        p = self.rng.choice(sorted(cands[:max(3, len(cands) // 4)]))
        self.ruins.discard(p) if isinstance(self.ruins, set) else self.ruins.pop(p, None) if isinstance(self.ruins, dict) else None
        self.camps[f"{p[0]},{p[1]}"] = dict(hp=ZOMBIE_GRAVE_HP, cd=ZOMBIE_WAVE_EVERY, grave=True)
        return p

    def _undead_type(self):
        d, r = self.day, self.rng.random()
        if d >= 45 and r < min(0.3, (d - 35) / 150):
            return "abomination"
        if d >= 16 and r < min(0.55, (d - 8) / 80):
            return "ghoul"
        return "zombie"

    def living_count(self):
        return sum(1 for k in self.kingdoms if k["alive"] and not self.is_barb(k["idx"]))

    def undead_cap(self):
        return min(100, 12 + 4 * self.living_count() + int(self.day * 0.6))

    def live_camps(self):
        """Camps and open graves - the ones you can attack (a sealed grave is just earth for now)."""
        return [k2 for k2 in sorted(self.camps) if self.grave_open(k2) or not self.camps[k2].get("grave")]

    def grave_open(self, key):
        g = self.camps.get(key)
        return bool(g) and g.get("sealed", 0) <= self.day

    def wave_size(self, d=None):
        d = self.day if d is None else d
        return 2 * self.living_count() + int(d / ZOMBIE_WAVE_EVERY * WAVE_GROWTH)

    def _wild_spawn_spot(self):
        """Somewhere out in the wilds, well away from the living, where the dead claw out of the earth."""
        far = [(c["x"], c["y"]) for c in self.cities if c["owner"] is not None and not self.is_barb(c["owner"])]
        far += [(u["x"], u["y"]) for u in self.units.values() if not self.is_barb(u["owner"])]
        land = sorted(self.main_land())
        for gap in (5, 4, 3, 2, 1):
            for _ in range(40):
                p = self.rng.choice(land)
                if self.terrain[p[1]][p[0]] in (PLAINS, FOREST) and not self.unit_at(p) and not self.city_at(p) \
                        and not self.tower_at(p) and not self.camp_at(p) and all(cheb(p, q) >= gap for q in far):
                    return p
        return None

    def zombie_info(self):
        if not self.zombie_mode():
            return None
        d = self.day
        nxt = ZOMBIE_FIRST_WAVE if d < ZOMBIE_FIRST_WAVE else (d // ZOMBIE_WAVE_EVERY + 1) * ZOMBIE_WAVE_EVERY
        return dict(wave=max(0, d // ZOMBIE_WAVE_EVERY) if d >= ZOMBIE_FIRST_WAVE else 0, next_wave=nxt - d,
                    undead=len(self.units_of(self.barb)) if self.barb is not None else 0, graves=len(self.camps),
                    next_size=self.wave_size(d + max(1, nxt - d)), bonus=self.undead_bonus(), survive_to=int(self.cfg["max_days"]),
                    next_grave=ZOMBIE_GRAVE_EVERY - d % ZOMBIE_GRAVE_EVERY)

    def zombie_text(self):
        z = self.zombie_info()
        return (f"ZOMBIE SIEGE: day {self.day} of {z['survive_to']} - survive to the end. Wave {z['wave']}. "
                f"The next wave (about {z['next_size']} undead) rises in {z['next_wave']} day(s). Undead on the island: {z['undead']}. "
                f"Graves: {z['graves']}" + (f" (the dead now fight with +{z['bonus']:g} attack)" if z["bonus"] else "") + ".")

    def _zombie_day(self):
        everyone = range(len(self.kingdoms))
        d = self.day
        if (d >= ZOMBIE_GRAVE_EVERY and d % ZOMBIE_GRAVE_EVERY == 0) or (not self.camps and d % 8 == 0):
            p = self._place_grave()
            if p:
                self.log(f"🪦 The earth splits: a new GRAVE has opened at {list(p)}.", everyone)
        if d >= ZOMBIE_FIRST_WAVE and d % ZOMBIE_WAVE_EVERY == 0:
            w = d // ZOMBIE_WAVE_EVERY
            cap, have, n = self.undead_cap(), len(self.units_of(self.barb)), 0
            want = min(self.wave_size(), cap - have)
            graves = [k2 for k2 in sorted(self.camps) if self.grave_open(k2)]
            for j in range(max(0, want)):
                if graves and j % 2 == 0:   # half climb out of the graves, the rest out of the wild earth
                    u = self._spawn_raider(graves[j % len(graves)], self._undead_type())
                else:
                    p = self._wild_spawn_spot()
                    u = self._spawn(self.barb, self._undead_type(), p) if p else None
                    if u:
                        u["moved"] = u["acted"] = True
                n += 1 if u else 0
            if n:
                extra = " The dead grow STRONGER." if d % 30 == 0 else ""
                self.log(f"🧟 WAVE {w}: {n} undead claw their way out of the graves.{extra}", everyone)

    def camp_at(self, p):
        return self.camps.get(f"{p[0]},{p[1]}")

    def _place_camp(self):
        caps = [(c["x"], c["y"]) for c in self.cities if c["capital_of"] is not None]
        land = self.main_land()
        camps = [tuple(map(int, k2.split(","))) for k2 in self.camps]
        cands = [p for p in land if self.terrain[p[1]][p[0]] in (PLAINS, FOREST) and not self.city_at(p)
                 and not self.unit_at(p) and not self.tower_at(p) and p not in self.ruins and p not in self.resources
                 and p not in self.farms and not any(p in c["area"] for c in self.cities)
                 and all(cheb(p, q) >= 4 for q in caps) and all(cheb(p, (c["x"], c["y"])) >= 2 for c in self.cities)
                 and all(cheb(p, q) >= 5 for q in camps) and p not in self.sites and not self.relic_at(p)
                 and (not self.quest or not self.quest.get("at") or tuple(self.quest["at"]) != p)]
        if self.mode == "rebellion" and self.liege is not None:   # the empire keeps its own lands clear of camps
            far = [p for p in cands if all(cheb(p, (c["x"], c["y"])) >= 5 for c in self.cities_of(self.liege))]
            cands = far or cands
        if not cands:
            return None
        # fair: far from every capital, and about as far from the two nearest ones, so neighbours share the trouble
        def fair(p):
            d = sorted(cheb(p, q) for q in caps)
            return -(d[0] - 2 * ((d[1] - d[0]) if len(d) > 1 else 0))
        cands.sort(key=fair)
        p = self.rng.choice(sorted(cands[:max(3, len(cands) // 5)]))
        self.camps[f"{p[0]},{p[1]}"] = dict(hp=CAMP_HP, cd=4)
        return p

    def _setup_barbarians(self):
        if self.zombie_mode():
            kc = dict(name="The Undead", civ="undead", color=CIVS["undead"]["color"], provider="barbarian",
                      model="", base_url="", api_key_env="")
            self.barb = self._add_kingdom(kc, "undead")
            for _ in range(2 + self.N // 12):
                p = self._place_grave()
                if p:
                    self._spawn_raider(f"{p[0]},{p[1]}", "zombie")
            return
        kc = dict(name="Barbarians", civ="barbarians", color=CIVS["barbarians"]["color"], provider="barbarian",
                  model="", base_url="", api_key_env="")
        self.barb = self._add_kingdom(kc, "barbarians")
        for _ in range(max(1, self.N // 10)):
            p = self._place_camp()
            if p:
                self._spawn_raider(f"{p[0]},{p[1]}", "warrior")

    def _spawn_raider(self, key, typ=None):
        x, y = map(int, key.split(","))
        spots = [(x + dx, y + dy) for dx, dy in NEIGH8]
        spots = [q for q in spots if self.passable(q, False) and not self.unit_at(q) and not self.tower_at(q)
                 and not self.city_at(q) and not self.camp_at(q)]
        if not spots:
            return None
        r = self.rng.random()
        if not typ and self.zombie_mode():
            typ = self._undead_type()
        typ = typ or ("warrior" if r < 0.45 else "horseman" if r < 0.75 else "archer")
        u = self._spawn(self.barb, typ, self.rng.choice(spots))
        u["camp"] = key
        u["moved"] = u["acted"] = True
        return u

    def act_pillage(self, u):
        c = self.city_at((u["x"], u["y"]))
        if not c or c["owner"] is None or c["owner"] == u["owner"] or c["wall"] > 0:
            return "nothing to pillage here"
        if u["moved"] or u["acted"]:
            return "pillaging takes the whole turn"
        o = c["owner"]
        if self.zombie_mode():
            c["owner"], c["project"] = None, None
            if c.get("wonder"):
                c["wonder"] = None
            for tw in self.towers_in(c):
                self.towers.pop(tw["id"], None)
                self.tpos.pop((tw["x"], tw["y"]), None)
            u["acted"] = u["moved"] = True
            self.log(f"🧟 The dead OVERRAN {c['name']}! {self.kingdoms[o]['name']} has lost it - take it back.", range(len(self.kingdoms)))
            self._check_fall(o)
            return None
        take = min(self.kingdoms[o]["stars"], 5 + self.day // 8)
        self.kingdoms[o]["stars"] -= take
        u["acted"] = u["moved"] = True
        self.log(f"🔥 Barbarians pillaged {c['name']} and carried off {take} stars from {self.kingdoms[o]['name']}!", (o,))
        return None

    def _hit_camp(self, u, p, dmg):
        key = f"{p[0]},{p[1]}"
        camp = self.camps[key]
        camp["hp"] -= dmg
        an = self.kingdoms[u["owner"]]["name"]
        if camp["hp"] > 0:
            what, mx = ("grave", ZOMBIE_GRAVE_HP) if camp.get("grave") else ("barbarian camp", CAMP_HP)
            return f"{an} {u['type']}#{u['id']} attacked the {what} at {list(p)} for {dmg} ({camp['hp']}/{mx} left)"
        if camp.get("grave"):
            camp["hp"], camp["sealed"] = ZOMBIE_GRAVE_HP, self.day + GRAVE_SEALED_DAYS
            gain = 5 + self.day // 12
            self.kingdoms[u["owner"]]["stars"] += gain
            self._victory_for(u, "sealed a grave")
            self.log(f"🪦 {an} SEALED the grave at {list(p)} for {GRAVE_SEALED_DAYS} days and found {gain} stars of grave goods!",
                     range(len(self.kingdoms)))
            return f"{an} {u['type']}#{u['id']} sealed the grave at {list(p)}"
        del self.camps[key]
        gain = 15 + self.day // 5
        self.kingdoms[u["owner"]]["stars"] += gain
        self.kingdoms[u["owner"]]["res"]["iron"] += 2
        self._victory_for(u, "burned a barbarian camp")
        self.log(f"🔥 {an} burned the barbarian camp at {list(p)} and seized {gain} stars and 2 iron of loot!", range(len(self.kingdoms)))
        return f"{an} {u['type']}#{u['id']} destroyed the barbarian camp at {list(p)}"

    def _wild_day(self):
        """Runs at the start of each day: camps send out raiders, world events come and go."""
        everyone = range(len(self.kingdoms))
        self._sea_day()
        self._fortune_day()
        if self.barb is not None and self.zombie_mode():
            self._zombie_day()
        elif self.barb is not None:
            for key, camp in self.camps.items():
                camp["cd"] -= 1
                if camp["cd"] <= 0:
                    camp["cd"] = CAMP_SPAWN_EVERY
                    if sum(1 for u in self.units_of(self.barb) if u.get("camp") == key) < CAMP_MAX_RAIDERS:
                        self._spawn_raider(key)
        if not self.cfg.get("world_events", True):
            return
        ev = self.event
        if ev and self.day >= ev["until"]:
            if ev["kind"] in ("gold_rush", "drought"):
                self.log(f"🌍 The {ev['kind'].replace('_', ' ')} is over.", everyone)
            self.event = None
        if self.event is None and self.day >= self.next_event_day:
            kinds = ["gold_rush", "drought", "plague", "festival"] + (["uprising"] if self.barb is not None else [])
            kind = self.rng.choice(kinds)
            self.next_event_day = self.day + self.rng.randint(14, 18)
            self.event = dict(kind=kind, start=self.day, until=self.day + {"gold_rush": 5, "drought": 4}.get(kind, 2))
            if kind == "plague":
                for u in self.units.values():
                    c = self.city_at((u["x"], u["y"]))
                    if c and not self.is_barb(u["owner"]):
                        u["hp"] = max(1, u["hp"] - 4)
            elif kind == "festival":
                for u in self.units.values():
                    if not self.is_barb(u["owner"]):
                        u["hp"] = UNIT_TYPES[u["type"]]["hp"]
                for j, o in enumerate(self.overlord):
                    if o is not None:
                        self.loyalty[j] = min(100, self.loyalty[j] + 10)
            elif kind == "uprising" and self.zombie_mode():
                p = self._place_grave()
                if p:
                    for _ in range(3):
                        self._spawn_raider(f"{p[0]},{p[1]}")
            elif kind == "uprising":
                p = self._place_camp()
                if p:
                    key = f"{p[0]},{p[1]}"
                    self._spawn_raider(key)
                    self._spawn_raider(key)
                    self.camps[key]["cd"] = CAMP_SPAWN_EVERY
            txt = EVENTS[kind] if not (kind == "uprising" and self.zombie_mode()) else "🌍 THE DEAD RISE! A new grave has opened."
            self.log(txt + (f" (at {list(p)})" if kind == "uprising" and p else ""), everyone)

    def event_active(self, kind):
        return bool(self.event and self.event["kind"] == kind and self.day < self.event["until"])

    def event_public(self):
        ev = self.event
        if not ev:
            return None
        return dict(kind=ev["kind"], text=EVENTS[ev["kind"]].replace("🌍 ", ""), days_left=max(0, ev["until"] - self.day),
                    lasting=ev["kind"] in ("gold_rush", "drought"))

    # ---------------- vassal kingdoms (Standard mode): granting, tribute, loyalty, revoking, independence, surrender
    def vassals_on(self):
        return self.mode != "rebellion" and bool(self.cfg.get("vassals", True))

    def vassals_of(self, i):
        return [j for j, o in enumerate(self.overlord) if o == i and self.kingdoms[j]["alive"]]

    def bloc(self, i):
        """A kingdom and the vassals that serve it."""
        return [i] + self.vassals_of(i)

    def _add_kingdom(self, kc, civ):
        """A new kingdom joins the game in the middle of it (a vassal created by a grant)."""
        j = len(self.kingdoms)
        self.cfg["kingdoms"].append(kc)
        self.kingdoms.append(dict(idx=j, name=kc["name"], civ=civ, color=kc["color"], alive=True, stars=0, notes="",
                                  inbox=[], explored=set(), known_cities={}, last_thoughts="", calls=0, in_tokens=0,
                                  out_tokens=0, errors=0, cfg=kc, fell_on_day=None))
        for arr, v in ((self.dom_streak, 0), (self.overlord, None), (self.loyalty, 50), (self.tribute, 0),
                       (self.rebel_streak, 0), (self.no_rebel_until, 0), (self.revoke_cd, 0),
                       (self.missions, None), (self.missions_done, 0)):
            arr.append(v)
        self.stats.append(dict(kills=0, captures=0, ruins=0, taken={}))
        self.prev.append(dict(cities=1, captures=0))
        if hasattr(self, "team"):
            self.team.append(None)
        self._eco_kingdom(self.kingdoms[j])
        return j

    def grant_block(self, i, u):
        """Why kingdom i can't grant the village under Ironling u right now (None if it can)."""
        if not self.vassals_on():
            return "vassal kingdoms are switched off in this game"
        if not u or u["owner"] != i:
            return "not your Ironling"
        if self.rank_of(u) < 3:
            return f"only a Lord ({RANKS[3][1]} victories) can be granted a village"
        if self.overlord[i] is not None:
            return "a vassal can't create vassals of its own"
        if len(self.vassals_of(i)) >= MAX_VASSALS:
            return f"you already have {MAX_VASSALS} vassals"
        if len(self.kingdoms) >= MAX_KINGDOMS:
            return "there is no room for another kingdom"
        c = self.city_at((u["x"], u["y"]))
        if not c or c["owner"] != i:
            return "the Lord must stand in one of your villages"
        if c["capital_of"] is not None:
            return "you can't grant a capital"
        if len(self.cities_of(i)) < 3:
            return "you need at least 3 cities to grant one away"
        return None

    def act_grant(self, i, uid):
        u = self.units.get(int(uid)) if str(uid).lstrip("-").isdigit() else None
        e = self.grant_block(i, u)
        if e:
            return e
        c = self.city_at((u["x"], u["y"]))
        k = self.kingdoms[i]
        used = {kk["cfg"].get("hero", "") for kk in self.kingdoms}
        first = next((nm for nm in self.rng.sample(LORD_NAMES, len(LORD_NAMES)) if f"Lord {nm} of {c['name']}" not in used), "Ivo")
        n = int(k["color"][1:], 16)
        col = "#%02x%02x%02x" % tuple(int(v + (255 - v) * 0.4) for v in ((n >> 16) & 255, (n >> 8) & 255, n & 255))
        name = f"Lord {first}"
        while any(kk["name"] == name for kk in self.kingdoms):
            name += "+"
        kc = dict(name=name[:20], civ=k["civ"], color=col, provider="bot", model="", base_url="", api_key_env="",
                  hero=f"Lord {first} of {c['name']}", people=f"{c['name']} March", vassal_of=i)
        j = self._add_kingdom(kc, k["civ"])
        c["owner"], c["capital_of"] = j, j
        for tw in self.towers_in(c):
            tw["owner"] = j
        u["owner"] = j
        u["moved"] = u["acted"] = True
        spots = [p for p in c["area"] if p != (c["x"], c["y"]) and self.passable(p, False) and not self.unit_at(p)
                 and not self.tower_at(p)]
        if spots:
            nu = self._spawn(j, "warrior", self.rng.choice(spots))
            nu["moved"] = nu["acted"] = True
        self.kingdoms[j]["stars"] = 6
        self.overlord[j], self.tribute[j], self.loyalty[j] = i, GRANT_TRIBUTE, 70
        self.no_rebel_until[j] = self.day + 10
        for m in range(len(self.kingdoms) - 1):   # the new house shares its lord's friends and enemies
            if m == i or not self.hostile(i, m):
                self._make_peace(j, m)
        self.kingdoms[j]["explored"] = set(k["explored"])
        if self.cfg.get("quests", True):
            self._new_mission(j)
        self.log(f"👑 {k['name']} granted {c['name']} to {kc['hero']}. A new house rises as {k['name']}'s vassal, "
                 f"paying {GRANT_TRIBUTE}% tribute.", range(len(self.kingdoms)))
        return None

    def act_give(self, i, pos):
        """A vassal hands one of its villages to its overlord - for loyalty in return."""
        L = self.overlord[i]
        c = self.city_at(tuple(pos)) if pos else None
        if L is None:
            return "you have no overlord to give a city to"
        if not c or c["owner"] != i:
            return "that isn't your city"
        if c["capital_of"] is not None:
            return "you can't give away a capital"
        c["owner"] = L
        for tw in self.towers_in(c):
            tw["owner"] = L
        self.loyalty[i] = min(100, self.loyalty[i] + 10)
        self.revoke_cd[i] = max(self.revoke_cd[i], self.day + 10)
        self.log(f"{self.kingdoms[i]['name']} offered {c['name']} to {self.kingdoms[L]['name']} as a sign of loyalty.",
                 (i, L))
        return None

    def revoke_block(self, i, c):
        if not self.vassals_on():
            return "vassal kingdoms are switched off in this game"
        if not c or c["owner"] is None or self.overlord[c["owner"]] != i:
            return "that isn't a village of one of your vassals"
        j = c["owner"]
        if c["capital_of"] is not None:
            return "you can't take a vassal's seat"
        if self.loyalty[j] >= REVOKE_BELOW:
            return f"{self.kingdoms[j]['name']} is too loyal (loyalty {self.loyalty[j]}; it must be under {REVOKE_BELOW})"
        if self.day < self.revoke_cd[j]:
            return f"you can't take another village from {self.kingdoms[j]['name']} before day {self.revoke_cd[j]}"
        if j in self.revoke_req:
            return "you are already waiting for their answer"
        return None

    def act_revoke(self, i, pos):
        c = self.city_at(tuple(pos)) if pos else None
        e = self.revoke_block(i, c)
        if e:
            return e
        j = c["owner"]
        self.revoke_req[j] = dict(city=[c["x"], c["y"]], by=i, day=self.day)
        self.log(f"{self.kingdoms[i]['name']} demands that {self.kingdoms[j]['name']} hands back {c['name']}.", (i, j))
        if self.kingdoms[j]["cfg"].get("provider") != "human":
            strong = len(self.cities_of(j)) * 2 >= len(self.cities_of(i))
            self.act_answer(j, "refuse" if (strong or self.loyalty[j] < 20) and not self.can_rebel(j) else "accept")
        return None

    def act_answer(self, j, answer):
        req = self.revoke_req.pop(j, None)
        if not req:
            return "nobody is asking you for a village"
        i = req["by"]
        c = self.city_at(tuple(req["city"]))
        if str(answer).lower().startswith("ref"):
            e = self.can_rebel(j)
            if e:
                self.revoke_req[j] = req
                return e
            self.log(f"{self.kingdoms[j]['name']} REFUSES to hand back {c['name'] if c else 'the village'}!", (i, j))
            return self._declare_std(j)
        if c and c["owner"] == j:
            c["owner"] = i
            for tw in self.towers_in(c):
                tw["owner"] = i
        self.loyalty[j] = max(0, self.loyalty[j] - 5)
        self.revoke_cd[j] = self.day + REVOKE_COOLDOWN
        self.log(f"{self.kingdoms[j]['name']} handed {c['name'] if c else 'the village'} back to {self.kingdoms[i]['name']}.", (i, j))
        return None

    def _declare_std(self, j):
        """A vassal breaks away: a war of independence against its overlord."""
        L = self.overlord[j]
        everyone = range(len(self.kingdoms))
        self.overlord[j], self.tribute[j] = None, 0
        self.revoke_req.pop(j, None)
        self._make_war(j, L)
        self.indep_war[j] = dict(parent=L, since=self.day)
        self.log(f"!!! {self.kingdoms[j]['name']} breaks away from {self.kingdoms[L]['name']} - a WAR OF INDEPENDENCE! "
                 f"Hold your seat for {INDEPENDENCE_DAYS} days to be free. !!!", everyone)
        for v in self.vassals_of(L):
            if self.kingdoms[v]["cfg"].get("provider") == "human":
                continue
            if self.loyalty[v] >= 60:
                self._make_war(v, j)
                self.log(f"{self.kingdoms[v]['name']} stands by {self.kingdoms[L]['name']}.", everyone)
            elif self.loyalty[v] < 30 and not self.can_rebel(v):
                self._declare_std(v)
            else:
                self.log(f"{self.kingdoms[v]['name']} stays out of it.", everyone)
        return None

    def _indep_crushed(self, j, by):
        """The overlord's side took a breakaway's seat: the seat is handed back, its other villages return,
        and it serves again on heavier tribute."""
        w = self.indep_war.pop(j, None)
        if not w:
            return
        L = w["parent"]
        if not self.kingdoms[L]["alive"]:
            return
        seat = next((c for c in self.cities if c["capital_of"] == j), None)
        for c in self.cities_of(j):
            if c is not seat:
                c["owner"] = L
        if seat:
            seat["owner"] = j
        self.overlord[j], self.tribute[j], self.loyalty[j] = L, SURRENDER_TRIBUTE, 35
        self.no_rebel_until[j] = self.day + 30
        for m in self.bloc(L):
            if m != j:
                self._make_peace(j, m)
        self.log(f"*** {self.kingdoms[j]['name']}'s war of independence is CRUSHED. It serves "
                 f"{self.kingdoms[L]['name']} again, paying {SURRENDER_TRIBUTE}% tribute. ***", range(len(self.kingdoms)))

    def surrender_block(self, i, to):
        if not self.vassals_on():
            return "surrendering is switched off in this game"
        if self.overlord[i] is not None:
            return "you are already a vassal"
        cap = self.capital_of(i)
        if cap and cap["owner"] == i:
            return "you can only surrender after losing your capital"
        if to is None or to == i or not 0 <= to < len(self.kingdoms) or not self.kingdoms[to]["alive"] or self.is_barb(to):
            return "no such kingdom"
        if self.overlord[to] is not None:
            return f"{self.kingdoms[to]['name']} is itself a vassal"
        if not self.hostile(i, to):
            return f"you are not at war with {self.kingdoms[to]['name']}"
        if len(self.vassals_of(to)) >= MAX_VASSALS:
            return f"{self.kingdoms[to]['name']} has no room for another vassal"
        return None

    def surrender_options(self, i):
        return [t for t in range(len(self.kingdoms)) if not self.surrender_block(i, t)]

    def act_surrender(self, i, to):
        if isinstance(to, str) and not to.isdigit():
            to = next((kk["idx"] for kk in self.kingdoms if kk["name"].lower() == to.lower()), None)
        to = int(to) if to is not None else None
        e = self.surrender_block(i, to)
        if e:
            return e
        for v in self.vassals_of(i):   # its own vassals go free
            self.overlord[v] = None
        self.overlord[i], self.tribute[i], self.loyalty[i] = to, SURRENDER_TRIBUTE, 40
        self.no_rebel_until[i] = self.day + 30
        for m in self.bloc(to):
            if m != i:
                self._make_peace(i, m)
        self.indep_war.pop(i, None)
        self.log(f"🏳 {self.kingdoms[i]['name']} SURRENDERS and becomes a vassal of {self.kingdoms[to]['name']}, "
                 f"paying {SURRENDER_TRIBUTE}% tribute.", range(len(self.kingdoms)))
        return None

    def _fealty_day(self):
        """Each day: tribute, loyalty, answers to demands, wars of independence, and what the bots decide."""
        if not self.vassals_on():
            return
        n = len(self.kingdoms)
        everyone = range(n)
        for j in range(n):
            kj = self.kingdoms[j]
            if not kj["alive"]:
                continue
            L = self.overlord[j]
            if L is not None and not self.kingdoms[L]["alive"]:
                self.overlord[j], self.tribute[j] = None, 0
                self.log(f"With {self.kingdoms[L]['name']} gone, {kj['name']} stands free.", everyone)
                L = None
            if L is not None:
                pay = min(kj["stars"], self.income(j) * self.tribute[j] // 100)
                if pay > 0:
                    kj["stars"] -= pay
                    self.kingdoms[L]["stars"] += pay
                # loyalty: light tribute and shared wins raise it; heavy tribute, a losing overlord and growing big lower it
                d = 1 if self.tribute[j] <= GRANT_TRIBUTE else -1 if self.tribute[j] >= SURRENDER_TRIBUTE else 0
                won = (self.stats[L]["captures"] - self.prev[L]["captures"]) + (self.stats[j]["captures"] - self.prev[j]["captures"])
                d += 2 * min(2, won)
                if len(self.cities_of(L)) < self.prev[L]["cities"]:
                    d -= 3
                if len(self.cities_of(j)) >= len(self.cities_of(L)):
                    d -= 3
                d += self.rng.choice((-1, 0, 0, 1))
                self.loyalty[j] = max(0, min(100, self.loyalty[j] + d))
                # a human vassal that ignored a demand for a village gives it up
                req = self.revoke_req.get(j)
                if req and self.day > req["day"] + 1:
                    self.act_answer(j, "accept")
                if kj["cfg"].get("provider") != "human" and not self.can_rebel(j):
                    if self.loyalty[j] <= 15 or (self.loyalty[j] <= 35 and len(self.cities_of(j)) >= len(self.cities_of(L))):
                        self._declare_std(j)
            elif kj["cfg"].get("provider") != "human":
                # a beaten bot without its capital surrenders to whoever holds it
                cap = self.capital_of(j)
                if cap and cap["owner"] not in (None, j) and len(self.cities_of(j)) <= 2:
                    near = sum(1 for u in self.units.values() if self.hostile(u["owner"], j)
                               and any(cheb((u["x"], u["y"]), (c["x"], c["y"])) <= 2 for c in self.cities_of(j)))
                    if near >= 2 and not self.surrender_block(j, cap["owner"]):
                        self.act_surrender(j, cap["owner"])
        # bot overlords take back villages from disloyal, growing vassals
        for j in range(n):
            L = self.overlord[j]
            if L is None or not self.kingdoms[j]["alive"] or self.kingdoms[L]["cfg"].get("provider") == "human":
                continue
            if self.loyalty[j] < 30 and len(self.cities_of(j)) >= 3:
                home = self.capital_of(L)
                opts = [c for c in self.cities_of(j) if not self.revoke_block(L, c)]
                if opts and home:
                    c = min(opts, key=lambda c2: cheb((c2["x"], c2["y"]), (home["x"], home["y"])))
                    self.act_revoke(L, [c["x"], c["y"]])
        # wars of independence
        for j, w in list(self.indep_war.items()):
            if not self.kingdoms[j]["alive"]:
                self.indep_war.pop(j, None)
            elif self.day - w["since"] >= INDEPENDENCE_DAYS:
                self.indep_war.pop(j, None)
                self.log(f"🎉 {self.kingdoms[j]['name']} held out for {INDEPENDENCE_DAYS} days and is FREE of "
                         f"{self.kingdoms[w['parent']]['name']}!", everyone)
        for j in range(n):
            self.prev[j] = dict(cities=len(self.cities_of(j)), captures=self.stats[j]["captures"])

    def fealty_status_short(self, i):
        if not self.vassals_on():
            return None
        L = self.overlord[i]
        if L is not None:
            return (f"You are a vassal of {self.kingdoms[L]['name']}: you pay {self.tribute[i]}% tribute and fight its enemies. "
                    f"Your loyalty: {self.loyalty[i]}/100.")
        if i in self.indep_war:
            w = self.indep_war[i]
            return (f"War of independence against {self.kingdoms[w['parent']]['name']}: hold your seat until day "
                    f"{w['since'] + INDEPENDENCE_DAYS} to be free.")
        return None

    def fealty_status(self, i):
        """Plain words about kingdom i's vassals or overlord (Standard mode)."""
        if not self.vassals_on():
            return None
        names = [k["name"] for k in self.kingdoms]
        out = []
        L = self.overlord[i]
        if L is not None:
            e = self.can_rebel(i)
            out.append(f"You are a VASSAL of {names[L]}: you pay {self.tribute[i]}% of your income as tribute, cannot "
                       f"attack kingdoms at peace with you, and fight {names[L]}'s enemies. Your loyalty: {self.loyalty[i]}/100. "
                       f"You may give one of your villages to {names[L]} for +10 loyalty: {{\"give\": [x,y]}}. To break "
                       f"away: {{\"declare\": \"independence\"}}" + (f" (not yet: {e})" if e else "")
                       + f" - then hold your seat for {INDEPENDENCE_DAYS} days to be free.")
            req = self.revoke_req.get(i)
            if req:
                out.append(f"{names[req['by']]} DEMANDS your village at {req['city']}. Answer with "
                           f"{{\"answer\": \"accept\"}} or {{\"answer\": \"refuse\"}} (refusing starts a war of independence).")
        vs = self.vassals_of(i)
        if vs:
            out.append("Your VASSALS (they pay you tribute, fight your enemies and count towards your domination): "
                       + "; ".join(f"{names[v]} loyalty {self.loyalty[v]}, {len(self.cities_of(v))} cities" for v in vs)
                       + f". To take back a village from a vassal with loyalty under {REVOKE_BELOW}: {{\"revoke\": [x,y]}}.")
        if i in self.indep_war:
            w = self.indep_war[i]
            out.append(f"You are fighting a WAR OF INDEPENDENCE against {names[w['parent']]}: hold your seat until day "
                       f"{w['since'] + INDEPENDENCE_DAYS} to be free.")
        if L is None and len(vs) < MAX_VASSALS:
            lords = [u for u in self.units_of(i) if self.rank_of(u) == 3]
            if lords:
                out.append("You have a LORD: move it into one of your villages (not the capital) and order "
                           "{\"grant\": unit_id} - that village becomes a vassal kingdom that serves you.")
        opts = self.surrender_options(i)
        if opts:
            out.append("You have lost your capital. You may surrender and become a vassal: {\"surrender\": \"Name\"} - "
                       "allowed to: " + ", ".join(names[t] for t in opts) + ".")
        return " ".join(out) or None

    # ---------------- diplomacy: peace, vassals and the Rebellion mode ----------------
    def dip_load(self, d):
        n = len(self.kingdoms)
        d = d or {}
        self.mode = d.get("mode", self.cfg.get("mode", "standard"))
        self.liege = d.get("liege")
        self.overlord = list(d.get("overlord", [None] * n))
        self.peace = {tuple(sorted(p)) for p in d.get("peace", [])}
        self.loyalty = list(d.get("loyalty", [50] * n))
        self.tribute = list(d.get("tribute", [0] * n))
        self.rebels = set(d.get("rebels", []))
        self.loyalists = set(d.get("loyalists", []))
        self.rebel_streak = list(d.get("rebel_streak", [0] * n))
        self.no_rebel_until = list(d.get("no_rebel_until", [0] * n))
        self.revoke_cd = list(d.get("revoke_cd", [0] * n))
        self.revoke_req = {int(k2): v for k2, v in (d.get("revoke_req") or {}).items()}
        self.indep_war = {int(k2): v for k2, v in (d.get("indep_war") or {}).items()}
        self.prev = d.get("prev") or [dict(cities=1, captures=0) for _ in range(n)]
        self.treaties = {tuple(map(int, k2.split(","))): v for k2, v in (d.get("treaties") or {}).items()}
        self.offers = {tuple(map(int, k2.split(","))): v for k2, v in (d.get("offers") or {}).items()}
        self.oathbreaker = {int(k2): v for k2, v in (d.get("oathbreaker") or {}).items()}
        self.grudge = {k2: float(v) for k2, v in (d.get("grudge") or {}).items()}
        self.demands = {tuple(map(int, k2.split(","))): dict(v) for k2, v in (d.get("demands") or {}).items()}
        self.last_demand = {k2: v for k2, v in (d.get("last_demand") or {}).items()}
        self._coal_said = {tuple(map(int, k2.split(","))): v for k2, v in (d.get("coal") or {}).items()}
        self.chats = {k2: list(v) for k2, v in (d.get("chats") or {}).items()}

    def dip_save(self):
        return dict(mode=self.mode, liege=self.liege, overlord=self.overlord, peace=sorted(list(p) for p in self.peace),
                    loyalty=self.loyalty, tribute=self.tribute, rebels=sorted(self.rebels),
                    loyalists=sorted(self.loyalists), rebel_streak=self.rebel_streak, no_rebel_until=self.no_rebel_until,
                    revoke_cd=self.revoke_cd, revoke_req={str(k2): v for k2, v in self.revoke_req.items()},
                    indep_war={str(k2): v for k2, v in self.indep_war.items()}, prev=self.prev,
                    treaties={f"{a},{b}": v for (a, b), v in self.treaties.items()},
                    offers={f"{a},{b}": v for (a, b), v in self.offers.items()},
                    oathbreaker={str(k2): v for k2, v in self.oathbreaker.items()},
                    grudge=dict(getattr(self, "grudge", {})),
                    demands={f"{a},{b}": v for (a, b), v in getattr(self, "demands", {}).items()},
                    last_demand=getattr(self, "last_demand", {}),
                    coal={f"{a},{b}": v for (a, b), v in (getattr(self, "_coal_said", None) or {}).items()},
                    chats=getattr(self, "chats", {}))

    # ---- talking with rival leaders: a conversation per pair of kingdoms, and deals that are answered at once
    def chat_key(self, i, j):
        return f"{min(i, j)},{max(i, j)}"

    def chat_add(self, frm, to, text, deal=None, result=None):
        log = self.__dict__.setdefault("chats", {}).setdefault(self.chat_key(frm, to), [])
        log.append(dict(day=self.day, frm=frm, text=str(text)[:400], deal=deal, result=result))
        del log[:-40]

    def chat_of(self, i, j):
        return list(getattr(self, "chats", {}).get(self.chat_key(i, j), []))

    def talk_power(self, j):
        return sum(len(self.cities_of(x)) for x in self.bloc(j)) * 3 + sum(len(self.units_of(x)) for x in self.bloc(j))

    def talk_leaders(self):
        ws = self.victory_watch()
        return {v["kingdom"] for v in ws} | {self.top(v["kingdom"]) for v in ws}

    def deal_check(self, i, j, deal):
        """Is the deal possible at all? Returns an error, or None."""
        kind = deal.get("kind", "none")
        if kind not in TALK_DEALS:
            return "unknown deal"
        if kind == "peace":
            e = self.treaty_block(i, j)
            if e:
                return e
            if self.treaty_key(i, j) in self.treaties:
                return "you are already at peace"
            if self.oathbreaker.get(i, -1) >= self.day:
                return f"nobody will treat with an oathbreaker until day {self.oathbreaker[i]}"
        if kind in ("gift", "tribute"):
            n = int(deal.get("stars") or 0)
            if not 1 <= n <= 200:
                return "choose how many stars"
            if kind == "gift" and self.kingdoms[i]["stars"] < n:
                return f"you only have {self.kingdoms[i]['stars']} stars"
        if kind == "attack":
            t = self.name_to_idx(deal.get("target"))
            if t is None or t in (i, j) or not self.kingdoms[t]["alive"] or self.is_barb(t):
                return "choose a kingdom for them to attack"
            if self.overlord[j] is not None:
                return "a vassal goes to war only when its overlord does"
        return None

    def bot_answer(self, j, i, text, deal):
        """A built-in leader's answer: (accept or None, what they say). Uses its own dice, not the game's."""
        rng = random.Random(hash((self.seed, self.day, i, j, len(self.chat_of(i, j)), str(text)[:40])) & 0xffffffff)
        oath, folk, _ = CIV_VOICE.get(self.kingdoms[j]["civ"], ("By the gods", "my people", ""))
        me, you = self.kingdoms[j], self.kingdoms[i]
        g, mood, leaders = self.grudge_of(j, i), self.mood(j, i), self.talk_leaders()
        pw_me, pw_you = self.talk_power(j), self.talk_power(i)
        pick = lambda *xs: rng.choice(xs)
        kind = deal.get("kind", "none")
        if kind == "gift":
            n = int(deal["stars"])
            return True, pick(f"{oath}, a generous gift. {folk.capitalize()} will remember it.",
                              f"{n} stars? {'A fine start. Old wounds heal slowly, but they heal.' if g >= 4 else 'You have a friend in me.'}",
                              f"Gold speaks louder than heralds. Thank you, {you['name']}.")
        if kind == "peace":
            if self.oathbreaker.get(i, -1) >= self.day:
                return False, "You broke your word once. You will not get the chance again."
            if g >= GRUDGE_HOLD:
                return False, pick(f"Peace? After what you did? {oath}, never.", "Your hands are still red with my people's blood. No.",
                                   "I remember every city you took. There will be no treaty.")
            if i in leaders:
                return False, pick("You are already too strong. I will not help you win.", "Peace with you would only feed your ambition. No.")
            ok = pw_you >= pw_me * 0.8 or len([x for x in range(len(self.kingdoms)) if x != j and self.hostile(j, x) and self.kingdoms[x]["alive"]]) >= 3 \
                or rng.random() < 0.3
            if g >= 4 and rng.random() < 0.5:
                ok = False
            if ok:
                return True, pick(f"{oath}, agreed. Let there be peace between us.", "Our soldiers are tired. Peace it is.",
                                  f"Very well. {folk.capitalize()} will lay down their arms - for now.")
            return False, pick("Why should I make peace with someone so weak?", "Not yet. Show me you are worth an alliance.",
                               "My generals advise against it. No.")
        if kind == "tribute":
            n = int(deal["stars"])
            if pw_me < pw_you * 0.6 and self.hostile(j, i):
                return True, pick(f"...Very well. Take {min(n, me['stars'])} stars, and leave my cities alone.",
                                  f"{oath}, you drive a hard bargain. Take the gold - and swear peace.")
            return False, pick("Tribute? From me? Come and take it, if you can.", f"{oath}, you have a high opinion of yourself.",
                               "I pay tribute to no one.")
        if kind == "attack":
            t = self.name_to_idx(deal["target"])
            tn = self.kingdoms[t]["name"]
            tr = self.treaties.get(self.treaty_key(j, t))
            if tr and self.day - tr["since"] < TREATY_MIN_DAYS:
                return False, f"I have sworn a treaty with {tn}. I do not break my word."
            if g >= GRUDGE_HOLD:
                return False, "And why would I fight your wars, after what you have done to me?"
            want = t in leaders or self.grudge_of(j, t) >= 6 or (self.treaty_key(i, j) in self.treaties and g < 2)
            if want and pw_me >= self.talk_power(t) * 0.5:
                return True, pick(f"{oath}, {tn} has grown too bold. My armies march.", f"Gladly. I have a score to settle with {tn}.",
                                  f"Together, then. {tn} will not see the next season.")
            if pw_me < self.talk_power(t) * 0.5:
                return False, f"{tn} is too strong for me alone. Weaken them first."
            return False, pick(f"I have no quarrel with {tn}.", f"Fight your own wars. {tn} has done nothing to me.")
        # just talk: answer by mood, and point at what they could ask for
        t = str(text).lower()
        if any(w in t for w in ("sorry", "apolog", "forgive")):
            return None, ("Words are cheap. Gold is not." if g >= 4 else "There is nothing to forgive - yet.")
        if any(w in t for w in ("peace", "truce", "treaty")):
            return None, "If you want peace, propose it properly." if mood != "friendly" else "We are at peace. Let us keep it that way."
        if any(w in t for w in ("help", "ally", "together", "join")):
            return None, "Name the enemy, and make your case." if g < GRUDGE_HOLD else "Help you? I would sooner help the barbarians."
        if any(w in t for w in ("surrender", "die", "crush", "destroy", "burn")):
            return None, pick(f"{oath}, I have heard threats from better rulers than you.", "Come, then. My walls are waiting.")
        return None, {"friendly": pick(f"Greetings, friend. {folk.capitalize()} send their regards.", "Well met. What do you need?"),
                      "neutral": pick("Speak plainly. What do you want?", f"{oath}, a visitor. Say what you came to say."),
                      "wary": pick("I am listening - but I have not forgotten.", "Careful. My patience is thin."),
                      "hostile": pick("You have some nerve, writing to me.", "Say your piece and go."),
                      "furious": pick("I will not speak with you.", "Every word from you is a lie.")}.get(mood, "...")

    def ruler_name(self, j):
        """What a ruler is called in letters: the kingdom's own name if the story gave it one, else the civ's leader."""
        k = self.kingdoms[j]
        return self.hero(j) if k["name"] == CIVS[k["civ"]]["leader"] else k["name"]

    def ai_talk_prompt(self, j, i, text, deal):
        """System and user text for an AI model playing leader j."""
        k, you = self.kingdoms[j], self.kingdoms[i]
        oath, folk, voice = CIV_VOICE.get(k["civ"], ("By the gods", "my people", "a proud ruler"))
        tr = self.treaties.get(self.treaty_key(i, j))
        facts = [f"Day {self.day}. You are {self.ruler_name(j)} of the {self.people(j)} (kingdom {k['name']}). You speak as this ruler: {voice}.",
                 f"You are talking to {self.ruler_name(i)} of the {self.people(i)} (kingdom {you['name']}).",
                 f"Relations: {'a treaty of peace since day ' + str(tr['since']) if tr else 'at war'}. You feel {self.mood(j, i)} towards them.",
                 f"Strength: you have {len(self.cities_of(j))} cities and {self.army_n(j)} troops; they have {len(self.cities_of(i))} cities and {self.army_n(i)} troops.",
                 f"Close to winning: {', '.join(self.kingdoms[x]['name'] for x in self.talk_leaders()) or 'nobody yet'}."]
        hist = "\n".join(f"{self.kingdoms[m['frm']]['name']}: {m['text']}" for m in self.chat_of(i, j)[-9:-1])
        kind = deal.get("kind", "none")
        ask = {"none": "No formal deal is on the table - just reply to what they said.",
               "peace": "They propose a TREATY OF PEACE.", "gift": f"They SEND YOU {deal.get('stars')} STARS as a gift (it is already yours).",
               "attack": f"They ask you to GO TO WAR against {deal.get('target')}.",
               "tribute": f"They DEMAND {deal.get('stars')} STARS of tribute from you, in exchange for peace."}[kind]
        system = ("You are a ruler in Iron Feud, a strategy game. Stay in character and answer in one or two short sentences, "
                  "like a letter from a king or queen. Decide what is good for YOUR kingdom. "
                  'Reply with JSON only: {"reply": "what you say", "accept": true or false or null} '
                  '(accept is null when there is no deal to answer).')
        user = "\n".join(facts) + f"\n\nThe conversation so far:\n{hist or '(nothing yet)'}\n\nTheir new message: {str(text)[:300] or '(no words)'}\n{ask}"
        return system, user

    def apply_talk_deal(self, i, j, deal, accept):
        """Carry out an accepted deal. Returns a short line for the log, or None."""
        kind, ki, kj = deal.get("kind"), self.kingdoms[i], self.kingdoms[j]
        if kind == "gift":
            n = int(deal["stars"])
            ki["stars"] -= n
            kj["stars"] += n
            self.grudge_add(j, i, -n / 2.5)
            self.log(f"🎁 {ki['name']} sent {kj['name']} a gift of {n} stars.", (i, j))
            return "gift sent"
        if not accept:
            if kind == "peace":
                self.log(f"🕊 {kj['name']} turned down {ki['name']}'s offer of peace.", (i, j))
            return None
        if kind == "peace":
            self.treaties[self.treaty_key(i, j)] = dict(since=self.day)
            self.offers.pop((i, j), None)
            self.offers.pop((j, i), None)
            self._set_peace(i, j, True)
            self.grudge_add(i, j, -4)
            self.grudge_add(j, i, -4)
            self.log(f"🕊 PEACE: {ki['name']} and {kj['name']} have signed a treaty (it holds at least {TREATY_MIN_DAYS} days).",
                     range(len(self.kingdoms)))
            return "treaty signed"
        if kind == "tribute":
            n = min(int(deal["stars"]), kj["stars"])
            kj["stars"] -= n
            ki["stars"] += n
            self.grudge_add(j, i, 4)
            if not self.treaty_block(i, j) and self.treaty_key(i, j) not in self.treaties:
                self.treaties[self.treaty_key(i, j)] = dict(since=self.day)
                self._set_peace(i, j, True)
            self.log(f"🕊 {kj['name']} paid {n} stars of tribute to {ki['name']} for peace.", range(len(self.kingdoms)))
            return f"{n} stars received"
        if kind == "attack":
            t = self.name_to_idx(deal["target"])
            if self.treaty_key(j, t) in self.treaties:
                self.act_declare_war(j, self.kingdoms[t]["name"])
            mine = self.units_of(j)
            cities = self.cities_of(t)
            if cities:
                c = min(cities, key=lambda c: min([cheb((c["x"], c["y"]), (u["x"], u["y"])) for u in mine] or [99]))
                bot = kj.setdefault("bot", {"target": None, "since": 0})
                bot["target"], bot["since"], bot["vow"] = [c["x"], c["y"]], self.day, self.day + 15
            self.grudge_add(t, j, 3)
            self.log(f"⚔ At {ki['name']}'s call, {kj['name']} marches against {self.kingdoms[t]['name']}!", range(len(self.kingdoms)))
            return "they march"
        return None

    # ---- memory: who wronged whom
    def grudge_of(self, i, j):
        """How much kingdom i resents kingdom j."""
        return getattr(self, "grudge", {}).get(f"{i},{j}", 0.0)

    def grudge_add(self, i, j, n):
        if i is None or j is None or i == j or self.is_barb(i) or self.is_barb(j):
            return
        g = self.__dict__.setdefault("grudge", {})
        g[f"{i},{j}"] = max(0.0, min(60.0, g.get(f"{i},{j}", 0.0) + n))

    def mood(self, i, j):
        """How kingdom i feels about kingdom j, in a word (for the treaties panel and the AI prompts)."""
        g = self.grudge_of(i, j)
        if self.oathbreaker.get(j, -1) >= self.day and g >= 4:
            return "furious"
        if g >= 20:
            return "furious"
        if g >= GRUDGE_HOLD:
            return "hostile"
        if g >= 4:
            return "wary"
        return "friendly" if self.treaties.get(self.treaty_key(i, j)) else "neutral"

    def dm(self, i, j, text):
        """A diplomatic message from kingdom i to kingdom j."""
        to = self.kingdoms[j]
        to["inbox"].append({"from": self.kingdoms[i]["name"], "text": text})
        self.chat_add(i, j, text)
        self.log(f"[message] {self.kingdoms[i]['name']} -> {to['name']}: {text}", (i, j))

    def act_pay_demand(self, j, name, pay):
        """Answer a bot's demand for tribute: pay it (and get a treaty) or refuse (and face its army)."""
        i = self.name_to_idx(name)
        dmd = getattr(self, "demands", {}).get((i, j)) if i is not None else None
        if not dmd:
            return "they have made no demand of you"
        k = self.kingdoms[j]
        if pay:
            if k["stars"] < dmd["stars"]:
                return f"you need {dmd['stars']} stars to pay them"
            k["stars"] -= dmd["stars"]
            self.kingdoms[i]["stars"] += dmd["stars"]
            del self.demands[(i, j)]
            if not self.treaty_block(i, j):
                self.treaties[self.treaty_key(i, j)] = dict(since=self.day)
                self._set_peace(i, j, True)
            self.grudge_add(i, j, -6)
            self.log(f"🕊 PEACE: {k['name']} paid {dmd['stars']} stars of tribute to {self.kingdoms[i]['name']}, "
                     f"who swore a treaty (it holds at least {TREATY_MIN_DAYS} days).", range(len(self.kingdoms)))
            return None
        self._demand_refused(i, j)
        return None

    def _demand_refused(self, i, j):
        dmd = self.demands.pop((i, j), None)
        if not dmd:
            return
        self.grudge_add(i, j, 8)
        bot = self.kingdoms[i].setdefault("bot", {"target": None, "since": 0})
        bot["target"], bot["since"], bot["vow"] = list(dmd["city"]), self.day, self.day + 15
        cn = (self.city_at(tuple(dmd["city"])) or {}).get("name", "your city")
        self.dm(i, j, f"So be it. We march on {cn}.")
        self.log(f"⚔ {self.kingdoms[j]['name']} refused to pay {self.kingdoms[i]['name']} - its armies march on {cn}!", (i, j))

    # ---- treaties (Standard mode): two independent kingdoms, and their vassals with them, agree to peace
    def treaty_key(self, a, b):
        return (min(a, b), max(a, b))

    def top(self, i):
        while self.overlord[i] is not None and self.kingdoms[self.overlord[i]]["alive"]:
            i = self.overlord[i]
        return i

    def teams_on(self):
        return any(self.team)

    def mates(self, i):
        """You and your team-mates (just you in a free-for-all)."""
        t = self.team[i] if i < len(self.team) else None
        return [j for j in range(len(self.kingdoms)) if j == i or (t and j < len(self.team) and self.team[j] == t)]

    def team_name(self, t):
        return f"Team {t}"

    def treaty_block(self, i, j):
        if self.mode == "rebellion":
            return "there are no treaties in Rebellion mode"
        if self.teams_on():
            return "this is a team game: no treaties, it's team against team"
        if getattr(self, "map_type", "") == "isles":
            return "The Isles is a death match: no treaties, no mercy"
        if j is None or j == i or not self.kingdoms[j]["alive"] or self.is_barb(j) or self.is_barb(i):
            return "no such kingdom"
        if self.overlord[i] is not None or self.overlord[j] is not None:
            return "vassals don't make treaties - their overlords do"
        if self.wonder_builder(i) or self.wonder_builder(j):
            return "nobody will make peace with a kingdom that is raising a wonder"
        return None

    def name_to_idx(self, name):
        n = str(name).strip().lower()
        return next((k["idx"] for k in self.kingdoms if k["name"].lower() == n), None)

    def wonder_builder(self, i):
        """True while kingdom i is raising a wonder or holds a finished one."""
        return i is not None and any(c["owner"] == i and (c.get("wonder") or (c.get("project") or {}).get("kind") == "wonder")
                                     for c in self.cities)

    def _wonder_outcry(self, i):
        """The world won't stand for it: every treaty with the wonder-builder is torn up, with no shame in it."""
        torn = []
        for key in [k2 for k2 in self.treaties if i in k2]:
            j = key[0] if key[1] == i else key[1]
            self.treaties.pop(key, None)
            self._set_peace(i, j, False)
            torn.append(self.kingdoms[j]["name"])
        for key in [k2 for k2 in self.offers if i in k2]:
            self.offers.pop(key, None)
        if torn:
            self.log(f"⚔ The world will not stand for it: {', '.join(torn)} tore up {'its treaty' if len(torn) == 1 else 'their treaties'} "
                     f"with {self.kingdoms[i]['name']}!", range(len(self.kingdoms)))

    def _set_peace(self, a, b, on):
        for x in self.bloc(a):
            for y in self.bloc(b):
                (self._make_peace if on else self._make_war)(x, y)

    def act_propose_peace(self, i, name):
        j = self.name_to_idx(name)
        e = self.treaty_block(i, j)
        if e:
            return e
        if self.treaty_key(i, j) in self.treaties:
            return f"you are already at peace with {self.kingdoms[j]['name']}"
        if self.oathbreaker.get(i, -1) >= self.day:
            return f"nobody will treat with an oathbreaker until day {self.oathbreaker[i]}"
        if (j, i) in self.offers:   # they already offered: that's a deal
            return self.act_answer_peace(i, name, True)
        self.offers[(i, j)] = self.day
        self.log(f"🕊 {self.kingdoms[i]['name']} offers peace to {self.kingdoms[j]['name']}.", (i, j))
        return None

    def act_answer_peace(self, j, name, accept):
        i = self.name_to_idx(name)
        if i is None or (i, j) not in self.offers:
            return "there is no offer of peace from them"
        del self.offers[(i, j)]
        if not accept:
            self.log(f"🕊 {self.kingdoms[j]['name']} turned down {self.kingdoms[i]['name']}'s offer of peace.", (i, j))
            return None
        e = self.treaty_block(i, j)
        if e:
            return e
        self.treaties[self.treaty_key(i, j)] = dict(since=self.day)
        self.offers.pop((j, i), None)
        self._set_peace(i, j, True)
        self.grudge_add(i, j, -4)
        self.grudge_add(j, i, -4)
        self.log(f"🕊 PEACE: {self.kingdoms[i]['name']} and {self.kingdoms[j]['name']} have signed a treaty "
                 f"(it holds at least {TREATY_MIN_DAYS} days).", range(len(self.kingdoms)))
        return None

    def act_declare_war(self, i, name):
        j = self.name_to_idx(name)
        key = self.treaty_key(i, j) if j is not None else None
        if key not in self.treaties:
            return "you have no treaty with them (you are already at war)"
        t = self.treaties.pop(key)
        early = self.day - t["since"] < TREATY_MIN_DAYS
        self._set_peace(i, j, False)
        self.grudge_add(j, i, 14 if early else 6)
        if early:   # everyone remembers an oathbreaker
            for x in range(len(self.kingdoms)):
                if x not in (i, j):
                    self.grudge_add(x, i, 4)
        if early:
            k = self.kingdoms[i]
            fine = min(OATH_FINE, k["stars"])
            k["stars"] -= fine
            self.oathbreaker[i] = self.day + OATH_DAYS
            self.log(f"⚔ OATHBREAKER! {k['name']} broke its treaty with {self.kingdoms[j]['name']} after only "
                     f"{self.day - t['since']} days, paid {fine} stars, and nobody will treat with it until day "
                     f"{self.oathbreaker[i]}.", range(len(self.kingdoms)))
        else:
            self.log(f"⚔ WAR: {self.kingdoms[i]['name']} ended its treaty and declared war on {self.kingdoms[j]['name']}!",
                     range(len(self.kingdoms)))
        return None

    def _treaties_day(self):
        for key in [k2 for k2, d in self.offers.items() if self.day - d > OFFER_DAYS]:
            del self.offers[key]
        g = self.__dict__.setdefault("grudge", {})
        for key in list(g):
            g[key] *= GRUDGE_DECAY
            if g[key] < 0.3:
                del g[key]
        for (a, b), dmd in list(getattr(self, "demands", {}).items()):
            if not (self.kingdoms[a]["alive"] and self.kingdoms[b]["alive"]):
                self.demands.pop((a, b), None)
            elif self.day > dmd["until"]:
                self._demand_refused(a, b)
        for (a, b) in list(self.treaties):
            if not (self.kingdoms[a]["alive"] and self.kingdoms[b]["alive"]) or self.overlord[a] is not None \
                    or self.overlord[b] is not None:
                self.treaties.pop((a, b), None)   # a kingdom fell or became a vassal: the treaty lapses

    def treaty_text(self, i):
        if self.mode == "rebellion" or self.overlord[i] is not None:
            return ""
        out = []
        for j in range(len(self.kingdoms)):
            if j == i or not self.kingdoms[j]["alive"] or self.is_barb(j) or self.overlord[j] is not None:
                continue
            t = self.treaties.get(self.treaty_key(i, j))
            nm = self.kingdoms[j]["name"]
            md = self.mood(j, i)
            if md in ("wary", "hostile", "furious"):
                nm += f" (feels {md} towards you - it remembers what you did)"
            if t:
                left = TREATY_MIN_DAYS - (self.day - t["since"])
                out.append(f"{nm}: PEACE since day {t['since']}" + (f" (breaking it in the next {left} days makes you an oathbreaker)" if left > 0 else " (you may end it with {\"war\": name})"))
            else:
                out.append(f"{nm}: war" + (" - THEY OFFER PEACE: answer with {\"accept_peace\": name} or {\"decline_peace\": name}" if (j, i) in self.offers else
                                          " (you offered peace)" if (i, j) in self.offers else ""))
        ob = self.oathbreaker.get(i, -1)
        return "; ".join(out) + (f". You are an OATHBREAKER until day {ob}." if ob >= self.day else "")

    def hostile(self, a, b):
        """True if kingdoms a and b are at war (everyone is, except in the Rebellion mode)."""
        if a is None or b is None or a == b:
            return False
        return (min(a, b), max(a, b)) not in self.peace

    def _make_peace(self, a, b):
        if a != b:
            self.peace.add((min(a, b), max(a, b)))

    def _make_war(self, a, b):
        self.peace.discard((min(a, b), max(a, b)))

    def _setup_rebellion(self):
        """One kingdom starts as a great empire; every other kingdom is its vassal and pays tribute."""
        n = len(self.kingdoms)
        L = int(self.cfg.get("liege", -1))
        if not 0 <= L < n:
            ais = [k["idx"] for k in self.kingdoms if k["cfg"].get("provider") != "human"]
            L = ais[0] if ais else 0
        self.mode, self.liege = "rebellion", L
        for i in range(n):
            if i != L:
                self.overlord[i] = L
                self.tribute[i] = int(self.cfg.get("tribute_percent", 25))
                self.loyalty[i] = self.rng.randint(35, 75)
                self.no_rebel_until[i] = 3
        for a in range(n):
            for b in range(a + 1, n):
                self._make_peace(a, b)
        # the empire: the liege also rules the villages closest to its capital, with a stronger army and treasury
        cap = self.capital_of(L)
        free = sorted([c for c in self.cities if c["owner"] is None], key=lambda c: cheb((c["x"], c["y"]), (cap["x"], cap["y"])))
        share = min(LIEGE_SHARE, 2.5 / n)   # about 2.5 kingdoms' worth of villages, at most LIEGE_SHARE of them
        for c in free[:max(2, int(len(free) * share + 0.5))]:
            c["owner"] = L
            if self.rng.random() < LIEGE_WALLS:
                c["wall"] = WALL_HP
        cap["wall"] = WALL_HP
        self.kingdoms[L]["stars"] += LIEGE_STARS
        spots = [(cap["x"] + dx, cap["y"] + dy) for dy in range(-2, 3) for dx in range(-2, 3)]
        spots = [p for p in spots if self.passable(p, False) and not self.unit_at(p) and not self.city_at(p) and not self.tower_at(p)]
        self.rng.shuffle(spots)
        for typ in LIEGE_ARMY[:len(spots)]:
            self._spawn(L, typ, spots.pop())
        self.log(f"{self.kingdoms[L]['name']} of {self.people(L) if self.people(L).lower().startswith('the ') else 'the ' + self.people(L)} rules an empire. Every other "
                 f"kingdom is a vassal paying {self.cfg.get('tribute_percent', 25)}% of its income in tribute. "
                 f"Break free!", range(n))

    def can_rebel(self, i):
        if self.overlord[i] is None:
            return "you are not anyone's vassal"
        if not self.kingdoms[i]["alive"]:
            return "your kingdom has fallen"
        if self.day < self.no_rebel_until[i]:
            return f"you swore an oath: no new rebellion before day {self.no_rebel_until[i]}"
        return None

    def act_declare(self, i):
        """A vassal declares independence. Other vassals join, stay out, or fight for the liege - by loyalty."""
        e = self.can_rebel(i)
        if e:
            return e
        if self.mode != "rebellion":
            return self._declare_std(i)
        L = self.overlord[i]
        everyone = range(len(self.kingdoms))
        self.overlord[i], self.tribute[i] = None, 0
        self.rebels.add(i)
        self.loyalists.discard(i)
        self._make_war(i, L)
        for j in self.loyalists:
            self._make_war(i, j)
        nm = self.kingdoms[i]["name"]
        self.log(f"!!! {nm} has DECLARED INDEPENDENCE from {self.kingdoms[L]['name']}! War! !!!", everyone)
        for j, kj in enumerate(self.kingdoms):
            if j in (i, L) or not kj["alive"] or self.overlord[j] != L or j in self.loyalists:
                continue
            if kj["cfg"].get("provider") == "human":
                self.log(f"{kj['name']} stays out of it for now (you can declare independence too).", everyone)
                continue
            if self.loyalty[j] < JOIN_BELOW and self.day >= self.no_rebel_until[j]:
                self.overlord[j], self.tribute[j] = None, 0
                self.rebels.add(j)
                self._make_war(j, L)
                for q in self.loyalists:
                    self._make_war(j, q)
                self.log(f"{kj['name']} joins the rebellion!", everyone)
            elif self.loyalty[j] >= LOYAL_FROM:
                self.loyalists.add(j)
                for r in self.rebels:
                    self._make_war(j, r)
                self.log(f"{kj['name']} stays loyal and takes up arms for {self.kingdoms[L]['name']}.", everyone)
            else:
                self.log(f"{kj['name']} stays neutral.", everyone)
        return None

    def _rebel_crushed(self, i, by):
        """A rebel lost its home capital: it submits again, with heavier tribute and an oath not to rebel for a while."""
        L = self.liege
        if L is None or not self.kingdoms[L]["alive"] or i == L or i not in self.rebels:
            return
        self.rebels.discard(i)
        self.overlord[i] = L
        self.tribute[i] = min(75, int(self.cfg.get("tribute_percent", 25)) + 15)
        self.no_rebel_until[i] = self.day + 20
        self.loyalty[i] = 30
        self.rebel_streak[i] = 0
        self._make_peace(i, L)
        for j in self.loyalists:
            self._make_peace(i, j)
        self.log(f"*** The rebellion of {self.kingdoms[i]['name']} is CRUSHED. They submit to "
                 f"{self.kingdoms[L]['name']} again, paying {self.tribute[i]}% tribute, sworn not to rebel before day "
                 f"{self.no_rebel_until[i]}. ***", range(len(self.kingdoms)))
        if not self.rebels:
            for j in list(self.loyalists):
                for r in range(len(self.kingdoms)):
                    self._make_peace(j, r)

    def diplomacy_day(self):
        """Tribute, loyalty drift and bots deciding to rebel."""
        if self.mode != "rebellion":
            return self._fealty_day()
        if self.liege is None:
            return
        L = self.liege
        if not self.kingdoms[L]["alive"]:
            for i in range(len(self.kingdoms)):
                self.overlord[i] = None
            return
        lc = max(1, len(self.cities_of(L)))
        for i, k in enumerate(self.kingdoms):
            if self.overlord[i] is None or not k["alive"]:
                continue
            pay = self.income(i) * self.tribute[i] // 100
            pay = min(pay, k["stars"])
            if pay > 0:
                k["stars"] -= pay
                self.kingdoms[L]["stars"] += pay
            # loyalty falls as a vassal grows strong, rises while it stays small
            ratio = len(self.cities_of(i)) / lc
            self.loyalty[i] = max(0, min(100, self.loyalty[i] + (-2 if ratio >= 0.5 else -1 if ratio >= 0.3 else 1)
                                         + self.rng.choice((-1, 0, 0, 1))))

    def rebellion_status(self, i):
        """Plain-language diplomatic situation for kingdom i (used in AI prompts and the UI)."""
        if self.mode != "rebellion":
            return None
        names = [k["name"] for k in self.kingdoms]
        L = self.liege
        if i == L:
            reb = [names[r] for r in self.rebels if self.kingdoms[r]["alive"]]
            return ("You are the LIEGE LORD of the empire. Your vassals pay you tribute each day and are at peace with you. "
                    + (f"REBELS at war with you: {', '.join(reb)}. Crush them by taking their home capitals - a crushed "
                       f"rebel submits again." if reb else "No one is in rebellion right now.")
                    + f" You win if the empire survives to day {self.cfg['max_days']}. You lose if a rebel takes your capital.")
        if self.overlord[i] is not None:
            e = self.can_rebel(i)
            return (f"You are a VASSAL of {names[self.overlord[i]]}: you pay {self.tribute[i]}% of your income as tribute "
                    f"every day and cannot attack them or other kingdoms at peace with you. "
                    + ("" if self.kingdoms[i]["cfg"].get("provider") == "human" else f"Your loyalty: {self.loyalty[i]}/100. ")
                    + f"To break free, order {{\"declare\": \"independence\"}}"
                    + (f" (not possible yet: {e})" if e else "")
                    + ". Rebels win by taking the liege's capital or by holding more cities than the liege for "
                      f"{self.cfg.get('rebel_hold_days', 10)} days in a row. Build up first - neutral villages are fair game.")
        if i in self.rebels:
            return (f"You are a REBEL at war with {names[L]}"
                    + (f" and its loyal vassals {', '.join(names[j] for j in self.loyalists)}" if self.loyalists else "")
                    + f". Win by capturing {names[L]}'s capital, or by holding more cities than {names[L]} for "
                      f"{self.cfg.get('rebel_hold_days', 10)} days in a row (streak now {self.rebel_streak[i]}). "
                      "If your own capital falls, your rebellion is crushed and you become a vassal again.")
        return None

    # ---------------- map generation ----------------
    def _make_map(self):
        """Procedural map: a random island shape with hills, mountain ranges, forests, lakes and rivers.
        Capitals are placed fresh each game, far apart and with a fair share of land each."""
        N, rng = self.N, self.rng

        def value_noise(cell):
            cell = max(2.0, cell)
            gw = int(N / cell) + 3
            g = [[rng.random() for _ in range(gw)] for _ in range(gw)]
            ox, oy = rng.random(), rng.random()
            out = [[0.0] * N for _ in range(N)]
            for y in range(N):
                for x in range(N):
                    fx, fy = x / cell + ox, y / cell + oy
                    ix, iy = int(fx), int(fy)
                    tx, ty = fx - ix, fy - iy
                    tx, ty = tx * tx * (3 - 2 * tx), ty * ty * (3 - 2 * ty)
                    a = g[iy][ix] * (1 - tx) + g[iy][ix + 1] * tx
                    b = g[iy + 1][ix] * (1 - tx) + g[iy + 1][ix + 1] * tx
                    out[y][x] = a * (1 - ty) + b * ty
            return out

        n1, n2, n3 = value_noise(N / 3), value_noise(N / 6), value_noise(N / 12)
        height = [[0.55 * n1[y][x] + 0.3 * n2[y][x] + 0.15 * n3[y][x] for x in range(N)] for y in range(N)]

        # island shape: one or two land masses with a random stretch and angle
        style = rng.choice(["island", "island", "twin", "wide", "lakes"])
        mt = getattr(self, "map_type", "continent")
        if mt == "two_shores":
            style = "wide"
        elif mt == "delta":
            style = "lakes"
        elif mt in ("highlands", "king_hill", "frozen"):
            style = rng.choice(["island", "wide"])
        self.map_style = style
        c = (N - 1) / 2
        ang = rng.random() * math.pi
        stretch = 0.75 + rng.random() * 0.5
        def ell(x, y, cx, cy, rad):
            dx, dy = x - cx, y - cy
            u = (dx * math.cos(ang) + dy * math.sin(ang)) / stretch
            v = (-dx * math.sin(ang) + dy * math.cos(ang)) * stretch
            return math.hypot(u, v) / rad
        offs = 0.22 * N
        def falloff(x, y):
            if style == "twin":
                return min(ell(x, y, c + offs * math.cos(ang), c + offs * math.sin(ang), N * 0.36),
                           ell(x, y, c - offs * math.cos(ang), c - offs * math.sin(ang), N * 0.36))
            if style == "wide":
                return ell(x, y, c, c, N * 0.62)
            return ell(x, y, c, c, N * 0.5)
        score = {}
        for y in range(1, N - 1):
            for x in range(1, N - 1):
                score[(x, y)] = height[y][x] - 0.55 * falloff(x, y) ** 2
        land_frac = 0.5 + rng.random() * 0.12 if style != "wide" else 0.6 + rng.random() * 0.08
        if N <= 20:
            land_frac += 0.1   # small maps need room for every village
        cut = sorted(score.values(), reverse=True)[int(len(score) * land_frac)]
        t = [[WATER] * N for _ in range(N)]
        for (x, y), v in score.items():
            if v > cut:
                t[y][x] = PLAINS
        # inland lakes
        if style == "lakes":
            ln = value_noise(N / 5)
            vals = sorted(ln[y][x] for y in range(N) for x in range(N) if t[y][x] == PLAINS)
            lcut = vals[int(len(vals) * 0.93)] if vals else 2
            for y in range(N):
                for x in range(N):
                    if t[y][x] == PLAINS and ln[y][x] > lcut:
                        t[y][x] = WATER
        # mountain ranges (ridges) and forests (patches)
        ridge = value_noise(N / 5)
        fnoise = value_noise(N / 6)
        land = [(x, y) for y in range(N) for x in range(N) if t[y][x] == PLAINS]
        rv = sorted(1 - abs(2 * ridge[y][x] - 1) + 0.25 * height[y][x] for x, y in land)
        mcut = rv[int(len(rv) * (0.8 if mt == "highlands" else 0.92))] if rv else 9
        fv = sorted(fnoise[y][x] for x, y in land)
        fcut = fv[int(len(fv) * (0.6 if mt in ("highlands", "frozen") else 0.72))] if fv else 9
        for x, y in land:
            if 1 - abs(2 * ridge[y][x] - 1) + 0.25 * height[y][x] > mcut:
                t[y][x] = MOUNTAIN
            elif fnoise[y][x] > fcut:
                t[y][x] = FOREST
        # rivers: from the hills down to the sea or a lake
        tries = 0
        rivers = 0
        want = (3 + N // 5) if mt == "delta" else 1 + N // 14
        starts = [(x, y) for y in range(2, N - 2) for x in range(2, N - 2) if t[y][x] in (PLAINS, FOREST)
                  and any(t[y + dy][x + dx] == MOUNTAIN for dx, dy in NEIGH8)]
        rng.shuffle(starts)
        if mt == "delta" and not starts:
            starts = [(x, y) for y in range(2, N - 2) for x in range(2, N - 2) if t[y][x] in (PLAINS, FOREST)]
            rng.shuffle(starts)
        for st in starts:
            if rivers >= want or tries > (120 if mt == "delta" else 40):
                break
            tries += 1
            path, p, seen = [], st, {st}
            ok = False
            for _ in range(N * 2):
                path.append(p)
                nbrs = [(p[0] + dx, p[1] + dy) for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1))]
                nbrs = [q for q in nbrs if 0 <= q[0] < N and 0 <= q[1] < N and q not in seen]
                if any(t[q[1]][q[0]] == WATER for q in nbrs):
                    ok = True
                    break
                nbrs = [q for q in nbrs if t[q[1]][q[0]] in (PLAINS, FOREST, RIVER)]
                if not nbrs:
                    break
                p = min(nbrs, key=lambda q: height[q[1]][q[0]] + rng.random() * 0.04)
                seen.add(p)
            if ok and len(path) >= 3:
                for x, y in path:
                    t[y][x] = RIVER
                rivers += 1
        self.terrain = t
        if mt == "two_shores":
            self._carve_strait(t, ang)

        # keep the biggest connected land; join big leftover islands with a land bridge, drown tiny ones
        def comps():
            seen, out = set(), []
            for y in range(N):
                for x in range(N):
                    if (x, y) not in seen and self.passable((x, y), False):
                        comp = self._land_reach((x, y), False)
                        seen |= comp
                        out.append(comp)
            return sorted(out, key=len, reverse=True)
        cs = comps()
        main = cs[0] if cs else set()
        for comp in cs[1:]:
            if len(comp) >= 8:
                a = min(comp, key=lambda q: min(cheb(q, m) for m in list(main)[::7] or [q]))
                b = min(main, key=lambda m: cheb(a, m))
                self._carve(a, b)
            else:
                for x, y in comp:
                    t[y][x] = WATER
        main = self._land_reach(next(iter(main)), False) if main else set()

        # fair, random capital spots: good land around them, far apart, and an even share of the island
        n = len(self.kingdoms)
        def good(p):
            x, y = p
            if t[y][x] not in (PLAINS, FOREST) or not (2 <= x < N - 2 and 2 <= y < N - 2):
                return False
            return sum(1 for dx, dy in NEIGH8 if t[y + dy][x + dx] in (PLAINS, FOREST, RIVER)) >= 6
        cands = [p for p in main if good(p)] or [p for p in main if t[p[1]][p[0]] in (PLAINS, FOREST)]
        land_tiles = list(main)
        best, best_score = None, -1e9
        for _ in range(60):
            pick = [rng.choice(cands)]
            while len(pick) < n:
                scored = sorted(cands, key=lambda q: -min(cheb(q, s) for s in pick))
                top = scored[:max(1, len(scored) // 12)]
                pick.append(rng.choice(top))
            mind = min(cheb(a, b) for i, a in enumerate(pick) for b in pick[i + 1:]) if n > 1 else N
            share = [0] * n
            for q in land_tiles:
                share[min(range(n), key=lambda j: cheb(q, pick[j]))] += 1
            mean = sum(share) / n
            spread = (sum((s2 - mean) ** 2 for s2 in share) / n) ** 0.5 / max(1, mean)
            sc = mind - 12 * spread
            if sc > best_score:
                best, best_score = pick, sc
        rng.shuffle(best)   # which kingdom gets which spot is random too
        if getattr(self, "strait", None):   # Two Shores: half the kingdoms (or one team) on each shore
            nx, ny, cx0, cy0 = self.strait
            side = lambda p: (p[0] - cx0) * nx + (p[1] - cy0) * ny > 0
            a_side = [p for p in cands if side(p)]
            b_side = [p for p in cands if not side(p)]
            if a_side and b_side:
                order = sorted(range(n), key=lambda j: (self.team[j] or 0, rng.random())) if any(self.team) else list(range(n))
                na = (n + 1) // 2
                best = []
                for grp, pool in ((order[:na], a_side), (order[na:], b_side)):
                    pick = []
                    for _ in grp:
                        rest = [q for q in pool if all(cheb(q, s2) >= 4 for s2 in pick + best)] or pool
                        pick.append(max(rest, key=lambda q: min([cheb(q, s2) for s2 in pick + best] or [N]) + rng.random()))
                    best += pick
                spot = {j: best[slot] for slot, j in enumerate(order)}
                best = [spot[j] for j in range(n)]
        elif any(self.team):   # team games: team-mates start side by side, the teams on opposite sides
            cc = (N - 1) / 2
            a0 = rng.random() * 2 * math.pi
            best.sort(key=lambda p: (math.atan2(p[1] - cc, p[0] - cc) - a0) % (2 * math.pi))
            order = sorted(range(n), key=lambda j: (self.team[j] or 0, rng.random()))
            spot = {}
            for slot, j in enumerate(order):
                spot[j] = best[slot]
            best = [spot[j] for j in range(n)]
        for i, k in enumerate(self.kingdoms):
            cx, cy = best[i]
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    if t[cy + dy][cx + dx] in (WATER, MOUNTAIN, RIVER):
                        t[cy + dy][cx + dx] = PLAINS
            t[cy][cx] = PLAINS
            self.cities.append(dict(x=cx, y=cy, owner=i, capital_of=i, name=k["cfg"].get("capital") or CIVS[k["civ"]]["capital"],
                                    wall=WALL_HP if k["civ"] == "japanese" else 0))
            self.cpos[(cx, cy)] = self.cities[-1]
        reach = self._land_reach(best[0], False)
        for p in best[1:]:
            if p not in reach:
                self._carve(p, best[0])
                reach = self._land_reach(best[0], False)

        # villages: spread out, and shared fairly between the capitals
        names = list(VILLAGE_NAMES)
        rng.shuffle(names)
        want_v = int(self.cfg["villages"])
        if want_v > len(names):
            extra = [a + b for a in VILLAGE_FIRST for b in VILLAGE_LAST]
            rng.shuffle(extra)
            names += [x for x in extra if x not in names]
        vc = [p for p in reach if t[p[1]][p[0]] in (PLAINS, FOREST) and 1 <= p[0] < N - 1 and 1 <= p[1] < N - 1]
        caps = [(c2["x"], c2["y"]) for c2 in self.cities]
        best_v, best_bal = [], 1e9
        for _ in range(25):
            rng.shuffle(vc)
            placed = []
            for p in vc:
                if len(placed) >= want_v:
                    break
                if all(cheb(p, q) >= 3 for q in caps + placed):
                    placed.append(p)
            near = [0] * n
            for p in placed:
                near[min(range(n), key=lambda j: cheb(p, caps[j]))] += 1
            bal = (max(near) - min(near)) * 10 - len(placed)
            if bal < best_bal:
                best_v, best_bal = placed, bal
        if mt == "king_hill":   # the Holy City stands in the middle, walled; nearby villages make way
            cc = ((N - 1) / 2, (N - 1) / 2)
            hp = min([p for p in reach if t[p[1]][p[0]] in (PLAINS, FOREST) and all(cheb(p, q) >= 4 for q in caps)],
                     key=lambda p: math.hypot(p[0] - cc[0], p[1] - cc[1]), default=None)
            if hp:
                best_v = [p for p in best_v if cheb(p, hp) >= 3][:max(0, want_v - 1)]
                t[hp[1]][hp[0]] = PLAINS
                self.cities.append(dict(x=hp[0], y=hp[1], owner=None, capital_of=None, name="The Holy City", wall=0, holy=True))
                self.cpos[hp] = self.cities[-1]
        for j, p in enumerate(best_v):
            t[p[1]][p[0]] = PLAINS
            self.cities.append(dict(x=p[0], y=p[1], owner=None, capital_of=None, name=names[j % len(names)], wall=0))
            self.cpos[p] = self.cities[-1]
        # anything cut off from the main island becomes sea (mountains stay)
        for y in range(N):
            for x in range(N):
                if t[y][x] in (PLAINS, FOREST, RIVER) and (x, y) not in reach:
                    t[y][x] = WATER

        self._finish_map()

    def _make_lesson(self):
        L = LESSONS[self.lesson]
        self.N = L.get("size", 12)
        self.terrain = _lesson_island(L.get("extra"), self.N)
        self.tut = dict(lesson=self.lesson, units={}, cities={}, marks={k: list(v) for k, v in (L.get("marks") or {}).items()})
        for name, owner, cap, (x, y), wall in L["cities"]:
            self.terrain[y][x] = PLAINS
            k = self.kingdoms[owner] if owner is not None else None
            nm = (k["cfg"].get("capital") or CIVS[k["civ"]]["capital"]) if cap and k else \
                {"vA": "Ashford", "vB": "Brookmere", "v1": "Oakhollow", "v2": "Stonebridge", "vC": "Frostholm"}.get(name, name)
            c = dict(x=x, y=y, owner=owner, capital_of=owner if cap else None, name=nm, wall=wall)
            self.cities.append(c)
            self.cpos[(x, y)] = c
            self.tut["cities"][name] = [x, y]
        self.area_of = {}
        for c2 in self.cities:
            c2["area"] = []
            for dy in range(-CITY_RADIUS, CITY_RADIUS + 1):
                for dx in range(-CITY_RADIUS, CITY_RADIUS + 1):
                    p = (c2["x"] + dx, c2["y"] + dy)
                    if self.inb(p) and self.terrain[p[1]][p[0]] != WATER and p not in self.area_of:
                        c2["area"].append(p)
                        self.area_of[p] = c2
        for p, kind in (L.get("resources") or {}).items():
            self.resources[p] = dict(kind=kind, done=False)
        for p in L.get("harbours") or []:
            self.terrain[p[1]][p[0]] = PLAINS

    def _lesson_finish(self):
        L = LESSONS[self.lesson]
        self.sites, self.ruins = {}, set()
        self.relics = {}
        self.altar = None
        self.fortunes = {}
        for name, spec in L["units"].items():
            owner, typ, pos = spec[0], spec[1], spec[2]
            u = self._spawn(owner, typ, tuple(pos))
            if len(spec) > 3 and spec[3] is not None:
                u["hp"] = spec[3]
            if len(spec) > 4:
                u.update(spec[4])
                if spec[4].get("hero"):
                    u["name"] = self.hero_name(owner)
            u["moved"] = u["acted"] = False
            self.tut["units"][name] = u["id"]
        self.kingdoms[0]["stars"] = L.get("stars", 10)
        self.kingdoms[1]["stars"] = L.get("foe_stars", self.kingdoms[1]["stars"])
        for n2, o in enumerate(L.get("others") or [], start=2):   # Book II: more kingdoms on the island
            if n2 < len(self.kingdoms):
                self.kingdoms[n2]["stars"] = o.get("stars", 6)
        for a, b in L.get("treaties") or []:   # allies at the start
            self.treaties[self.treaty_key(a, b)] = dict(since=-99)
            self._set_peace(a, b, True)
        for (a, b), n3 in (L.get("grudges") or {}).items():
            self.grudge_add(a, b, n3)
        if L.get("day0"):
            self.day = int(L["day0"])
        if L.get("scenario"):
            self.tut["scenario"] = dict(L["scenario"], title=L["title"])
        for r, n in (L.get("res") or {}).items():
            self.kingdoms[0]["res"][r] = n
        for b, lv in (L.get("tech") or {}).items():
            self.kingdoms[0]["tech"][b] = lv
        for p in L.get("harbours") or []:
            self.harbours[tuple(p)] = {}
        for key, p in (L.get("relics") or {}).items():
            self.relics[key] = dict(x=p[0], y=p[1], carrier=None, home=True)
        if L.get("relics"):
            self.relics_awake, self.relic_day = True, 0

    def _freeze(self):
        """Frozen North: every river and every lake (water not joined to the open sea at the map's edge) freezes over."""
        N, t = self.N, self.terrain
        sea, st = set(), [(x, y) for y in range(N) for x in range(N) if (x in (0, N - 1) or y in (0, N - 1)) and t[y][x] == WATER]
        sea.update(st)
        while st:
            x, y = st.pop()
            for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                w = (x + dx, y + dy)
                if 0 <= w[0] < N and 0 <= w[1] < N and w not in sea and t[w[1]][w[0]] == WATER:
                    sea.add(w)
                    st.append(w)
        for y in range(N):
            for x in range(N):
                if t[y][x] == RIVER or (t[y][x] == WATER and (x, y) not in sea):
                    t[y][x] = ICE
        # a few frozen lakes out in the wilds (ice is walkable, so they never cut the land in two)
        rr = random.Random(self.seed * 31 + 5)
        cities = [(c["x"], c["y"]) for c in self.cities]
        for _ in range(max(2, N // 7)):
            cands = [(x, y) for y in range(2, N - 2) for x in range(2, N - 2) if t[y][x] in (PLAINS, FOREST)
                     and all(cheb((x, y), q) >= 3 for q in cities) and t[y][x] != ICE]
            if not cands:
                break
            cx, cy = rr.choice(cands)
            rad = 1.2 + rr.random() * 1.3
            for y in range(cy - 3, cy + 4):
                for x in range(cx - 3, cx + 4):
                    if 0 < x < N - 1 and 0 < y < N - 1 and t[y][x] in (PLAINS, FOREST) and all(cheb((x, y), q) >= 2 for q in cities) \
                            and math.hypot((x - cx) * 1.0, (y - cy) * 1.25) + rr.random() * .6 <= rad:
                        t[y][x] = ICE

    def _make_custom(self):
        """A map drawn in the map editor. Capital spots are shared out at random; any missing ones are found automatically."""
        m = self.cfg["custom_map"]
        rng = self.rng
        N = self.N = int(m["size"])
        t = self.terrain = [list(r) for r in m["terrain"]]
        n = len(self.kingdoms)
        spots = [tuple(p) for p in m.get("capitals") or []]
        rng.shuffle(spots)
        spots = spots[:n]
        taken = spots + [tuple(p) for p in m.get("villages") or []]
        land = [(x, y) for y in range(1, N - 1) for x in range(1, N - 1) if t[y][x] in (PLAINS, FOREST)]
        while len(spots) < n and land:
            far = max(land, key=lambda q: (min([cheb(q, s2) for s2 in taken] or [N]), rng.random()))
            spots.append(far)
            taken.append(far)
        for i, k in enumerate(self.kingdoms):
            cx, cy = spots[i % len(spots)]
            t[cy][cx] = PLAINS
            if self.cpos.get((cx, cy)):
                continue
            self.cities.append(dict(x=cx, y=cy, owner=i, capital_of=i, name=k["cfg"].get("capital") or CIVS[k["civ"]]["capital"],
                                    wall=WALL_HP if k["civ"] == "japanese" else 0))
            self.cpos[(cx, cy)] = self.cities[-1]
        names = list(VILLAGE_NAMES) + [a + b for a in VILLAGE_FIRST for b in VILLAGE_LAST if a + b not in VILLAGE_NAMES]
        rng.shuffle(names)
        for j, p in enumerate(tuple(q) for q in m.get("villages") or []):
            if p in self.cpos:
                continue
            t[p[1]][p[0]] = PLAINS
            self.cities.append(dict(x=p[0], y=p[1], owner=None, capital_of=None, name=names[j % len(names)], wall=0))
            self.cpos[p] = self.cities[-1]
        self._finish_map()
        if m.get("resources"):
            self.resources = {}
            for x, y, kind in m["resources"]:
                if (x, y) in self.cpos or (kind == "fish") != (t[y][x] == WATER):
                    continue
                self.resources[(x, y)] = dict(kind=kind, done=False)
        caps = [(c["x"], c["y"]) for c in self.cities if c["capital_of"] is not None]
        reach = self._land_reach(caps[0], False) if caps else set()
        self.custom_sea = any(c not in reach for c in caps[1:])   # kingdoms on different islands: everyone starts with Sailing

    def _finish_map(self):
        N, rng, t = self.N, self.rng, self.terrain
        if getattr(self, "map_type", "") == "frozen":
            self._freeze()
        # City areas: the land tiles within CITY_RADIUS. Cities are >= 3 apart, so areas never overlap.
        self.area_of = {}
        for c2 in self.cities:
            c2["area"] = []
            for dy in range(-CITY_RADIUS, CITY_RADIUS + 1):
                for dx in range(-CITY_RADIUS, CITY_RADIUS + 1):
                    p = (c2["x"] + dx, c2["y"] + dy)
                    if self.inb(p) and self.terrain[p[1]][p[0]] != WATER and p not in self.area_of:
                        c2["area"].append(p)
                        self.area_of[p] = c2

        # city carving can leave little 1-2 tile river stubs that look like puddles: dry them out
        t, seen = self.terrain, set()
        for y in range(N):
            for x in range(N):
                if t[y][x] != RIVER or (x, y) in seen:
                    continue
                seg, st = [], [(x, y)]
                seen.add((x, y))
                while st:
                    q = st.pop()
                    seg.append(q)
                    for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                        w = (q[0] + dx, q[1] + dy)
                        if 0 <= w[0] < N and 0 <= w[1] < N and w not in seen and t[w[1]][w[0]] == RIVER:
                            seen.add(w)
                            st.append(w)
                if len(seg) < 3:
                    for qx, qy in seg:
                        t[qy][qx] = PLAINS

        self._place_resources_and_ruins()

        for i, k in enumerate(self.kingdoms):
            cap = self.capital_of(i)
            spots = [(cap["x"] + dx, cap["y"] + dy) for dx, dy in NEIGH8]
            spots = [s2 for s2 in spots if self.passable(s2, False) and not self.city_at(s2)]
            rng.shuffle(spots)
            for typ in ("warrior", "archer", "builder")[:len(spots)]:
                self._spawn(i, typ, spots.pop())

    def _carve_strait(self, t, ang):
        """Two Shores: a sea strait across the middle with a couple of shallow fords (rivers) to cross on foot."""
        N = self.N
        c = (N - 1) / 2
        nx, ny = math.cos(ang), math.sin(ang)   # the strait runs across this direction
        self.strait = (nx, ny, c, c)
        width = 1.3 if N <= 20 else 1.9
        ford_at = sorted(self.rng.sample(range(3, max(4, N - 3)), 2 if N < 32 else 3))
        for y in range(N):
            for x in range(N):
                d = (x - c) * nx + (y - c) * ny
                if abs(d) <= width:
                    along = -(x - c) * ny + (y - c) * nx + c
                    if any(abs(along - f) <= 0.8 for f in ford_at) and t[y][x] != WATER:
                        t[y][x] = RIVER
                    elif t[y][x] != WATER:
                        t[y][x] = WATER

    def _plan_bridges(self):
        """Pangaea Rising: list the sea tiles that will rise as land bridges between neighbouring islands."""
        caps = [(c["x"], c["y"]) for c in self.cities if c["capital_of"] is not None]
        mid = (self.N // 2, self.N // 2)
        land = lambda p: self.terrain[p[1]][p[0]] != WATER
        def line(a, b):
            out, n = [], max(abs(a[0] - b[0]), abs(a[1] - b[1]))
            for s in range(n + 1):
                p = (round(a[0] + (b[0] - a[0]) * s / max(1, n)), round(a[1] + (b[1] - a[1]) * s / max(1, n)))
                if not land(p) and p not in out:
                    out.append(p)
            return out
        order = sorted(range(len(caps)), key=lambda j: math.atan2(caps[j][1] - mid[1], caps[j][0] - mid[0]))
        first = [line(caps[order[j]], caps[order[(j + 1) % len(order)]]) for j in range(len(order))]
        second = [line(caps[j], mid) for j in range(len(caps))]
        self.bridges = [dict(day=BRIDGE_DAYS[0], tiles=[list(p) for b in first for p in b], done=False),
                        dict(day=BRIDGE_DAYS[1], tiles=[list(p) for b in second for p in b], done=False)]

    def _bridges_day(self):
        for br in getattr(self, "bridges", []) or []:
            if not br["done"] and self.day >= br["day"]:
                br["done"] = True
                for x, y in br["tiles"]:
                    if self.terrain[y][x] == WATER:
                        self.terrain[y][x] = PLAINS
                        self.resources.pop((x, y), None)
                self.log("🌋 THE EARTH SHAKES! Land bridges rise from the sea between the islands - armies can now march "
                         "where only ships could go.", range(len(self.kingdoms)))

    def season(self):
        """Spring, summer, autumn or winter - None on Frozen North (it has its own winters), in lessons, or when turned off."""
        les = getattr(self, "lesson", None)
        if not self.cfg.get("seasons", True) or (les and not (LESSONS.get(les) or {}).get("seasons")) or getattr(self, "map_type", "") == "frozen":
            return None
        return SEASONS[(self.day // SEASON_LENGTH) % 4]

    def winter(self):
        return getattr(self, "map_type", "") == "frozen" and self.day >= WINTER_EVERY and self.day % WINTER_EVERY < WINTER_LENGTH

    def _make_isles(self):
        """The Isles: every kingdom on an island of its own, villages on islands of their own (one or two each),
        a bigger island in the middle on larger maps - and the sea between, so you need harbours and warships."""
        N, rng = self.N, self.rng
        t = [[WATER] * N for _ in range(N)]
        self.map_style = "isles"
        n = len(self.kingdoms)
        c = (N - 1) / 2
        order = sorted(range(n), key=lambda i: ((self.team[i] or 0), rng.random()))   # team-mates side by side
        a0 = rng.random() * 2 * math.pi
        R = N * (0.34 if n <= 4 else 0.37)
        chord = 2 * R * math.sin(math.pi / max(2, n))
        rc = max(2.4, min(N * 0.13, (chord - 3.2) / 2))
        isle_id = {}

        def blob(cx, cy, rad, ident, wobble=0.7):
            for y in range(max(1, int(cy - rad - 2)), min(N - 1, int(cy + rad + 3))):
                for x in range(max(1, int(cx - rad - 2)), min(N - 1, int(cx + rad + 3))):
                    d = math.hypot(x - cx, y - cy) + (rng.random() - 0.5) * wobble
                    if d <= rad and all(isle_id.get((x + dx, y + dy), ident) == ident for dx in range(-2, 3) for dy in range(-2, 3)):
                        t[y][x] = PLAINS
                        isle_id[(x, y)] = ident
        caps = [None] * n
        for slot, i in enumerate(order):
            ang = a0 + 2 * math.pi * (slot + (rng.random() - 0.5) * 0.35) / n
            rr2 = R * (0.85 + rng.random() * 0.25)
            cx, cy = int(round(c + rr2 * math.cos(ang))), int(round(c + rr2 * math.sin(ang)))
            cx, cy = max(2, min(N - 3, cx)), max(2, min(N - 3, cy))
            blob(cx, cy, rc, ("cap", i))
            t[cy][cx] = PLAINS
            isle_id[(cx, cy)] = ("cap", i)
            # the capital sits near its island's shore, so it has room for a harbour
            mine = [p for p, v in isle_id.items() if v == ("cap", i)]
            def wet(q):
                return any(t[q[1] + dy][q[0] + dx] == WATER for dx, dy in NEIGH8)
            def sc(p):
                area = [(p[0] + dx, p[1] + dy) for dx in (-1, 0, 1) for dy in (-1, 0, 1)]
                land_n = sum(1 for q in area if t[q[1]][q[0]] != WATER)
                shore = sum(1 for q in area if t[q[1]][q[0]] != WATER and q != p and wet(q))
                return (min(shore, 4), land_n >= 5, -cheb(p, (cx, cy)))
            caps[i] = max(sorted(mine), key=sc)
        # village islands, shared fairly between the kingdoms, and a central island on larger maps
        want_v = int(self.cfg["villages"])
        vil = []
        if N >= 24 and want_v >= 4:
            blob(c, c, max(1.8, N * 0.07), ("mid", 0))
            mid = [p for p in isle_id if isle_id[p] == ("mid", 0)]
            if mid:
                p0 = min(mid, key=lambda p: cheb(p, (round(c), round(c))))
                vil.append(p0)
        tries = 0
        while len(vil) < want_v and tries < 1500:
            tries += 1
            p = (rng.randrange(2, N - 2), rng.randrange(2, N - 2))
            if t[p[1]][p[0]] != WATER or any(isle_id.get((p[0] + dx, p[1] + dy)) for dx in range(-2, 3) for dy in range(-2, 3)):
                continue
            if any(cheb(p, q) < 3 for q in caps) or any(cheb(p, q) < 4 for q in vil):
                continue
            near = [0] * n
            for q in vil + [p]:
                near[min(range(n), key=lambda j: cheb(q, caps[j]))] += 1
            if max(near) - min(near) > 1 and tries < 900:
                continue
            ident = ("vil", len(vil))
            blob(p[0], p[1], 1.2 + rng.random() * 0.9, ident, 0.5)
            t[p[1]][p[0]] = PLAINS
            isle_id[p] = ident
            vil.append(p)
        # forests and the odd mountain on the bigger islands
        fn = [[rng.random() for _ in range(N)] for _ in range(N)]
        for (x, y), ident in isle_id.items():
            if (x, y) in vil or any(cheb((x, y), q) <= 1 for q in caps):
                continue
            size = sum(1 for v in isle_id.values() if v == ident) if fn[y][x] > 0.6 else 0
            if fn[y][x] > 0.93 and size >= 14:
                t[y][x] = MOUNTAIN
            elif fn[y][x] > 0.68:
                t[y][x] = FOREST
        self.terrain = t
        for i, k in enumerate(self.kingdoms):
            cx, cy = caps[i]
            self.cities.append(dict(x=cx, y=cy, owner=i, capital_of=i, name=k["cfg"].get("capital") or CIVS[k["civ"]]["capital"],
                                    wall=WALL_HP if k["civ"] == "japanese" else 0))
            self.cpos[(cx, cy)] = self.cities[-1]
        names = list(VILLAGE_NAMES)
        rng.shuffle(names)
        if len(vil) > len(names):
            names += [a2 + b2 for a2 in VILLAGE_FIRST for b2 in VILLAGE_LAST]
        for j, p in enumerate(vil):
            t[p[1]][p[0]] = PLAINS
            self.cities.append(dict(x=p[0], y=p[1], owner=None, capital_of=None, name=names[j], wall=0))
            self.cpos[p] = self.cities[-1]
        self._finish_map()

    def _place_resources_and_ruins(self):
        """Uses its own random stream, so adding resources didn't change the shape of any map."""
        rr = random.Random(self.seed * 7919 + 17)
        N, t = self.N, self.terrain
        def near_mountain(p):
            return any(self.inb((p[0] + dx, p[1] + dy)) and t[p[1] + dy][p[0] + dx] == MOUNTAIN for dx, dy in NEIGH8)
        def near_land(p):
            return any(self.inb((p[0] + dx, p[1] + dy)) and t[p[1] + dy][p[0] + dx] != WATER for dx, dy in NEIGH8)
        for y in range(N):
            for x in range(N):
                p = (x, y)
                if self.city_at(p):
                    continue
                ch = t[y][x]
                r = rr.random()
                if ch == WATER and near_land(p) and r < 0.16:
                    self.resources[p] = dict(kind="fish", done=False)
                elif ch == RIVER and r < 0.22:
                    self.resources[p] = dict(kind="fish", done=False)
                elif ch == ICE and r < 0.12:   # ice fishing
                    self.resources[p] = dict(kind="fish", done=False)
                elif ch in (PLAINS, FOREST) and near_mountain(p) and r < 0.18:
                    self.resources[p] = dict(kind="ore", done=False)
                elif ch in (PLAINS, FOREST) and r < 0.14:
                    self.resources[p] = dict(kind="fruit", done=False)
        # fair starts: every capital gets exactly one fruit and one ore next to it
        for k in self.kingdoms:
            cap = self.capital_of(k["idx"])
            for q in self.reach_of(cap):
                self.resources.pop(q, None)
            land = [q for q in self.reach_of(cap) if q != (cap["x"], cap["y"]) and t[q[1]][q[0]] in (PLAINS, FOREST)]
            rr.shuffle(land)
            for kind, q in zip(("fruit", "ore"), land):
                self.resources[q] = dict(kind=kind, done=False)
        # ruins: away from cities, on open land
        land = [(x, y) for y in range(N) for x in range(N) if t[y][x] in (PLAINS, FOREST)
                and (x, y) not in self.resources and all(cheb((x, y), (c["x"], c["y"])) >= 2 for c in self.cities)]
        rr.shuffle(land)
        want = max(2, sum(row.count(PLAINS) + row.count(FOREST) for row in t) // 45)
        for p in land:
            if len(self.ruins) >= want:
                break
            if all(cheb(p, q) >= 4 for q in self.ruins):
                self.ruins.add(p)

    def _place_islets(self):
        """A few small treasure islands out at sea, each with ruins on it - only a boat can reach them."""
        rr = random.Random(self.seed * 7121 + 9)
        N, t = self.N, self.terrain
        want = max(1, N // 12)
        cells = [(x, y) for y in range(2, N - 2) for x in range(2, N - 2)]
        rr.shuffle(cells)
        made = []
        for p in cells:
            if len(made) >= want:
                break
            if all(self.inb((p[0] + dx, p[1] + dy)) and t[p[1] + dy][p[0] + dx] == WATER for dx in range(-2, 3) for dy in range(-2, 3)) \
                    and all(cheb(p, q) >= 5 for q in made):
                tiles = [p] + [q for q in [(p[0] + 1, p[1]), (p[0], p[1] + 1), (p[0] - 1, p[1])] if rr.random() < 0.5]
                for q in tiles:
                    t[q[1]][q[0]] = FOREST if (q != p and rr.random() < 0.4) else PLAINS
                    self.resources.pop(q, None)
                self.ruins.add(p)
                made.append(p)

    def reach_of(self, c):
        """The 3x3 block round a city, water included (fish can be harvested from the shore)."""
        return [(c["x"] + dx, c["y"] + dy) for dy in (-1, 0, 1) for dx in (-1, 0, 1) if self.inb((c["x"] + dx, c["y"] + dy))]

    def city_reaching(self, p):
        for dx, dy in [(0, 0)] + NEIGH8:
            c = self.city_at((p[0] + dx, p[1] + dy))
            if c:
                return c
        return None

    def trainable_for(self, i):
        if self.is_barb(i):
            return []
        sp = unique_of(self.kingdoms[i]["civ"])
        return TRAINABLE + ([sp] if sp else [])

    def civ_capital(self, i, civ):
        """The kingdom's own capital, if it is of this civilization and still holds it (for capital bonuses)."""
        if self.kingdoms[i]["civ"] != civ:
            return None
        c = self.capital_of(i)
        return c if c and c["owner"] == i else None

    def train_cost(self, i, typ, c):
        cost = UNIT_TYPES[typ]["cost"]
        if c is not None and c["capital_of"] == i and c["owner"] == i:
            civ = self.kingdoms[i]["civ"]
            if (civ, typ) in (("norse", "warrior"), ("persians", "defender"), ("persians", "archer")):
                cost -= 1
            elif civ == "mongols" and typ in ("knight", "horseman"):
                cost = 3
        return cost

    def food(self, i):
        f = 0
        for c in self.cities_of(i):
            for q in self.reach_of(c):
                res = self.resources.get(q)
                if res and res["done"]:
                    f += RESOURCES[res["kind"]]["food"]
                if q in self.farms:
                    f += self.farm_food(i)
        for c in self.cities_of(i):
            for p in self.huts_in(c):
                f += self.hut_food(p)
        if self.civ_capital(i, "egyptians"):
            f += 2
        if self.event_active("drought"):
            f = max(0, f - 2)
        sn = self.season()
        if sn == "summer":
            f += (f + 3) // 4
        elif sn == "winter":
            f -= (f + 1) // 3
        return f

    def _carve(self, a, b):
        x, y = a
        while (x, y) != b:
            x += (b[0] > x) - (b[0] < x)
            y += (b[1] > y) - (b[1] < y)
            if self.terrain[y][x] in (WATER, MOUNTAIN):
                self.terrain[y][x] = PLAINS

    def main_land(self):
        """Where things can be placed: the main island, or every island on The Isles."""
        caps = [(c["x"], c["y"]) for c in self.cities if c["capital_of"] is not None]
        if getattr(self, "map_type", "continent") == "isles":
            return {(x, y) for y in range(self.N) for x in range(self.N) if self.passable((x, y), False)}
        return self._land_reach(caps[0], False) if caps else set()

    def _land_reach(self, start, flying):
        seen = {start}
        q = deque([start])
        while q:
            p = q.popleft()
            for dx, dy in NEIGH8:
                n = (p[0] + dx, p[1] + dy)
                if n not in seen and self.passable(n, flying):
                    seen.add(n)
                    q.append(n)
        return seen

    # ---------------- helpers ----------------
    def inb(self, p):
        return 0 <= p[0] < self.N and 0 <= p[1] < self.N

    def passable(self, p, flying):
        if not self.inb(p):
            return False
        return flying or self.terrain[p[1]][p[0]] in (PLAINS, FOREST, RIVER, ICE)

    # Position indexes keep lookups fast on big maps
    def unit_at(self, p):
        try:
            return self.upos.get((int(p[0]), int(p[1])))
        except (TypeError, ValueError, IndexError):
            return None

    def city_at(self, p):
        try:
            return self.cpos.get((int(p[0]), int(p[1])))
        except (TypeError, ValueError, IndexError):
            return None

    def tower_at(self, p):
        try:
            return self.tpos.get((int(p[0]), int(p[1])))
        except (TypeError, ValueError, IndexError):
            return None

    def rebuild_indexes(self):
        self.upos = {(u["x"], u["y"]): u for u in self.units.values()}
        self.tpos = {(t["x"], t["y"]): t for t in self.towers.values()}
        self.cpos = {(c["x"], c["y"]): c for c in self.cities}

    def towers_in(self, c):
        return [t for t in self.towers.values() if t["city"] == (c["x"], c["y"])]

    def blocked_for(self, u, p):
        """Tiles a unit may never enter: towers, barbarian camps, and enemy cities whose walls still stand."""
        if self.tower_at(p) or self.camp_at(p):
            return True
        a = self.area_of.get(p)
        if a and a.get("project") and a["project"]["kind"] == "tower" and tuple(a["project"]["at"]) == tuple(p):
            return True   # a tower is going up here
        c = self.city_at(p)
        if not c or c["owner"] is None or c["owner"] == u["owner"]:
            return False
        return c["wall"] > 0 or not self.hostile(c["owner"], u["owner"])   # cities of kingdoms at peace are closed

    def capital_of(self, i):
        for c in self.cities:
            if c["capital_of"] == i:
                return c
        return None

    def cities_of(self, i):
        return [c for c in self.cities if c["owner"] == i]

    def units_of(self, i):
        """The Ironlings a kingdom gives orders to (merchant ships sail on their own and aren't listed)."""
        return [u for u in self.units.values() if u["owner"] == i and u["type"] != "merchant"]

    def army_n(self, i):
        """Every Ironling of a kingdom, counting the troops aboard its warships."""
        return sum(1 + len(u.get("cargo") or ()) for u in self.units.values() if u["owner"] == i and u["type"] != "merchant")

    # ---------------- warships carry troops ----------------
    def hold_of(self, ship):
        return SHIP_HOLD.get(ship["type"], 0)

    def can_carry(self, u):
        s = UNIT_TYPES[u["type"]]
        return not s.get("naval") and not s.get("monster") and u["type"] != "dragon" and not u.get("cargo") \
            and not (self.egg and self.egg.get("carrier") == u["id"])

    def embark_spots(self, u, reach=None):
        """Your warships with room that this Ironling can climb aboard: next to it, or next to anywhere it can walk to."""
        if u["moved"] or u["acted"] or not self.can_carry(u):
            return []
        here = (u["x"], u["y"])
        reach = reach if reach is not None else (self.reachable(u) | {here})
        out = []
        for s in self.units.values():
            if s["owner"] != u["owner"] or len(s.get("cargo") or ()) >= self.hold_of(s):
                continue
            sp = (s["x"], s["y"])
            if cheb(sp, here) <= 1 or any(cheb(sp, p) <= 1 for p in reach if p != sp):
                out.append(sp)
        return out

    def carried(self, uid):
        """(troop, ship) for a troop aboard a warship, else (None, None)."""
        for s in self.units.values():
            for c in s.get("cargo") or ():
                if c["id"] == uid:
                    return c, s
        return None, None

    def landing_spots(self, c, ship):
        """Where a troop can step off a warship: any free land tile next to it."""
        if c["moved"] or c["acted"]:
            return []
        sp = (ship["x"], ship["y"])
        return [n for n in ((sp[0] + dx, sp[1] + dy) for dx, dy in NEIGH8)
                if self.inb(n) and self.terrain[n[1]][n[0]] != WATER and self.passable(n, False)
                and not self.unit_at(n) and not self.blocked_for(c, n)]

    def _embark(self, u, ship):
        self.upos.pop((u["x"], u["y"]), None)
        self.units.pop(u["id"], None)
        u["x"], u["y"] = ship["x"], ship["y"]
        u["moved"] = u["acted"] = True
        ship.setdefault("cargo", []).append(u)
        if u.get("relic") and u["relic"] in self.relics:
            self.relics[u["relic"]].update(x=ship["x"], y=ship["y"])
        return None

    def boarding_targets(self, ship):
        """Enemy ships next to a warship that has troops aboard who haven't acted."""
        if ship["type"] != "warship" or ship["acted"] or not [c for c in ship.get("cargo") or () if not c["acted"]]:
            return []
        here = (ship["x"], ship["y"])
        return [t for t in self.units.values() if UNIT_TYPES[t["type"]].get("naval") and not UNIT_TYPES[t["type"]].get("monster")
                and self.hostile(t["owner"], ship["owner"]) and cheb(here, (t["x"], t["y"])) == 1]

    def board_odds(self, ship, t):
        crew = [c for c in ship.get("cargo") or () if not c["acted"]]
        a = sum(self.atk_of(c) * c["hp"] / UNIT_TYPES[c["type"]]["hp"] for c in crew) * 1.1
        d = self.df_of(t) * t["hp"] / UNIT_TYPES[t["type"]]["hp"] + sum(
            self.df_of(c) * c["hp"] / UNIT_TYPES[c["type"]]["hp"] for c in t.get("cargo") or ())
        return a / (a + d) if a + d > 0 else 0

    def act_board(self, ship, target):
        """Troops aboard a warship storm an enemy ship alongside: win and the ship is yours, lose and one boarder falls."""
        t = self.unit_at(tuple(target))
        if not t or t not in self.boarding_targets(ship):
            return "no enemy ship alongside to board (you need troops aboard who haven't acted)"
        odds = self.board_odds(ship, t)
        an, dn = self.kingdoms[ship["owner"]]["name"], self.kingdoms[t["owner"]]["name"]
        crew = [c for c in ship["cargo"] if not c["acted"]]
        for c in crew:
            c["acted"] = c["moved"] = True
        ship["acted"] = True
        if self.rng.random() < odds:
            for c in t.pop("cargo", None) or []:
                c["x"], c["y"] = t["x"], t["y"]
                self._kill(c)
            old = t["owner"]
            t["owner"], t["moved"], t["acted"] = ship["owner"], True, True
            t["hp"] = max(t["hp"], UNIT_TYPES[t["type"]]["hp"] // 3)
            t.pop("burn", None)
            for c in crew:
                self._victory_for(c, "won a boarding fight")
            self.log(f"⚔ {an}'s marines BOARDED and captured {dn}'s {UNIT_TYPES[t['type']].get('name', t['type']).lower()}!", range(len(self.kingdoms)))
            if t["type"] == "merchant" and not self.is_barb(ship["owner"]):
                self.kingdoms[ship["owner"]]["stars"] += MERCHANT_PLUNDER
            self._kill_credit(ship["owner"], old)
        else:
            dead = self.rng.choice(crew)
            ship["cargo"] = [c for c in ship["cargo"] if c["id"] != dead["id"]]
            self._kill(dead)
            self.log(f"⚔ {an}'s marines tried to board {dn}'s {UNIT_TYPES[t['type']].get('name', t['type']).lower()} and were thrown back "
                     f"- one fell into the sea.", (ship["owner"], t["owner"]))
        return None

    def _fire_day(self):
        for u in list(self.units.values()):
            if u.get("burn"):
                u["hp"] -= FIRE_DAMAGE
                u["burn"] -= 1
                u["burnt_today"] = True
                if u["hp"] <= 0:
                    self.log(f"🔥 {self.kingdoms[u['owner']]['name']}'s {UNIT_TYPES[u['type']].get('name', u['type']).lower()} burned to the waterline and sank!",
                             range(len(self.kingdoms)))
                    self._kill(u)
                elif not u["burn"]:
                    u.pop("burn")

    # ---------------- merchant ships: trade on their own, earn stars, and can be raided ----------------
    def _sea_path(self, a, b, maxn=4000):
        prev, q = {a: None}, deque([a])
        while q and len(prev) < maxn:
            p = q.popleft()
            if p == b:
                break
            for dx, dy in NEIGH8:
                n = (p[0] + dx, p[1] + dy)
                if n in prev or not self.inb(n) or self.terrain[n[1]][n[0]] != WATER:
                    continue
                prev[n] = p
                q.append(n)
        if b not in prev:
            return None
        out, p = [], b
        while p is not None:
            out.append(p)
            p = prev[p]
        return out[::-1]

    def _harbour_water(self, hp):
        return [(hp[0] + dx, hp[1] + dy) for dx, dy in NEIGH8 if self.inb((hp[0] + dx, hp[1] + dy))
                and self.terrain[hp[1] + dy][hp[0] + dx] == WATER]

    def _merchant_day(self):
        if self.day < MERCHANT_FIRST or getattr(self, "lesson", None) or self.season() == "winter":
            return
        for k in self.kingdoms:
            i = k["idx"]
            if not k["alive"] or self.is_barb(i):
                continue
            mine = [h for h in sorted(self.harbours) if (self.area_of.get(h) or {}).get("owner") == i]
            ships = [u for u in self.units.values() if u["owner"] == i and u["type"] == "merchant"]
            if mine and len(ships) < (2 if len(mine) >= 3 else 1) and self.day >= k.get("merchant_next", 0):
                spots = [w for h in mine for w in self._harbour_water(h) if not self.unit_at(w)]
                if spots:
                    m = self._spawn(i, "merchant", self.rng.choice(spots))
                    m["home"] = list(min(mine, key=lambda h: cheb(h, (m["x"], m["y"]))))
                    m["moved"] = m["acted"] = True
                    k["merchant_next"] = self.day + MERCHANT_EVERY
            for m in ships:
                self._merchant_sail(m)

    def _merchant_port(self, m):
        """Where a merchant ship trades: a harbour of a kingdom at peace with it (or its own), else the edge of the world."""
        home = tuple(m.get("home") or (m["x"], m["y"]))
        ports = [h for h in sorted(self.harbours) if h != home and not self.hostile((self.area_of.get(h) or {}).get("owner"), m["owner"])
                 and (self.area_of.get(h) or {}).get("owner") is not None]
        if ports:
            return max(ports, key=lambda h: cheb(h, home)), True
        edge = [(x, y) for y in range(self.N) for x in range(self.N) if (x in (0, self.N - 1) or y in (0, self.N - 1))
                and self.terrain[y][x] == WATER]
        return (max(edge, key=lambda p: (cheb(p, home), p)) if edge else home), False

    def _merchant_sail(self, m):
        if m.get("dest") is None:
            port, harbour = self._merchant_port(m)
            m["dest"], m["out"] = list(port), True
        dest = tuple(m["dest"])
        goals = self._harbour_water(dest) if dest in self.harbours else [dest]
        here = (m["x"], m["y"])
        if here in goals or cheb(here, dest) <= 1:
            self._merchant_arrive(m)
            return
        best = None
        for g in goals:
            if self.unit_at(g) and self.unit_at(g) is not m:
                continue
            p = self._sea_path(here, g)
            if p and (best is None or len(p) < len(best)):
                best = p
        if not best:
            m["dest"] = None
            return
        step = here
        for q in best[1:UNIT_TYPES["merchant"]["move"] + 1]:
            if self.unit_at(q):
                break
            step = q
        if step != here:
            self.upos.pop(here, None)
            m["x"], m["y"] = step
            self.upos[step] = m
        if step in goals or cheb(step, dest) <= 1:
            self._merchant_arrive(m)

    def _merchant_arrive(self, m):
        k = self.kingdoms[m["owner"]]
        home = tuple(m.get("home") or (m["x"], m["y"]))
        if m.get("out", True):
            gain = min(12, 4 + cheb(home, tuple(m["dest"])) // 3)
            k["stars"] += gain
            where = (self.area_of.get(tuple(m["dest"])) or {}).get("name") or "distant lands"
            self.log(f"🪙 A {k['name']} merchant ship traded at {where} and earned {gain} stars.", (m["owner"],))
            m["dest"], m["out"] = list(home), False
        else:
            m["dest"] = None

    def act_land(self, c, ship, dest):
        dest = tuple(dest)
        if c["moved"] or c["acted"]:
            return "it boarded this turn: troops can land from tomorrow"
        if dest not in self.landing_spots(c, ship):
            return f"{list(dest)} is not free land next to the ship"
        ship["cargo"] = [o for o in ship["cargo"] if o["id"] != c["id"]]
        c["x"], c["y"] = dest
        c["moved"] = True
        self.units[c["id"]] = c
        self.upos[dest] = c
        if c.get("relic") and c["relic"] in self.relics:
            self.relics[c["relic"]].update(x=dest[0], y=dest[1])
        if dest in self.ruins and not self.is_barb(c["owner"]):
            self._explore_ruin(c, dest)
        if self.quest and c["id"] in self.units:
            self._quest_step(c, dest)
        return None

    def unit_cap(self, i):
        """4 + 2 per city + food, but never more than the hard limit of 12 + the map size."""
        return min(4 + 2 * len(self.cities_of(i)) + self.food(i), self.army_cap())

    def army_cap(self):
        return ARMY_CAP_BASE + self.N

    def income(self, i):
        inc = 0
        for c in self.cities_of(i):
            inc += CAPITAL_INCOME if c["capital_of"] is not None else VILLAGE_INCOME
            if c.get("holy"):
                inc += HOLY_INCOME
            if c["capital_of"] == i and self.kingdoms[i]["civ"] == "romans" and self.day % 3 == 0:
                inc += 1
            if self.event_active("gold_rush"):
                inc += 1
            for q in self.reach_of(c):
                res = self.resources.get(q)
                if res and res["done"]:
                    inc += RESOURCES[res["kind"]]["stars"]
        cr = self.relics.get("crown") if getattr(self, "relics", None) else None
        if cr and cr["carrier"] is not None and (self.units.get(cr["carrier"]) or {}).get("owner") == i:
            inc += min(6, len(self.cities_of(i)))   # the Iron Crown
        return inc

    def _spawn(self, owner, typ, p):
        s = UNIT_TYPES[typ]
        u = dict(id=self.next_unit_id, owner=owner, type=typ, x=p[0], y=p[1], hp=s["hp"],
                 moved=False, acted=False, start=(p[0], p[1]))
        self.units[u["id"]] = u
        self._name_unit(u)
        self.upos[(u["x"], u["y"])] = u
        self.next_unit_id += 1
        return u

    def log(self, text, who=()):
        self.events.append(dict(day=self.day, text=text, who=list(who)))
        if MOMENT_RE.search(text) and not getattr(self, "lesson", None):   # the big moments, for the end-of-game summary
            m = getattr(self, "moments", None)
            if m is None:
                m = self.moments = []
            m.append(dict(day=self.day, text=re.sub(r"\s*(?:at |in )?\[\d+, ?\d+\]", "", text).strip(" *=!")))
            del m[:-80]

    def visible(self, i):
        vis = set()
        who = self.mates(i) if getattr(self, "team", None) and i < len(self.team) else [i]
        srcs = [((u["x"], u["y"]), 3 if u["type"] == "dragon" else 4 if u["type"] == "scout_ship" else VISION)
                for j in who for u in self.units_of(j)]
        srcs += [((c["x"], c["y"]), VISION) for j in who for c in self.cities_of(j)]
        for (x, y), r in srcs:
            for dy in range(-r, r + 1):
                for dx in range(-r, r + 1):
                    p = (x + dx, y + dy)
                    if self.inb(p):
                        vis.add(p)
        return vis

    def _update_knowledge(self, k):
        vis = self.visible(k["idx"])
        k["explored"] |= vis
        for c in self.cities:
            if (c["x"], c["y"]) in vis:
                k["known_cities"][(c["x"], c["y"])] = dict(owner=c["owner"], capital_of=c["capital_of"],
                                                         name=c["name"], seen=self.day, wall=c["wall"],
                                                         towers=len(self.towers_in(c)))
        return vis

    def reachable(self, u):
        """Tiles the unit can end on this turn. Rivers end a move. Forests are slow: each forest tile costs 2 moves,
        and a unit that starts in the trees has 1 move less - but any unit can always take one step.
        Warships stay on the water; troops in boats sail 3 and may step ashore; troops at your harbour can board."""
        s = UNIT_TYPES[u["type"]]
        start = (u["x"], u["y"])
        sandals = 1 if u.get("relic") == "sandals" else 0
        if s.get("naval"):
            return {start} | {p for p in self._sea_reach(u, start, self.move_of(u), False) if not self.unit_at(p)}
        if self.afloat(u):
            return {start} | {p for p in self._sea_reach(u, start, BOAT_MOVE + sandals, True) if not self.unit_at(p)}
        land = self._land_reachable(u)
        if self.can_board(u["owner"], start) and not s.get("builder"):
            land |= {p for p in self._sea_reach(u, start, BOAT_MOVE + sandals, False) if not self.unit_at(p)}
        return land

    def _land_reachable(self, u):
        used, _ = self._land_search(u)
        return {p for p in used if p == (u["x"], u["y"]) or not self.unit_at(p)}

    def land_path(self, u, dest):
        """The cheapest way this unit walks to dest (start excluded), for ice damage."""
        _, par = self._land_search(u)
        path, p = [], tuple(dest)
        while p in par and par[p] is not None:
            path.append(p)
            p = par[p]
        return path[::-1]

    def _land_search(self, u):
        s = UNIT_TYPES[u["type"]]
        flying = u["type"] == "dragon"
        start = (u["x"], u["y"])
        base = self.move_of(u)
        slow = not flying and not s.get("forest_walk") and base > 1
        mv = base - 1 if slow and self.terrain[start[1]][start[0]] == FOREST else base
        used, par = {start: 0}, {start: None}
        q = [(0, start)]
        while q:
            cost, p = heapq.heappop(q)
            if cost > used.get(p, 99) or used[p] >= mv:
                continue
            for dx, dy in NEIGH8:
                n = (p[0] + dx, p[1] + dy)
                if not self.passable(n, flying) or self.blocked_for(u, n):
                    continue
                t = self.terrain[n[1]][n[0]]
                if s.get("no_forest") and t == FOREST:   # chariots need open ground
                    continue
                o = self.unit_at(n)
                if o and o["owner"] != u["owner"]:
                    continue
                c = used[p] + (ICE_STEP if t == ICE and not flying else 2 if slow and t == FOREST else 1)
                if c > mv:
                    if used[p] > 0:
                        continue
                    c = mv          # the first step is always allowed (it uses up the whole move)
                if not flying and t == RIVER:
                    c = mv          # rivers stop movement
                if n in used and used[n] <= c:
                    continue
                used[n] = c
                par[n] = p
                heapq.heappush(q, (c, n))
        return used, par

    def defence_bonus(self, u):
        """x1.5 garrisoned in your own village or city (x1.7 behind standing walls), x1.3 in the trees,
        x1.1 anywhere else in your own city areas."""
        p = (u["x"], u["y"])
        c = self.city_at(p)
        if c and c["owner"] == u["owner"]:
            b = WALLED_GUARD if c["wall"] > 0 else CITY_GUARD
            if c["capital_of"] == u["owner"] and self.kingdoms[u["owner"]]["civ"] == "britons":
                b += HILLFORT_EXTRA   # Hillfort
            return b
        if self.afloat(u):
            return BOAT_DEFENCE
        b = FOREST_COVER if self.terrain[p[1]][p[0]] == FOREST else 1.0
        a = self.area_of.get(p)
        if a and a["owner"] == u["owner"]:
            b = max(b, HOME_GROUND)
        return b

    # ---------------- actions ----------------
    def act_move(self, u, dest):
        if u["moved"] or u["acted"]:
            return "unit already moved/acted"
        dest = tuple(dest)
        if dest == (u["x"], u["y"]):
            return None
        ship = self.unit_at(dest)
        if ship and ship is not u and ship["owner"] == u["owner"] and self.hold_of(ship):
            if dest not in self.embark_spots(u):
                return "that warship is full, or too far to climb aboard" if self.can_carry(u) else "it can't board a ship"
            return self._embark(u, ship)
        if dest not in self.reachable(u):
            return f"{dest} is not reachable"
        if getattr(self, "map_type", "") == "frozen" and u["type"] != "dragon" and not UNIT_TYPES[u["type"]].get("naval") \
                and not self.afloat(u) and any(self.terrain[p[1]][p[0]] == ICE for p in self.land_path(u, dest)):
            u["hp"] = max(1, u["hp"] - ICE_DAMAGE)   # a slip, a crack, numb feet: crossing the ice hurts a little
        self.upos.pop((u["x"], u["y"]), None)
        u["x"], u["y"] = dest
        self.upos[dest] = u
        u["moved"] = True
        for c in u.get("cargo") or ():
            c["x"], c["y"] = dest
            if c.get("relic") and c["relic"] in self.relics:
                self.relics[c["relic"]].update(x=dest[0], y=dest[1])
        if self.egg and not self.egg["hatched"] and self.egg["carrier"] is None and (self.egg["x"], self.egg["y"]) == dest:
            self.egg.update(carrier=u["id"], nest_owner=None, nest_days=0)
            self.log(f"{self.kingdoms[u['owner']]['name']} picked up the dragon egg at {list(dest)}!", range(len(self.kingdoms)))
        if dest in self.ruins and not self.is_barb(u["owner"]):
            self._explore_ruin(u, dest)
        if dest in self.fortunes and not self.is_barb(u["owner"]) and not UNIT_TYPES[u["type"]].get("naval"):
            self._open_fortune(u, dest)
        if self.quest and u["id"] in self.units:
            self._quest_step(u, dest)
        if u.get("relic") and u["relic"] in self.relics:
            self.relics[u["relic"]].update(x=dest[0], y=dest[1])
        if self.egg and self.egg["carrier"] == u["id"]:
            self.egg["x"], self.egg["y"] = dest
            cap = self.capital_of(u["owner"])
            if cap and cap["owner"] == u["owner"] and (cap["x"], cap["y"]) == dest:
                self.egg.update(carrier=None, nest_owner=u["owner"], nest_days=0)
                self.log(f"{self.kingdoms[u['owner']]['name']} brought the dragon egg home! It hatches in "
                         f"{self.cfg['hatch_days']} days if the capital holds.", range(len(self.kingdoms)))
        return None

    def flank_bonus(self, owner, target, attacker_id=None):
        """Attack bonus for surrounding a target: counts the attacker plus every friendly Ironling next to the target."""
        n = 1 + sum(1 for o in self.units.values() if o["owner"] == owner and o["id"] != attacker_id
                    and cheb((o["x"], o["y"]), tuple(target)) <= 1)
        return FLANK_BONUS[min(n, len(FLANK_BONUS) - 1)]

    def _explore_ruin(self, u, p):
        self.ruins.discard(p)
        self.stats[u["owner"]]["ruins"] += 1
        k = self.kingdoms[u["owner"]]
        if sum(1 for dx, dy in NEIGH8 if self.inb((p[0] + dx, p[1] + dy)) and self.terrain[p[1] + dy][p[0] + dx] == WATER) >= 5:
            gain = 12 + self.day // 6
            k["stars"] += gain
            k["res"]["iron"] += 3
            self.log(f"🏝 {k['name']} reached the ruins on a far island and found a pirate hoard: {gain} stars and 3 iron!", (u["owner"],))
            return
        r = self.rng.random()
        if r < 0.35:
            gain = 8 + self.day // 10
            k["stars"] += gain
            what = f"found a treasure of {gain} stars"
        elif r < 0.55:
            spots = [q for q in [(p[0] + dx, p[1] + dy) for dx, dy in NEIGH8]
                     if self.passable(q, False) and not self.unit_at(q) and not self.tower_at(q) and not self.city_at(q)]
            if spots and len(self.units_of(u["owner"])) < self.unit_cap(u["owner"]) + 1:
                nu = self._spawn(u["owner"], "knight" if self.rng.random() < 0.4 else "warrior", self.rng.choice(spots))
                nu["moved"] = nu["acted"] = True
                what = f"met a band of {nu['type']}s who joined the kingdom"
            else:
                k["stars"] += 6
                what = "found 6 stars"
        elif r < 0.75:
            for dy in range(-6, 7):
                for dx in range(-6, 7):
                    q = (p[0] + dx, p[1] + dy)
                    if self.inb(q):
                        k["explored"].add(q)
            self._update_knowledge(k)
            what = "found an old map - the land around it is revealed"
        elif r < 0.93:
            u["atk_bonus"] = u.get("atk_bonus", 0) + 1
            u["hp"] = UNIT_TYPES[u["type"]]["hp"]
            what = f"found an ancient weapon - {u['type']}#{u['id']} gets +1 attack for good"
        else:
            u["hp"] -= 5
            what = f"set off a trap - {u['type']}#{u['id']} takes 5 damage"
            if u["hp"] <= 0:
                what += " and is lost"
                self._kill(u)
        self.log(f"{k['name']} explored ruins at {list(p)} and {what}.", (u["owner"],))

    def on_water(self, u):
        """Ships, and troops sailing in boats: the only things a sea monster can reach."""
        return bool(UNIT_TYPES[u["type"]].get("naval")) or self.afloat(u)

    def act_attack(self, u, target):
        if u["acted"]:
            return "unit already acted"
        if UNIT_TYPES[u["type"]].get("monster"):
            t0 = self.unit_at(tuple(target))
            if not t0 or not self.on_water(t0):
                return "a sea monster can only strike ships and boats on the water"
        if UNIT_TYPES[u["type"]].get("builder"):
            return "builders don't fight"
        if UNIT_TYPES[u["type"]].get("scout"):
            return "scout ships can't fight"
        if UNIT_TYPES[u["type"]].get("healer"):
            return "monks heal, they don't fight"
        if u["moved"] and not self.shoots_after_move(u):
            return f"{u['type']}s can't shoot in a turn they moved"
        t = self.unit_at(target)
        if not t or t["owner"] == u["owner"]:
            return self._attack_structure(u, tuple(target))
        if not self.hostile(u["owner"], t["owner"]):
            return f"you are at peace with {self.kingdoms[t['owner']]['name']}"
        if t["owner"] is not None:
            self.grudge_add(t["owner"], u["owner"], 0.6)
        sa, sd = UNIT_TYPES[u["type"]], UNIT_TYPES[t["type"]]
        if cheb((u["x"], u["y"]), (t["x"], t["y"])) > self.rng_of(u):
            return "target out of range"
        fb = self.flank_bonus(u["owner"], (t["x"], t["y"]), u["id"])
        atk = self.atk_of(u, cheb((u["x"], u["y"]), (t["x"], t["y"]))) * (1 + fb)
        af = atk * u["hp"] / sa["hp"]
        dfc = self.df_of(t) * t["hp"] / sd["hp"] * self.defence_bonus(t)
        tot = af + dfc
        dmg = int(af / tot * atk * 4.5 + 0.5)
        t["hp"] -= dmg
        an, dn = self.kingdoms[u["owner"]]["name"], self.kingdoms[t["owner"]]["name"]
        msg = f"{an} {self.uname(u)} hit {dn} {self.uname(t)} for {dmg}" + (
            f" (surrounded, +{int(fb * 100)}%)" if fb else "")
        promote = None
        tp = (t["x"], t["y"])
        if t["hp"] <= 0:
            msg += " and destroyed it"
            self._kill(t)
            self._kill_credit(u["owner"], t["owner"])
            self._bounty(t, u["owner"])
            promote = (u, "won a fight")
        else:
            if u["type"] == "warship" and self.on_water(t) and not sd.get("monster") and self.rng.random() < FIRE_CHANCE:
                t["burn"] = FIRE_DAYS   # fire pots: the ship burns for the next days
                msg += " - 🔥 set ablaze by fire pots"
            if cheb((u["x"], u["y"]), (t["x"], t["y"])) <= self.rng_of(t) and not sd.get("builder") \
                    and not (sd.get("monster") and not self.on_water(u)):   # a kraken can't reach back onto the shore
                ret = int(dfc / tot * self.counter_of(t) * 4.5 + 0.5)
                u["hp"] -= ret
                msg += f"; took {ret} back"
                if u["hp"] <= 0:
                    msg += " and died"
                    self._kill(u)
                    self._kill_credit(t["owner"], u["owner"])
                    promote = (t, "fought off an attacker")
        u["acted"] = True
        u["moved"] = True
        self.note_strike(u, t, back="took" in msg and "back" in msg)
        self.log(msg, (u["owner"], t["owner"]))
        if u.get("relic") == "kusanagi" and dmg >= 2:   # the blade's wind strikes everyone around the target
            for o in [o for o in self.units.values() if o["id"] != t["id"] and self.hostile(u["owner"], o["owner"])
                      and cheb((o["x"], o["y"]), tp) <= 1 and o["id"] != u["id"]]:
                o["hp"] -= dmg // 2
                if o["hp"] <= 0:
                    self._kill(o)
                    self._kill_credit(u["owner"], o["owner"])
                    self.log(f"Kusanagi's wind destroyed {self.kingdoms[o['owner']]['name']} {self.uname(o)}", (u["owner"], o["owner"]))
        if promote:
            self._victory_for(*promote)
        return None

    def note_strike(self, u, t, back=False):
        strikes = getattr(self, "strikes", None)
        if strikes is None:
            strikes = self.strikes = []
        self.strike_n = getattr(self, "strike_n", 0) + 1
        strikes.append(dict(n=self.strike_n, a=u["id"], ax=u["x"], ay=u["y"], t=t["id"], tx=t["x"], ty=t["y"],
                            back=bool(back), naval=u["type"] == "warship", kraken=bool(UNIT_TYPES[u["type"]].get("monster"))))
        del strikes[:-60]

    def forecast(self, u, t):
        """What an attack would do, exactly as act_attack works it out (fights have no luck in them)."""
        sa, sd = UNIT_TYPES[u["type"]], UNIT_TYPES[t["type"]]
        d = cheb((u["x"], u["y"]), (t["x"], t["y"]))
        fb = self.flank_bonus(u["owner"], (t["x"], t["y"]), u["id"])
        atk = self.atk_of(u, d) * (1 + fb)
        af = atk * u["hp"] / sa["hp"]
        dfc = self.df_of(t) * t["hp"] / sd["hp"] * self.defence_bonus(t)
        tot = af + dfc
        dmg = int(af / tot * atk * 4.5 + 0.5)
        back = 0
        if t["hp"] - dmg > 0 and d <= self.rng_of(t) and not sd.get("builder") and not (sd.get("monster") and not self.on_water(u)):
            back = int(dfc / tot * self.counter_of(t) * 4.5 + 0.5)
        return [dmg, back, int(t["hp"] - dmg <= 0), int(back >= u["hp"]), int(round(fb * 100)), round(self.defence_bonus(t), 2)]

    def act_heal(self, u, target):
        if not UNIT_TYPES[u["type"]].get("healer"):
            return "only monks heal"
        if u["acted"]:
            return "unit already acted"
        t = self.unit_at(tuple(target))
        if not t or t["owner"] != u["owner"] or t["id"] == u["id"]:
            return "heal one of your own Ironlings next to the monk"
        if cheb((u["x"], u["y"]), (t["x"], t["y"])) > 1:
            return "the patient must be next to the monk"
        mx = UNIT_TYPES[t["type"]]["hp"]
        if t["hp"] >= mx:
            return "that Ironling isn't hurt"
        amt = max(1, int(round(mx * (HEAL_MIN + (HEAL_MAX - HEAL_MIN) * self.rng.random()))))
        got = min(amt, mx - t["hp"])
        t["hp"] += got
        u["acted"] = u["moved"] = True
        self.log(f"✚ {self.kingdoms[u['owner']]['name']} {self.uname(u)} healed {self.uname(t)} for {got}.", (u["owner"],))
        return None

    def uname(self, u):
        return f"{u['type']}#{u['id']}" + (f" {u['name']}" if u.get("name") else "")

    def _attack_structure(self, u, p):
        """Attack an enemy tower, or the walls of an enemy city with nobody inside."""
        sa = UNIT_TYPES[u["type"]]
        if cheb((u["x"], u["y"]), p) > self.rng_of(u):
            return "target out of range"
        fb = self.flank_bonus(u["owner"], p, u["id"])
        dmg = max(1, int(self.atk_of(u, cheb((u["x"], u["y"]), p)) * (1 + fb) * 1.5 * u["hp"] / sa["hp"] + 0.5))
        an = self.kingdoms[u["owner"]]["name"]
        if self.camp_at(p) and not self.is_barb(u["owner"]):
            if not self.grave_open(f"{p[0]},{p[1]}") and self.camp_at(p).get("grave"):
                return "that grave is sealed for now"
            msg = self._hit_camp(u, p, dmg)
            u["acted"] = u["moved"] = True
            self.log(msg, (u["owner"],))
            return None
        tw = self.tower_at(p)
        if tw and tw["owner"] != u["owner"]:
            if not self.hostile(u["owner"], tw["owner"]):
                return f"you are at peace with {self.kingdoms[tw['owner']]['name']}"
            tw["hp"] -= dmg
            msg = f"{an} {u['type']}#{u['id']} hit a {self.kingdoms[tw['owner']]['name']} tower at {list(p)} for {dmg}"
            if tw["hp"] <= 0:
                msg += " and toppled it"
                self.towers.pop(tw["id"], None)
                self.tpos.pop((tw["x"], tw["y"]), None)
            who = (u["owner"], tw["owner"])
        else:
            c = self.city_at(p)
            if not c or c["owner"] in (None, u["owner"]) or c["wall"] <= 0:
                return f"nothing to attack at {list(p)}"
            if not self.hostile(u["owner"], c["owner"]):
                return f"you are at peace with {self.kingdoms[c['owner']]['name']}"
            c["wall"] = max(0, c["wall"] - dmg)
            msg = (f"{an} {u['type']}#{u['id']} battered the walls of {c['name']} for {dmg}"
                   + (" - the walls are BREACHED" if c["wall"] == 0 else f" ({c['wall']}/{self.wall_max(c['owner'])} left)"))
            who = (u["owner"], c["owner"])
        u["acted"] = u["moved"] = True
        self.log(msg, who)
        return None

    def act_build(self, i, kind, pos):
        """Start a building project. It needs a Builder of yours on site, and only moves forward on days the Builder
        is still there with no enemy next to it. One project per city at a time; you pay when it starts."""
        k = self.kingdoms[i]
        try:
            pos = (int(pos[0]), int(pos[1]))
        except (TypeError, ValueError, IndexError):
            return "build needs a tile: \"city\": [x,y] or \"at\": [x,y]"
        if kind == "camp":
            return self._start_camp(i, pos)
        if kind == "wall":
            c = self.city_at(pos)
            if not c or c["owner"] != i:
                return "walls must be built on your own city tile"
            if c["wall"] >= self.wall_max(i):
                return "walls already at full strength"
            o = self.unit_at(pos)
            if o and o["owner"] != i:
                return "an enemy is inside the city"
            if any(self.hostile(u["owner"], i) and cheb(pos, (u["x"], u["y"])) <= 1 for u in self.units.values()):
                return "under siege: walls can't be built or repaired with an enemy next to the city"
            cost = WALL_COST
        elif kind == "tower":
            c = self.area_of.get(pos)
            if not c or c["owner"] != i:
                return "towers must be inside the area of one of your cities"
            if pos == (c["x"], c["y"]):
                return "towers go around the city, not on the city tile"
            if not self.passable(pos, False) or self.terrain[pos[1]][pos[0]] == RIVER:
                return "towers need plains or forest"
            if self.unit_at(pos) or self.tower_at(pos) or pos in self.farms or pos in self.resources or pos in self.sites \
                    or pos in self.huts or pos in self.harbours:
                return "tile occupied"
            if len(self.towers_in(c)) >= MAX_TOWERS_PER_CITY:
                return f"max {MAX_TOWERS_PER_CITY} towers per city"
            cost = TOWER_COST
        elif kind in ("harvest", "farm"):
            c = self.city_reaching(pos)
            if not c or c["owner"] != i:
                return f"{kind}: that tile isn't next to one of your cities"
            if kind == "harvest":
                res = self.resources.get(pos)
                if not res:
                    return "no resource there" + (" (that's a site: build a \"camp\" on it)" if pos in self.sites else "")
                if res["done"]:
                    return "already harvested"
                cost = RESOURCES[res["kind"]]["cost"]
            else:
                if self.terrain[pos[1]][pos[0]] != PLAINS or pos == (c["x"], c["y"]):
                    return "farms need an open plains tile next to the city"
                if pos in self.farms or pos in self.resources or self.tower_at(pos) or pos in self.ruins or pos in self.sites \
                        or pos in self.huts or pos in self.harbours:
                    return "that tile is already used"
                cost = FARM_COST
        elif kind == "hut":
            e = self.hut_spot_ok(i, pos)
            if e:
                return e
            c = self.area_of.get(pos)
            cost = HUT_COST
        elif kind == "harbour":
            e = self.harbour_spot_ok(i, pos)
            if e:
                return e
            c = self.area_of.get(pos)
            cost = HARBOUR_COST
        elif kind == "wonder":
            if not self.cfg.get("win_wonder"):
                return "wonders are switched off in this game"
            if self.overlord[i] is not None and self.mode != "rebellion":
                return "a vassal can't build a wonder"
            c = self.city_at(pos)
            if not c or c["owner"] != i or c["capital_of"] != i:
                return "a wonder can only be built in your own capital"
            if c.get("wonder"):
                return "your capital already has a wonder"
            wt = wonder_terms(self.cfg)
            cost = wt["cost"]
            if k["res"]["stone"] < wt["stone"] or k["res"]["iron"] < wt["iron"]:
                return (f"a wonder also needs {wt['stone']} stone and {wt['iron']} iron "
                        f"(you have {k['res']['stone']} stone and {k['res']['iron']} iron)")
        else:
            return f"cannot build {kind} (wall, tower, harvest, farm, hut, harbour, camp or wonder)"
        pr = c.get("project")
        if pr:
            return f"{c['name']} is already building a {pr['kind']} ({pr['left']} days of work left)"
        if not self.builder_on_site(i, c, pos):
            return f"you need a Builder standing in the area of {c['name']} to build there (train one for {UNIT_TYPES['builder']['cost']} stars)"
        if k["stars"] < cost:
            return f"a {kind} costs {cost} stars"
        k["stars"] -= cost
        days = BUILD_DAYS[kind]
        if kind == "wonder":
            wt = wonder_terms(self.cfg)
            days = wt["build"]
            k["res"]["stone"] -= wt["stone"]
            k["res"]["iron"] -= wt["iron"]
        c["project"] = dict(kind=kind, at=list(pos), left=days, total=days, owner=i)
        if kind == "wonder":
            self.log(f"🗿 {k['name']} has started building a WONDER in {c['name']} {list(pos)}! {days} days of Builder work, "
                     f"then it must stand for {wonder_terms(self.cfg)['hold']} days. Stop them!", range(len(self.kingdoms)))
            self._wonder_outcry(i)
        else:
            self.log(f"🔨 {k['name']} started a {kind} at {list(pos)} by {c['name']} ({days} day{'s' if days > 1 else ''} of work).", (i,))
        return None

    def towers_fire(self, i):
        for tw in list(self.towers.values()):
            if tw["owner"] != i:
                continue
            foes = [u for u in self.units.values() if self.hostile(u["owner"], i)
                    and cheb((tw["x"], tw["y"]), (u["x"], u["y"])) <= TOWER_RANGE]
            if not foes:
                continue
            t = min(foes, key=lambda u: u["hp"])
            sd = UNIT_TYPES[t["type"]]
            af = TOWER_ATK
            dfc = self.df_of(t) * t["hp"] / sd["hp"] * self.defence_bonus(t)
            dmg = int(af / (af + dfc) * TOWER_ATK * 3.5 + 0.5)
            t["hp"] -= dmg
            msg = (f"{self.kingdoms[i]['name']} tower at {[tw['x'], tw['y']]} shot "
                   f"{self.kingdoms[t['owner']]['name']} {t['type']}#{t['id']} for {dmg}")
            if t["hp"] <= 0:
                msg += " and destroyed it"
                self._kill(t)
                self._kill_credit(i, t["owner"])
                self._bounty(t, i)
            self.log(msg, (i, t["owner"]))

    def _kill(self, u):
        cargo = u.pop("cargo", None) or []
        if cargo:
            self.log(f"🌊 {self.kingdoms[u['owner']]['name']}'s {u['type']} went down with {len(cargo)} "
                     f"Ironling{'s' if len(cargo) > 1 else ''} aboard!", range(len(self.kingdoms)))
            for c in cargo:
                c["x"], c["y"] = u["x"], u["y"]
                self._kill(c)
        r = u.get("relic")
        if r and r in self.relics and self.relics[r]["carrier"] == u["id"]:
            self.relics[r].update(carrier=None, x=u["x"], y=u["y"])
            self.log(f"✨ {u.get('name', 'The carrier')} fell - {RELICS[r]['name']} lies on the ground at "
                     f"{[u['x'], u['y']]}!", range(len(self.kingdoms)))
        if u.get("hero") and self.kingdoms[u["owner"]].get("hero_id") == u["id"]:
            self.kingdoms[u["owner"]]["hero_back"] = self.day + HERO_RETURN_DAYS
            self.log(f"⚔ {u['name']}, Hero of {self.kingdoms[u['owner']]['name']}, has fallen! They will recover and "
                     f"return to the capital in {HERO_RETURN_DAYS} days.", (u["owner"],))
        if self.egg and self.egg["carrier"] == u["id"]:
            self.egg["carrier"] = None
            self.log(f"The dragon egg was dropped at {[u['x'], u['y']]}!", range(len(self.kingdoms)))
        self.units.pop(u["id"], None)
        if self.upos.get((u["x"], u["y"])) is u:
            del self.upos[(u["x"], u["y"])]
        if not hasattr(self, "fallen"):
            self.fallen = []
        self.fallen = [f for f in self.fallen if f["day"] >= self.day - 1][-80:] + [dict(id=u["id"], x=u["x"], y=u["y"], day=self.day)]

    def act_capture(self, u):
        if UNIT_TYPES[u["type"]].get("builder"):
            return "builders can't capture cities"
        if UNIT_TYPES[u["type"]].get("naval"):
            return "ships can't capture cities"
        if u["acted"] or u["moved"]:
            return "capture needs the unit to start its turn on the city and not move"
        c = self.city_at((u["x"], u["y"]))
        if not c:
            return "no city here"
        if c["owner"] == u["owner"]:
            return "already yours"
        if c["owner"] is not None and not self.hostile(u["owner"], c["owner"]):
            return f"you are at peace with {self.kingdoms[c['owner']]['name']}"
        if c["wall"] > 0:
            return "the walls still stand"
        old = c["owner"]
        c["owner"] = u["owner"]
        c["project"] = None
        if old is not None:
            self.grudge_add(old, u["owner"], 15 if c["capital_of"] is not None else 7)
        if c.get("wonder"):
            self.log(f"The wonder of {self.kingdoms[c['wonder']['owner']]['name']} was torn down by "
                     f"{self.kingdoms[u['owner']]['name']}!", range(len(self.kingdoms)))
            c["wonder"] = None
        for tw in self.towers_in(c):
            tw["owner"] = u["owner"]   # towers in the city area change sides with the city
        u["acted"] = True
        u["moved"] = True
        self.stats[u["owner"]]["captures"] += 1
        if old is not None:
            tk = self.stats[u["owner"]]["taken"]
            tk[str(old)] = tk.get(str(old), 0) + 1
        nm = self.kingdoms[u["owner"]]["name"]
        what = "the capital of " + self.kingdoms[c["capital_of"]]["name"] if c["capital_of"] is not None else c["name"]
        self.log(f"{nm} captured {what} at {[c['x'], c['y']]}" +
                 (f" from {self.kingdoms[old]['name']}" if old is not None else ""),
                 (u["owner"],) + ((old,) if old is not None else ()))
        if self.egg and self.egg["nest_owner"] == old and (self.egg["x"], self.egg["y"]) == (c["x"], c["y"]):
            self.egg.update(nest_owner=None, nest_days=0, carrier=u["id"])
            self.log(f"{nm} seized the nesting dragon egg!", range(len(self.kingdoms)))
        self._victory_for(u, "captured " + c["name"])
        if old is not None and old in self.indep_war and c["capital_of"] == old and \
                u["owner"] in self.bloc(self.indep_war[old]["parent"]):
            self._indep_crushed(old, u["owner"])
        if self.vassals_on() and self.overlord[u["owner"]] is not None and c["capital_of"] is None and \
                self.kingdoms[u["owner"]]["cfg"].get("provider") != "human" and len(self.cities_of(u["owner"])) >= 4 \
                and self.loyalty[u["owner"]] < 70 and self.rng.random() < 0.5:
            self.act_give(u["owner"], [c["x"], c["y"]])
        if old is not None:
            if c["capital_of"] == old and self.mode == "rebellion" and old in self.rebels:
                self._rebel_crushed(old, u["owner"])
            self._check_fall(old)
        return None

    def act_train(self, i, typ, pos):
        if typ not in self.trainable_for(i):
            return f"cannot train {typ}"
        c = self.city_at(pos)
        k = self.kingdoms[i]
        if not c or c["owner"] != i:
            return "not your city"
        if c.get("trained_day") == self.day:
            return "city already trained today"
        if self.cfg.get("siege_blocks_training", SIEGE_BLOCKS_TRAINING) and any(self.hostile(o["owner"], i) and cheb(pos, (o["x"], o["y"])) <= 1 for o in self.units.values()):
            return "under siege: no training while an enemy is next to the city"
        if self.unit_at(pos) and not UNIT_TYPES[typ].get("naval"):
            return "city tile occupied"
        if self.army_n(i) >= self.unit_cap(i):
            return f"unit cap {self.unit_cap(i)} reached"
        cost = self.train_cost(i, typ, c)
        if k["stars"] < cost:
            return "not enough stars"
        tb = self.train_block(i, typ, c)
        if tb:
            return tb
        k["stars"] -= cost
        if typ == "knight":
            k["res"]["iron"] -= 1
        if UNIT_TYPES[typ].get("naval"):
            k["res"]["wood"] -= WARSHIP_WOOD if typ == "warship" else SCOUT_WOOD
            pos = self.warship_spot(c)
        c["trained_day"] = self.day
        u = self._spawn(i, typ, pos)
        u["moved"] = u["acted"] = True
        return None

    def _check_fall(self, i):
        k = self.kingdoms[i]
        if k["alive"] and not self.cities_of(i):
            k["alive"] = False
            k["fell_on_day"] = self.day
            for u in [u for u in self.units.values() if u["owner"] == i]:
                self._kill(u)
            for tw in [t for t in self.towers.values() if t["owner"] == i]:
                self.towers.pop(tw["id"], None)
                self.tpos.pop((tw["x"], tw["y"]), None)
            self.log(f"*** The kingdom of {k['name']} has fallen! ***", range(len(self.kingdoms)))
            self.indep_war.pop(i, None)
            self.revoke_req.pop(i, None)

    # ---------------- day loop ----------------
    def lesson_day(self):
        """Book II's scripted moments: an ally who turns on you."""
        L = LESSONS.get(getattr(self, "lesson", None) or "") or {}
        bt = L.get("betray")
        if bt and self.day == bt["day"] and self.kingdoms[bt["by"]]["alive"] and self.treaty_key(bt["by"], 0) in self.treaties:
            self.dm(bt["by"], 0, bt["msg"])
            t = self.treaties.pop(self.treaty_key(bt["by"], 0))
            self._set_peace(bt["by"], 0, False)
            self.grudge_add(0, bt["by"], 14)
            self.log(f"⚔ WAR: {self.kingdoms[bt['by']]['name']} has broken its treaty with {self.kingdoms[0]['name']}!", range(len(self.kingdoms)))
            bot = self.kingdoms[bt["by"]].setdefault("bot", {"target": None, "since": 0})
            home = next((c for c in self.cities if c["capital_of"] == 0), None)
            if home:
                bot["target"], bot["since"], bot["vow"] = [home["x"], home["y"]], self.day, self.day + 20

    def start_day(self):
        self.day += 1
        if getattr(self, "lesson", None):
            self.lesson_day()
        for s in self.units.values():
            for c in s.get("cargo") or ():
                c["moved"] = c["acted"] = False
                c["x"], c["y"] = s["x"], s["y"]
                c["start"] = (s["x"], s["y"])
        self._fire_day()
        self._merchant_day()
        for c in self.cities:   # how long each city has been in the same hands: it grows while it's left in peace
            if c.get("_own", -9) == c["owner"]:
                c["held"] = c.get("held", 0) + 1
            else:
                c["_own"], c["held"] = c["owner"], 0
        for u in self.units.values():
            u["moved"] = u["acted"] = False
            u["start"] = (u["x"], u["y"])
            # resting units heal a little; more in own cities (not while burning)
            c = self.city_at((u["x"], u["y"]))
            heal = 0 if self.winter() or u.get("burn") or u.get("burnt_today") else HEAL_FIELD
            u.pop("burnt_today", None)
            if c and c["owner"] == u["owner"]:
                sieged = any(self.hostile(o["owner"], u["owner"]) and cheb((c["x"], c["y"]), (o["x"], o["y"])) <= 1
                             for o in self.units.values())
                heal = HEAL_SIEGE if sieged else HEAL_CITY
                if not sieged and c["capital_of"] == u["owner"] and self.kingdoms[u["owner"]]["civ"] == "franks":
                    heal = 5   # Cathedral
            u["hp"] = min(UNIT_TYPES[u["type"]]["hp"], u["hp"] + heal + UNIT_TYPES[u["type"]].get("heal_bonus", 0))
        # over the troop limit (e.g. after losing cities): Ironlings away from home go hungry
        for k in self.kingdoms:
            if not k["alive"] or self.is_barb(k["idx"]):
                continue
            i = k["idx"]
            excess = self.army_n(i) - self.unit_cap(i)
            if excess > 0:
                away = [u for u in self.units_of(i)
                        if (self.area_of.get((u["x"], u["y"])) or {}).get("owner") != i]
                for u in self.rng.sample(away, min(excess, len(away))):
                    u["hp"] -= ATTRITION_DAMAGE
                    if u["hp"] <= 0:
                        self._kill(u)
                self.log(f"{k['name']} has {excess} more Ironlings than its food can support - Ironlings away from home "
                         f"are going hungry (build farms, harvest food or win back cities).", (i,))
        diff = self.cfg.get("difficulty", "normal")
        has_human = any(k["cfg"].get("provider") == "human" for k in self.kingdoms)
        for k in self.kingdoms:
            if k["alive"]:
                inc = self.income(k["idx"])
                if has_human and k["cfg"].get("provider") != "human":   # difficulty only changes the computer players
                    if diff == "easy":
                        inc -= inc // 3
                    elif diff == "hard":
                        inc += 1 + inc // 4
                k["stars"] += inc
        self.eco_day()
        self._bridges_day()
        if self.season() and self.day > 0 and self.day % SEASON_LENGTH == 0:
            self.log(SEASON_NOTE[self.season()], range(len(self.kingdoms)))
        if self.winter() and self.day % WINTER_EVERY == 0:
            self.log(f"❄ WINTER has come to the north: for {WINTER_LENGTH} days every Ironling moves 1 less, and only heals "
                     "inside its own cities.", range(len(self.kingdoms)))
        elif getattr(self, "map_type", "") == "frozen" and self.day >= WINTER_EVERY and self.day % WINTER_EVERY == WINTER_LENGTH:
            self.log("🌤 The thaw: winter is over for now.", range(len(self.kingdoms)))
        self._treaties_day()
        self.diplomacy_day()
        self._quest_day()
        self._wild_day()
        if self.cfg.get("eggs") and self.day == int(self.cfg["egg_day"]) and self.egg is None:
            self._spawn_egg()
        if self.egg and not self.egg["hatched"] and self.egg["nest_owner"] is not None:
            o = self.egg["nest_owner"]
            cap = self.capital_of(o)
            if cap and cap["owner"] == o:
                self.egg["nest_days"] += 1
                if self.egg["nest_days"] >= int(self.cfg["hatch_days"]):
                    self.egg["hatched"] = True
                    spot = (cap["x"], cap["y"])
                    if self.unit_at(spot):
                        free = [(cap["x"] + dx, cap["y"] + dy) for dx, dy in NEIGH8]
                        free = [p for p in free if self.inb(p) and not self.unit_at(p) and not self.tower_at(p)]
                        spot = free[0] if free else None
                    if spot:
                        self._spawn(o, "dragon", spot)
                    self.log(f"!!! The egg hatched — {self.kingdoms[o]['name']} has a DRAGON !!!", range(len(self.kingdoms)))

    def _spawn_egg(self):
        c = (self.N // 2, self.N // 2)
        cands = sorted([(x, y) for y in range(self.N) for x in range(self.N)
                        if self.passable((x, y), False) and not self.unit_at((x, y)) and not self.city_at((x, y))
                        and not self.tower_at((x, y))],
                       key=lambda p: cheb(p, c))
        p = cands[0]
        self.egg = dict(x=p[0], y=p[1], carrier=None, nest_owner=None, nest_days=0, hatched=False)
        self.log(f"A DRAGON EGG has appeared at {list(p)}! Carry it to your capital and hold it "
                 f"{self.cfg['hatch_days']} days to hatch a dragon.", range(len(self.kingdoms)))

    def city_weight(self, c):
        return HOLY_WEIGHT if c.get("holy") else 1

    def domination_share(self, i):
        who = self.bloc(i) if self.vassals_on() else [i]
        mine = sum(self.city_weight(c) for j in who for c in self.cities_of(j))
        return 100.0 * mine / max(1, sum(self.city_weight(c) for c in self.cities))

    def record_day(self):
        """One row of the end-of-game timeline: cities, army and score for every kingdom."""
        h = getattr(self, "history", None)
        if h is None:
            h = self.history = []
        if h and h[-1][0] == self.day:
            return
        h.append([self.day, [[len(self.cities_of(k["idx"])), self.army_n(k["idx"]), self.score(k["idx"])]
                             for k in self.kingdoms]])
        if not getattr(self, "lesson", None):
            try:
                self.replay_frame()
            except Exception:
                pass   # a replay is a nice extra - it must never stop the game

    REPLAY_UNIT = ("id", "owner", "type", "x", "y", "hp", "maxhp", "rank", "hero", "afloat", "cargo", "hold", "burn", "relic")

    def replay_frame(self):
        """One day of the replay. Only what changed is kept: units that moved or changed, units that are gone,
        and city, hut, farm and harbour lists when they differ from the day before. Names are kept once."""
        rp = getattr(self, "replay", None)
        if rp is None or rp.get("v") != 2:
            rp = self.replay = dict(v=2, frames=[], names={}, last={})
        if rp["frames"] and rp["frames"][-1]["day"] == self.day:
            return
        st = self.spectator_state()
        last, fr = rp["last"], dict(day=self.day)
        cur = {}
        for u in st["units"]:
            rp["names"].setdefault(str(u["id"]), u.get("name") or "")
            row = [u.get(k) for k in self.REPLAY_UNIT]
            row = [int(v) if isinstance(v, bool) else (0 if v in (None, []) else v) for v in row]
            cur[str(u["id"])] = row
        ch = [r for i, r in cur.items() if last.get(i) != r]
        gone = [int(i) for i in last if i not in cur]
        if ch:
            fr["u"] = ch
        if gone:
            fr["g"] = gone
        rp["last"] = cur
        parts = dict(c=[[c["owner"], c["wall"], c["wallmax"], min(3, c["held"] or 0), c["size"], int(c["wonder"]), c.get("ocv"), int(c["stone"])] for c in st["cities"]],
                     t=st["towers"], k=[[int(k["alive"]), k.get("stars", 0)] for k in st["kingdoms"]], egg=st.get("egg"),
                     farms=st.get("farms"), harbours=st.get("harbours"), huts=[{k: v for k, v in h.items() if k != "lucky"} for h in st.get("huts") or []], terrain=st["terrain"],
                     res=[int(bool(r.get("done"))) for r in st.get("resources") or []], season=st.get("season"), winter=st.get("winter"),
                     over=st["over"], winner=st["winner"])
        lp = rp.setdefault("lp", {})
        for key, val in parts.items():
            sig = json.dumps(val, separators=(",", ":"))
            if lp.get(key) != sig:
                fr[key] = val
                lp[key] = sig
        ev = [[e["text"], e.get("who") or []] for e in self.events if e["day"] == self.day][-40:]
        if ev:
            fr["e"] = ev
        rp["frames"].append(fr)

    def replay_file(self):
        """Everything the viewer needs to play the whole game back: the last day's full picture plus every day's frame."""
        rp = getattr(self, "replay", None)
        if not rp or not rp["frames"]:
            return None
        tpl = self.spectator_state()
        tpl["events"] = []
        if rp.get("v") != 2:
            return None
        return dict(v=2, version=GAME_VERSION, saved_at=time.strftime("%Y-%m-%d %H:%M"), day=self.day, over=self.over,
                    map_name=tpl.get("map_name"), kingdoms=[dict(name=k["name"], civ=k["civ"], color=k["color"]) for k in self.kingdoms],
                    moments=getattr(self, "moments", []), template=tpl, names=rp["names"], frames=rp["frames"],
                    unit_keys=list(self.REPLAY_UNIT))

    def summary(self):
        return dict(history=getattr(self, "history", []), moments=getattr(self, "moments", []),
                    stats=[dict(s) for s in getattr(self, "stats", [])],
                    fell=[k.get("fell_on_day") for k in self.kingdoms])

    def end_check(self):
        """Runs once at the end of each day."""
        everyone = range(len(self.kingdoms))
        self.record_day()
        alive = [k for k in self.kingdoms if k["alive"] and not self.is_barb(k["idx"])]
        if self.cfg.get("quests", True):
            self._check_missions()
        zm = self.zombie_mode()
        if zm and not self.over:
            if not alive:
                self.over, self.winner, self.win_reason = True, None, "overrun"
            elif self.day >= int(self.cfg["max_days"]):
                self.over, self.win_reason, self.win_team = True, "survived", 1
                self.winner = max((k["idx"] for k in alive), key=self.score)
        if self.mode == "rebellion":
            self._rebellion_check(alive)
        if getattr(self, "map_type", "") == "king_hill" and not self.over:
            self._hill_check()
        if self.teams_on() and not zm:
            self._team_check(alive)
        elif self.cfg.get("win_domination") and self.mode != "rebellion":
            need, days = float(self.cfg["domination_share"]), int(self.cfg["domination_days"])
            for k in alive:
                i = k["idx"]
                if self.overlord[i] is not None:   # a vassal's cities count for its overlord
                    self.dom_streak[i] = 0
                    continue
                if self.domination_share(i) >= need:
                    self.dom_streak[i] += 1
                    if self.dom_streak[i] == 1:
                        self.log(f"!!! {k['name']} controls {self.domination_share(i):.0f}% of all cities. Hold it "
                                 f"{days} days and they win by DOMINATION - take cities back from them! !!!", everyone)
                    if self.dom_streak[i] >= days and not self.over:
                        self.over, self.winner, self.win_reason = True, i, "domination"
                elif self.dom_streak[i]:
                    self.log(f"{k['name']} lost its grip: under {need:.0f}% of cities again.", everyone)
                    self.dom_streak[i] = 0
        if self.cfg.get("win_wonder") and not self.over and self.mode != "rebellion":
            for c in self.cities:
                w = c.get("wonder")
                if w and c["owner"] == w["owner"] and self.day - w["day"] >= wonder_terms(self.cfg)["hold"]:
                    self.over, self.winner, self.win_reason = True, w["owner"], "wonder"
                    break
        roots = [k for k in alive if self.overlord[k["idx"]] is None] if self.vassals_on() else alive
        if self.teams_on() and not self.over and not zm:
            teams_left = {self.team[k["idx"]] for k in alive}
            if len(teams_left) <= 1:
                t = next(iter(teams_left), None)
                self.over, self.win_reason = True, "conquest"
                self.winner = max((k["idx"] for k in alive), key=self.score) if alive else None
                self.win_team = t
            elif self.day >= int(self.cfg["max_days"]):
                tot = {}
                for k in alive:
                    tot[self.team[k["idx"]]] = tot.get(self.team[k["idx"]], 0) + self.score(k["idx"])
                t = max(sorted(tot), key=lambda t2: tot[t2])
                self.over, self.win_reason, self.win_team = True, "score", t
                self.winner = max((k["idx"] for k in alive if self.team[k["idx"]] == t), key=self.score)
        sc = LESSONS[self.lesson].get("scenario") if getattr(self, "lesson", None) else None
        if sc and not self.over and not self.kingdoms[0]["alive"]:
            self.over, self.winner, self.win_reason = True, 1, "fallen"
        if sc and not self.over and sc.get("keep") is not None and not self.kingdoms[sc["keep"]]["alive"]:
            self.over, self.winner, self.win_reason = True, 1, "ally lost"
        if sc and not self.over and sc["goal"] == "treaty" and self.treaty_key(0, sc["with"]) in self.treaties:
            self.over, self.winner, self.win_reason = True, 0, "treaty"
        if sc and not self.over and sc["goal"] == "conquer" and sc.get("targets") and \
                all(not self.kingdoms[t]["alive"] for t in sc["targets"]):
            self.over, self.winner, self.win_reason = True, 0, "conquest"
        if sc and not self.over and sc["goal"] == "capture":
            at = (self.tut or {}).get("cities", {}).get(sc.get("city"))
            goal_c = self.city_at(tuple(at)) if at else None
            if goal_c and goal_c["owner"] == 0:
                self.over, self.winner, self.win_reason = True, 0, "captured"
        if sc and not self.over and len(roots) > 1 and self.day >= int(self.cfg["max_days"]):
            home = next((c for c in self.cities if c["capital_of"] == 0), None)
            held = bool(home and home["owner"] == 0 and self.kingdoms[0]["alive"])
            self.over = True
            self.winner, self.win_reason = (0, "held") if sc["goal"] == "survive" and held else (1, "time")
        if sc and not self.over and len(roots) <= 1 and self.day >= int(self.cfg["max_days"]):
            self.over, self.winner, self.win_reason = True, 1, "time"
        if not self.over and len(roots) <= 1 and not zm:
            self.over = True
            self.winner = roots[0]["idx"] if roots else (alive[0]["idx"] if alive else None)
            self.win_reason = "conquest"
        elif not self.over and self.day >= int(self.cfg["max_days"]):
            self.over = True
            if self.mode == "rebellion" and self.liege is not None and self.kingdoms[self.liege]["alive"]:
                self.winner, self.win_reason = self.liege, "empire"
            else:
                pool = roots or alive   # vassals add half their score to their overlord's
                self.winner = max(pool, key=lambda k: self.score(k["idx"]) + (
                    sum(self.score(v) for v in self.vassals_of(k["idx"])) // 2 if self.vassals_on() else 0))["idx"]
                self.win_reason = "score"
        if self.over:
            w = self.kingdoms[self.winner]["name"] if self.winner is not None else "nobody"
            if getattr(self, "win_team", None):
                w = f"{self.team_name(self.win_team)} (" + ", ".join(self.kingdoms[j]["name"] for j in range(len(self.kingdoms))
                                                               if self.team[j] == self.win_team) + ")"
            how = {"domination": "by DOMINATION", "wonder": "with a WONDER", "conquest": "by CONQUEST",
                   "score": "on SCORE at the day limit", "rebellion": "- the REBELLION toppled the empire",
                   "independence": "- INDEPENDENCE won, the rebel outgrew the empire",
                   "empire": "- the EMPIRE endured to the day limit",
                   "crushed": "- every rebellion was CRUSHED", "hill": "by holding THE HOLY CITY",
                   "survived": f"- the living SURVIVED the Zombie Siege to day {self.day}",
                   "overrun": "- the dead OVERRAN every kingdom"}.get(self.win_reason, "")
            self.log(f"=== GAME OVER on day {self.day}. {w} wins {how} ===", everyone)

    def holy_city(self):
        return next((c for c in self.cities if c.get("holy")), None)

    def _hill_check(self):
        hc = self.holy_city()
        if not hc:
            return
        st = getattr(self, "hill", None) or {"owner": None, "days": 0}
        o = hc["owner"]
        if o is None or self.is_barb(o):
            st = {"owner": None, "days": 0}
        else:
            side = self.team[o] if self.teams_on() else o
            if st["owner"] == side:
                st["days"] += 1
            else:
                st = {"owner": side, "days": 1}
                self.log(f"⛪ {self.kingdoms[o]['name']} holds THE HOLY CITY. Hold it {HILL_DAYS} days in a row to win!",
                         range(len(self.kingdoms)))
            if st["days"] >= HILL_DAYS and not self.over:
                self.over, self.winner, self.win_reason = True, o, "hill"
                if self.teams_on():
                    self.win_team = self.team[o]
        self.hill = st

    def team_share(self, t):
        n = sum(self.city_weight(c) for c in self.cities if c["owner"] is not None and self.team[c["owner"]] == t)
        return 100.0 * n / max(1, sum(self.city_weight(c) for c in self.cities))

    def _team_check(self, alive):
        """Team games: a team wins together - by holding enough of the cities, or with a team-mate's wonder."""
        everyone = range(len(self.kingdoms))
        need, days = max(TEAM_DOMINATION, float(self.cfg["domination_share"])), int(self.cfg["domination_days"])
        for t in sorted({self.team[k["idx"]] for k in alive}):
            lead = min(j for j in range(len(self.kingdoms)) if self.team[j] == t)
            if self.cfg.get("win_domination") and self.team_share(t) >= need:
                self.dom_streak[lead] += 1
                if self.dom_streak[lead] == 1:
                    self.log(f"!!! {self.team_name(t)} holds {self.team_share(t):.0f}% of all cities. Hold it {days} days "
                             f"and the team wins by DOMINATION! !!!", everyone)
                if self.dom_streak[lead] >= days and not self.over:
                    self.over, self.win_reason, self.win_team = True, "domination", t
                    self.winner = max((k["idx"] for k in alive if self.team[k["idx"]] == t), key=self.score)
            elif self.dom_streak[lead]:
                self.dom_streak[lead] = 0
                self.log(f"{self.team_name(t)} lost its grip on the cities.", everyone)
        if self.cfg.get("win_wonder") and not self.over:
            for c in self.cities:
                w = c.get("wonder")
                if w and c["owner"] == w["owner"] and self.day - w["day"] >= wonder_terms(self.cfg)["hold"]:
                    self.over, self.winner, self.win_reason = True, w["owner"], "wonder"
                    self.win_team = self.team[w["owner"]]
                    break

    def _rebellion_check(self, alive):
        L = self.liege
        everyone = range(len(self.kingdoms))
        if L is None:
            return
        cap = self.capital_of(L)
        if cap and cap["owner"] != L and cap["owner"] in self.rebels:
            self.over, self.winner, self.win_reason = True, cap["owner"], "rebellion"
            return
        if not self.kingdoms[L]["alive"]:
            reb = [r for r in self.rebels if self.kingdoms[r]["alive"]]
            if reb:
                self.over, self.winner, self.win_reason = True, max(reb, key=self.score), "rebellion"
            return
        need = int(self.cfg.get("rebel_hold_days", 10))
        lc = len(self.cities_of(L))
        for r in sorted(self.rebels):
            if not self.kingdoms[r]["alive"]:
                continue
            if len(self.cities_of(r)) > lc:
                self.rebel_streak[r] += 1
                if self.rebel_streak[r] == 1:
                    self.log(f"!!! {self.kingdoms[r]['name']} holds more cities than the empire. Keep it up for {need} "
                             f"days to win independence! !!!", everyone)
                if self.rebel_streak[r] >= need:
                    self.over, self.winner, self.win_reason = True, r, "independence"
                    return
            elif self.rebel_streak[r]:
                self.rebel_streak[r] = 0
                self.log(f"The empire again holds more cities than {self.kingdoms[r]['name']}.", everyone)
        # every human player has been crushed or has fallen: the empire wins
        hum = [k["idx"] for k in self.kingdoms if k["cfg"].get("provider") == "human" and k["idx"] != L]
        if hum and all(not self.kingdoms[h]["alive"] or (self.no_rebel_until[h] > self.day and self.overlord[h] is not None
                                                          and self.tribute[h] > int(self.cfg.get("tribute_percent", 25)))
                       for h in hum):
            self.over, self.winner, self.win_reason = True, L, "crushed"

    def victory_watch(self):
        """Public information about who is close to winning."""
        out = []
        for r, n in enumerate(getattr(self, "rebel_streak", [])):
            if n and r in self.rebels:
                out.append(dict(kingdom=r, kind="independence", days_left=int(self.cfg.get("rebel_hold_days", 10)) - n))
        for k in self.kingdoms:
            i = k["idx"]
            if self.dom_streak[i]:
                out.append(dict(kingdom=i, kind="domination", share=round(self.domination_share(i)),
                                days_left=int(self.cfg["domination_days"]) - self.dom_streak[i]))
        for c in self.cities:
            w = c.get("wonder")
            if w and c["owner"] == w["owner"]:
                out.append(dict(kingdom=w["owner"], kind="wonder", at=[c["x"], c["y"]],
                                days_left=max(0, wonder_terms(self.cfg)["hold"] - (self.day - w["day"]))))
            pr = c.get("project") or {}
            if pr.get("kind") == "wonder" and c["owner"] is not None:
                out.append(dict(kingdom=c["owner"], kind="wonder_build", at=[c["x"], c["y"]], days_left=pr["left"],
                                hold=wonder_terms(self.cfg)["hold"]))
        hc = self.holy_city() if getattr(self, "map_type", "") == "king_hill" else None
        if hc and hc["owner"] is not None and (getattr(self, "hill", None) or {}).get("days"):
            out.append(dict(kingdom=hc["owner"], kind="hill", at=[hc["x"], hc["y"]], days_left=HILL_DAYS - self.hill["days"]))
        return out

    def score(self, i):
        return (sum(10 if c["capital_of"] is not None else 5 for c in self.cities_of(i))
                + sum(UNIT_TYPES[u["type"]]["hp"] // 5 for u in self.units_of(i))
                + self.kingdoms[i]["stars"] // 5
                + sum(2 for t in self.towers.values() if t["owner"] == i)
                + sum(2 for c in self.cities_of(i) if c["wall"] > 0)
                + 5 * self.missions_done[i])

    # ---------------- views ----------------
    def spectator_state(self):
        return dict(
            seed=self.seed, day=self.day, N=self.N, over=self.over, winner=self.winner, version=GAME_VERSION,
            fallen_all=list(getattr(self, "fallen", [])), fallen=[f["id"] for f in getattr(self, "fallen", [])],
            terrain=["".join(r) for r in self.terrain],
            cities=[dict(x=c["x"], y=c["y"], owner=c["owner"], capital=c["capital_of"] is not None,
                         name=c["name"], wall=c["wall"], wallmax=max(c["wall"], self.wall_max(c["owner"])), area=c["area"],
                         wonder=bool(c.get("wonder")), held=c.get("held", 0), size=self.city_size(c),
                         ocv=self.kingdoms[c["owner"]]["civ"] if c["owner"] is not None else None, holy=bool(c.get("holy")),
                         stone=bool(c["owner"] is not None and self.kingdoms[c["owner"]]["tech"].get("masonry")),
                         project=(dict(kind=c["project"]["kind"], at=c["project"]["at"], left=c["project"]["left"],
                                       total=c["project"]["total"]) if c.get("project") else None),
                         civ=self.kingdoms[c["capital_of"]]["civ"] if c["capital_of"] is not None else None)
                    for c in self.cities],
            towers=[dict(id=t["id"], x=t["x"], y=t["y"], owner=t["owner"], hp=t["hp"], maxhp=TOWER_HP)
                    for t in self.towers.values()],
            units=[dict(id=u["id"], owner=u["owner"], type=u["type"], x=u["x"], y=u["y"], hp=u["hp"],
                        maxhp=UNIT_TYPES[u["type"]]["hp"], rank=self.rank_of(u), xp=u.get("xp", 0),
                        name=u.get("name", ""), hero=bool(u.get("hero")), weak=self._weak(u), relic=u.get("relic"),
                        afloat=self.afloat(u),
                        cargo=[dict(id=c["id"], type=c["type"], hp=c["hp"], maxhp=UNIT_TYPES[c["type"]]["hp"], name=c.get("name", ""),
                                    hero=bool(c.get("hero")), rank=self.rank_of(c)) for c in u.get("cargo") or ()],
                        hold=self.hold_of(u), burn=u.get("burn", 0),
                        wt=self.kingdoms[u["owner"]]["tech"].get("weapons", 0) if not self.is_barb(u["owner"]) else min(2, self.day // 45),
                        at=self.kingdoms[u["owner"]]["tech"].get("armour", 0) if not self.is_barb(u["owner"]) else min(2, self.day // 45))
                   for u in self.units.values()],
            egg=self.egg,
            kingdoms=[dict(name=k["name"], color=k["color"], civ=k["civ"], people=self.people(k["idx"]),
                           leader=self.hero(k["idx"]), bonus=CIVS[k["civ"]]["bonus"], alive=k["alive"], stars=k["stars"],
                           cities=len(self.cities_of(k["idx"])), units=self.army_n(k["idx"]),
                           score=self.score(k["idx"]), provider=k["cfg"].get("provider", "bot"),
                           model=k["cfg"].get("model", ""), calls=k["calls"], in_tokens=k["in_tokens"],
                           out_tokens=k["out_tokens"], errors=k["errors"], thoughts=k["last_thoughts"][-600:],
                           notes=k["notes"][-400:], res=dict(k.get("res", {})), tech=dict(k.get("tech", {})),
                           hero_name=self.hero_name(k["idx"]) if k["civ"] in CIV_HEROES else None,
                           hero_ready=self.hero_ready(k["idx"]), hero_back=k.get("hero_back"))
                      for k in self.kingdoms],
            events=self.events[-60:], strikes=list(getattr(self, "strikes", []))[-40:],
            waiting_for=self.waiting_for, humans=self.humans(),
            win_reason=self.win_reason, victory=self.victory_watch(),
            resources=[dict(x=p[0], y=p[1], kind=r["kind"], done=r["done"]) for p, r in self.resources.items()],
            farms=[list(p) for p in self.farms], ruins=[list(p) for p in self.ruins],
            food=[self.food(k["idx"]) for k in self.kingdoms], caps=[self.unit_cap(k["idx"]) for k in self.kingdoms],
            rules=dict(turn_timer=int(self.cfg.get("turn_timer") or 0), eggs=bool(self.cfg.get("eggs")), domination=bool(self.cfg.get("win_domination")),
                       domination_share=self.cfg["domination_share"], domination_days=self.cfg["domination_days"],
                       wonder=bool(self.cfg.get("win_wonder")), wonder_cost=wonder_terms(self.cfg)["cost"],
                       wonder_days=wonder_terms(self.cfg)["hold"], wonder_stone=wonder_terms(self.cfg)["stone"],
                       wonder_iron=wonder_terms(self.cfg)["iron"], wonder_build=wonder_terms(self.cfg)["build"], max_days=self.cfg["max_days"],
                       rebel_hold_days=self.cfg.get("rebel_hold_days", 10)),
            diplomacy=self.dip_public(),
            quests_on=bool(self.cfg.get("quests", True)), quest=self.quest_public(),
            camps=[dict(x=int(k2.split(",")[0]), y=int(k2.split(",")[1]), hp=c2["hp"], maxhp=ZOMBIE_GRAVE_HP if c2.get("grave") else CAMP_HP,
                        grave=bool(c2.get("grave")), sealed=max(0, c2.get("sealed", 0) - self.day)) for k2, c2 in self.camps.items()],
            zombie=self.zombie_info(),
            fortunes=[dict(x=p[0], y=p[1], kind=f["kind"], left=f["until"] - self.day, what=FORTUNES[f["kind"]]) for p, f in sorted(self.fortunes.items())],
            altar=dict(getattr(self, "altar", None) or {}) or None, kraken_bounty=KRAKEN_BOUNTY + self.day // 5,
            world_event=self.event_public(), barb=self.barb,
            sites=[dict(x=p[0], y=p[1], kind=s["kind"], owner=s["owner"], camp=s["camp"],
                        build=(dict(owner=s["build"]["owner"], left=s["build"]["left"], total=s["build"]["total"])
                               if s.get("build") else None)) for p, s in sorted(self.sites.items())],
            relics=self.relics_public(), relic_day=self.relic_day, relics_awake=self.relics_awake,
            harbours=[dict(x=p[0], y=p[1], owner=(self.area_of.get(p) or {}).get("owner")) for p in sorted(self.harbours)],
            teams=list(self.team) if self.teams_on() else None, map_type=self.map_type, map_name=(self.cfg.get("custom_map") or {}).get("name") if self.map_type == "custom" else MAP_NAMES.get(self.map_type, ""),
            winter=self.winter(), season=self.season(), season_left=(SEASON_LENGTH - self.day % SEASON_LENGTH) if self.season() else None,
            bridges=[dict(day=b["day"], done=b["done"]) for b in (getattr(self, "bridges", None) or [])],
            win_team=getattr(self, "win_team", None),
            treaties=[dict(a=a, b=b, since=t["since"]) for (a, b), t in sorted(self.treaties.items())],
            offers=[dict(by=a, to=b, day=d) for (a, b), d in sorted(self.offers.items())],
            oathbreaker={str(k2): v for k2, v in self.oathbreaker.items() if v >= self.day}, treaty_min=TREATY_MIN_DAYS,
            huts=[dict(x=p[0], y=p[1], kind=self.hut_kind(p), lucky=bool(h.get("lucky")),
                       owner=(self.area_of.get(p) or {}).get("owner")) for p, h in sorted(self.huts.items())],
            tech_info={b: dict(name=T["name"], tiers=T["tiers"], gives=T["gives"]) for b, T in TECH.items()},
            unit_info={t: dict(name=UNIT_NAMES[t], unique=bool(v.get("unique")), civ=v.get("civ"), desc=v.get("desc", ""))
                       for t, v in UNIT_TYPES.items()},
            missions=[dict(text=self.mission_text(self.missions[j]), have=self.mission_progress(j)[0],
                           need=self.mission_progress(j)[1], done=self.missions_done[j])
                      if self.missions[j] and self.kingdoms[j]["alive"] else None for j in range(len(self.kingdoms))],
        )

    def dip_public(self):
        if self.mode != "rebellion":
            return dict(mode="standard", vassals=self.vassals_on(), overlord=self.overlord, tribute=self.tribute,
                        loyalty=self.loyalty, indep_war={str(j): dict(parent=w["parent"], days_left=max(0, w["since"] + INDEPENDENCE_DAYS - self.day))
                                                         for j, w in self.indep_war.items()})
        return dict(mode="rebellion", liege=self.liege, overlord=self.overlord, tribute=self.tribute,
                    rebels=sorted(self.rebels), loyalists=sorted(self.loyalists), rebel_streak=self.rebel_streak,
                    peace=sorted(list(p) for p in self.peace), no_rebel_until=self.no_rebel_until)

    def humans(self):
        return [k["idx"] for k in self.kingdoms if k["cfg"].get("provider") == "human"]

    def tut_info(self):
        return getattr(self, "tut", None)

    def human_view(self, i):
        """What a human player is allowed to see (fog of war) plus everything needed to give orders."""
        k = self.kingdoms[i]
        vis = self.visible(i)
        st = self.spectator_state()
        st["fog"] = True
        st["explored"] = ["".join("1" if (x, y) in k["explored"] else "0" for x in range(self.N)) for y in range(self.N)]
        st["visible"] = ["".join("1" if (x, y) in vis else "0" for x in range(self.N)) for y in range(self.N)]
        st["units"] = [u for u in st["units"] if u["owner"] == i or (u["x"], u["y"]) in vis]
        st["strikes"] = [z for z in st.get("strikes", []) if (z["ax"], z["ay"]) in vis or (z["tx"], z["ty"]) in vis]
        st["fallen"] = [f["id"] for f in st.get("fallen_all", []) if (f["x"], f["y"]) in vis]
        st.pop("fallen_all", None)
        st["towers"] = [t for t in st["towers"] if t["owner"] == i or (t["x"], t["y"]) in vis]
        known = k["known_cities"]
        cities = []
        for c in st["cities"]:
            p = (c["x"], c["y"])
            if c["owner"] == i or p in vis:
                cities.append(c)
            elif p in known:
                kc = known[p]
                cities.append(dict(c, owner=kc["owner"], wall=kc.get("wall", 0), stale=True))
        st["cities"] = cities
        e = self.egg
        if e and not ((e["x"], e["y"]) in vis or e.get("nest_owner") == i or
                      (e["carrier"] is not None and self.units.get(e["carrier"], {}).get("owner") == i)):
            st["egg"] = None
        st["events"] = [ev for ev in self.events if i in ev["who"]][-60:]
        ex = k["explored"]
        st["resources"] = [r for r in st["resources"] if (r["x"], r["y"]) in ex]
        st["farms"] = [p for p in st["farms"] if tuple(p) in ex]
        st["ruins"] = [p for p in st["ruins"] if tuple(p) in ex]
        st["camps"] = [c2 for c2 in st["camps"] if (c2["x"], c2["y"]) in ex]
        st["sites"] = [s2 for s2 in st["sites"] if (s2["x"], s2["y"]) in ex]
        st["huts"] = [h for h in st["huts"] if (h["x"], h["y"]) in ex]
        st["harbours"] = [h for h in st["harbours"] if (h["x"], h["y"]) in ex]
        if st.get("altar") and (st["altar"]["x"], st["altar"]["y"]) not in ex:
            st["altar"] = None
        st["relics"] = self.relics_public(i)
        st["food"] = [f if n == i else None for n, f in enumerate(st["food"])]
        st["missions"] = [m if n == i else ({"done": m["done"]} if m else None) for n, m in enumerate(st["missions"])]
        st["quest"] = self.quest_public(i)
        st["caps"] = [c if n == i else None for n, c in enumerate(st["caps"])]
        for n, kk in enumerate(st["kingdoms"]):
            if n != i:
                kk.update(stars=None, units=None, thoughts="", notes="", score=None, res=None)
        dp = st.get("diplomacy") or {}
        if dp.get("loyalty"):
            dp["loyalty"] = [v if (n == i or self.overlord[n] == i) else None for n, v in enumerate(dp["loyalty"])]
        # orders the human can give right now
        me = dict(idx=i, name=k["name"], stars=k["stars"], income=self.income(i), food=self.food(i), farm_cost=FARM_COST,
                  units_n=self.army_n(i), cap=self.unit_cap(i),
                  my_turn=self.waiting_for == i, inbox=k.get("turn_inbox", []),
                  costs=dict(wall=WALL_COST, tower=TOWER_COST, wonder=wonder_terms(self.cfg)["cost"],
                             **{t: UNIT_TYPES[t]["cost"] for t in self.trainable_for(i)}),
                  res=dict(k["res"]), tech=dict(k["tech"]), researched_today=k.get("research_day") == self.day,
                  research=[dict(key=b, name=T["name"], level=k["tech"][b], tiers=T["tiers"], gives=T["gives"],
                                 cost=(lambda rc: dict(stars=rc[0], **rc[1]) if rc else None)(self.research_cost(i, b)),
                                 block=self.research_block(i, b)) for b, T in TECH.items()],
                  train_block={t: self.train_block(i, t) for t in self.trainable_for(i)},
                  hero=dict(name=self.hero_name(i), ready=self.hero_ready(i), alive=bool(self.hero_unit(i)),
                            back=k.get("hero_back")) if k["civ"] in CIV_HEROES else None,
                  trainable=self.trainable_for(i), special=unique_of(self.kingdoms[i]["civ"]),
                  wonders_on=bool(self.cfg.get("win_wonder")),
                  others=[kk["name"] for kk in self.kingdoms if kk["idx"] != i and kk["alive"] and not self.is_barb(kk["idx"])],
                  status=self.rebellion_status(i) or self.fealty_status_short(i), can_declare=self.overlord[i] is not None,
                  declare_block=self.can_rebel(i) if self.mode == "rebellion" else None)
        units = {}
        for u in self.units_of(i):
            s = dict(UNIT_TYPES[u["type"]], rng=self.rng_of(u))
            here = (u["x"], u["y"])
            moves = [] if (u["moved"] or u["acted"]) else [list(p) for p in self.reachable(u) if p != here]
            boards = [list(p) for p in self.embark_spots(u)] if moves else []
            moves += boards
            att = []
            if not u["acted"] and not (u["moved"] and not self.shoots_after_move(u)) and not s.get("builder"):
                att = [[t["x"], t["y"]] for t in self.units.values() if self.hostile(t["owner"], i)
                       and cheb(here, (t["x"], t["y"])) <= s["rng"]]
                att += [[t["x"], t["y"]] for t in self.towers.values() if self.hostile(t["owner"], i)
                        and cheb(here, (t["x"], t["y"])) <= s["rng"]]
                att += [[c["x"], c["y"]] for c in self.cities if self.hostile(c["owner"], i) and c["wall"] > 0
                        and not self.unit_at((c["x"], c["y"])) and cheb(here, (c["x"], c["y"])) <= s["rng"]]
                att += [list(map(int, k2.split(","))) for k2 in self.live_camps()
                        if cheb(here, tuple(map(int, k2.split(",")))) <= s["rng"]]
            c = self.city_at(here)
            cap = bool(c and c["owner"] != i and (c["owner"] is None or self.hostile(c["owner"], i))
                       and c["wall"] <= 0 and not u["moved"] and not u["acted"] and not s.get("builder"))
            flank = {f"{a[0]},{a[1]}": int(self.flank_bonus(i, a, u["id"]) * 100) for a in att}
            fc = {}
            for a in att:
                tu = self.unit_at(tuple(a))
                if tu and tu["owner"] != i:
                    fc[f"{a[0]},{a[1]}"] = self.forecast(u, tu)
            route = {}
            if moves and not self.afloat(u) and not s.get("naval"):
                used, par = self._land_search(u)
                route = {f"{p[0]},{p[1]}": [par[p][0], par[p][1], round(used[p], 1)] for p in par if par[p] is not None}
            units[u["id"]] = dict(moves=moves, attacks=att, flank=flank, capture=cap, moved=u["moved"], acted=u["acted"],
                                  forecast=fc, route=route, mv=self.move_of(u),
                                  move_or_shoot=not self.shoots_after_move(u),
                                  atk=round(self.atk_of(u), 2), df=round(self.df_of(u), 2),
                                  move=self.move_of(u), rng=s["rng"], name=u.get("name", ""),
                                  claim=bool(self.relics_awake and self.relic_at(here) and self.can_claim(u)
                                             and not u.get("relic") and not u["moved"] and not u["acted"]),
                                  can_claim=self.can_claim(u),
                                  sacrifice=bool(getattr(self, "altar", None) and not self.altar["risen"] and not u["acted"]
                                                 and cheb(here, (self.altar["x"], self.altar["y"])) <= 1 and not u.get("hero")
                                                 and not s.get("naval") and not s.get("builder")),
                                  heals=[[o["x"], o["y"]] for o in self.units.values() if s.get("healer") and not u["acted"]
                                         and o["owner"] == i and o["id"] != u["id"] and cheb((o["x"], o["y"]), here) <= 1
                                         and o["hp"] < UNIT_TYPES[o["type"]]["hp"]],
                                  camps=[dict(x=q[0], y=q[1], kind=self.sites[q]["kind"], cost=SITES[self.sites[q]["kind"]]["cost"])
                                         for q in sorted(self.sites) if s.get("builder") and cheb(q, here) <= 1
                                         and not self.sites[q]["camp"] and not self.sites[q].get("build")
                                         and self.site_city(q) is None], boards=boards,
                                  boarding=[dict(x=t["x"], y=t["y"], odds=round(self.board_odds(u, t) * 100))
                                            for t in self.boarding_targets(u)])
        for sh in self.units_of(i):   # troops aboard warships can only land, on free land next to the ship
            for c in sh.get("cargo") or ():
                units[c["id"]] = dict(moves=[list(p) for p in self.landing_spots(c, sh)], attacks=[], flank={}, capture=False,
                                      moved=c["moved"], acted=c["acted"], forecast={}, route={}, mv=1, move_or_shoot=False,
                                      atk=round(self.atk_of(c), 2), df=round(self.df_of(c), 2), move=self.move_of(c),
                                      rng=UNIT_TYPES[c["type"]]["rng"], name=c.get("name", ""), claim=False,
                                      can_claim=False, sacrifice=False, heals=[], camps=[], boards=[], aboard=sh["id"])
        me["units"] = units
        if self.vassals_on():
            for uid, inf in units.items():
                uu = self.units.get(uid)
                if not uu:
                    continue
                if self.rank_of(uu) == 3:
                    inf["grant_block"] = self.grant_block(i, uu)
                    inf["lord"] = True
            names = [kk["name"] for kk in self.kingdoms]
            L = self.overlord[i]
            me["fealty"] = dict(
                overlord=None if L is None else dict(name=names[L], tribute=self.tribute[i], loyalty=self.loyalty[i],
                                                       gifts=[dict(x=c["x"], y=c["y"], name=c["name"]) for c in self.cities_of(i) if c["capital_of"] is None]),
                request=(lambda r: dict(by=names[r["by"]], city=r["city"],
                                        name=(self.city_at(tuple(r["city"])) or {}).get("name", "")) if r else None)(self.revoke_req.get(i)),
                vassals=[dict(idx=v, name=names[v], loyalty=self.loyalty[v], tribute=self.tribute[v], color=self.kingdoms[v]["color"],
                              cities=[dict(x=c["x"], y=c["y"], name=c["name"], seat=c["capital_of"] == v,
                                           block=self.revoke_block(i, c)) for c in self.cities_of(v)]) for v in self.vassals_of(i)],
                war=(lambda w: dict(parent=names[w["parent"]], days_left=max(0, w["since"] + INDEPENDENCE_DAYS - self.day)) if w else None)(self.indep_war.get(i)),
                surrender=[dict(idx=t, name=names[t]) for t in self.surrender_options(i)])
        cities_me = []
        for c in self.cities_of(i):
            p = (c["x"], c["y"])
            spots = [list(q) for q in c["area"] if q != p and self.passable(q, False)
                     and not self.unit_at(q) and not self.tower_at(q)]
            sieged = any(self.hostile(u["owner"], i) and cheb(p, (u["x"], u["y"])) <= 1 for u in self.units.values())
            built = bool(c.get("project"))
            bld = self.builder_on_site(i, c, p)
            cities_me.append(dict(
                x=c["x"], y=c["y"], name=c["name"], capital=c["capital_of"] == i, wall=c["wall"],
                can_train=c.get("trained_day") != self.day and not self.unit_at(p) and len(self.units_of(i)) < self.unit_cap(i)
                and not (sieged and self.cfg.get("siege_blocks_training", SIEGE_BLOCKS_TRAINING)),
                siege_rule=bool(self.cfg.get("siege_blocks_training", SIEGE_BLOCKS_TRAINING)),
                trained=c.get("trained_day") == self.day, occupied=bool(self.unit_at(p)), built=built,
                can_wall=not built and c["wall"] < self.wall_max(i) and not sieged, sieged=sieged, wallmax=self.wall_max(i),
                builder=bool(bld), project=(dict(kind=c["project"]["kind"], at=c["project"]["at"], left=c["project"]["left"],
                                                  total=c["project"]["total"]) if c.get("project") else None),
                hut_spots=[dict(x=q[0], y=q[1], kind=self.hut_kind(q)) for q in c["area"] if not self.hut_spot_ok(i, q)] if not built else [],
                harbour_spots=[list(q) for q in c["area"] if not self.harbour_spot_ok(i, q)] if not built else [],
                harbour=self.harbour_of(c), warship_block=self.train_block(i, "warship", c),
                scout_block=self.train_block(i, "scout_ship", c),
                huts=len(self.huts_in(c)),
                camp_spots=[dict(x=q[0], y=q[1], kind=self.sites[q]["kind"], cost=SITES[self.sites[q]["kind"]]["cost"])
                            for q in self.reach_of(c) if q in self.sites and not self.sites[q]["camp"]] if not built else [],
                wonder=bool(c.get("wonder")),
                train_costs={t: self.train_cost(i, t, c) for t in self.trainable_for(i)},
                can_wonder=bool(self.cfg.get("win_wonder")) and c["capital_of"] == i and not c.get("wonder") and not built,
                towers=len(self.towers_in(c)),
                tower_spots=[q for q in spots if tuple(q) not in self.farms and tuple(q) not in self.resources and tuple(q) not in self.sites
                             and tuple(q) not in self.huts]
                if (not built and len(self.towers_in(c)) < MAX_TOWERS_PER_CITY) else [],
                harvest=[dict(x=q[0], y=q[1], kind=self.resources[q]["kind"], cost=RESOURCES[self.resources[q]["kind"]]["cost"])
                         for q in self.reach_of(c) if q in self.resources and not self.resources[q]["done"]] if not built else [],
                farm_spots=[list(q) for q in self.reach_of(c) if q != p and self.terrain[q[1]][q[0]] == PLAINS
                            and q not in self.farms and q not in self.resources and q not in self.sites and q not in self.huts
                            and not self.tower_at(q)] if not built else [],
                food=sum((RESOURCES[self.resources[q]["kind"]]["food"] if q in self.resources and self.resources[q]["done"] else 0)
                         + (self.farm_food(i) if q in self.farms else 0) for q in self.reach_of(c))
                + sum(self.hut_food(q) for q in self.huts_in(c))))
        me["cities"] = cities_me
        me["farm_food"] = self.farm_food(i)
        me["camp_costs"] = {kk2: v["cost"] for kk2, v in SITES.items()}
        me["hut_cost"] = HUT_COST
        me["harbour_cost"] = HARBOUR_COST
        me["warship_wood"] = WARSHIP_WOOD
        me["sailing"] = bool(k["tech"].get("sailing"))
        tb = self.treaty_block(i, (i + 1) % len(self.kingdoms))
        me["team"] = self.team[i] if self.teams_on() else None
        me["diplomacy"] = None if self.mode == "rebellion" or self.overlord[i] is not None or self.teams_on() else [
            dict(idx=j, name=self.kingdoms[j]["name"], color=self.kingdoms[j]["color"],
                 peace=(self.treaties.get(self.treaty_key(i, j)) or {}).get("since"),
                 offered=(i, j) in self.offers, offer_in=(j, i) in self.offers,
                 oath=self.oathbreaker.get(j, -1) >= self.day, mood=self.mood(j, i),
                 talk=[dict(day=m["day"], mine=m["frm"] == i, text=m["text"], deal=m.get("deal"), result=m.get("result"))
                       for m in self.chat_of(i, j)[-24:]],
                 ai=self.kingdoms[j]["cfg"].get("provider") in ("anthropic", "openai"),
                 talkable=self.kingdoms[j]["cfg"].get("provider") != "human" and not self.is_barb(j),
                 leader=self.ruler_name(j),
                 civ=self.kingdoms[j]["civ"],
                 demand=(lambda dd: dict(stars=dd["stars"], city=(self.city_at(tuple(dd["city"])) or {}).get("name"), left=dd["until"] - self.day)
                         if dd else None)(getattr(self, "demands", {}).get((j, i))))
            for j in range(len(self.kingdoms)) if j != i and self.kingdoms[j]["alive"] and not self.is_barb(j)
            and self.overlord[j] is None]
        me["oathbreaker"] = self.oathbreaker.get(i) if self.oathbreaker.get(i, -1) >= self.day else None
        st["me"] = me
        return st

    def eco_text(self, i):
        k = self.kingdoms[i]
        r = k["res"]
        lines = [f"Stockpile: wood {r['wood']}, stone {r['stone']}, iron {r['iron']}."]
        camps = [f"{SITES[s['kind']]['name']} [{p[0]},{p[1]}]" for p, s in sorted(self.sites.items()) if s["owner"] == i and s["camp"]]
        lines.append("Your camps (1 a day each): " + (", ".join(camps) if camps else "none - put Builders on lumber, quarry and iron sites"))
        wild = [f"{s['kind']} [{p[0]},{p[1]}]" + (f" (camp of {self.kingdoms[s['owner']]['name']} - stand on it to take it)" if s["camp"] and s["owner"] not in (None, i)
                                                   else " (unclaimed camp - stand on it)" if s["camp"] and s["owner"] is None else "")
                for p, s in sorted(self.sites.items()) if p in k["explored"] and self.site_city(p) is None and s["owner"] != i]
        if wild:
            lines.append("Sites out in the wild you know: " + ", ".join(wild[:14]))
        res = []
        for b, T in TECH.items():
            lv = k["tech"][b]
            rc = self.research_cost(i, b)
            res.append(f"{b}: {T['tiers'][lv]}" + (f" -> {T['tiers'][lv + 1]} costs {rc[0]} stars + " + " + ".join(f"{n} {x}" for x, n in rc[1].items())
                                                   if rc else " (done)"))
        lines.append("Research (" + ("done for today" if k.get("research_day") == self.day else "one a day") + "): " + "; ".join(res))
        if k["civ"] in CIV_HEROES:
            hu = self.hero_unit(i)
            lines.append(f"Your named Hero {self.hero_name(i)}: " + (("full power" if self.hero_ready(i) else "half strength until your first secret mission is done")
                                                                    if hu else f"fallen - returns to your capital on day {k.get('hero_back')}"))
        rel = self.relics_public(i)
        if rel:
            if self.relics_awake:
                lines.append("RELICS (awake): " + "; ".join(
                    f"{d['name']} ({d['gives']}) " + (f"at [{d['x']},{d['y']}]" if d["carrier"] is None else
                                                      f"carried by {self.kingdoms[d['owner']]['name'] if d.get('owner') is not None else '?'}"
                                                      + (f" at [{d['x']},{d['y']}]" if d["x"] is not None else ""))
                    for d in rel))
            else:
                lines.append(f"Sleeping relics you have seen (they wake on day {self.relic_day}): " + "; ".join(f"{d['name']} at [{d['x']},{d['y']}]" for d in rel))
        return "\n".join(lines)

    def victory_text(self, i):
        names = [kk["name"] for kk in self.kingdoms]
        lines = []
        for v in self.victory_watch():
            who = "YOU" if v["kingdom"] == i else names[v["kingdom"]]
            if v["kind"] == "domination":
                lines.append(f"  {who} hold {v['share']}% of cities - wins by domination in {v['days_left']} days")
            elif v["kind"] == "independence":
                lines.append(f"  {who} hold more cities than the empire - wins independence in {v['days_left']} days")
            else:
                lines.append(f"  {who} built a WONDER at {v['at']} - wins in {v['days_left']} days unless that capital falls")
        mine = self.domination_share(i)
        if self.cfg.get("win_domination") and self.mode != "rebellion":
            lines.append(f"  You hold {mine:.0f}% of all cities (domination needs {self.cfg['domination_share']}%)")
        return "\n".join(lines) if lines else "  nobody is close to winning yet"

    def prompt_for(self, i):
        """Build the text a kingdom's commander sees (fog of war applies)."""
        k = self.kingdoms[i]
        vis = self._update_knowledge(k)
        names = [kk["name"] for kk in self.kingdoms]
        # Big maps: show only a window around this kingdom's Ironlings and cities (keeps AI prompts small)
        W = 32
        x0, y0, x1, y1 = 0, 0, self.N - 1, self.N - 1
        if self.N > W:
            pts = [(u["x"], u["y"]) for u in self.units_of(i)] + [(c["x"], c["y"]) for c in self.cities_of(i)]
            if pts:
                cx = sum(p[0] for p in pts) // len(pts)
                cy = sum(p[1] for p in pts) // len(pts)
            else:
                cx = cy = self.N // 2
            x0 = max(0, min(self.N - W, cx - W // 2))
            y0 = max(0, min(self.N - W, cy - W // 2))
            x1, y1 = x0 + W - 1, y0 + W - 1
        rows = []
        for y in range(y0, y1 + 1):
            r = []
            for x in range(x0, x1 + 1):
                r.append(self.terrain[y][x] if (x, y) in k["explored"] else "?")
            rows.append(f"{y:2d} " + "".join(r))
        header = "   " + "".join(str(x % 10) for x in range(x0, x1 + 1))
        if (x0, y0, x1, y1) != (0, 0, self.N - 1, self.N - 1):
            header = (f"   (map is {self.N}x{self.N}; showing x {x0}-{x1}, y {y0}-{y1} around your kingdom - "
                      f"cities and Ironlings outside it are still listed below)\n" + header)
        my_units = []
        for u in self.units_of(i):
            s = UNIT_TYPES[u["type"]]
            reach = sorted(self.reachable(u))
            tag = ("YOUR NAMED HERO" + (" - half strength until your first secret mission is done" if self._weak(u) else ", full power")
                   if u.get("hero") else RANKS[self.rank_of(u)][0] if self.rank_of(u) else "")
            line = (f"  #{u['id']} {u['type']} {u.get('name', '')}{' (' + tag + ')' if tag else ''} at [{u['x']},{u['y']}] hp {u['hp']}/{s['hp']} "
                    f"(atk {self.atk_of(u):g} def {self.df_of(u):g} move {self.move_of(u)} range {self.rng_of(u)}"
                    + (", move OR shoot" if not self.shoots_after_move(u) else "")
                    + (", BUILDER: can't fight or capture" if s.get("builder") else "") + ")")
            if u.get("relic"):
                line += f" CARRIES {RELICS[u['relic']]['name'].upper()} ({RELICS[u['relic']]['gives']})"
            if self.hold_of(u):
                cg = u.get("cargo") or []
                line += f"\n     ABOARD ({len(cg)}/{self.hold_of(u)}): " + (", ".join(
                    f"#{c['id']} {c['type']} hp {c['hp']}" + (" (boarded this turn)" if c["moved"] else "") for c in cg) or "empty")
                if cg:
                    line += "; can land on " + str([list(p) for p in self.landing_spots(cg[0], u)][:6])
            emb = self.embark_spots(u) if not s.get("naval") else []
            if emb:
                line += f"\n     can BOARD your warship at {[list(p) for p in emb]} (move onto it)"
            if self.relics_awake and self.relic_at((u["x"], u["y"])) and self.can_claim(u) and not u.get("relic"):
                line += f"\n     STANDING ON {RELICS[self.relic_at((u['x'], u['y']))]['name'].upper()}: order 'claim' (no move this turn)"
            if s.get("builder"):
                near = [q for q in sorted(self.sites) if cheb(q, (u["x"], u["y"])) <= 1 and not self.sites[q]["camp"]
                        and not self.sites[q].get("build") and self.site_city(q) is None]
                if near:
                    line += "\n     can start a camp here: " + " ".join(
                        f"{self.sites[q]['kind']} [{q[0]},{q[1]}] ({SITES[self.sites[q]['kind']]['cost']} stars)" for q in near)
            if self.egg and self.egg["carrier"] == u["id"]:
                line += " CARRYING THE DRAGON EGG"
            if self.afloat(u):
                line += " IN A BOAT (sails 3, defends x0.6, can step ashore)"
            line += f"\n     can move to: {' '.join(f'[{p[0]},{p[1]}]' for p in reach if p != (u['x'], u['y']))}"
            targets = [t for t in self.units.values() if self.hostile(t["owner"], i) and
                       cheb((u["x"], u["y"]), (t["x"], t["y"])) <= s["rng"]]
            here = (u["x"], u["y"])
            structs = [f"[{t['x']},{t['y']}] (tower)" for t in self.towers.values()
                       if self.hostile(t["owner"], i) and cheb(here, (t["x"], t["y"])) <= s["rng"]]
            structs += [f"[{k2}] ({'grave' if self.zombie_mode() else 'barbarian camp'})" for k2 in self.live_camps() if cheb(here, tuple(map(int, k2.split(",")))) <= s["rng"]]
            structs += [f"[{c['x']},{c['y']}] (walls)" for c in self.cities
                        if self.hostile(c["owner"], i) and c["wall"] > 0 and not self.unit_at((c["x"], c["y"]))
                        and cheb(here, (c["x"], c["y"])) <= s["rng"]]
            if targets or structs:
                line += "\n     can attack now: " + " ".join([f"[{t['x']},{t['y']}]" for t in targets] + structs)
            c = self.city_at((u["x"], u["y"]))
            if c and c["owner"] != i and (c["owner"] is None or self.hostile(c["owner"], i)):
                line += "\n     STANDING ON A CITY YOU DON'T OWN: can 'capture' it (if it doesn't move first)"
            my_units.append(line)
        enemies = [f"  {names[u['owner']]} {u['type']}#{u['id']} at [{u['x']},{u['y']}] hp {u['hp']}/{UNIT_TYPES[u['type']]['hp']}"
                   + ("" if self.hostile(u["owner"], i) else " (AT PEACE - cannot attack)")
                   for u in self.units.values() if u["owner"] != i and (u["x"], u["y"]) in vis]
        enemies += [f"  {names[t['owner']]} TOWER at [{t['x']},{t['y']}] hp {t['hp']}/{TOWER_HP} (shoots range {TOWER_RANGE})"
                    for t in self.towers.values() if t["owner"] != i and (t["x"], t["y"]) in vis]
        my_cities = []
        for c in self.cities_of(i):
            spots = [p for p in c["area"] if p != (c["x"], c["y"]) and self.passable(p, False)
                     and not self.unit_at(p) and not self.tower_at(p)]
            tw = self.towers_in(c)
            pr = c.get("project")
            line = (f"  [{c['x']},{c['y']}] {c['name']}{' (CAPITAL)' if c['capital_of'] == i else ''}: "
                    f"walls {c['wall']}/{self.wall_max(i)}, towers {len(tw)}/{MAX_TOWERS_PER_CITY}"
                    + (f", BUILDING {pr['kind']} at {pr['at']} ({pr['left']} days of work left)" if pr else "")
                    + (", a Builder is here" if self.builder_on_site(i, c, (c["x"], c["y"])) else ", NO BUILDER HERE")
                    + (", HAS YOUR WONDER" if c.get("wonder") else "")
                    + (" at " + " ".join("[%d,%d]" % (t["x"], t["y"]) for t in tw) if tw else "")
                    + ("; city tile occupied (cannot train)" if self.unit_at((c['x'], c['y'])) else ""))
            if len(tw) < MAX_TOWERS_PER_CITY and spots:
                line += f"\n     free tower spots: {' '.join(f'[{p[0]},{p[1]}]' for p in spots)}"
            hv = [q for q in self.reach_of(c) if q in self.resources and not self.resources[q]["done"]]
            if hv:
                line += "\n     can harvest: " + " ".join(f"{self.resources[q]['kind']} [{q[0]},{q[1]}] ({RESOURCES[self.resources[q]['kind']]['cost']} stars)" for q in hv)
            fs = [q for q in self.reach_of(c) if q != (c["x"], c["y"]) and self.terrain[q[1]][q[0]] == PLAINS
                  and q not in self.farms and q not in self.resources and q not in self.sites and not self.tower_at(q)]
            hb = self.harbour_of(c)
            if hb:
                line += f"\n     HARBOUR at [{hb[0]},{hb[1]}]: troops standing on it can board boats; this city trains warships"
            elif k["tech"].get("sailing"):
                hps = [q for q in c["area"] if not self.harbour_spot_ok(i, q)]
                if hps:
                    line += f"\n     harbour spots ({HARBOUR_COST} stars): " + " ".join(f"[{q[0]},{q[1]}]" for q in hps)
            hs = [q for q in c["area"] if not self.hut_spot_ok(i, q) and self.hut_kind(q) != "dry"]
            if hs:
                line += f"\n     fishing hut spots ({HUT_COST} stars): " + " ".join(f"[{q[0]},{q[1]}] ({self.hut_kind(q)})" for q in hs[:6])
            if self.huts_in(c):
                line += "\n     your fishing huts: " + " ".join(f"[{q[0]},{q[1]}] ({self.hut_kind(q)}, +{self.hut_food(q)} food today)" for q in self.huts_in(c))
            cs = [q for q in self.reach_of(c) if q in self.sites and not self.sites[q]["camp"]]
            if cs:
                line += "\n     camp sites: " + " ".join(f"{self.sites[q]['kind']} [{q[0]},{q[1]}] ({SITES[self.sites[q]['kind']]['cost']} stars)" for q in cs)
            if fs:
                line += f"\n     farm spots ({FARM_COST} stars, +{self.farm_food(i)} food): " + " ".join(f"[{q[0]},{q[1]}]" for q in fs)
            my_cities.append(line)
        cities = []
        for (x, y), kc in sorted(k["known_cities"].items()):
            own = "YOURS" if kc["owner"] == i else (names[kc["owner"]] + ("" if self.hostile(kc["owner"], i) else " (at peace)")
                                                    if kc["owner"] is not None else "neutral")
            cap = f" (capital of {names[kc['capital_of']]})" if kc["capital_of"] is not None else ""
            seen = "" if (x, y) in vis else f" [last seen day {kc['seen']}]"
            defs = ""
            if kc["owner"] != i and (kc.get("wall") or kc.get("towers")):
                defs = f" walls {kc.get('wall', 0)}, towers {kc.get('towers', 0)}"
            cities.append(f"  [{x},{y}] {kc['name']}{cap}: {own}{defs}{seen}")
        egg = "Not yet appeared (appears on day %s near the island centre)." % self.cfg["egg_day"]
        if not self.cfg.get("eggs"):
            egg = None
        if self.egg:
            e = self.egg
            if e["hatched"]:
                egg = "Already hatched."
            elif e["nest_owner"] is not None:
                egg = (f"Nesting in the capital of {names[e['nest_owner']]} at [{e['x']},{e['y']}], "
                       f"{e['nest_days']}/{self.cfg['hatch_days']} days. Capture that capital to seize it!")
            elif e["carrier"] is not None:
                cu = self.units.get(e["carrier"])
                if cu and ((e["x"], e["y"]) in vis or cu["owner"] == i):
                    egg = f"Carried by {names[cu['owner']]} unit #{cu['id']} at [{e['x']},{e['y']}]."
                else:
                    egg = "Being carried by someone, location unknown to you."
            else:
                egg = f"Lying free at [{e['x']},{e['y']}]. Move a unit onto it to pick it up."
        recent = [ev["text"] for ev in self.events if ev["day"] >= self.day - 1 and i in ev["who"]][-15:]
        inbox = k["inbox"][-10:]
        k["inbox"] = []
        others = [f"{kk['name']} ({'alive' if kk['alive'] else 'fallen'})" for kk in self.kingdoms if kk["idx"] != i]
        cap = self.capital_of(i)
        civ = CIVS[k["civ"]]
        return f"""DAY {self.day} of at most {self.cfg['max_days']}. You are {self.hero(i)}, ruler of {self.people(i) if self.people(i).lower().startswith('the ') else 'the ' + self.people(i)} (kingdom name: {k['name']}).
Your capital's special bonus: {civ['bonus']}.
""" + (lambda sp: f"Your SPECIAL TROOP (only you can train it, in any city): {sp} {UNIQUE_UNITS[sp]['cost']} stars - "
       f"{UNIQUE_UNITS[sp]['name']}, hp{UNIQUE_UNITS[sp]['hp']} atk{UNIQUE_UNITS[sp]['atk']} def{UNIQUE_UNITS[sp]['df']} "
       f"move{UNIQUE_UNITS[sp]['move']} range{UNIQUE_UNITS[sp]['rng']}: {UNIQUE_UNITS[sp]['desc']}. Special troops never gain ranks.\n"
       if sp else "")(unique_of(k["civ"])) + f"""
""" + (f"DIPLOMACY: {self.rebellion_status(i)}\n" if self.rebellion_status(i) else "") + (
            f"TREATIES: {self.treaty_text(i)}\n" if self.treaty_text(i) and not self.teams_on() else "") + (
            f"TEAMS: you are on {self.team_name(self.team[i])} with " + (", ".join(self.kingdoms[j]["name"] for j in self.mates(i) if j != i) or "nobody")
            + ". Team-mates can't attack each other and share what they see. Your team wins together: by holding "
            f"{max(TEAM_DOMINATION, int(self.cfg['domination_share']))}% of all cities for {self.cfg['domination_days']} days, with a "
            "team-mate's wonder, or when the other team is gone. Help your team-mates: attack the same enemy.\n" if self.teams_on() else "") + (
            "MAP: The Isles - a DEATH MATCH: no wonders and no domination, only conquest. Every kingdom has its own island and the "
            "villages sit on islands of their own. You start with Sailing and a harbour: troops board boats from any shore tile of a "
            "city that has your harbour. Boats are your only way to anyone else - use them.\n" if self.map_type == "isles" else
            "MAP: Pangaea Rising - you start on islands (with Sailing and a harbour), but land bridges rise from the sea on day "
            f"{BRIDGE_DAYS[0]} and day {BRIDGE_DAYS[1]}.\n" if self.map_type == "pangaea" else
            "MAP: Two Shores - two lands split by a strait; cross at the fords (rivers) or by boat - landing behind the enemy by sea "
            "is often faster than queueing at a ford.\n" if self.map_type == "two_shores" else
            f"MAP: King of the Hill - the neutral Holy City in the middle pays +{HOLY_INCOME} stars a day and counts as {HOLY_WEIGHT} cities "
            f"towards domination. Hold it {HILL_DAYS} days in a row to WIN. No wonders on this map.\n" if self.map_type == "king_hill" else
            f"MAP: Frozen North - every {WINTER_EVERY} days a {WINTER_LENGTH}-day winter: Ironlings move 1 less and only heal in their "
            "own cities. The rivers and lakes are FROZEN (ICE tiles): you can walk on ice, and each step onto ice uses only half "
            f"a move, so troops slide much further - but crossing ice costs {ICE_DAMAGE} health (it never kills). Ships can't sail on ice."
            + (" IT IS WINTER NOW." if self.winter() else "") + "\n" if self.map_type == "frozen" else
            "MAP: Highlands - mountain ranges with passes: hold the passes.\n" if self.map_type == "highlands" else
            "MAP: River Delta - rivers everywhere (stepping into one ends the move - sailing round is often faster); lots of fish.\n" if self.map_type == "delta" else "") + (
            f"VASSALS & OVERLORDS: {self.fealty_status(i)}\n" if self.fealty_status(i) else "") + (
            f"SEASON: {SEASON_NOTE[self.season()]} ({SEASON_LENGTH - self.day % SEASON_LENGTH} days left; seasons go spring, summer, autumn, winter)\n"
            if self.season() else "") + f"""Other kingdoms: {', '.join(others)}.
Stars: {k['stars']} (income {self.income(i)}/day). Food: {self.food(i)}. Units: {len(self.units_of(i))}/{self.unit_cap(i)} (troop limit = 4 + 2 per city + food, hard limit {self.army_cap()}).
""" + self.eco_text(i) + f"""
Your capital: {'[%d,%d]' % (cap['x'], cap['y']) if cap and cap['owner'] == i else 'LOST'}

MAP (x across, y down; ~ water, . plains, f forest, ^ mountain, r river - can be crossed but stops movement, i ice - walkable, half a move per step, costs 1 health to cross, f costs 2 moves, ? unexplored):
{header}
""" + "\n".join(rows) + f"""

YOUR UNITS:
""" + ("\n".join(my_units) or "  none") + """

YOUR CITIES (each has a 3x3 city area around it):
""" + ("\n".join(my_cities) or "  none") + """

ENEMY UNITS AND TOWERS YOU CAN SEE:
""" + ("\n".join(enemies) or "  none") + """

""" + ("GRAVES YOU KNOW: " if self.zombie_mode() else "BARBARIAN CAMPS YOU KNOW: ") + (" ".join(
            f"[{k2}] " + (f"sealed for {c2['sealed'] - self.day} more days" if not self.grave_open(k2) and c2.get("grave")
                          else f"hp {c2['hp']}/{ZOMBIE_GRAVE_HP if c2.get('grave') else CAMP_HP}")
            for k2, c2 in self.camps.items() if tuple(map(int, k2.split(","))) in k["explored"]) or "none") + """
""" + (f"WORLD EVENT: {self.event_public()['text']} ({self.event_public()['days_left']} days left)\n" if self.event_public() else "") + """RUINS YOU KNOW (unexplored): """ + (" ".join(f"[{q[0]},{q[1]}]" for q in sorted(self.ruins) if q in k["explored"]) or "none") + """

CITIES YOU KNOW:
""" + ("\n".join(cities) or "  none") + f"""

""" + self.deep_text(i) + (self.zombie_text() + "\n\n" if self.zombie_mode() else "") + (f"DRAGON EGG: {egg}\n\n" if egg else "") + (f"QUESTS:\n{self.quest_text(i)}\n\n" if self.cfg.get("quests", True) else "") + f"""VICTORY WATCH (public):
""" + self.victory_text(i) + f"""

RECENT EVENTS:
""" + ("\n".join("  " + r for r in recent) or "  none") + """

MESSAGES RECEIVED:
""" + ("\n".join(f"  from {m['from']}: {m['text']}" for m in inbox) or "  none") + f"""

YOUR PRIVATE NOTES FROM LAST TURN:
  {k['notes'] or '(empty)'}

Give your orders for today as JSON."""


_SYSTEM_PROMPT = """You command one kingdom of little round creatures called Ironlings in IRON FEUD, a turn-based strategy game on a small island (Polytopia-like). Several kingdoms, each run by a different AI, fight until one remains or the day limit is reached.

RULES
- Grid coordinates are [x,y]. Distance is Chebyshev (diagonals count as 1). Units cannot enter water or mountains (dragons fly). Entering a river (r) ends a ground unit's move. FORESTS are slow: each forest tile costs 2 moves and a unit starting in a forest has 1 move less (any unit can always take one step), but Ironlings in forest defend x1.3.
- Each unit may: move (to a tile listed under "can move to"), then attack an enemy within range. Or just attack. ARCHERS are the exception: they either move OR shoot in a turn, never both. Or 'capture' a city it is standing on at the start of the turn (no move that turn).
- Attack damage depends on attack vs defence; the defender strikes back if the attacker is within its range. SURROUND to win fights: count the attacker plus each of your other Ironlings standing next to the target - 2 gives +20% attack, 3 or more +40% (also against walls and towers). Defence: garrisoned in your own village or city x{cg} (x{wg} while its walls stand - build walls!), in a forest x{fc}, anywhere else in your own city areas x{hg}. Units heal each day (more in your own cities, less when besieged).
- Stars: capital +3/day, each village +1/day. Train units in your cities (one per city per day, the city tile must be empty):
  builder 2 stars (see BUILDERS), warrior 2 (hp14 atk2 def2 move1 range1 - must be next to its target), archer 3 (hp8 atk2 def1 move2 range3 - move OR shoot),
  defender 4 (hp15 atk1 def3 move1 range1), knight 5 (hp12 atk3 def1 move2 range1),
  horseman 4 (hp14 atk2 def2 move3 range1 - a warrior on a horse: rides far, fights like a warrior).
- CITY AREA: the 3x3 block around each city belongs to it.
  WALLS ({wc} stars, on a city tile): {wh} hp. While walls stand, enemies cannot enter or capture the city, and your units inside get +1.0 defence. Enemies break walls by attacking the city tile when nobody is inside it. Repairing damaged walls costs {wc} again, and is impossible while an enemy unit is next to the city (siege).
  TOWERS ({tc} stars, on a free tile in your city area, max {mt} per city): {th} hp, block the tile, and automatically shoot the weakest enemy within {tr} tiles at the end of your turn. Attack an enemy tower's tile to damage it. Towers change sides when their city is captured.
  RESOURCES: fruit, fish (in water) and ore lie next to some cities. A city can harvest one in the 3x3 block around it, once:
  {"build": "harvest", "at": [x,y]} - fruit costs 2 stars (+1 food), fish 3 (+1 food), ore 4 (+1 star/day).
  FARMS: {"build": "farm", "at": [x,y]} on an open plains tile next to your city, 3 stars, +1 food.
  FISHING HUTS: {"build": "hut", "at": [x,y]} on a shore tile in your city area, 2 stars, max 2 per city. Next to fish: +1 food every day. Next to water without fish: a 50/50 chance of +1 food each day. Away from water: nothing.
  FOOD raises your troop limit: 4 + 2 per city + food, never more than the HARD LIMIT of {acb} + the map size (max {mb} Builders). If you have more Ironlings than the limit, Ironlings away from home lose health every day.
  BUILDERS (2 stars, hp8, can't fight or capture): every build - walls, towers, harvests, farms, camps, the wonder - is a PROJECT that needs one of your Builders standing in that city's 3x3 area (or next to the spot). You pay when it starts; it moves on one day each morning while the Builder is still there with no enemy next to it (harvest/farm/wall/tower 1 day, camp 2, wonder 3). One project per city at a time. Keep Builders safe.
  RESOURCE SITES: lumber (wood), quarries (stone) and iron mines (rare, out in the wild). {"build": "camp", "at": [x,y]} with a Builder there: lumber/quarry 2 stars, mine 4. A camp gives 1 of its resource every day. Camps in a city's area belong to that city; camps in the wild are taken by standing an Ironling on them. A kingdom with harvested ore also gets 1 iron every 3 days; burning a barbarian camp gives 2 iron.
  RESEARCH (one a day, {"research": "weapons"}): weapons wood>stone>iron>steel and armour cloth>leather>chain>plate (+0.5 attack / +0.5 defence for ALL your Ironlings per tier), masonry (stone walls, 24 hp), farming (farms give 2 food), stables (needed for horsemen and knights; each knight also costs 1 iron). Costs are listed under your stockpile: +3 stars per step for every city beyond your third, and half price for a tier another kingdom already knows.
- SEAS: research Sailing, then a Builder can raise a HARBOUR ({"build": "harbour", "at": [x,y]}, 5 stars, a shore tile in your city area, one per city). Any trooper standing on your harbour - or on any shore tile in the area of a city that has your harbour - can sail out onto the water: in a boat it moves 3 tiles over water and may step ashore anywhere, but defends at x0.6. A city with a harbour can train WARSHIPS ({"train": "warship", "city": [x,y]}, 6 stars + 2 wood: hp18 atk3 def2.5, sails 3, shoots 2 tiles, never leaves the water) and SCOUT SHIPS ({"train": "scout_ship", "city": [x,y]}, 4 stars + 1 wood: hp10, no attack, def1, sails 5, sees 4 tiles - chart the sea and find enemy coasts). Warships sink boats full of troops easily, so escort your landings. Small islands out at sea hide ruins with pirate hoards.
  WARSHIPS CARRY TROOPS: a warship holds up to 3 of your Ironlings (a troop boat holds only the one in it). To board, move a troop onto your warship's tile - from next to it, or from anywhere it can walk to beside the ship. Troops aboard are safe unless the ship sinks (then they all drown). Next turn, land one with {"unit": its id, "move": [x,y]} onto free land next to the ship; it may still attack after landing.
  NAVAL WARFARE: a warship's shots can set a ship ablaze (it burns for 2 days, 2 damage a day). A warship with troops aboard can BOARD an enemy ship right next to it: {"unit": warship id, "board": [x,y]} - win and the ship becomes yours, lose and one boarder falls; stronger marines win more often. Merchant ships sail on their own between harbours and bring home stars; sinking or boarding an enemy merchant ship seizes 6 stars of cargo.
  BOATS ARE AN ADVANTAGE: a landing by sea can hit an enemy city from a side with no army, reach far villages and islets faster than walking, and slip past a held ford or pass. If your goal is across water, or an enemy coast is weak, sail.
- KRAKENS: from about day 25 a sea monster may rise in open water (hp30 atk4 def2.5, swims 2). It drags boats and ships under and grabs troops on the shore. Warships shooting from 2 tiles are the safe way to kill it; slaying one pays a bounty of 20+ stars.
- FORTUNES: every week or so a shipwreck, a lost caravan or a buried treasure appears (you're told where). The first Ironling to step on it opens it: usually gold, sometimes nothing, sometimes an ambush. They vanish after 15 days.
- THE DROWNED ALTAR: an old altar on the shore. Stand an ordinary Ironling on or next to it and order {"unit": id, "sacrifice": true}: the Ironling is given to Cthulhu - gone for good. The first kingdom to give 3 wins the IDOL OF CTHULHU (a relic, handed to your nearest Ironling there): sea monsters spare your Ironlings, and every enemy next to its keeper loses 2 health each morning. Only one Idol exists. Costly - only if you have Ironlings to spare.
- MONKS: research Faith (6 stars + 2 stone), then train monks ({"train": "monk", "city": [x,y]}, 4 stars: hp9 atk0.5 def1 move2). A monk can't capture. Order {"unit": monk_id, "heal": [x,y]} on a hurt Ironling of yours next to it: it heals a random 25% to 90% of that Ironling's full health. Keep monks behind the front line.
- TREATIES (Standard mode): {"peace": "Name"} offers peace; they answer {"accept_peace": "Name"} or {"decline_peace": "Name"} within 3 days. At peace you and your vassals can't attack each other or enter each other's cities. A treaty holds at least 10 days; {"war": "Name"} ends it (sooner and you're an OATHBREAKER: 15-star fine, and nobody treats with you for 20 days).
- NAMED HERO: you start with your civilization's Hero (hp20 atk3.5 def3 move2). It fights at HALF strength until you complete your first secret mission, then at full power. If it falls it returns to your capital 15 days later.
- RELICS: legendary items sleep on the map until mid-game, then wake (you'll be told where). Only your named Hero, a Hero (5 victories) or a Lord can claim one: start the turn on it and order {"unit": id, "claim": true}. Excalibur +2 attack, Aegis +2 defence, Golden Fleece full heal daily, Winged Sandals +1 move, Bow of Odysseus +1 range and shoots after moving, Horn of Roland +1 attack to Ironlings next to the carrier, Iron Crown +1 star per city daily (max 6), Kusanagi +1 attack and splash. If the carrier dies the relic drops there.
- RUINS: move an Ironling onto ruins to explore them (once): treasure, recruits, an old map, an ancient weapon (+1 attack), or sometimes a trap.
- RANKS: an Ironling that destroys an enemy Ironling or captures a city earns a victory. 2 victories: VETERAN (+1 attack). 5: HERO (+1 defence too). Keep your veterans alive.
- LORDS & VASSALS (Standard mode): at 8 victories an Ironling becomes a LORD (+1 attack again). Stand a Lord in one of your villages and order {"grant": unit_id}: the village becomes a new vassal kingdom ruled by that Lord - it pays you tribute, is at peace with you and fights your enemies, and its cities count towards your domination. Max 4 vassals. Vassals with low loyalty may break away. A kingdom that lost its capital may {"surrender": "Name"} to become a vassal instead of being wiped out.
- BARBARIANS: wild camps send out raiders that attack everyone and pillage (steal stars from) cities without walls. Attack a camp's tile to damage it (15 hp); burning it gives loot and a victory. Camps block their tile.
- WORLD EVENTS: every couple of weeks something happens to the whole island - a gold rush, a drought (less food), a plague, a festival or a barbarian uprising.
- QUESTS (when listed below): island-wide contests anyone can win for stars - a bounty for the most kills, a lost treasure chest (step on it first), or a hill to hold for several days in a row. You also have a SECRET MISSION only you know; completing it gives stars and a Veteran knight, then you get a new one.
- Lose all your cities and your kingdom falls. Capturing an enemy capital is a huge blow to them.
{victory}{egg}
- You only see near your units and cities. You may send short messages to other kingdoms (alliances, threats, lies - it's war). Keep private notes for your future self; they are all you remember.

RESPOND WITH ONLY ONE JSON OBJECT, no other text:
{
  "thoughts": "short strategic reasoning (max ~80 words)",
  "orders": [
    {"unit": 3, "move": [5,6]},
    {"unit": 3, "attack": [6,6]},
    {"unit": 4, "capture": true},
    {"train": "archer", "city": [2,3]},
    {"build": "wall", "city": [2,3]},
    {"build": "tower", "at": [3,3]},
    {"build": "camp", "at": [4,3]},
    {"research": "weapons"},
    {"unit": 7, "claim": true}
  ],
  "messages": [{"to": "KingdomName", "text": "..."}],
  "notes": "what you want to remember next turn (max ~100 words)"
}
Orders run in the order given. Invalid orders are skipped.""".replace("{wc}", str(WALL_COST)).replace(
    "{wh}", str(WALL_HP)).replace("{tc}", str(TOWER_COST)).replace("{mt}", str(MAX_TOWERS_PER_CITY)).replace(
    "{th}", str(TOWER_HP)).replace("{tr}", str(TOWER_RANGE)).replace(
    "{acb}", str(ARMY_CAP_BASE)).replace("{mb}", str(MAX_BUILDERS))


def system_prompt(cfg):
    ways = ["CONQUEST: be the last kingdom standing"]
    if cfg.get("win_domination"):
        ways.append(f"DOMINATION: own at least {cfg['domination_share']}% of all cities for "
                    f"{cfg['domination_days']} days in a row")
    if cfg.get("win_wonder"):
        wt = wonder_terms(cfg)
        ways.append(f"WONDER: build a wonder in your own capital ({wt['cost']} stars + {wt['stone']} stone + {wt['iron']} iron, "
                    f"{wt['build']} days of Builder work, order "
                    f'{{"build": "wonder", "city": [x,y]}}) and keep that capital for {wt["hold"]} days. EVERY kingdom is told the moment '
                    f"you start, all your treaties are torn up and nobody will make peace with you - expect the whole island to come for you; "
                    "if the capital is captured the wonder is destroyed")
    ways.append(f"otherwise, the highest score on day {cfg['max_days']} wins (cities, army, stars, defences)")
    victory = "- WAYS TO WIN: " + "; ".join(ways) + (
        ". Everyone is told when a kingdom is close to winning - stop them!\n")
    egg = ""
    if cfg.get("eggs"):
        egg = ("- DRAGON EGG: appears on a set day near the island centre. A unit that steps on it carries it. If the "
               "carrier dies the egg drops. Carry it into your own capital, then hold that capital for the hatch "
               "period: you get a DRAGON (hp30 atk5 def3 move3 range2, flies).\n")
    extra = ("- A city with an enemy Ironling next to it cannot train units (siege).\n"
             if cfg.get("siege_blocks_training", SIEGE_BLOCKS_TRAINING) else "")
    if cfg.get("mode") == "rebellion":
        victory = ("- REBELLION MODE: one kingdom is the LIEGE LORD of an empire; all others start as its VASSALS, at "
                   "peace with it and with each other, paying tribute every day. Kingdoms at peace cannot attack each "
                   "other, enter each other's cities or capture them. A vassal breaks free with the order "
                   '{"declare": "independence"} - then it is at war with the liege. Other vassals join the rebellion, stay '
                   "neutral or fight for the liege depending on their loyalty. A REBEL WINS by capturing the liege's capital, "
                   f"or by holding more cities than the liege for {cfg.get('rebel_hold_days', 10)} days in a row. A rebel "
                   "whose own capital is captured is crushed and becomes a vassal again (higher tribute). The LIEGE WINS "
                   f"if the empire survives to day {cfg['max_days']}.\n")
    if cfg.get("mode") == "zombie":
        victory = ("- ZOMBIE SIEGE: every living kingdom is on ONE side - you are all allies, at peace, sharing what you see. "
                   f"THE UNDEAD rise in waves every {ZOMBIE_WAVE_EVERY} days from GRAVES and from the wild earth, more each "
                   "wave, and stronger as the days pass: zombies (slow), ghouls (fast, from about day 16) and abominations "
                   "(huge, from about day 45). They never stop coming. The dead OVERRUN any city with no walls and no "
                   "Ironling inside - it becomes empty (neutral) and you must take it back. Attack a grave's tile to SEAL "
                   f"it for {GRAVE_SEALED_DAYS} days (small loot); a new grave opens every {ZOMBIE_GRAVE_EVERY} days. "
                   f"THE LIVING WIN together by SURVIVING to day {cfg['max_days']}; if every living kingdom falls, the dead win. "
                   "Keep walls up, garrison your cities, keep monks healing, and help your allies when the dead swarm them. "
                   "Your score counts for the end screen: kills and cities held.\n")
    return (_SYSTEM_PROMPT.replace("{victory}", extra + victory).replace("{egg}", egg)
            .replace("{cg}", str(CITY_GUARD)).replace("{wg}", str(WALLED_GUARD)).replace("{fc}", str(FOREST_COVER))
            .replace("{hg}", str(HOME_GROUND)))


# --------------------------------------------------------------------------
# AI providers
# --------------------------------------------------------------------------

def http_json(url, payload, headers, timeout):
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json", **headers}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")[:400]
        hint = {401: " (the API key is wrong or missing)", 403: " (the key isn't allowed to use this)",
                404: " (wrong model ID or base URL)", 429: " (rate limit or out of credit)"}.get(e.code, "")
        raise RuntimeError(f"HTTP {e.code}{hint}: {body}")
    except urllib.error.URLError as e:
        raise RuntimeError(f"could not reach {url} - is the address right, and is the server running? ({e.reason})")


def call_model(kcfg, system, user, cfg):
    """Returns (text, in_tokens, out_tokens)."""
    provider = kcfg.get("provider", "bot")
    key = kcfg.get("api_key", "") or os.environ.get(kcfg.get("api_key_env") or "", "")
    timeout = float(cfg["request_timeout_seconds"])
    max_tokens = int(cfg["max_output_tokens"])
    if provider == "anthropic":
        if not key:
            raise RuntimeError(f"no API key (set {kcfg.get('api_key_env')})")
        base = kcfg.get("base_url", "https://api.anthropic.com").rstrip("/")
        r = http_json(base + "/v1/messages", {
            "model": kcfg["model"], "max_tokens": max_tokens, "system": system,
            "messages": [{"role": "user", "content": user}],
        }, {"x-api-key": key, "anthropic-version": "2023-06-01"}, timeout)
        text = "".join(b.get("text", "") for b in r.get("content", []) if b.get("type") == "text")
        us = r.get("usage", {})
        return text, us.get("input_tokens", 0), us.get("output_tokens", 0)
    if provider == "openai":
        base = kcfg.get("base_url", "https://api.openai.com/v1").rstrip("/")
        headers = {"Authorization": f"Bearer {key}"} if key else {}
        payload = {"model": kcfg["model"], "messages": [
            {"role": "system", "content": system}, {"role": "user", "content": user}]}
        # Newer OpenAI models want max_completion_tokens; most compatible servers accept max_tokens.
        payload["max_completion_tokens" if "api.openai.com" in base else "max_tokens"] = max_tokens
        r = http_json(base + "/chat/completions", payload, headers, timeout)
        text = r["choices"][0]["message"].get("content") or ""
        us = r.get("usage", {}) or {}
        return text, us.get("prompt_tokens", 0), us.get("completion_tokens", 0)
    raise RuntimeError(f"unknown provider {provider}")


def parse_orders(text):
    t = text.strip()
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", t)
    a, b = t.find("{"), t.rfind("}")
    if a < 0 or b <= a:
        raise ValueError("no JSON object in reply")
    return json.loads(t[a:b + 1])


# --------------------------------------------------------------------------
# Built-in bot (free, used for 'bot' kingdoms and as fallback)
# --------------------------------------------------------------------------

def bfs_dist(game, target, flying):
    dist = {tuple(target): 0}
    q = deque([tuple(target)])
    while q:
        p = q.popleft()
        for dx, dy in NEIGH8:
            n = (p[0] + dx, p[1] + dy)
            if n not in dist and game.passable(n, flying):
                dist[n] = dist[p] + 1
                q.append(n)
    return dist


def bot_scout(game, i, u, orders, reserved):
    """Scout ships chart the sea: sail towards the nearest unexplored water, away from enemy warships."""
    here, k = (u["x"], u["y"]), game.kingdoms[i]
    reach = [p for p in game.reachable(u) if p not in reserved or p == here]
    unknown = [(x, y) for y in range(game.N) for x in range(game.N) if (x, y) not in k["explored"]]
    danger = [(t["x"], t["y"]) for t in game.units.values() if game.hostile(t["owner"], i)
              and (UNIT_TYPES[t["type"]].get("naval") or t["type"] in ("kraken", "dragon"))]
    def score(p):
        d = min((cheb(p, q) for q in unknown), default=0)
        risk = sum(3 for q in danger if cheb(p, q) <= 2)
        return d + risk + game.rng.random()
    step = min(reach, key=score) if reach else here
    reserved.add(step)
    if step != here:
        orders.append({"unit": u["id"], "move": list(step)})


def bot_warship(game, i, u, orders, reserved):
    """Warships hunt along the coast: shoot what they can, otherwise sail towards the nearest enemy near the water."""
    here = (u["x"], u["y"])
    tb = [t for t in game.boarding_targets(u) if game.board_odds(u, t) >= 0.62]
    if tb:   # marines aboard and a weak enemy ship alongside: storm it
        t = max(tb, key=lambda t: (game.board_odds(u, t), -t["id"]))
        orders.append({"unit": u["id"], "board": [t["x"], t["y"]]})
        reserved.add(here)
        return
    def shot(pos):
        for t in sorted(game.units.values(), key=lambda t: (t["hp"], t["id"])):
            if game.hostile(t["owner"], i) and cheb(pos, (t["x"], t["y"])) <= game.rng_of(u):
                return [t["x"], t["y"]]
        for tw in game.towers.values():
            if game.hostile(tw["owner"], i) and cheb(pos, (tw["x"], tw["y"])) <= game.rng_of(u):
                return [tw["x"], tw["y"]]
        for c in game.cities:
            if game.hostile(c["owner"], i) and c["wall"] > 0 and not game.unit_at((c["x"], c["y"])) \
                    and cheb(pos, (c["x"], c["y"])) <= game.rng_of(u):
                return [c["x"], c["y"]]
        return None
    hit = shot(here)
    if hit:
        orders.append({"unit": u["id"], "attack": hit})
        reserved.add(here)
        return
    targets = [(t["x"], t["y"]) for t in game.units.values() if game.hostile(t["owner"], i)]
    targets += [(c["x"], c["y"]) for c in game.cities if c["owner"] is not None and game.hostile(c["owner"], i)]
    reach = [p for p in game.reachable(u) if p not in reserved or p == here]
    if targets and reach:
        step = min(reach, key=lambda p: (min(cheb(p, q) for q in targets), game.rng.random()))
    else:
        step = here
    reserved.add(step)
    if step != here:
        orders.append({"unit": u["id"], "move": list(step)})
    hit = shot(step)
    if hit:
        orders.append({"unit": u["id"], "attack": hit})


def bot_treaties(game, i, orders):
    rng = game.rng
    tops = [j for j in range(len(game.kingdoms)) if j != i and game.kingdoms[j]["alive"] and not game.is_barb(j)
            and game.overlord[j] is None]
    if not tops:
        return
    leaders = {v["kingdom"] for v in game.victory_watch()} | {game.top(v["kingdom"]) for v in game.victory_watch()}
    leaders.discard(i)
    pw = lambda j: sum(len(game.cities_of(x)) for x in game.bloc(j)) * 3 + sum(len(game.units_of(x)) for x in game.bloc(j))
    me = pw(i)
    tgt = (game.kingdoms[i].get("bot") or {}).get("target")
    tgt_owner = (game.city_at(tuple(tgt)) or {}).get("owner") if tgt else None
    human = lambda j: game.kingdoms[j]["cfg"].get("provider") == "human"
    nm = lambda j: game.kingdoms[j]["name"]
    coalition = bool(leaders) and i not in leaders
    for (a, b) in list(game.offers):
        if b != i:
            continue
        grudge = game.grudge_of(i, a)
        if coalition and a not in leaders:   # a common enemy makes friends of rivals
            ok = grudge < GRUDGE_HOLD * 1.5 and game.oathbreaker.get(a, -1) < game.day and rng.random() < 0.9
        else:
            ok = a not in leaders and a != tgt_owner and game.oathbreaker.get(a, -1) < game.day and grudge < GRUDGE_HOLD and (
                pw(a) >= me * 0.8 or len(tops) >= 3) and rng.random() < 0.8
        orders.insert(0, {"accept_peace" if ok else "decline_peace": nm(a)})
        if human(a) and not ok:
            game.dm(i, a, "Peace? After what you did? Never." if grudge >= GRUDGE_HOLD else
                    "We are not afraid of you. No treaty." if pw(a) < me * 0.8 else "Not now. Perhaps later.")
        elif human(a) and ok and coalition:
            ld = max(leaders, key=pw)
            game.dm(i, a, f"Agreed. {nm(ld)} grows too strong - let us both turn on them.")
    for j in tops:
        key = game.treaty_key(i, j)
        t = game.treaties.get(key)
        if t:
            age = game.day - t["since"]
            if getattr(game, "lesson", None) and (LESSONS.get(game.lesson) or {}).get("treaties"):
                continue   # a story alliance: only the story breaks it
            if j in leaders and (age >= TREATY_MIN_DAYS or rng.random() < 0.5):
                orders.insert(0, {"war": nm(j)})
                if human(j):
                    game.dm(i, j, "You grow too strong. Our treaty is over.")
            elif age >= 25 and pw(j) < me * 0.5 and rng.random() < 0.06:
                orders.insert(0, {"war": nm(j)})
                if human(j):
                    game.dm(i, j, "Your kingdom is weak, and we are hungry. Prepare yourselves.")
    # coalitions: when one kingdom is close to winning, the others band together
    if coalition and game.day % 3 == i % 3 and game.oathbreaker.get(i, -1) < game.day:
        cands = [j for j in tops if j not in leaders and game.treaty_key(i, j) not in game.treaties and (i, j) not in game.offers
                 and game.grudge_of(i, j) < GRUDGE_HOLD * 1.5 and not game.treaty_block(i, j)]
        if cands:
            j = max(cands, key=lambda j: (pw(j), rng.random()))
            orders.insert(0, {"peace": nm(j)})
            ld = max(leaders, key=pw)
            if not getattr(game, "_coal_said", None) or game._coal_said.get((i, j), -99) < game.day - 15:
                game.__dict__.setdefault("_coal_said", {})[(i, j)] = game.day
                game.log(f"🤝 {nm(i)} calls on {nm(j)} to stand together against {nm(ld)}.", range(len(game.kingdoms)))
                if human(j):
                    game.dm(i, j, f"{nm(ld)} will swallow us all. Make peace with us and fight them instead.")
    elif game.day >= 8 and (game.day + i) % 7 == 0 and len(tops) >= 2 and i not in leaders \
            and game.oathbreaker.get(i, -1) < game.day:
        cands = [j for j in tops if game.treaty_key(i, j) not in game.treaties and (i, j) not in game.offers
                 and j not in leaders and j != tgt_owner and game.grudge_of(i, j) < GRUDGE_HOLD]
        peaceful = sum(1 for j in tops if game.treaty_key(i, j) in game.treaties)
        if cands and peaceful < len(tops) - 1:
            j = max(cands, key=lambda j: (pw(j), rng.random()))
            if pw(j) >= me * 0.7:
                orders.insert(0, {"peace": nm(j)})
                if human(j):
                    game.dm(i, j, "Our borders are long and our soldiers are tired. Shall we have peace?")
    # threats: a strong bot with an army at a person's door demands tribute
    if game.mode == "standard" and game.day >= 12 and not game.teams_on():
        dem = game.__dict__.setdefault("demands", {})
        last = game.__dict__.setdefault("last_demand", {})
        mine = game.units_of(i)
        for j in tops:
            if not human(j) or (i, j) in dem or game.treaty_key(i, j) in game.treaties or game.treaty_block(i, j) \
                    or game.day - last.get(f"{i},{j}", -99) < 14 or pw(i) < pw(j) * 1.3 or rng.random() > 0.25:
                continue
            near = [(min(cheb((c["x"], c["y"]), (u["x"], u["y"])) for u in mine), c) for c in game.cities_of(j)] if mine else []
            near = [x for x in near if x[0] <= 4]
            if not near:
                continue
            c = min(near, key=lambda x: x[0])[1]
            stars = max(5, min(30, game.kingdoms[j]["stars"] // 3 + 3))
            dem[(i, j)] = dict(stars=stars, city=[c["x"], c["y"]], until=game.day + DEMAND_DAYS)
            last[f"{i},{j}"] = game.day
            game.dm(i, j, f"Our army stands before {c['name']}. Pay us {stars} stars within {DEMAND_DAYS} days and we will swear "
                          f"a treaty. Refuse, and {c['name']} burns.")
            game.log(f"⚔ {nm(i)} demands {stars} stars of tribute from {nm(j)}, or it will march on {c['name']}!", (i, j))


def bot_orders(game, i):
    """The built-in bot: picks one campaign target, gathers an army near it, then assaults together.
    Defends threatened cities, pulls wounded Ironlings back to heal, builds defences and a wonder when it can."""
    rng = game.rng
    k = game.kingdoms[i]
    vis = game._update_knowledge(k)
    orders, reserved = [], set()
    cap = game.capital_of(i)
    have_cap = bool(cap and cap["owner"] == i)
    home = (cap["x"], cap["y"]) if have_cap else None
    my_cities = game.cities_of(i)
    if not home and my_cities:
        home = (my_cities[0]["x"], my_cities[0]["y"])
    my = game.units_of(i)
    if game.mode == "rebellion" and game.overlord[i] is not None and not game.can_rebel(i):
        # a vassal bot rebels when its loyalty has run out, or when it has grown strong enough to win
        L = game.overlord[i]
        mine, theirs = len(my_cities), max(1, len(game.cities_of(L)))
        no_free = not any(kc["owner"] is None for kc in k["known_cities"].values())
        allies = sum(len(game.cities_of(r)) for r in game.rebels if game.kingdoms[r]["alive"])
        if (game.loyalty[i] <= 20 or (mine + allies) >= theirs * 0.7
                or (no_free and len(my) >= 5 and game.day >= 20 and game.loyalty[i] < 60)
                or (game.rebels and game.loyalty[i] < 45)):
            game.act_declare(i)   # takes effect now, so this turn's plan already treats the liege as an enemy
    if game.mode != "rebellion" and game.overlord[i] is None and not game.is_barb(i) and not game.teams_on():
        bot_treaties(game, i, orders)
    foes = [t for t in game.units.values() if game.hostile(t["owner"], i) and (t["x"], t["y"]) in vis]
    mem = k.setdefault("bot", {"target": None, "since": 0})

    def threat_at(p, r=3):
        return sum(1 for t in foes if cheb(p, (t["x"], t["y"])) <= r)

    # ---- pick (or keep) a campaign target
    leaders = {}
    for v in game.victory_watch():
        if v["kingdom"] != i:
            leaders[v["kingdom"]] = 12 if v["kind"] in ("wonder", "hill") else 9
    wonder_caps = {tuple(v["at"]) for v in game.victory_watch() if v["kind"] in ("wonder", "wonder_build", "hill") and v["kingdom"] != i}
    for v in game.victory_watch():
        if v["kind"] == "wonder_build" and v["kingdom"] != i:
            leaders[v["kingdom"]] = 12   # the whole island turns on a wonder-builder

    def target_cost(p, kc):
        d = cheb(p, home) if home else 0
        s = d + (4 if kc.get("wall", 0) > 0 else 0) + 2 * kc.get("towers", 0)
        if kc["owner"] is None:
            s -= 3
        s -= leaders.get(kc["owner"], 0)
        if p in wonder_caps:
            s -= 30   # a wonder about to win outranks everything else
        if (game.city_at(p) or {}).get("holy"):
            s -= 8    # the Holy City is worth fighting for
        o = kc["owner"]
        if o is not None:
            s -= min(8, game.grudge_of(i, o) / 3)   # old wrongs: a bot goes after those who hurt it
        if game.map_type == "isles" and o is not None and game.day >= 40:   # death match: hunt down the weakest kingdom
            theirs = len(game.cities_of(o))
            if theirs <= 2:
                s -= 10
            if kc.get("capital_of") is not None and len(game.units_of(o)) < len(my) * 0.7:
                s -= 8
        return s

    known = {p: kc for p, kc in k["known_cities"].items() if kc["owner"] != i
             and (kc["owner"] is None or game.hostile(kc["owner"], i))}
    tgt = tuple(mem["target"]) if mem["target"] else None
    if known:
        best = min(known, key=lambda p: target_cost(p, known[p]))
        vowed = mem.get("vow", -1) >= game.day and tgt in known   # it swore to march on this city
        if not vowed and (tgt not in known or target_cost(best, known[best]) < target_cost(tgt, known[tgt]) - 3):
            tgt = best
            mem["since"] = game.day
    else:
        tgt = None
    mem["target"] = list(tgt) if tgt else None

    # ---- roles
    egg = game.egg
    egg_free = egg and not egg["hatched"] and egg["carrier"] is None and egg["nest_owner"] is None
    fighters = [u for u in my if not UNIT_TYPES[u["type"]].get("builder")]
    egg_hunter = min(fighters, key=lambda u: cheb((u["x"], u["y"]), (egg["x"], egg["y"]))) if (egg_free and fighters) else None
    threatened = [c for c in my_cities if threat_at((c["x"], c["y"])) >= 2]
    strike = [u for u in fighters if u["type"] != "defender" and u is not egg_hunter and not game._weak(u)
              and not (egg and egg["carrier"] == u["id"])]
    near_tgt = [u for u in strike if tgt and cheb((u["x"], u["y"]), tgt) <= 4]
    need = 3
    if tgt:
        c_t = game.city_at(tgt)
        need += (2 if c_t and c_t["wall"] > 0 else 0) + (len(game.towers_in(c_t)) if c_t else 0)
        need += min(3, threat_at(tgt, 2))
        need = min(need, max(3, len(strike) * 2 // 3))   # never wait for more than 2/3 of the army
    assault = bool(tgt) and (len(near_tgt) >= need or game.day - mem["since"] > 10
                             or tgt in wonder_caps
                             or (known.get(tgt, {}).get("owner") is None and len(near_tgt) >= 2))

    def best_step(u, goal):
        dist = bfs_dist(game, goal, u["type"] == "dragon")
        reach = [p for p in game.reachable(u) if p not in reserved or p == (u["x"], u["y"])]
        def own_city(p):
            c2 = game.city_at(p)
            return 1 if (c2 and c2["owner"] == i and p != goal) else 0
        return min(reach, key=lambda p: (dist.get(p, 999) + own_city(p), rng.random()))

    def attack_from(u, pos):
        """Best thing to hit from pos: a killable enemy, the weakest enemy, a tower, then walls."""
        s = dict(UNIT_TYPES[u["type"]], rng=game.rng_of(u), atk=game.atk_of(u))
        if UNIT_TYPES[u["type"]].get("builder"):
            return None
        enemies = [t for t in game.units.values() if game.hostile(t["owner"], i) and cheb(pos, (t["x"], t["y"])) <= s["rng"]]
        if enemies:
            t = min(enemies, key=lambda t: (t["hp"] > s["atk"] * 2, t["hp"], game.rng.random()))   # random tie-break: no seat favoured
            return [t["x"], t["y"]]
        tws = [t for t in game.towers.values() if game.hostile(t["owner"], i) and cheb(pos, (t["x"], t["y"])) <= s["rng"]]
        if tws:
            t = min(tws, key=lambda t: t["hp"])
            return [t["x"], t["y"]]
        cps = [tuple(map(int, k2.split(","))) for k2 in game.live_camps()]
        cps = [q for q in cps if cheb(pos, q) <= s["rng"]]
        if cps:
            return list(cps[0])
        walls = [c for c in game.cities if game.hostile(c["owner"], i) and c["wall"] > 0
                 and not game.unit_at((c["x"], c["y"])) and cheb(pos, (c["x"], c["y"])) <= s["rng"]]
        if walls:
            return [walls[0]["x"], walls[0]["y"]]
        return None

    def rally_point():
        if not tgt or not home:
            return home
        dist = bfs_dist(game, tgt, False)
        ring = [p for p, d in dist.items() if d == 3]
        return min(ring, key=lambda p: cheb(p, home)) if ring else tgt

    rally = rally_point() if tgt else None
    # a Lord goes to a safe village far from the capital and is granted it as a vassal house
    lord_goal, granted = {}, set()
    if game.vassals_on() and game.overlord[i] is None and len(game.vassals_of(i)) < MAX_VASSALS and len(my_cities) >= 4:
        for lu in [u for u in my if game.rank_of(u) == 3][:1]:
            if not game.grant_block(i, lu):
                orders.append({"grant": lu["id"]})
                granted.add(lu["id"])
                continue
            vill = [c for c in my_cities if c["capital_of"] is None and threat_at((c["x"], c["y"]), 3) == 0]
            if vill and home:
                c = max(vill, key=lambda c2: cheb((c2["x"], c2["y"]), home))
                lord_goal[lu["id"]] = (c["x"], c["y"])
    # send the nearest spare Ironling to each ruin we know about, and to the quest treasure or hill
    ruin_goal = {}
    taken = set()
    my_boarding = [p for p in sorted(game.area_of) if game.can_board(i, p)]
    if my_boarding and game.map_type == "isles":   # on The Isles, with a harbour, every island counts
        homeland = game.main_land() | {p for p in game.ruins}
    else:
        homeland = game._land_reach(home, False) if home else set()
    comp_key = {}

    def comp(p):
        if not game.passable(p, False):
            return None
        if p not in comp_key:
            s2 = game._land_reach(p, False)
            key = min(s2)
            for q in s2:
                comp_key[q] = key
        return comp_key[p]
    sea_cache = {}

    def sea_dist(ck):
        """Distance over water to the shores of land mass ck."""
        if ck not in sea_cache:
            src = {(q[0] + dx, q[1] + dy) for q, kk in list(comp_key.items()) if kk == ck for dx, dy in NEIGH8}
            src = [w for w in src if game.inb(w) and game.terrain[w[1]][w[0]] == WATER]
            d = {w: 0 for w in src}
            dq = deque(src)
            while dq:
                p = dq.popleft()
                for dx, dy in NEIGH8:
                    n2 = (p[0] + dx, p[1] + dy)
                    if n2 not in d and game.inb(n2) and game.terrain[n2[1]][n2[0]] == WATER:
                        d[n2] = d[p] + 1
                        dq.append(n2)
            sea_cache[ck] = d
        return sea_cache[ck]

    def naval_step(u, goal):
        """Ship a trooper across the sea: walk to a boarding shore, sail towards the goal's island, land on it."""
        here = (u["x"], u["y"])
        gc = comp(goal) if game.passable(goal, False) else None
        if gc is None:
            return None
        reach = [p for p in game.reachable(u) if p not in reserved or p == here]
        if game.afloat(u) or game.can_board(i, here):
            ashore = [p for p in reach if game.terrain[p[1]][p[0]] != WATER and comp(p) == gc]
            if ashore:
                return min(ashore, key=lambda p: (cheb(p, goal), rng.random()))
            sd = sea_dist(gc)
            wet = [p for p in reach if game.terrain[p[1]][p[0]] == WATER and p in sd]
            if wet:
                return min(wet, key=lambda p: (sd[p], cheb(p, goal), rng.random()))
            return None
        mine = [p for p in my_boarding if comp(p) == comp(here) and (not game.unit_at(p) or p == here)]
        if not mine:
            return None
        return best_step(u, min(mine, key=lambda p: (cheb(p, here), p)))

    # ---- sea invasions: gather the army on the shore nearest the target, then sail together
    stage, launch = None, True
    if tgt and home and my_boarding and game.passable(tgt, False) and comp(tgt) is not None and comp(home) is not None \
            and comp(tgt) != comp(home):
        sd_t = sea_dist(comp(tgt))
        shore = [p for p in my_boarding if comp(p) == comp(home)]
        if shore and sd_t:
            stage = min(shore, key=lambda p: (min(sd_t.get((p[0] + dx, p[1] + dy), 999) for dx, dy in NEIGH8), p))
            gathered = [u for u in strike if game.afloat(u) or cheb((u["x"], u["y"]), stage) <= 2]
            need_sea = min(max(5, need), max(3, len(strike) * 3 // 4))
            undefended = (game.city_at(tgt) or {}).get("owner") is None and threat_at(tgt, 2) == 0
            launch = (undefended or len(gathered) >= need_sea or any(game.afloat(u) for u in strike)
                      or game.day - mem["since"] > 16 or tgt in wonder_caps)
    # ---- ferries: warships pick troops up at the staging beach, carry them over and put them ashore by the target
    ferry_done, ferry_boarded = set(), set()
    if stage and tgt:
        gc_t = comp(tgt)
        sd_tgt = sea_dist(gc_t)
        for sh in [u for u in my if u["type"] == "warship" and not u["moved"]]:
            here = (sh["x"], sh["y"])
            cargo = sh.get("cargo") or []
            room = game.hold_of(sh) - len(cargo)
            reach = [p for p in game.reachable(sh) if p not in reserved or p == here]
            if not reach:
                continue
            waiting = [t for t in strike if t["id"] not in ferry_boarded and not game.afloat(t) and not t["moved"]
                       and comp((t["x"], t["y"])) == comp(stage) and cheb((t["x"], t["y"]), stage) <= 4 and game.can_carry(t)]
            loaded = len(cargo) >= game.hold_of(sh) or (cargo and (launch or not waiting))
            tb = [t for t in game.boarding_targets(sh) if game.board_odds(sh, t) >= 0.65]
            if tb:
                t = max(tb, key=lambda t: game.board_odds(sh, t))
                orders.append({"unit": sh["id"], "board": [t["x"], t["y"]]})
                reserved.add(here)
                ferry_done.add(sh["id"])
                continue
            if loaded and sd_tgt:
                step = min(reach, key=lambda p: (sd_tgt.get(p, 99), cheb(p, tgt), rng.random()))
                orders.append({"unit": sh["id"], "move": list(step)})
                reserved.add(step)
                ferry_done.add(sh["id"])
                if sd_tgt.get(step, 99) == 0:   # at the far shore: everyone who has been aboard a night goes ashore
                    spots = [(step[0] + dx, step[1] + dy) for dx, dy in NEIGH8]
                    spots = [q for q in spots if game.inb(q) and game.terrain[q[1]][q[0]] != WATER and game.passable(q, False)
                             and comp(q) == gc_t and not game.unit_at(q) and q not in reserved]
                    for c in [c for c in cargo if not c["moved"]]:
                        if not spots:
                            break
                        q = min(spots, key=lambda q: (cheb(q, tgt), q))
                        spots.remove(q)
                        reserved.add(q)
                        orders.append({"unit": c["id"], "move": list(q)})
                continue
            if room <= 0 or not waiting:
                continue
            # sail to the staging beach and take troops aboard
            dock = [p for p in reach if cheb(p, stage) <= 1] or reach
            step = min(dock, key=lambda p: (cheb(p, stage), -sum(1 for t in waiting if cheb((t["x"], t["y"]), p) <= 2), rng.random()))
            if step != here:
                orders.append({"unit": sh["id"], "move": list(step)})
            reserved.add(step)
            ferry_done.add(sh["id"])
            for t in sorted(waiting, key=lambda t: cheb((t["x"], t["y"]), step)):
                if room <= 0:
                    break
                tp = (t["x"], t["y"])
                tr = game.reachable(t) | {tp}
                if cheb(tp, step) <= 1 or any(cheb(q, step) <= 1 for q in tr if q != step):
                    orders.append({"unit": t["id"], "move": list(step)})
                    ferry_boarded.add(t["id"])
                    room -= 1
    spots = [(p, 8) for p in sorted(game.ruins) if p in k["explored"] and p in homeland]
    spots += [(p, 9) for p in sorted(game.fortunes) if p in k["explored"] and p in homeland]
    alt = getattr(game, "altar", None)
    # a big army with men to spare may buy Cthulhu's favour (three Ironlings for the Idol)
    feed_altar = bool(alt and not alt["risen"] and not game.is_barb(i) and len(my) >= max(14, game.unit_cap(i) - 2)
                      and (alt["offered"].get(str(i), 0) > 0 or (game.rng.random() < 0.3 and game.day >= 30)))
    if feed_altar and (alt["x"], alt["y"]) in k["explored"]:
        spots.append(((alt["x"], alt["y"]), 12))
    qq = game.quest
    if qq and qq.get("at"):
        spots.insert(0, (tuple(qq["at"]), 12))
    for k2 in game.live_camps():   # camps close to our cities are a menace: go and burn them
        q = tuple(map(int, k2.split(",")))
        if q in k["explored"] and any(cheb(q, (c2["x"], c2["y"])) <= 6 for c2 in my_cities):
            spots.append((q, 7))
    for q, reach in spots:
        cands = [u for u in strike if u["id"] not in taken and not (assault and u in near_tgt)
                 and cheb((u["x"], u["y"]), q) <= reach and u["hp"] >= UNIT_TYPES[u["type"]]["hp"] * 0.6]
        if cands:
            u = min(cands, key=lambda u: cheb((u["x"], u["y"]), q))
            ruin_goal[u["id"]] = q
            taken.add(u["id"])
    relic_goal = {}
    if game.relics_awake:
        for q in sorted((r["x"], r["y"]) for r in game.relics.values() if r["carrier"] is None):
            cands = [u for u in fighters if game.can_claim(u) and not u.get("relic") and u["id"] not in relic_goal
                     and u["id"] not in granted and cheb((u["x"], u["y"]), q) <= 14
                     and u["hp"] >= UNIT_TYPES[u["type"]]["hp"] * 0.5 and threat_at(q, 2) <= 1]
            if cands:
                u = min(cands, key=lambda u: cheb((u["x"], u["y"]), q))
                relic_goal[u["id"]] = q
    fed = False
    for u in my:
        if u["id"] in ferry_done or u["id"] in ferry_boarded:   # already given its ferry orders above
            continue
        if u["id"] in granted or UNIT_TYPES[u["type"]].get("builder"):
            continue
        if feed_altar and not fed and u["type"] in ("warrior", "archer", "defender") and not u.get("relic") \
                and game.rank_of(u) < 2 and cheb((u["x"], u["y"]), (alt["x"], alt["y"])) <= 1:
            orders.append({"unit": u["id"], "sacrifice": True})
            fed = True
            continue
        if UNIT_TYPES[u["type"]].get("scout"):
            bot_scout(game, i, u, orders, reserved)
            continue
        if UNIT_TYPES[u["type"]].get("naval"):
            bot_warship(game, i, u, orders, reserved)
            continue
        if UNIT_TYPES[u["type"]].get("healer"):
            here = (u["x"], u["y"])
            hurt = [f for f in my if f["id"] != u["id"] and f["hp"] < UNIT_TYPES[f["type"]]["hp"] * 0.75
                    and not UNIT_TYPES[f["type"]].get("naval")]
            near = [f for f in hurt if cheb((f["x"], f["y"]), here) <= 1]
            if near and not u["acted"]:
                f = min(near, key=lambda f: f["hp"] / UNIT_TYPES[f["type"]]["hp"])
                orders.append({"unit": u["id"], "heal": [f["x"], f["y"]]})
                reserved.add(here)
                continue
            far = [f for f in hurt if cheb((f["x"], f["y"]), here) <= 8 and threat_at((f["x"], f["y"]), 1) == 0]
            if far:
                f = min(far, key=lambda f: cheb((f["x"], f["y"]), here))
                reach = [p for p in game.reachable(u) if p not in reserved or p == here]
                step = min(reach, key=lambda p: (cheb(p, (f["x"], f["y"])), rng.random()))
            elif home:
                step = best_step(u, rally if rally and threat_at(rally, 2) == 0 else home)
            else:
                step = here
            reserved.add(step)
            if step != here:
                orders.append({"unit": u["id"], "move": list(step)})
            for f in hurt:
                if cheb((f["x"], f["y"]), step) <= 1:
                    orders.append({"unit": u["id"], "heal": [f["x"], f["y"]]})
                    break
            continue
        if (game.relics_awake and game.relic_at((u["x"], u["y"])) and game.can_claim(u) and not u.get("relic")
                and not u["moved"]):
            orders.append({"unit": u["id"], "claim": True})
            reserved.add((u["x"], u["y"]))
            continue
        s = UNIT_TYPES[u["type"]]
        here = (u["x"], u["y"])
        c = game.city_at(here)
        if c and c["owner"] != i and (c["owner"] is None or game.hostile(c["owner"], i)) and c["wall"] <= 0:
            orders.append({"unit": u["id"], "capture": True})
            reserved.add(here)
            continue
        hit = attack_from(u, here)
        wounded = u["hp"] < UNIT_TYPES[u["type"]]["hp"] * 0.4
        if hit and not (wounded and not assault):
            orders.append({"unit": u["id"], "attack": hit})
            reserved.add(here)
            continue
        # where should this Ironling go?
        goal = None
        if egg and egg["carrier"] == u["id"] and have_cap:
            goal = home
        elif u is egg_hunter:
            goal = (egg["x"], egg["y"])
        elif u["id"] in relic_goal and not (wounded and not u.get("hero")):
            goal = relic_goal[u["id"]]
        elif u["id"] in lord_goal:
            goal = lord_goal[u["id"]]
        elif u["id"] in ruin_goal and (not threatened or (qq and qq.get("at") and ruin_goal[u["id"]] == tuple(qq["at"]))):
            goal = ruin_goal[u["id"]]
        elif wounded and my_cities:
            goal = min(((c2["x"], c2["y"]) for c2 in my_cities), key=lambda p: cheb(p, here))
        elif (u["type"] == "defender" or game._weak(u)) and have_cap:
            ring = [p for p in cap["area"] if p != home and game.passable(p, False) and not game.tower_at(p)]
            goal = ring[u["id"] % len(ring)] if ring else home
        elif threatened and min(cheb(here, (c2["x"], c2["y"])) for c2 in threatened) <= 4 and not (
                assault and u in near_tgt):
            c2 = min(threatened, key=lambda c3: cheb(here, (c3["x"], c3["y"])))
            goal = (c2["x"], c2["y"])
        elif tgt and assault:
            # archers stop once the target is in range and shoot from there next turn
            goal = None if (not UNIT_TYPES[u["type"]].get("fire_after_move", True) and not game.afloat(u)
                            and cheb(here, tgt) <= UNIT_TYPES[u["type"]]["rng"]) else tgt   # a boat lands first, then shoots
        elif tgt:
            goal = rally if cheb(here, tgt) > 3 else None   # gathered: wait for the others
        else:
            unexplored = [(x, y) for y in range(game.N) for x in range(game.N)
                          if (x, y) not in k["explored"] and game.passable((x, y), False) and (x, y) in homeland]
            if unexplored:
                goal = min(unexplored, key=lambda p: cheb(here, p) + rng.random() * 4)
        if (goal is None or goal == here) and (game.city_at(here) or {}).get("owner") == i and not u["moved"] \
                and len(my) < game.unit_cap(i) and k["stars"] >= 2 and threat_at(here, 1) == 0:
            off = [q for q in game.reachable(u) if q != here and cheb(q, here) == 1 and q not in reserved
                   and not game.city_at(q)]
            if off:
                goal = min(off, key=lambda q: (game.terrain[q[1]][q[0]] != FOREST, q))
        if goal is None and game.afloat(u) and home:
            goal = home   # nothing to do out at sea: sail home
        if goal is None or goal == here:
            reserved.add(here)
            continue
        if stage and not launch and not game.afloat(u) and u in strike and goal in (tgt, rally) and comp(here) == comp(stage):
            goal = stage if cheb(here, stage) > 1 else None   # wait on the beach for the rest of the landing force
            if goal is None:
                reserved.add(here)
                continue
        if u["type"] != "dragon" and (game.afloat(u) or (game.passable(goal, False) and comp(goal) != comp(here))):
            step = naval_step(u, goal) or here
        else:
            step = best_step(u, goal)
        reserved.add(step)
        if step != here:
            orders.append({"unit": u["id"], "move": list(step)})
        hit = attack_from(u, step) if UNIT_TYPES[u["type"]].get("fire_after_move", True) or step == here else None
        if hit:
            orders.append({"unit": u["id"], "attack": hit})

    # ---- economy: research, builders and their projects, then the army
    stars = k["stars"]
    cap_safe = have_cap and threat_at(home, 4) == 0
    lvl = k["tech"]
    want_r = []
    if not lvl["stables"]:
        want_r.append("stables")
    want_r += sorted(["weapons", "armour"], key=lambda b2: (lvl[b2], b2 != "weapons"))
    if not lvl["farming"] and sum(1 for q in game.farms if (game.area_of.get(q) or {}).get("owner") == i) >= 2:
        want_r.append("farming")
    coastal = [c for c in my_cities if any(game.terrain[q[1]][q[0]] in (PLAINS, FOREST) and any(
        game.inb((q[0] + dx, q[1] + dy)) and game.terrain[q[1] + dy][q[0] + dx] == WATER for dx, dy in NEIGH8) for q in c["area"])]
    if not lvl.get("sailing") and coastal and lvl["stables"] and lvl["weapons"] >= 1 and game.day >= 25:
        want_r.append("sailing")
    if not lvl.get("faith") and lvl["weapons"] >= 1 and len(my) >= 8:
        want_r.append("faith")
    if not lvl["masonry"] and any(c["wall"] > 0 for c in my_cities):
        want_r.append("masonry")
    WT = wonder_terms(game.cfg)
    if game.cfg.get("win_wonder") and have_cap and not cap.get("wonder") and stars >= WT["cost"] * 0.5:
        want_r = []   # saving up for the wonder
    for br in want_r:
        rc = game.research_cost(i, br)
        if rc and game.research_block(i, br) is None and stars - rc[0] >= 4:
            orders.append({"research": br})
            stars -= rc[0]
            break
    builders = [u for u in my if UNIT_TYPES[u["type"]].get("builder")]
    jobs = []
    wonder_ok = (game.cfg.get("win_wonder") and have_cap and not cap.get("wonder") and cap_safe
                 and not cap.get("project") and stars >= WT["cost"]
                 and k["res"]["stone"] >= WT["stone"] and k["res"]["iron"] >= WT["iron"])
    for c in sorted(my_cities, key=lambda c: c["capital_of"] != i):
        p = (c["x"], c["y"])
        if c.get("project"):
            jobs.append(dict(kind="work", at=p, city=c, pri=0, cost=0))
            continue
        if wonder_ok and c is cap:
            jobs.append(dict(kind="wonder", at=p, city=c, pri=0, cost=WT["cost"]))
            continue
        danger = threat_at(p, 4)
        wonder_home = bool(c.get("wonder"))
        if c["wall"] < game.wall_max(i) and (danger or wonder_home or (c["capital_of"] == i and stars > 20)) \
                and not (game.unit_at(p) or {}).get("owner", i) != i:
            jobs.append(dict(kind="wall", at=p, city=c, pri=0 if danger or wonder_home else 3, cost=WALL_COST))
            continue
        spots = [q for q in c["area"] if q != p and game.passable(q, False) and not game.unit_at(q)
                 and not game.tower_at(q) and q not in reserved and q not in game.farms and q not in game.resources
                 and q not in game.sites]
        if spots and len(game.towers_in(c)) < MAX_TOWERS_PER_CITY and (danger or wonder_home):
            q = min(spots, key=lambda q: min([cheb(q, (t["x"], t["y"])) for t in foes] or [9]))
            jobs.append(dict(kind="tower", at=q, city=c, pri=1, cost=TOWER_COST))
            continue
        if danger:
            continue
        sites = [q for q in game.reach_of(c) if q in game.sites and not game.sites[q]["camp"]]
        if sites:
            q = min(sites, key=lambda q: (game.sites[q]["kind"] != "mine", q))
            jobs.append(dict(kind="camp", at=q, city=c, pri=2, cost=SITES[game.sites[q]["kind"]]["cost"]))
            continue
        hv = sorted([q for q in game.reach_of(c) if q in game.resources and not game.resources[q]["done"]],
                    key=lambda q: RESOURCES[game.resources[q]["kind"]]["cost"])
        if hv:
            jobs.append(dict(kind="harvest", at=hv[0], city=c, pri=3, cost=RESOURCES[game.resources[hv[0]]["kind"]]["cost"]))
            continue
        near_cap = len(game.units_of(i)) >= game.unit_cap(i) - 1
        hs = [q for q in c["area"] if not game.hut_spot_ok(i, q) and q not in reserved and game.hut_kind(q) == "fish"]
        if not hs and near_cap:
            hs = [q for q in c["area"] if not game.hut_spot_ok(i, q) and q not in reserved and game.hut_kind(q) == "water"]
        if hs:
            jobs.append(dict(kind="hut", at=min(hs), city=c, pri=3 if game.hut_kind(min(hs)) == "fish" else 4, cost=HUT_COST))
            continue
        fs = [q for q in game.reach_of(c) if q != p and game.terrain[q[1]][q[0]] == PLAINS and q not in game.farms
              and q not in game.resources and q not in game.sites and q not in game.huts and not game.tower_at(q)]
        if fs and near_cap:
            jobs.append(dict(kind="farm", at=min(fs), city=c, pri=4, cost=FARM_COST))
    if lvl.get("sailing") and not any(game.harbour_of(c) for c in my_cities) and stars >= HARBOUR_COST + 4:
        for c in sorted(my_cities, key=lambda c: c["capital_of"] != i):
            hs = [q for q in c["area"] if not game.harbour_spot_ok(i, q) and q not in reserved]
            if hs and not c.get("project") and threat_at((c["x"], c["y"]), 4) == 0:
                jobs.append(dict(kind="harbour", at=min(hs), city=c, pri=3, cost=HARBOUR_COST))
                break
    for q, s2 in sorted(game.sites.items()):   # camps out in the wild: iron first
        if game.site_city(q) is not None or q not in k["explored"] or threat_at(q, 2):
            continue
        if s2.get("build") and s2["build"]["owner"] == i:
            jobs.append(dict(kind="work", at=q, city=None, pri=0, cost=0))
        elif not s2["camp"] and not s2.get("build") and my_cities and \
                min(cheb(q, (c["x"], c["y"])) for c in my_cities) <= (7 if s2["kind"] == "mine" else 4):
            jobs.append(dict(kind="camp", at=q, city=None, pri=1 if s2["kind"] == "mine" else 4, cost=SITES[s2["kind"]]["cost"]))
        elif s2["camp"] and s2["owner"] is not None and s2["owner"] != i and game.hostile(i, s2["owner"]) and \
                my_cities and min(cheb(q, (c["x"], c["y"])) for c in my_cities) <= 6:
            jobs.append(dict(kind="seize", at=q, city=None, pri=2, cost=0))
    def on_site(b, j):
        bp = (b["x"], b["y"])
        if j["kind"] == "seize":
            return bp == j["at"]
        return (j["city"] is not None and cheb(bp, (j["city"]["x"], j["city"]["y"])) <= 1) or cheb(bp, j["at"]) <= 1
    taken_jobs = set()
    for bu in sorted(builders, key=lambda u: u["id"]):
        here = (bu["x"], bu["y"])
        open_jobs = [j for n, j in enumerate(jobs) if n not in taken_jobs]
        if threat_at(here, 2) and not (game.city_at(here) or {}).get("owner") == i:
            j = None
            goal = home
        elif open_jobs:
            n, j = min(((n, j) for n, j in enumerate(jobs) if n not in taken_jobs),
                       key=lambda nj: nj[1]["pri"] * 3 + cheb(here, nj[1]["at"]) + (0 if on_site(bu, nj[1]) else 1))
            taken_jobs.add(n)
            goal = None if on_site(bu, j) else j["at"]
        else:
            j, goal = None, None
        if goal is not None and goal != here:
            reach = [q for q in game.reachable(bu) if q not in reserved or q == here]
            near = [q for q in reach if j is not None and (on_site(dict(bu, x=q[0], y=q[1]), j))
                    and not game.city_at(q)]
            if near:
                step = min(near, key=lambda q: (cheb(q, goal), rng.random()))
            else:
                step = best_step(bu, goal)
            reserved.add(step)
            if step != here:
                orders.append({"unit": bu["id"], "move": list(step)})
                bu = dict(bu, x=step[0], y=step[1])
        else:
            reserved.add(here)
        if j is not None and j["kind"] not in ("work", "seize") and on_site(bu, j) and stars >= j["cost"] + (0 if j["kind"] == "wonder" else 2):
            orders.append({"build": j["kind"], "at": list(j["at"])})
            stars -= j["cost"]
    want_b = 1 if len(my_cities) <= 2 else min(MAX_BUILDERS, len(my_cities) + 1)
    if len(builders) < want_b and my_cities and stars >= UNIT_TYPES["builder"]["cost"] and \
            len(game.units_of(i)) < game.unit_cap(i):
        for c in sorted(my_cities, key=lambda c: c["capital_of"] != i):
            p = (c["x"], c["y"])
            if p not in reserved and not game.unit_at(p) and threat_at(p, 3) == 0:
                orders.append({"train": "builder", "city": list(p)})
                stars -= UNIT_TYPES["builder"]["cost"]
                reserved.add(p)
                break
    saving = (game.cfg.get("win_wonder") and have_cap and not cap.get("wonder") and cap_safe
              and stars >= WT["cost"] * 0.6 and rng.random() < 0.5)
    for c in my_cities:
        p = (c["x"], c["y"])
        if len(game.units_of(i)) + sum(1 for o in orders if "train" in o) >= game.unit_cap(i):
            break
        if p in reserved or game.unit_at(p):
            continue
        if saving and not threat_at(p, 4):
            continue
        r = rng.random()
        ships = sum(1 for u in my if u["type"] == "warship")
        scouts = sum(1 for u in my if u["type"] == "scout_ship")
        isles = game.map_type in ("isles", "pangaea")
        if game.harbour_of(c) and scouts < 1 and game.train_block(i, "scout_ship", c) is None and stars >= 8 \
                and (isles or r < 0.1):
            orders.append({"train": "scout_ship", "city": list(p)})
            stars -= game.train_cost(i, "scout_ship", c)
            continue
        if game.harbour_of(c) and ships < (3 if isles else 2) and game.train_block(i, "warship", c) is None \
                and stars >= 10 and r < (0.35 if isles else 0.2):
            orders.append({"train": "warship", "city": list(p)})
            stars -= game.train_cost(i, "warship", c)
            continue
        monks = sum(1 for u in my if u["type"] == "monk")
        if monks < 1 + len(my) // 12 and game.train_block(i, "monk", c) is None and stars >= 6 and r < 0.25 \
                and not game.unit_at(p):
            orders.append({"train": "monk", "city": list(p)})
            stars -= game.train_cost(i, "monk", c)
            continue
        cost = {t: game.train_cost(i, t, c) for t in game.trainable_for(i) if game.train_block(i, t) is None}
        cost.setdefault("knight", 999)
        cost.setdefault("horseman", 999)
        sp = unique_of(k["civ"])
        if sp and stars >= cost[sp] and r < 0.3:
            typ = sp
        elif stars >= cost["knight"] and r < 0.3:
            typ = "knight"
        elif stars >= cost["horseman"] and r < 0.45:
            typ = "horseman"
        elif stars >= cost["defender"] and c["capital_of"] == i and threat_at(p, 4) and r < 0.6:
            typ = "defender"
        elif stars >= cost["archer"] and r < 0.7:
            typ = "archer"
        elif stars >= cost["warrior"]:
            typ = "warrior"
        else:
            break
        orders.append({"train": typ, "city": list(p)})
        stars -= cost[typ]
    return {"thoughts": "(built-in bot)", "orders": orders, "messages": [], "notes": ""}


# --------------------------------------------------------------------------
# Turn runner
# --------------------------------------------------------------------------

def barbarian_orders(game, i):
    """Raiders: hit whatever is in reach, pillage open cities, hunt near their camp, and go home when there's nothing to do."""
    orders, reserved = [], set()
    camps = [tuple(map(int, k.split(","))) for k in game.camps]
    zm, dcache = game.zombie_mode(), {}
    if zm:   # the dead hunt the whole island: every living Ironling and city is prey
        prey = [(t["x"], t["y"]) for t in game.units.values() if t["owner"] != i and not UNIT_TYPES[t["type"]].get("naval")]
        prey += [(c2["x"], c2["y"]) for c2 in game.cities if c2["owner"] not in (None, i)]
    spared = game.idol_holder()
    for u in sorted(game.units_of(i), key=lambda q: q["id"]):
        s = UNIT_TYPES[u["type"]]
        here = (u["x"], u["y"])
        if s.get("monster"):   # a kraken: hunt boats and ships, never leave the deep - troops on land are out of its reach
            kprey = [t for t in game.units.values() if t["owner"] != i and t["owner"] != spared and game.on_water(t)]
            near = [t for t in kprey if cheb(here, (t["x"], t["y"])) <= 1]
            if near:
                tg = min(near, key=lambda t: (0 if game.afloat(t) or UNIT_TYPES[t["type"]].get("naval") else 1, t["hp"], t["id"]))
                orders.append({"unit": u["id"], "attack": [tg["x"], tg["y"]]})
                reserved.add(here)
                continue
            reach = [p for p in game.reachable(u) if p not in reserved or p == here]
            far = [t for t in kprey if cheb(here, (t["x"], t["y"])) <= 7]
            if far and reach:
                tg = min(far, key=lambda t: (cheb(here, (t["x"], t["y"])), t["id"]))
                step = min(reach, key=lambda p: (cheb(p, (tg["x"], tg["y"])), game.rng.random()))
            elif reach:
                step = game.rng.choice(sorted(reach))
            else:
                step = here
            reserved.add(step)
            if step != here:
                orders.append({"unit": u["id"], "move": list(step)})
                hit = [t for t in kprey if cheb(step, (t["x"], t["y"])) <= 1]
                if hit:
                    tg = min(hit, key=lambda t: (t["hp"], t["id"]))
                    orders.append({"unit": u["id"], "attack": [tg["x"], tg["y"]]})
            continue
        home = min(camps, key=lambda c: cheb(here, c)) if camps else None

        def target_from(pos):
            foes = [t for t in game.units.values() if t["owner"] != i and cheb(pos, (t["x"], t["y"])) <= s["rng"]]
            if foes:
                t = min(foes, key=lambda t: (t["hp"], game.rng.random()))
                return [t["x"], t["y"]]
            for c in game.cities:
                if c["owner"] not in (None, i) and c["wall"] > 0 and not game.unit_at((c["x"], c["y"])) \
                        and cheb(pos, (c["x"], c["y"])) <= s["rng"]:
                    return [c["x"], c["y"]]
            tw = [t for t in game.towers.values() if cheb(pos, (t["x"], t["y"])) <= s["rng"]]
            return [tw[0]["x"], tw[0]["y"]] if tw else None
        c = game.city_at(here)
        if c and c["owner"] not in (None, i) and c["wall"] <= 0:
            orders.append({"unit": u["id"], "pillage": True})
            reserved.add(here)
            continue
        hit = target_from(here)
        if hit:
            orders.append({"unit": u["id"], "attack": hit})
            reserved.add(here)
            continue
        centre = home or here
        if zm:
            goals = prey
        else:
            goals = [(t["x"], t["y"]) for t in game.units.values() if t["owner"] != i and cheb(centre, (t["x"], t["y"])) <= BARB_LEASH]
        if not zm:
            goals += [(c2["x"], c2["y"]) for c2 in game.cities if c2["owner"] not in (None, i) and cheb(centre, (c2["x"], c2["y"])) <= BARB_LEASH]
        if goals:
            goal = min(goals, key=lambda g: (cheb(here, g), game.rng.random()))   # random tie-break: no kingdom is picked on first
        elif home and cheb(here, home) > 2:
            goal = home
        else:
            reserved.add(here)
            continue
        if goal not in dcache:
            dcache[goal] = bfs_dist(game, goal, False)
        dist = dcache[goal]
        reach = [p for p in game.reachable(u) if p not in reserved or p == here]
        step = min(reach, key=lambda p: (dist.get(p, 999), game.rng.random()))
        reserved.add(step)
        if step != here:
            orders.append({"unit": u["id"], "move": list(step)})
        if s.get("fire_after_move", True) or step == here:
            hit = target_from(step)
            if hit:
                orders.append({"unit": u["id"], "attack": hit})
    return {"orders": orders}


def apply_orders(game, i, plan):
    errors = []
    k = game.kingdoms[i]
    for o in plan.get("orders", []) or []:
        if not isinstance(o, dict):
            continue
        try:
            if "declare" in o:
                e = game.act_declare(i)
            elif "grant" in o:
                e = game.act_grant(i, o["grant"])
            elif "give" in o:
                e = game.act_give(i, o["give"])
            elif "revoke" in o:
                e = game.act_revoke(i, o["revoke"])
            elif "answer" in o:
                e = game.act_answer(i, o["answer"])
            elif "surrender" in o:
                e = game.act_surrender(i, o["surrender"])
            elif "train" in o:
                e = game.act_train(i, str(o["train"]).lower(), tuple(o.get("city", ())))
            elif "build" in o:
                e = game.act_build(i, str(o["build"]).lower(), tuple(o.get("city") or o.get("at") or ()))
            elif "research" in o:
                e = game.act_research(i, o["research"])
            elif "peace" in o:
                e = game.act_propose_peace(i, o["peace"])
            elif "pay_demand" in o:
                e = game.act_pay_demand(i, o["pay_demand"], True)
            elif "refuse_demand" in o:
                e = game.act_pay_demand(i, o["refuse_demand"], False)
            elif "accept_peace" in o:
                e = game.act_answer_peace(i, o["accept_peace"], True)
            elif "decline_peace" in o:
                e = game.act_answer_peace(i, o["decline_peace"], False)
            elif "war" in o:
                e = game.act_declare_war(i, o["war"])
            else:
                u = game.units.get(int(o.get("unit", -1)))
                cu, ship = (None, None) if u else game.carried(int(o.get("unit", -1)))
                if cu and cu["owner"] == i:
                    e = game.act_land(cu, ship, tuple(o["move"])) if "move" in o else \
                        "that Ironling is aboard a warship: land it first with a move to free land next to the ship"
                elif not u or u["owner"] != i:
                    e = f"unit {o.get('unit')} not yours"
                elif "move" in o:
                    e = game.act_move(u, tuple(o["move"]))
                elif "attack" in o:
                    e = game.act_attack(u, tuple(o["attack"]))
                elif o.get("capture"):
                    e = game.act_capture(u) if not game.is_barb(i) else "barbarians don't hold cities"
                elif o.get("pillage"):
                    e = game.act_pillage(u)
                elif o.get("claim"):
                    e = game.act_claim(u)
                elif "heal" in o:
                    e = game.act_heal(u, o["heal"])
                elif o.get("sacrifice"):
                    e = game.act_sacrifice(u)
                elif "board" in o:
                    e = game.act_board(u, o["board"])
                else:
                    e = "unknown order"
        except Exception as ex:  # malformed order from a model
            e = f"bad order ({ex})"
        if e:
            errors.append(f"{json.dumps(o)}: {e}")
    names = {kk["name"].lower(): kk for kk in game.kingdoms}
    for m in (plan.get("messages") or [])[:4]:
        try:
            to = names.get(str(m.get("to", "")).lower())
            if to and to["idx"] != i and to["alive"]:
                text = str(m.get("text", ""))[:300]
                to["inbox"].append({"from": k["name"], "text": text})
                game.chat_add(i, to["idx"], text)
                game.log(f"[message] {k['name']} -> {to['name']}: {text}", (i, to["idx"]))
        except Exception:
            pass
    if plan.get("notes") is not None:
        k["notes"] = str(plan.get("notes", ""))[:800]
    if plan.get("thoughts"):
        k["last_thoughts"] = str(plan["thoughts"])[:800]
    if errors:
        k["notes_errors"] = errors[-5:]
    return errors


def human_turn(game, i, lock):
    """Wait for a human player to give orders and press End turn (their orders are applied live)."""
    k = game.kingdoms[i]
    with lock:
        game._update_knowledge(k)
        k["turn_inbox"] = k["inbox"][-10:]
        k["inbox"] = []
        game.human_done.clear()
        game.waiting_for = i
        game.last_human = i
        limit = int(game.cfg.get("turn_timer") or 0)
        game.turn_deadline = time.time() + limit if limit else None
    while not game.human_done.wait(0.25):
        if game.aborted:
            return
        if game.turn_deadline and time.time() >= game.turn_deadline:
            with lock:
                game.log(f"⏱ {k['name']} ran out of time - the turn ends.", range(len(game.kingdoms)))
            break
    with lock:
        game.waiting_for = None
        game.turn_deadline = None
        game.towers_fire(i)
        for kk in game.kingdoms:
            if kk["alive"]:
                game._update_knowledge(kk)


def ai_prompt(game, i):
    """Build this AI kingdom's prompt (call with the lock held). Returns None if the bot should play instead."""
    k = game.kingdoms[i]
    if k.get("streak", 0) >= 5:
        if not k.get("gave_up"):
            k["gave_up"] = True
            game.log(f"{k['name']} AI failed 5 turns in a row; the built-in bot takes over. "
                     f"Check the model name, key and base_url, then start a new game.", (i,))
        return None
    if k["calls"] >= int(game.cfg["max_ai_calls_per_kingdom"]):
        if not k.get("limit_logged"):
            game.log(f"{k['name']} hit its AI call limit; the built-in bot takes over.", (i,))
            k["limit_logged"] = True
        return None
    user = game.prompt_for(i)
    errs = k.pop("notes_errors", None)
    if errs:
        user += "\n\nSome of your orders last turn failed:\n" + "\n".join("  " + e for e in errs)
    return user


def ai_think(game, i, user, lock):
    """Ask the model for orders (runs in a worker thread, without the lock). Returns a plan or None."""
    k = game.kingdoms[i]
    try:
        text, tin, tout = call_model(k["cfg"], system_prompt(game.cfg), user, game.cfg)
        k["calls"] += 1
        k["in_tokens"] += tin
        k["out_tokens"] += tout
        plan = parse_orders(text)
        k["streak"] = 0
        return plan
    except Exception as ex:
        k["errors"] += 1
        k["streak"] = k.get("streak", 0) + 1
        with lock:
            game.log(f"{k['name']} AI error ({str(ex)[:200]}); bot plays this turn.", (i,))
        return None


def play_day(game, lock):
    """One day. All AI kingdoms see the same start-of-day board and think at the same time (also while
    a human takes their turn); their orders are then carried out in a random order that changes every day, so nobody always goes first."""
    from concurrent.futures import ThreadPoolExecutor
    with lock:
        game.start_day()
        order = [k["idx"] for k in game.kingdoms]
        game.rng.shuffle(order)   # a fresh random order every day, so no kingdom always moves before its neighbour
        prov = {i: game.kingdoms[i]["cfg"].get("provider", "bot") for i in order}
        prompts = {}
        for i in order:
            if game.kingdoms[i]["alive"] and prov[i] not in ("bot", "human", "barbarian", "dummy"):
                prompts[i] = ai_prompt(game, i)
    jobs = {i: u for i, u in prompts.items() if u is not None}
    pool = ThreadPoolExecutor(max_workers=max(1, len(jobs))) if jobs else None
    futures = {i: pool.submit(ai_think, game, i, u, lock) for i, u in jobs.items()} if pool else {}
    try:
        for i in order:   # humans play while the AIs think
            if prov[i] == "human" and game.kingdoms[i]["alive"] and not game.aborted:
                human_turn(game, i, lock)
        for i in order:
            if game.aborted:
                return
            if prov[i] == "human":
                continue
            plan = futures[i].result() if i in futures else None
            with lock:
                if not game.kingdoms[i]["alive"]:
                    continue
                if plan is None:
                    plan = {"orders": []} if prov[i] == "dummy" else barbarian_orders(game, i) if game.is_barb(i) else bot_orders(game, i)
                apply_orders(game, i, plan)
                game.towers_fire(i)
                for kk in game.kingdoms:
                    if kk["alive"]:
                        game._update_knowledge(kk)
                if sum(1 for k in game.kingdoms if k["alive"]) <= 1:
                    break
    finally:
        if pool:
            pool.shutdown(wait=False)
    with lock:
        game.end_check()


# --------------------------------------------------------------------------
# How to play: hand-built lesson islands
# --------------------------------------------------------------------------

def _lesson_island(extra=None, n=12):
    """A small, friendly island (12x12 unless told otherwise). extra: {(x, y): terrain char} tweaks."""
    rows = []
    k = n / 12
    for y in range(n):
        row = ""
        for x in range(n):
            d = ((x - 5.5 * k) / (5.3 * k)) ** 2 + ((y - 5.8 * k) / (4.6 * k)) ** 2
            row += PLAINS if d < 1 else WATER
        rows.append(list(row))
    for (x, y), ch in (extra or {}).items():
        rows[y][x] = ch
    return rows


# Each lesson: terrain tweaks, cities (name, owner: 0 you / 1 the dummy / None neutral, capital, walls),
# units (name -> owner, type, position, hp), resources, stars and techs. The client walks the player through it.
LESSONS = {
    "move": dict(
        title="First steps", extra={(8, 3): FOREST, (9, 4): FOREST, (8, 4): FOREST, (9, 7): MOUNTAIN},
        cities=[("home", 0, True, (2, 6), 0), ("far", 1, True, (10, 8), WALL_HP)],
        units={"A": (0, "horseman", (4, 5)), "B": (0, "warrior", (4, 7))},
        marks={"a": (7, 4), "b": (5, 7)}),
    "fight": dict(
        title="Fighting", extra={(7, 7): FOREST, (8, 7): FOREST, (7, 8): FOREST},
        cities=[("home", 0, True, (2, 6), 0), ("far", 1, True, (10, 5), WALL_HP)],
        units={"arch": (0, "archer", (3, 4)), "war": (0, "warrior", (5, 6)), "hor": (0, "horseman", (5, 8)),
               "e1": (1, "warrior", (6, 5), 9), "e2": (1, "warrior", (7, 7))}),
    "capture": dict(
        title="Taking cities", extra={(9, 3): FOREST, (9, 8): MOUNTAIN},
        cities=[("home", 0, True, (2, 6), 0), ("vA", None, False, (5, 4), 0), ("vB", None, False, (7, 7), 0),
                ("far", 1, True, (10, 6), WALL_HP)],
        units={"hor": (0, "horseman", (5, 4)), "war": (0, "warrior", (6, 7))},
        marks={"b": (7, 7)}),
    "build": dict(
        title="Training and building", extra={(8, 3): FOREST, (9, 4): FOREST},
        cities=[("home", 0, True, (4, 6), 0), ("far", 1, True, (10, 8), WALL_HP)],
        units={"bld": (0, "builder", (5, 7)), "war": (0, "warrior", (3, 5))}, stars=24),
    "grow": dict(
        title="Growing and research", extra={(6, 4): FOREST, (7, 4): FOREST},
        cities=[("home", 0, True, (4, 6), 0), ("far", 1, True, (10, 8), WALL_HP)],
        units={"bld": (0, "builder", (5, 7)), "war": (0, "warrior", (3, 7))},
        resources={(5, 5): "fruit", (3, 4): "ore"}, stars=24, res={"wood": 4, "stone": 4}),
    "kingdom": dict(
        title="Your kingdom at a glance", extra={(8, 3): FOREST, (8, 4): FOREST, (9, 7): MOUNTAIN},
        cities=[("home", 0, True, (3, 6), 0), ("v1", 0, False, (6, 4), 0), ("v2", None, False, (8, 7), 0), ("far", 1, True, (10, 5), WALL_HP)],
        units={"war": (0, "warrior", (4, 5)), "arch": (0, "archer", (5, 7))}, stars=12),
    # a channel splits the island in two, so the far side can only be reached by boat
    "sail": dict(
        title="Boats and warships", extra={**{(7, y): WATER for y in range(12)}, (8, 2): FOREST},
        cities=[("home", 0, True, (5, 6), 0), ("far", 1, True, (9, 6), WALL_HP)],
        units={"war": (0, "warrior", (6, 6)), "boat": (1, "warrior", (7, 8), 4)},
        harbours=[(6, 6)], tech={"sailing": 1}, stars=16, res={"wood": 4},
        marks={"a": (7, 4), "b": (8, 3)}),
    "monk": dict(
        title="Monks and healing", extra={(8, 3): FOREST, (9, 4): FOREST},
        cities=[("home", 0, True, (3, 6), 0), ("far", 1, True, (10, 7), WALL_HP)],
        units={"monk": (0, "monk", (5, 6)), "war": (0, "warrior", (6, 6), 4), "arch": (0, "archer", (5, 7), 3)},
        tech={"faith": 1}, stars=10),
    "relic": dict(
        title="Relics and quests", extra={(8, 3): FOREST, (9, 8): MOUNTAIN, (6, 3): FOREST},
        cities=[("home", 0, True, (2, 6), 0), ("far", 1, True, (10, 5), WALL_HP)],
        units={"hero": (0, "warrior", (5, 5), None, {"hero": True}), "hor": (0, "horseman", (4, 7))},
        relics={"excalibur": (6, 4)}, quest=(7, 8), stars=10,
        marks={"r": (6, 4), "t": (7, 8)}),
}
LESSON_ORDER = ["move", "fight", "capture", "build", "grow", "kingdom", "sail", "monk", "relic"]

# Challenges: short battles on the practice islands against a real bot, with a goal and a day limit
LESSONS.update({
    "ch_bandit": dict(
        title="The Bandit King", scenario=dict(goal="conquer", days=25, foe="The Bandit King"),
        extra={(6, 3): FOREST, (7, 3): FOREST, (6, 8): FOREST, (8, 8): MOUNTAIN, (5, 9): FOREST},
        cities=[("home", 0, True, (2, 6), 0), ("vA", None, False, (6, 5), 0), ("far", 1, True, (10, 5), WALL_HP)],
        units={"w1": (0, "warrior", (3, 5)), "w2": (0, "warrior", (3, 7)), "ar": (0, "archer", (2, 5)),
               "hor": (0, "horseman", (4, 6)), "bld": (0, "builder", (2, 7)),
               "e1": (1, "warrior", (9, 5)), "e2": (1, "archer", (10, 6)), "e3": (1, "warrior", (9, 4))},
        stars=10, foe_stars=6),
    "ch_sea": dict(
        title="Across the Water", scenario=dict(goal="conquer", days=40, foe="The Sea Wolves"),
        extra={**{(7, y): WATER for y in range(12)}, (9, 3): FOREST, (10, 8): FOREST},
        cities=[("home", 0, True, (5, 6), 0), ("vB", None, False, (9, 3), 0), ("far", 1, True, (9, 7), WALL_HP)],
        units={"w1": (0, "warrior", (6, 6)), "w2": (0, "warrior", (5, 5)), "ar": (0, "archer", (4, 6)),
               "hor": (0, "horseman", (5, 7)), "e1": (1, "warrior", (8, 7)), "e2": (1, "archer", (9, 8))},
        harbours=[(6, 6)], tech={"sailing": 1}, stars=14, res={"wood": 6}, foe_stars=6),
    "ch_hold": dict(
        title="Hold the Line", scenario=dict(goal="survive", days=20, foe="The Iron Horde"),
        extra={(5, 3): FOREST, (5, 9): FOREST, (7, 5): MOUNTAIN},
        cities=[("home", 0, True, (3, 6), WALL_HP), ("v1", 0, False, (5, 6), 0), ("far", 1, True, (10, 6), WALL_HP),
                ("v2", 1, False, (8, 3), 0), ("vB", 1, False, (8, 9), 0)],
        units={"df": (0, "defender", (3, 6)), "ar": (0, "archer", (4, 5)), "w1": (0, "warrior", (5, 6)),
               "mk": (0, "monk", (4, 7)), "a2": (0, "archer", (4, 6)),
               "e1": (1, "warrior", (8, 5)), "e2": (1, "warrior", (8, 7)), "e3": (1, "horseman", (9, 6)),
               "e4": (1, "archer", (9, 5))},
        tech={"faith": 1}, stars=16, foe_stars=6),
})
CHALLENGE_ORDER = ["ch_bandit", "ch_sea", "ch_hold"]

# The story campaign, "The Iron Crown": five chapters on the practice islands, each with a goal and a day limit
LESSONS.update({
    "cp1": dict(
        title="Landfall", scenario=dict(goal="capture", city="vA", days=20, foe="The Reavers"),
        extra={(5, 3): FOREST, (6, 3): FOREST, (7, 8): FOREST, (8, 8): FOREST, (9, 4): MOUNTAIN},
        cities=[("home", 0, True, (1, 6), WALL_HP), ("vA", None, False, (7, 6), 0), ("far", 1, True, (10, 3), WALL_HP)],
        units={"w1": (0, "warrior", (2, 5)), "w2": (0, "warrior", (2, 7)), "ar": (0, "archer", (1, 5)), "df": (0, "defender", (1, 6)),
               "e1": (1, "warrior", (8, 6))},
        stars=6, foe_stars=0),
    "cp2": dict(
        title="The Warlord's Hold", scenario=dict(goal="conquer", days=30, foe="Warlord Hrok"),
        extra={(6, 2): FOREST, (6, 3): FOREST, (5, 8): MOUNTAIN, (6, 9): MOUNTAIN, (8, 7): FOREST},
        cities=[("home", 0, True, (2, 6), 0), ("v1", 0, False, (4, 9), 0), ("vA", None, False, (6, 5), 0),
                ("far", 1, True, (10, 6), WALL_HP), ("v2", 1, False, (8, 3), 0)],
        units={"w1": (0, "warrior", (3, 5)), "w2": (0, "warrior", (3, 7)), "ar": (0, "archer", (2, 5)),
               "kn": (0, "horseman", (4, 6)), "bld": (0, "builder", (2, 7)),
               "e1": (1, "warrior", (9, 6)), "e2": (1, "archer", (10, 7)), "e3": (1, "defender", (10, 6)), "e4": (1, "warrior", (8, 4))},
        stars=12, foe_stars=8),
    "cp3": dict(
        title="Across the Strait", scenario=dict(goal="conquer", days=40, foe="The Sea Kings"),
        extra={**{(7, y): WATER for y in range(12)}, **{(6, y): WATER for y in range(0, 4)}, (9, 3): FOREST, (10, 8): FOREST},
        cities=[("home", 0, True, (4, 6), 0), ("far", 1, True, (9, 6), WALL_HP), ("vB", 1, False, (9, 2), 0)],
        units={"w1": (0, "warrior", (5, 5)), "w2": (0, "warrior", (5, 7)), "ar": (0, "archer", (4, 7)),
               "kn": (0, "knight", (3, 6)), "ws": (0, "warship", (7, 6)),
               "e1": (1, "warrior", (8, 6)), "e2": (1, "archer", (9, 7)), "e3": (1, "warship", (7, 2))},
        harbours=[(6, 6)], tech={"sailing": 1}, stars=12, res={"wood": 4}, foe_stars=6),
    "cp4": dict(
        title="The Iron Horde", scenario=dict(goal="survive", days=20, foe="The Iron Horde"),
        extra={(5, 3): FOREST, (5, 9): FOREST, (7, 5): MOUNTAIN, (7, 7): MOUNTAIN},
        cities=[("home", 0, True, (3, 6), WALL_HP), ("v1", 0, False, (5, 6), 0), ("far", 1, True, (10, 6), WALL_HP),
                ("v2", 1, False, (8, 3), 0), ("vB", 1, False, (8, 9), 0)],
        units={"df": (0, "defender", (3, 6)), "ar": (0, "archer", (4, 5)), "a2": (0, "archer", (4, 7)),
               "w1": (0, "warrior", (5, 6)), "mk": (0, "monk", (3, 7)), "kn": (0, "knight", (2, 6)),
               "e1": (1, "warrior", (8, 5)), "e2": (1, "warrior", (8, 7)), "e3": (1, "horseman", (9, 6)),
               "e4": (1, "archer", (9, 5))},
        tech={"faith": 1}, stars=16, foe_stars=6),
    "cp5": dict(
        title="The Iron Crown", scenario=dict(goal="conquer", days=40, foe="The Iron King"),
        extra={(5, 2): FOREST, (6, 2): FOREST, (6, 9): FOREST, (5, 9): MOUNTAIN, (8, 4): MOUNTAIN, (8, 8): MOUNTAIN},
        cities=[("home", 0, True, (1, 6), 0), ("v1", 0, False, (3, 3), 0), ("v2", 0, False, (3, 9), 0),
                ("vA", 1, False, (6, 6), WALL_HP // 2), ("far", 1, True, (10, 6), WALL_HP), ("vB", 1, False, (9, 2), 0)],
        units={"w1": (0, "warrior", (2, 5)), "w2": (0, "warrior", (2, 7)), "ar": (0, "archer", (2, 6)),
               "a2": (0, "archer", (3, 4)), "kn": (0, "knight", (3, 8)), "k2": (0, "knight", (1, 5)), "mk": (0, "monk", (1, 7)),
               "bld": (0, "builder", (3, 6)),
               "e1": (1, "defender", (6, 6)), "e2": (1, "warrior", (7, 5)), "e3": (1, "archer", (10, 7)),
               "e4": (1, "knight", (9, 6)), "e5": (1, "defender", (10, 6)), "e6": (1, "warrior", (9, 3))},
        tech={"faith": 1, "masonry": 1}, stars=16, foe_stars=10),
})
# ---- Book II: The Broken Oath. Bigger islands, more kingdoms, allies, winter and betrayal.
LESSONS.update({
    "cp6": dict(
        title="The Envoy", size=16, scenario=dict(goal="treaty", **{"with": 2}, keep=2, days=16, foe="Warlord Grask"),
        foe_civ="mongols", foe_color="#6b5a4a",
        others=[dict(name="Queen Aelith", civ="britons", stars=4)], grudges={(2, 0): 7},
        extra={(7, 4): MOUNTAIN, (8, 4): MOUNTAIN, (6, 8): FOREST, (7, 8): FOREST, (11, 9): FOREST, (3, 6): FOREST},
        cities=[("home", 0, True, (3, 8), WALL_HP), ("v1", 0, False, (5, 11), 0), ("far", 1, True, (10, 3), WALL_HP),
                ("v2", 1, False, (7, 2), 0), ("ally", 2, True, (11, 11), 0)],
        units={"w1": (0, "warrior", (4, 7)), "ar": (0, "archer", (3, 9)), "kn": (0, "horseman", (5, 9)),
               "e1": (1, "warrior", (9, 5)), "e2": (1, "warrior", (10, 6)), "e3": (1, "archer", (10, 4)), "e4": (1, "horseman", (11, 5)),
               "a1": (2, "warrior", (11, 10)), "a2": (2, "archer", (12, 11))},
        stars=14, foe_stars=10),
    "cp7": dict(
        title="Winter March", size=16, seasons=True, day0=24, scenario=dict(goal="capture", city="vC", days=24, foe="Warlord Grask"),
        foe_civ="mongols", foe_color="#6b5a4a", others=[dict(name="Queen Aelith", civ="britons", stars=8)], treaties=[(0, 2)],
        extra={(6, 3): MOUNTAIN, (6, 4): MOUNTAIN, (9, 7): FOREST, (10, 7): FOREST, (4, 10): FOREST},
        cities=[("home", 0, True, (2, 8), WALL_HP), ("v1", 0, False, (5, 6), 0), ("ally", 2, True, (6, 12), 0),
                ("vC", 1, False, (11, 4), 0), ("far", 1, True, (13, 7), WALL_HP)],
        units={"w1": (0, "warrior", (6, 6)), "w2": (0, "warrior", (6, 7)), "ar": (0, "archer", (5, 7)), "kn": (0, "knight", (4, 6)),
               "mk": (0, "monk", (3, 8)),
               "a1": (2, "warrior", (7, 11)), "a2": (2, "archer", (7, 12)),
               "e1": (1, "warrior", (10, 5)), "e2": (1, "archer", (11, 3)), "e3": (1, "defender", (11, 4)), "e4": (1, "warrior", (12, 6))},
        tech={"faith": 1}, stars=16, foe_stars=4),
    "cp8": dict(
        title="Fire on the Water", size=16, scenario=dict(goal="capture", city="far", days=45, foe="The Sea Raiders"),
        foe_civ="norse", foe_color="#4a5560",
        extra={**{(x, y): WATER for x in range(7, 9) for y in range(16)}, (4, 5): FOREST, (11, 10): FOREST, (12, 5): MOUNTAIN},
        cities=[("home", 0, True, (3, 8), 0), ("v1", 0, False, (5, 4), 0), ("far", 1, True, (12, 8), WALL_HP),
                ("vB", 1, False, (10, 4), 0), ("v2", 1, False, (11, 12), 0)],
        units={"w1": (0, "warrior", (4, 7)), "w2": (0, "warrior", (4, 9)), "ar": (0, "archer", (3, 9)), "kn": (0, "knight", (5, 8)),
               "ws": (0, "warship", (7, 8)), "w3": (0, "warship", (7, 10)),
               "e1": (1, "warrior", (11, 8)), "e2": (1, "archer", (12, 9)), "e3": (1, "warship", (8, 5)), "e4": (1, "defender", (12, 8))},
        harbours=[(6, 8)], tech={"sailing": 1}, stars=18, res={"wood": 6}, foe_stars=5),
    "cp9": dict(
        title="The Broken Oath", size=16, seasons=True, day0=10, scenario=dict(goal="survive", days=24, foe="Grask the Younger"),
        foe_civ="mongols", foe_color="#6b5a4a", others=[dict(name="Queen Aelith", civ="britons", stars=10)], treaties=[(0, 2)],
        betray=dict(by=2, day=18, msg="Forgive me, old friend. Grask the Younger offered me your lands - and I said yes."),
        extra={(7, 5): FOREST, (8, 5): FOREST, (5, 10): MOUNTAIN, (10, 10): FOREST},
        cities=[("home", 0, True, (7, 8), WALL_HP), ("v1", 0, False, (4, 7), 0), ("ally", 2, True, (8, 12), 0),
                ("vB", 2, False, (11, 11), 0), ("far", 1, True, (8, 3), WALL_HP), ("v2", 1, False, (12, 5), 0)],
        units={"df": (0, "defender", (7, 8)), "ar": (0, "archer", (6, 8)), "a2": (0, "archer", (8, 7)), "w1": (0, "warrior", (6, 7)),
               "kn": (0, "knight", (5, 8)), "mk": (0, "monk", (7, 9)),
               "a1": (2, "warrior", (8, 11)), "a2b": (2, "archer", (9, 12)), "a4": (2, "warrior", (7, 11)),
               "e1": (1, "warrior", (8, 4)), "e2": (1, "horseman", (9, 4)), "e3": (1, "archer", (7, 3)), "e4": (1, "warrior", (11, 5))},
        tech={"faith": 1}, stars=20, foe_stars=6),
    "cp10": dict(
        title="The Last Feud", size=16, seasons=True, day0=50, scenario=dict(goal="conquer", targets=[1], days=45, foe="The Usurper"),
        foe_civ="persians", foe_color="#3d2b52",
        others=[dict(name="Queen Aelith", civ="britons", stars=10), dict(name="Harald the Wanderer", civ="norse", stars=10)],
        treaties=[(0, 3)], grudges={(2, 0): 12},
        extra={(6, 6): MOUNTAIN, (9, 9): MOUNTAIN, (5, 10): FOREST, (11, 5): FOREST, (8, 3): FOREST},
        cities=[("home", 0, True, (2, 8), WALL_HP), ("v1", 0, False, (4, 11), 0), ("far", 1, True, (8, 7), WALL_HP * 2),
                ("v2", 1, False, (10, 9), 0), ("vB", 1, False, (6, 4), 0),
                ("ally", 2, True, (12, 11), 0), ("vC", 3, True, (11, 4), 0)],
        units={"w1": (0, "warrior", (3, 7)), "w2": (0, "warrior", (3, 9)), "ar": (0, "archer", (2, 9)), "a2": (0, "archer", (4, 8)),
               "kn": (0, "knight", (4, 10)), "k2": (0, "knight", (3, 6)), "mk": (0, "monk", (2, 7)),
               "e1": (1, "defender", (8, 7)), "e2": (1, "archer", (7, 7)), "e3": (1, "warrior", (9, 7)), "e4": (1, "horseman", (8, 8)),
               "e5": (1, "warrior", (10, 8)), "e6": (1, "archer", (6, 5)), "e7": (1, "knight", (9, 6)), "e8": (1, "archer", (10, 10)),
               "q1": (2, "warrior", (11, 11)), "q2": (2, "archer", (12, 12)),
               "h1": (3, "warrior", (10, 3)), "h2": (3, "horseman", (12, 4))},
        tech={"faith": 1}, stars=18, foe_stars=24),
})
CAMPAIGN_ORDER = ["cp1", "cp2", "cp3", "cp4", "cp5", "cp6", "cp7", "cp8", "cp9", "cp10"]


def lesson_config(lesson, me=None):
    me = me or {}
    civ = me.get("civ") if me.get("civ") in CIV_ORDER else "romans"
    foe = "britons" if civ != "britons" else "romans"
    k0 = dict(name=(me.get("name") or CIVS[civ]["leader"])[:30], civ=civ, color=me.get("color") or CIVS[civ]["color"],
              provider="human", capital=(me.get("capital") or "")[:30])
    L = LESSONS.get(lesson) or {}
    sc = L.get("scenario")
    k1 = dict(name=sc["foe"] if sc else "The Bandit King", civ=L.get("foe_civ") if L.get("foe_civ") not in (None, civ) else foe,
              color=L.get("foe_color", "#7a6a5a"), provider="bot" if sc else "dummy")
    ks = [k0, k1]
    pool = [c for c in CIV_ORDER if c not in (civ, k1["civ"])]
    for o in L.get("others") or []:
        oc = o["civ"] if o.get("civ") in pool else pool[0]
        pool = [c for c in pool if c != oc] or pool
        ks.append(dict(name=o["name"], civ=oc, color=o.get("color") or CIVS[oc]["color"], provider="bot"))
    days = (sc["days"] + int(L.get("day0", 0))) if sc else 60
    return clean_config(dict(DEFAULT_CONFIG, kingdoms=ks, map_size=L.get("size", 12), villages=0, max_days=days,
                             barbarians=False,
                             quests=False, world_events=False, eggs=False, vassals=False, win_wonder=False,
                             win_domination=False, lesson=lesson, map_type="continent"))


# --------------------------------------------------------------------------
# The main menu's moving background: a bots-only showcase war
# --------------------------------------------------------------------------

DEMO_WORLDS = ("continent", "two_shores", "highlands", "king_hill", "delta", "frozen", "pangaea", "continent")
DEMO_STEP = 0.38       # seconds between kingdom turns, so the battles play out at a watchable pace
DEMO_IDLE = 12         # stop working when nobody has looked for this many seconds


class Showcase:
    """A separate, throw-away game of bots that plays itself behind the main menu. It never touches the
    player's own game or saves, and it sleeps whenever the menu is closed."""

    def __init__(self):
        self.lock = threading.RLock()
        self.game = None
        self.seen = 0.0
        self.thread = None
        self.rng = random.Random()

    def poke(self):
        self.seen = time.time()
        if self.thread is None:
            self.thread = threading.Thread(target=self.loop, daemon=True)
            self.thread.start()

    def new_game(self):
        r = self.rng
        zombie = r.random() < 0.22
        civs = r.sample(CIV_ORDER, 4 if zombie else 5)
        ks = [dict(name=CIVS[c]["leader"], civ=c, color=CIVS[c]["color"], provider="bot") for c in civs]
        cfg = clean_config(dict(DEFAULT_CONFIG, kingdoms=ks, map_size=24 if not zombie else 28, villages=12,
                                map_type="continent" if zombie else r.choice(DEMO_WORLDS), barbarians=True,
                                world_events=True, quests=False, eggs=True, max_days=140,
                                mode="zombie" if zombie else "standard"))
        g = Game(cfg, r.randrange(1, 10 ** 9))
        lock = threading.RLock()
        for _ in range(r.randint(12, 22)):   # skip the quiet opening: start where the armies are already marching
            play_day(g, lock)
            if g.over:
                break
        return g

    def step_day(self, g):
        with self.lock:
            g.start_day()
            order = [k["idx"] for k in g.kingdoms]
            g.rng.shuffle(order)
        for i in order:
            with self.lock:
                if g.over or not g.kingdoms[i]["alive"]:
                    continue
                plan = barbarian_orders(g, i) if g.is_barb(i) else bot_orders(g, i)
                apply_orders(g, i, plan)
                g.towers_fire(i)
                for kk in g.kingdoms:
                    if kk["alive"]:
                        g._update_knowledge(kk)
            time.sleep(DEMO_STEP)
        with self.lock:
            g.end_check()

    def loop(self):
        while True:
            try:
                if time.time() - self.seen > DEMO_IDLE:
                    time.sleep(0.4)
                    continue
                g = self.game
                if g is None:   # the first request builds the opening game
                    time.sleep(0.2)
                    continue
                if g.over or g.day >= 120:
                    if g is not None and g.over:
                        time.sleep(4)   # let the ending sink in
                    ng = self.new_game()
                    with self.lock:
                        self.game = ng
                    continue
                self.step_day(g)
            except Exception:
                traceback.print_exc()
                with self.lock:
                    self.game = None
                time.sleep(1)

    def state(self):
        with self.lock:
            if self.game is None:
                self.game = self.new_game()
        self.poke()
        with self.lock:
            st = self.game.spectator_state()
        st["demo"] = True
        st["version"] = GAME_VERSION
        return st


SHOWCASE = Showcase()


# --------------------------------------------------------------------------
# Web viewer
# --------------------------------------------------------------------------

ICON_PNG_B64 = "iVBORw0KGgoAAAANSUhEUgAAAQAAAAEACAIAAADTED8xAAA4HUlEQVR42u29eXSW13UvvPc55xne+dWEBgRIIAaBwAYMGDB2jCfsOHac2I4Tt3aG29w0TZM2He60vvbetdrb71v3tre5X5vm67ppb5ImzXibyU2cxE48xjYY44HBNpgZhECz3uEZzt7fH4+QBUhCAg2v9J7fYi2zsKT36Hn2b589b2xoagUDg3KFMI/AwBDAwMAQwMDAEMDAwBDAwMAQwMDAEMDAwBDAwMAQwMDAEMDAwBDAwMAQwMDAEMDAwBDAwMAQwMDAEMDAwBDAwMAQwMDAEMDAwBDAwMAQwMDAEMDAwBDAwMAQwMDAEMDAwBDAwMAQwMDAEMDAwBDAwMAQwMDAEMDAwBDAwMAQwMDAEMDAwBDAwMAQwMDAEMDAwBDAwMAQYNYCEQCgKqk3LvEAQKB5JIYAZfXcEQFgx3r9+Q8rgUxsHokhQDlBE8cUPXBLbP2G6juu8c0lYAhQdvbPPZvC1auTcUs+tMNNONpcAoYA5SL9zFCZCO+/w3Vtxb7euDa5fbUeIoaBIcCcBgMA3L6O165KckCgIZ22793uZuMhs+GAIcCcV/8ANangnu1uLG6BBkSAgG9YH9+0AgCAjSFkCDCXtT8DAGxdjRtXx8FnRAAECjmVde672crEtHlEhgAzCYmQsqdWCquS+v7tdixpk2ZAAAAEAA+2b4qvbeEp9QQsSQmXzFs2BBg1MpNO0qfuKriKEQEnP/YPiLBpJW9Zl+Ai47CP1j4lMrGHbxdxm2DyPxmkAAC481rvzijkal67IcAlBEAAaGsMPvLheQ/eSFPhjzJj0taP3K6chEMhDf/5UjAVePvm9PplmpnFpCYFEFETNGSCz340s/06GwDIXAOGACPCVlyZcv/t/fH1SzRNKgekQAS+6RravCFNeZIXiTgihdpNuf/mbuUIZubJ+mhEAOCkTZ+7X7a2ZW3bvGRDgJHVMwNAS6PkgJqak3/4Ubcu7U/WPYAIRCwEP3qHVI4NRJeaOUqiztO2DZnrlvnMg7USk+V5f+RmeuCeCihQVY1VnTQ5B0OAUeIzW1ZJy5ZU0Ddcm3j4DguZJyUuiYAM0FIbLm9JkE+jGThI2omrm68VADBZiWFm2Lg0fPS+pCOl9qi5Od5cG8BU+BmGALMdrkW2o4CANQgpH7wrfn1rOCnKkgEQ4BPvxaraOPh6tJ+IiBDAPbemltT6zIyToaUTtn70TrupKcE+I4ICyCbNSzcEuCQ+AwCrFwatK+MUslTIeWpsTHz6frcmGTJflb4UiMy8eqF/27YMFwlHd3ARkQOqrY39xq3y6lNiiCCR378V7701RUVGACSuyFjbVqtJvGEMAeYOaJjMoQTdp7dvzTx0CwAAXkVYhgAQ+JEdVnWNA/pyeh1BAd62LdnaGFyNKxxVHC2t05/7cByEQk2Ag0JPJttsCDCiA7B+qUrHFWseejTa53/zUPbe60OiK5RFRADmDUuCm65PQHh5IiEia1rY6HzwJguYr+zyQURmmJfRf/JJZ35jAjwdfa4QAIwrWtzatPGDDQEurk+D+dXouALO60cUAAFXZ50/fDjeWBFcQUQIAZhBIt13s11f64AeV/gdCSWK27a6qxeGQ2ebcMaN4WN38E03ZHRBD9050X9q5qmEE5qXbghwYQ7Y1QsabSAe/kSkRMrpxS2pf/eQlMhXxqv1S/TNm2LIiIzj5A17vKQ5fsdmhRM3V4RATfyeNu9jH6rUAyzFhTlt4soUNtULU3hnCHAB6rNhc7MNLPDCRyIkckHftj370BWlhxXSnVvUgsYY+xOxZpgRxD03OcsXhFeQcKjLhH/waDplK3GJq8shzKu0l9Qb68cQ4NInoUeRUYRUXD1yb7xpXjBRo7ytid67LQaEE9K3KJCLtGRJYsdGKXBi8VAl6KN3y7aVcQ5GiDghABFLgYjGBzAEGIZrl8jGWouDEcQUGcmDttbEp++z0rHxxg8R0ZJ8z1Yxf2Gci3rCcSRiDsVDtztN84h5XMYTIgDDrWv1R+5KWqOU8zGxsNTaNjvthMYEMgR4NwSUjmPckaMZ5QKZi3Df3dkHbubxqGREZOZVC+gDt8bZhysoLUWJ7OsFTekHbgKJMI5PBGZoqdP//uPJqooYjGFxIWbTGHPY5IMNAQYlIBsL17YqkGKs/BBxTKhP359cv0Qz89i1OpHnubmNauoT5POVPWYm4BDv3Gw5StPlcgLMkI7x73xQLW1J6qIeXfoBAl7eaDfX4ZWFmAwB5iAcC6oqJQgxhkSgAC6EdQsSn/qASrnEo8fREUETxx19zzYHwiuPtkiJ2tcLm5O3rQuHRgmNEci65Vq679YUFUmOrdsZsmlMxcCkAgwBBuE6HHPwsvpQSNS9esctlR+5WcPol0D07x/cEq5enQ09kvLKpQw125b9sbtdR2lNI1s1kfEzv0L/h0dtYdt42XATM4BIJVCgiYSWPQEiAWipF6uabQguH+KRgnWeP/2R7LXNgSaWl3AgUv8ZN3z4vQnQQl6diEmF5Ok1qzP3bgoBQACOnGsD/tNHcf6CLBdCVHiZOKlmK+VsXiNdpbHsvQBhsmAAkE6AUuPMUqEgrq52/ujR+KKaUF9imkci9cA2vXx5kgONV93bJYAdSz64I56Na7o0CosggD92J912UwX7JOV4f2wqjrZlvGBzAzDELdq4Wqr4xW2KYwXpC3TT5tSn7pEWEvO7YoQIxFyfCT5wR9JCiZPhZEYloteuTO5YTwAwPB8tBDDD1hXB7z2StqTE4UcZ4wcyQ8AbWp26CpjE1jNDgNnaCozAljrfNz7+BpcC3HdH+vZ1+gKHkwEA3rsJW1sSHBJOlnARxOLq3lti81LhkPONCERQlwo+83CiIuNCMLE0tWMZ+7/sCYAIzJxJwuJ6CZomUOyDAJpTSeu3H4y31A1mlKKhV40V4d3b47YtgSY1VhvwhrbYtjXvJi6YQQD/xp1q85oEe4RiIleKz27CWtZo5N9EgQCycWxrtmCClZcogD1euyb1oVuURIokEhG2rxNrV8Qg4Emd6wAccCxl33ezUzOso/f6FfqBHQmp5MTaWxCI2K2IrWoGJRjL2wYyJhDUVhJLyXripfeaKcCPvz9x05pB+avLhO/fbitXcciT7F8icBG2rItvXDkY96xNh799v9PYGKcxu8xG9nwQIKSaCqEkl7klVOYmEErkjasgWR2jcMK6ECVioB3H+dPfTrY2BgDwnrW4vi3BRZ706AoiUKCdhPPw7SppawD4vQfE9s0Z6g+vIM6ExBDittUqaXOZ+8HGBAKmK68JQIHgU0tL4vMfslpqiw/eaivXGmc0CSY+WYjztHVj6vqVdMe68CP3ZDlEcRUj7IiAudzjoKrMPeCkS1vX2BBGHixeGQe4V9+yORMDr21xHDyWU7TsBQGIlOt85j5ZmbKUsnUhvLI0sxBIAdXUJ65f2fnYLhGV7hkClGMSAAXWZQH4KooCEBDBAXHzDbUACJqmLruEAqEYXtdWCYjg6ysusojywW5KVaR5MDNgTKDyxJomnaqOkU+ToLanzZSejA9CYNCwYYUUkQ1oCFCev/niBs5UuZMTtOFZ1wUhVi2UgFzOm2lEmc+Dtm2AkMq0JIZYS5F0wYRBy9ED1sQC6Lb1FrAow7JgKVF7tKgpuW5xMDQd3hCg7CYiZuMCyjgU6LgiGWNzA5TpOozrW8PG5qQO9NX0rMxqE8iS4rb10coMNgQoOyQdcmICqKz9oGzK+ABQppMg6qpEmZeCAUEyYSXLeHOeKOd9MDeuVpYly3ZSuJRIAS9dEV8xPxiaEW8IUEb2TyIVSX/5XgJIrCRUpbFsR4WKsl2H0bogXLI0wf6EWsHmnhsMqYTaskqV7Yyg8n35RGxJMOPRhABEUwtUfqNQVjeLuCOQyjwKzqBx8SKnIh6W55wsUbYhoBULMRZXZb4qCwUC4IIFdk0mNDdAGSHl6qoqG8g0BAEwJBysq5CGAGU0CauhIlze4gAjlj0DWHN9tbVqUZnujFFl2wYZEhCBQDMckihkrcF0hJWRA7C1TTQtshF0GAZcrkPCEZCBlZCYsrdutv/lee/sgMIyi4diQ1NruS0EYIBVC/2W+boh7u5YnHWlLM8ckGZ2JO7pyO3q6O/og51vWv1FNDfAHBd9BhCI3V1J26ncuqQ61W2LclN6cMEG71UEA0HfWyfPAuUA9NB6G3MDzEHpB4CWbOzGxuzdLRUtFYlcGBaDsMzHAigpko7Ke+FzJ/p/fKhzz9mBfl/j7OvxNASA0QofognOkHXUexZmH1lV25hyNVHe0yxAlv18cAIgzZYSCVvmfHr6ePfX9nW83V0Y7JqY63fBHCdAdJsnLHHbwsodS7KtlUlHYS7QzCPstijzRSGa2FVSSTzd7//qWPe/HOw6ft4nmMMckKlszRzefgcAizPuZ9c3PLyqoS5paU1FTRJRGOm/5HEJRE3sE2dsa21demN9Mh/S0T5PM4u5Wy00N2+AyOKPW/KDy6s+3lbvKlEMNAHgSJVvPOwvI/5fMexrsDxuAwJwJNpK7TrZ95e7jh3u9djcALNI8QuE1qr4n2xtev/SmiDUfqgRcbj083mZRgAFIAAEgkJQCPLCP0pAtHRRIiAMriiiOU0GBBAAAYEX6oUZd0dzZS6kU/2+p2nuXZxz6gYYVPxK7miu+J21DXFL5kKN/G6vEwMQvyvcwEwAObai7+wgOcDqwr1GzIyVQlcqHTIqoDiHiMgAmjkEZB5cCTxXoYktKRO2eOJIzxf3nDja5xsClHS0Z2lF7MOttbcuzKBAP9DivOxHhqxEsBGYoZdlnuUxcvpJHCkOzsbsk27hkiHpRJRWmCQvQEgIUe9wjfBrZZigMC1CBvAZQ2acu1VFxCAQYpY61FP45/3tPznUrYfF1gwBSijGf2Nj5veuWzA/ZXkhBZoiT5cAiMEVIAHyBCfZPardY4Hs87mgXD2sCEYpJQReNCQRAUKtSeuocI6IXCWtsFjlyAVW2CwLteDHJHsMIc3loCoxxG0ZEv3g7XN//fKpkHhu5MtmPQGi1yAQH1hW/Zsra2qS7oAX4Hk1rgEEQEzAOW3tDpJHye4shlrag9sxpEQcpvGZRxwRisCDC8CQmZGIiTQRAYDLQVXMWibya2R/SnKRQM/dAKtmtoWwLfHTw93/9Eb7wZ7iHLgHZrcTHEm/EvjvNs3/rWvnA0Ax1PK8SDOAgxCCfCZI/byQfseXBZDCsqVQUkop8JIOKLxcTBUHmSNQSiUFamH1h3CogAchHTI3yMBCCOfo3i2BSAy+prbq1PUN6dfP5TrygYkCzTDmxazPrmt4/7LanqKPMBjg52i/NOLh0PpXr+L1vGJp2bYSQuK7K1WuRkjx/I5VlAItpQoEb+ahW8ZqkLIy1IBzctoEIiCi54eZmLWhNnWsv3gmF8zqrrrZSoBItlZXJ/78puatjdk+L1DDFL8EJhCvh4mfFdLtRUrF43iJcT+pZcUoBNpKnciFp0QsiVQp9NxupPQ1ZVxrR1NlSPDGuRzxbGX7rCRAFIhcXZ34T1sWtlTEewv+0HoLZkBgAnzSyzyVj7GyXMeh6YjaIyA4tt0X8D7ftgUsUL7mOTt1WSAGRFLgdXXpkOjVs/lZmhiZfQQQiMy8qir+f21tak67fYVg+GhbQogJeFWnn867tm0rKaZRNyEAKCmJ+ZhWTTKsEBRFSOcuBxgRrqtPA/PujgGBOOsGS8wyAkRhh5VV8T/b1tSYtAcCPXy1kQaIIbSz85NeR1uOlGJGtJKSItB8FmOtYkAJpLmbMxaIITEAb2zICKCXzwzgbKP7bCJAFPNZWRX/85uaa2N2/kLpjzr8EfkFP32EXGVZM5eiRUuKrmKYVbjI8gM9l+ftiMG8OG1syCDwKx252eX9zxoCRNK/qib+Zzc018atgh/KC2caEoCF0M7OMwNuIJRSYgZfBAMAYB/IpTJvC6A5XUUX/Woh0Yb6DDO/cS6n2RBgCnK9bVXxP9nc1Jhy8pdIfwQLYZ9O7PedGVX/5yMlAvryXqMDdSr0ae7PXiYGBr6uLh0Q7e/MzxYOiNlSoJu11WfXNy6tjOe8QAoxOlWodMxQgchlM3ZTIIaaiemT1zRsakibwViTpvsRMGmJT15Tt7om0VP0xSjTnHGwrQmJqER6mIhJcxmN3ReIxZAA4NNr56+pTuBs2L0nSv+ZAvIHl9V8aFVdPtBjBJsJAJjTQttKEvOMc4AZHUum0dfltIVVIub9sDnj/odNC2JKMpf6BsKS9gGioOfm+vTvrm8gYs2XsaSRIS3oRCh7QimlnEHPE4E931/p6utUzgMuqw5MgegFuiblZh350ukBLu3BY6KUjR9iztjyjzYuSNoq0DR2sTECBIAJ1GucEHmGixSJwUJap3oBy3HmkBCY8/wHWmvvaalkLGn+l+gNED2whCX+0+ZFK2riUY3nOJtZKzHsErH2IllKzUS4lpm5WPQ2J7zVqlgs2/ETiL4OV1UnD3YXTvR7aG6ACYf9Ee5bWn3zwspAkxyfMSMQQkZX8DarJ81+Lp9H4OlUwdEC+oGBfFMMt9j9AbMo4w3smqA2YX+irXZe3GJzA1xB1P93r5vvSAxpAo6UQAgIUlLXKuhm2RMKgVFfJE7DtpWQmEJ/eUzf7vbGkYjLegurQCxqakzFPK33dAywIcD4Uemqz6xrXDMvMRBoOXE1HAJWCb3SCQtCnSgyCqkAeMqEEYEFgBeEQHqrW7gtNhCHUAOa4UORZbq8Ir6vs3BqwEdDgHFa/xtqUx9dXVvUBFdUzIkABCCBlqhClcUnA9nvh1IqxOgymdwXQWFIRc+vccX73O41dh6ItBH+dzuqqSruAsJLp/tCMgQYB+qT9n/cvLAyZnuhvhobmgCIuUGGy5VnK9kdQMEPNAMzIwIgisFbASe6YCaaFqG1DsNQ+36lBVvihVvtzhqpAwaj+i/y5gqBXlYZP5MLDnTlS23InCrBwP8dTRUrq5OdA568uikLCACIRYakDG+RvW2WOs7uOzp2phj2BZI4amlEpVQ0Fe4iVwHPyzsxMzMiE4HWOhqFoBCyGM53eZHymnEgI6FI4NEMxXxQAAIwA53PujECMqAYbOdnmtlwtgD4SGvNr4719HphSY2jV6Xl+zLPi1v3Lavq94JJmbODABIgJA4Qq0RQh+Ea0d+l7GPkdpE6WeQcyb4gkm9k5mjWw0UKTAgRqXwFlNReheRqEdRKf6ENlRZYEj0NeR1Nj8Npj5Uhac1eHlgDiGGZQgTgQdFHgZYtpGKYGSZIgQN+sDgbv6M5+60D50QpzVNRJXVXEvO9S6saU/GuvKcmr4gmsqM8Qg9BAdYIv1b4BDhgyTzIY2E0JQWO+7KfFIZeWMwLZbv1i2RFjaVk26qVtmNrrR3WNS66Z4+ro/sQsXDmRKGnM49COq6QEoimV/SF9goQ+qDs2KJlwnZkIhNfvua8dmUAKB476J87yWHonT6m8/0glXBcmIlteEKIXKjvX1bz88PdXZ4unZlCpTIXKHoiDQn773csS9iSiMXUbkYZZD8KQAZkBik8DWGxoDIVyeVr7aVr1MLlMpZEhFQqdcH36yAc6AdEv7erePD1gf0vFw4f4NAXbgKAp0G2UAgKAvaLTt2CROv6+JI2p3ExKksoS8QSF/ymfpGKedY66OoYeOPF/KG9xWNvo7LQdoB5mmmgiZOu9cXdx7+696whwMgE+PTa+kfb6vuLgZyWGkoetJYRAMgrWG4ivW5b5Q13WRU1YDswzAiL3hYO7pUb5gszUzFfeGd/1zM/Lrz9OiMIy566V4uITEx+3qqqz269M7P2RplMobIu3gF4qc8OwGFIxXzfnud6nv+Jd/qYsGyQYpqNcSnFqQH/s794uyMflIgnUBJRoOhZLEo7n1k335rG3OlgvW4YoA4z195Q/5HPpTdsl6ksC4UX9ndH7nLkF18gVQDCsu15DZm125zG5qDrrH/uJCiFk59iR0Qkv4i2W7X9g/UP/k5i+TXCjcFg9wMOH9zz7p/hxBAoHDe2cGlm3TaVrvBOHtH5PpRqOksGNXC1a/V54avn8iYMejE+tKx6y/ysT4TTtyYUqZhX6Yp573u06tb7rWwVAGMUDxofDQcDnsyAaNc2plZvAq294wc5CFBZk6bjEJmJCrn4klW1H/it7KZbhOMy02AsdzwSPDQCkhmVHWtanmhpC3vOee3HUAgQYjonBmQc+dzJ3lxAaAgwhLSjPtJaOz/l+FNp/V8kE+QVEivWzrvrN9Nrt4FUg/J0BTdQpG6Zhe0kll4jUxV+x4mwv1soexI4gMhaA3Bm0y3z3vfR2MKlDIx4FUeNBDFTmVh+LQB47cfYLwhpTZtJkrDU/s7ckT7PEODdrOy2xvQHl9fQNPVPIAjUhVxm3Y31D37Gmd8E0fSeqzS+om8Xwl2wJNa0onB4f9DbKSz7qnzNaE2dDmru+HDN3Y+oZBqYx6v1L0tXx00sv9bKVOffepVCP6oXmfLEMEPGVZrhxdN9pTBUsSRuAEuI+5ZWXVuX8sJpuRZRUCGXWf+eeff9lkqmL3IWJ6UZTGUq44tX5t7aQ7k+VNaVc0AI8grz3vtI5XvuxWjM0WQdFQf33TgNTVamKvfmK0AhCAlTH3kQAhNK7jzd31kMTTk0AEBdQq2Zl2KeljYWFOQXVLam8ub7VDI9JToPkYmchkXVt95PYUB0hYOBUAqd60+0tFVsey8INSXV24AAkFp7Q/qarbpYmI4YLoIX6rqEvTgTM07w4EV+bU3iA8uqgukY4YmgfZXK1j/0u/HFrZHzOnVRXadhkXQTubf2XLigbLw/QRcLiZbVDb/xeRlPDe4omLLEQqx5RdB11j99BKe4iwgBiCjhWJ7ml9r7A132N4Atxfr6VNxSoZ56+4eJmbM3vDexYu3kWz4jxF1k5vpbU22byCtO9LO0DmQ8Oe99j6hM1dQRdchmk4l09e0Pqop5HE65WcKIxZBWVscrHckww13zM04ATNmypSKGiDDllQTIYRBb0laxdcd0lQOwjCWrtn/AqqrjwJ+YEAdhxY3vcxe0TDVRB38+kdPQVH3r/Tz1XTwC0Qt1XcKqiztl7QNE5VopSy7JuLlAiynesIXIIGTl1ruEm+Cp1qnDHE23cUmq7Xoe/7QiRA58p35heu226fBKI6YKwcypddtijUso9KeUAwhAmhwl19alLtxRVW43ACICtFS4GdfyQz3FHyW0X4wvbk2svI4nPrKcmbXWUQMAEU2s2AExs2m7la1ircf7YcCpNZvtmoYruKaiRoWJHnVwv7LtVr7nfRyGPPV3DjOsqHJdJWZ2dtBMEkAwC4FrapLTMEGJgVGoypvfP1Enb7AKCFFKKaVUSgkhEJGIxyVbkTdcvzC1ZjPocTWKsQ6dmvmZ626+AtGP6i4vPer4HfdE26b44lXkFXAq08MoMBeEKyritpjh/piZLIfWAGlLrKiMFUMSUxr+QeQgsCrnxRavnGigCRF7e/sOHDjw05/+DBE9z2ttbd22bWtDQ71lWeP/MYnla7uf/xmPyxzXbuMSq7puotY/EXV19Tz99DN79uyxLMv3/a1bt6xfv666umpw5fdlfxqzUFaidV3u4Ovg4BS3SnLSUWtqEk+d6B1MSpQVAaICOBtxScYphuGUTk9GIXRQTK7aIJTFROPRbZG4dHV1/eAHP/ryl//3G2/szeXyzATAjhOrqqp86KEHP/axR1pbV4zTuogvXW3Pa/DPHEM1Vm4YgRkx2bpuvCJ7/ssOHz78ta9945vf/PbRo8c9rxgpdNeNt7Q0f+ITn3jwwQ/Om1czLpsUMdm2sfMX3yMdoJBTJJcIoJlStrOsIvbUiV7BrMstDxC92MqY9b6WKimmeKciE6KoufPDVnU9jKNlNxKpjo6O3//9P/yLv/jvHR1nXddNJpOJRCKRSFiWlc8XfvnLp37+8yeWLm1paVkyHisIpfTPnS4c2iscdyypIq0yVdV3/oZwY+M7KiGK1157/eGHH/32t79XKBQTiXgymUwk4vF4QgjZ0XHuBz/44f79BzZt2lhZWXEZUiECA0pZPHLAP3NCRG0DMEXD89i15O4z/bs7BmDmGoVnjABRc/SO5spbmqqKQSinMstDnucubKm86V607HFK/9mz5/7gD/74O9/5Xjqddl036paMwMxKyWQy2dFx9rnnnlu+fOllOYDMgCjdeP8rz44R1EchyPfS12xJr79xPOqfmRHFrl0vf+ITn9q/f39lZYVSioYBAGzbTiQSe/fu3bt33w03bKmouAwHmFkoi7x8bv9ulGpKswEAkLTEY4e6w5nzg2fMCUZmAMi60hJiqs0/1r5d3YDjMNmHdP/nP/9H3/72d1OptBDi0kbhKCiUTqdOnTr96U9/7qc//dmQuzxGnZxdu0C4CR6jcxIRdGjXLxpPmiI66osvvvipT/3O/v370+m01vrSo0aMraioeOaZZz7+8X978OA7Y3djIQIIYdcuQKmmummLiNOWVOUbBgXIBwTTcfvhOIsRmDkMwy984f/95jf/OZPJjC0rRJRMJtvbz3z2s58/efL05dv8iFCKy2QDUIxztw0injhx6k//9L+88cYb6XSaRudVdH2l0+nnnvv1H//xvyei8XjDICM3bWpd4SKxp6kcCUCIEqGtOu6FNKXrjEhroZzkmuuFfZm4BjMLIY4cOfqVr3w9lcpeRqmf50A6nTpy5MiXv/wPQ4HI0crjZCyeWLWRiqNEGBEpCFS6Irnm+nE6Kk899dRzz72YTI4l/cPVbSaTfvrpZ370o8fGPioAOLWNsQUt7HtTF5xAAJ+52rVWVsWmI9tdUgSIJqDYQrRWxfxQT/kCLQRhOeMM+X/xi1/q6OhwHGecBoDWOplMffWr/3T8+Akp5ZjfhcK2L3sDCHs8BQJ85kzHP/7jV4MgUBPJbBQK3te+9g3P88TYoTAhQVpTGpoUAExUEbOXVsZncMm2mNnNX4WQp21hC4xD/Z871/mjHz2WSCTDcdeEMbNtWydOnPz+9394+UuDx2FUjOOoALhv3/6dO3cmEkka9zgWRLQstWvXrhdeeGl8R4VpyAX55WkCQYlNZ4+k4dlnnz9z5oxt2xNNwVqW/dRTT0eJ2Gk4qtb6qaeezucLSk3AVWVmpVRXV/drr71WIo8dmWd2juTs2BI5eTNQLoM9e14JQ30FXTJSinfeOdzefuYympWv9qRR8CeXy7/22utSTjh6LIQIgvDAgbeKxeKYbgYDQDnsNhPlMqFVWZeVDGZ+9tnnlbImGv5jZstSx48f27nz5bEJcPn2SBSXPSoi9vb2vvTSrng8QRMcR4eIQuDu3btPnjw11lGFRCmB2RBgLkwnZh0Ujr4FfNmisKsZVxYlNnhUexqRAq94/CBaoxCMGYXQhYHCsTfHd1Xw1ThEo/6mzAAQ9nb659pBWXOeA2VAACFAh96JQxSMZ0EDTpGbjYigw+KJd9Aatb4ApeTCgHfinfH5oHg15xzbdtL9PUHXmbHLlgwBZs3HczRHZBzq/Spzn2N/O4UBSnkZzT3u+rOrOSpfrpSbdYhCDhujOtVdIeVKAJz6GaDMgLZTOLxfD/SN/awRga9iejiPLlbRv+cP7An7uoVUMMaXKTVw4JXIHBr7s+hKh1FHv+aoRwXgIMi/uYcDX4jL0XVyqsK47AjAAAIxIN59JudaU+xsMQnL9rvP5t5+DQBGK8WJBGLr1i1BEExUJyFiGOqmpoXr168bQaWdLz7rf+3Xl5kISySUXTzxTvH4wdGOGhVcZDKZDRuuy+fzV9Daxgzr1q1taKgf7ai6MJA78Aoqa0pL1AhACnE277/akbv6u3dWFsNp5uP9RUuIqf7lEQCFGNi7k8JgNOM3OsPy5cuu7ELWWtfW1jU2zr9UqqKOsuDc6cKJg2jbY68RQET2CgMHdo9hGzBzLOYuXbokDCfMVSISApubmxOJxGhudfHY217nGbTtKd2mwQAScSDQx/v98jWBbCmmJ8mFtpt/Zz/l+3GU5qNIknbsuKO+vi4IwgkJlhDC84q33XbLyDU2kf1z8A3d142Xa3JnAAbIH9w7VtU0om3bd921w3XdcCK91IgYhmFlZcWGDdeNrHSZgXlg/8sc+Dgt/fgK0SpTHwARALoKYTHQONWeFrOQkgt9Pc+PWrccmRaVlRU33rgtn8+Jcb/+SKqqq6tvv/3W0cJQHPh9e55jFDyuoyrv5DsD+3aNFguKyLl06dK2tlX5fH78uecohdza2nrNNWtGi8P6XR0Dr78oYnGe4oU3yCARu4uBZijHpvhoCuIzJ3p7Pd9SgqbhElB2z0tPhD3nUIjRvA4p5Wc/+5lUKjl+T0BK2dvb+9BDD7S1rYoKii5V//2vv1A4vH8M9/eiQJAuDPS+/BT5xTEMtoULFzz66G8yk55ALQ0KIR555OGqqspL22Kio3U//eOwr1tMfQaAmOK2ev5Un08kYMaWZYgZHw09TYvlmFGqsOds9/OPj5ZDigYorF696oEH7u/qOjcezSqlHBgYqK2t/dSnPjnqEPZivvflpyjwxjuGH0EolXvzlcI7+8e4BBDxrrt2XHPNmr6+3nEetbe3d+PGDffe+75L70BmRoH+2ZN9u58WjjveCS6TsaMBynY2KCIC8JqaxOKKuBdMz25pDDpPxxYtsypqRjOypZSrVq08ePDQ3r37YrHYGHpQCFEoFJPJ+F//9V/eeOMNI7QaMgNA70tP9Pz6cTGh9kIhqZijwkB86TXCiY12CWQy2ebmpmeffb67u9u2x1rNJKXs7e1btar17/7ubxYsaMSLxlExIwD5XsePvuIde/uytRiTs6ZNYBDSP+49057zZ3Bd0kwSQCBqghVV8Wtr04UgnIbdSCiEHuilwkBy5XUjvuZILLLZ7JYt1+/bt//AgbficXdEwRJCeJ7nuu4XvvA/PvSh+0cMKQKif/bkme9/Wff3omVNcDS05Z06YlXUxBYtH5GrkfpYsmTxypUrn3jiif7+nG2PXGRhWVZPT29r6/J/+qevtLWtHLknGLF/z7NdT/6fKe0DHu7rWwJzvv6HN9qLM7o/foanQxNAqPnWRVnGKR4MMawczW8/Svl8fEnbaEOyoibaG27YumfPq/v2HbBta8jGiHQnM+TzA4mE81d/9ZcPPfTAaNIfdHWc/vpfe6cOSyc2cZMaUcrc269ZmUq3cfGIUhs57kuWNF977TWPPfav3d29tm0BiOFfScS9vZ2rVrV+7WtfWbWqlYhG8FIQB/buPPMv/4uC4vQQgIgyrvPk8e4nj/cyz+S2vBk1gQAAIKbE9qZsTMlpWg+DCEIW3tnn1C9wGpqAaETlSkQVFRU33nij49hHjhzt6+vzfT8IgiAIibRS6uabb/pv/+3/ueeeuweX1F1oUTAA6LDjh/+7f8/zKpm5woiKkEA69+ar6Wu3yERqtHuAiJqbm7Zu3dzf33/8+Il8Puf7QRCEQRAQUSaTfuihh77whb9atmzpaNLvnzvd/t0vBWdPCjc+TcU/zI4SvzrWs6t9AGZ0XeQMr0lFwKQj/vOWpvcszHbnPTkt29oQBetAJtN1D35mcE766JX3APDmm28988xzzz//PAB6nrd06dItWzbdeut2IeRoI0ZYh12//P65x7+J0YqkK5UqFIKDwFmwpOHh37Oq6hh4RK9x6BgvvbTziSee3L//LaVUEPjr16+76aZta9deO8aYrbC/u+P7/9C35zlhu9OzRz6qA5AIv/2zt9/ozGOZE8CS+Ftr6j6+ur7b8+V0xQSilaMyma394CeTK9YNLo6+RD6GBoOOnlUVlwqi7u/peuaxzl98Dy1rjJDrBDZlFHKxxSvn3fNRd9HywUTeRI566f8anMSK6J0+eu7xb/W98oyMJ6J6wWl4+Jo5YauT/cXff/LQ8X5/Zgkw8zvCNDMibGtMW1Jomr7hAMKyqZgf2Lcz7OuOt7ShsobE4qJo46UCFE0Wucjsib7aaz/W/p2/6931KzEZ0j94DNsOO8/k9r8sHNdd0BLNmBjxqFEe+mJZvzTmgwiIA6+/1P6tvykeeVO4sWmVQYaEo35+pPuJYz1EM7wuuySW5BHw+tpUXdLxNU3fnmxmlIpD7Z04VDi8z6qqsyvnRRt5R5StUSt4I32MCAC9O59s/+6XvJOHUFmIk1dKyYDKomI+f/AN/+zJ2MJlMhYfnLh4ycHGc1Qq5M/+9BtnH/9n3deNljPddZBSMNPX93W83V1EsyUSAHIBNybsdbUpn6Z7RB5KiUL4ne0De3eGvefseQ0ylkQUw+yEkVpPmAen+yJGe3zzb7965l++3P3sY1TIoeVMRX4HpWKi4sl3BvbuZNL2vPkXDFCJjjTyUc9TBZG8Qt/OX575P3/f//qLyISWPf0VAElLHunzvrP/bI+vwRAABmNBeH1D1pZIM1EZgsqCMMwf2tf/ytM616/SWRRCWA6MNk8OEQBZh7q/N394/9kff7XzZ9/yO04IZU1pKy0iolQ635/b+9LA3p0AoJIZBETLHvOowIEfdp0d2LfzzHf/vueFx3WuT9jODM2iQkvJZ4/3/uxoty6BbrMZdoKH5qQ7Ev98W/PWxkxx5vYGopCkQ/YKIhZ35jenVm506hcBgF23YFh7ClIx5587zUSFwwdyb77inznBOhROHAQC0TS58CjI9zj0VbbKXdCSXrNFJFLCjtk1dRdEeHq7w74u7eXzb72We+vVsKcTEdGNA9OM9DoygJJYCPhPnjn8Ynt/KWheBSUwrgQRPc2vnOnb0pBhZJyhUcFMGoUQ8SSHYf7QvsKhfSgVALqNiwdTZgyAqPt7/HOnGJHDUAiBtitsh4mApm/IF7NGyxaWrXP9A6+9MLBvFzIKN+7MXzjodzAAgN/ZHvZ1gpDs++i4wnFRCKaZNDxsgQf6Cm/35Id0X7kTYChO9/iRnruX1MxP24FmMYNHYQYhpJsA5qhDsnDkLcBhql0ooWwAEJaDgMzERDPCVwZAZQnLJk0ATIGXf/uN4XYQKltYLiNI2+VoFATRzL5qzfj4kc6uor78LOGy8gEEYi6gmBSbG7NBGCJiKQzSioIqaFmoHFT24B8ph0VXuBT0B2LkHki0hp1T2ZHlhoClMNxBA9hSvNWV/5+7TwXEaKZCXHoJ/OBQ57GevKWkhlICMzAN+1Oqk0IuPmdpHRWZLCF/eOhcPiCByIYAF3eIAvT7+rtvnUtY1kzf1AaTr/4dS73ZNfDTd7pnsAW+pAdjRTNoHj/c81bXQMxWRGzkZs6AiVwpv7X/bFGzLBn1X1oEiMJBfb7+zpvnEpZVEua1wWQgZM669usdfb863ocAupQMs9IajUjMDPzk0e6nj3UlHFuz4cCsBzErIQYC/dV9Z/OhRjMa8bLo8fTX93fkA+1KSYYDs38sfda1/vVQ5zMnehGADAHGg9c78k8e7bEEopGgWa3+AVxLHe0tPPZOV1iSyqwUCYAABa2/vr/9aL/v2uYSmMVABgnw9b0d+zrzaKZDT6BiFvBwr/eVN04xgSiloIHBhNR/2rWeO9n7kyOdJXvIUskEj3gPHOv3Mo5aXZP0Q576MdIGk+z7Okoe7fX+5+7jJ/oDLNWgnijlhV7FkP9m96n93bm0q0KTFphdxg+gFOL/23PqjXOFUr7DS/cGiC6BgHjfudzG2lQ2ZoUhobkIZgM0UdK1/nb3iccOdwFgKXtxosQjaALx7e7iV/a120oKieYamA3Sz9m4s7u97zsHzobEJR7DKOkbYDA9DHCwu1gIwk3zUxrKZHvnrJV+5qSrdrcP/JfnjvT4Gs2OsEnhgGb+4cGuZ0/0V7i2iYqWsPRTTMmcr7+4+2R7PhCzoZql1G+AIWegqOlQT6E57TRXxovTNEnXYGK631XSC+ELu088d7KfZ0kt1+wgQMSBbi987ezAsopYU0Ws4IcmTVxS0m9LDEn8j90nfnSwaxbd0bOGABEHen2960z/isp4UzYxPQOlDcbj9UoBiPK/v3TssXe6ZtfhZxMBokbEfl+/cKp/VXWsKRs3HCgF3a8EKin/4oWjPznSPetq2GcZAc53D+sXTvWvrIo3V8QLoUbjEMyg5SMEC/y/Xzj2k8PdAmZf0crsIwCf58DL7f3LKuOLK+K+JjaxUZiBYoeEpXzmv9x5/F/f6UZEnoU9TLOPAEO9Y/2+fq1joDHlLko7xKCZjTk0nbo/YatOT//t7hM/OtSFMCulf7YSYMgf6PX0i6f7PE3r6tICODQcmJbRE4SQda09Zwb+66+PRhHP2YtZTIDBzoGQXjub87TeUJ+WKKZ1vnRZKn4Azrj2K+39//n5I+/0eDzLH/bsJkDEAWLYey73asdAW3W8IR3Lh9pwYIrCnbYUrpJfevX03+w+dbYQIuJsH10w6wkwhFM5//VzuZWVbn0iRgwa2JBgUiuy0LWlF/KX9pz6xoGz+XCODG6aOwRAxM5C8PMjPQJhaWUsYYuAGBjMZXD1Zo8lhZL4ekfuz3599IljPXMp5DZ3CBDBJ97Z3n+0J7+yJl0VUwwQaOMZX8WkYICUYwUafnyw88+eP3oy5w8uKTMEKFmXAAGO9vu72vtiSjRnEylbFUPNo++6MxgRIbFrSdeSh7qLf7Xz+PfeOlfQhHNuXNlcI8AQugrBrvb+g10DCzJObcIhgFCTMA1l47J5gICTjpUPwh++ffYLL594tSOn52gR+sxviIFJ2jwe7X1gZiINAMhMwAhYk7A/sGzeI2sWJB3Z74XEIA0LxrT4Y0rFbPnM0c6/3XX0YE++EBAwD05aRxRCvvuX2X+pzkoCRLseNIUAwJqIKfqnC5vFBnc9MoBEXFWT+nBb/U0LKx0hPT2ozgwRhqe3AEAItJR4++zAN/ad+vnhzmI4fMD6u1fAYOEJCgQQUgKgEAKFhFloZ84OAjAzADMRkSYa3MgyTOJxXEEigM2N2c9taGrOxqUQfkgha1H2ngExI6IlUAnR44U/fvv0l14+UQgpWpLJ4yLO4FuIrgUUIrocLto2awhwJTO1iSmSe2YeXAp0Rbobz281jVvi7pZ5dy6taa1KOUoWgzAkiopMy9DakQJtIZQUZ/qLTx/r+uHBc2909DGcF32+kotkkAxCIKKQChERS1fPlCIBmJlJa62JdCT0g3t+JiFXANFC9ypX3biw8r1La66tTSshvVAXwlAgyjKgATETsRAi5SgAaO8vPnm08/HDna+29w1tR756j3f4/YxCSKlQSCGEIcBlRJ90qHXIRDyYyp1kiRzc7IWIAPPi9jW1qY0NmdsX19QknFwQ5r0QEJQQMEfXtLAmS4qUawdEu052/+TQuTc7Bw505Ygi0ecpWNMcXQsIiFJIoVTkRhsCjCT6YRAtZpxqBzXaqT6Y4bfk8or4e5qqb2jMLq9Jak0DgSZmOYfcA2JmBluJtGOfyxd3nu77xeGzL57s7SoE/K4lPy3z/hCFUEpZWBpapiQIwMxh4Gsd4LQHZvD8OkglMG3L2xZXb27Mbm2sVFKEmkIiAkRmnm0lFcOWBbMlpC1QCDzUlfvF4a5nj3e92Z33Q82RuufpPxsjCst2SuEqKAECMAczJP0X5I8RiAGFQODr6jI3LMhuaMguyMbiSjKD1kzAmpnOtxxgSQo9MQtARJACBQolINB8ruC/2tH7yun+xw+d6ws0MyNHvJ7Rw5YGB2aeAEQ68AqlIFERDZgBEAExZYm2eamtCypWViebsvGYFHFLaWAvJGIOiZBBzHQ/ciT0QCAlIkYhHWSGbs8f8PWrZ/pe7ejfebL3SG8BEZkpGlZVCrU8zCyVZdlOuROAiXyvMJRdgZLoux/aWomAWOWqpor4gqSzpbFyYdZdkHTjjpJCMHEhDDVxQCz4XTaIKR66DwxEBAAohBLoKmkLEQKHWp8Z8E7l/NfP9L50qrerEL7ZlYtq15g5CgQzQOkEPJRlK8s2PgDoMAgDrwSTswKZGfm8lo/bsipmN6Wdqpi9bVFVypYt2XhFzFJSCMBCqH1NCOBpAubIThJCDMmcnEi45gKT+fzWZCGFEoiMCUcJhECzH+oDnQMDAe0/2/dWd+Fob76zEHTkfBy2fnxqYjtX6wZIIZXtIApDgCEO+AyMpWdd43khgmG5zbSjlMBK11pcEd/QkJWIyypjTZk4AWVdVwoEYC/QniZxvmuKiAN9eVFEAFuJ4YP2E7YCBEToK4TFMAyJXzjZGxId6cnvau/rLARFzQNe8O4SrkjfQ2mWLTMzSKmUbc+49JdWHoBI6zAgrUuTBhcEjoamICAigC0FADoSko5KWXLLgoqEkpp5ZU1iWWXS01qyIIS0oyrjDhGP7TYEoT414EUuqgD0WP/yaLcfkhL8WsfAm505AOjxNTCGRFGT7mCAsdRrlRkAUEipLFkyhXQllwmOaMBE05MQmJROtEjF09AVMfRqmeOW0EQCBQG0ZGOr52U80mOsORAo+oPgmWPdxFG4EIjZJxxeBjjczWCeBUI/VCgkpZLKMpngcV2TWgesNTFBJAoXZHJLlgzn+2cH00+X1OONT+0NGf3DnXIYVp9T+kL/rjYAFFIKWVoJ4CGoklWrStmgICqDY9JMTEzDSoNKkQzMw+pgRuArj9MqxwutmdmwF2dYWWik7IVAFFFJXCnY+rOMAO8qv0htSBX1AEQl0UyaB9UklzIfLlbVc6up6oIGDBQSEVCIKB9R2kI/mwhwkf2AIIQcjO5FTgITEREzDZkNE+sTMBi/uJ8vaovehxRyqC8sSpjMigaA2UqAS5pbAFFGsXH5rneIUfMADLbP6MHQCPNILWCGHiNfT8Pst0GnBQGktC7qhJwbtYIK5sxUoMj+lDJixGBpO+JglzDzu63D54PkfIFFzhOpp54donxRyd+ovwie1yaRTEg1ZNcIIYDn8nAlBXMX5y8KlOffqLyk7eaCemy6MAPLfD4Ue2mEo3Tnt10srDzolF74ZMQFvSnnW91Hd8nBEGAO0gPlBb++BGscBGAiumwj5xTlYFGIsZ3LqC330qXtOEdbfAwBppghOIJevGw4m5mmpLSPJ5BJMDAEmEHmiCnxFIzkQ1kuyjYwMAQwMDAEMDAwBDAwMAQwMDAEMDAwBDAwMAQwMDAEMDAwBDAwMAQwMDAEMDAwBDAwMAQwMDAEMDAwBDAwMAQwMDAEMDAwBDAwMAQwMAQwMChX/P8dgrX0cx0wKAAAAABJRU5ErkJggg=="

MANIFEST = {
    "name": "Iron Feud", "short_name": "Iron Feud", "start_url": "/", "display": "standalone",
    "orientation": "any", "background_color": "#0f1318", "theme_color": "#1a2029",
    "icons": [{"src": "/icon.png", "sizes": "256x256", "type": "image/png", "purpose": "any"}],
}

PAGE = r"""<!doctype html><html><head><meta charset="utf-8"><title>Iron Feud</title>
<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1,user-scalable=no,viewport-fit=cover">
<link rel="manifest" href="/manifest.json"><link rel="icon" href="/icon.png"><link rel="apple-touch-icon" href="/icon.png">
<meta name="apple-mobile-web-app-capable" content="yes"><meta name="mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-status-bar-style" content="black-translucent"><meta name="theme-color" content="#1a2029">
<style>
body{margin:0;background:#0f1318;color:#e6e6e6;font:14px system-ui,Segoe UI,sans-serif;display:flex;height:100vh;overflow:hidden}
#left{flex:1;position:relative;min-width:0}
canvas{width:100%;height:100%;display:block;cursor:grab;touch-action:none}
canvas:active{cursor:grabbing}
#dock{position:fixed;left:10px;top:54px;display:flex;flex-direction:column;gap:6px;z-index:6}
#dock button{position:relative;width:46px;height:46px;margin:0;padding:0;border-radius:12px;background:rgba(20,26,35,.86);border:1px solid #3a4658;
 font-size:21px;line-height:1;display:flex;align-items:center;justify-content:center;box-shadow:0 4px 14px rgba(0,0,0,.35);backdrop-filter:blur(6px);-webkit-backdrop-filter:blur(6px);transition:transform .12s,background .12s}
#dock button:hover{background:rgba(48,60,78,.95);transform:translateX(2px)}
#dock button.on{background:linear-gradient(180deg,#3a3220,#21262f);border-color:#e2b65a}
#dock button em{position:absolute;left:54px;top:50%;transform:translateY(-50%);font:600 12px system-ui;font-style:normal;color:#efe6d2;background:rgba(12,15,20,.92);
 border:1px solid #3a4658;border-radius:6px;padding:4px 8px;white-space:nowrap;opacity:0;pointer-events:none;transition:opacity .12s}
#dock button:hover em{opacity:1}
#dock button.hide{display:none}
#dock .bdg{position:absolute;right:-5px;top:-5px;min-width:18px;height:18px;border-radius:9px;background:#d94a3a;color:#fff;font:700 11px/18px system-ui;font-style:normal;padding:0 5px;display:none;box-shadow:0 0 0 2px #0f1318}
#dock .bdg.dot{min-width:11px;width:11px;height:11px;padding:0;right:-2px;top:-2px;background:#f0c96f}
#dock .bdg.on{display:block}
#pops .pop{position:fixed;left:66px;top:54px;width:400px;max-width:calc(100vw - 80px);max-height:calc(100vh - 110px);display:none;flex-direction:column;z-index:7;
 background:rgba(18,22,29,.95);border:1px solid rgba(226,182,90,.35);border-radius:12px;box-shadow:0 18px 50px rgba(0,0,0,.55);backdrop-filter:blur(10px);-webkit-backdrop-filter:blur(10px);animation:popin .16s ease}
#pops .pop.open{display:flex}
@keyframes popin{from{opacity:0;transform:translateX(-8px)}to{opacity:1;transform:none}}
#pops .ph{display:flex;align-items:center;gap:8px;padding:10px 12px;border-bottom:1px solid #2a3340;font-size:15px}
#pops .ph b{flex:0 0 auto}#pops .px{margin:0 0 0 auto;padding:3px 9px;background:transparent;border:1px solid #3a4658}
#pops .pb{overflow:auto;padding:10px 12px}
#pops .pb details.rbox>summary{list-style:none;pointer-events:none}#pops .pb details.rbox>summary::-webkit-details-marker{display:none}
#pops .gbtns{display:grid;grid-template-columns:1fr 1fr;gap:6px}#pops .gbtns button{margin:0}
#selcard{position:fixed;right:10px;bottom:12px;width:390px;max-width:calc(100vw - 20px);max-height:52vh;overflow:auto;z-index:5;border-radius:12px}
#selcard #play{margin:0;background:rgba(22,28,37,.94);backdrop-filter:blur(8px);-webkit-backdrop-filter:blur(8px);box-shadow:0 14px 40px rgba(0,0,0,.5);position:relative}
#selcard #play .hd{padding-right:34px}
#selcard .selfold{position:absolute;right:8px;top:8px;margin:0;padding:1px 8px;background:transparent;border:1px solid #3a4658;font-size:12px}
#selcard.fold #playin>:not(.hd):not(.hint):not(.btns:first-of-type){display:none}
#selcard.fold .selfold{transform:rotate(180deg)}
body.demo #dock,body.demo #pops,body.demo #selcard{display:none!important}
h1{font-size:18px;margin:0 0 6px} .muted{color:#8b97a6;font-size:12px}
.k{border-radius:8px;padding:8px;margin:8px 0;background:#222a35;border-left:6px solid}
.k.dead{opacity:.45} .row{display:flex;gap:10px;flex-wrap:wrap;font-size:12px}
.th{font-size:12px;color:#c7d0db;margin-top:4px;font-style:italic;white-space:pre-wrap}
button{background:#2f3b4b;color:#fff;border:0;border-radius:6px;padding:6px 10px;margin-right:4px;cursor:pointer}
button:hover{background:#3d4d62} #log{font-size:12px;line-height:1.35}
#log div{border-bottom:1px solid #263040;padding:2px 0} .msg{color:#9cc8ff}.big{color:#ffd166;font-weight:600}
#pop_chat .chatlog{max-height:220px;overflow:auto;margin:8px 0;padding:6px;background:rgba(0,0,0,.25);border-radius:8px;font-size:13px}#pop_chat .cm{margin:3px 0;line-height:1.35}#pop_chat .cm.sys{color:#9aa6b4;font-style:italic}
#pop_chat .em{font-size:18px}.emotes{display:flex;flex-wrap:wrap;gap:4px}.emotes button{font-size:18px;padding:3px 7px;background:#232a35;border:1px solid #3a4658;border-radius:8px}
.chatin{display:flex;gap:6px;margin-top:6px}.chatin input{flex:1;min-width:0}
.seats{display:flex;flex-direction:column;gap:6px}.seat{display:flex;align-items:center;gap:8px;padding:7px 9px;background:rgba(30,36,46,.9);border:1px solid #3a4658;border-radius:10px}
.seat.you{border-color:#e2b65a}.seat .sw{width:14px;height:14px;border-radius:4px;flex:none}.seat button{margin-left:auto}.seat button.go{background:#2e8b57}
#crashbox{position:fixed;left:50%;bottom:24px;transform:translate(-50%,30px);opacity:0;pointer-events:none;z-index:95;max-width:min(520px,92vw);background:rgba(28,20,20,.96);border:1px solid #7a3b32;border-radius:14px;padding:14px 16px;box-shadow:0 14px 40px rgba(0,0,0,.6);transition:.25s;font-size:14px}
#crashbox.show{opacity:1;transform:translate(-50%,0);pointer-events:auto}#crashbox .btns{display:flex;gap:8px;margin:10px 0 4px;flex-wrap:wrap}
.olg{margin:14px 0 6px;background:rgba(232,199,122,.06);border:1px solid #4a3d26;border-radius:12px;padding:8px 12px}.olg summary{cursor:pointer;font-weight:700;color:#e8c77a}
.olc{display:grid;grid-template-columns:1fr 1fr;gap:4px 18px;margin-top:8px}.olc h4{margin:6px 0 4px}.olc ol{margin:0;padding-left:20px}.olc li{margin:0 0 8px}.olc li>b{display:block}.olc li span{color:#bdb6a3;font-size:13.5px}
@media(max-width:620px){.olc{grid-template-columns:1fr}}
#updbar .updn{flex-basis:100%;font-size:13px;color:#cfc8b4}#updbar .updn summary{cursor:pointer;color:#e2b65a}#updbar .updn ul{margin:6px 0 2px;padding-left:18px}#updbar .updn li{margin:2px 0}
#updbar{position:fixed;top:54px;left:50%;transform:translateX(-50%);z-index:94;background:rgba(20,26,34,.96);border:1px solid #b8862f;border-radius:12px;padding:8px 12px;display:flex;gap:10px;align-items:center;flex-wrap:wrap;max-width:94vw;font-size:14px;box-shadow:0 10px 30px rgba(0,0,0,.5)}
#menu.guest .mbtn:not(#mb_continue):not([data-p=friends]):not([data-p=options]):not([data-p=feedback]){display:none}
#lobby{position:fixed;inset:0;z-index:90;display:flex;align-items:center;justify-content:center;padding:18px;background:radial-gradient(circle at 50% 30%,#2a2216,#0d1014 70%);overflow:auto}
#lobby .lbx{max-width:520px;width:100%;background:rgba(20,24,31,.94);border:1px solid #4a3d26;border-radius:16px;padding:22px 22px 18px;box-shadow:0 20px 60px rgba(0,0,0,.6)}
#lobby .lbt{font:800 30px Georgia,serif;letter-spacing:.12em;color:#e8c77a;text-align:center;margin-bottom:6px}
#lobby .lbn{display:block;margin:12px 0}#lobby .lbn input{width:100%;margin-top:4px}#lobby .seat b{flex:1}
.invite{display:flex;gap:8px;align-items:center;margin:6px 0;min-width:0}.invite code{flex:1;min-width:0;overflow:auto;white-space:nowrap;padding:6px 8px;background:#11161d;border-radius:6px;font-size:12px}
.emfloat{position:fixed;z-index:58;pointer-events:none;display:flex;flex-direction:column;align-items:center;filter:drop-shadow(0 4px 10px rgba(0,0,0,.6))}.emfloat span{font-size:46px}.emfloat small{font:700 12px system-ui;text-shadow:0 1px 3px #000}
body.cut #dock,body.cut #pops,body.cut #selcard,body.cut #topbar,body.cut #mapctl,body.cut #mini,body.cut #minizoom,body.cut #help,body.cut #banner,body.cut #labels,body.cut #coach,body.cut #toast,body.cut #play{visibility:hidden!important}
#cut{position:fixed;inset:0;z-index:70;pointer-events:none;display:none}#cut.on{display:block}
#cut .bar{position:absolute;left:0;right:0;height:0;background:#000;transition:height 1.1s cubic-bezier(.4,0,.2,1)}#cut .bar.t{top:0}#cut .bar.b{bottom:0}#cut.on .bar{height:12vh}
#cut .ttl{position:absolute;left:0;right:0;top:30%;text-align:center;opacity:0;transition:opacity 1.2s,transform 4s ease-out;transform:scale(1.06)}#cut .ttl.on{opacity:1;transform:scale(1)}
#cut .ttl small{display:block;font:600 16px Georgia,serif;letter-spacing:.5em;color:#e2b65a;text-transform:uppercase;text-shadow:0 2px 10px #000}
#cut .ttl b{display:block;font:700 56px Georgia,serif;letter-spacing:.12em;color:#f6e7c1;text-shadow:0 0 30px rgba(0,0,0,.9),0 4px 14px #000;margin-top:8px}
#cut .line{position:absolute;left:10%;right:10%;bottom:16vh;text-align:center;font:italic 400 25px Georgia,serif;line-height:1.45;color:#f3e6c4;text-shadow:0 2px 10px #000,0 0 22px #000;min-height:2.9em}
#cut .skip{position:absolute;right:22px;bottom:calc(12vh + 14px);pointer-events:auto;background:rgba(0,0,0,.45);border:1px solid #6b5a3a;color:#e9d9b0;border-radius:8px;padding:6px 12px;font:13px system-ui;cursor:pointer}
#cut .skip:hover{background:rgba(40,30,10,.7)}
#achpop{position:fixed;left:50%;top:64px;transform:translate(-50%,-30px);opacity:0;z-index:60;pointer-events:none;display:flex;gap:12px;align-items:center;padding:10px 18px 10px 12px;border-radius:14px;
 background:linear-gradient(135deg,#2b2112,#3d2e14);border:1px solid #e2b65a;box-shadow:0 10px 40px rgba(0,0,0,.55),0 0 24px rgba(226,182,90,.35);transition:transform .45s cubic-bezier(.2,1.4,.4,1),opacity .35s;color:#fff3cf}
#achpop.on{transform:translate(-50%,0);opacity:1}#achpop .ai{font-size:30px;width:46px;height:46px;border-radius:50%;display:flex;align-items:center;justify-content:center;background:radial-gradient(#5a4316,#2a1f0b);border:2px solid #e2b65a}
#achpop small{display:block;color:#d9b45a;font-size:11px;letter-spacing:.12em;text-transform:uppercase}#achpop b{font:700 16px Georgia,serif}
.achgrid{display:grid;grid-template-columns:repeat(3,1fr);gap:8px;margin-top:8px}.ach{display:flex;gap:10px;align-items:center;padding:9px;border-radius:10px;background:rgba(30,36,46,.9);border:1px solid #3a4658}
.ach .ai{font-size:22px;width:38px;height:38px;flex:none;border-radius:50%;display:flex;align-items:center;justify-content:center;background:#232a35;border:2px solid #4a5a70}
.ach.got{border-color:#a98a3e;background:linear-gradient(135deg,rgba(60,46,20,.9),rgba(30,36,46,.9))}.ach.got .ai{border-color:#e2b65a;background:radial-gradient(#5a4316,#2a1f0b)}
.ach:not(.got){opacity:.55}.ach:not(.got) .ai{filter:grayscale(1)}.ach b{display:block;font-size:13px;color:#fff3cf}.ach small{display:block;font-size:11px;color:#9aa6b4;line-height:1.3}
.chcard{display:flex;gap:12px;align-items:center;padding:12px;border-radius:12px;background:rgba(30,36,46,.9);border:1px solid #3a4658;margin:0 0 8px;width:100%;text-align:left}
.chcard:hover{border-color:#e2b65a;transform:translateY(-1px)}.chcard .ci{font-size:26px;width:44px;height:44px;flex:none;border-radius:10px;display:flex;align-items:center;justify-content:center;background:#232a35}
.chcard.done .ci{background:#21492f}.chcard b{display:block;color:#fff3cf;font-size:15px}.chcard small{display:block;color:#9aa6b4;font-size:12px}.chcard .lt{margin-left:auto;font-size:12px;color:#d9b45a;white-space:nowrap}
@media (max-width:820px){.achgrid{grid-template-columns:1fr 1fr}}
#endscreen{position:fixed;inset:0;z-index:30;display:none;align-items:center;justify-content:center;background:rgba(6,8,12,.62);backdrop-filter:blur(4px);-webkit-backdrop-filter:blur(4px)}
#endscreen.on{display:flex;animation:mfade .5s ease}
#endscreen .eb{width:min(760px,94vw);max-height:92vh;overflow:auto;background:linear-gradient(180deg,#1d1a14,#14171d);border:1px solid rgba(226,182,90,.5);border-radius:16px;box-shadow:0 30px 80px rgba(0,0,0,.6);padding:0 0 14px;color:#efe6d2;animation:coachin .6s cubic-bezier(.2,.9,.3,1.1)}
#endscreen .ehead{display:flex;align-items:center;gap:14px;padding:18px 20px;background:linear-gradient(90deg,rgba(226,182,90,.18),transparent);border-bottom:1px solid #2a3340}
#endscreen .ehead.lose{background:linear-gradient(90deg,rgba(180,60,50,.22),transparent)}
#endscreen .ecrest{font-size:40px}#endscreen h2{margin:0;font:700 30px Georgia,serif;color:#fff3cf}#endscreen .esub{color:#bfb49a}
#endscreen .px{margin:0 0 0 auto;background:transparent;border:1px solid #3a4658}
#endscreen .etabs{display:flex;gap:6px;padding:12px 20px 0}#endscreen .etabs button{margin:0;background:#1f2631;border:1px solid #3a4658}#endscreen .etabs button.on{border-color:#e2b65a;background:#3a3220}
#endscreen .echart{padding:6px 14px 0}#endscreen .esvg{width:100%;height:auto;display:block}
#endscreen .elegend{display:flex;flex-wrap:wrap;gap:12px;padding:2px 20px 8px;font-size:12px;color:#bfb49a}#endscreen .elegend i,#endscreen .etable i{display:inline-block;width:10px;height:10px;border-radius:3px;margin-right:5px;vertical-align:-1px}
#endscreen .ecols{display:grid;grid-template-columns:1.1fr 1fr;gap:16px;padding:0 20px}#endscreen h4{margin:8px 0 6px;color:#d9b45a;font:600 11px system-ui;letter-spacing:.16em;text-transform:uppercase}
#endscreen .emoments{max-height:210px;overflow:auto;font-size:12.5px;line-height:1.45}#endscreen .emoments div{padding:3px 0;border-bottom:1px solid #222a35}#endscreen .emoments b{color:#e2b65a;margin-right:4px}
#endscreen .etable{width:100%;border-collapse:collapse;font-size:12.5px}#endscreen .etable td,#endscreen .etable th{padding:4px 5px;text-align:left;border-bottom:1px solid #222a35}#endscreen .etable th{color:#7d8896;font-weight:500}
#endscreen .etable tr.me td{color:#fff3cf;font-weight:600}
#endscreen .ebtns{display:flex;justify-content:flex-end;gap:8px;padding:14px 20px 0}#endscreen .ebtns .go{background:linear-gradient(180deg,#d9a441,#8d6320);border:1px solid #f0c96f;color:#fff;font-weight:700}
@media (max-width:820px){#endscreen .ecols{grid-template-columns:1fr}}
#fcast{position:fixed;z-index:8;pointer-events:none;display:none;width:210px;background:rgba(18,20,26,.96);border:1px solid #e2b65a;border-radius:10px;padding:8px 10px;font-size:12.5px;box-shadow:0 10px 30px rgba(0,0,0,.5)}
#fcast .fh{font:700 11px system-ui;letter-spacing:.12em;text-transform:uppercase;color:#d9b45a;margin-bottom:4px}
#fcast .fr{display:flex;justify-content:space-between;gap:8px;padding:2px 0}#fcast .fr b{color:#fff3cf}#fcast b.kill{color:#4ade80}#fcast b.die{color:#f87171}#fcast b.none{color:#9aa6b4;font-weight:500}
#fcast .fn{color:#bfb49a;font-size:11.5px;margin-top:3px}
#tip{position:absolute;pointer-events:none;background:rgba(15,19,24,.92);border:1px solid #33404f;border-radius:6px;padding:6px 8px;font-size:12px;display:none;max-width:260px;white-space:pre-line}
#banner{position:absolute;left:0;right:0;top:40%;text-align:center;font:bold 40px system-ui;color:#ffd166;text-shadow:0 3px 12px #000;display:none;pointer-events:none}
#help{position:absolute;left:10px;bottom:8px;font-size:12px;color:#8b97a6;pointer-events:none}
#mini{position:absolute;right:10px;top:54px;width:180px;height:180px;border:2px solid #33404f;border-radius:6px;background:#0f1318;cursor:crosshair;touch-action:none}
@media (max-width:820px){#mini{width:110px;height:110px}#mapctl{top:172px!important;width:140px!important}#topbar{font-size:12px!important;gap:8px!important;padding:0 8px!important}#topbar .tb-name{display:none}}
#topbar{position:absolute;left:0;right:0;top:0;height:42px;display:flex;align-items:center;gap:16px;padding:0 14px;z-index:4;
 background:linear-gradient(180deg,rgba(14,18,25,.94),rgba(14,18,25,.78));border-bottom:1px solid rgba(226,182,90,.3);font-size:14px;color:#efe6d2;white-space:nowrap;overflow-x:auto;scrollbar-width:none}
#topbar .tb{display:flex;align-items:center;gap:5px}#topbar .tb b{font-weight:700;color:#fff}#topbar .tb small{color:#a89f8c;font-size:12px}
#topbar .tb-name{font:700 15px Georgia,serif;color:#f6e7c1;display:flex;align-items:center;gap:7px}
#topbar .tb-name i{display:inline-block;width:12px;height:12px;border-radius:3px}
#topbar .tb-turn{margin-left:auto;font-weight:700;padding:3px 10px;border-radius:12px;background:#3a4252}#topbar .tb-turn.mine{background:#c9821b;color:#fff}
#minizoom{position:absolute;right:14px;top:58px;z-index:4;display:flex;align-items:center;gap:2px;background:rgba(12,15,20,.8);border:1px solid #33404f;border-radius:6px;padding:1px}
#minizoom button{margin:0;padding:0 7px;height:22px;background:transparent;border:0;font:700 15px system-ui;color:#efe6d2}#minizoom button:hover{background:#3d4d62}
#minizoom span{font:600 11px system-ui;color:#c9b98f;min-width:20px;text-align:center}
body.demo #minizoom{visibility:hidden}
#mapctl{position:absolute;right:10px;top:244px;width:184px;display:none;flex-direction:column;gap:6px;z-index:3}
#mapctl .row2{display:flex;gap:6px}#mapctl button{margin:0;flex:1;background:rgba(30,38,50,.92);border:1px solid #445166;padding:7px 6px;font-size:13px}
#mapctl button:hover{background:#3d4d62}
#mapctl .nextturn{background:linear-gradient(180deg,#d9a441,#8d6320)!important;border-color:#f0c96f!important;font:700 15px system-ui;padding:10px 6px}
#mapctl .nextturn:disabled{background:#2a3140!important;border-color:#445166!important;color:#aab;opacity:1}
#sv{position:fixed;inset:0;background:rgba(0,0,0,.6);display:none;align-items:flex-start;justify-content:center;overflow:auto;z-index:50}
#sv .box{background:#1a2029;border:1px solid #33404f;border-radius:10px;padding:16px 18px;margin:30px;width:min(560px,95vw)}
#sv input{background:#11161d;color:#e6e6e6;border:1px solid #33404f;border-radius:5px;padding:6px 8px;font:14px system-ui;flex:1;min-width:0}
.srow{display:flex;justify-content:space-between;align-items:center;gap:8px;background:#222a35;border-radius:6px;padding:8px;margin:6px 0;font-size:13px}
#set{position:fixed;inset:0;background:rgba(0,0,0,.6);display:none;align-items:flex-start;justify-content:center;overflow:auto;z-index:50}
#set .box{background:#1a2029;border:1px solid #33404f;border-radius:10px;padding:16px 18px;margin:30px;width:min(880px,95vw)}
#set h2{margin:0 0 10px;font-size:20px} #set h3{margin:14px 0 6px;font-size:15px}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(190px,1fr));gap:8px 12px}
.grid label,.kc label{display:flex;flex-direction:column;font-size:12px;color:#9aa6b4;gap:3px}
#set input,#set select{background:#11161d;color:#e6e6e6;border:1px solid #33404f;border-radius:5px;padding:5px 7px;font:13px system-ui}
#set input[type=color]{padding:0;height:30px;width:100%}
.kc{background:#222a35;border-radius:8px;padding:10px;margin:8px 0;border-left:6px solid}
.kc .grid{grid-template-columns:repeat(auto-fill,minmax(160px,1fr))}
.presets button{font-size:12px;padding:4px 8px;margin:4px 4px 0 0}
.ok{color:#7be07b}.bad{color:#ff8080} .note{font-size:12px;color:#8b97a6;margin-top:4px}
#play{background:#222a35;border-radius:8px;padding:10px;margin:8px 0;border:2px solid #33404f}
#play.turn{border-color:#ffd166;box-shadow:0 0 0 1px #ffd16655}
#play .hd{display:flex;justify-content:space-between;align-items:center;gap:6px;flex-wrap:wrap}
#play .big2{font-size:16px;font-weight:700} .btns{display:flex;flex-wrap:wrap;gap:6px;margin-top:6px}
.btns button{margin:0} button:disabled{opacity:.45;cursor:not-allowed}
.endt{background:#c9821b!important;font-weight:700} .sel{background:#1a2029;border-radius:6px;padding:8px;margin-top:8px;font-size:13px}
.hint{font-size:12px;color:#ffd166;margin-top:4px} #msgs{font-size:12px;margin-top:8px}
#msgs input,#msgs select{background:#11161d;color:#e6e6e6;border:1px solid #33404f;border-radius:5px;padding:5px 7px;font:13px system-ui}
#toast{position:absolute;left:50%;top:54px;transform:translateX(-50%);background:#5a1f1f;color:#fff;padding:8px 14px;border-radius:8px;font-size:13px;display:none;z-index:5;max-width:90%}
#pass{position:fixed;inset:0;background:#0f1318;display:none;flex-direction:column;align-items:center;justify-content:center;z-index:20;text-align:center;gap:16px}
#pass button{font-size:18px;padding:12px 22px}
#viewbtn{position:absolute;right:10px;bottom:10px;display:none}
@media (max-width:820px){body{height:100dvh}#left{height:100dvh}
 #dock{left:0;right:0;top:auto;bottom:0;flex-direction:row;justify-content:center;gap:4px;padding:6px 4px calc(6px + env(safe-area-inset-bottom));background:rgba(12,15,20,.92);border-top:1px solid #2a3340}
 #dock button{width:40px;height:40px;font-size:18px}#dock button em{display:none}
 #pops .pop{left:6px;right:6px;top:auto;bottom:62px;width:auto;max-width:none;max-height:62dvh}
 #selcard{left:6px;right:6px;bottom:62px;width:auto;max-height:42dvh}
 #help{display:none}#viewbtn{bottom:64px!important}
 #help{display:none}#viewbtn{display:block}h1{font-size:16px}.k{padding:6px;margin:5px 0}}
@media (pointer:coarse){button{padding:10px 13px;font-size:14px}}
#vw .vbox{background:#3a2a10;border:1px solid #c9821b;border-radius:8px;padding:8px;margin:8px 0;font-size:13px}
.clab{position:absolute;transform:translate(-50%,-100%);white-space:nowrap;font:600 12px system-ui;color:#fff;background:rgba(15,19,24,.72);
 border-left:4px solid #999;border-radius:4px;padding:1px 6px;text-shadow:0 1px 2px #000}
.clab.cap{font-size:13px;background:rgba(40,30,8,.8)}
.dip{margin-top:6px;padding:6px 8px;border-radius:6px;background:#2a2333;border-left:4px solid #b08d2a;font-size:12px;line-height:1.35}
button.rebel{background:#8b1e1e;font-weight:600}
.qbox{background:#2a2414;border:1px solid #6b5520;border-radius:8px;padding:8px;margin:8px 0;font-size:12.5px;line-height:1.4}
.pbar{height:6px;background:#1a1f27;border-radius:3px;margin:4px 0 2px;overflow:hidden}.pbar i{display:block;height:100%;background:linear-gradient(90deg,#c9a457,#ffd166)}
button.spbtn{background:linear-gradient(180deg,#8d6320,#5e4114);border:1px solid #c9a457}
.badge{font-size:11px;padding:1px 6px;border-radius:9px;color:#fff;margin-left:2px}
#err{position:absolute;inset:0;display:none;align-items:center;justify-content:center;text-align:center;padding:40px;color:#f88}
/* ---------------------------------------------------------------- main menu */
#menu{position:fixed;inset:0;z-index:40;display:none;grid-template-columns:minmax(300px,380px) 1fr;color:#efe6d2;
 background:radial-gradient(ellipse at 70% 40%,rgba(10,14,20,.35),rgba(6,8,12,.88) 70%),linear-gradient(90deg,rgba(8,10,14,.94) 0,rgba(8,10,14,.75) 380px,rgba(8,10,14,.25));
 backdrop-filter:blur(2px);-webkit-backdrop-filter:blur(2px);font-family:system-ui,Segoe UI,sans-serif}
#menu.open{display:grid;animation:mfade .35s ease}
body.demo #menu{backdrop-filter:none;-webkit-backdrop-filter:none;background:linear-gradient(90deg,rgba(6,8,12,.9) 0,rgba(6,8,12,.62) 380px,rgba(6,8,12,.08) 62%,rgba(6,8,12,0))}
body.demo #left>:not(#c),body.demo #topbar,body.demo #mapctl,body.demo #mini,body.demo #labels,body.demo #banner,body.demo #toast,body.demo #help{visibility:hidden}
body.demo .mpanel{background:rgba(14,17,23,.62);backdrop-filter:blur(10px) saturate(1.1);-webkit-backdrop-filter:blur(10px) saturate(1.1);box-shadow:0 20px 60px rgba(0,0,0,.45)}
body.demo .mbtn:not(.primary):not(.on){background:rgba(14,17,23,.55);backdrop-filter:blur(6px);-webkit-backdrop-filter:blur(6px)}
body.demo canvas#c{filter:contrast(1.08) saturate(1.12) brightness(.97)}
#cine{position:fixed;inset:0;z-index:30;pointer-events:none;display:none}
body.demo #cine{display:block}
#cine .bar{position:absolute;left:0;right:0;height:7.5vh;background:#000;transition:height 1.2s ease}
#cine .bar.t{top:0}#cine .bar.b{bottom:0}
#cine .vig{position:absolute;inset:0;background:radial-gradient(ellipse at 60% 50%,rgba(0,0,0,0) 45%,rgba(0,0,0,.55) 100%)}
#cine .grain{position:absolute;inset:-50%;opacity:.07;background-image:url("data:image/svg+xml;utf8,<svg xmlns='http://www.w3.org/2000/svg' width='160' height='160'><filter id='n'><feTurbulence type='fractalNoise' baseFrequency='.9' numOctaves='2' stitchTiles='stitch'/></filter><rect width='100%' height='100%' filter='url(%23n)'/></svg>");animation:grain 1s steps(6) infinite}
@keyframes grain{0%{transform:translate(0,0)}20%{transform:translate(-3%,2%)}40%{transform:translate(2%,-3%)}60%{transform:translate(-2%,-1%)}80%{transform:translate(3%,3%)}100%{transform:translate(0,0)}}
#cine .fade{position:absolute;inset:0;background:#000;opacity:1;transition:opacity .7s ease}
#cine .cap{position:absolute;right:4vw;padding-left:16px;bottom:calc(7.5vh + 18px);max-width:46vw;text-align:right;color:#f3e9d2;font-family:Georgia,'Times New Roman',serif;
 text-shadow:0 2px 12px rgba(0,0,0,.9);opacity:0;transition:opacity 1.2s ease}
#cine .cap.on{opacity:1}
#cine .cap .ck{font:600 11px/1.4 system-ui,Segoe UI,sans-serif;letter-spacing:.32em;text-transform:uppercase;color:#d9b45a;margin-bottom:6px}
#cine .cap .ct{font-size:clamp(16px,1.6vw,24px);font-style:italic;line-height:1.35}
@media (max-width:820px){#cine .cap{display:none}#cine .bar{height:4vh}}
#fxtext{position:fixed;inset:0;pointer-events:none;z-index:6;overflow:hidden}
#fxtext div{position:absolute;font:700 15px system-ui,sans-serif;color:#ffdfd6;text-shadow:0 1px 3px #000,0 0 8px rgba(255,60,40,.7);transform:translate(-50%,-50%);white-space:nowrap}
#fxtext div.heal{color:#d9ffd2;text-shadow:0 1px 3px #000,0 0 8px rgba(60,255,90,.7)}
@keyframes mfade{from{opacity:0}to{opacity:1}}
.mleft{display:flex;flex-direction:column;padding:34px 30px 22px;gap:6px;overflow:auto}
.mbtn{flex-shrink:0}.mleft{scrollbar-width:thin;scrollbar-color:rgba(226,182,90,.35) transparent}
@media (max-height:900px){.mleft{padding-top:22px;gap:5px}.mbtn{padding:8px 13px}.msep~.mbtn small{display:none}.logo h1{font-size:34px}}
.news a{color:#e2b65a}
.logo{display:flex;align-items:center;gap:12px;margin-bottom:4px}
.logo svg{width:64px;height:64px;flex:none;filter:drop-shadow(0 3px 8px #000)}
.logo h1{font:700 40px/1 Georgia,"Palatino Linotype","Book Antiqua",serif;letter-spacing:5px;margin:0;
 background:linear-gradient(180deg,#fff3cf,#e2b65a 55%,#9c6b1e);-webkit-background-clip:text;background-clip:text;color:transparent;text-shadow:none}
.tagline{font:italic 15px Georgia,serif;color:#c9b993;margin:2px 0 18px 2px}
.mbtn{display:flex;align-items:center;gap:12px;width:100%;text-align:left;background:linear-gradient(90deg,rgba(255,255,255,.04),rgba(255,255,255,0));
 border:1px solid rgba(226,182,90,.18);border-radius:10px;padding:11px 14px;margin:0;color:#f3ead6;font:600 16px system-ui;transition:all .15s}
.mbtn:hover,.mbtn.on{background:linear-gradient(90deg,rgba(226,182,90,.22),rgba(226,182,90,.03));border-color:rgba(226,182,90,.6);transform:translateX(3px)}
.mbtn .ic{width:26px;text-align:center;font-size:18px}.mbtn small{display:block;font:400 12px system-ui;color:#a89f8c}
.mbtn.primary{background:linear-gradient(90deg,#b8862f,#7c561a);border-color:#e2b65a;color:#fff}
.mbtn.primary:hover{background:linear-gradient(90deg,#cf9a3a,#8d6320)}
.msep{height:1px;background:rgba(226,182,90,.18);margin:8px 0}
.mfoot{margin-top:auto;padding-top:14px;font-size:11px;color:#7f786a}
.mcenter{overflow:auto;padding:34px 40px 30px;display:flex;flex-direction:column;align-items:flex-start}
.mback{display:none}
@media (max-width:820px){.mback{display:block;margin:10px 0 8px;padding:10px 14px;border-radius:9px;background:#1b222c;border:1px solid #2c3542;color:#efe6d2;font-size:15px}#menu.panel .mleft{display:none}#menu:not(.panel) .mcenter{display:none}
 #topbar{overflow-x:auto;overflow-y:hidden;scrollbar-width:none;padding-top:env(safe-area-inset-top)!important}#topbar::-webkit-scrollbar{display:none}#topbar>*{flex-shrink:0}}
#editor{position:fixed;inset:0;z-index:60;background:#0e1218;display:none;color:#e8e2d0;font:14px system-ui,sans-serif}
#editor.open{display:flex}
#edcan{flex:1;min-width:0;display:flex;align-items:center;justify-content:center;touch-action:none;position:relative}
#edcan canvas{image-rendering:pixelated;border-radius:6px;box-shadow:0 0 0 1px rgba(226,182,90,.3),0 10px 40px #0008;cursor:crosshair}
#edside{width:290px;padding:14px;overflow:auto;background:#141a22;border-left:1px solid rgba(226,182,90,.2)}
#edside h3{font:700 20px Georgia,serif;color:#f6e7c1;margin:0 0 8px}#edside h4{margin:12px 0 6px;color:#e2b65a;font-size:12px;text-transform:uppercase;letter-spacing:.06em}
.edtools{display:grid;grid-template-columns:repeat(3,1fr);gap:5px}
.edtools button{padding:7px 4px;border-radius:7px;border:1px solid #2c3542;background:#1b222c;color:#e8e2d0;font-size:12px;cursor:pointer;line-height:1.2}
.edtools button.on{border-color:#e2b65a;background:#3a2f17;color:#fff}.edtools button i{display:block;font-style:normal;font-size:18px}
#edside input[type=text],#edside select{width:100%;box-sizing:border-box;padding:6px 8px;border-radius:6px;border:1px solid #2c3542;background:#0f141b;color:#eee}
#edinfo{font-size:12px;line-height:1.5;color:#b8b2a0;margin-top:8px}#edinfo .bad{color:#ff8a7a}#edinfo .good{color:#8fe39a}
.edrow{display:flex;gap:6px;margin-top:6px}.edrow button{flex:1}
#edhelp{position:absolute;left:12px;bottom:10px;font-size:12px;color:#8a8576}
@media (max-width:760px){#editor.open{flex-direction:column}#edside{width:auto;max-height:44vh;border-left:0;border-top:1px solid rgba(226,182,90,.2)}}
#rpbar{position:fixed;left:50%;bottom:14px;transform:translateX(-50%);z-index:30;width:min(880px,calc(100vw - 20px));background:rgba(14,18,24,.94);border:1px solid rgba(226,182,90,.35);border-radius:12px;padding:10px 14px;color:#efe6d2;box-shadow:0 10px 30px #0009;font:13px system-ui,sans-serif}
#rpbar .rt{display:flex;align-items:center;gap:8px;flex-wrap:wrap}#rpbar b.rd{font:700 16px Georgia,serif;color:#f6e7c1;min-width:96px}
#rpbar button{padding:6px 10px;border-radius:7px;border:1px solid #2c3542;background:#1b222c;color:#efe6d2;cursor:pointer}#rpbar button.on{border-color:#e2b65a;background:#3a2f17}
#rpline{position:relative;margin:10px 2px 2px;height:26px}#rpline input{width:100%;margin:0;position:absolute;top:6px;left:0;accent-color:#e2b65a}
#rpline i{position:absolute;top:0;width:3px;height:9px;background:#ff8a4a;border-radius:2px;cursor:pointer;transform:translateX(-1px)}
#rpcap{margin-top:4px;min-height:18px;color:#e2b65a;font-style:italic;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
body.replay #dock,body.replay #pops,body.replay #selcard,body.replay #mapctl,body.replay #coach{display:none!important}
@media (max-width:820px){#rpbar{bottom:6px;padding:8px}#rpbar .hl{display:none}}
.mbtn{position:relative;overflow:hidden;isolation:isolate}
.mbtn::before{content:'';position:absolute;inset:0;z-index:-1;opacity:0;transition:opacity .25s;border-radius:inherit;
 background:url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='160' height='160'%3E%3Cfilter id='n'%3E%3CfeTurbulence type='fractalNoise' baseFrequency='.85' numOctaves='3' stitchTiles='stitch'/%3E%3CfeColorMatrix values='0 0 0 0 .89 0 0 0 0 .71 0 0 0 0 .35 0 0 0 .55 0'/%3E%3C/filter%3E%3Crect width='160' height='160' filter='url(%23n)'/%3E%3C/svg%3E"),
 repeating-linear-gradient(115deg,rgba(255,236,190,.05) 0 2px,transparent 2px 7px),
 linear-gradient(90deg,rgba(120,84,30,.55),rgba(60,42,16,.25) 60%,rgba(0,0,0,0));mix-blend-mode:normal}
.mbtn::after{content:'';position:absolute;top:0;bottom:0;left:-60%;width:45%;z-index:-1;opacity:0;
 background:linear-gradient(100deg,transparent,rgba(255,230,170,.28),transparent);transform:skewX(-18deg)}
.mbtn:hover::before,.mbtn.on::before{opacity:1}
.mbtn:hover::after{opacity:1;animation:mshine .9s ease-out}
@keyframes mshine{from{left:-60%}to{left:130%}}
.mbtn:hover{box-shadow:inset 3px 0 0 #e2b65a,0 0 0 1px rgba(226,182,90,.35),0 6px 18px rgba(0,0,0,.45),0 0 24px rgba(226,182,90,.12);text-shadow:0 1px 0 #000}
.mbtn:hover .ic{transform:scale(1.18);filter:drop-shadow(0 0 6px rgba(255,210,120,.75))}.mbtn .ic{transition:transform .2s,filter .2s}
.mbtn:hover small{color:#d9c9a2}
.mbtn.primary:hover::before{opacity:.55}
#intro{position:fixed;inset:0;z-index:90;display:none;pointer-events:none;color:#f6e7c1}
#intro.on{display:block}#intro .bar{position:absolute;left:0;right:0;height:13vh;background:#000}#intro .bar.t{top:0}#intro .bar.b{bottom:0}
#intro .blk{position:absolute;inset:0;background:#000;transition:opacity 1.6s ease}
#intro .vig{position:absolute;inset:0;background:radial-gradient(ellipse at center,rgba(0,0,0,0) 50%,rgba(0,0,0,.6) 100%)}
#intro .ln{position:absolute;left:8%;right:8%;bottom:17vh;text-align:center;font:italic 400 clamp(20px,3.2vw,38px)/1.35 Georgia,'Times New Roman',serif;letter-spacing:.04em;
 text-shadow:0 2px 12px #000,0 0 28px #000;opacity:0;transform:translateY(10px);transition:opacity 1.4s ease,transform 2.2s ease}
#intro .ln.on{opacity:1;transform:none}
#intro .ttl{position:absolute;left:0;right:0;top:50%;transform:translateY(-50%) scale(1.08);text-align:center;opacity:0;transition:opacity 2s ease,transform 7s ease-out}
#intro .ttl.on{opacity:1;transform:translateY(-50%) scale(1)}
#intro .ttl b{display:block;font:700 clamp(46px,9vw,112px) Georgia,serif;letter-spacing:.22em;color:#f6e7c1;text-shadow:0 0 40px rgba(0,0,0,.95),0 6px 18px #000;padding-left:.22em}
#intro .ttl b i{font-style:normal;color:#e2b65a}
#intro .ttl small{display:block;margin-top:14px;font:500 clamp(13px,1.8vw,20px) Georgia,serif;letter-spacing:.42em;color:#e2b65a;text-transform:uppercase;text-shadow:0 2px 10px #000}
#intro .civs{position:absolute;left:0;right:0;top:40%;text-align:center;font:700 clamp(22px,4vw,48px) Georgia,serif;letter-spacing:.16em;text-transform:uppercase;opacity:0;transition:opacity .6s;text-shadow:0 0 24px #000,0 3px 10px #000}
#intro .civs.on{opacity:1}
#intro .skip{position:absolute;right:22px;bottom:calc(13vh + 14px);pointer-events:auto;background:rgba(0,0,0,.45);border:1px solid rgba(226,182,90,.45);color:#efe6d2;border-radius:20px;padding:7px 16px;font:14px system-ui;cursor:pointer}
#isplash{position:fixed;inset:0;z-index:95;background:radial-gradient(ellipse at center,#1a1f28,#06080c 70%);display:flex;flex-direction:column;align-items:center;justify-content:center;cursor:pointer;color:#f6e7c1}
#isplash b{font:700 clamp(42px,8vw,92px) Georgia,serif;letter-spacing:.22em;text-shadow:0 0 30px #000}#isplash b i{font-style:normal;color:#e2b65a}
#isplash span{margin-top:26px;font:500 15px Georgia,serif;letter-spacing:.4em;color:#e2b65a;text-transform:uppercase;animation:ipulse 1.8s ease-in-out infinite}
@keyframes ipulse{50%{opacity:.35}}
body.intro #cine .cap,body.intro #fxtext,body.intro #tip{display:none!important}
.news{margin:14px 0;padding:12px 14px;border-radius:12px;border:1px solid rgba(226,182,90,.45);background:linear-gradient(135deg,rgba(120,84,30,.35),rgba(20,24,30,.6))}
.news .nh{display:flex;justify-content:space-between;align-items:center}.news .nh b{font:700 17px Georgia,serif;color:#f6e7c1}.news p{margin:6px 0 8px;color:#d9cfb8;font-size:13px}
.news .nb{display:flex;flex-wrap:wrap;gap:6px;margin-bottom:8px}.news small{color:#a89f8c}
#talk{position:fixed;inset:0;z-index:70;display:none;align-items:center;justify-content:center;background:rgba(5,7,10,.55)}
#talk.on{display:flex}
#talk .tk{width:min(560px,94vw);height:min(640px,88vh);display:flex;flex-direction:column;border-radius:14px;overflow:hidden;
 background:linear-gradient(180deg,#f1e3c0,#e3cd9c);color:#3a2814;box-shadow:0 24px 70px rgba(0,0,0,.6),inset 0 0 0 2px rgba(120,80,30,.4)}
#talk .th{display:flex;align-items:center;gap:12px;padding:12px 16px;background:linear-gradient(180deg,#3a2c18,#2a1f10);color:#f6e7c1}
#talk .th .cr{width:46px;height:46px;flex:0 0 46px}#talk .th b{font:700 19px Georgia,serif;display:block}#talk .th small{color:#d9c49a}
#talk .th .x{margin-left:auto;background:none;border:0;color:#f6e7c1;font-size:22px;cursor:pointer}
#talk .tl{flex:1;overflow:auto;padding:14px 16px;display:flex;flex-direction:column;gap:8px}
#talk .m{max-width:82%;padding:9px 12px;border-radius:12px;font:15px/1.4 Georgia,serif;box-shadow:0 1px 2px rgba(0,0,0,.15)}
#talk .m.them{align-self:flex-start;background:#fffaf0;border-bottom-left-radius:3px;font-style:italic}
#talk .m.me{align-self:flex-end;background:#3a5a7a;color:#fff;border-bottom-right-radius:3px}
#talk .m small{display:block;margin-top:4px;font:600 11px system-ui;font-style:normal;opacity:.75}
#talk .m .ok{color:#1f7a3a}#talk .m .no{color:#a3261b}
#talk .typing{align-self:flex-start;color:#7a5a32;font:italic 14px Georgia,serif}
#talk .deals{display:flex;flex-wrap:wrap;gap:6px;padding:8px 12px;border-top:1px solid rgba(120,80,30,.3);background:rgba(255,250,235,.5)}
#talk .deals button,#talk .deals select{font:13px system-ui;padding:6px 10px;border-radius:8px;border:1px solid #b08a52;background:#fff7e4;color:#3a2814;cursor:pointer}
#talk .deals button:disabled{opacity:.45;cursor:default}
#talk form{display:flex;gap:8px;padding:10px 12px;background:#2a1f10}
#talk input{flex:1;padding:10px 12px;border-radius:9px;border:0;font:15px system-ui}#talk form button{padding:8px 16px;border-radius:9px;border:0;background:#e2b65a;font-weight:700;cursor:pointer}
#talk .hint{font:12px system-ui;color:#7a5a32;padding:0 16px 8px}
.tkn{display:inline-block;min-width:16px;padding:0 4px;margin-left:4px;border-radius:8px;background:#e2b65a;color:#000;font:700 11px/16px system-ui;text-align:center}
.mpanel{width:min(760px,100%);background:rgba(18,22,29,.86);border:1px solid rgba(226,182,90,.25);border-radius:14px;padding:22px 24px;
 box-shadow:0 20px 60px rgba(0,0,0,.55);animation:mslide .25s ease}
@keyframes mslide{from{opacity:0;transform:translateY(8px)}to{opacity:1;transform:none}}
.mpanel h2{font:700 26px Georgia,serif;margin:0 0 4px;color:#f6e7c1}
.mpanel .lead{color:#b5ab96;margin:0 0 16px;font-size:14px;line-height:1.45}
.mpanel h4{margin:16px 0 6px;font:600 12px system-ui;letter-spacing:1.5px;text-transform:uppercase;color:#c9a457}
.seg{display:flex;flex-wrap:wrap;gap:6px}
.seg button{margin:0;background:#232b37;border:1px solid #39465a;color:#dfe6ee;border-radius:8px;padding:7px 12px;font-size:13px}
.seg button.on{background:#7c561a;border-color:#e2b65a;color:#fff}
.seg button small{display:block;font-size:11px;color:#b8ad95}
.mrow{display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));gap:12px 18px}
.mpanel input[type=text],.mpanel input[type=number],.mpanel select,#drawer input[type=text]{background:#10151c;color:#eee;border:1px solid #39465a;border-radius:7px;padding:7px 9px;font:14px system-ui;width:100%;box-sizing:border-box}
.chk{display:flex;align-items:center;gap:8px;font-size:14px;margin:4px 0}
.chk input{width:18px;height:18px;accent-color:#c9a457}
.begin{margin-top:22px;display:flex;align-items:center;gap:14px;flex-wrap:wrap}
.bigbtn{font:700 18px system-ui;padding:13px 30px;border-radius:10px;background:linear-gradient(180deg,#d9a441,#8d6320);border:1px solid #f0c96f;color:#fff;
 box-shadow:0 6px 20px rgba(201,130,27,.35);margin:0}
.bigbtn:hover{background:linear-gradient(180deg,#e8b552,#9c6d24)}
.ghost{background:transparent;border:1px solid #4a5568;color:#dfe6ee;border-radius:8px;padding:8px 14px;margin:0}
/* your civilization card */
.civcard{display:flex;gap:18px;align-items:center;background:linear-gradient(110deg,var(--cc,#555) -60%,rgba(20,24,31,.95) 45%);border:1px solid rgba(255,255,255,.12);
 border-radius:14px;padding:16px 18px;margin-bottom:14px}
.civcard .crest{width:84px;height:100px;flex:none}
.civcard .nm{font:700 24px Georgia,serif;color:#fff}.civcard .hero{font-size:15px;color:#e6d8b8;margin-top:2px}
.civcard .det{font-size:12.5px;color:#b9b2a2;margin-top:6px;line-height:1.5}
.gamecard{background:rgba(255,255,255,.04);border:1px solid rgba(255,255,255,.1);border-radius:10px;padding:12px 14px;font-size:13px;color:#cfd6df;width:100%;box-sizing:border-box}
.gamecard .dots{display:flex;gap:5px;flex-wrap:wrap;margin-top:6px}.gamecard .dots span{padding:2px 8px;border-radius:9px;font-size:12px;color:#fff}
/* options */
.tabs{display:flex;gap:4px;margin-bottom:12px;border-bottom:1px solid #39465a}
.tabs button{background:none;border:0;border-bottom:3px solid transparent;border-radius:0;color:#a9b3bf;padding:8px 12px;margin:0;font-weight:600}
.tabs button.on{color:#f6e7c1;border-bottom-color:#c9a457}
.slider{display:grid;grid-template-columns:120px 1fr 44px;align-items:center;gap:10px;margin:8px 0;font-size:14px}
.slider input{accent-color:#c9a457;width:100%}.slider b{text-align:right;font-weight:600;color:#e6d8b8}
.keys{display:grid;grid-template-columns:170px 1fr;gap:6px 14px;font-size:13.5px}.keys kbd{background:#2a3340;border:1px solid #445166;border-bottom-width:3px;border-radius:5px;padding:1px 7px;font:600 12px system-ui;color:#fff}
.howto{font-size:14px;line-height:1.55;color:#d6d9de}.howto b{color:#f6e7c1}.howto ul{padding-left:18px;margin:6px 0}
/* side drawer: choose and customise your civilization */
#scrim{position:fixed;inset:0;background:rgba(0,0,0,.45);z-index:44;opacity:0;pointer-events:none;transition:opacity .25s}
#scrim.open{opacity:1;pointer-events:auto}
#drawer{position:fixed;top:0;right:0;bottom:0;width:min(470px,100vw);z-index:45;background:#141922;border-left:1px solid rgba(226,182,90,.35);
 transform:translateX(100%);transition:transform .3s cubic-bezier(.2,.8,.2,1);display:flex;flex-direction:column;box-shadow:-20px 0 50px rgba(0,0,0,.6);color:#eee}
#drawer.open{transform:none}
#drawer .dh{padding:18px 20px 10px;border-bottom:1px solid #2a3340;display:flex;justify-content:space-between;align-items:center}
#drawer .dh h3{margin:0;font:700 21px Georgia,serif;color:#f6e7c1}
#drawer .db{padding:14px 20px;overflow:auto;flex:1}
#drawer .df{padding:12px 20px;border-top:1px solid #2a3340;display:flex;gap:10px;justify-content:flex-end}
.civgrid{display:grid;grid-template-columns:repeat(4,1fr);gap:8px}
.civopt{background:#1d2430;border:2px solid transparent;border-radius:10px;padding:8px 4px 6px;margin:0;display:flex;flex-direction:column;align-items:center;gap:3px;color:#ddd;font-size:12px}
.civopt svg{width:44px;height:52px}.civopt.on{border-color:#e2b65a;background:#2a2516}
.civinfo{margin:14px 0 4px;background:#1b212b;border-radius:10px;padding:10px 12px;font-size:13px;line-height:1.5;color:#c8cdd4}
.civinfo b{color:#f6e7c1}
.field{display:flex;flex-direction:column;gap:4px;font-size:12px;color:#a9b3bf;margin-top:12px}
.field .hint2{font-size:11px;color:#7d8794}
.swatches{display:flex;gap:6px;flex-wrap:wrap;align-items:center}
.swatches button{width:26px;height:26px;border-radius:50%;padding:0;margin:0;border:2px solid transparent}
.swatches button.on{border-color:#fff;box-shadow:0 0 0 2px #c9a457}
.swatches input[type=color]{width:34px;height:28px;padding:0;border:0;background:none}
#menubtn{background:#7c561a;border:1px solid #c9a457}
@media (max-width:820px){#menu{grid-template-columns:minmax(0,1fr);grid-template-rows:auto auto;align-content:start;overflow:auto;background:rgba(8,10,14,.92)}.mleft{padding:20px 16px 6px;overflow:visible}.logo h1{font-size:30px}
 .mcenter{padding:6px 12px 30px;overflow:visible;min-width:0}.mpanel{padding:16px}.civgrid{grid-template-columns:repeat(4,1fr)}.civcard .crest{width:60px;height:72px}}
.rbox{margin-top:8px;background:#141c24;border:1px solid #2a3a4a;border-radius:8px;padding:4px 8px}.rbox summary{cursor:pointer;font-weight:600}
.rrow{display:flex;justify-content:space-between;align-items:center;gap:6px;padding:4px 0;border-top:1px solid #22303c}.rrow button{white-space:nowrap}
.worlds .seg{display:grid;grid-template-columns:repeat(4,1fr)}
@media (max-width:820px){.mcenter{align-items:stretch}.mpanel{width:auto;min-width:0;box-sizing:border-box;overflow-x:hidden}.worlds .seg{grid-template-columns:repeat(2,1fr)}.mrow{grid-template-columns:1fr}.mpanel .btns{flex-wrap:wrap}}
.learn{display:flex;align-items:center;gap:12px;margin:14px 0 4px;padding:12px 14px;border-radius:12px;background:linear-gradient(90deg,rgba(226,182,90,.16),rgba(226,182,90,.04));border:1px solid rgba(226,182,90,.45)}
.learn>span{font-size:26px}.learn b{display:block;color:#fff3cf}.learn small{display:block;color:#bfb49a;font-size:12.5px}.learn small a{color:#f0c96f}
.learn .go{margin:0 0 0 auto;white-space:nowrap;background:linear-gradient(180deg,#d9a441,#8d6320);border:1px solid #f0c96f;color:#fff;font-weight:700}
.learn.done{background:rgba(74,222,128,.07);border-color:rgba(74,222,128,.35)}
#coach{position:fixed;left:70px;bottom:26px;width:440px;max-width:calc(100vw - 90px);z-index:9;display:none;
 background:linear-gradient(180deg,rgba(28,24,16,.97),rgba(18,20,26,.97));border:1px solid rgba(226,182,90,.55);border-radius:14px;box-shadow:0 20px 60px rgba(0,0,0,.6),0 0 0 1px rgba(0,0,0,.4) inset;
 color:#efe6d2;font:14px/1.5 system-ui,Segoe UI,sans-serif;overflow:hidden}
#coach.on{display:block;animation:coachin .45s cubic-bezier(.2,.9,.3,1.2)}
@keyframes coachin{from{opacity:0;transform:translateY(16px) scale(.98)}to{opacity:1;transform:none}}
#coach .chd{display:flex;align-items:center;gap:10px;padding:10px 14px 0}
#coach .cav{width:34px;height:34px;border-radius:50%;flex:none;background:radial-gradient(circle at 35% 30%,#f6dd9a,#a47224);display:flex;align-items:center;justify-content:center;font-size:18px;box-shadow:0 2px 8px rgba(0,0,0,.4)}
#coach .ctl{font:600 11px system-ui;letter-spacing:.18em;text-transform:uppercase;color:#d9b45a}
#coach .cdots{margin-left:auto;display:flex;gap:4px}#coach .cdots i{width:7px;height:7px;border-radius:50%;background:#3a3a44;transition:background .3s}
#coach .cdots i.d{background:#a47224}#coach .cdots i.c{background:#f0c96f;box-shadow:0 0 6px #f0c96f}
#coach .cbody{padding:8px 16px 4px;min-height:44px;transition:opacity .25s,transform .25s}
#coach .cbody.out{opacity:0;transform:translateY(6px)}
#coach .cbody b{color:#fff3cf}#coach .g{color:#4ade80;font-weight:600}#coach .r{color:#f87171;font-weight:600}
#coach .chint{margin:6px 16px 0;padding:6px 10px;border-radius:8px;background:rgba(240,201,111,.1);border-left:3px solid #f0c96f;color:#f6e7bf;font-size:13px;display:none}
#coach .chint.on{display:block;animation:coachin .35s ease}
#coach .cok{margin:6px 16px 0;color:#4ade80;font-weight:700;display:none}#coach .cok.on{display:block;animation:pop .4s ease}
@keyframes pop{0%{transform:scale(.8);opacity:0}60%{transform:scale(1.08)}100%{transform:none;opacity:1}}
#coach .cbtns{display:flex;gap:8px;padding:10px 14px 12px;justify-content:flex-end;align-items:center}
#coach .cbtns .skip{margin-right:auto;background:transparent;border:0;color:#8b97a6;font-size:12px;padding:4px}
#coach .cbtns .skip:hover{color:#efe6d2}
#coach .cbtns .go{background:linear-gradient(180deg,#d9a441,#8d6320);border:1px solid #f0c96f;color:#fff;font-weight:700;padding:7px 16px}
#coach .cbtns .alt{background:rgba(48,60,78,.9);border:1px solid #4a5a70}
#coach .cbtns button[hidden]{display:none}
#tuthand{position:fixed;left:0;top:0;width:44px;height:44px;z-index:12;pointer-events:none;display:none;transform:translate(-8px,-4px);
 transition:left .9s cubic-bezier(.45,.05,.25,1),top .9s cubic-bezier(.45,.05,.25,1),opacity .3s;filter:drop-shadow(0 4px 6px rgba(0,0,0,.5))}
#tuthand.on{display:block}
#tuthand.tap svg{animation:tap .35s ease}@keyframes tap{50%{transform:scale(.82) translateY(3px)}}
.tutripple{position:fixed;width:16px;height:16px;margin:-8px 0 0 -8px;border-radius:50%;border:3px solid #f0c96f;z-index:11;pointer-events:none;animation:ripple .6s ease-out forwards}
@keyframes ripple{to{width:70px;height:70px;margin:-35px 0 0 -35px;opacity:0;border-width:1px}}
#tutblock{position:fixed;inset:0;z-index:8;display:none;cursor:wait}#tutblock.on{display:block}
.tutglow{position:relative;z-index:10!important;animation:tglow 1.3s ease-in-out infinite!important;outline:2px solid #f0c96f!important;outline-offset:2px}
@keyframes tglow{0%,100%{box-shadow:0 0 0 0 rgba(240,201,111,.7)}50%{box-shadow:0 0 18px 6px rgba(240,201,111,.55)}}
.lessons{display:grid;grid-template-columns:repeat(2,1fr);gap:10px;margin:12px 0 18px}
.lesson{display:flex;gap:12px;align-items:center;text-align:left;margin:0;padding:12px;border-radius:12px;background:rgba(30,36,46,.9);border:1px solid #3a4658;transition:transform .12s,border-color .12s}
.lesson:hover{transform:translateY(-2px);border-color:#e2b65a}
.lesson .ln{width:38px;height:38px;flex:none;border-radius:50%;display:flex;align-items:center;justify-content:center;font:700 16px Georgia,serif;background:#232a35;border:2px solid #4a5a70;color:#d9b45a}
.lesson.done .ln{background:#21492f;border-color:#4ade80;color:#c8ffd8}
.lesson b{display:block;color:#fff3cf;font-size:15px}.lesson small{display:block;color:#9aa6b4;font-size:12px;line-height:1.35;margin-top:2px}
.lesson .lt{margin-left:auto;font-size:11px;color:#8b97a6;white-space:nowrap}
@media (max-width:820px){#coach{left:6px;right:6px;width:auto;max-width:none;top:48px;bottom:auto}.lessons{grid-template-columns:1fr}}

</style></head><body>
<div id="left"><canvas id="c"></canvas><div id="topbar"></div>
<div id="mapctl"><div class="row2"><button onclick="nextCity(-1)" title="Previous city">◀ 🏠</button><button onclick="nextCity(1)" title="Next city (C)">🏠 ▶</button></div>
 <button onclick="nextUnit()" title="Next Ironling (N)">🫧 Next Ironling</button><button class="nextturn" id="ntbtn" onclick="endTurn()">End turn ▶</button></div><div id="tip"></div><div id="fcast"></div><div id="banner"></div>
<div id="help">Drag: rotate · Right-drag / Shift-drag: pan · Wheel: zoom · Double-click: reset view · Click: select / act · Hover: inspect</div>
<div id="labels" style="position:absolute;inset:0;pointer-events:none;overflow:hidden"></div><div id="toast"></div><button id="viewbtn" onclick="resetCam()">⟲ View</button><div id="minizoom"><button onclick="miniZoom(-1)" title="Zoom the minimap out">−</button><span id="minizl">1×</span><button onclick="miniZoom(1)" title="Zoom the minimap in">+</button></div><canvas id="mini" width="360" height="360" title="Minimap - click to jump there, scroll or use + / − to zoom"></canvas>
<div id="err">Your browser could not start WebGL, so the 3D view can't run. Try Chrome, Edge or Firefox, and turn on hardware acceleration.</div></div>
<div id="sv"><div class="box">
 <h2 style="margin:0 0 6px">💾 Save / Load</h2>
 <div class="note">Saves are kept in the <b>saves</b> folder next to the game. The game also autosaves every few days and when it ends, and picks up from the autosave when you start it again.</div>
 <div style="display:flex;gap:6px;margin:10px 0"><input id="svname" placeholder="Name for this save" maxlength="40" onkeydown="if(event.key=='Enter')doSave()"><button onclick="doSave()" style="background:#2e8b57">Save</button></div>
 <div id="svmsg" class="note"></div><div id="svlist"></div>
 <div style="margin-top:10px"><button onclick="document.getElementById('sv').style.display='none'">Close</button></div>
</div></div>
<div id="set"><div class="box">
 <h2>⚙ Game settings</h2>
 <div class="note">Saving writes <span id="cfgpath"></span> and starts a new game. API keys are stored only in the .env file next to the game, on this PC, and are never shown again.</div>
 <h3>Game</h3>
 <div class="presets" style="margin-bottom:8px">Presets: <button onclick="preset2('skirmish')">⚔ Quick skirmish</button><button onclick="preset2('campaign')">🗺 Campaign</button>
 <span class="note">sets the map, kingdoms, day limit and win conditions - you can still change anything after</span></div>
 <div class="grid">
  <label>Map size (12–64)<input id="g_map_size" type="number" min="12" max="64"></label>
  <label>Neutral villages (0–120)<input id="g_villages" type="number" min="0" max="120"></label>
  <label>Autosave every (days)<input id="g_autosave_days" type="number" min="1" max="100"></label>
  <label>Day limit<input id="g_max_days" type="number" min="20" max="1000"></label>
  <label>Turn timer for people, in seconds (0 = no limit)<input id="g_turn_timer" type="number" min="0" max="3600" step="15"></label>
  <label>Dragon egg appears on day<input id="g_egg_day" type="number" min="1"></label>
  <label>Days to hatch the egg<input id="g_hatch_days" type="number" min="1" max="50"></label>
  <label>Seconds between days<input id="g_turn_delay_seconds" type="number" min="0" max="10" step="0.1"></label>
 </div>
 <label class="muted" style="display:block;margin-top:8px"><input type="checkbox" id="g_allow_phones"> Let phones/tablets on my Wi-Fi play (needs a restart of the game; the game window then shows the link)</label>
 <h3>Game mode</h3>
 <div class="grid">
  <label>Mode<select id="g_mode" onchange="modeUI()"><option value="standard">Standard</option><option value="rebellion">Rebellion</option></select></label>
  <label class="rebonly">Liege lord (the empire)<select id="g_liege"></select></label>
  <label class="rebonly">Tribute vassals pay (% of income)<input id="g_tribute_percent" type="number" min="0" max="75"></label>
  <label class="rebonly">Rebels win by out-holding the empire for (days)<input id="g_rebel_hold_days" type="number" min="1" max="100"></label>
 </div>
 <div class="note rebonly">Rebellion: one kingdom starts as a big empire; everyone else is its vassal, at peace with it and paying tribute. Declare independence when you're ready. Rebels win by taking the empire's capital or by holding more cities than it for the set number of days; if a rebel's own capital falls, the rebellion is crushed. The empire wins if it lasts to the day limit. Domination and wonder wins are off in this mode.</div>
 <h3>Ways to win</h3>
 <div class="grid">
  <label><span><input type="checkbox" id="g_win_domination"> Domination</span></label>
  <label>…needs this % of all cities<input id="g_domination_share" type="number" min="30" max="100"></label>
  <label>…held for this many days<input id="g_domination_days" type="number" min="1" max="100"></label>
  <label><span><input type="checkbox" id="g_win_wonder"> Wonder</span></label>
  <label>Wonder cost (stars)<input id="g_wonder_cost" type="number" min="5" max="10000"></label>
  <label>Wonder must stand for (days)<input id="g_wonder_days" type="number" min="1" max="100"></label>
  <label><span><input type="checkbox" id="g_eggs"> Dragon egg</span></label>
  <label><span><input type="checkbox" id="g_siege_blocks_training"> Besieged cities can't train</span></label>
  <label><span><input type="checkbox" id="g_quests"> Quests &amp; secret missions</span></label>
  <label><span><input type="checkbox" id="g_vassals"> Vassal kingdoms (Lords, surrender)</span></label>
  <label><span><input type="checkbox" id="g_barbarians"> Barbarian camps</span></label>
  <label><span><input type="checkbox" id="g_world_events"> World events</span></label>
  <label><span><input type="checkbox" id="g_seasons"> Seasons (summer harvest, hard winters)</span></label>
 </div>
 <div class="note">Conquest (last kingdom standing) always wins, and the best score wins at the day limit.</div>
 <h3>AI cost limits</h3>
 <div class="grid">
  <label>Max AI calls per kingdom per game<input id="g_max_ai_calls_per_kingdom" type="number" min="0" max="5000"></label>
  <label>Max reply length (tokens)<input id="g_max_output_tokens" type="number" min="200" max="8000"></label>
  <label>Request timeout (seconds)<input id="g_request_timeout_seconds" type="number" min="10" max="600"></label>
 </div>
 <h3>Kingdoms (2–8)</h3><div id="kcs"></div>
 <button onclick="addKingdom()">+ Add kingdom</button>
 <div style="margin-top:14px"><button onclick="saveSettings()" style="background:#2e8b57">Save &amp; start new game</button>
 <button onclick="closeSettings()">Cancel</button> <span id="savemsg"></span></div>
</div></div>
<div id="cine"><div class="vig"></div><div class="grain"></div><div class="bar t"></div><div class="bar b"></div>
 <div class="cap" id="cinecap"><div class="ck" id="cinek"></div><div class="ct" id="cinet"></div></div><div class="fade" id="cinefade"></div></div>
<div id="fxtext"></div><div id="endscreen"></div>
<div id="menu">
 <div class="mleft">
  <div class="logo"><svg viewBox="0 0 64 64"><defs><linearGradient id="lg" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#fff3cf"/><stop offset=".6" stop-color="#e2b65a"/><stop offset="1" stop-color="#8d6320"/></linearGradient></defs>
   <path d="M32 4 L56 12 V30 C56 45 45 55 32 60 C19 55 8 45 8 30 V12 Z" fill="#1b2230" stroke="url(#lg)" stroke-width="3"/>
   <g stroke="url(#lg)" stroke-width="3.2" stroke-linecap="round"><path d="M19 17 L45 45"/><path d="M45 17 L19 45"/></g>
   <g fill="url(#lg)"><rect x="14" y="40" width="10" height="3.4" rx="1.5" transform="rotate(-45 19 41.7)"/><rect x="40" y="40" width="10" height="3.4" rx="1.5" transform="rotate(45 45 41.7)"/></g>
   <circle cx="32" cy="31" r="5" fill="#b3261e" stroke="url(#lg)" stroke-width="2"/></svg>
   <h1>IRON<br>FEUD</h1></div>
  <div class="tagline">Eight civilizations. One island. No mercy.</div>
  <button class="mbtn primary" id="mb_continue" onclick="menuContinue()"><span class="ic">▶</span><span>Continue<small id="mb_contsub"></small></span></button>
  <button class="mbtn" data-p="skirmish" onclick="menuShow('skirmish')"><span class="ic">⚔</span><span>Skirmish<small>A quick war on a small island</small></span></button>
  <button class="mbtn" data-p="campaign" onclick="menuShow('campaign')"><span class="ic">🗺</span><span>Campaign<small>A long war on a big map, over a few weekends</small></span></button>
  <button class="mbtn" data-p="rebellion" onclick="menuShow('rebellion')"><span class="ic">🔥</span><span>Rebellion<small>Start as a vassal and break free from an empire</small></span></button>
  <button class="mbtn" data-p="zombie" onclick="menuShow('zombie')"><span class="ic">🧟</span><span>Zombie Siege<small>All the living together - survive the endless dead</small></span></button>
  <div class="msep"></div>
  <button class="mbtn" data-p="maps" onclick="menuShow('maps')"><span class="ic">✏</span><span>Map editor<small>Draw your own island and play it</small></span></button>
  <button class="mbtn" data-p="load" onclick="menuShow('load')"><span class="ic">💾</span><span>Load game</span></button>
  <button class="mbtn" data-p="options" onclick="menuShow('options')"><span class="ic">⚙</span><span>Options<small>Sound, graphics, gameplay, controls</small></span></button>
  <button class="mbtn" data-p="howto" onclick="menuShow('howto')"><span class="ic">📜</span><span>How to play</span></button>
  <button class="mbtn" data-p="friends" onclick="menuShow('friends')"><span class="ic">🌐</span><span>Play with friends<small>Invite friends on your Wi-Fi or over the internet</small></span></button>
  <button class="mbtn" data-p="story" onclick="menuShow('story')"><span class="ic">👑</span><span>Story: The Iron Crown<small>Five chapters, with cutscenes between the battles</small></span></button>
  <button class="mbtn" data-p="challenges" onclick="menuShow('challenges')"><span class="ic">🏅</span><span>Challenges &amp; achievements<small>Short battles with a goal, and trophies to collect</small></span></button>
  <button class="mbtn" onclick="introPlay()"><span class="ic">🎬</span><span>Watch the intro<small>How the feud began</small></span></button>
  <button class="mbtn" data-p="feedback" onclick="menuShow('feedback')"><span class="ic">💬</span><span>Send feedback<small>Found a bug or have an idea? Tell us</small></span></button>
  <button class="mbtn" onclick="openSettings()"><span class="ic">🧠</span><span>AI &amp; advanced rules<small>Pick AI models, keys and every rule</small></span></button>
  <button class="mbtn" onclick="menuQuit()"><span class="ic">⏻</span><span>Quit to desktop</span></button>
  <div class="mfoot" id="mfoot">Iron Feud</div>
 </div>
 <div class="mcenter"><button class="mback" onclick="menuShow('home')">← Back to the menu</button><div id="mpanel" class="mpanel"></div></div>
</div>
<div id="scrim" onclick="drawerClose()"></div>
<div id="drawer">
 <div class="dh"><h3>Your civilization</h3><button class="ghost" onclick="drawerClose()">✕</button></div>
 <div class="db" id="drawerbody"></div>
 <div class="df"><button class="ghost" onclick="drawerReset()">Use historic names</button><button class="bigbtn" style="font-size:15px;padding:9px 20px" onclick="drawerSave()">Save</button></div>
</div>
<div id="pass"><div class="big2" style="font-size:24px" id="passname"></div><div class="muted">Hand the device over. The map is hidden until they're ready.</div>
 <button onclick="passOK()">I'm ready - start my turn</button></div>
<div id="dock">
 <button data-pop="events" onclick="popToggle('events')" title="Events (E)"><span>📜</span><i class="bdg" id="bdg_events"></i><em>Events</em></button>
 <button data-pop="kingdoms" onclick="popToggle('kingdoms')" title="Kingdoms (K)"><span>👑</span><em>Kingdoms</em></button>
 <button data-pop="world" onclick="popToggle('world')" title="Victory &amp; world (V)"><span>🏆</span><i class="bdg dot" id="bdg_world"></i><em>Victory</em></button>
 <button data-pop="quests" onclick="popToggle('quests')" title="Quests &amp; missions (Q)"><span>🎯</span><em>Quests</em></button>
 <button data-pop="relics" onclick="popToggle('relics')" title="Legendary relics"><span>✨</span><em>Relics</em></button>
 <button data-pop="research" onclick="popToggle('research')" title="Research (R)"><span>🔬</span><i class="bdg dot" id="bdg_research"></i><em>Research</em></button>
 <button data-pop="diplo" onclick="popToggle('diplo')" title="Treaties &amp; messages (T)"><span>🕊</span><i class="bdg" id="bdg_diplo"></i><em>Diplomacy</em></button>
 <button data-pop="chat" onclick="popToggle('chat')" title="Chat with the other players (C)"><span>💬</span><i class="bdg" id="bdg_chat"></i><em>Chat</em></button>
 <button data-pop="game" onclick="popToggle('game')" title="Game: pause, speed, save (G)"><span>⚙</span><em>Game</em></button>
</div>
<div id="pops">
 <div class="pop" id="pop_chat"><div class="ph"><b>💬 Players &amp; chat</b><button class="px" onclick="popClose()">✕</button></div><div class="pb"><div id="mpbox"></div>
  <div id="chatlog" class="chatlog"></div>
  <div class="emotes"></div>
  <form class="chatin" onsubmit="event.preventDefault();chatSend()"><input id="chattxt" maxlength="200" placeholder="Say something…" autocomplete="off"><button>Send</button></form></div></div>
 <div class="pop" id="pop_events"><div class="ph"><b>📜 Events</b><button class="px" onclick="popClose()">✕</button></div><div class="pb"><div id="log"></div></div></div>
 <div class="pop" id="pop_kingdoms"><div class="ph"><b>👑 Kingdoms</b><button class="px" onclick="popClose()">✕</button></div><div class="pb"><div id="ks"></div></div></div>
 <div class="pop" id="pop_world"><div class="ph"><b>🏆 Victory &amp; world</b><button class="px" onclick="popClose()">✕</button></div><div class="pb"><div id="vw"></div></div></div>
 <div class="pop" id="pop_quests"><div class="ph"><b>🎯 Quests &amp; missions</b><button class="px" onclick="popClose()">✕</button></div><div class="pb"><div id="pq"></div></div></div>
 <div class="pop" id="pop_relics"><div class="ph"><b>✨ Legendary relics</b><button class="px" onclick="popClose()">✕</button></div><div class="pb"><div id="pr"></div></div></div>
 <div class="pop" id="pop_research"><div class="ph"><b>🔬 Research</b><button class="px" onclick="popClose()">✕</button></div><div class="pb"><div id="research"></div></div></div>
 <div class="pop" id="pop_diplo"><div class="ph"><b>🕊 Treaties &amp; messages</b><button class="px" onclick="popClose()">✕</button></div><div class="pb"><div id="treaties"></div>
  <div id="msgs"><div id="inbox"></div>
   <div style="display:flex;gap:4px;margin-top:8px"><select id="msgto"></select><input id="msgtext" placeholder="Message to another kingdom…" maxlength="300" style="flex:1;min-width:0" onkeydown="if(event.key=='Enter')sendMsg()"><button onclick="sendMsg()">Send</button></div></div></div></div>
 <div class="pop" id="pop_game"><div class="ph"><b>⚙ Game</b> <span class="muted" id="day"></span><button class="px" onclick="popClose()">✕</button></div><div class="pb">
  <div class="gbtns"><button id="menubtn" onclick="popClose();menuOpenFn()">☰ Main menu</button><button onclick="ctl('pause')">⏸ Pause</button><button onclick="ctl('resume')">▶ Play</button>
  <button onclick="ctl('step')">⏭ Step 1 day</button><button onclick="openSaves()">💾 Save / Load</button>
  <button onclick="if(confirm('Start a new game? (Your current game is autosaved.)'))ctl('reset')">↺ New game</button>
  <button onclick="openSettings()" style="background:#5b4bd1">⚙ Settings</button></div>
  <label class="muted" style="display:block;margin-top:10px"><input type="checkbox" id="namesbox" checked onchange="showNames=this.checked;OPT.names=this.checked;saveOpts()"> Show city names</label>
  <label class="muted" id="revealbox" style="display:none;margin-top:4px"><input type="checkbox" id="reveal" onchange="poll()"> Show whole map (spectator mode - no orders)</label>
  <div class="muted" style="margin-top:8px">Speed: <input type="range" min="0" max="3" step="0.1" value="0.6" id="spd" onchange="ctl('speed',this.value)"> <span id="spdv"></span>s/day</div>
  <div class="note" style="margin-top:10px">Shortcuts: E events · K kingdoms · V victory · Q quests · R research · T treaties · G game · Esc closes</div></div></div>
</div>
<div id="selcard"><div id="play" style="display:none"><button class="selfold" onclick="selFold()" title="Fold / unfold">▾</button><div id="playin"></div></div></div>
<script>
"use strict";
// ---------------------------------------------------------------- online: opened through the relay at /r/ROOM/, every call goes to that room
const RELAY=(location.pathname.match(/^\/r\/([A-Z0-9]{4,8})\//)||[])[1]||'';
if(RELAY){const P='/r/'+RELAY,f0=window.fetch.bind(window);window.fetch=(u,o)=>f0(typeof u=='string'&&u[0]=='/'&&!u.startsWith(P+'/')?P+u:u,o)}
const GUEST=()=>!!(REAL||S)&&(REAL||S).host===false;   // a friend's device: plays their own kingdom, the host runs the game
// ---------------------------------------------------------------- state polling
let S=null, mapKey=null;
async function ctl(a,v){await fetch('/control',{method:'POST',body:JSON.stringify({action:a,value:v})});poll()}
function esc(s){return String(s).replace(/[&<>]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;'}[c]))}
let DEMO=false,REAL=null,pendingCam=null,demoPolls=0,STATEGEN=0;   // STATEGEN: bumped whenever the game is switched, so a late answer about the old game is ignored
function demoWanted(){return !RELAY&&!GUEST()&&typeof menuOpen!='undefined'&&((menuOpen&&OPT.menubg!==false)||(typeof INTRO!='undefined'&&INTRO))&&!/nodemo/.test(location.search)}
function demoStart(){DEMO=true;pendingCam=S&&!S.demo?Object.assign({},cam):null;document.body.classList.add('demo');CINE.shot=null;CINE.capT=0;fxReset()}
function demoStop(){if(!DEMO)return;DEMO=false;document.body.classList.remove('demo');mapKey=null;fxReset()}
const MP={tok:'',name:'',chatSeen:0};
async function poll(){poll.busy=1;poll.t=performance.now();try{await pollIn()}finally{poll.busy=0}}
async function pollIn(){try{
 if(typeof REPLAY!='undefined'&&REPLAY)return;
 if(demoWanted()){
  if(demoPolls++%6==0||!REAL){const rr=await fetch('/state');REAL=await rr.json()}
  const r=await fetch('/demo');const d=await r.json();if(!demoWanted())return;if(!DEMO)demoStart();onState(d);return}
 if(DEMO)demoStop();
 const rv=document.getElementById('reveal'),qs=[];if(rv&&rv.checked)qs.push('reveal=1');if(MP.tok)qs.push('token='+MP.tok);const g0=STATEGEN;const r=await fetch('/state'+(qs.length?'?'+qs.join('&'):''));const s=await r.json();
 if(g0!==STATEGEN)return;   // asked before the game was switched: stale
 if(s.lobby){lobbyShow(s);return}lobbyHide();crashCheck(s);if(!updCheck.done&&s.site){updCheck.done=1;setTimeout(updCheck,4000)}
 if(s.host&&s.online&&s.online.state=='on'&&s.me&&s.day<=1&&s.seats&&!s.seats.some(x=>x.you)&&s.seats.some(x=>x.idx==s.me.idx&&!x.player)&&pollIn.kept!==s.seed){pollIn.kept=s.seed;S=S||s;setTimeout(()=>seatClaim(s.me.idx),0)}   // a new game with the room open: keep the host's own kingdom
 if(DEMO||demoWanted())return;REAL=s;onState(s);try{achScan(s)}catch(e){}if(pendingCam){Object.assign(cam,pendingCam);pendingCam=null}}catch(e){}}
setInterval(()=>{if(poll.busy||(RELAY||GUEST())&&performance.now()-(poll.t||0)<900)return;poll()},400);   // friends far away ask a little less often

// ---------------------------------------------------------------- tiny WebGL renderer (no libraries)
const cv=document.getElementById('c');
const gl=cv.getContext('webgl',{antialias:true});
if(!gl){document.getElementById('err').style.display='flex'}
const VS=`attribute vec3 aP;attribute vec3 aN;attribute vec3 aC;attribute vec2 aB;
uniform mat4 uVP,uM;uniform float uT,uWave,uTree,uFogV,uNv;uniform vec3 uPush[16];uniform sampler2D uFogT;varying vec3 vN,vW,vC;varying float vH;
void main(){vec4 w=uM*vec4(aP,1.);vec3 wn=mat3(uM)*aN;vH=-9.;
 if(uWave>0.5){float p1=uT*1.1+w.x*0.9+w.z*0.5,p2=uT*1.7-w.x*0.6+w.z*1.3,p3=uT*2.6+w.x*1.9-w.z*1.1;
  float h=0.028*sin(p1)+0.018*sin(p2)+0.009*sin(p3);w.y+=h;
  float gx=0.0252*cos(p1)-0.0108*cos(p2)+0.0171*cos(p3),gz=0.014*cos(p1)+0.0234*cos(p2)-0.0099*cos(p3);
  wn=normalize(vec3(-gx*2.5,1.,-gz*2.5));vH=h/0.055;}
 if(uTree>0.5){float hh=clamp((w.y-0.33)/0.85,0.,1.);hh*=hh;
  vec2 dsp=vec2(sin(uT*1.3+aB.x*0.8+aB.y*0.6),cos(uT*1.1+aB.x*0.5-aB.y*0.7))*0.035;
  for(int i=0;i<16;i++){vec2 d=aB-uPush[i].xy;float dl=length(d)+0.0001;dsp+=d/dl*uPush[i].z*(1.-smoothstep(0.08,0.8,dl))*0.6;}
  float dL=length(dsp);if(dL>0.26)dsp*=0.26/dL;   // a tree leans aside, but never further than this
  w.xz+=dsp*hh;w.y-=dot(dsp,dsp)*hh*0.5;}
 if(uFogV>0.5&&w.x>=0.&&w.z>=0.&&w.x<=uNv&&w.z<=uNv){float ex=smoothstep(0.2,0.7,texture2DLod(uFogT,w.xz/uNv,0.).r);   // unexplored land sinks under a flat bank of cloud
  w.y=mix(0.82+0.05*sin(w.x*1.3+w.z*0.4)*cos(w.z*1.1),w.y,ex);}
 vW=w.xyz;vN=wn;vC=aC;gl_Position=uVP*w;}`;
const FS=`precision mediump float;uniform vec3 uL,uCam,uAmb,uSun,uFogC;uniform float uEm,uA,uFogOn,uN,uTf,uFogM;uniform vec2 uFogR;uniform sampler2D uFogT;varying vec3 vN,vW,vC;varying float vH;
float h2(vec2 p){return fract(sin(dot(p,vec2(127.1,311.7)))*43758.5453);}
float vn(vec2 p){vec2 i=floor(p),f=fract(p);f=f*f*(3.-2.*f);return mix(mix(h2(i),h2(i+vec2(1.,0.)),f.x),mix(h2(i+vec2(0.,1.)),h2(i+vec2(1.,1.)),f.x),f.y);}
void main(){vec3 n=normalize(vN);float d=max(dot(n,uL),0.);float sky=0.5+0.5*n.y;
 vec3 c=vC*((0.32+0.18*sky)*uAmb+0.62*d*uSun)+uEm*vC;
 if(vH>-5.){vec3 V=normalize(uCam-vW),Hh=normalize(uL+V);   // the sea: a smooth swell, a soft sheen towards the light and a gentle sun glint
  c*=0.95+0.08*clamp(vH*0.5+0.5,0.,1.);float fr=pow(1.-max(dot(n,V),0.),3.);c=mix(c,c*1.25+vec3(0.03,0.05,0.07),fr*0.35);
  c+=uSun*pow(max(dot(n,Hh),0.),120.)*0.35;
}
 if(uFogOn>0.5){vec4 fg=texture2D(uFogT,vW.xz/uN);float ex=smoothstep(0.25,0.75,fg.r),vi=smoothstep(0.25,0.75,fg.g);
  float outM=max(max(-vW.x,vW.x-uN),max(-vW.z,vW.z-uN));ex*=1.-smoothstep(-0.2,0.9,outM);vi*=1.-smoothstep(-0.2,0.9,outM);   // past the map's edge: unknown
  float g=dot(c,vec3(0.3,0.59,0.11));vec3 dim=mix(vec3(g),c,0.4)*0.6+vec3(0.01,0.02,0.05);c=mix(dim,c,vi);
  vec2 q=vW.xz;float nz=vn(q*0.7+vec2(uTf*0.04,uTf*0.025))*0.6+vn(q*1.9-vec2(uTf*0.05,0.))*0.3+vn(q*4.3)*0.1;
  vec3 cloud=mix(vec3(0.72,0.77,0.85),vec3(0.97,0.98,1.0),nz)*mix(vec3(1.0),min(vec3(1.0),uAmb*0.7+uSun*0.3),0.6);
  c=mix(cloud,c,ex);}
 float f=clamp((length(vW-uCam)-uFogR.x)/uFogR.y,0.,uFogM);c=mix(c,uFogC,f);
 gl_FragColor=vec4(pow(c,vec3(0.95)),uA);}`;
function sh(t,s){const o=gl.createShader(t);gl.shaderSource(o,s);gl.compileShader(o);if(!gl.getShaderParameter(o,gl.COMPILE_STATUS))throw gl.getShaderInfoLog(o);return o}
const P=gl.createProgram();gl.attachShader(P,sh(gl.VERTEX_SHADER,VS));gl.attachShader(P,sh(gl.FRAGMENT_SHADER,FS));gl.linkProgram(P);gl.useProgram(P);
const A={P:gl.getAttribLocation(P,'aP'),N:gl.getAttribLocation(P,'aN'),C:gl.getAttribLocation(P,'aC'),B:gl.getAttribLocation(P,'aB')};
const U={};for(const n of['uVP','uM','uL','uCam','uT','uWave','uEm','uA','uFogR','uTree','uPush','uFogOn','uN','uTf','uFogT','uFogV','uNv','uAmb','uSun','uFogC','uFogM'])U[n]=gl.getUniformLocation(P,n);
gl.enable(gl.DEPTH_TEST);gl.enable(gl.CULL_FACE);gl.uniform1f(U.uA,1);gl.blendFunc(gl.SRC_ALPHA,gl.ONE_MINUS_SRC_ALPHA);

// ---- matrices (column-major)
function mmul(a,b){const o=new Float32Array(16);for(let i=0;i<4;i++)for(let j=0;j<4;j++){let s=0;for(let k=0;k<4;k++)s+=a[k*4+j]*b[i*4+k];o[i*4+j]=s}return o}
function persp(f,a,n,fa){const t=1/Math.tan(f/2),o=new Float32Array(16);o[0]=t/a;o[5]=t;o[10]=(fa+n)/(n-fa);o[11]=-1;o[14]=2*fa*n/(n-fa);return o}
function lookAt(e,c,u){let z=[e[0]-c[0],e[1]-c[1],e[2]-c[2]];let l=Math.hypot(...z);z=z.map(v=>v/l);
 let x=[u[1]*z[2]-u[2]*z[1],u[2]*z[0]-u[0]*z[2],u[0]*z[1]-u[1]*z[0]];l=Math.hypot(...x);x=x.map(v=>v/l);
 const y=[z[1]*x[2]-z[2]*x[1],z[2]*x[0]-z[0]*x[2],z[0]*x[1]-z[1]*x[0]];
 return new Float32Array([x[0],y[0],z[0],0,x[1],y[1],z[1],0,x[2],y[2],z[2],0,-(x[0]*e[0]+x[1]*e[1]+x[2]*e[2]),-(y[0]*e[0]+y[1]*e[1]+y[2]*e[2]),-(z[0]*e[0]+z[1]*e[1]+z[2]*e[2]),1])}
function inv(m){const a=m,o=new Float32Array(16);
 const b00=a[0]*a[5]-a[1]*a[4],b01=a[0]*a[6]-a[2]*a[4],b02=a[0]*a[7]-a[3]*a[4],b03=a[1]*a[6]-a[2]*a[5],b04=a[1]*a[7]-a[3]*a[5],b05=a[2]*a[7]-a[3]*a[6],
 b06=a[8]*a[13]-a[9]*a[12],b07=a[8]*a[14]-a[10]*a[12],b08=a[8]*a[15]-a[11]*a[12],b09=a[9]*a[14]-a[10]*a[13],b10=a[9]*a[15]-a[11]*a[13],b11=a[10]*a[15]-a[11]*a[14];
 let d=b00*b11-b01*b10+b02*b09+b03*b08-b04*b07+b05*b06;if(!d)return null;d=1/d;
 o[0]=(a[5]*b11-a[6]*b10+a[7]*b09)*d;o[1]=(a[2]*b10-a[1]*b11-a[3]*b09)*d;o[2]=(a[13]*b05-a[14]*b04+a[15]*b03)*d;o[3]=(a[10]*b04-a[9]*b05-a[11]*b03)*d;
 o[4]=(a[6]*b08-a[4]*b11-a[7]*b07)*d;o[5]=(a[0]*b11-a[2]*b08+a[3]*b07)*d;o[6]=(a[14]*b02-a[12]*b05-a[15]*b01)*d;o[7]=(a[8]*b05-a[10]*b02+a[11]*b01)*d;
 o[8]=(a[4]*b10-a[5]*b08+a[7]*b06)*d;o[9]=(a[1]*b08-a[0]*b10-a[3]*b06)*d;o[10]=(a[12]*b04-a[13]*b02+a[15]*b00)*d;o[11]=(a[9]*b02-a[8]*b04-a[11]*b00)*d;
 o[12]=(a[5]*b07-a[4]*b09-a[6]*b06)*d;o[13]=(a[0]*b09-a[1]*b07+a[2]*b06)*d;o[14]=(a[13]*b01-a[12]*b03-a[14]*b00)*d;o[15]=(a[8]*b03-a[9]*b01+a[10]*b00)*d;return o}
// translate * rotY * rotZ * scale
function TRS(tx,ty,tz,sx,sy,sz,ry=0,rz=0){const c=Math.cos(ry),s=Math.sin(ry),cz=Math.cos(rz),szn=Math.sin(rz);
 // R = Ry*Rz
 const r00=c*cz,r01=-c*szn,r02=s, r10=szn,r11=cz,r12=0, r20=-s*cz,r21=s*szn,r22=c;
 return new Float32Array([r00*sx,r10*sx,r20*sx,0, r01*sy,r11*sy,r21*sy,0, r02*sz,r12*sz,r22*sz,0, tx,ty,tz,1])}

// ---- meshes: arrays of [px,py,pz,nx,ny,nz]
function boxGeo(){const v=[];const f=[[[1,0,0],[0,0,1],[0,1,0]],[[-1,0,0],[0,0,-1],[0,1,0]],[[0,1,0],[1,0,0],[0,0,-1]],[[0,-1,0],[1,0,0],[0,0,1]],[[0,0,1],[1,0,0],[0,1,0]],[[0,0,-1],[-1,0,0],[0,1,0]]];
 for(const[n,u,w]of f){const c=[n[0]*.5,n[1]*.5+.5,n[2]*.5];const p=(a,b)=>[c[0]+u[0]*a+w[0]*b,c[1]+u[1]*a+w[1]*b,c[2]+u[2]*a+w[2]*b];
  const q=[p(-.5,-.5),p(.5,-.5),p(.5,.5),p(-.5,.5)];for(const i of[0,1,2,0,2,3])v.push(...q[i],...n)}return v}
function cylGeo(n,top=.5){const v=[];for(let i=0;i<n;i++){const a0=i/n*Math.PI*2,a1=(i+1)/n*Math.PI*2;
 const p=(a,r,y)=>[Math.cos(a)*r,y,Math.sin(a)*r];const nn=a=>[Math.cos(a),0,Math.sin(a)];
 const A0=p(a0,.5,0),A1=p(a1,.5,0),B0=p(a0,top,1),B1=p(a1,top,1);
 v.push(...A0,...nn(a0),...B1,...nn(a1),...A1,...nn(a1),...A0,...nn(a0),...B0,...nn(a0),...B1,...nn(a1));
 v.push(0,1,0,0,1,0,...B1,0,1,0,...B0,0,1,0);v.push(0,0,0,0,-1,0,...A0,0,-1,0,...A1,0,-1,0)}return v}
function coneGeo(n){const v=[];for(let i=0;i<n;i++){const a0=i/n*Math.PI*2,a1=(i+1)/n*Math.PI*2,am=(a0+a1)/2;
 const s=.45,nn=[Math.cos(am)*1,s,Math.sin(am)*1];const l=Math.hypot(...nn);const N=nn.map(x=>x/l);
 v.push(Math.cos(a0)*.5,0,Math.sin(a0)*.5,...N,0,1,0,...N,Math.cos(a1)*.5,0,Math.sin(a1)*.5,...N);
 v.push(0,0,0,0,-1,0,Math.cos(a0)*.5,0,Math.sin(a0)*.5,0,-1,0,Math.cos(a1)*.5,0,Math.sin(a1)*.5,0,-1,0)}return v}
function sphGeo(la,lo){const v=[];const P=(i,j)=>{const t=i/la*Math.PI,p=j/lo*Math.PI*2;return[Math.sin(t)*Math.cos(p)*.5,Math.cos(t)*.5,Math.sin(t)*Math.sin(p)*.5]};
 for(let i=0;i<la;i++)for(let j=0;j<lo;j++){const a=P(i,j),b=P(i+1,j),c=P(i+1,j+1),d=P(i,j+1);const N=x=>x.map(k=>k*2);
  v.push(...a,...N(a),...d,...N(d),...c,...N(c),...a,...N(a),...c,...N(c),...b,...N(b))}return v}
// fix winding so CULL_FACE keeps outward faces: compute and flip by normal
function fixWind(v){for(let i=0;i<v.length;i+=18){const p=k=>[v[i+k*6],v[i+k*6+1],v[i+k*6+2]];const a=p(0),b=p(1),c=p(2);
 const u=[b[0]-a[0],b[1]-a[1],b[2]-a[2]],w=[c[0]-a[0],c[1]-a[1],c[2]-a[2]];const cr=[u[1]*w[2]-u[2]*w[1],u[2]*w[0]-u[0]*w[2],u[0]*w[1]-u[1]*w[0]];
 const n=[v[i+3]+v[i+9]+v[i+15],v[i+4]+v[i+10]+v[i+16],v[i+5]+v[i+11]+v[i+17]];
 if(cr[0]*n[0]+cr[1]*n[1]+cr[2]*n[2]<0){for(let k=0;k<6;k++){const t=v[i+6+k];v[i+6+k]=v[i+12+k];v[i+12+k]=t}}}return v}
function mkMesh(v){fixWind(v);const b=gl.createBuffer();gl.bindBuffer(gl.ARRAY_BUFFER,b);gl.bufferData(gl.ARRAY_BUFFER,new Float32Array(v),gl.STATIC_DRAW);return{b,n:v.length/6,raw:v}}
const M={box:mkMesh(boxGeo()),cyl:mkMesh(cylGeo(14)),cone:mkMesh(coneGeo(14)),pyr:mkMesh(coneGeo(4)),sph:mkMesh(sphGeo(10,16)),rock:mkMesh(coneGeo(6)),
 // low-detail versions for the thousands of trees and clouds on big maps
 cylLo:mkMesh(cylGeo(5)),coneLo:mkMesh(coneGeo(6)),sphLo:mkMesh(sphGeo(4,7))};

function hex(h){h=h.replace('#','');if(h.length==3)h=h.split('').map(c=>c+c).join('');const n=parseInt(h,16);return[(n>>16&255)/255,(n>>8&255)/255,(n&255)/255]}
const mix=(a,b,t)=>a.map((v,i)=>v*(1-t)+b[i]*t);
const ID=TRS(0,0,0,1,1,1);
let FARCAP=null;   // while a distant Ironling's look is being baked, its parts are collected here instead of drawn
// a frustum test in clip space (r: a generous radius in tiles) - things off screen are skipped
let VPM=null;function onScr(x,y,z,r){const m=VPM;if(!m)return true;const w=m[3]*x+m[7]*y+m[11]*z+m[15];if(w<-r)return false;const L=w*1.08+r*3.6;
 const cx=m[0]*x+m[4]*y+m[8]*z+m[12];if(cx<-L||cx>L)return false;const cy=m[1]*x+m[5]*y+m[9]*z+m[13];return cy>-L&&cy<L}
// GL state the simple drawer leaves behind: any other code that touches buffers or attributes marks it stale
const GLS={m:null,u:new Map()};
(()=>{for(const f of['bindBuffer','vertexAttribPointer','enableVertexAttribArray','disableVertexAttribArray']){const o=gl[f].bind(gl);gl[f]=(...a)=>{GLS.m=null;return o(...a)};gl['_'+f]=o}
 const u1=gl.uniform1f.bind(gl);gl._uniform1f=u1;gl.uniform1f=(l,v)=>{if(GLS.u.get(l)===v)return;GLS.u.set(l,v);u1(l,v)};
 const up=gl.useProgram.bind(gl);gl.useProgram=p=>{GLS.u.clear();GLS.m=null;up(p)}})();
function draw(m,col,mat,em=0){if(FARCAP){FARCAP.push([m,col,mat]);return}if(GLS.m!==m){gl._bindBuffer(gl.ARRAY_BUFFER,m.b);
  gl._vertexAttribPointer(A.P,3,gl.FLOAT,false,24,0);gl._enableVertexAttribArray(A.P);
  gl._vertexAttribPointer(A.N,3,gl.FLOAT,false,24,12);gl._enableVertexAttribArray(A.N);gl._disableVertexAttribArray(A.C);GLS.m=m}
 gl.vertexAttrib3f(A.C,col[0],col[1],col[2]);
 gl.uniformMatrix4fv(U.uM,false,mat);gl.uniform1f(U.uEm,em);gl.uniform1f(U.uWave,0);gl.drawArrays(gl.TRIANGLES,0,m.n)}

// ---- baked static terrain (one draw call)
let terrainBuf=null,terrainN=0;
function bake(items){const out=[];for(const[m,col,mat]of items){const r=m.raw;for(let i=0;i<r.length;i+=6){const x=r[i],y=r[i+1],z=r[i+2];
 out.push(mat[0]*x+mat[4]*y+mat[8]*z+mat[12],mat[1]*x+mat[5]*y+mat[9]*z+mat[13],mat[2]*x+mat[6]*y+mat[10]*z+mat[14]);
 const nx=r[i+3],ny=r[i+4],nz=r[i+5];let a=mat[0]*nx+mat[4]*ny+mat[8]*nz,b=mat[1]*nx+mat[5]*ny+mat[9]*nz,c=mat[2]*nx+mat[6]*ny+mat[10]*nz;const l=Math.hypot(a,b,c)||1;
 out.push(a/l,b/l,c/l,...col)}}return out}
function hash(x,y){let h=(x*374761393+y*668265263)^0x5bf03635;h=(h^(h>>13))*1274126177;return((h^(h>>16))>>>0)/4294967295}
const HL=0.35,HW=0.12; // land / water top heights
const TCOL={'.':hex('#76b05e'),'f':hex('#5b9a4c'),'^':hex('#8f8a7f'),'~':hex('#2a6a9e'),'r':hex('#3d86c6')};
function tileTop(x,y){const r=S.terrain[y],t=r&&r[x];if(t==null)return HW;   // off the map (or left over from a bigger one): sea level
 return t=='~'?HW:t=='r'?HL-.06:t=='i'?HL-.08:HL}

// ---------------------------------------------------------------- camera
const cam={yaw:0.6,pitch:0.85,dist:22,tx:8,tz:8};
function maxDist(){return Math.max(60,(S?S.N:16)*1.8)}
function resetCam(){if(!S)return;cam.yaw=0.6;cam.pitch=0.85;cam.dist=S.N<=24?S.N*1.35:28;
 let cx=S.N/2,cz=S.N/2;const me=S.me&&S.me.cities&&S.me.cities[0];if(S.N>24&&me){cx=me.x+.5;cz=me.y+.5}cam.tx=cx;cam.tz=cz}
let drag=null;
const ptrs=new Map();let gest=null;
function panBy(dx,dy){TCAM=null;const s=cam.dist*0.0018;cam.tx-=(Math.cos(cam.yaw)*dx+Math.sin(cam.yaw)*dy)*s;cam.tz-=(-Math.sin(cam.yaw)*dx+Math.cos(cam.yaw)*dy)*s;   // the map follows your finger
 const N=S?S.N:16;cam.tx=Math.max(-2,Math.min(N+2,cam.tx));cam.tz=Math.max(-2,Math.min(N+2,cam.tz))}
function two(){const a=[...ptrs.values()];return{d:Math.hypot(a[0].x-a[1].x,a[0].y-a[1].y),mx:(a[0].x+a[1].x)/2,my:(a[0].y+a[1].y)/2}}
cv.addEventListener('contextmenu',e=>e.preventDefault());
function twoAng(){const a=[...ptrs.values()];return Math.atan2(a[1].y-a[0].y,a[1].x-a[0].x)}
let pressT=null;
cv.addEventListener('pointerdown',e=>{cv.setPointerCapture(e.pointerId);ptrs.set(e.pointerId,{x:e.clientX,y:e.clientY});
 const touch=e.pointerType=='touch';clearTimeout(pressT);
 if(ptrs.size==1){gest={pan:e.button==2||e.shiftKey||(touch&&OPT.touch1!=='rotate'),moved:0,t:performance.now(),multi:false,touch};
  if(touch)pressT=setTimeout(()=>{if(gest&&!gest.multi&&gest.moved<9){gest.held=true;mouse={x:e.clientX,y:e.clientY};if(navigator.vibrate)navigator.vibrate(15);setTimeout(()=>{if(!gest)mouse=null},2600)}},480)}
 else if(ptrs.size==2){gest.multi=true;gest.two=two();gest.ang=twoAng()}drag=gest});
cv.addEventListener('pointermove',e=>{if(e.pointerType=='mouse')mouse={x:e.clientX,y:e.clientY};const p=ptrs.get(e.pointerId);if(!p)return;
 const dx=e.clientX-p.x,dy=e.clientY-p.y;p.x=e.clientX;p.y=e.clientY;gest.moved+=Math.abs(dx)+Math.abs(dy);
 if(ptrs.size>=2){const n=two(),o=gest.two;cam.dist=Math.max(5,Math.min(maxDist(),cam.dist*o.d/Math.max(1,n.d)));panBy(n.mx-o.mx,n.my-o.my);gest.two=n;
  const a=twoAng();let da=a-gest.ang;if(da>Math.PI)da-=2*Math.PI;if(da<-Math.PI)da+=2*Math.PI;cam.yaw+=da;gest.ang=a;return}
 if(gest.multi)return;
 if(gest.pan)panBy(dx,dy);else{TCAM=null;cam.yaw-=dx*0.006;cam.pitch=Math.max(0.2,Math.min(1.45,cam.pitch+dy*0.005))}});
function endPtr(e){if(!ptrs.has(e.pointerId))return;ptrs.delete(e.pointerId);
 clearTimeout(pressT);if(ptrs.size==0){if(gest&&!gest.multi&&!gest.held&&gest.moved<9&&performance.now()-gest.t<600&&e.button!==2)onTap(e.clientX,e.clientY);gest=null;drag=null}}
cv.addEventListener('pointerup',endPtr);cv.addEventListener('pointercancel',endPtr);
cv.addEventListener('pointerleave',e=>{if(e.pointerType=='mouse')mouse=null});
cv.addEventListener('wheel',e=>{e.preventDefault();cam.dist=Math.max(5,Math.min(maxDist(),cam.dist*Math.exp(e.deltaY*0.001)))},{passive:false});
cv.addEventListener('dblclick',resetCam);
let mouse=null;

// ---------------------------------------------------------------- dynamic world
const anim={}; // unit id -> {x,z}
const towerAnim={};
function onState(s){cbApply(s);s._rx=performance.now();const first=!S;const prev=S;S=s;const key=S.seed+':'+(S.map_type||'')+(S.winter?'W':'')+(S.season||'')+':'+S.terrain.join('');
 const gkey=S.seed+':'+(S.map_type||'')+':'+S.N;   // the same game: a season, a winter or a land bridge only repaints the land
 afterState();
 if(key!==mapKey){const same=mapKey!=null&&gkey===onState.g;mapKey=key;onState.g=gkey;buildTerrain();if(!same){for(const k in anim)delete anim[k];resetCam()}}
 for(const u of S.units){if(!anim[u.id]){const sh=CARGO_AT[u.id];anim[u.id]=sh?{x:sh[0],z:sh[1]}:{x:u.x+.5,z:u.y+.5}}}
 CARGO_AT={};for(const u of S.units)for(const c of u.cargo||[]){const a=anim[u.id];CARGO_AT[c.id]=a?[a.x,a.z]:[u.x+.5,u.y+.5]}
 if(prev&&prev.seed===S.seed)fxDiff(prev,S);
 side()}
const kcol=i=>i==null?hex('#a7a7a7'):hex(S.kingdoms[i].color);
let areaOf={};

function makeBaked(items){const v=bake(items);const b=gl.createBuffer();gl.bindBuffer(gl.ARRAY_BUFFER,b);gl.bufferData(gl.ARRAY_BUFFER,new Float32Array(v),gl.STATIC_DRAW);return{b,n:v.length/9}}
function freeBaked(o){if(o&&o.b)gl.deleteBuffer(o.b)}
function drawBaked(o,em){if(!o||!o.n)return;gl.bindBuffer(gl.ARRAY_BUFFER,o.b);
 gl.vertexAttribPointer(A.P,3,gl.FLOAT,false,36,0);gl.enableVertexAttribArray(A.P);
 gl.vertexAttribPointer(A.N,3,gl.FLOAT,false,36,12);gl.enableVertexAttribArray(A.N);
 gl.vertexAttribPointer(A.C,3,gl.FLOAT,false,36,24);gl.enableVertexAttribArray(A.C);
 gl.uniformMatrix4fv(U.uM,false,ID);gl.uniform1f(U.uEm,em||0);gl.uniform1f(U.uWave,0);gl.drawArrays(gl.TRIANGLES,0,o.n)}
// City areas and fog only change when the board changes, so they are built once into big batches
// ================================================================ 2.3: the world rebuilt - smooth island, coasts, swaying trees, towns
function gableGeo(){const v=[];const c0=[0,.3,0];
 const tri=(a,b,c)=>{const u=[b[0]-a[0],b[1]-a[1],b[2]-a[2]],w=[c[0]-a[0],c[1]-a[1],c[2]-a[2]];let n=[u[1]*w[2]-u[2]*w[1],u[2]*w[0]-u[0]*w[2],u[0]*w[1]-u[1]*w[0]];
  const l=Math.hypot(...n)||1;n=n.map(q=>q/l);const m=[(a[0]+b[0]+c[0])/3-c0[0],(a[1]+b[1]+c[1])/3-c0[1],(a[2]+b[2]+c[2])/3-c0[2]];
  if(n[0]*m[0]+n[1]*m[1]+n[2]*m[2]<0){n=n.map(q=>-q);[b,c]=[c,b]}for(const p of[a,b,c])v.push(...p,...n)};
 const A=[-.5,0,-.5],B=[.5,0,-.5],C=[.5,0,.5],D=[-.5,0,.5],E=[-.5,1,0],F=[.5,1,0];
 tri(A,E,F);tri(A,F,B);tri(D,C,F);tri(D,F,E);tri(A,D,E);tri(B,F,C);tri(A,B,C);tri(A,C,D);return v}
M.gable=mkMesh(gableGeo());M.coneT=mkMesh(coneGeo(7));M.sphB=mkMesh(sphGeo(5,8));M.cyl8=mkMesh(cylGeo(8));
function vnoise(x,y){const xi=Math.floor(x),yi=Math.floor(y),xf=x-xi,yf=y-yi,u=xf*xf*(3-2*xf),v=yf*yf*(3-2*yf);
 const a=hash(xi,yi),b=hash(xi+1,yi),c=hash(xi,yi+1),d=hash(xi+1,yi+1);return a+(b-a)*u+(c-a)*v+(a-b-c+d)*u*v}
const sstep=(a,b,x)=>{const t=Math.min(1,Math.max(0,(x-a)/(b-a)));return t*t*(3-2*t)};
const mixc=(a,b,t)=>[a[0]+(b[0]-a[0])*t,a[1]+(b[1]-a[1])*t,a[2]+(b[2]-a[2])*t];
const PAL={grass:hex('#7cc25a'),grass2:hex('#63ad4b'),grass3:hex('#93cf63'),forest:hex('#4f9440'),sand:hex('#ead7a0'),wetsand:hex('#cdb987'),
 sea:hex('#1c5e95'),seaMid:hex('#2b88bb'),shallow:hex('#4cc3cf'),foam:hex('#e4f6f3'),river:hex('#3b9bd0'),rock:hex('#9a937f'),bed:hex('#2a7488')};
const PAL0=Object.assign({},PAL);
const SNOW={grass:hex('#e4ecef'),grass2:hex('#cfdde3'),grass3:hex('#f2f6f7'),forest:hex('#8fa79a'),sand:hex('#d8dcd6'),wetsand:hex('#b9c2c0'),
 sea:hex('#1d4f78'),seaMid:hex('#2f6f98'),shallow:hex('#7fb9cc'),foam:hex('#f4fbff'),river:hex('#8cc4dc'),rock:hex('#a7a9a6'),bed:hex('#3a6f86')};
const TUNDRA={grass:hex('#a9b98c'),grass2:hex('#93a679'),grass3:hex('#c3cfa4'),forest:hex('#5d7f5a'),sand:hex('#d9d2b0'),wetsand:hex('#bdb592'),
 sea:hex('#1b4f80'),seaMid:hex('#2a78a8'),shallow:hex('#5fb3c6'),foam:hex('#eef8fa'),river:hex('#5aa8cf'),rock:hex('#a29d8d'),bed:hex('#2c6a82')};
const SEASON_PAL={spring:{grass:hex('#7fca5c'),grass2:hex('#66b44c'),grass3:hex('#9ad86a')},
 summer:{grass:hex('#8cc256'),grass2:hex('#76ad45'),grass3:hex('#a8d066'),sand:hex('#efd99c')},
 autumn:{grass:hex('#bcae55'),grass2:hex('#a99a43'),grass3:hex('#d0bd66'),forest:hex('#8c7d36'),sand:hex('#e6cf96')},
 winter:{grass:hex('#dfe8eb'),grass2:hex('#c9d8de'),grass3:hex('#eef3f5'),forest:hex('#8ea596'),sand:hex('#d6dad4'),wetsand:hex('#b8c1bf'),
  sea:hex('#1d527c'),seaMid:hex('#2e709b'),shallow:hex('#6fb2c8'),river:hex('#7fbcd8'),rock:hex('#a5a7a4')}};
function setPalette(){Object.assign(PAL,PAL0,S&&S.map_type=='frozen'?(S.winter?SNOW:TUNDRA):(S&&SEASON_PAL[S.season])||{})}   // Frozen North: cold tundra, and snow in winter
let waterBuf=null,treeBuf=null,treeN=0;
function bakeRaw(arr){const b=gl.createBuffer();gl.bindBuffer(gl.ARRAY_BUFFER,b);gl.bufferData(gl.ARRAY_BUFFER,new Float32Array(arr),gl.STATIC_DRAW);return b}
function buildTerrain(){setPalette();const N=S.N,T=S.terrain,SUB=N<=24?4:N<=40?3:2,G=N*SUB+1,sg=.45,k2=2*sg*sg;
 const L=new Float32Array(G*G),R=new Float32Array(G*G),Mt=new Float32Array(G*G),F=new Float32Array(G*G),H=new Float32Array(G*G),Ic=new Float32Array(G*G);
 const at=(x,y)=>(x<0||y<0||x>=N||y>=N)?'~':T[y][x];
 for(let gy=0;gy<G;gy++)for(let gx=0;gx<G;gx++){const px=gx/SUB,pz=gy/SUB,cx=Math.floor(px-.5),cz=Math.floor(pz-.5);let ws=0,l=0,r=0,m=0,f=0,ic=0;
  for(let tz=cz-1;tz<=cz+2;tz++)for(let tx=cx-1;tx<=cx+2;tx++){const d2=(px-tx-.5)**2+(pz-tz-.5)**2,w=Math.exp(-d2/k2);const t=at(tx,tz);
   ws+=w;if(t!='~')l+=w;if(t=='r')r+=w;if(t=='^')m+=w;if(t=='f')f+=w;if(t=='i')ic+=w}
  const i=gy*G+gx;l/=ws;l+=(vnoise(px*1.6,pz*1.6)-.5)*.22*Math.min(l,1-l)*2.2;   // wobbly, natural coastline
  L[i]=l;R[i]=r/ws;Mt[i]=m/ws;F[i]=f/ws;Ic[i]=ic/ws;
  let h=l<.45?-.55+(HW-.06+.55)*sstep(.04,.45,l):HW-.06+(HL-HW+.06)*sstep(.45,.68,l);
  h-=.24*sstep(.3,.62,R[i])*sstep(.45,.7,l);h+=.32*sstep(.45,.95,Mt[i]);
  if(l>.7&&R[i]<.2&&Mt[i]<.2)h+=(vnoise(px*.9+7,pz*.9+3)-.5)*.02;   // a gentle roll in the meadows
  const iw=sstep(.28,.55,Ic[i]);if(iw>0)h=h+(HL-.08-h)*iw;   // frozen rivers and lakes: a flat sheet of ice a little below the banks
  H[i]=h}
 const col=i=>{const l=L[i],px=(i%G)/SUB,pz=Math.floor(i/G)/SUB,n1=vnoise(px*.7,pz*.7),n2=vnoise(px*2.3+11,pz*2.3+5);
  let c=mixc(mixc(PAL.grass2,PAL.grass3,n1),PAL.grass,n2*.5);c=mixc(c,PAL.forest,sstep(.3,.75,F[i]));
  c=mixc(c,PAL.rock,sstep(.35,.85,Mt[i]));c=mixc(c,PAL.wetsand,sstep(.3,.6,R[i])*.8);
  c=mixc(c,PAL.sand,1-sstep(.5,.64,l));if(l<.47)c=mixc(PAL.bed,PAL.wetsand,sstep(.2,.47,l));
  const iw=sstep(.25,.55,Ic[i]);if(iw>0){const n3=vnoise(px*3.1+2,pz*3.1+9),cr=Math.abs(vnoise(px*2.2+5,pz*2.2+1)-.5),cr2=Math.abs(vnoise(px*4.7+3,pz*4.7+7)-.5);
   let ice=mixc(hex('#8fc3e0'),hex('#c4e3f3'),n3);ice=mixc(ice,hex('#4f84a8'),Math.min(.85,(cr<.035?.8:0)+(cr2<.022?.5:0)));   // clear blue ice with dark cracks
   ice=mixc(ice,hex('#5d9cc4'),(1-sstep(.5,.85,Ic[i]))*.55);   // deeper blue round the edges
   ice=mixc(ice,hex('#f2f8fc'),sstep(.66,.82,vnoise(px*1.3+9,pz*1.3+4))*.5);c=mixc(c,ice,iw)}   // a few drifts of snow on top
  return c};
 const v=[];const put=(gx,gy)=>{const i=gy*G+gx,xm=Math.max(0,gx-1),xp=Math.min(G-1,gx+1),ym=Math.max(0,gy-1),yp=Math.min(G-1,gy+1);
  const dx=(H[gy*G+xp]-H[gy*G+xm])/((xp-xm)/SUB),dz=(H[yp*G+gx]-H[ym*G+gx])/((yp-ym)/SUB);const nl=Math.hypot(dx,1,dz);
  const c=col(i);v.push(gx/SUB,H[i],gy/SUB,-dx/nl,1/nl,-dz/nl,c[0],c[1],c[2])};
 for(let gy=0;gy<G-1;gy++)for(let gx=0;gx<G-1;gx++){put(gx,gy);put(gx,gy+1);put(gx+1,gy);put(gx+1,gy);put(gx,gy+1);put(gx+1,gy+1)}
 // mountains, decorations and coastal rocks (static)
 const it=[];const D=(m,c,mat)=>it.push([m,typeof c=='string'?hex(c):c,mat]);const big=N>32;
 const busy=new Set();for(const c of S.cities)busy.add(c.x+','+c.y);for(const r of S.resources||[])busy.add(r.x+','+r.y);for(const s of S.sites||[])busy.add(s.x+','+s.y);if(S.altar)busy.add(S.altar.x+','+S.altar.y);for(const c of S.camps||[])if(c.grave)busy.add(c.x+','+c.y);
 for(let y=0;y<N;y++)for(let x=0;x<N;x++){const t=T[y][x],r=hash(x,y);
  if(t=='^'){const H0=1.0+r*.45,rot=r*3,rock=mixc(hex('#857f72'),hex('#97907f'),r),b=HL+.12;
   D(M.rock,mixc(rock,[0,0,0],.12),TRS(x+.5,b-.1,y+.5,1.15,H0*.42,1.15,rot+.5));D(M.rock,rock,TRS(x+.5,b-.05,y+.5,.95,H0,.95,rot));
   D(M.rock,mixc(rock,[0,0,0],.08),TRS(x+.22,b-.08,y+.76,.42,.5,.42,r));D(M.rock,mixc(rock,[1,1,1],.06),TRS(x+.8,b-.08,y+.28,.34,.4,.34,r*2));
   D(M.rock,hex('#f4f7fb'),TRS(x+.5,b-.05+H0*.6,y+.5,.385,H0*.405,.385,rot));continue}
  if(t=='~'||busy.has(x+','+y))continue;
  if(t=='i'){if(r<.3)D(M.rock,hex('#d8eef8'),TRS(x+.25+r,HL-.08,y+.3+r*.8,.12,.07,.1,r*9));if(r>.75)D(M.sph,hex('#f4f9fc'),TRS(x+.7,HL-.09,y+.6,.22,.06,.16,r*4));continue}
  const coast=[[1,0],[-1,0],[0,1],[0,-1]].filter(([dx,dy])=>at(x+dx,y+dy)=='~');
  for(const[dx,dy]of coast)if(hash(x*3+dx,y*5+dy)<.35){const rx=x+.5+dx*.47,rz=y+.5+dy*.47,s=.12+hash(x+dx,y-dy)*.12;D(M.rock,hex('#8d877a'),TRS(rx,HW-.04,rz,s*1.4,s,s*1.2,r*5))}
  if(t=='.'&&!big){const n=Math.floor(r*4);for(let k=0;k<n;k++){const a=hash(x+k*7,y-k*3)*6.28,d=.25+hash(k,x*y)*.18,gx=x+.5+Math.cos(a)*d,gz=y+.5+Math.sin(a)*d;
    for(const o of[-.03,0,.03])D(M.pyr,'#5fa543',TRS(gx+o,HL,gz+o*.5,.025,.07+Math.abs(o)*.5,.025,a))}
   if(r>.9)D(M.sph,['#ffffff','#ffd84d','#ff8fb1'][Math.floor(r*30)%3],TRS(x+.2,HL+.02,y+.8,.05,.05,.05));
   if(r<.07)D(M.rock,'#8f8a80',TRS(x+.78,HL-.02,y+.24,.18,.12,.15,r*40))}}
 const extra=bake(it);
 if(!terrainBuf)terrainBuf=gl.createBuffer();gl.bindBuffer(gl.ARRAY_BUFFER,terrainBuf);gl.bufferData(gl.ARRAY_BUFFER,new Float32Array(v.concat(extra)),gl.STATIC_DRAW);terrainN=(v.length+extra.length)/9;
 // water: the sea with shallow turquoise water and foam along the shore, rivers, and the open ocean round the map
 const w=[];const wcol=i=>{const l=L[i];if(R[i]>.3&&l>.5)return PAL.river;let c=mixc(PAL.sea,PAL.seaMid,sstep(.0,.22,l));c=mixc(c,PAL.shallow,sstep(.22,.42,l));return mixc(c,PAL.foam,sstep(.41,.47,l)*.85)};
 const wy=i=>(R[i]>.3&&L[i]>.5)?HL-.13:HW;
 const wp=(gx,gy)=>{const i=gy*G+gx,c=wcol(i);w.push(gx/SUB,wy(i),gy/SUB,0,1,0,c[0],c[1],c[2])};
 for(let gy=0;gy<G-1;gy++)for(let gx=0;gx<G-1;gx++){const q=[gy*G+gx,(gy+1)*G+gx,gy*G+gx+1,(gy+1)*G+gx+1];
  const river=q.some(i=>R[i]>.33&&L[i]>.5),sea=q.some(i=>L[i]<.56);if(!river&&!sea)continue;
  wp(gx,gy);wp(gx,gy+1);wp(gx+1,gy);wp(gx+1,gy);wp(gx,gy+1);wp(gx+1,gy+1)}
 for(const[a,b]of[[-90,-90],[-90,N+90],[N+90,-90],[N+90,-90],[-90,N+90],[N+90,N+90]])w.push(a,HW-.09,b,0,1,0,PAL.sea[0]*.9,PAL.sea[1]*.9,PAL.sea[2]*.9);   // a deep layer below, so wave gaps never show
 // the open ocean round the map: a real grid (fine next to the map, coarser far away) so it rolls with the same swell
 // as the playable sea and meets it without a seam; it deepens a little in colour as it goes out
 const O=60,sc=PAL.sea,steps=n=>{const o=[];let v=0;while(v<O){o.push(v);v+=v<2?.25:v<12?1:v<24?3:9}o.push(O);return o};
 const st=steps(),xs=[...st.slice(1).reverse().map(v=>-v),...Array.from({length:N*SUB+1},(_,i)=>i/SUB),...st.slice(1).map(v=>N+v)];
 const ocol=(x,z)=>{const d=Math.max(0,-x,x-N,-z,z-N),k=Math.min(1,d/40);return[sc[0]*(1-.25*k),sc[1]*(1-.22*k),sc[2]*(1-.12*k)]};
 for(let j=0;j<xs.length-1;j++)for(let i=0;i<xs.length-1;i++){const x0=xs[i],x1=xs[i+1],z0=xs[j],z1=xs[j+1];
  if(x0>=0&&x1<=N&&z0>=0&&z1<=N)continue;
  for(const[a,b]of[[x0,z0],[x0,z1],[x1,z0],[x1,z0],[x0,z1],[x1,z1]]){const c=ocol(a,b);w.push(a,HW,b,0,1,0,c[0],c[1],c[2])}}
 if(waterBuf)gl.deleteBuffer(waterBuf.b);waterBuf={b:bakeRaw(w),n:w.length/9};
 // trees: little pine groves on forest tiles and the odd lone tree, each one bends on its own
 const tv=[];const TB=(m,c,mat,bx,bz)=>{const r=m.raw;for(let i=0;i<r.length;i+=6){const X=r[i],Y=r[i+1],Z=r[i+2];
   tv.push(mat[0]*X+mat[4]*Y+mat[8]*Z+mat[12],mat[1]*X+mat[5]*Y+mat[9]*Z+mat[13],mat[2]*X+mat[6]*Y+mat[10]*Z+mat[14]);
   const nx=r[i+3],ny=r[i+4],nz=r[i+5];let a=mat[0]*nx+mat[4]*ny+mat[8]*nz,b=mat[1]*nx+mat[5]*ny+mat[9]*nz,cc=mat[2]*nx+mat[6]*ny+mat[10]*nz;const l=Math.hypot(a,b,cc)||1;
   tv.push(a/l,b/l,cc/l,c[0],c[1],c[2],bx,bz)}};
 const tiers=big?2:3;
 const snowy=S.map_type=='frozen'||S.season=='winter',sn=S.season;
 const pine=(px,pz,s,seed)=>{const g0=mixc(hex('#2f7a35'),hex('#4c9a3f'),hash(seed,7)),bark=hex('#6b4a2b');
  TB(M.cylLo,bark,TRS(px,HL-.02,pz,.07*s,.16*s,.07*s),px,pz);
  for(let k=0;k<tiers;k++){const f=1-k/(tiers+.3),y=HL+(.1+k*(big?.24:.17))*s;TB(M.coneT,snowy?mixc(mixc(g0,hex('#6cbb50'),k*.18),hex('#f2f7fa'),(S.winter||sn=='winter')?.55:.22):sn=='autumn'?mixc(mixc(g0,hex('#6cbb50'),k*.18),hex(hash(seed,3)>.55?'#c0612a':'#9a7a2e'),hash(seed,3)>.55?.55:.3):mixc(g0,hex('#6cbb50'),k*.18),TRS(px,y,pz,.48*f*s,(big?.4:.32)*s,.48*f*s,seed+k),px,pz)}};
 const BC={spring:['#e9a3c4','#f4c6da'],autumn:['#d8722c','#e8a23a'],winter:['#b9c7c4','#e9f0f2']}[sn]||['#5aa848','#6dbb55'];const bush=(px,pz,s)=>{TB(M.sphB,hex(BC[0]),TRS(px,HL-.02,pz,.2*s,.15*s,.2*s),px,pz);TB(M.sphB,hex(BC[1]),TRS(px+.05*s,HL+.04*s,pz-.03*s,.13*s,.1*s,.13*s),px,pz)};
 for(let y=0;y<N;y++)for(let x=0;x<N;x++){const t=T[y][x],r=hash(x,y);if(busy.has(x+','+y))continue;
  if(t=='f'){const n=big?3:4+Math.floor(r*2);for(let k=0;k<n;k++){const a=k/n*6.283+r*2.7,d=.24+hash(x+k,y*3+k)*.16,s=.8+hash(k*5,x+y)*.4;pine(x+.5+Math.cos(a)*d,y+.5+Math.sin(a)*d,s,x*13+y+k)}
   if(!big&&r>.5)bush(x+.5+(r-.75)*.6,y+.5+.38,.8)}
  else if(t=='.'&&!big){if(r>.94)pine(x+.78,y+.25,.85,x+y);else if(r>.86)bush(x+.25,y+.74,.9)}}
 if(treeBuf)gl.deleteBuffer(treeBuf);treeBuf=bakeRaw(tv);treeN=tv.length/11;
 cityCache.forEach(e=>freeBaked(e.buf));cityCache.clear()}
// Ironlings push the trees aside as they pass; the trees spring back (a little wobble) once they've gone
const trail=[];const lastPos={};
function pushList(t){const out=[];const isF=(x,z)=>{const tx=Math.floor(x),tz=Math.floor(z);return S.terrain[tz]&&(S.terrain[tz][tx]=='f'||S.terrain[tz][tx]=='.')};
 for(const u of S.units){const a=anim[u.id];if(!a)continue;const lp=lastPos[u.id];const mv=lp?Math.hypot(a.x-lp.x,a.z-lp.z):0;
  if(!lp||Math.hypot(a.x-lp.x,a.z-lp.z)>.3){if(lp&&trail.length<48&&!trail.some(q=>t-q.t0<.6&&Math.hypot(q.x-a.x,q.z-a.z)<.35))trail.push({x:a.x,z:a.z,t0:t});lastPos[u.id]={x:a.x,z:a.z}}
  if(isF(a.x,a.z))out.push([a.x,a.z,.45,Math.hypot(a.x-cam.tx,a.z-cam.tz)])}
 for(let i=trail.length-1;i>=0;i--){const g=t-trail[i].t0;if(g>2.6){trail.splice(i,1);continue}
  const s=.55*Math.exp(-g*2.2)*Math.cos(g*9);out.push([trail[i].x,trail[i].z,s,Math.hypot(trail[i].x-cam.tx,trail[i].z-cam.tz)-1])}
 out.sort((a,b)=>a[3]-b[3]);const f=new Float32Array(48);for(let i=0;i<Math.min(16,out.length);i++){f[i*3]=out[i][0];f[i*3+1]=out[i][1];f[i*3+2]=out[i][2]}return f}
function drawTerrain(t){t=t||performance.now()/1000;
 const bind=(b,st)=>{gl.bindBuffer(gl.ARRAY_BUFFER,b);gl.vertexAttribPointer(A.P,3,gl.FLOAT,false,st,0);gl.enableVertexAttribArray(A.P);
  gl.vertexAttribPointer(A.N,3,gl.FLOAT,false,st,12);gl.enableVertexAttribArray(A.N);gl.vertexAttribPointer(A.C,3,gl.FLOAT,false,st,24);gl.enableVertexAttribArray(A.C)};
 bind(terrainBuf,36);gl.uniformMatrix4fv(U.uM,false,ID);gl.uniform1f(U.uEm,0);gl.uniform1f(U.uWave,0);gl.drawArrays(gl.TRIANGLES,0,terrainN);
 if(waterBuf){bind(waterBuf.b,36);gl.uniform1f(U.uWave,OPT.water?1:0);gl.uniform1f(U.uEm,.06);gl.drawArrays(gl.TRIANGLES,0,waterBuf.n);gl.uniform1f(U.uWave,0);gl.uniform1f(U.uEm,0)}
 if(treeBuf&&treeN){bind(treeBuf,44);gl.vertexAttribPointer(A.B,2,gl.FLOAT,false,44,36);gl.enableVertexAttribArray(A.B);
  gl.uniform3fv(U.uPush,pushList(t));gl.uniform1f(U.uTree,1);gl.drawArrays(gl.TRIANGLES,0,treeN);gl.uniform1f(U.uTree,0);gl.disableVertexAttribArray(A.B);gl.vertexAttrib2f(A.B,0,0)}}

// ---- towns: villages and capitals are baked once per look (owner, culture, walls) and drawn in one call each
const cityCache=new Map();
const CULT={romans:{wall:'#efe6d6',roof:'#c2553a',kind:'gable'},britons:{wall:'#c8b28a',roof:'#c9a24a',kind:'round'},mongols:{wall:'#f1ece0',roof:'#e6dfcf',kind:'yurt'},
 egyptians:{wall:'#dcc58c',roof:'#cdb57a',kind:'flat'},franks:{wall:'#efe9dc',roof:'#5d6470',kind:'timber'},norse:{wall:'#7a5434',roof:'#4c6b35',kind:'long'},
 japanese:{wall:'#f4efe4',roof:'#3d2b2b',kind:'hip'},persians:{wall:'#e9dbbb',roof:'#c9a66b',kind:'dome'}};
const NEUTRAL_ROOF='#4f7fc0';
function cityBake(c){const it=[],flags=[],smoke=[];const x0=c.x+.5,z0=c.y+.5;const ownC=c.owner!=null&&S.kingdoms[c.owner]?S.kingdoms[c.owner].color:NEUTRAL_ROOF;
 const B=(m,cc,mat)=>it.push([m,typeof cc=='string'?hex(cc):cc,mat]);const own=hex(ownC),ownD=mixc(own,[0,0,0],.3);
 const land=(dx,dy)=>{const t=(S.terrain[c.y+dy]||[])[c.x+dx];return t&&t!='~'&&t!='^'};
 // paths into the city area, and the little plaza in the middle
 const dirt=hex('#d9be8a'),stone=hex('#d7d0bf');
 for(const[dx,dy]of[[1,0],[-1,0],[0,1],[0,-1]]){const L2=land(dx,dy)?.92:.42;B(M.box,dirt,TRS(x0+dx*L2/2,HL-.005,z0+dy*L2/2,dx?L2:.15,.018,dy?L2:.15))}
 B(M.cyl,stone,TRS(x0,HL,z0,c.capital?.46:.36,.02,c.capital?.46:.36));B(M.cyl,hex('#bfb6a2'),TRS(x0,HL,z0,c.capital?.5:.4,.012,c.capital?.5:.4));
 const fl=(px,pz,h,colr)=>{B(M.cyl,hex('#5a4630'),TRS(px,HL,pz,.022,h,.022));B(M.sph,hex('#e8c547'),TRS(px,HL+h,pz,.03,.03,.03));flags.push([px,pz,h,colr])};
 const cult=CULT[c.capital?c.civ:c.ocv]||null;
 // one house; front faces the camera side (+z); returns nothing - chimneys add smoke
 const house=(hx,hz,w,d,h,ry,kind,wall,roof,main)=>{const s=Math.sin(ry),co=Math.cos(ry),P=(lx,lz)=>[hx+co*lx+s*lz,hz-s*lx+co*lz];
  const front=(lx,ly,sw,sh,cc,em)=>{const[px,pz]=P(lx,d/2+.004);it.push([M.box,hex(cc),TRS(px,HL+ly,pz,sw,sh,.01,ry)])};
  if(kind=='round'){B(M.cyl8,wall,TRS(hx,HL,hz,w,h,w));B(M.coneT,roof,TRS(hx,HL+h,hz,w*1.35,h*1.25,w*1.35,hz));if(main)B(M.cyl8,own,TRS(hx,HL+h+h*.95,hz,w*.3,h*.1,w*.3));front(0,0,w*.22,h*.6,'#4a3020');return}
  if(kind=='yurt'){B(M.cyl8,wall,TRS(hx,HL,hz,w,h*.7,w));B(M.coneT,main?own:roof,TRS(hx,HL+h*.7,hz,w*1.1,h*.55,w*1.1));B(M.cyl8,main?roof:own,TRS(hx,HL+h*.6,hz,w*1.02,h*.1,w*1.02));front(0,0,w*.22,h*.5,'#8a3a22');return}
  if(kind=='stilt'){for(const[a,b]of[[-.4,-.4],[.4,-.4],[-.4,.4],[.4,.4]]){const[px,pz]=P(a*w,b*d);B(M.cylLo,hex('#6b4423'),TRS(px,HL,pz,.025,.08,.025))}
   B(M.box,hex('#9a6a3a'),TRS(hx,HL+.07,hz,w*1.15,.02,d*1.15,ry));B(M.box,wall,TRS(hx,HL+.09,hz,w,h,d,ry));B(M.gable,roof,TRS(hx,HL+.09+h,hz,w*1.25,h*.85,d*1.3,ry));
   const[px,pz]=P(0,d/2+.004);B(M.box,hex('#4a3020'),TRS(px,HL+.09,pz,w*.25,h*.6,.01,ry));return}
  B(M.box,wall,TRS(hx,HL,hz,w,h,d,ry));
  if(kind=='timber'){for(const a of[-.38,0,.38]){const[px,pz]=P(a*w,d/2+.004);B(M.box,hex('#4a3020'),TRS(px,HL,pz,.018,h,.008,ry))}const[px,pz]=P(0,d/2+.004);B(M.box,hex('#4a3020'),TRS(px,HL+h*.55,pz,w,.018,.008,ry))}
  if(kind=='flat'){B(M.box,mixc(hex(wall),[0,0,0],.08),TRS(hx,HL+h,hz,w*1.04,.03,d*1.04,ry));if(main){const[px,pz]=P(0,d/2+.05);B(M.box,own,TRS(px,HL+h*.7,pz,w*.8,.015,.1,ry));for(const a of[-.35,.35]){const[qx,qz]=P(a*w,d/2+.09);B(M.cylLo,hex('#6b4423'),TRS(qx,HL,qz,.015,h*.7,.015))}}}
  else if(kind=='dome'){B(M.sph,main?own:roof,TRS(hx,HL+h,hz,w*.85,w*.75,w*.85));B(M.cone,hex('#e8c547'),TRS(hx,HL+h+w*.35,hz,.025,.07,.025))}
  else if(kind=='hip'){B(M.pyr,roof,TRS(hx,HL+h,hz,w*1.55,h*.55,d*1.55,ry+Math.PI/4));if(main)B(M.box,own,TRS(hx,HL+h-.004,hz,w*1.08,.025,d*1.08,ry))}
  else B(M.gable,roof,TRS(hx,HL+h,hz,w*1.2,h*(kind=='long'?.9:.8),d*1.28,ry));
  if(kind=='long'&&!main)for(const a of[-1,1]){const[px,pz]=P(a*w*.6,0);B(M.box,hex('#3d2616'),TRS(px,HL+h+h*.6,pz,.015,h*.4,.015,ry,a*.5))}
  front(0,0,w*.22,h*.62,'#4a3020');if(kind!='flat'&&kind!='dome')for(const a of[-.3,.3])front(a*w,h*.45,w*.14,h*.22,'#ffd77a');
  if(main&&(kind=='gable'||kind=='timber'||kind=='long')){const[px,pz]=P(w*.28,-d*.12);B(M.box,hex('#9a8f80'),TRS(px,HL+h,pz,.05,h*.9,.05,ry));smoke.push([px,HL+h*1.9,pz])}};
 const civ=c.capital?c.civ:c.ocv,K=cult?cult.kind:'gable',wall=cult?cult.wall:'#f2ede2',roof2=cult?cult.roof:'#d6b77a';
 if(c.holy){
  // the Holy City: a white temple on a stepped platform, a golden dome and four towers in the holder's colour
  const wh='#f3efe6',wh2='#ddd6c6',gold=hex('#ffcf3a');
  B(M.box,hex(wh2),TRS(x0,HL,z0,.78,.05,.78));B(M.box,hex(wh),TRS(x0,HL+.05,z0,.64,.05,.64));
  B(M.cyl8,hex(wh),TRS(x0,HL+.1,z0,.36,.3,.36));B(M.cyl8,gold,TRS(x0,HL+.4,z0,.38,.03,.38));
  B(M.sph,gold,TRS(x0,HL+.43,z0,.34,.34,.34));B(M.cone,gold,TRS(x0,HL+.58,z0,.04,.22,.04));B(M.sph,hex('#fff6c8'),TRS(x0,HL+.8,z0,.05,.05,.05));
  for(const[a2,b2]of[[-.27,-.27],[.27,-.27],[-.27,.27],[.27,.27]]){B(M.cyl8,hex(wh),TRS(x0+a2,HL+.1,z0+b2,.09,.42,.09));B(M.cone,own,TRS(x0+a2,HL+.52,z0+b2,.12,.18,.12));
   B(M.cyl8,gold,TRS(x0+a2,HL+.48,z0+b2,.1,.02,.1))}
  for(const a2 of[-.08,0,.08])B(M.box,hex(wh2),TRS(x0+a2,HL+.1,z0+.19,.035,.22,.035));B(M.box,hex('#3a2a1a'),TRS(x0,HL+.1,z0+.181,.08,.14,.01));
  fl(x0-.38,z0+.38,.75,own);fl(x0+.38,z0+.38,.75,own)}
 else if(!c.capital){
  // a village: the main house wears its owner's colour, with smaller houses and a flag round the plaza
  const mk=K=='gable'||K=='timber'?K:K;house(x0+.26,z0+.27,.3,.24,.2,0,mk,cult?wall:'#f2ede2',own,true);
  const sec=cult?K:'stilt';house(x0-.29,z0-.25,.22,.18,.15,.3,sec,cult?wall:'#c9925a',cult?roof2:'#d6b77a',false);
  house(x0+.29,z0-.29,.18,.16,.13,-.2,sec,cult?wall:'#c9925a',cult?roof2:'#d6b77a',false);
  if(!cult||K!='long')house(x0-.3,z0+.28,.2,.16,.14,.15,sec,cult?wall:'#c9925a',cult?roof2:'#d6b77a',false);
  else{B(M.box,hex('#6b4423'),TRS(x0-.3,HL,z0+.3,.12,.08,.08));B(M.cylLo,hex('#8a5a2b'),TRS(x0-.22,HL+.03,z0+.36,.05,.16,.05,0,Math.PI/2))}
  if(civ=='egyptians'){B(M.cylLo,hex('#8a5a2b'),TRS(x0-.4,HL,z0+.05,.03,.4,.03,0,.12));B(M.coneT,hex('#3f8f3a'),TRS(x0-.36,HL+.37,z0+.05,.3,.1,.3))}
  if(civ=='japanese'){for(const a of[-.07,.07])B(M.cylLo,hex('#c0392b'),TRS(x0+a,HL,z0+.44,.025,.24,.025));B(M.box,hex('#1a1414'),TRS(x0,HL+.24,z0+.44,.2,.025,.03))}
  B(M.box,hex('#8a5a2b'),TRS(x0+.42,HL,z0-.02,.07,.06,.07));B(M.cylLo,hex('#7a4a22'),TRS(x0-.44,HL+.02,z0-.02,.04,.12,.04,0,Math.PI/2));   // a crate and a log
  fl(x0-.14,z0+.12,.62,own)}
 else{
  // a capital: its civilization's great landmark with towers and banners in the owner's colour, and a ring of houses
  const lx=x0-.06,lz=z0-.12,n0=it.length;
  switch(civ){
  case'franks':{const st='#e9e6df',st2='#cfc9bd';B(M.box,hex(st2),TRS(lx,HL,lz,.6,.06,.5));B(M.box,hex(st),TRS(lx,HL+.06,lz,.34,.5,.3));
   for(let i=0;i<4;i++){const o=-.13+i*.087;B(M.box,hex(st),TRS(lx+o,HL+.56,lz+.15,.05,.06,.02));B(M.box,hex(st),TRS(lx+o,HL+.56,lz-.15,.05,.06,.02))}
   for(const[a,b]of[[-.21,-.17],[.21,-.17],[-.21,.17],[.21,.17]]){B(M.cyl8,hex(st),TRS(lx+a,HL,lz+b,.15,.62,.15));B(M.cone,own,TRS(lx+a,HL+.62,lz+b,.19,.26,.19));flags.push([lx+a,lz+b,.98,own]);B(M.cylLo,hex('#3a2a1a'),TRS(lx+a,HL+.85,lz+b,.012,.16,.012))}
   B(M.pyr,own,TRS(lx,HL+.62,lz,.32,.24,.3,Math.PI/4));B(M.box,own,TRS(lx,HL+.2,lz+.155,.08,.3,.01));B(M.box,hex('#3a2a1a'),TRS(lx,HL+.06,lz+.152,.09,.12,.01));
   for(const a of[-.07,.07])B(M.box,hex('#ffd77a'),TRS(lx+a,HL+.38,lz+.152,.035,.05,.01));break}
  case'romans':{B(M.box,hex('#d8d0c0'),TRS(lx,HL,lz,.56,.08,.44));for(const a of[-.22,-.11,0,.11,.22])B(M.cyl8,hex('#f4efe4'),TRS(lx+a,HL+.08,lz+.17,.05,.32,.05));
   for(const b of[-.1,.04])for(const a of[-.22,.22])B(M.cyl8,hex('#f4efe4'),TRS(lx+a,HL+.08,lz+b,.05,.32,.05));B(M.box,hex('#efe6d6'),TRS(lx,HL+.08,lz-.04,.36,.3,.22));
   B(M.box,hex('#e5dccb'),TRS(lx,HL+.4,lz,.54,.05,.42));B(M.gable,own,TRS(lx,HL+.45,lz,.58,.16,.46,Math.PI/2));
   B(M.cyl8,hex('#efe6d6'),TRS(x0+.3,HL,z0-.3,.2,.16,.2));B(M.sph,own,TRS(x0+.3,HL+.16,z0-.3,.21,.17,.21));fl(x0-.36,z0-.34,.85,own);fl(x0+.22,z0-.42,.8,own);break}
  case'britons':{B(M.cyl8,hex('#c8b28a'),TRS(lx,HL,lz,.5,.22,.5));B(M.coneT,hex('#c9a24a'),TRS(lx,HL+.22,lz,.66,.42,.66));B(M.cyl8,own,TRS(lx,HL+.5,lz,.22,.06,.22));
   for(let i=0;i<9;i++){const a=2.7+i/9*3.6;B(M.cylLo,hex('#7a5532'),TRS(lx+Math.cos(a)*.42,HL,lz+Math.sin(a)*.42,.045,.22+(i%2)*.04,.045))}
   B(M.box,hex('#8d897f'),TRS(x0+.38,HL,z0+.05,.07,.26,.05));fl(lx+.3,lz-.2,.9,own);fl(lx-.3,lz-.15,.8,own);break}
  case'mongols':{B(M.cyl8,hex('#f1ece0'),TRS(lx,HL,lz,.55,.2,.55));B(M.coneT,hex('#e6dfcf'),TRS(lx,HL+.2,lz,.6,.22,.6));B(M.cyl8,own,TRS(lx,HL+.17,lz,.56,.04,.56));B(M.coneT,own,TRS(lx,HL+.33,lz,.2,.12,.2));
   for(const[a,b]of[[-.32,.18],[.3,-.25]]){B(M.cyl8,hex('#f1ece0'),TRS(x0+a,HL,z0+b,.24,.1,.24));B(M.coneT,hex('#e6dfcf'),TRS(x0+a,HL+.1,z0+b,.27,.1,.27));B(M.cyl8,own,TRS(x0+a,HL+.085,z0+b,.25,.025,.25))}
   for(const a of[-.38,.36]){B(M.cylLo,hex('#5a3c22'),TRS(x0+a,HL,z0-.38,.02,.9,.02));B(M.sph,hex('#2d1f14'),TRS(x0+a,HL+.82,z0-.38,.07,.16,.07));flags.push([x0+a,z0-.38,.7,own])}break}
  case'egyptians':{B(M.pyr,hex('#dcc58c'),TRS(lx-.05,HL,lz-.05,.62,.5,.62,Math.PI/4));B(M.pyr,hex('#ffcf3a'),TRS(lx-.05,HL+.37,lz-.05,.17,.13,.17,Math.PI/4));
   for(const a of[-.17,.17])B(M.box,hex('#d5bd84'),TRS(lx+a+.05,HL,lz+.3,.13,.36,.08));B(M.box,hex('#3a2a1a'),TRS(lx+.05,HL,lz+.3,.08,.16,.07));
   for(const a of[-.17,.17]){B(M.box,own,TRS(lx+a+.05,HL+.12,lz+.345,.06,.2,.008));flags.push([lx+a+.05,lz+.3,.52,own])}
   B(M.box,hex('#cdb57a'),TRS(x0+.36,HL,z0-.32,.06,.5,.06));B(M.pyr,hex('#ffcf3a'),TRS(x0+.36,HL+.5,z0-.32,.06,.06,.06,Math.PI/4));break}
  case'norse':{B(M.box,hex('#6b4a2e'),TRS(lx,HL,lz,.32,.24,.62));B(M.gable,own,TRS(lx,HL+.24,lz,.62*1.08,.3,.42,Math.PI/2));
   for(const a of[-1,1]){B(M.box,hex('#3d2616'),TRS(lx,HL+.48,lz+a*.33,.02,.18,.02,0,a*.6));for(const b of[-.18,0,.18])B(M.cyl8,own,TRS(lx+a*.165,HL+.12,lz+b,.1,.012,.1,Math.PI/2,Math.PI/2))}
   fl(x0+.36,z0-.34,.9,own);break}
  case'japanese':{B(M.box,hex('#8d8a80'),TRS(lx,HL,lz,.52,.14,.48));
   for(const[y0,w2,h2]of[[.14,.38,.15],[.36,.29,.12],[.55,.2,.1]]){B(M.box,hex('#f4efe4'),TRS(lx,HL+y0,lz,w2,h2,w2));B(M.pyr,hex('#3d2b2b'),TRS(lx,HL+y0+h2,lz,w2*1.8,.08,w2*1.8,Math.PI/4));B(M.box,own,TRS(lx,HL+y0+h2-.01,lz,w2*1.04,.02,w2*1.04))}
   B(M.cone,hex('#e8c547'),TRS(lx,HL+.73,lz,.06,.14,.06));fl(x0+.36,z0-.32,.85,own);break}
  case'persians':{B(M.box,hex('#d8c8a8'),TRS(lx,HL,lz,.6,.07,.5));for(const a of[-.22,-.07,.07,.22])B(M.cyl8,hex('#efe3c8'),TRS(lx+a,HL+.07,lz+.18,.05,.3,.05));
   B(M.box,hex('#e9dbbb'),TRS(lx,HL+.07,lz-.06,.48,.3,.28));B(M.box,hex('#e5d6b6'),TRS(lx,HL+.37,lz,.58,.04,.46));B(M.sph,own,TRS(lx,HL+.4,lz-.04,.3,.3,.3));
   for(const a of[-.22,.22])B(M.sph,own,TRS(lx+a,HL+.41,lz-.1,.13,.12,.13));B(M.cone,hex('#ffcf3a'),TRS(lx,HL+.52,lz-.04,.04,.14,.04));fl(x0+.36,z0-.34,.88,own);break}
  default:{B(M.box,hex('#e8e0cc'),TRS(lx,HL,lz,.4,.36,.36));B(M.pyr,own,TRS(lx,HL+.36,lz,.6,.28,.6,Math.PI/4))}}
  const k=1.28;for(let i=n0;i<it.length;i++){const m=new Float32Array(it[i][2]);for(let j=0;j<12;j++)if(j%4!=3)m[j]*=k;m[12]=k*(m[12]-x0)+x0;m[13]=k*(m[13]-HL)+HL;m[14]=k*(m[14]-z0)+z0;it[i][2]=m}
  for(const f of flags){f[0]=k*(f[0]-x0)+x0;f[1]=k*(f[1]-z0)+z0;f[2]*=k}
  const k2=cult?K:'gable';house(x0+.3,z0+.28,.22,.18,.15,-.15,k2,cult?wall:'#f2ede2',own,true);house(x0-.33,z0+.3,.2,.16,.14,.2,k2,cult?wall:'#f2ede2',cult&&K!='gable'?roof2:own,false);
  B(M.cyl8,hex('#a8a296'),TRS(x0+.06,HL,z0+.36,.11,.07,.11));B(M.cyl8,hex('#2f6f9a'),TRS(x0+.06,HL+.071,z0+.36,.08,.002,.08));for(const a of[-.04,.04])B(M.cylLo,hex('#6b4423'),TRS(x0+.06+a,HL+.07,z0+.36,.012,.1,.012));B(M.gable,own,TRS(x0+.06,HL+.17,z0+.36,.12,.05,.1))}
 {const sz=c.size||1,want=(c.capital?4:2)+(sz-1)*2;let n=0;const spots=[];
  for(const[qx,qy]of c.area||[]){if(qx==c.x&&qy==c.y)continue;const t2=(S.terrain[qy]||[])[qx];if(t2!='.')continue;if(cityOcc.has(qx+','+qy)||staticOcc.has(qx+','+qy))continue;spots.push([qx,qy,hash(qx*7,qy*3)])}
  spots.sort((a,b)=>a[2]-b[2]);
  if(sz>=2&&spots.length){const[mx,my]=spots.shift(),cx=mx+.5,cz=my+.5;   // a market square: stalls with striped awnings round a well
   B(M.cyl,hex('#cfc6b0'),TRS(cx,HL,cz,.62,.012,.62));B(M.cyl8,hex('#a8a296'),TRS(cx,HL,cz,.1,.07,.1));B(M.cyl8,hex('#2f6f9a'),TRS(cx,HL+.071,cz,.075,.002,.075));
   const aw=['#c0392b','#2f7fbf','#e1a72b','#3f9a4a',ownC];
   for(let s2=0;s2<Math.min(4,1+sz);s2++){const an=s2/4*6.283+.6,sx=cx+Math.cos(an)*.28,sz2=cz+Math.sin(an)*.28,ac=hex(aw[(s2+mx)%aw.length]);
    for(const[a2,b2]of[[-.06,-.05],[.06,-.05],[-.06,.05],[.06,.05]])B(M.cylLo,hex('#6b4423'),TRS(sx+a2,HL,sz2+b2,.012,.13,.012));
    B(M.box,hex('#8a5a2b'),TRS(sx,HL,sz2,.13,.05,.09));B(M.box,ac,TRS(sx,HL+.13,sz2,.17,.015,.13,an));B(M.box,hex('#f4efe4'),TRS(sx,HL+.131,sz2,.17,.016,.03,an));
    B(M.sph,hex(['#e74c3c','#f1c40f','#7fb34a','#d68b3a'][s2%4]),TRS(sx,HL+.05,sz2,.05,.03,.04))}}
  for(const[qx,qy]of spots){if(n>=want)break;n++;const dx=c.x-qx,dy=c.y-qy,hx=qx+.5+dx*.3+(dy?(hash(qx,qy)-.5)*.3:0),hz=qy+.5+dy*.3+(dx?(hash(qy,qx)-.5)*.3:0);
   const kk=cult?(K=='flat'||K=='dome'||K=='hip'||K=='round'||K=='yurt'?K:K=='long'?'gable':K):'stilt';
   house(hx,hz,.2,.16,.14,hash(qx,qy)*.6-.3,kk,cult?wall:'#c9925a',n%2&&cult?roof2:(cult?own:'#d6b77a'),false);
   if(sz>=4&&n<want){n++;const ox=qx+.5-dx*.22,oz=qy+.5-dy*.22;house(ox+(dy?.2:0),oz+(dx?.2:0),.16,.14,.12,hash(qy,qx)*.6,kk,cult?wall:'#c9925a',cult?roof2:'#d6b77a',false)}}}
 // walls: a wooden palisade, or stone once Masonry is researched
 if(c.wall>0){const f=c.wall/c.wallmax,h=(c.stone?.1:.08)+.12*f,stc=c.stone?mixc(hex('#6f6a62'),hex('#b8b2a6'),f):mixc(hex('#5a3c22'),hex('#9a6b3c'),f);
  for(const[cx,cz,sx,sz]of[[x0,z0-.47,.94,.045],[x0,z0+.47,.94,.045],[x0-.47,z0,.045,.94],[x0+.47,z0,.045,.94]]){
   if(cz==z0+.47){B(M.box,stc,TRS(cx-.3,HL,cz,.34,h,sz));B(M.box,stc,TRS(cx+.3,HL,cz,.34,h,sz))}else B(M.box,stc,TRS(cx,HL,cz,sx,h,sz));
   for(let i=0;i<6;i++){const o=-.4+i*.16;if(sx>sz){if(!(cz==z0+.47&&Math.abs(o)<.15))B(c.stone?M.box:M.coneT,stc,c.stone?TRS(cx+o,HL+h,cz,.06,.035,sz):TRS(cx+o,HL+h,cz,.06,.05,.06))}else B(c.stone?M.box:M.coneT,stc,c.stone?TRS(cx,HL+h,cz+o,sx,.035,.06):TRS(cx,HL+h,cz+o,.06,.05,.06))}}
  for(const[dx,dz]of[[-.47,-.47],[.47,-.47],[-.47,.47],[.47,.47]]){B(M.cyl8,stc,TRS(x0+dx,HL,z0+dz,.1,h+.08,.1));B(M.cone,c.stone?mixc(own,[0,0,0],.1):stc,TRS(x0+dx,HL+h+.08,z0+dz,.13,.1,.13))}}
 return{items:it,flags,smoke}}
let cityOcc=new Set(),staticOcc=new Set();
function cityOccUpdate(){cityOcc=new Set([...(S.towers||[]).map(t=>t.x+','+t.y),...(S.farms||[]).map(f=>f[0]+','+f[1])]);for(const c of S.cities)if(c.project)cityOcc.add(c.project.at[0]+','+c.project.at[1]);
 staticOcc=new Set([...(S.huts||[]).map(r=>r.x+','+r.y),...(S.resources||[]).map(r=>r.x+','+r.y),...(S.sites||[]).map(r=>r.x+','+r.y),...(S.ruins||[]).map(r=>r[0]+','+r[1]),...(S.relics||[]).filter(r=>r.home&&r.x!=null).map(r=>r.x+','+r.y)])}
// ---- a living world: fish that swim and leap, birds, butterflies, fireflies and animals out walking
function lifeSeen(x,y,vis){if(!S.fog)return true;const g=(vis&&S.visible)||S.explored;return!g||(g[y]&&g[y][x]=='1')}
function splash(x,z,t,k,s){gl.enable(gl.BLEND);gl.depthMask(false);const y=HW+waveH(x,z,t);
 for(let i=0;i<7;i++){const a=i/7*6.283+s,r=.04+k*.16,h=Math.sin(k*Math.PI)*(.06+.05*hash1(i+s));gl.uniform1f(U.uA,.75*(1-k));
  draw(M.sph,[.95,.98,1],TRS(x+Math.cos(a)*r,y+h,z+Math.sin(a)*r,.035,.035,.035),.5)}
 gl.uniform1f(U.uA,.5*(1-k));draw(M.cyl,[.92,.96,1],TRS(x,y+.006,z,.1+k*.3,.006,.1+k*.3),.4);
 gl.uniform1f(U.uA,1);gl.depthMask(true);gl.disable(gl.BLEND)}
function drawFish(t){if(!S||!S.resources)return;const body=hex('#f08a24'),tailc=hex('#e0701a'),belly=hex('#ffd08a');
 for(const r of S.resources){if(r.kind!='fish'||!lifeSeen(r.x,r.y)||!onScr(r.x+.5,HW,r.y+.5,.9))continue;const cx=r.x+.5,cz=r.y+.5,nf=r.done?1:2;
  for(let i=0;i<nf;i++){const ph=hash(r.x*7+i,r.y*3)*6.283,dir=i%2?-1:1,w=(.55+.25*hash(i,r.x+r.y))*dir,rad=.17+.07*i;
   const an=t*w+ph,px=cx+Math.cos(an)*rad,pz=cz+Math.sin(an)*rad*.8;
   // heading = direction of travel round the little loop
   const vx=-Math.sin(an)*rad*w,vz=Math.cos(an)*rad*.8*w,hd=Math.atan2(vx,vz),ry=hd-Math.PI/2;
   // every few seconds this fish leaps clear of the water
   const per=3.5+hash(r.x+i,r.y*5)*3.5,lt=(t+ph*3)%per,LJ=.95,leap=lt<LJ?lt/LJ:-1;
   const wy=Math.max(HW+.012,HW+waveH(px,pz,t));let y=wy+.004+Math.sin(t*2+ph)*.006,rz=0;
   if(leap>=0){y=wy+Math.sin(leap*Math.PI)*.32;rz=Math.cos(leap*Math.PI)*1.1}
   const wig=Math.sin(t*(leap>=0?22:11)+ph)*.45,fx=Math.sin(hd),fz=Math.cos(hd);
   if(leap<0){gl.enable(gl.BLEND);gl.depthMask(false);gl.uniform1f(U.uA,.9)}
   draw(M.sph,body,TRS(px,y+.02,pz,.24,.085,.1,ry,rz));draw(M.sph,belly,TRS(px,y+.008,pz,.15,.04,.06,ry,rz));
   const tb=Math.cos(rz)*.11;draw(M.pyr,tailc,TRS(px-fx*tb,y+.01-Math.sin(rz)*.11,pz-fz*tb,.08,.09,.025,ry+wig,rz));
   draw(M.pyr,tailc,TRS(px,y+.05,pz,.06,.04,.015,ry,rz));
   if(leap<0){gl.uniform1f(U.uA,1);gl.depthMask(true);gl.disable(gl.BLEND)}
   if(leap>=0&&leap<.3)splash(px-fx*.1,pz-fz*.1,t,leap/.3,ph);
   if(leap>=.75)splash(px+fx*.1,pz+fz*.1,t,(leap-.75)/.25,ph+1);
   else if(leap<0&&lt>LJ&&lt<LJ+.6)splash(px,pz,t,.5+(lt-LJ)/1.2,ph+2)}}}
// animals: a slow wander inside one tile, with stops to graze
function wander(x,z,t,h,sp){const tau=t*sp+h*9,k=tau%1,mv=.62,p=Math.floor(tau)*mv+Math.min(k,mv),moving=k<mv;
 const f=(q)=>[x+.5+.26*Math.sin(q*1.3+h*6),z+.5+.26*Math.sin(q*.9+h*11)*Math.cos(q*.45+h)];
 const a=f(p),b=f(p+.02);return{px:a[0],pz:a[1],hd:Math.atan2(b[0]-a[0],b[1]-a[1]),moving}}
const BEAST={sheep:{b:'#f1eee6',h:'#2b2724',l:'#2b2724',bs:[.17,.12,.12],hs:.075,leg:.07,by:.11},
 cow:{b:'#f4efe6',h:'#3a2b22',l:'#3a2b22',bs:[.24,.13,.13],hs:.085,leg:.09,by:.13,spot:'#3a2b22'},
 deer:{b:'#9a6a3e',h:'#8a5c34',l:'#6b4423',bs:[.2,.1,.09],hs:.07,leg:.12,by:.15,ant:1},
 boar:{b:'#5a4636',h:'#4a382b',l:'#3a2b22',bs:[.19,.11,.1],hs:.08,leg:.06,by:.1},
 rabbit:{b:'#a08868',h:'#a08868',l:'#a08868',bs:[.08,.06,.06],hs:.045,leg:.02,by:.035,hop:1}};
function drawBeast(kind,x,z,t,h){if(!onScr(x+.5,HL,z+.5,.7))return;const B=BEAST[kind],w=wander(x,z,t,h,kind=='rabbit'?.32:.09),y0=HL;
 const{px,pz,hd,moving}=w,fx=Math.sin(hd),fz=Math.cos(hd),sx=Math.cos(hd),sz=-Math.sin(hd),ry=hd-Math.PI/2;
 const hop=B.hop&&moving?Math.abs(Math.sin(t*9+h*20))*.06:0,bob=moving&&!B.hop?Math.abs(Math.sin(t*7+h*9))*.008:0,y=y0+bob+hop;
 const bc=hex(B.b),[bl,bh,bw]=B.bs,graze=!moving&&!B.hop&&Math.sin(t*.7+h*30)>-.3;
 // legs swing while walking
 if(B.leg>.03)for(const[lf,ls]of[[1,1],[1,-1],[-1,1],[-1,-1]]){const sw=moving?Math.sin(t*8+h*5+(lf*ls>0?0:Math.PI))*.03:0;
  const lx=px+fx*(lf*bl*.3+sw)+sx*ls*bw*.25,lz=pz+fz*(lf*bl*.3+sw)+sz*ls*bw*.25;draw(M.box,hex(B.l),TRS(lx,y0,lz,.022,B.leg+.01,.022,hd))}
 draw(M.sph,bc,TRS(px,y+B.by,pz,bl,bh,bw,ry));
 if(B.spot)for(const s of[-1,1])draw(M.sph,hex(B.spot),TRS(px+fx*s*.04+sx*.035,y+B.by+.02,pz+fz*s*.04+sz*.035,.07,.06,.07));
 const hx=px+fx*bl*.55,hz=pz+fz*bl*.55,hy=y+B.by+(graze?-B.by*.55:bh*.35);
 if(kind=='deer'&&!graze)draw(M.box,bc,TRS(px+fx*bl*.38,y+B.by,pz+fz*bl*.38,.04,.1,.04,hd));
 draw(M.sph,hex(B.h),TRS(hx,hy+(kind=='deer'&&!graze?.08:0),hz,B.hs*1.2,B.hs,B.hs,ry));
 if(B.ant&&!graze)for(const s of[-1,1])draw(M.box,hex('#d8c8a8'),TRS(hx+sx*s*.025,hy+.11,hz+sz*s*.025,.012,.08,.012,hd,s*.4));
 if(kind=='rabbit')for(const s of[-1,1])draw(M.box,bc,TRS(hx+sx*s*.012-fx*.01,hy+.02,hz+sz*s*.012-fz*.01,.012,.06,.02,hd));
 if(kind=='boar')draw(M.box,hex('#efe6d2'),TRS(hx+fx*.05,hy-.02,hz+fz*.05,.05,.012,.012,hd))}
function bird(x,y,z,hd,t,ph,col,sc){const ry=hd-Math.PI/2,fx=Math.sin(hd),fz=Math.cos(hd),sx=Math.cos(hd),sz=-Math.sin(hd);
 const glide=Math.sin(t*.6+ph)>.4,fl=glide?.12:Math.sin(t*14+ph)*.75,span=.13*sc,c=Math.cos(fl)*span*.5,s=Math.sin(fl)*span*.5;
 draw(M.sph,col,TRS(x,y,z,.1*sc,.035*sc,.04*sc,ry));draw(M.pyr,col,TRS(x-fx*.05*sc,y-.01*sc,z-fz*.05*sc,.04*sc,.02*sc,.04*sc,hd));
 for(const d of[-1,1])draw(M.box,col,TRS(x+sx*d*c,y+s-.005,z+sz*d*c,span,.008,.045*sc,hd,d*fl))}
function drawWildlife(t){if(!S||!S.terrain||OPT.life===false||cam.dist>45)return;const H=S.terrain.length,W=S.terrain[0].length;
 const R=Math.min(15,cam.dist*.9+5),x0=Math.max(0,Math.floor(cam.tx-R)),x1=Math.min(W-1,Math.ceil(cam.tx+R)),z0=Math.max(0,Math.floor(cam.tz-R)),z1=Math.min(H-1,Math.ceil(cam.tz+R));
 const night=ENV.night||0,wet=Math.max(ENV.rain||0,ENV.snow||0),low=OPT.res=='low',sn=S.season;
 const occ=new Set(S.units.map(u=>u.x+','+u.y));for(const c of S.cities)occ.add(c.x+','+c.y);for(const k of staticOcc)occ.add(k);for(const k of cityOcc)occ.add(k);
 const flies=[];
 for(let z=z0;z<=z1;z++)for(let x=x0;x<=x1;x++){const dx=x+.5-cam.tx,dz=z+.5-cam.tz;if(dx*dx+dz*dz>R*R)continue;
  const tt=S.terrain[z][x];if(tt!='.'&&tt!='f')continue;const h=hash(x*31+7,z*17+3);if(h>.16||low&&h>.08)continue;
  if(occ.has(x+','+z)||!lifeSeen(x,z,true))continue;
  const h2=hash(z*13+1,x*29+5);
  if(tt=='.'){if(h<.05){if(night<.6&&!(sn=='winter'&&h2>.5))drawBeast(h2<.6?'sheep':'cow',x,z,t,h2);if(h2<.4&&night<.6)drawBeast('sheep',x,z,t+40,h2+.3)}
   else if(h<.08){drawBeast('rabbit',x,z,t,h2)}else if(h<.12)flies.push([x,z,h2])}
  else{if(h<.045){if(night<.7)drawBeast(h2<.7?'deer':'boar',x,z,t,h2)}else if(h<.1)flies.push([x,z,h2])}}
 // butterflies by day, fireflies by night
 if(wet<.4&&sn!='winter')for(const[x,z,h]of flies){if(sn=='autumn'&&S.terrain[z][x]=='f'&&night<.5){for(let i=0;i<3;i++){const ph=h*50+i*1.9,k=((t*.18+ph)%1),lx=x+.5+.3*Math.sin(ph*3)+.08*Math.sin(t*2+ph),lz=z+.5+.3*Math.cos(ph*5)+.08*Math.cos(t*1.7+ph);
    draw(M.box,hex(i%2?'#d8722c':'#e8b23a'),TRS(lx,HL+.75*(1-k),lz,.05,.006,.035,t*3+ph,Math.sin(t*4+ph)*.8))}continue}
   if(sn=='autumn'&&night<.5)continue;const n=1+(h>.5?1:0);
  for(let i=0;i<n;i++){const ph=h*40+i*2.1,bx=x+.5+.3*Math.sin(t*.5+ph)*Math.cos(t*.23+ph),bz=z+.5+.3*Math.sin(t*.37+ph*1.7),
   by=HL+.18+.07*Math.sin(t*2.3+ph)+(S.terrain[z][x]=='f'?.12:0);
   if(night>.55){gl.enable(gl.BLEND);gl.depthMask(false);gl.uniform1f(U.uA,(.5+.5*Math.sin(t*3+ph*5))*Math.min(1,(night-.55)*4));
    draw(M.sph,[1,.95,.45],TRS(bx,by,bz,.035,.035,.035),3);gl.uniform1f(U.uA,1);gl.depthMask(true);gl.disable(gl.BLEND);continue}
   if(night>.3)continue;
   const col=hex(['#f2c230','#ffffff','#e86aa8','#5fa9e8','#f08a24'][Math.floor(h*5+i)%5]),hd=t*.9+ph,fl=Math.abs(Math.sin(t*18+ph))*1.25;
   for(const d of[-1,1]){const c=Math.cos(fl)*.03,s=Math.sin(fl)*.03;draw(M.box,col,TRS(bx+Math.cos(hd)*d*c,by+s,bz-Math.sin(hd)*d*c,.06,.004,.05,hd,d*fl),.25)}
   draw(M.box,hex('#2b2724'),TRS(bx,by-.005,bz,.012,.012,.05,hd))}}
 // birds: a flock or two circling each 8x8 patch of the map, gulls over the sea
 if(night<.65){const nb=wet>.5?.4:1;
  for(let gz=Math.floor(z0/8);gz<=Math.floor(z1/8);gz++)for(let gx=Math.floor(x0/8);gx<=Math.floor(x1/8);gx++){const hb=hash(gx*91+3,gz*57+11);if(hb>.7*nb)continue;
   const cx=gx*8+2+hash(gx,gz*3)*4,cz=gz*8+2+hash(gz*5,gx)*4,tx=Math.min(W-1,Math.max(0,Math.floor(cx))),tz=Math.min(H-1,Math.max(0,Math.floor(cz)));
   if(!lifeSeen(tx,tz))continue;const sea=S.terrain[tz][tx]=='~',col=hex(sea?'#f4f4f0':'#3b3a3f'),n=sea?2+Math.floor(hb*4):3+Math.floor(hb*5);
   const rad=1.2+hb*2.2,w=(.22+hb*.2)*(hb>.35?1:-1),alt=(sea?1.1:1.5)+hb*.8;
   for(let i=0;i<n;i++){const an=t*w+i*(sea?2.2:.22)+hb*20,rr=rad*(sea?(.7+.3*hash1(i+gx)):1)+(i%2)*.12,
    bx=cx+Math.cos(an)*rr,bz=cz+Math.sin(an)*rr*.85,by=alt+.15*Math.sin(t*.8+i)+i*.03,hd=Math.atan2(-Math.sin(an)*w,Math.cos(an)*.85*w);
    bird(bx,by,bz,hd,t,i*1.7+hb*9,col,sea?1.2:.85)}}}}
// ---- city life: townsfolk going about their day, and the scars of war
const FOLK=['#b5523b','#3f6fa8','#5a8f3e','#c79a3a','#7a4f8f','#a86a3c','#e0d6c0'];
function cityLife(c,t){const x0=c.x+.5,z0=c.y+.5;if(S.fog&&S.explored&&S.explored[c.y]&&S.explored[c.y][c.x]=='0')return;
 if(cityLife.S!==S){cityLife.S=S;cityLife.occ=new Set(S.units.map(u=>u.x+','+u.y))}const occ=cityLife.occ;
 const land=(c.area||[]).filter(q=>{const tt=(S.terrain[q[1]]||[])[q[0]];return tt&&tt!='~'&&tt!='^'&&!occ.has(q[0]+','+q[1])});
 const n=Math.round(Math.min(6,1+(c.size||1))*(1-.75*ENV.night)),skin=hex('#e8c4a0');
 for(let i=0;i<n&&land.length;i++){const h0=hash(c.x*13+i,c.y*7-i),pts=[[x0+(h0-.5)*.5,z0+.3]];
  for(let j=0;j<3;j++){const q=land[Math.floor(hash(i*5+j,c.x+c.y*3)*land.length)];pts.push([q[0]+.3+hash(j,i)*.4,q[1]+.3+hash(i,j)*.4])}
  let L=0;const seg=[];for(let j=0;j<pts.length;j++){const a=pts[j],b=pts[(j+1)%pts.length],d=Math.hypot(b[0]-a[0],b[1]-a[1]);seg.push([a,b,d]);L+=d/.22+1.6}   // walk 0.22 tiles a second, stop to chat
  let tt=(t+h0*40)%L,px=pts[0][0],pz=pts[0][1],hd=0,walking=false;
  for(const[a,b,d]of seg){const w=d/.22;if(tt<w){const f=tt/w;px=a[0]+(b[0]-a[0])*f;pz=a[1]+(b[1]-a[1])*f;hd=Math.atan2(b[0]-a[0],b[1]-a[1]);walking=true;break}tt-=w;if(tt<1.6){px=b[0];pz=b[1];hd=Math.atan2(b[0]-a[0],b[1]-a[1]);break}tt-=1.6}
  const bob=walking?Math.abs(Math.sin(t*9+i))*.012:0,col=hex(FOLK[(i+c.x)%FOLK.length]),y=tileTop(Math.floor(px),Math.floor(pz));
  draw(M.cyl,col,TRS(px,y+bob,pz,.08,.13,.08,0,0,.05));draw(M.sph,skin,TRS(px,y+.16+bob,pz,.075,.075,.075));
  for(const s2 of[-1,1])draw(M.box,mixc(col,[0,0,0],.35),TRS(px+Math.cos(hd)*s2*.022,y+bob*.3,pz-Math.sin(hd)*s2*.022+Math.cos(hd)*Math.sin(t*9+i)*.012*s2*(walking?1:0),.025,.03,.025,hd));
  if(i%3==0)draw(M.cone,hex('#c9a45a'),TRS(px,y+.18+bob,pz,.12,.05,.12));
  if(i%3==1)draw(M.box,hex('#8a5a2b'),TRS(px+Math.sin(hd+1.57)*.06,y+.06+bob,pz+Math.cos(hd+1.57)*.06,.055,.055,.055,hd))}   // a basket or a bundle
 // war: rubble where the walls were battered, smoke and fire in a city just taken or under siege
 const dmg=c.wall>0&&c.wallmax?1-c.wall/c.wallmax:0,fresh=c.held!=null&&c.held<3&&c.owner!=null,siege=S.units.some(u=>u.owner!==c.owner&&u.owner!=null&&Math.max(Math.abs(u.x-c.x),Math.abs(u.y-c.y))<=1);
 const nr=Math.round(dmg*6)+(fresh?4:0);for(let i=0;i<nr;i++){const a=hash(i*3+c.x,c.y)*6.283,r=.3+hash(c.y,i)*.16;draw(M.rock,hex(i%2?'#7d776d':'#5e5953'),TRS(x0+Math.cos(a)*r,HL-.02,z0+Math.sin(a)*r,.12,.07,.1,a))}
 const cols=(fresh?2:0)+(siege?1:0)+(dmg>.5?1:0);if(!cols)return;gl.enable(gl.BLEND);gl.depthMask(false);
 for(let k=0;k<cols;k++){const sx=x0+(hash(k,c.x)-.5)*.6,sz=z0+(hash(c.y,k)-.5)*.6;
  for(let i=0;i<6;i++){const ph=(t*.3+i/6+k*.37)%1;gl.uniform1f(U.uA,.45*(1-ph));draw(M.sph,[.2,.19,.18],TRS(sx+ph*.3,HL+.15+ph*1.2,sz-ph*.1,.08+ph*.3,.08+ph*.3,.08+ph*.3),0)}
  if(fresh&&c.held<2){gl.uniform1f(U.uA,.85);const fl=.7+.3*Math.sin(t*12+k*3);draw(M.cone,[1,.55,.15],TRS(sx,HL,sz,.12,.22*fl,.12,t+k),2.2);draw(M.cone,[1,.9,.5],TRS(sx,HL,sz,.05,.15*fl,.05),2.5)}}
 gl.uniform1f(U.uA,1);gl.depthMask(true);gl.disable(gl.BLEND)}
function drawCity(c,t){const k=c.x+','+c.y,occ=(c.area||[]).map(q=>cityOcc.has(q[0]+','+q[1])||staticOcc.has(q[0]+','+q[1])?1:0).join(''),sg=[c.owner,c.ocv,c.civ,c.capital,c.wall,c.wallmax,c.stone,c.size,c.owner!=null?S.kingdoms[c.owner].color:'',occ,mapKey].join('|');let e=cityCache.get(k);
 if(!e||e.sig!==sg){if(e)freeBaked(e.buf);const r=cityBake(c);e={sig:sg,buf:makeBaked(r.items),flags:r.flags,smoke:r.smoke};cityCache.set(k,e)}
 drawBaked(e.buf,0);const near=cam.dist<34;
 for(const[px,pz,h,cl]of e.flags){const c3=typeof cl=='string'?hex(cl):cl;if(!near){draw(M.box,c3,TRS(px+.09,HL+h-.09,pz,.18,.1,.015),.15);continue}
  for(let i=0;i<3;i++){const ph=t*3+px*2-i*.6;draw(M.box,c3,TRS(px+.035+i*.06,HL+h-.09+Math.sin(ph)*.012,pz+Math.sin(ph)*.02*i,.062,.11-i*.012,.012,Math.sin(ph)*.25*i/2),.15)}}
 if(near)for(const[sx,sy,sz]of e.smoke)for(let i=0;i<3;i++){const ph=(t*.35+i/3+sx)%1;draw(M.sphLo,hex('#dcdcdc'),TRS(sx+ph*.08,sy+ph*.4,sz-ph*.04,.05+ph*.08,.05+ph*.08,.05+ph*.08),.25*(1-ph))}
 const x=c.x+.5,z=c.y+.5;
 if(near)cityLife(c,t);
 if(c.wonder){const g1=hex('#ffcf3a');draw(M.box,hex('#d9c27a'),TRS(x+.34,HL,z+.05,.2,.08,.2),.1);
  draw(M.cyl,g1,TRS(x+.34,HL+.08,z+.05,.13,.8,.13,0),.35+.15*Math.sin(t*3));draw(M.pyr,g1,TRS(x+.34,HL+.88,z+.05,.17,.22,.17,Math.PI/4),.5);
  draw(M.sph,hex('#fff2b0'),TRS(x+.34,HL+1.18+Math.sin(t*2)*.04,z+.05,.1,.1,.1),.8)}}

let areaSig='',areaPlates=null,areaBorders=null;
function drawCityAreas(){const sig=S.cities.map(c=>c.owner).join(',')+'|'+mapKey;
 if(sig!==areaSig){areaSig=sig;freeBaked(areaPlates);freeBaked(areaBorders);areaOf={};const P=[],B=[];
  for(const c of S.cities){for(const[x,y]of c.area)areaOf[x+','+y]=c}
  for(const c of S.cities){const col=kcol(c.owner);
   for(const[x,y]of c.area){const top=tileTop(x,y);const t=S.terrain[y][x];
    const wet=(dx,dy)=>{const t2=(S.terrain[y+dy]||[])[x+dx];return !t2||t2=='~'};const x0=wet(-1,0)?.3:0,x1=wet(1,0)?.3:0,z0=wet(0,-1)?.3:0,z1=wet(0,1)?.3:0;
    P.push([M.box,col,TRS(x+.5+(x0-x1)/2,top+.004,y+.5+(z0-z1)/2,1-x0-x1,.01,1-z0-z1)]);
    const sides=[[0,-1,x+.5,y+.04,1,.06],[0,1,x+.5,y+.96,1,.06],[-1,0,x+.04,y+.5,.06,1],[1,0,x+.96,y+.5,.06,1]];
    for(const[dx,dy,cx,cz,sx,sz]of sides){const nb=(S.terrain[y+dy]||[])[x+dx];if(areaOf[(x+dx)+','+(y+dy)]!==c&&nb&&nb!='~')
     for(const o of[-.375,-.125,.125,.375])B.push([M.box,col,sx>sz?TRS(cx+o,top,cz,.15,.03,sz*.6):TRS(cx,top,cz+o,sx*.6,.03,.15)])}}}
  areaPlates=makeBaked(P);areaBorders=makeBaked(B)}
 gl.enable(gl.BLEND);gl.depthMask(false);gl.uniform1f(U.uA,OPT.areas=='always'?.16:.08);drawBaked(areaPlates,.1);gl.uniform1f(U.uA,1);gl.depthMask(true);gl.disable(gl.BLEND);
 if(OPT.areas=='always'){drawBaked(areaBorders,.15);return}
 const pick=[];if(sel&&sel.kind=='city'){const c=S.cities.find(q=>q.x==sel.x&&q.y==sel.y);if(c)pick.push(c)}
 if(HOV){const a0=areaOf[HOV[0]+','+HOV[1]],c=a0&&S.cities.find(q=>q.x==a0.x&&q.y==a0.y);if(c&&!pick.includes(c))pick.push(c)}
 for(const c of pick){const col=kcol(c.owner);for(const[x,y]of c.area){const top=tileTop(x,y);   // just this city's border
  for(const[dx,dy,cx,cz,sx,sz]of[[0,-1,x+.5,y+.04,1,.06],[0,1,x+.5,y+.96,1,.06],[-1,0,x+.04,y+.5,.06,1],[1,0,x+.96,y+.5,.06,1]]){const nb=(S.terrain[y+dy]||[])[x+dx];
   const on=areaOf[(x+dx)+','+(y+dy)];if(!(on&&on.x==c.x&&on.y==c.y)&&nb&&nb!='~')for(const o of[-.375,-.125,.125,.375])draw(M.box,col,sx>sz?TRS(cx+o,top,cz,.15,.03,sz*.6):TRS(cx,top,cz+o,sx*.6,.03,.15),.15)}}}}

function flag(x,z,h,col,t){draw(M.cyl,hex('#4a3a2a'),TRS(x,HL,z,.03,h,.03));draw(M.box,col,TRS(x+.1,HL+h-.13,z,.2,.12,.02,Math.sin(t*2.5)*.15),.2)}
// ---- 2.2: resource sites, relics and building projects
const RELIC_COL={excalibur:'#9ad7ff',aegis:'#ffd166',fleece:'#ffcf3a',sandals:'#f4f7ff',bow:'#d39a5a',horn:'#f3e6c8',crown:'#e3e7ec',kusanagi:'#ff6b6b',idol:'#7dffb0'};
function bakeHarbour(B,hb){const x=hb.x,z=hb.y,h=tileTop(x,z);let wx=0,wz=0;
 for(const[dx,dy]of[[1,0],[-1,0],[0,1],[0,-1],[1,1],[-1,1],[1,-1],[-1,-1]])if((S.terrain[z+dy]||[])[x+dx]=='~'){wx+=dx;wz+=dy}
 const l=Math.hypot(wx,wz)||1;wx/=l;wz/=l;const ry=Math.atan2(wx,wz),own=hb.owner!=null&&S.kingdoms[hb.owner]?S.kingdoms[hb.owner].color:'#8a8a8a';
 B(M.box,'#b9b2a4',TRS(x+.5,h-.02,z+.5,.6,.05,.6,ry));B(M.box,'#e9e2d0',TRS(x+.5-wx*.18,h+.03,z+.5-wz*.18,.26,.2,.22,ry));B(M.gable,own,TRS(x+.5-wx*.18,h+.23,z+.5-wz*.18,.3,.13,.28,ry));
 for(let i=0;i<5;i++)B(M.box,'#a47a48',TRS(x+.5+wx*(.2+i*.12),HW+.04,z+.5+wz*(.2+i*.12),.14,.03,.24,ry));   // the pier
 for(const s of[-1,1])B(M.cylLo,'#5a3a22',TRS(x+.5+wx*.62-wz*.12*s,HW-.1,z+.5+wz*.62+wx*.12*s,.03,.22,.03));
 B(M.cylLo,'#5a3a22',TRS(x+.5+wz*.25,h,z+.5-wx*.25,.03,.5,.03));B(M.box,'#5a3a22',TRS(x+.5+wz*.25+wx*.12,h+.48,z+.5-wx*.25+wz*.12,.03,.03,.28,ry));   // a crane
 B(M.box,'#8a5a2b',TRS(x+.5+wz*.18-wx*.05,h,z+.5-wx*.18-wz*.05,.08,.07,.08))}
function bakeHut(B,hu){const x=hu.x,z=hu.y,h=tileTop(x,z);let wx=0,wz=0;
 for(const[dx,dy]of[[1,0],[-1,0],[0,1],[0,-1],[1,1],[-1,1],[1,-1],[-1,-1]]){const t=(S.terrain[z+dy]||[])[x+dx];if(t=='~'||t=='r'){wx+=dx;wz+=dy}}
 const l=Math.hypot(wx,wz)||1;wx/=l;wz/=l;const hx=x+.5+wx*.12,hz=z+.5+wz*.12,ry=Math.atan2(wx,wz),wood='#9a6a3a';
 for(const[a,b]of[[-.1,-.1],[.1,-.1],[-.1,.1],[.1,.1]])B(M.cylLo,'#5a3a22',TRS(hx+a,h-.05,hz+b,.025,.12,.025));
 B(M.box,'#8a5a2b',TRS(hx,h+.06,hz,.3,.02,.3,ry));B(M.box,wood,TRS(hx,h+.08,hz,.22,.15,.2,ry));B(M.gable,'#c9a86a',TRS(hx,h+.23,hz,.28,.12,.27,ry));
 if(Math.hypot(wx,wz)>.1){for(let i=1;i<=3;i++)B(M.box,'#a47a48',TRS(hx+wx*(.12+i*.1),h+.02,hz+wz*(.12+i*.1),.09,.02,.09,ry));   // a jetty to the water
  B(M.box,'#7a4a22',TRS(x+.5+wx*.62+wz*.15,HW-.02,z+.5+wz*.62-wx*.15,.08,.05,.24,ry))}   // a little boat
 for(const s of[-1,1])B(M.cylLo,'#5a3a22',TRS(hx-wz*.2*s-wx*.15,h,hz+wx*.2*s-wz*.15,.015,.22,.015));B(M.box,'#d9cfb0',TRS(hx-wx*.15,h+.2,hz-wz*.15,.02,.02,.4,ry+Math.PI/2));
 if(hu.kind=='fish'||hu.lucky){B(M.cyl,'#8a5a2b',TRS(hx+wz*.18,h,hz-wx*.18,.1,.07,.1));for(const d of[-.02,.02])B(M.sph,'#e0802a',TRS(hx+wz*.18+d,h+.075,hz-wx*.18,.07,.03,.03))}}
function bakeSite(B,s){const x=s.x,z=s.y,h=tileTop(x,z),own=s.owner!=null&&S.kingdoms[s.owner]?S.kingdoms[s.owner].color:null;
 const pole=(px,pz,c)=>{B(M.cyl,'#4a3a2a',TRS(px,h,pz,.03,.62,.03));B(M.box,c,TRS(px+.09,h+.5,pz,.18,.11,.02))};
 if(s.kind=='lumber'){for(const[dx,dz,s2]of[[.22,.25,1],[.36,.12,.8]]){B(M.cyl,'#8a5a2b',TRS(x+dx,h,z+dz,.13*s2,.1,.13*s2));B(M.cyl,'#d9b98a',TRS(x+dx,h+.1,z+dz,.11*s2,.006,.11*s2))}
  for(const[dy,dz]of[[.05,0],[.05,.11],[.14,.055]])B(M.cyl,'#7a4a22',TRS(x+.78,h+dy,z+.74+dz,.1,.42,.1,0,Math.PI/2));
  if(s.camp){B(M.pyr,'#c8b48a',TRS(x+.3,h,z+.72,.34,.3,.3,Math.PI/4));B(M.box,'#3a2a1a',TRS(x+.3,h,z+.88,.07,.12,.02));
   B(M.box,'#6b4423',TRS(x+.22,h+.1,z+.25,.025,.2,.025,0,.4));B(M.box,'#9aa3ab',TRS(x+.19,h+.28,z+.25,.08,.05,.02,0,.4));if(own)pole(x+.62,z+.3,own)}}
 else if(s.kind=='quarry'){B(M.rock,'#8f8a80',TRS(x+.68,h,z+.3,.4,.42,.4,.5));B(M.rock,'#a19c92',TRS(x+.42,h,z+.2,.26,.26,.26,1.2));B(M.box,'#c9c3b5',TRS(x+.7,h+.2,z+.47,.18,.14,.03,.5));
  if(s.camp){for(const[dx,dy,dz]of[[.25,0,.7],[.43,0,.7],[.34,.13,.7],[.25,0,.52]])B(M.box,'#d5cfc0',TRS(x+dx,h+dy,z+dz,.16,.13,.16));
   for(const sg of[-1,1])B(M.box,'#6b4423',TRS(x+.72+sg*.12,h,z+.72,.03,.5,.03,0,sg*.22));B(M.box,'#6b4423',TRS(x+.72,h+.47,z+.72,.08,.03,.03));B(M.box,'#6b4423',TRS(x+.72,h+.45,z+.72,.03,.03,.3));
   B(M.box,'#d9cfb0',TRS(x+.72,h+.2,z+.72,.006,.27,.006));if(own)pole(x+.15,z+.3,own)}}
 else if(s.kind=='mine'){B(M.rock,'#4b4640',TRS(x+.6,h,z+.35,.46,.5,.46,.3));for(const[dx,dy,dz]of[[.06,.22,.12],[-.08,.12,.15],[.12,.1,-.1]])B(M.pyr,'#b5522a',TRS(x+.6+dx,h+dy,z+.35+dz,.08,.08,.08,dx*9));
  if(s.camp){B(M.box,'#1a1614',TRS(x+.6,h,z+.6,.24,.26,.04));for(const d of[-.14,.14])B(M.box,'#6b4423',TRS(x+.6+d,h,z+.62,.05,.3,.05));B(M.box,'#6b4423',TRS(x+.6,h+.28,z+.62,.36,.05,.06));
   B(M.box,'#5d5750',TRS(x+.28,h+.05,z+.75,.22,.12,.14));B(M.pyr,'#b5522a',TRS(x+.28,h+.17,z+.75,.16,.06,.1,Math.PI/4));for(const d of[-.07,.07])B(M.cyl,'#2a2420',TRS(x+.28+d,h+.05,z+.83,.06,.02,.06,Math.PI/2,Math.PI/2));
   B(M.box,'#6b6158',TRS(x+.28,h,z+.42,.04,.01,.5));if(own)pole(x+.15,z+.2,own)}}}
function relicItem(key,x,y,z,em,s){s=s||1;const D=(m,c,mat)=>draw(m,hex(c),mat,em);
 switch(key){
 case'excalibur':D(M.box,'#dfe8ef',TRS(x,y,z,.045*s,.42*s,.014*s));D(M.box,'#e8c547',TRS(x,y+.4*s,z,.17*s,.03*s,.03*s));D(M.cyl,'#5b3a1e',TRS(x,y+.43*s,z,.03*s,.1*s,.03*s));D(M.sph,'#e8c547',TRS(x,y+.54*s,z,.05*s,.05*s,.05*s));break;
 case'aegis':D(M.cyl,'#e8c547',TRS(x,y+.16*s,z,.34*s,.03*s,.34*s,Math.PI/2,Math.PI/2));D(M.sph,'#c0392b',TRS(x,y+.16*s,z+.02*s,.1*s,.1*s,.04*s));break;
 case'fleece':D(M.sph,'#ffcf3a',TRS(x,y+.1*s,z,.26*s,.16*s,.1*s));for(const d of[-.09,0,.09])D(M.sph,'#ffe08a',TRS(x+d*s,y+.03*s,z,.08*s,.08*s,.06*s));break;
 case'sandals':for(const d of[-.06,.06]){D(M.box,'#c9a66b',TRS(x+d*s,y,z,.06*s,.025*s,.16*s));for(const sg of[-1,1])D(M.box,'#ffffff',TRS(x+d*s+sg*.05*s,y+.05*s,z-.03*s,.12*s,.02*s,.06*s,0,sg*.6))}break;
 case'bow':for(let i=0;i<6;i++){const a0=-1+i/3,a1=-1+(i+1)/3;D(M.box,'#a0682f',TRS(x+Math.sin(a0)*.04*s,y+.25*s+Math.sin(a0)*.22*s,z,.025*s,.08*s,.02*s,0,a0*.4))}D(M.box,'#f0e8d0',TRS(x-.05*s,y+.03*s,z,.006,.44*s,.006));break;
 case'horn':D(M.cone,'#f3e6c8',TRS(x+.14*s,y+.06*s,z,.08*s,.3*s,.08*s,0,Math.PI/2));D(M.cyl,'#e8c547',TRS(x-.08*s,y+.06*s,z,.09*s,.03*s,.09*s,0,Math.PI/2));break;
 case'crown':D(M.cyl,'#d8dde3',TRS(x,y,z,.2*s,.06*s,.2*s));for(let i=0;i<5;i++){const a=i/5*6.283;D(M.pyr,'#d8dde3',TRS(x+Math.cos(a)*.085*s,y+.06*s,z+Math.sin(a)*.085*s,.05*s,.08*s,.05*s))}D(M.sph,'#c0392b',TRS(x,y+.03*s,z+.1*s,.04*s,.04*s,.02*s));break;
 case'idol':D(M.box,'#2f4a3a',TRS(x,y,z,.16*s,.04*s,.16*s));D(M.sph,'#3f6a4e',TRS(x,y+.04*s,z,.16*s,.2*s,.13*s));D(M.sph,'#4f7f5c',TRS(x,y+.22*s,z,.15*s,.15*s,.14*s));   // a squat green idol
  for(let i=0;i<5;i++)D(M.cone,'#3f6a4e',TRS(x+(i-2)*.025*s,y+.18*s,z+.06*s,.025*s,.09*s,.025*s,0,Math.PI));
  for(const sg of[-1,1]){D(M.box,'#2f4a3a',TRS(x+sg*.09*s,y+.18*s,z-.03*s,.1*s,.12*s,.01*s,0,sg*.5));D(M.sph,'#b6ff7a',TRS(x+sg*.03*s,y+.25*s,z+.065*s,.022*s,.022*s,.01*s))}break;
 case'kusanagi':D(M.box,'#f2f5f8',TRS(x-.16*s,y,z,.36*s,.02*s,.012*s,0,-.08));D(M.cyl,'#1a1414',TRS(x+.2*s,y-.005,z,.025*s,.1*s,.025*s,0,Math.PI/2));D(M.cyl,'#e8c547',TRS(x+.1*s,y,z,.05*s,.01*s,.05*s,0,Math.PI/2));break}}
function relicSite(key,x,z,h,em){const D=(m,c,mat)=>draw(m,hex(c),mat,em*.3);
 switch(key){
 case'excalibur':D(M.rock,'#8d897f',TRS(x,h,z,.42,.28,.42,.7));D(M.box,'#9d988c',TRS(x,h,z,.36,.22,.3));relicItem(key,x,h+.2,z,em);break;
 case'aegis':D(M.box,'#d9d1bd',TRS(x,h,z,.72,.06,.72));for(const[dx,dz,hh]of[[-.26,-.26,.55],[.26,-.26,.55],[-.26,.26,.22],[.26,.26,.4]])D(M.cyl,'#ece4d0',TRS(x+dx,h+.06,z+dz,.09,hh,.09));
  D(M.box,'#ece4d0',TRS(x,h+.61,z-.26,.66,.06,.12));D(M.box,'#d9d1bd',TRS(x+.1,h+.06,z+.18,.4,.08,.12,.6));relicItem(key,x,h+.06,z,em,.9);break;
 case'fleece':D(M.cyl,'#6b4423',TRS(x,h,z,.12,.55,.12));D(M.sph,'#3f8f3a',TRS(x,h+.62,z,.62,.42,.62));D(M.sph,'#4fa548',TRS(x+.1,h+.75,z-.08,.36,.28,.36));
  D(M.box,'#6b4423',TRS(x+.1,h+.42,z+.06,.2,.03,.03));relicItem(key,x+.18,h+.22,z+.08,em,.8);break;
 case'sandals':D(M.box,'#a8a294',TRS(x,h,z,.5,.1,.5));D(M.box,'#bdb7a8',TRS(x,h+.1,z,.32,.14,.32));relicItem(key,x,h+.25,z,em);break;
 case'bow':D(M.box,'#6b4423',TRS(x,h-.02,z,.72,.18,.3,.4,.25));D(M.box,'#5a3418',TRS(x+.02,h+.14,z,.66,.04,.26,.4,.25));D(M.cyl,'#5a3a22',TRS(x-.12,h+.1,z+.05,.04,.55,.04,0,.5));relicItem(key,x+.12,h+.14,z,em,.8);break;
 case'horn':for(const[dx,dz,a]of[[-.25,-.2,.4],[.22,-.25,-.5],[-.2,.24,-.3]]){D(M.cyl,'#6b4423',TRS(x+dx,h,z+dz,.025,.45,.025,0,a));}
  D(M.box,'#7a2a22',TRS(x+.28,h+.32,z+.2,.18,.14,.01,.3));D(M.cyl,'#4a3a2a',TRS(x+.2,h,z+.2,.02,.5,.02));D(M.rock,'#8d897f',TRS(x,h,z,.3,.12,.3));relicItem(key,x,h+.1,z,em,.9);break;
 case'crown':D(M.box,'#5d5850',TRS(x,h,z,.42,.2,.36));D(M.box,'#5d5850',TRS(x,h,z-.16,.42,.7,.08));for(const d of[-.19,.19])D(M.box,'#4d4840',TRS(x+d,h+.2,z,.05,.1,.34));
  D(M.box,'#7a2a22',TRS(x,h+.2,z+.02,.32,.02,.28));relicItem(key,x,h+.22,z+.02,em,.9);break;
 case'kusanagi':for(const d of[-.24,.24])D(M.cyl,'#c0392b',TRS(x+d,h,z-.1,.06,.7,.06));D(M.box,'#1a1414',TRS(x,h+.7,z-.1,.72,.06,.08));D(M.box,'#c0392b',TRS(x,h+.56,z-.1,.56,.05,.06));
  D(M.box,'#3a2a1a',TRS(x,h,z+.18,.3,.1,.1));relicItem(key,x,h+.13,z+.18,em,.9);break}}
function drawAltar(t){const a=S.altar;if(!a)return;const x=a.x+.5,z=a.y+.5,h=tileTop(a.x,a.y),st=hex('#3d4a44'),st2=hex('#56645c');
 draw(M.cyl8,st,TRS(x,h,z,.86,.05,.86));draw(M.cyl8,st2,TRS(x,h+.05,z,.64,.05,.64));
 for(let i=0;i<5;i++){const an=i/5*6.283+.3;draw(M.box,st,TRS(x+Math.cos(an)*.36,h,z+Math.sin(an)*.36,.08,.42+(i%2)*.12,.08,-an,(i%2?.18:-.12)))}   // leaning pillars
 const g=a.risen?.15:.5+.3*Math.sin(t*1.7);draw(M.cyl,hex('#0d1a14'),TRS(x,h+.1,z,.32,.02,.32));draw(M.cyl,hex('#5dffb0'),TRS(x,h+.11,z,.26,.008,.26),g);
 if(!a.risen)for(let k=0;k<3;k++){const an=k/3*6.283+t*.3,sw=Math.sin(t*1.5+k);for(let j=0;j<7;j++){const f=j/6;   // tentacles curling out of the pool
   draw(M.sph,hex('#4a6a5a'),TRS(x+Math.cos(an)*(.08+f*.12)+Math.sin(an)*sw*f*f*.12,h+.12+f*.42,z+Math.sin(an)*(.08+f*.12)-Math.cos(an)*sw*f*f*.12,.07*(1-f*.7),.07*(1-f*.7),.07*(1-f*.7)))}}
 else relicItem('idol',x,h+.1,z,.2,.8)}
function drawFortunes(t){for(const f of S.fortunes||[]){const x=f.x+.5,z=f.y+.5,h=tileTop(f.x,f.y);
 if(f.kind=='wreck'){draw(M.box,hex('#6b4423'),TRS(x,h,z,.62,.16,.26,.5,.25));draw(M.box,hex('#4a2f18'),TRS(x+.05,h+.15,z,.5,.03,.24,.5,.25));
  draw(M.cyl,hex('#5a3a22'),TRS(x-.12,h+.05,z+.05,.04,.55,.04,0,.7));draw(M.box,hex('#e6dcc4'),TRS(x-.22,h+.3,z+.08,.22,.2,.01,.5,.4))}
 else if(f.kind=='caravan'){draw(M.box,hex('#8a5a2b'),TRS(x,h+.08,z,.42,.14,.26));for(const d of[-.15,.15])draw(M.cyl,hex('#4a2f18'),TRS(x+d,h+.08,z+.14,.16,.03,.16,Math.PI/2,Math.PI/2));
  draw(M.sph,hex('#e6dcc4'),TRS(x,h+.26,z,.4,.24,.28));draw(M.box,hex('#a07a4a'),TRS(x+.3,h,z-.2,.14,.12,.14,.3));draw(M.sph,hex('#c8a060'),TRS(x-.3,h+.04,z+.22,.14,.12,.12))}
 else{draw(M.sph,hex('#7a5a3a'),TRS(x,h-.02,z,.56,.16,.46));for(const s2 of[-1,1])draw(M.box,hex('#c0392b'),TRS(x,h+.07,z,.34,.012,.05,s2*.785));
  draw(M.cyl,hex('#6b4423'),TRS(x+.26,h,z-.12,.025,.4,.025,0,.35));draw(M.box,hex('#8d969f'),TRS(x+.28,h+.02,z-.12,.08,.1,.02))}
 const b=Math.sin(t*3+f.x)*.04;draw(M.sph,hex('#ffd34d'),TRS(x,h+.62+b,z,.12,.12,.04,cam.yaw),.8);   // a gold coin hovering over it
 }}
function glowRing(x,z,h,col,t,r){for(let i=0;i<10;i++){const a=i/10*6.283+t*.9;draw(M.box,col,TRS(x+Math.cos(a)*r,h+.02,z+Math.sin(a)*r,.07,.03,.07,-a),.7)}}
function drawRelics(t){for(const r of S.relics||[]){if(r.carrier!=null||r.x==null)continue;
 const cloud=S.fog&&S.explored&&S.explored[r.y]&&S.explored[r.y][r.x]=='0';const x=r.x+.5,z=r.y+.5,h=tileTop(r.x,r.y),col=hex(RELIC_COL[r.key]||'#fff');
 const em=r.awake?.45+.25*Math.sin(t*3+r.x):0;
 if(!cloud){if(r.home)relicSite(r.key,x,z,h,em);else{relicItem(r.key,x,h+.08+Math.sin(t*2)*.03,z,.5+.2*Math.sin(t*4));glowRing(x,z,h,col,t,.36)}}
 if(r.awake){gl.enable(gl.BLEND);gl.depthMask(false);gl.uniform1f(U.uA,.18+.08*Math.sin(t*2+r.y));draw(M.cyl,col,TRS(x,cloud?1.6:h,z,.18,3.2,.18),.9);gl.uniform1f(U.uA,1);gl.depthMask(true);gl.disable(gl.BLEND);
  for(let i=0;i<3;i++){const a=t*1.3+i*2.09;draw(M.sph,col,TRS(x+Math.cos(a)*.3,(cloud?1.7:h)+.5+((t*.6+i/3)%1)*1.4,z+Math.sin(a)*.3,.05,.05,.05),.9)}}}}
function progBar(x,y,z,f,w=.5){const ry=cam.yaw;draw(M.box,hex('#1d1a10'),TRS(x,y,z,w,.05,.03,ry));const off=-(w*(1-f))/2;draw(M.box,hex('#ffcf3a'),TRS(x+Math.cos(ry)*off,y+.005,z-Math.sin(ry)*off,w*Math.max(.04,f),.055,.04,ry),.5)}
function scaffold(px,pz,f,t){const h=tileTop(px,pz),x=px+.5,z=pz+.5,w=hex('#a07a4a');
 for(const[dx,dz]of[[-.3,-.3],[.3,-.3],[-.3,.3],[.3,.3]])draw(M.cyl,w,TRS(x+dx,h,z+dz,.035,.62,.035));
 for(const yy of[.3,.6]){draw(M.box,w,TRS(x,h+yy,z-.3,.64,.03,.03));draw(M.box,w,TRS(x,h+yy,z+.3,.64,.03,.03))}
 draw(M.box,hex('#d5cfc0'),TRS(x,h,z,.4,.12+.3*f,.4));progBar(x,h+.85,z,f)}
function drawProjects(t){for(const c of S.cities){const p=c.project;if(!p)continue;const f=(p.total-p.left)/p.total;
  if(p.at[0]==c.x&&p.at[1]==c.y){progBar(c.x+.5,HL+(c.capital?1.4:1.0),c.y+.5,f,.6);const a=t*2;draw(M.box,hex('#ffcf3a'),TRS(c.x+.5+Math.cos(a)*.5,HL+.05,c.y+.5+Math.sin(a)*.5,.08,.08,.08,a),.6)}
  else if(p.kind=='harvest'||p.kind=='camp'||p.kind=='farm'){const h=tileTop(p.at[0],p.at[1]);progBar(p.at[0]+.5,h+.8,p.at[1]+.5,f);for(const[dx,dz]of[[-.32,-.32],[.32,.32]])draw(M.cyl,hex('#a07a4a'),TRS(p.at[0]+.5+dx,h,p.at[1]+.5+dz,.03,.5,.03))}
  else scaffold(p.at[0],p.at[1],f,t)}
 for(const s of S.sites||[])if(s.build){const h=tileTop(s.x,s.y),f=(s.build.total-s.build.left)/s.build.total;progBar(s.x+.5,h+.85,s.y+.5,f);for(const[dx,dz]of[[-.32,-.32],[.32,.32]])draw(M.cyl,hex('#a07a4a'),TRS(s.x+.5+dx,h,s.y+.5+dz,.03,.55,.03))}}
// health bars: a dark frame, the empty track, the health, and on a hit a red chunk that drains away after the bar slides down
const HPG={};
function hpBar(x,y,z,f,w=.6,key){if(INTRO||FARCAP)return;f=Math.max(0,Math.min(1,f));const now=performance.now()/1000;let shown=f,lost=f;
 if(key!=null){let s=HPG[key];if(!s)s=HPG[key]={f,shown:f,from:f,lost:f,t0:-9,lt:now};const dt=Math.min(.1,Math.max(0,now-s.lt));s.lt=now;
  if(f<s.f-1e-4){s.from=s.shown;s.lost=Math.max(s.lost,s.shown);s.lost0=s.lost;s.t0=now}   // a hit: mark what was lost
  s.f=f;const k=Math.max(0,Math.min(1,(now-s.t0-.2)/.55)),e=1-Math.pow(1-k,3);
  if(f<=s.shown&&now-s.t0<.75)s.shown=s.from+(f-s.from)*e;else s.shown+=(f-s.shown)*Math.min(1,dt*5);   // slides down after a beat; heals fill up gently
  const fade=Math.max(0,Math.min(1,(now-s.t0-.8)/.4));s.lost=s.lost0!=null?Math.max(s.shown,s.lost0+(s.shown-s.lost0)*fade):s.shown;
  shown=s.shown;lost=s.lost;if(Object.keys(HPG).length>3000)for(const q in HPG)delete HPG[q]}
 if(DEMO&&f>=.999&&lost<=shown+1e-3)return;
 const ry=cam.yaw,cx=Math.cos(ry),cz=-Math.sin(ry),seg=(a,b,col,h,dp,em,dy)=>{if(b-a<.002)return;const m=(a+b)/2-.5;draw(M.box,col,TRS(x+cx*m*w,y+(dy||0),z+cz*m*w,(b-a)*w,h,dp,ry),em||0)};
 draw(M.box,hex('#0d0b0a'),TRS(x,y-.014,z,w+.045,.078,.028,ry));   // frame, a little bigger than the bar all round
 seg(0,1,hex('#3a1916'),.05,.032,.05);                              // the empty track
 seg(shown,lost,hex('#b3261e'),.05,.036,.45);                      // the trail left behind as the bar slides down
 const g=shown>.5?hex('#5ee05e'):shown>.25?hex('#ffcc33'):hex('#ff4d4d');
 seg(0,shown,g,.05,.04,.3);seg(0,shown,mix(g,[1,1,1],.45),.012,.042,.4,.036);
 if(shown>f+.002){const fl=.5+.5*Math.sin(now*28);seg(f,shown,mix(hex('#ff3b30'),[1,1,1],.25*fl),.054,.046,.9)}}   // the red marker: the part this hit is taking   // health, with a bright top edge

function drawTower(tw,t){const x=tw.x+.5,z=tw.y+.5,col=kcol(tw.owner),stone=hex('#b9b2a4');
 draw(M.cyl,stone,TRS(x,HL,z,.42,.75,.42));draw(M.cyl,hex('#a39c8f'),TRS(x,HL+.75,z,.52,.12,.52));
 for(let i=0;i<6;i++){const a=i/6*6.283;draw(M.box,hex('#a39c8f'),TRS(x+Math.cos(a)*.22,HL+.87,z+Math.sin(a)*.22,.08,.08,.08,a))}
 draw(M.cone,col,TRS(x,HL+.87,z,.4,.4,.4));draw(M.box,hex('#3a2a1a'),TRS(x,HL+.3,z+.205,.1,.18,.02));
 hpBar(x,HL+1.45,z,tw.hp/tw.maxhp,.5)}

// a proper little horse, seen side-on: barrel body, chest and rump, arched neck, head with muzzle and ears,
// jointed legs with hooves, a flowing mane and tail. opt: K scale, coat, saddle colour, caparison, armour
function drawHorse(x,z,g,ry,rx,rz,fx,fz,col,t,id,opt){opt=opt||{};const K=opt.K||1;
 const coats=[['#8a5a32','#5e3b1f'],['#5a3a22','#2e1d12'],['#b8ab9b','#6f655b'],['#3a3330','#1b1716'],['#c99a5b','#7a5a32']];
 const[cA,cB]=opt.coat||coats[id%coats.length];const hc=hex(cA),dk=hex(cB),hoof=hex('#231a14');
 const H=(s,f)=>[x+rx*s*K+fx*f*K,z+rz*s*K+fz*f*K];
 const limb=(s0,y0,s1,y1,f,w,c,mesh)=>{const[px,pz]=H(s0,f);draw(mesh||M.cyl,c,TRS(px,g+y0*K,pz,w*K,Math.hypot(s1-s0,y1-y0)*K,w*K,ry,-Math.atan2(s1-s0,y1-y0)))};
 const ball=(s,y,f,a,b,c2,c,rot,em)=>{const[px,pz]=H(s,f);draw(M.sph,c,TRS(px,g+y*K,pz,a*K,b*K,c2*K,ry,rot||0),em||0)};
 const sw=Math.sin(t*5+id)*.035,br=Math.sin(t*2.2+id)*.008;
 {const[px,pz]=H(0,0);draw(M.sph,[0,0,0],TRS(px,g+.006,pz,.62*K,.01,.3*K,ry))}
 // legs: thigh, cannon and hoof; front pair and hind pair swing gently
 for(const[s0,f,ph]of[[.19,.075,0],[.19,-.075,Math.PI],[-.2,.075,Math.PI],[-.2,-.075,0]]){const s1=s0+Math.sin(t*5+id+ph)*.03,c=f>0?hc:mix(hc,[0,0,0],.18);
  ball(s0,.36,f,.13,.2,.1,c);limb(s0,.3,s1,.15,f,.06,c);limb(s1,.15,s1+.005,.04,f,.048,c);limb(s1+.005,0,s1+.005,.045,f,.062,hoof)}
 // body
 ball(0,.42+br,0,.56,.27,.24,hc);ball(.19,.45+br,0,.3,.3,.25,hc);ball(-.2,.44+br,0,.31,.28,.255,hc);
 ball(.02,.33+br,0,.4,.1,.2,mix(hc,[1,1,1],.08));
 // neck, mane and head
 limb(.22,.5,.36,.74,0,.15,hc);limb(.205,.56,.33,.8,-.005,.06,dk,M.box);
 ball(.44,.76,0,.23,.12,.12,hc,-.65);ball(.52,.69,0,.11,.09,.1,mix(hc,[0,0,0],.3),-.65);
 for(const f of[-.035,.035]){const[px,pz]=H(.38,f);draw(M.cone,hc,TRS(px,g+.81*K,pz,.035*K,.075*K,.035*K,ry,.15))}
 ball(.45,.77,.06,.03,.03,.02,[.04,.04,.05]);ball(.45,.77,-.06,.03,.03,.02,[.04,.04,.05]);
 {const[px,pz]=H(.36,0);draw(M.box,dk,TRS(px,g+.79*K,pz,.06*K,.06*K,.045*K,ry,.3))}
 // tail
 limb(-.34,.47,-.43,.33+sw,0,.06,dk);limb(-.43,.33+sw,-.45,.18+sw,0,.045,dk);
 if(opt.caparison){const cc=opt.caparison,gold=hex('#e8c547');
  for(const f of[-.135,.135]){const[px,pz]=H(0,f);draw(M.box,cc,TRS(px,g+.25*K,pz,.6*K,.25*K,.02*K,ry),.08);
   const[qx,qz]=H(0,f*1.04);draw(M.box,gold,TRS(qx,g+.24*K,qz,.6*K,.03*K,.02*K,ry),.3);
   const[mx,mz]=H(0,f*1.06);draw(M.sph,gold,TRS(mx,g+.33*K,mz,.08*K,.08*K,.01*K,ry),.35)}
  {const[px,pz]=H(.3,0);draw(M.box,cc,TRS(px,g+.26*K,pz,.05*K,.24*K,.28*K,ry),.08)}
  ball(.46,.77,0,.18,.1,.13,hex('#a9b3bd'),-.65,.12)}   // chanfron: armour on the head
 if(opt.fur){ball(-.02,.55,0,.3,.09,.27,hex('#7a5a3a'));for(const[s,f]of[[-.08,.1],[.05,-.09],[.1,.11]])ball(s,.58,f,.06,.03,.04,hex('#3a2a1a'))}
 else{ball(-.02,.555+br,0,.26,.08,.28,col,0,.08);{const[px,pz]=H(-.02,0);draw(M.cyl,hex('#e8c547'),TRS(px,g+(.53+br)*K,pz,.27*K,.012*K,.29*K,ry),.3)}
  for(const f of[-.13,.13]){limb(-.02,.5,-.02,.3,f,.012,hex('#3a2a1a'),M.box);const[px,pz]=H(-.02,f);draw(M.box,hex('#b0b8c0'),TRS(px,g+.27*K,pz,.05*K,.03*K,.02*K,ry),.2)}}
 return g+.56*K}
function drawHead(civ,type,o){const{x,z,top,eyeY,ef,r,bw,ry,fx,fz,rx,rz,col,P}=o;const B=(m,cc,mat,em)=>draw(m,hex(cc),mat,em||0);
 if(type=='paladin'){B(M.cyl,'#b8c0c8',TRS(x,top-r*.85,z,r*bw*.92,r*1.0,r*bw*.92,ry),.15);B(M.sph,'#b8c0c8',TRS(x,top+r*.1,z,r*bw*.92,r*.3,r*bw*.92,ry),.15);
  {const[px,pz]=P(0,r*bw*.47);B(M.box,'#111418',TRS(px,eyeY-r*.04,pz,r*bw*.7,r*.13,.02,ry));draw(M.box,hex('#e8c547'),TRS(px,eyeY-r*.55,pz,r*.08,r*.42,.025,ry),.4);draw(M.box,hex('#e8c547'),TRS(px,eyeY-r*.3,pz,r*.35,r*.07,.025,ry),.4)}
  draw(M.cone,o.col,TRS(x,top+r*.2,z,r*.2,r*.5,r*.2),.2);return}   // great helm with a crest
 if(type=='berserker'){const fur='#6b4a2e';B(M.sph,fur,TRS(x,top-r*.55,z,r*bw*.98,r*.95,r*bw*.98,ry),.05);
  for(const s of[-1,1]){const[px,pz]=P(s*r*bw*.36,-r*.05);B(M.sph,fur,TRS(px,top+r*.12,pz,r*.3,r*.3,r*.2,ry),.05);B(M.sph,'#3a2616',TRS(px+fx*.01,top+r*.14,pz+fz*.01,r*.16,r*.16,r*.1,ry))}
  {const[px,pz]=P(0,ef+r*.05);B(M.sph,'#7a5634',TRS(px,top-r*.12,pz,r*.55,r*.38,r*.45,ry),.05);B(M.sph,'#111',TRS(px+fx*r*.2,top-r*.02,pz+fz*r*.2,r*.16,r*.12,r*.12,ry))}
  return}   // bear-skin hood with the bear's head on top
 if(type=='legionary')for(const s of[-1,1]){const[px,pz]=P(s*r*bw*.4,r*.2);B(M.box,'#a9b3bd',TRS(px,eyeY-r*.55,pz,r*.16,r*.55,r*.3,ry),.12)}   // cheek guards
 if(type=='samurai'){const[px,pz]=P(0,ef+r*.04);B(M.box,'#5a1414',TRS(px,eyeY-r*.62,pz,r*.75,r*.36,r*.12,ry),.1);B(M.box,'#e8e2d0',TRS(px+fx*.01,eyeY-r*.5,pz+fz*.01,r*.45,r*.04,r*.12,ry),.3)}   // menpo mask
 const steel='#a9b3bd';
 switch(civ){
 case'romans':B(M.sph,steel,TRS(x,top-r*.4,z,r*bw*.88,r*.9,r*bw*.88,ry),.12);
  draw(M.box,hex('#c0281e'),TRS(x,top+r*.02,z,r*bw*.75,r*.36,r*.16,ry),.25);break   // transverse red crest
 case'britons':for(const s of[-1,1]){const[px,pz]=P(s*r*.36,ef+r*.02);B(M.box,'#1f4fa0',TRS(px,eyeY-r*.42,pz,r*.12,r*.3,r*.04,ry),.2)}
  for(const[dr,df]of[[-.35,0],[0,-.1],[.35,0],[0,.25]]){const[px,pz]=P(dr*r,df*r);B(M.cone,'#c8682b',TRS(px,top-r*.25,pz,r*.32,r*.55,r*.32))}break   // woad and spiky hair
 case'mongols':B(M.cyl,'#6b4423',TRS(x,top-r*.3,z,r*bw*.95,r*.3,r*bw*.95));draw(M.cone,o.col,TRS(x,top-r*.02,z,r*bw*.75,r*.8,r*bw*.75),.1);break  // fur-rimmed cap
 case'egyptians':B(M.sph,'#e8c547',TRS(x,top-r*.35,z,r*bw*.95,r*.75,r*bw*.95,ry),.2);
  for(const s of[-1,1]){const[px,pz]=P(s*r*bw*.44,r*.15);B(M.box,'#2b5fa8',TRS(px,eyeY-r*.85,pz,r*.22,r*.9,r*.5,ry),.1);B(M.box,'#e8c547',TRS(px,eyeY-r*.55,pz,r*.23,r*.12,r*.51,ry),.2)}break  // striped nemes
 case'franks':B(M.sph,'#8c939b',TRS(x,top-r*.5,z,r*bw*.96,r*1.05,r*bw*.96,ry),.08);B(M.cone,steel,TRS(x,top-r*.05,z,r*.6,r*.45,r*.6),.1);break   // mail coif and helm
 case'norse':B(M.sph,steel,TRS(x,top-r*.42,z,r*bw*.88,r*.85,r*bw*.88,ry),.12);
  {const[nx,nz]=P(0,ef+r*.06);B(M.box,steel,TRS(nx,eyeY-r*.3,nz,r*.12,r*.5,r*.08,ry),.12)}
  for(const s of[-1,1]){const[px,pz]=P(s*r*.25,ef-r*.05);B(M.sph,'#c8682b',TRS(px,eyeY-r*.75,pz,r*.2,r*.32,r*.2))}break   // helm and braided beard
 case'japanese':B(M.sph,'#2a2626',TRS(x,top-r*.4,z,r*bw*.9,r*.85,r*bw*.9,ry),.08);B(M.cone,'#2a2626',TRS(x,top-r*.62,z,r*bw*1.25,r*.3,r*bw*1.25));
  for(const s of[-1,1]){const[px,pz]=P(s*r*.22,ef);draw(M.box,hex('#ffcf3a'),TRS(px,top-r*.15,pz,r*.07,r*.6,r*.04,ry,s*.5),.4)}break  // kabuto with gold crest
 case'barbarians':B(M.sph,'#6b5a48',TRS(x,top-r*.4,z,r*bw*.9,r*.85,r*bw*.9,ry),.05);
  for(const s of[-1,1]){const[hx,hz]=P(s*r*bw*.42,0);draw(M.cone,hex('#efe6d2'),TRS(hx,top-r*.2,hz,r*.18,r*.7,r*.18,ry,-s*.7),.2)}
  {const[px,pz]=P(r*.2,ef+r*.02);B(M.box,'#8b1e1e',TRS(px,eyeY-r*.45,pz,r*.5,r*.08,r*.04,ry),.2)}break   // horned helm and war paint
 case'persians':B(M.cyl,'#efe3c2',TRS(x,top-r*.25,z,r*bw*.62,r*.85,r*bw*.62));B(M.cyl,'#ffcf3a',TRS(x,top-r*.05,z,r*bw*.64,r*.12,r*bw*.64),.3);break   // tall tiara
 }}
// ---- Ironling troops: little soldiers with legs, a tunic or armour, arms that hold their weapons, and a face
const SKIN=['#f1c27d','#e0ac69','#c68642','#8d5524','#ffdbac','#d9a877'];
const UNDEAD={zombie:1,ghoul:1,abomination:1};
// every Ironling turns to face where it walks and what it fights; at rest it keeps that heading, or eyes the nearest enemy
function unitHeading(u,a,t){const dx=u.x+.5-a.x,dz=u.y+.5-a.z;let want=null;
 if(a.sp&&a.sd!=null)want=a.sd;   // sailing: follow the curve of the voyage
 else if(dx*dx+dz*dz>.003)want=Math.atan2(dx,dz);
 else if(a.lunge&&t-a.lunge.t0<.7)want=Math.atan2(a.lunge.dx,a.lunge.dz);
 else if(a.aim&&t-a.aim.t0<3)want=Math.atan2(a.aim.x-a.x,a.aim.z-a.z);
 else if((SEA_UNIT(u)||u.afloat)&&a.hd!=null)want=a.hd;   // ships at anchor hold their heading
 else{if(!(a.look>t)){a.look=t+1.2+Math.random()*.6;let best=null,bd=3.5;
   for(const o of S.units){if(o.owner===u.owner||o.id===u.id)continue;const d=Math.max(Math.abs(o.x-u.x),Math.abs(o.y-u.y));if(d<bd){bd=d;best=o}}
   a.idle=best?Math.atan2(best.x-u.x,best.y-u.y):(a.hd!=null?a.hd:cam.yaw+(((u.id*37)%9)-4)*.12)}want=a.idle}
 const dt=Math.min(.25,Math.max(0,t-(a.lt||t)));a.lt=t;   // turn at the same speed whatever the frame rate
 if(a.hd==null)a.hd=want;let df=want-a.hd;while(df>Math.PI)df-=2*Math.PI;while(df<-Math.PI)df+=2*Math.PI;a.hd+=df*(1-Math.exp(-dt*(SEA_UNIT(u)||u.afloat?4.5:10)));return a.hd}
function drawUndeadLo(u,a,t){const T=u.type,ry=undeadFace(u,a,t),fx=Math.sin(ry),fz=Math.cos(ry),rx=Math.cos(ry),rz=-Math.sin(ry);
 const K=T=='abomination'?1.6:T=='ghoul'?1.2:1.3,g=tileTop(Math.floor(a.x),Math.floor(a.z)),x=a.x,z=a.z;
 const skin=hex(T=='ghoul'?'#a3aeb0':T=='abomination'?'#8a9a6a':'#86a06a'),rag=hex(T=='abomination'?'#5a4a5a':'#5f5a4c'),rag2=hex('#3f3a30'),eye=hex(T=='ghoul'?'#ff5a3a':'#d8ff7a');
 const P=(sr,sf)=>[x+(rx*sr+fx*sf)*K,z+(rz*sr+fz*sf)*K],Y=h=>g+h*K;
 const ball=(sr,h,sf,d,c,em,sy,sz)=>{const[px,pz]=P(sr,sf);draw(M.sph,c,TRS(px,Y(h),pz,d*K,(sy||d)*K,(sz||d)*K,ry),em||0)};
 const post=(sr,h0,h1,sf,d,c)=>{const[px,pz]=P(sr,sf);draw(M.cyl,c,TRS(px,Y(h0),pz,d*K,(h1-h0)*K,d*K,ry))};   // an upright limb
 const chain=(a0,b0,n,d,c)=>{for(let i=0;i<=n;i++){const f=i/n;ball(a0[0]+(b0[0]-a0[0])*f,a0[1]+(b0[1]-a0[1])*f,a0[2]+(b0[2]-a0[2])*f,d,c)}};   // a limb made of beads
 draw(M.sph,[0,0,0],TRS(x,g+.005,z,.32*K,.01,.24*K,ry));
 const sh=Math.sin(t*(T=='ghoul'?4.5:1.6)+u.id);
 if(T=='abomination'){   // a hulking, stitched mass of the dead
  for(const s2 of[-1,1])post(s2*.08,0,.2,0,.09,rag2);
  ball(0,.36+sh*.01,0,.42,skin,0,.38,.34);ball(.06,.46,.08,.24,mix(skin,[0,0,0],.12));ball(-.12,.3,.15,.12,hex('#a86a7a'),.05,.1,.06);
  for(let i=0;i<4;i++){const[px,pz]=P(-.06+i*.045,.17);draw(M.box,hex('#2a1c1c'),TRS(px,Y(.38+i*.02),pz,.012*K,.07*K,.01*K,ry,.6))}   // stitches
  chain([.2,.45,0],[.3,.2,.1],5,.09,skin);ball(.31,.17,.11,.11,skin);
  chain([-.2,.47,0],[-.28,.25,.12],5,.08,skin);const[hx,hz]=P(-.29,.14);draw(M.cyl,hex('#6d757e'),TRS(hx,Y(.05),hz,.025*K,.2*K,.025*K,ry),.2);   // a meat hook
  ball(0,.62,.04,.16,skin);for(const s2 of[-1,1])ball(s2*.035,.63,.11,.03,eye,.9,.03,.015)}
 else{
  const lean=T=='ghoul'?.08:.04,hd=T=='ghoul'?.4:.5,body=T=='ghoul'?.26:.3;
  for(const s2 of[-1,1])post(s2*.05,0,.18,Math.sin(t*2+u.id+s2)*.03,.05,s2<0?skin:rag2);   // legs, one bare
  ball(sh*.015,body,lean,.2,rag,0,.22,.15);ball(.05,body-.05,lean+.07,.08,skin,0,.06,.04);   // ragged tunic, a rip
  for(const s2 of[-1,1]){const reach=T=='ghoul'?.14:.24,dip=Math.sin(t*1.3+s2*1.7+u.id)*.02;
   chain([s2*.11,body+.06,lean],[s2*.08,body+.03+dip,lean+reach],4,.05,skin);
   if(T=='ghoul')for(let f=0;f<3;f++)ball(s2*.08+(f-1)*.018,body+.0+dip,lean+reach+.05,.018,hex('#e8e2d0'),.2,.05,.018)}   // claws
  ball(sh*.03,hd,lean+.03,.16,skin);ball(sh*.03-.03,hd+.07,lean,.11,hex('#3f3a30'),0,.05,.1);   // head, matted hair
  for(const s2 of[-1,1])ball(sh*.03+s2*.04,hd+.01,lean+.1,.032,eye,.9,.034,.016);
  ball(sh*.03,hd-.05,lean+.1,.045,hex('#2a1414'),0,.02,.012)}   // a gaping mouth
 if(OPT.hp!='damaged'||u.hp<u.maxhp)hpBar(x,g+(T=='abomination'?.8:.75)*K,z,u.hp/u.maxhp,.45,u.id);return[x,g+.6*K,z]}
function drawKraken(u,a,t){const x=a.x,z=a.z,y=HW+waveH(a.x,a.z,t),sk=hex('#7a3a8a'),sk2=hex('#a85ab8'),bob=Math.sin(t*1.2+u.id)*.03;
 draw(M.sph,sk,TRS(x,y+.1+bob,z,.5,.42,.46));draw(M.sph,mix(sk,[0,0,0],.2),TRS(x,y-.02,z,.62,.12,.58));   // a great head breaking the water
 const ry=unitHeading(u,a,t),fx=Math.sin(ry),fz=Math.cos(ry),rx=Math.cos(ry),rz=-Math.sin(ry);
 for(const s2 of[-1,1]){draw(M.sph,hex('#ffe27a'),TRS(x+rx*s2*.12+fx*.2,y+.2+bob,z+rz*s2*.12+fz*.2,.09,.07,.05,ry),.8);draw(M.sph,[0,0,0],TRS(x+rx*s2*.12+fx*.235,y+.2+bob,z+rz*s2*.12+fz*.235,.03,.06,.02,ry))}
 for(let k=0;k<6;k++){const an=k/6*6.283+.4,ph=t*1.6+k*1.3;for(let j=0;j<8;j++){const f=j/7,r=.3+f*.32,hgt=Math.sin(f*Math.PI)*(.45+.15*Math.sin(ph))+f*f*.1;   // tentacles arching out of the sea
   const cu=Math.sin(ph+f*3)*f*.15;draw(M.sph,j%2?sk:sk2,TRS(x+Math.cos(an+cu)*r,y+hgt-.05,z+Math.sin(an+cu)*r,.11*(1-f*.6),.11*(1-f*.6),.11*(1-f*.6)))}}
 foamRing(x,z,t,.62,14,u.id);foamRing(x,z,t*1.3,.36,9,u.id+2);
 gl.enable(gl.BLEND);gl.depthMask(false);for(let k=0;k<6;k++){const an=k/6*6.283+.4,ph=(t*.9+k*.37)%1,r=.62+ph*.12;   // spray where the tentacles slap the sea
  gl.uniform1f(U.uA,.7*(1-ph));for(let d=0;d<3;d++){const da=an+(d-1)*.12;draw(M.sph,[.95,.98,1],TRS(x+Math.cos(da)*r,y+.02+Math.sin(ph*Math.PI)*(.14+d*.04),z+Math.sin(da)*r,.04,.04,.04),.6)}}
 gl.uniform1f(U.uA,1);gl.depthMask(true);gl.disable(gl.BLEND);
 if(OPT.hp!='damaged'||u.hp<u.maxhp)hpBar(x,y+.9,z,u.hp/u.maxhp,.55,u.id);return[x,y+.5,z]}
function zombieBox(){const z=S.zombie;return `<div class="vbox" style="border-color:#6f8a3c"><b>🧟 Zombie Siege</b> · survive to day <b>${z.survive_to}</b>
 <div>Wave <b>${z.wave}</b> · next wave of about <b>${z.next_size}</b> in <b>${z.next_wave}</b> day${z.next_wave==1?'':'s'}</div>
 <div class="muted">${z.undead} undead on the island · ${z.graves} grave${z.graves==1?'':'s'} · a new grave opens in ${z.next_grave} day${z.next_grave==1?'':'s'}${z.bonus?` · the dead fight at <b>+${z.bonus}</b> attack`:''}</div></div>`}
// ---------------- high-detail undead: a small rig of smooth limbs, joint to joint, facing their prey ----------------
const UQ={};function uq(){if(!UQ.s){UQ.s=mkMesh(sphGeo(14,22));UQ.c=mkMesh(cylGeo(16));UQ.t=mkMesh(cylGeo(16,.3));UQ.k=mkMesh(coneGeo(10))}return UQ}
function segMat(a,b,d,d2){const dx=b[0]-a[0],dy=b[1]-a[1],dz=b[2]-a[2],L=Math.hypot(dx,dy,dz)||1e-6,ux=dx/L,uy=dy/L,uz=dz/L;
 let hx=0,hy=1,hz=0;if(Math.abs(uy)>.9){hx=1;hy=0}
 let px=hy*uz-hz*uy,py=hz*ux-hx*uz,pz=hx*uy-hy*ux;const pl=Math.hypot(px,py,pz)||1;px/=pl;py/=pl;pz/=pl;
 const qx=uy*pz-uz*py,qy=uz*px-ux*pz,qz=ux*py-uy*px,e=d2==null?d:d2;
 return[px*d,py*d,pz*d,0,dx,dy,dz,0,qx*e,qy*e,qz*e,0,a[0],a[1],a[2],1]}
function undeadFace(u,a,t){let best=null,bd=4.5;for(const o of S.units){if(o.owner===u.owner)continue;const b=anim[o.id];if(!b)continue;const d=Math.hypot(b.x-a.x,b.z-a.z);if(d<bd){bd=d;best=b}}
 const want=best?Math.atan2(best.x-a.x,best.z-a.z):cam.yaw;if(a.face==null)a.face=want;let df=want-a.face;while(df>Math.PI)df-=2*Math.PI;while(df<-Math.PI)df+=2*Math.PI;a.face+=df*.06;return a.face}
function drawUndead(u,a,t){const T=u.type;
 const eye=window.__eye||[cam.tx,cam.dist,cam.tz],far=Math.hypot(eye[0]-a.x,eye[1],eye[2]-a.z);
 const nU=window.__undeadN||0;if(far>(nU>45?11:17))return drawUndeadLo(u,a,t);   // far away, or a huge horde: the simpler model
 const Q=uq(),fa=undeadFace(u,a,t),Fx=Math.sin(fa),Fz=Math.cos(fa),Rx=Math.cos(fa),Rz=-Math.sin(fa);
 const K=T=='abomination'?1.55:T=='ghoul'?1.2:1.28,g=tileTop(Math.floor(a.x),Math.floor(a.z)),x=a.x,z=a.z;
 // walk cycle: faster while moving
 const sp=a.lx==null?0:Math.hypot(a.x-a.lx,a.z-a.lz);a.lx=a.x;a.lz=a.z;a.ph=(a.ph||u.id)+(.025+Math.min(.25,sp*6))*(T=='ghoul'?2.2:1);const ph=a.ph;
 const W=(r,h,f)=>[x+(Rx*r+Fx*f)*K,g+h*K,z+(Rz*r+Fz*f)*K];
 const B=(p,sx,sy,sz,c,em,tilt)=>draw(Q.s,c,TRS(p[0],p[1],p[2],sx*K,sy*K,sz*K,fa,tilt||0),em||0);
 const Lm=(p,q,d,c,taper,joint)=>{draw(taper?Q.t:Q.c,c,segMat(p,q,d*K));if(joint!==false&&!taper)draw(Q.s,c,TRS(q[0],q[1],q[2],d*K,d*K,d*K))};
 const hsh=k=>{const v=Math.sin(u.id*12.9898+k*78.233)*43758.5453;return v-Math.floor(v)};
 draw(M.sph,[0,0,0],TRS(x,g+.005,z,.34*K,.01,.26*K,fa));   // a soft shadow
 if(T=='zombie'){
  const skin=mix(hex('#a6c08e'),hex('#b3bb98'),hsh(1)),skin2=hex('#86996f'),bruise=hex('#8a7a96');
  const shirt=[hex('#8a8266'),hex('#6f8494'),hex('#94705f'),hex('#7f8a62')][Math.floor(hsh(2)*4)],pants=hex('#5c584c'),dark=hex('#1d1a16'),glow=hex('#d8ff7a');
  const sw=Math.sin(ph)*.025,st=Math.sin(ph)*.06,lean=.08,hy=.31+Math.abs(Math.sin(ph))*.012;
  // legs: the left steps, the right drags behind
  const hipL=W(-.06+sw,hy,0),hipR=W(.06+sw,hy,0),kL=W(-.07,.17,.03+st),fL=W(-.07,.03,st*1.1),kR=W(.075,.16,-.03),fR=W(.085,.03,-.07+st*.35);
  Lm(hipL,kL,.07,pants);Lm(kL,fL,.06,pants);Lm(hipR,kR,.07,pants);Lm(kR,fR,.055,skin);   // one trouser leg torn away
  B(W(-.07,.02,st*1.1+.03),.07,.045,.11,dark);B(W(.085,.02,-.04+st*.35),.065,.04,.1,skin2,0,.3);   // a boot, a bare foot
  // body
  B(W(sw,.36,.02),.21,.17,.16,pants);B(W(sw*.8,.44,.05),.23,.19,.17,shirt);B(W(sw*.6,.52,.07+lean*.3),.25,.15,.18,shirt);
  B(W(.06+sw,.46,.13),.08,.09,.05,skin2);for(let i=0;i<3;i++)draw(M.box,bruise,TRS(...W(.06+sw,.43+i*.02,.155),.05*K,.006*K,.01*K,fa));   // a torn shirt over the ribs
  for(let i=0;i<4;i++){const r=-.09+i*.06+sw;Lm(W(r,.36,.07),W(r+.01,.27-hsh(10+i)*.04,.08),.028,shirt,true)}   // tattered hem
  // arms reaching for the living
  for(const s of[-1,1]){const reach=Math.sin(t*1.3+s*1.7+u.id)*.02,sh=W(s*.13+sw*.5,.53,.08),el=W(s*.14,.5+reach,.21),hd=W(s*.115,.47+reach*1.5,.33);
   Lm(sh,el,.06,s<0?shirt:skin);Lm(el,hd,.05,skin);B(hd,.055,.035,.065,skin);
   for(let f=-1;f<=1;f++){const f0=W(s*.115+f*.016,.465+reach*1.5,.35),f1=W(s*.115+f*.02,.44+reach*1.5,.39);Lm(f0,f1,.016,skin2,true)}}   // crooked fingers
  // head: lolling, jaw working
  const roll=Math.sin(t*.9+u.id)*.12+.15,jaw=Math.max(0,Math.sin(t*1.8+u.id*.7))*.025,hp=W(sw*.5+roll*.08,.66,.12);
  Lm(W(sw*.5,.56,.08),hp,.06,skin2,false,false);
  B(hp,.155,.165,.15,skin,0,roll);B(W(sw*.5+roll*.08,.61-jaw,.16),.11,.055,.095,skin2,0,roll);   // skull, slack jaw
  B(W(sw*.5+roll*.08,.615-jaw*.5,.205),.07,.022+jaw,.02,dark);for(const s of[-.02,.015])draw(M.box,hex('#e8dfc2'),TRS(...W(sw*.5+roll*.08+s,.622,.21),.012*K,.016*K,.008*K,fa));   // mouth and teeth
  for(const s of[-1,1]){const e=W(sw*.5+roll*.08+s*.036,.675+s*roll*.02,.205);B(e,.042,.036,.02,dark);B(W(sw*.5+roll*.08+s*.036,.675+s*roll*.02,.214),.02,.018,.01,glow,1.2)}   // sunken, glowing eyes
  B(W(sw*.5+roll*.08-.04,.73,.08),.09,.05,.1,dark,0,roll);B(W(sw*.5+roll*.08+.03,.72,.05),.07,.04,.08,dark,0,roll);   // matted hair
  B(W(sw*.5+roll*.08+.075,.67,.11),.025,.04,.03,skin2)}   // what's left of an ear
 else if(T=='ghoul'){
  const skin=hex('#b3bcc0'),vein=hex('#7d8b9a'),dark=hex('#1a1416'),bone=hex('#ece3cf'),glow=hex('#ff4a2a'),rag=hex('#3a3430');
  const tw=Math.sin(t*9+u.id)*.015*(Math.sin(t*.7+u.id)>.6?1:.2),st=Math.sin(ph)*.05,bob=Math.abs(Math.sin(ph))*.02;
  const pel=W(0,.27+bob,0),chest=W(0,.37+bob,.15);
  for(const s of[-1,1]){const k=W(s*.08,.2+bob,.1+s*st),an=W(s*.075,.08,-.03+s*st),ft=W(s*.075,.02,.04+s*st);   // crouched, bent-back legs
   Lm(W(s*.06,.27+bob,0),k,.055,skin);Lm(k,an,.045,skin);Lm(an,ft,.04,skin);for(const c of[-1,0,1])Lm(W(s*.075+c*.014,.02,.05+s*st),W(s*.075+c*.018,.005,.09+s*st),.014,bone,true)}
  B(pel,.15,.1,.13,rag);B(W(0,.3+bob,.06),.15,.12,.15,skin);B(chest,.2,.15,.17,skin);
  for(let i=0;i<5;i++){const f=i/4;B(W(0,.31+f*.12+bob,.0+f*.12-.04),.035,.03,.035,vein)}   // the knobs of a hunched spine
  for(let i=0;i<3;i++)draw(M.box,vein,TRS(...W(0,.36+i*.025+bob,.235),.12*K,.006*K,.01*K,fa));   // ribs under thin skin
  for(const s of[-1,1]){const sh=W(s*.1,.42+bob,.17),el=W(s*.17,.3+bob,.25),hd=W(s*.13,.08+tw,.33+s*st*.5);   // long arms almost to the ground
   Lm(sh,el,.045,skin);Lm(el,hd,.04,skin);B(hd,.05,.03,.06,skin);for(const c of[-1,0,1])Lm(W(s*.13+c*.017,.075+tw,.35+s*st*.5),W(s*.13+c*.022,.03+tw,.42+s*st*.5),.016,bone,true)}   // claws
  const hp=W(tw*2,.43+bob,.31);Lm(W(0,.4+bob,.2),hp,.05,skin,false,false);
  B(hp,.12,.105,.16,skin,0,tw*3);B(W(tw*2,.4+bob,.37),.1,.03,.05,dark);for(let i=-2;i<=2;i++)Lm(W(tw*2+i*.017,.412+bob,.39),W(tw*2+i*.017,.392+bob,.395),.01,bone,true);   // a wide mouth of needle teeth
  for(const s of[-1,1]){B(W(tw*2+s*.035,.45+bob,.385),.032,.026,.015,glow,1.5);Lm(W(tw*2+s*.06,.45+bob,.3),W(tw*2+s*.12,.5+bob,.26),.03,skin,true)}}   // burning eyes, pointed ears
 else{   // the abomination
  const skin=hex('#8a9a6a'),patch=hex('#a08a78'),dark=hex('#2a1c1c'),rag=hex('#4a3a3a'),metal=hex('#7d858d'),glow=hex('#a6ff5a');
  const br=1+Math.sin(t*2+u.id)*.025,st=Math.sin(ph)*.04,sway=Math.sin(ph)*.03;
  for(const s of[-1,1]){const hip=W(s*.12+sway,.24,0),k=W(s*.13,.12,.03+s*st),f=W(s*.13,.03,.05+s*st);Lm(hip,k,.12,rag);Lm(k,f,.1,skin);B(W(s*.13,.02,.07+s*st),.12,.06,.16,dark)}
  B(W(sway,.43,.05),.5*br,.46*br,.45*br,skin);B(W(sway+.13,.4,.2),.18,.2,.06,patch);B(W(sway-.15,.5,.17),.14,.13,.06,patch);   // a bloated, patched body
  const gl2=.6+.4*Math.sin(t*2.6+u.id);B(W(sway-.02,.35,.25),.12,.09,.03,glow,gl2);   // a sickly glow through the belly
  for(let i=0;i<7;i++){const a2=-.9+i*.3,p=W(sway+Math.sin(a2)*.2,.43+Math.cos(a2)*.18,.24);draw(M.box,dark,TRS(p[0],p[1],p[2],.012*K,.06*K,.01*K,fa,a2+1.57))}   // a long seam of stitches
  B(W(sway,.43,.04),.52*br,.07,.47*br,hex('#5a3b2a'));   // a belt round the middle
  B(W(sway,.63,-.02),.42,.28,.34,skin);B(W(sway+.18,.69,0),.09,.09,.09,patch);B(W(sway+.18,.7,.04),.02,.02,.01,glow,1);   // a hump and a little second head
  const hp=W(sway,.75,.12);B(hp,.15,.14,.14,skin);B(W(sway+.035,.765,.19),.045,.04,.02,dark);B(W(sway+.035,.765,.198),.028,.024,.01,glow,1.4);   // one great eye...
  for(let i=0;i<3;i++)draw(M.box,dark,TRS(...W(sway-.04,.77-i*.012,.19),.035*K,.004*K,.01*K,fa));   // ...the other stitched shut
  B(W(sway,.71,.19),.07,.025,.02,dark);
  // right: a fist and a cleaver
  const sR=W(.25+sway,.6,0),eR=W(.33,.42,.13),hR=W(.3,.25+Math.sin(t*1.4)*.02,.23);Lm(sR,eR,.13,skin);Lm(eR,hR,.11,skin);B(hR,.14,.12,.14,skin);
  draw(M.box,metal,segMat(W(.3,.24,.26),W(.32,.0,.42),.05,.18),.15);draw(M.box,hex('#5a3b2a'),segMat(W(.3,.3,.21),W(.3,.22,.26),.035));
  // left: a hook on a chain
  const sL=W(-.25+sway,.6,0),eL=W(-.31,.43,.1),hL=W(-.27,.3,.18);Lm(sL,eL,.1,skin);Lm(eL,hL,.085,skin);B(hL,.09,.08,.09,skin);
  let c0=hL;for(let i=1;i<=5;i++){const sw2=Math.sin(t*2+i*.6)*.02*i,c1=W(-.27+sw2,.3-i*.045,.19+i*.01);Lm(c0,c1,.02,metal,false,false);B(c1,.035,.035,.035,metal);c0=c1}
  Lm(c0,W(-.27,c0[1]/K-g/K-.06,.24),.025,metal,false,false)}
 if(OPT.hp!='damaged'||u.hp<u.maxhp)hpBar(x,g+(T=='abomination'?1.35:T=='ghoul'?.75:.98)*K,z,u.hp/u.maxhp,.45,u.id);return[x,g+.6*K,z]}
// ================================================================ the sea: waves, smooth sailing, and a fleet for every civilization
// the swell: the water mesh moves by exactly this in the vertex shader, so ships can ride it
const WAVE=[[.028,1.1,.9,.5],[.018,1.7,-.6,1.3],[.009,2.6,1.9,-1.1]];
function waveH(x,z,t){if(!OPT.water)return 0;let h=0;for(const[A,w,kx,kz]of WAVE)h+=A*Math.sin(t*w+x*kx+z*kz);return h}
function waveG(x,z,t){if(!OPT.water)return[0,0];let gx=0,gz=0;for(const[A,w,kx,kz]of WAVE){const c=A*Math.cos(t*w+x*kx+z*kz);gx+=c*kx;gz+=c*kz}return[gx,gz]}
const isWaterT=(x,y)=>!!(S.terrain[y]&&S.terrain[y][x]=='~');
// ---- sailing: a ship follows the water, tile by tile, on a smooth curve - never across land, never in jumps
function seaPath(x0,y0,x1,y1){if(x0==x1&&y0==y1)return[[x0,y0]];const N=S.N,key=(x,y)=>y*N+x,prev=new Map([[key(x0,y0),-1]]),q=[[x0,y0]];
 for(let h=0;h<q.length&&h<900;h++){const[x,y]=q[h];for(const[dx,dy]of[[1,0],[-1,0],[0,1],[0,-1],[1,1],[1,-1],[-1,1],[-1,-1]]){const nx=x+dx,ny=y+dy;
   if(nx<0||ny<0||nx>=N||ny>=N||prev.has(key(nx,ny)))continue;const end=nx==x1&&ny==y1;if(!end&&!isWaterT(nx,ny))continue;
   if(dx&&dy&&!isWaterT(x+dx,y)&&!isWaterT(x,y+dy)&&!end)continue;   // no slipping between two corners of land
   prev.set(key(nx,ny),key(x,y));if(end){const out=[];let k=key(nx,ny);while(k!=-1){out.push([k%N,Math.floor(k/N)]);k=prev.get(k)}return out.reverse()}q.push([nx,ny])}}
 return null}
const SEA_UNIT=u=>u.type=='warship'||u.type=='scout_ship'||u.type=='kraken';
function sailCheck(u,a,t){if(u.type=='dragon')return false;if(a.gx==null){a.gx=u.x;a.gy=u.y;return false}
 if(u.x!==a.gx||u.y!==a.gy){const sea=SEA_UNIT(u)||u.afloat||isWaterT(a.gx,a.gy)||isWaterT(u.x,u.y);
  if(sea&&Math.max(Math.abs(u.x-a.gx),Math.abs(u.y-a.gy))<=8){const sx=Math.max(0,Math.min(S.N-1,Math.floor(a.x))),sz=Math.max(0,Math.min(S.N-1,Math.floor(a.z)));
   const p=seaPath(sx,sz,u.x,u.y)||[[sx,sz],[u.x,u.y]];const pts=[[a.x,a.z]];for(const[px,py]of p.slice(1))pts.push([px+.5,py+.5]);if(pts.length<2)pts.push([u.x+.5,u.y+.5]);
   const n=pts.length-1,tab=[];let L=0,pr=null;for(let i=0;i<=n*24;i++){const q=crPt(pts,i/24);if(pr)L+=Math.hypot(q[0]-pr[0],q[1]-pr[1]);tab.push([q[0],q[1],L]);pr=q}   // even speed along the curve
   a.sp={pts,tab,L,t0:t,dur:Math.max(.7,Math.min(DEMO?1.6:2.4,L*(u.type=='kraken'?.5:.42)))}}
  a.gx=u.x;a.gy=u.y}
 return !!a.sp}
function crPt(P,u){const n=P.length-1;u=Math.max(0,Math.min(n,u));const i=Math.min(n-1,Math.floor(u)),f=u-i;
 const p0=P[Math.max(0,i-1)],p1=P[i],p2=P[i+1],p3=P[Math.min(n,i+2)],f2=f*f,f3=f2*f;
 const c=k=>.5*(2*p1[k]+(-p0[k]+p2[k])*f+(2*p0[k]-5*p1[k]+4*p2[k]-p3[k])*f2+(-p0[k]+3*p1[k]-3*p2[k]+p3[k])*f3);return[c(0),c(1)]}
function sailStep(u,a,t){const S2=a.sp,k=Math.min(1,(t-S2.t0)/S2.dur),e=k<.5?2*k*k:1-Math.pow(-2*k+2,2)/2,n=S2.pts.length-1;   // ease in and out of the voyage
 const at=d=>{const T=S2.tab;d=Math.max(0,Math.min(S2.L,d));let lo=0,hi=T.length-1;while(hi-lo>1){const m=(lo+hi)>>1;if(T[m][2]<d)lo=m;else hi=m}
   const f=(d-T[lo][2])/Math.max(1e-6,T[hi][2]-T[lo][2]);return[T[lo][0]+(T[hi][0]-T[lo][0])*f,T[lo][1]+(T[hi][1]-T[lo][1])*f]};
 const p=at(e*S2.L),q=at(e*S2.L+.12),r=at(e*S2.L-.12);a.x=p[0];a.z=p[1];
 const dx=q[0]-r[0],dz=q[1]-r[1];if(dx*dx+dz*dz>1e-6)a.sd=Math.atan2(dx,dz);a.spd=Math.sin(Math.PI*k);
 if(k>=1){a.sp=null;a.x=u.x+.5;a.z=u.y+.5;a.spd=0}
 if(a.spd>.15&&!(a.wt>t-.06)){a.wt=t;WAKES.push({x:a.x,z:a.z,t0:t,s:(u.type=='warship'?.34:u.type=='kraken'?.5:.24)*(.6+.4*a.spd),hd:a.sd||0})}}
let WAKES=[],CARGO_AT={},SINKS=[];
function drawFire(x,y,z,t,seed,s){gl.enable(gl.BLEND);gl.depthMask(false);   // flames lick up from the deck, smoke rolls away
 for(let i=0;i<7;i++){const an=i*.9+seed,r=.12*s*hash1(i+seed),fx=x+Math.cos(an)*r,fz=z+Math.sin(an)*r*1.6,fl=.65+.35*Math.sin(t*13+i*2.3),h=(.16+.12*hash1(i*5+seed))*fl*s;
  gl.uniform1f(U.uA,.85);draw(M.cone,i%2?[1,.55,.12]:[1,.8,.25],TRS(fx,y,fz,.08*s,h,.08*s,t*2+i),2.2);gl.uniform1f(U.uA,.55);draw(M.cone,[1,.95,.6],TRS(fx,y,fz,.035*s,h*.7,.035*s),2.6)}
 for(let i=0;i<6;i++){const ph=(t*.45+i/6)%1,sx=x+Math.sin(t*.7+i)*.1*ph+ph*.25,sz=z+Math.cos(t*.5+i)*.1*ph;gl.uniform1f(U.uA,.4*(1-ph));
  draw(M.sph,[.22,.2,.2],TRS(sx,y+.2*s+ph*.9*s,sz,(.1+ph*.25)*s,(.1+ph*.25)*s,(.1+ph*.25)*s),.0)}
 gl.uniform1f(U.uA,1);gl.depthMask(true);gl.disable(gl.BLEND)}
function drawSinking(t){if(!SINKS.length||!S)return;const keep=[];
 for(const s of SINKS){const k=(t-s.t0)/4.2;if(k>=1)continue;keep.push(s);if(k<0)continue;
  const kind=s.u.type=='warship'?'war':s.u.type=='merchant'?'merchant':'scout',a={x:s.x,z:s.z,hd:s.hd,side:s.side},u=Object.assign({},s.u,{x:Math.floor(s.x),y:Math.floor(s.z),cargo:[]});
  const r=drawCivShip(u,a,t,kind,Math.min(1,k*1.15));if(s.u.burn||k<.35)drawFire(r[0],r[3]-k*.5,r[2],t,s.u.id,.8*(1-k))}
 SINKS=keep}
function drawWakes(t){if(!WAKES.length)return;gl.enable(gl.BLEND);gl.depthMask(false);const keep=[];
 for(const w of WAKES){const g=(t-w.t0)/1.6;if(g>=1||g<0)continue;keep.push(w);if(S.fog&&S.visible&&S.visible[Math.floor(w.z)]&&S.visible[Math.floor(w.z)][Math.floor(w.x)]=='0')continue;
  const y=HW+waveH(w.x,w.z,t)+.012,s=w.s*(1+g*2.2);gl.uniform1f(U.uA,.55*(1-g)*(1-g));
  const rx=Math.cos(w.hd),rz=-Math.sin(w.hd),spread=g*.28;   // the wake spreads into a V
  for(const sd of[-1,1])draw(M.sph,[.93,.97,1],TRS(w.x+rx*sd*spread,y,w.z+rz*sd*spread,s*.55,.012,s*.8,w.hd),.5);
  draw(M.sph,[.95,.98,1],TRS(w.x,y,w.z,s*.4,.01,s*.6,w.hd),.5)}
 WAKES=keep.slice(-500);gl.uniform1f(U.uA,1);gl.depthMask(true);gl.disable(gl.BLEND)}
// foam that laps round anything sitting in the water
function foamRing(x,z,t,r,n,ph){gl.enable(gl.BLEND);gl.depthMask(false);
 for(let i=0;i<n;i++){const an=i/n*6.283+t*.25+ph,pu=.5+.5*Math.sin(t*2.2+i*1.7+ph),rr=r*(1+.12*pu),px=x+Math.cos(an)*rr,pz=z+Math.sin(an)*rr;
  gl.uniform1f(U.uA,.32+.25*pu);draw(M.sph,[.94,.97,1],TRS(px,HW+waveH(px,pz,t)+.008,pz,r*.42,.012,r*.3,an),.45)}
 gl.uniform1f(U.uA,1);gl.depthMask(true);gl.disable(gl.BLEND)}
// ---- geometry: curved hulls, bellied sails
function rotX(a){const c=Math.cos(a),s=Math.sin(a);return new Float32Array([1,0,0,0, 0,c,s,0, 0,-s,c,0, 0,0,0,1])}
function triN(v,a,b,c,out){const u=[b[0]-a[0],b[1]-a[1],b[2]-a[2]],w=[c[0]-a[0],c[1]-a[1],c[2]-a[2]];let n=[u[1]*w[2]-u[2]*w[1],u[2]*w[0]-u[0]*w[2],u[0]*w[1]-u[1]*w[0]];
 const l=Math.hypot(...n)||1;n=n.map(q=>q/l);if(out&&(n[0]*out[0]+n[1]*out[1]+n[2]*out[2])<0)n=n.map(q=>-q);v.push(...a,...n,...b,...n,...c,...n);return n}
function twoSide(v){const n=v.length;for(let i=0;i<n;i+=18){for(let k=2;k>=0;k--){const j=i+k*6;v.push(v[j],v[j+1],v[j+2],-v[j+3],-v[j+4],-v[j+5])}}return v}
// a hull 1 long (z -.5 stern .. .5 bow), gunwale at y=0 amidships. o: b half-beam, d depth, sb/ss sheer at bow/stern, sp sheer power,
// pw plan power, bb/bs bluntness of bow/stern (0 pointed), fl bottom flatness (<1 flatter), kr how far the keel follows the sheer
function hullFns(o){const sh=f=>f>0?o.sb*Math.pow(f,o.sp||3):o.ss*Math.pow(-f,o.sp||3),
  hw=f=>{const be=f>0?(o.bb||0):(o.bs||0);return o.b*(be+(1-be)*Math.sqrt(Math.max(0,1-Math.pow(Math.abs(f),o.pw||2))))},
  bot=f=>-o.d*(1-Math.pow(Math.abs(f),o.kp||4))+sh(f)*(o.kr||0)-.004;
 return{sh,hw,bot,pt:(f,s)=>{const th=Math.PI*s,top=sh(f),b=bot(f),w=hw(f);return[-w*Math.cos(th),top+(b-top)*Math.pow(Math.sin(th),o.fl||1),f*.5]}}}
function hullGeo(o,ranges){const F=hullFns(o),v=[],NF=18,NS=8;
 for(const[s0,s1]of ranges)for(let i=0;i<NF;i++)for(let j=0;j<NS;j++){const f0=-1+2*i/NF,f1=-1+2*(i+1)/NF,a0=s0+(s1-s0)*j/NS,a1=s0+(s1-s0)*(j+1)/NS;
  const A=F.pt(f0,a0),B=F.pt(f1,a0),C=F.pt(f1,a1),D=F.pt(f0,a1),mid=(F.sh((f0+f1)/2)+F.bot((f0+f1)/2))/2,o2=[(A[0]+C[0])/2,(A[1]+C[1])/2-mid,0];
  triN(v,A,B,C,o2);triN(v,A,C,D,o2)}
 if(ranges[0][0]==0&&ranges[0][1]==1)for(const f of[-1,1]){if(F.hw(f)<.004)continue;const c=[0,(F.sh(f)+F.bot(f))/2,f*.5];   // transoms on blunt ends
  for(let j=0;j<NS;j++)triN(v,c,F.pt(f,j/NS),F.pt(f,(j+1)/NS),[0,0,f])}
 return twoSide(v)}
function deckGeo(o,drop){const F=hullFns(o),v=[],NF=18;for(let i=0;i<NF;i++){const f0=-1+2*i/NF,f1=-1+2*(i+1)/NF,y0=F.sh(f0)-drop,y1=F.sh(f1)-drop,w0=F.hw(f0)*.96,w1=F.hw(f1)*.96;
  triN(v,[-w0,y0,f0*.5],[w0,y0,f0*.5],[w1,y1,f1*.5],[0,1,0]);triN(v,[-w0,y0,f0*.5],[w1,y1,f1*.5],[-w1,y1,f1*.5],[0,1,0])}return twoSide(v)}
function sailGeo(tri){const v=[],n=6,P=(u,w)=>{const x=tri?u*(1-w*.98):u-.5,y=w;return[x,y,Math.sin(Math.PI*u)*Math.sin(Math.PI*Math.min(1,w*.95+.05))*.22*(tri?1-w*.7:1)]};
 for(let i=0;i<n;i++)for(let j=0;j<n;j++){const A=P(i/n,j/n),B=P((i+1)/n,j/n),C=P((i+1)/n,(j+1)/n),D=P(i/n,(j+1)/n);triN(v,A,B,C,[0,0,1]);triN(v,A,C,D,[0,0,1])}return twoSide(v)}
const HULLS={};
function hullMesh(key,o){let H=HULLS[key];if(!H){const deckDrop=o.dd!=null?o.dd:o.d*.22;H=HULLS[key]={full:mkMesh(hullGeo(o,[[0,1]])),band:mkMesh(hullGeo(o,[[0,.2],[.8,1]])),deck:mkMesh(deckGeo(o,deckDrop)),F:hullFns(o),o,dd:deckDrop}}return H}
let SAILM=null;const sailM=()=>SAILM||(SAILM={sq:mkMesh(sailGeo(false)),tri:mkMesh(sailGeo(true))});
// ---- the eight navies. Each: hull shape, colours, and what sits on deck
const NAVY={
 romans:{name:'trireme',h:{b:.12,d:.075,sb:.05,ss:.17,sp:3,pw:2.2,fl:.8,kr:.25},wood:'#5a3a22',band:'k',trim:'#b8862e',sail:'#efe3c4',stripe:'k',oars:9,ram:'#b08a3c',eye:1,aplustre:1,mast:[.02],emblem:'eagle'},
 britons:{name:'oak ship',h:{b:.16,d:.1,sb:.13,ss:.11,sp:2.5,pw:2,fl:.55,kr:.35,bb:.1,bs:.1},wood:'#7a5532',band:'#3a2a1c',trim:'k',sail:'#6e4a2a',stripe:null,oars:0,posts:1,mast:[0],emblem:'triskele',shields:'k'},
 mongols:{name:'war junk',h:{b:.17,d:.1,sb:.06,ss:.15,sp:2,pw:3,fl:.4,kr:.2,bb:.5,bs:.72},wood:'#4a1e16',band:'k',trim:'#c9a23a',sail:'#b5642a',stripe:null,battens:1,oars:0,eye:1,mast:[.16,-.12],castle:'junk',emblem:'tug'},
 egyptians:{name:'Nile ship',h:{b:.1,d:.05,sb:.3,ss:.34,sp:2.4,pw:1.8,fl:.8,kr:.85},wood:'#c9a35c',band:'k',trim:'#2a63b8',sail:'#f3eee0',stripe:'k',twoYards:1,oars:6,papyrus:1,mast:[.04],steer:2,emblem:'sun'},
 franks:{name:'cog',h:{b:.19,d:.13,sb:.08,ss:.07,sp:2,pw:2.6,fl:.5,kr:.3,bb:.35,bs:.6},wood:'#6a4426',band:'k',trim:'#e6c34a',sail:'k',stripe:null,oars:0,castle:'cog',mast:[.02],emblem:'cross'},
 norse:{name:'longship',h:{b:.11,d:.07,sb:.26,ss:.24,sp:4,pw:2,fl:.85,kr:.7},wood:'#4a3220',band:'#2a1c12',trim:'k',sail:'#f1e6d0',stripe:'kstripes',oars:8,dragon:1,shields:'mix',mast:[.0],emblem:null},
 japanese:{name:'atakebune',h:{b:.18,d:.1,sb:.07,ss:.05,sp:2,pw:3.2,fl:.4,kr:.2,bb:.45,bs:.55},wood:'#3a2a22',band:'k',trim:'#d8b34a',sail:'#ddd0aa',stripe:null,matstripes:1,oars:7,castle:'yagura',mast:[.18],emblem:'mon',nobori:1},
 persians:{name:'dhow',h:{b:.13,d:.09,sb:.12,ss:.16,sp:2,pw:1.6,fl:.75,kr:.4,bs:.35},wood:'#7d4a24',band:'#1f8a96',trim:'k',sail:'#efe5cf',stripe:'kedge',oars:0,lateen:1,mast:[.12],emblem:null,sternhouse:1},
 barbarians:{name:'raider',h:{b:.11,d:.07,sb:.15,ss:.13,sp:3,pw:2,fl:.85,kr:.5},wood:'#3a2c20',band:'#1e1610',trim:'#8a7a60',sail:'#2a2522',stripe:null,oars:6,mast:[0],emblem:'skull'}};
const NAVY_DEF=NAVY.barbarians;
// draw one ship. kind: 'war' (warship), 'scout' (scout ship) or 'boat' (troops being ferried). Returns the deck point, for the rider
function drawCivShip(u,a,t,kind,sink){sink=sink||0;const k=S.kingdoms[u.owner]||{},St=NAVY[k.civ]||NAVY_DEF,kc=hex(k.color||'#888'),C=s=>s=='k'?kc:hex(s);
 const K=kind=='war'?1.4:kind=='scout'?1.08:kind=='merchant'?1.15:.86,ry=sink?a.hd:unitHeading(u,a,t);
 const x=a.x,z=a.z,[gx,gz]=waveG(x,z,t),Fx=Math.sin(ry),Fz=Math.cos(ry),Rx=Math.cos(ry),Rz=-Math.sin(ry);
 const pitch=-Math.atan((gx*Fx+gz*Fz)*K*1.6)+Math.sin(t*1.3+u.id)*.015+sink*sink*.55,roll=Math.atan((gx*Rx+gz*Rz)*1.6)+Math.sin(t*1.05+u.id*1.7)*.035+(a.spd||0)*.03+sink*(a.side||1)*1.25;   // a sinking ship lists over and goes down by the bow
 const H=hullMesh(St.name+kind,kind=='boat'?Object.assign({},St.h,{sb:St.h.sb*.6,ss:St.h.ss*.6,bb:(St.h.bb||0)*.6,bs:(St.h.bs||0)*.6}):St.h),o=H.o,F=H.F;
 const y=HW+waveH(x,z,t)+o.d*.45*K-sink*sink*.75*K;
 const B=mmul(TRS(x,y,z,K,K,K,ry),mmul(rotX(pitch),TRS(0,0,0,1,1,1,0,roll)));
 const D=(m,col,lx,ly,lz,sx,sy,sz,lry,lrz,em)=>draw(m,col,mmul(B,TRS(lx,ly,lz,sx,sy,sz,lry||0,lrz||0)),em||0);
 const SEG=(p,q,d,col,em)=>draw(M.cyl,col,mmul(B,segMat(p,q,d)),em||0);
 const wood=hex(St.wood),dark=mix(wood,[0,0,0],.4),deckC=mix(wood,[1,.9,.7],.25),rope=hex('#3a2c1c');
 draw(H.full,wood,B,0);draw(H.band,C(St.band),mmul(B,TRS(0,.002,0,1.04,1,1.006)),.04);draw(H.deck,deckC,mmul(B,TRS(0,0,0,1,1,1)),0);
 for(const f of[-.55,-.1,.35])for(const s of[-1,1])D(M.box,C(St.trim),s*F.hw(f)*1.01,F.sh(f)-.012,f*.5,.012,.012,.06,0,0,.15);   // trim studs along the gunwale
 const deckY=f=>F.sh(f)-H.dd;
 // oars: they sweep when the ship is under way and rest on the water when it isn't
 const nO=sink>.2?0:kind=='war'?St.oars:kind=='boat'?2:kind=='merchant'?0:Math.floor((St.oars||0)/2);
 for(let i=0;i<nO;i++){const f=nO==1?0:-.45+.9*i/(nO-1),zz=f*.5*.8,w=F.hw(f*.8),sw=(a.spd||0)>.05?Math.sin(t*6+i*.15)*.07:Math.sin(t*1.2+i)*.012,dip=(a.spd||0)>.05?Math.cos(t*6+i*.15)*.03:0;
  for(const s of[-1,1])SEG([s*w,F.sh(f*.8)-.01,zz],[s*(w+.2),-o.d*.45-.01+dip,zz-.05+sw],.012,hex('#b99a6a'))}
 // masts and sails
 const masts=kind=='boat'?[]:kind=='scout'||kind=='merchant'?[St.mast[0]]:St.mast;let top=deckY(0)+.1;
 masts.forEach((mz,mi)=>{const mh=(St.lateen?.62:.72)*(mi?0.8:1)*(kind=='scout'?.9:1),y0=deckY(mz*2);SEG([0,y0,mz],[0,y0+mh,mz],.03,dark);top=Math.max(top,y0+mh);
  const bel=(.75+.25*Math.sin(t*1.4+u.id+mi))*(.8+.5*(a.spd||0)),sailC=C(St.sail);
  if(St.lateen){SEG([0,y0+mh*1.02,mz-.33],[0,y0+.1,mz+.34],.016,dark);   // the long raked yard of a lateen rig
   draw(sailM().tri,sailC,mmul(B,TRS(0,y0+.12,mz-.3,.62,.86*mh,bel,-Math.PI/2)),.06);
   if(St.stripe=='kedge')SEG([0,y0+.13,mz+.3],[0,y0+mh*.95,mz-.3],.02,kc,.2);return}
  const sw=(St.twoYards?.62:.5)*(mi?.8:1),sh=mh*(St.twoYards?.62:.6),sy0=y0+mh*.3;
  SEG([-sw/2-.02,sy0+sh,mz+.01],[sw/2+.02,sy0+sh,mz+.01],.016,dark);if(St.twoYards)SEG([-sw/2-.04,sy0,mz+.01],[sw/2+.04,sy0,mz+.01],.016,dark);
  draw(sailM().sq,sailC,mmul(B,TRS(0,sy0,mz+.02,sw,sh,bel)),.06);
  const sail=(fx,fy,s2,col,em)=>{const bz=Math.sin(Math.PI*(fx+.5))*Math.sin(Math.PI*fy)*.22*bel;D(M.box,col,fx*sw,sy0+fy*sh-s2[1]/2,mz+.03+bz,s2[0],s2[1],.006,0,0,em||.12)};
  if(St.stripe=='k')sail(0,.5,[sw*.22,sh*.98],kc);
  if(St.stripe=='kstripes')for(const q of[-.3,0,.3])sail(q,.5,[sw*.15,sh*.98],kc);
  if(St.battens)for(let b=1;b<6;b++)D(M.box,hex('#2a1a10'),0,sy0+sh*b/6,mz+.03+Math.sin(Math.PI*b/6)*.2*bel,sw*1.02,.012,.01);
  if(St.matstripes)for(let b=1;b<5;b++)sail(0,b/5,[sw*.98,.008],hex('#9a8a68'),0);
  if(mi==0&&kind!='boat'){const em=St.emblem;
   if(em=='eagle'){sail(0,.62,[.12,.05],hex('#e8c547'),.3);sail(-.09,.66,[.08,.02],hex('#e8c547'),.3);sail(.09,.66,[.08,.02],hex('#e8c547'),.3)}
   if(em=='triskele')for(let r=0;r<3;r++){const an=r*2.094+.3;sail(Math.cos(an)*.12,.55+Math.sin(an)*.14,[.07,.07],kc,.25)}
   if(em=='sun'){sail(0,.62,[.1,.1],hex('#e8b830'),.35);sail(-.14,.62,[.12,.025],hex('#2a63b8'),.1);sail(.14,.62,[.12,.025],hex('#2a63b8'),.1)}
   if(em=='cross'){sail(0,.5,[sw*.14,sh*.9],hex('#f4efe4'),.2);sail(0,.6,[sw*.85,sh*.12],hex('#f4efe4'),.2)}
   if(em=='mon')sail(0,.55,[.18,.18],kc,.25);
   if(em=='skull'){sail(0,.6,[.12,.1],hex('#e8e2d0'),.2);sail(0,.42,[.16,.03],hex('#e8e2d0'),.2)}}
  // a pennant in the kingdom's colours at the masthead, streaming in the wind
  D(M.box,kc,0,y0+mh-.02,mz-.07,.008,.06,.14,Math.sin(t*3.2+u.id)*.25,0,.2)});
 // rigging: stays from the masthead to bow and stern
 if(masts.length){const m0=masts[0],y0=deckY(m0*2),mh=(St.lateen?.62:.72)*(kind=='scout'?.9:1);SEG([0,y0+mh,m0],[0,F.sh(.95),.47],.006,rope);SEG([0,y0+mh,m0],[0,F.sh(-.95),-.47],.006,rope);
  for(const s of[-1,1])SEG([0,y0+mh*.9,m0],[s*F.hw(m0*2),F.sh(m0*2),m0-.04],.005,rope)}
 // what makes each navy its own
 if(St.ram)D(M.cone,hex(St.ram),0,-o.d*.35,.5,.05,.12,.05,0,-Math.PI/2,.25);
 if(St.eye&&kind!='boat')for(const s of[-1,1]){D(M.sph,hex('#f4f0e6'),s*F.hw(.82)*1.02,F.sh(.82)-.03,.41,.012,.03,.04,0,0,.2);D(M.sph,hex('#111'),s*F.hw(.82)*1.04,F.sh(.82)-.03,.415,.008,.016,.02)}
 if(St.aplustre){let p=[0,F.sh(-1)-.01,-.5];for(let i=1;i<=5;i++){const an=i/5*2.4,q=[0,F.sh(-1)+Math.sin(an)*.09,-.5-.02+Math.cos(an)*.06-.06];SEG(p,q,.018,C(St.trim),.15);p=q}}
 if(St.posts){SEG([0,F.sh(1)-.02,.49],[0,F.sh(1)+.08,.53],.025,wood);SEG([0,F.sh(-1)-.02,-.49],[0,F.sh(-1)+.07,-.52],.025,wood);D(M.sph,C(St.trim),0,F.sh(1)+.09,.535,.04,.04,.04,0,0,.2)}
 if(St.papyrus)for(const e of[1,-1]){const tip=[0,F.sh(e)+.0,e*.5];SEG([0,F.sh(e*.9)-.01,e*.45],tip,.025,hex('#b88a3c'));
  D(M.cone,hex('#5a9a4a'),0,tip[1]+.07,tip[2],.07,.07,.07,0,Math.PI,.1);D(M.sph,hex('#e8c547'),0,tip[1]+.075,tip[2],.03,.015,.03,0,0,.3)}
 if(St.steer&&kind!='boat')for(const s of[-1,1])SEG([s*.03,F.sh(-.85)+.04,-.42],[s*.12,-o.d*.4,-.56],.016,hex('#8a6a3a'));
 if(St.dragon){   // a carved dragon rises from the prow, a curled tail from the stern
  let p=[0,F.sh(.97),.485];const neck=[[0,.06,.03],[0,.07,.035],[0,.05,.04],[0,.02,.045]];for(const d of neck){const q=[p[0]+d[0],p[1]+d[1]*(kind=='boat'?.7:1),p[2]+d[2]];SEG(p,q,.028,wood);p=q}
  D(M.box,wood,0,p[1]-.02,p[2]+.025,.04,.04,.07);D(M.box,hex('#b8322a'),0,p[1]-.03,p[2]+.065,.012,.006,.03,0,0,.3);
  for(const s of[-1,1]){D(M.sph,hex('#ffd24a'),s*.022,p[1]+.005,p[2]+.03,.012,.012,.012,0,0,.9);D(M.cone,wood,s*.012,p[1]+.015,p[2]-.01,.015,.04,.015,0,-.4)}
  let r=[0,F.sh(-.97),-.485];for(let i=0;i<4;i++){const an=i*.7,q=[0,r[1]+Math.cos(an)*.035,r[2]-Math.sin(an)*.03-.01];SEG(r,q,.024,wood);r=q}}
 if(St.shields&&kind!='boat'){const n=kind=='war'?7:5;for(let i=0;i<n;i++){const f=-.55+1.1*i/(n-1);for(const s of[-1,1]){const col=St.shields=='mix'?(i%2?kc:hex(i%4==0?'#e8c547':'#f1e6d0')):kc;
   D(M.cyl,col,s*(F.hw(f)+.004),F.sh(f)-.02,f*.5,.06,.012,.06,s>0?Math.PI/2:-Math.PI/2,Math.PI/2,.12);D(M.sph,hex('#9aa2aa'),s*(F.hw(f)+.014),F.sh(f)-.02,f*.5,.018,.018,.018,0,0,.3)}}}
 if(sink>0){gl.enable(gl.BLEND);gl.depthMask(false);   // bubbles and broken planks round a sinking ship
  for(let i=0;i<10;i++){const an=i*2.4+u.id,r=.18+.3*hash1(i+u.id),ph=(t*1.3+i*.37)%1;gl.uniform1f(U.uA,.6*(1-ph)*Math.min(1,sink*3));
   draw(M.sph,[.92,.97,1],TRS(x+Math.cos(an)*r,HW+waveH(x,z,t)+ph*.12,z+Math.sin(an)*r,.04+.03*ph,.04+.03*ph,.04+.03*ph),.5)}
  gl.uniform1f(U.uA,1);gl.depthMask(true);gl.disable(gl.BLEND);
  for(let i=0;i<5;i++){const an=i*1.3+u.id*.7,r=.25+sink*.5*hash1(i*3+u.id),px=x+Math.cos(an)*r,pz=z+Math.sin(an)*r;draw(M.box,wood,TRS(px,HW+waveH(px,pz,t)-.005,pz,.16,.02,.04,an+t*.2))}}
 if(St.castle=='cog'&&kind=='war'){for(const[cz,cl,ch]of[[.36,.2,.1],[-.34,.26,.14]]){const yb=deckY(cz*2);D(M.box,C(St.wood),0,yb,cz,F.hw(cz*2)*2*.95,ch,cl);D(M.box,kc,0,yb+ch,cz,F.hw(cz*2)*2*.97,.02,cl*1.02,0,0,.15);
   for(let i=0;i<4;i++)for(const s of[-1,1])D(M.box,C(St.wood),s*F.hw(cz*2)*.9,yb+ch+.02,cz-cl/2+cl*(i+.5)/4,.025,.035,.03)}}
 if(St.castle=='junk'&&kind=='war'){const yb=deckY(-.7);D(M.box,hex('#6a2a1e'),0,yb,-.36,.26,.12,.22);D(M.gable,hex('#2a2a2a'),0,yb+.12,-.36,.3,.08,.26,Math.PI/2);
   SEG([0,yb+.1,-.47],[0,yb+.5,-.5],.012,dark);for(let i=0;i<5;i++)D(M.box,hex('#1a1a1a'),Math.sin(t*2+i)*.01,yb+.47-i*.025,-.5,.012,.03,.012);D(M.box,kc,0,yb+.42,-.53,.008,.08,.06,Math.sin(t*3)*.3,0,.2)}
 if(St.castle=='yagura'&&kind=='war'){const yb=deckY(0);D(M.box,hex('#1e1a18'),0,yb,-.02,F.hw(0)*1.8,.16,.62);D(M.box,hex('#efe8dc'),0,yb+.16,-.02,F.hw(0)*1.5,.1,.5);
   D(M.gable,hex('#3a3c40'),0,yb+.26,-.02,F.hw(0)*1.9,.07,.56,0);D(M.box,hex('#efe8dc'),0,yb+.31,-.1,.16,.08,.16);D(M.gable,hex('#3a3c40'),0,yb+.39,-.1,.24,.06,.22,0);
   D(M.box,hex('#d8b34a'),0,yb+.45,-.1,.02,.02,.2,0,0,.4)}
 if(St.nobori&&kind=='war')for(let i=0;i<3;i++)for(const s of[-1,1]){const f=-.5+i*.5,bx=s*F.hw(f)*.9,by=deckY(f);SEG([bx,by,f*.5],[bx,by+.36,f*.5],.008,dark);D(M.box,kc,bx,by+.18,f*.5-.03,.006,.17,.05,0,0,.2)}
 if(St.sternhouse&&kind!='boat'){const yb=deckY(-.75);D(M.box,hex('#e8dcc4'),0,yb,-.37,.18,.09,.14);D(M.box,hex('#1f8a96'),0,yb+.09,-.37,.2,.015,.16,0,0,.15);for(const s of[-1,1])D(M.box,hex('#e8c547'),s*.09,yb+.03,-.37,.004,.04,.1,0,0,.2)}
 if(kind=='merchant'){   // a trader: crates, barrels and bales of cloth on deck
  const goods=[[-.06,.2,'#8a6a3e','box'],[.06,.22,'#7a5a30','box'],[-.05,-.18,'#6e4a28','bar'],[.06,-.2,'#6e4a28','bar'],[0,.32,kc,'bale'],[0,-.3,'#d9c79a','bale']];
  for(const[gx2,gz2,col,kd]of goods){const dy=deckY(gz2*2);if(kd=='box')D(M.box,hex(col),gx2,dy,gz2,.075,.07,.075,gz2*3);else if(kd=='bar')D(M.cyl,hex(col),gx2,dy,gz2,.06,.08,.06,0,0,.02);else D(M.sph,Array.isArray(col)?col:hex(col),gx2,dy+.03,gz2,.1,.06,.08,0,0,.06)}}
 // troops aboard stand on deck: a little crew in the kingdom's colours
 if(kind=='war'&&(u.cargo||[]).length){const spots=St.castle=='yagura'?[[-.05,.39],[.06,.33],[0,.45]]:St.castle=='cog'?[[-.06,.12],[.07,.0],[-.03,-.12]]:[[-.05,.2],[.06,.02],[-.04,-.16]];
  u.cargo.forEach((c,i)=>{const[sx,sz]=spots[i%3],dy=deckY(sz*2),bob=Math.sin(t*2+i*1.3)*.004,skin=hex('#e8c4a0'),steel=hex('#9aa4ae');
   D(M.cyl,kc,sx,dy+bob,sz,.07,.11,.07,0,0,.08);D(M.sph,skin,sx,dy+.15+bob,sz,.065,.065,.065);D(M.sph,steel,sx,dy+.175+bob,sz,.07,.045,.07,0,0,.15);
   const wep=c.type=='archer'?hex('#7a5530'):steel;SEG([sx+.045,dy+.02,sz],[sx+.045,dy+(c.type=='archer'?.2:.3),sz+.02],c.type=='archer'?.012:.01,wep,.1);
   if(c.type!='archer')D(M.cyl,mix(kc,[1,1,1],.25),sx-.05,dy+.06+bob,sz,.075,.012,.075,Math.PI/2,Math.PI/2,.1)})}
 // foam: a bow wave when sailing, lapping water when at rest
 const bowx=x+Fx*.48*K,bowz=z+Fz*.48*K;
 if((a.spd||0)>.1){gl.enable(gl.BLEND);gl.depthMask(false);for(const s of[-1,1]){gl.uniform1f(U.uA,.6*a.spd);draw(M.sph,[.95,.98,1],TRS(bowx+Rx*s*.06*K,HW+waveH(bowx,bowz,t)+.02,bowz+Rz*s*.06*K,.12*K,.03,.2*K,ry+s*.5),.5)}
  gl.uniform1f(U.uA,1);gl.depthMask(true);gl.disable(gl.BLEND)}
 else if(!sink)foamRing(x,z,t,.3*K,8,u.id);
 return[x,y+top*K,z,y+deckY(0)*K]}
function drawShipU(u,a,t,kind){const r=drawCivShip(u,a,t,kind);if(u.burn)drawFire(r[0],r[3],r[2],t,u.id,kind=='war'?1:.75);if(OPT.hp!='damaged'||u.hp<u.maxhp)hpBar(r[0],r[1]+.15,r[2],u.hp/u.maxhp,.5,u.id);return[r[0],r[1],r[2]]}
// an Ironling far from the camera: its full model is baked once per look (type, kingdom, weapons, rank...) into one
// shape, then drawn with a single call - the same picture for a fraction of the cost. Only its walk cycle is lost.
const FARC=new Map();
function farKey(u,col){return[S.seed,u.type,u.owner,col.map(v=>v.toFixed(2)).join(','),u.wt||0,u.rank||0,u.at||0,u.relic||'',u.weak?1:0,u.hp<u.maxhp*.34?1:0].join('|')}
function drawFar(u,a,t,col){const key=farKey(u,col);let e=FARC.get(key);
 if(!e){FARCAP=[];let top=null;try{window.__farBake=true;top=drawBlob(u,a,t)}finally{window.__farBake=false}const items=FARCAP;FARCAP=null;
  if(!items.length)return top;const v=bake(items),b=gl.createBuffer();gl.bindBuffer(gl.ARRAY_BUFFER,b);gl.bufferData(gl.ARRAY_BUFFER,new Float32Array(v),gl.STATIC_DRAW);
  e={b,n:v.length/9,x0:a.x,z0:a.z,ry0:a.hd!=null?a.hd:0,top:top?top[1]:HL+.8};FARC.set(key,e);
  if(FARC.size>160){const k0=FARC.keys().next().value;freeBaked(FARC.get(k0));FARC.delete(k0)}}
 else{FARC.delete(key);FARC.set(key,e)}   // most recently used stays
 const ry=unitHeading(u,a,t),d=ry-e.ry0,c=Math.cos(d),sn=Math.sin(d),ox=e.x0,oz=e.z0;
 // move the baked shape from where it was made to where the Ironling is now, turned to face its way
 const M4=new Float32Array([c,0,-sn,0, 0,1,0,0, sn,0,c,0, a.x-(c*ox+sn*oz),0,a.z-(-sn*ox+c*oz),1]);
 gl.bindBuffer(gl.ARRAY_BUFFER,e.b);gl.vertexAttribPointer(A.P,3,gl.FLOAT,false,36,0);gl.enableVertexAttribArray(A.P);
 gl.vertexAttribPointer(A.N,3,gl.FLOAT,false,36,12);gl.enableVertexAttribArray(A.N);gl.vertexAttribPointer(A.C,3,gl.FLOAT,false,36,24);gl.enableVertexAttribArray(A.C);
 gl.uniformMatrix4fv(U.uM,false,M4);gl.uniform1f(U.uEm,0);gl.uniform1f(U.uWave,0);gl.drawArrays(gl.TRIANGLES,0,e.n);
 if(OPT.hp!='damaged'||u.hp<u.maxhp)hpBar(a.x,e.top+.32,a.z,u.hp/u.maxhp,.5,u.id);
 return[a.x,e.top,a.z]}
function drawBlob(u,a,t){if(u.type=='dragon')return drawBlobLegacy(u,a,t);if(u.type=='warship')return drawShipU(u,a,t,'war');if(u.type=='scout_ship')return drawShipU(u,a,t,'scout');if(u.type=='merchant')return drawShipU(u,a,t,'merchant');if(UNDEAD[u.type])return drawUndead(u,a,t);if(u.type=='kraken')return drawKraken(u,a,t);
 const k=S.kingdoms[u.owner];let col=hex(k.color);
 if(S.me&&S.me.my_turn&&u.owner==S.me.idx){const inf=S.me.units[u.id];if(inf&&!inf.moves.length&&!inf.attacks.length&&!inf.capture&&!(inf.heals||[]).length)col=mix(col,[0,0,0],.45)}
 const T=u.type,mounted=T=='horseman'||T=='horse_archer'||T=='paladin',chariot=T=='chariot';
 const E=window.__eye,far=E?Math.hypot(E[0]-a.x,E[1],E[2]-a.z):0;
 if(far>19&&!u.afloat&&!window.__farBake&&!(S.egg&&S.egg.carrier==u.id))return drawFar(u,a,t,col);
 let x=a.x,z=a.z,g=(S.terrain[Math.floor(z)]&&S.terrain[Math.floor(z)][Math.floor(x)]=='~'?HW:HL);
 const ry=unitHeading(u,a,performance.now()/1000);const fx=Math.sin(ry),fz=Math.cos(ry),rx=Math.cos(ry),rz=-Math.sin(ry); // face where it's going
 const steel=hex('#c9d1d8'),dsteel=hex('#8d969f'),wood=hex('#7a4a22'),gold=hex('#e8c547'),leather=hex('#5b3a1e'),boot=hex('#3a2a1e');
 const skin=hex(SKIN[(u.id*7+u.owner)%SKIN.length]);
 const blade=hex(['#a0703c','#8f8a80','#7c838b','#e3ebf2'][u.wt||0]),bladeEm=[0,.05,.15,.45][u.wt||0];   // wooden, stone, iron, steel
 if(u.afloat){const r=drawCivShip(u,a,t,'boat');g=r[3]+.004}
 if(mounted)g=drawHorse(x,z,g,ry,rx,rz,fx,fz,col,t,u.id,T=='paladin'?{K:1.08,caparison:col,coat:['#e9e4da','#8a8278']}:T=='horse_archer'?{K:.95,fur:true}:{});
 if(chariot){const cx=x-rx*.17,cz=z-rz*.17;drawHorse(x+rx*.2,z+rz*.2,g,ry,rx,rz,fx,fz,col,t,u.id,{K:.72});
  const Q=(s,f)=>[cx+rx*s+fx*f,cz+rz*s+fz*f];
  for(const f of[-.17,.17]){const[wx,wz]=Q(0,f);draw(M.cyl,hex('#6b4423'),TRS(wx,g+.15,wz,.3,.025,.3,ry+Math.PI/2,Math.PI/2));draw(M.cyl,gold,TRS(wx,g+.15,wz,.08,.04,.08,ry+Math.PI/2,Math.PI/2),.3);
   for(let i=0;i<3;i++){const an=i/3*Math.PI;const[px,pz]=Q(0,f*1.05);draw(M.box,hex('#4a2f18'),TRS(px,g+.15,pz,.014,.14,.014,ry,an));draw(M.box,hex('#4a2f18'),TRS(px,g+.15,pz,.014,.14,.014,ry,an+Math.PI))}}
  {const[px,pz]=Q(0,0);draw(M.box,col,TRS(px,g+.15,pz,.28,.035,.32,ry),.1);const[p1x,p1z]=Q(.13,0);draw(M.box,wood,TRS(p1x,g+.2,p1z,.3,.025,.025,ry))}
  x=cx;z=cz;g=g+.18}
 const lod=cam.dist>26||far>13;   // far from the camera: skip the tiny details so big battles stay smooth
 const S0=(mounted||chariot)?1.0:T=='hero'?1.5:1.3,breath=1+Math.sin(t*2.6+u.id)*.015;
 const P=(sr,sf)=>[x+rx*sr*S0+fx*sf*S0,z+rz*sr*S0+fz*sf*S0];          // offsets right (sr) and towards the camera (sf), scaled
 const Y=h=>g+h*S0;
 const seg=(r0,h0,r1,h1,f,w,d,c,em,mesh)=>{const[px,pz]=P(r0,f);draw(mesh||M.box,c,TRS(px,Y(h0),pz,w*S0,Math.hypot(r1-r0,h1-h0)*S0,d*S0,ry,-Math.atan2(r1-r0,h1-h0)),em||0)};
 const cyl=(r0,h0,r1,h1,f,w,c,em)=>seg(r0,h0,r1,h1,f,w,w,c,em,M.cyl);
 const ball=(sr,h,sf,a2,b,c2,c,em)=>{const[px,pz]=P(sr,sf);draw(M.sph,c,TRS(px,Y(h),pz,a2*S0,b*S0,c2*S0,ry),em||0)};
 const disc=(sr,h,sf,rad,th,c,em)=>{const[px,pz]=P(sr,sf);draw(M.cyl,c,TRS(px,Y(h),pz,rad*2*S0,th*S0,rad*2*S0,ry+Math.PI/2,Math.PI/2),em||0)};
 const sword=(rh,yh,ang,len,f,o)=>{o=o||{};const bw=o.w||.032,n=o.curve?4:1;
  seg(rh-Math.sin(ang)*(o.grip||.05),yh-Math.cos(ang)*(o.grip||.05),rh,yh,f,.024,.024,o.hilt||leather);
  if(o.tsuba)disc(rh,yh,f,.028,.01,o.guard||gold,.35);
  else seg(rh-Math.cos(ang)*.05,yh+Math.sin(ang)*.05,rh+Math.cos(ang)*.05,yh-Math.sin(ang)*.05,f,.02,.025,o.guard||gold,.25);
  let pr=rh,py=yh,an=ang;for(let i=0;i<n;i++){const L=len/n,nr=pr+Math.sin(an)*L,ny=py+Math.cos(an)*L;seg(pr,py,nr,ny,f,bw*(o.big||1),.012,o.glow||blade,o.glow?.7:bladeEm);pr=nr;py=ny;an+=o.curve||0}
  const[tx,tz]=P(pr,f);draw(M.cone,o.glow||blade,TRS(tx,Y(py),tz,bw*(o.big||1)*S0,.05*S0,.012*S0,ry,-an),o.glow?.7:bladeEm)};
 const spear=(rh,h0,h1,ang,f,c)=>{const L=h1-h0;seg(rh,h0,rh+Math.sin(ang)*L,h0+Math.cos(ang)*L,f,.018,.018,c||wood,0,M.cyl);
  const tr=rh+Math.sin(ang)*L,th=h0+Math.cos(ang)*L;const[px,pz]=P(tr,f);draw(M.cone,blade,TRS(px,Y(th),pz,.035*S0,.08*S0,.035*S0,ry,-ang),bladeEm)};
 const bow=(cr,ch,f,R,B)=>{const pts=[];for(let i=0;i<=6;i++){const an=-1.15+2.3*i/6;pts.push([cr-Math.cos(an)*B,ch+Math.sin(an)*R])}
  for(let i=0;i<6;i++)seg(pts[i][0],pts[i][1],pts[i+1][0],pts[i+1][1],f,.018,.018,wood,.1);return pts};
 const quiver=(qr,qh,qf,tilt)=>{seg(qr,qh,qr+Math.sin(tilt)*.16,qh+Math.cos(tilt)*.16,qf,.05,.05,wood,0,M.cyl);if(lod)return;
  for(const d of[-.012,0,.012]){const tr=qr+Math.sin(tilt)*.16+d,th=qh+Math.cos(tilt)*.16;seg(tr,th,tr+Math.sin(tilt)*.05,th+Math.cos(tilt)*.05,qf,.012,.012,hex('#e9e2c8'),.2);
   seg(tr+Math.sin(tilt)*.04,th+Math.cos(tilt)*.04,tr+Math.sin(tilt)*.07,th+Math.cos(tilt)*.07,qf,.03,.006,hex('#c0392b'),.2)}};
 // ---- clothing colours
 const tunic=T=='samurai'?mix(col,[0,0,0],.2):T=='monk'?hex('#6b4a2e'):col,trousers=mix(col,[0,0,0],.45);
 const plate=T=='knight'||T=='paladin';
 // shadow
 if(!mounted&&!chariot)draw(M.sph,[0,0,0],TRS(x,g+.005,z,.3*S0,.01,.22*S0,ry));
 // ---- legs and boots (riders straddle the saddle: one leg hangs down the near side)
 if(mounted){cyl(.03,.02,.07,-.13,.09,.05,trousers);ball(.07,-.15,.1,.06,.05,.08,boot)}
 else if(T=='immortal'){seg(0,.03,0,.2,0,.2,.15,mix(col,[0,0,0],.15),.05,M.cyl);for(const[h,c]of[[.06,'#e8c547'],[.12,'#2e6fbd']])seg(0,h,0,h+.02,0,.205,.155,hex(c),.2,M.cyl);
  for(const s of[-1,1])ball(s*.045,.02,.02,.06,.04,.08,boot)}
 else if(T=='monk'){seg(0,.01,0,.22,0,.22,.17,hex('#6b4a2e'),.03,M.cyl);seg(0,.005,0,.03,0,.235,.185,hex('#563a22'),.03,M.cyl)}   // the long robe
 else{const st=Math.sin(t*2+u.id)*.004;for(const s of[-1,1]){cyl(s*.047,.03,s*.05,.17+st,0,.055,T=='woad_raider'?hex('#5a6a3a'):plate?dsteel:trousers,plate?.15:0);if(!lod)ball(s*.048,.025,.015,.065,.045,.085,plate?dsteel:boot,plate?.1:0)}}
 if(T=='hero'){const cape=mix(col,[0,0,0],.3);seg(0,.37,0,.06,-.09,.28,.02,cape,.05);seg(-.13,.37,.13,.37,-.08,.03,.05,gold,.4)}   // the Hero's cape and its clasp
 // ---- body: tunic, skirt and belt; armour for some
 const torsoC=T=='woad_raider'?mix(skin,hex('#4a6fd0'),.35):plate?steel:tunic;
 if(T=='samurai'){for(let i=0;i<3;i++)seg(0,.15+i*.035,0,.18+i*.035,0,.21-i*.01,.16-i*.01,hex(i%2?'#2a1c1c':'#3a2424'),.05,M.cyl);seg(0,.155,0,.157,0,.215,.165,col,.2,M.cyl)}
 else if(T!='immortal')seg(0,.13,0,.2,0,.19,.15,T=='woad_raider'?col:plate?dsteel:tunic,plate?.12:0,M.cyl);   // skirt / kilt
 ball(0,.27,0,.2*breath,.21,.15,torsoC,plate?.25:0);
 if(T=='woad_raider'){const blue=hex('#1f3f9a');for(const[sr,h,a2]of[[-.05,.3,.6],[.05,.24,-.5]]){const[px,pz]=P(sr,.07);draw(M.box,blue,TRS(px,Y(h),pz,.07*S0,.012*S0,.01*S0,ry,a2),.15)}
  disc(0,.29,.075,.022,.006,blue,.15);seg(-.07,.36,.07,.36,.02,.015,.05,gold,.4,M.cyl)}   // woad swirls and a gold torc
 const gen=!plate&&!(S.unit_info&&S.unit_info[T]&&S.unit_info[T].unique)&&T!='builder'&&T!='monk';
 if(gen&&u.at==1)seg(0,.2,0,.34,0,.215,.165,hex('#7a5234'),.02,M.cyl);   // leather jerkin
 if(gen&&u.at==2){seg(0,.19,0,.35,0,.218,.168,hex('#8d969f'),.18,M.cyl);if(!lod)for(const h of[.23,.29])seg(0,h,0,h+.008,0,.222,.172,hex('#6d757e'),.1,M.cyl)}   // chain mail
 if(gen&&u.at>=3){seg(0,.19,0,.35,0,.22,.17,dsteel,.2,M.cyl);ball(0,.28,.02,.21,.18,.16,steel,.35);for(const s of[-1,1])ball(s*.1,.335,0,.085,.055,.085,steel,.3)}   // plate
 if(T=='legionary'&&!lod)for(const h of[.22,.27,.32])seg(0,h,0,h+.012,0,.205,.155,dsteel,.2,M.cyl);   // lorica segmentata
 if(T=='immortal')for(const[h,c]of[[.24,'#e8c547'],[.3,'#2e6fbd']])seg(0,h,0,h+.018,0,.205,.155,hex(c),.2,M.cyl);
 if(T=='samurai')for(const h of[.24,.3])seg(0,h,0,h+.012,0,.205,.155,col,.25,M.cyl);
 if(T=='berserker'){ball(0,.29,-.06,.24,.22,.1,hex('#6b4a2e'));for(const s of[-1,1])ball(s*.1,.33,-.02,.09,.06,.09,hex('#6b4a2e'))}   // bear-fur cape
 if(!lod&&!plate&&T!='woad_raider'&&T!='samurai'&&T!='berserker')seg(0,.185,0,.205,0,.205,.155,leather,0,M.cyl);   // belt
 if(plate){for(const s of[-1,1])ball(s*.1,.335,0,.09,.06,.09,steel,.3);seg(-.02,.2,.02,.2,.075,.01,.14,col,.2)}   // pauldrons and a tabard stripe
 // ---- arms: shoulder to hand. Each troop holds its weapon its own way.
 const sh=.33,ss=.095;let R=[.15,.23,.06],L=[-.15,.24,.07];
 if(T=='archer'||T=='horse_archer'||T=='chariot'){L=[-.21,.3,.05];R=[-.02,.31,.07]}
 if(T=='knight'){R=[.08,.26,.09];L=[.01,.24,.09]}
 if(T=='samurai'){R=[.1,.38,.08];L=[.04,.35,.08]}
 if(T=='berserker'){R=[.17,.4,.05];L=[-.17,.4,.05]}
 if(T=='defender'||T=='immortal'||T=='hero'){R=[.15,.25,.05];L=[-.12,.24,.12]}
 if(T=='builder'){R=[.16,.3,.08];L=[-.14,.22,.07]}
 if(T=='monk'){R=[.16,.27,.08];L=[-.06,.25,.12]}
 if(T=='horseman'||T=='paladin'){R=[.14,.24,.08];L=[-.12,.22,.1]}
 const sleeve=plate?steel:T=='woad_raider'?torsoC:tunic;
 for(const[s,h]of[[1,R],[-1,L]]){const er=(s*ss+h[0])/2+s*.03,eh=(sh+h[1])/2-.03;cyl(s*ss,sh,er,eh,h[2]*.5,.055,sleeve,plate?.25:0);cyl(er,eh,h[0],h[1],h[2],.048,T=='woad_raider'?torsoC:plate?steel:sleeve,plate?.25:0);
  ball(h[0],h[1],h[2],.045,.045,.045,plate?dsteel:skin,plate?.2:0)}
 // ---- head and face
 const hc=.44,D=.17;cyl(0,.35,0,.38,0,.06,skin);ball(0,hc,0,D,D*1.02,D*.95,skin);
 if(!lod){for(const s of[-1,1]){ball(s*.034,hc+.005,D*.42,.035,.04,.02,[1,1,1],.3);ball(s*.034,hc+.003,D*.47,.018,.022,.01,[.05,.05,.07])}
  seg(-.022,hc-.045,.022,hc-.045,D*.44,.006,.012,mix(skin,[0,0,0],.45))}   // eyes and mouth
 const[hx,hz]=P(0,0);
 if(T=='builder'){draw(M.cyl,hex('#d9b96a'),TRS(hx,Y(hc+D*.38),hz,.42*S0,.02*S0,.42*S0));draw(M.cone,hex('#d0ae5c'),TRS(hx,Y(hc+D*.38),hz,.2*S0,.12*S0,.2*S0));draw(M.cyl,col,TRS(hx,Y(hc+D*.4),hz,.21*S0,.025*S0,.21*S0),.1)}   // straw hat
 else if(T=='monk'){const robe=hex('#6b4a2e');draw(M.sph,robe,TRS(hx-fx*.035,Y(hc+D*.08),hz-fz*.035,D*1.18*S0,D*1.12*S0,D*1.08*S0,ry));
  const[bx,bz]=P(0,-D*.4);draw(M.cone,robe,TRS(bx,Y(hc+D*.5),bz,D*.7*S0,D*.6*S0,D*.7*S0))}   // the hood
 else if(T=='hero'){const hair=hex(['#2a1c12','#4a2f18','#8a5a2b','#c8a060','#1a1414'][(u.owner*3+1)%5]);draw(M.sph,hair,TRS(hx-fx*.02,Y(hc+D*.12),hz-fz*.02,D*1.06*S0,D*.9*S0,D*1.0*S0,ry));
  const[bx,bz]=P(0,-D*.25);draw(M.sph,hair,TRS(bx,Y(hc-D*.2),bz,D*.9*S0,D*.9*S0,D*.5*S0,ry))}   // the Hero goes bareheaded under a crown
 else drawHead(k.civ,T,{x:hx,z:hz,top:Y(hc+D/2),eyeY:Y(hc),ef:D*.44*S0,r:.16*S0,bw:1.42,ry,fx,fz,rx,rz,col,P:(sr,sf)=>[hx+rx*sr+fx*sf,hz+rz*sr+fz*sf]});
 if(T=='hero'){const cy=Y(hc+D*.42);draw(M.cyl,gold,TRS(hx,cy,hz,D*1.02*S0,.05*S0,D*1.02*S0),.45);for(let i=0;i<6;i++){const an=i/6*6.283+ry;draw(M.pyr,gold,TRS(hx+Math.cos(an)*D*.47*S0,cy+.045*S0,hz+Math.sin(an)*D*.47*S0,.035*S0,.07*S0,.035*S0),.5)}
  const[gx,gz]=P(0,D*.5);draw(M.sph,hex('#c0392b'),TRS(gx,cy+.025*S0,gz,.03*S0,.03*S0,.015*S0,ry),.5)}   // the Hero's circlet
 // ---- weapons and gear
 if(T=='warrior'){disc(L[0]-.02,L[1],L[2]+.05,.1,.02,hex('#6b7380'));disc(L[0]-.02,L[1],L[2]+.065,.08,.008,col,.1);ball(L[0]-.02,L[1],L[2]+.075,.04,.04,.03,steel,.3);
  sword(R[0],R[1],.15,.27,R[2])}
 if(T=='legionary'){const red=mix(col,hex('#9e1b14'),.55);seg(L[0]-.01,.07,L[0]-.01,.37,L[2]+.06,.15,.02,red,.08);
  for(const h of[.075,.36])seg(L[0]-.085,h,L[0]+.065,h,L[2]+.072,.012,.015,gold,.35);seg(L[0]-.01,.15,L[0]-.01,.28,L[2]+.072,.015,.01,gold,.35);ball(L[0]-.01,.22,L[2]+.08,.045,.045,.03,steel,.3);
  sword(R[0],R[1],.3,.17,R[2],{w:.035})}
 if(T=='woad_raider'){ball(L[0]-.02,L[1]-.02,L[2]+.05,.13,.26,.025,hex('#2e5a3a'),.05);ball(L[0]-.02,L[1]-.02,L[2]+.065,.04,.04,.02,gold,.35);sword(R[0],R[1],.35,.34,R[2],{w:.028})}
 if(T=='archer'||T=='horse_archer'||T=='chariot'){const pts=bow(L[0]+.035,L[1],L[2],.2,.07);
  seg(pts[0][0],pts[0][1],R[0],R[1],L[2],.004,.004,hex('#e8e2d0'),.4);seg(R[0],R[1],pts[6][0],pts[6][1],L[2],.004,.004,hex('#e8e2d0'),.4);
  seg(R[0],R[1],L[0]+.02,L[1],R[2],.008,.008,hex('#e9e2c8'),.2);   // the nocked arrow
  if(T=='archer')quiver(.08,.2,-.08,-.35);if(T=='horse_archer'){const[px,pz]=P(.14,-.06);draw(M.cyl,hex('#4a3a2a'),TRS(px,Y(.1),pz,.015,.5,.015,ry,-.1));draw(M.box,col,TRS(px+rx*.015,Y(.52),pz+rz*.015,.1,.06,.008,ry,-.1),.25)}}
 if(T=='defender'){seg(L[0]+.02,.05,L[0]+.02,.36,L[2]+.04,.2,.025,hex('#8a96a3'),.1);seg(L[0]+.02,.16,L[0]+.02,.25,L[2]+.055,.08,.01,col,.2);spear(R[0],.02,.62,0,R[2])}
 if(T=='knight'){sword(R[0],R[1],.25,.38,R[2],{w:.04,grip:.09});const[px,pz]=P(0,0);draw(M.sph,hex('#ffcf3a'),TRS(px,Y(hc+D*.9),pz,.06*S0,.1*S0,.06*S0),.4)}
 if(T=='horseman')spear(R[0],.0,.55,.25,R[2]);
 if(T=='monk'){seg(R[0],.0,R[0],.66,R[2],.026,.026,wood,0,M.cyl);const glow=.45+.25*Math.sin(t*2.4+u.id);   // the staff, topped with a glowing cross
  seg(R[0],.62,R[0],.78,R[2],.03,.03,hex('#f4ead0'),glow);seg(R[0]-.06,.72,R[0]+.06,.72,R[2],.03,.03,hex('#f4ead0'),glow);
  seg(0,.19,0,.215,0,.225,.175,col,.15,M.cyl);seg(.08,.19,.1,.06,.08,.03,.012,col,.15)}   // a sash in the kingdom's colour
 if(T=='builder'){seg(R[0],R[1]-.04,R[0]+.03,R[1]+.18,R[2],.022,.022,wood,0,M.cyl);seg(R[0]-.04,R[1]+.18,R[0]+.1,R[1]+.18,R[2],.05,.05,hex('#6d757e'),.15);   // hammer
  seg(-.02,.28,-.02,.29,-.1,.24,.02,hex('#c8b48a'));seg(-.1,.18,-.1,.44,-.12,.035,.035,wood,0,M.cyl);seg(.06,.18,.06,.46,-.12,.035,.035,wood,0,M.cyl);   // planks on the back
  seg(0,.12,0,.3,.07,.16,.012,hex('#a8885a'),.02)}   // apron
 if(T=='hero'){const xr=u.relic=='excalibur'?hex('#bfe6ff'):u.relic=='kusanagi'?hex('#ffe0e0'):null;sword(R[0],R[1],.25,.36,R[2],{w:.042,grip:.08,big:1.1,glow:xr});
  disc(L[0]-.02,L[1],L[2]+.06,.12,.02,u.relic=='aegis'?gold:mix(col,[0,0,0],.15),u.relic=='aegis'?.5:.1);disc(L[0]-.02,L[1],L[2]+.045,.135,.006,gold,.4);ball(L[0]-.02,L[1],L[2]+.085,.045,.045,.03,gold,.5);
  if(!u.weak){const pul=.4+.25*Math.sin(t*3+u.id);for(let i=0;i<8;i++){const an=i/8*6.283+t*.6;draw(M.box,gold,TRS(a.x+Math.cos(an)*.38,g+.02,a.z+Math.sin(an)*.38,.07,.02,.04,-an),pul)}}}
 if(T=='paladin'){spear(R[0],-.05,.7,.3,R[2],hex('#d8d0c0'));{const tr=R[0]+Math.sin(.3)*.6,th=-.05+Math.cos(.3)*.6;const[px,pz]=P(tr,R[2]);draw(M.box,col,TRS(px,Y(th),pz,.1*S0,.06*S0,.006*S0,ry,-.3),.25)}
  seg(L[0],.12,L[0],.32,L[2]+.05,.15,.015,mix(col,[1,1,1],.1),.1);{const[px,pz]=P(L[0],L[2]+.05);draw(M.cone,mix(col,[1,1,1],.1),TRS(px,Y(.12),pz,.15*S0,.1*S0,.015*S0,ry,Math.PI),.1)}
  seg(L[0],.2,L[0],.28,L[2]+.06,.025,.008,gold,.4);seg(L[0]-.04,.25,L[0]+.04,.25,L[2]+.06,.012,.008,gold,.4)}
 if(T=='berserker')for(const[s,h]of[[1,R],[-1,L]]){const ang=s*.35;seg(h[0],h[1]-.08,h[0]+Math.sin(ang)*.3,h[1]-.08+Math.cos(ang)*.3,h[2],.018,.018,wood,0,M.cyl);
  const er=h[0]+Math.sin(ang)*.24,eh=h[1]-.08+Math.cos(ang)*.24;disc(er+s*Math.cos(ang)*.05,eh-s*Math.sin(ang)*.05*s,h[2],.05,.012,blade,bladeEm)}
 if(T=='samurai'){sword(R[0],R[1],.45,.3,R[2],{curve:-.07,w:.026,tsuba:true,hilt:hex('#1a1414'),grip:.08});
  {const pts=[];for(let i=0;i<=6;i++){const an=-1.2+2.4*i/6;pts.push([-.04-Math.cos(an)*.05,.3+Math.sin(an)*(an>0?.3:.2)])}for(let i=0;i<6;i++)seg(pts[i][0],pts[i][1],pts[i+1][0],pts[i+1][1],-.1,.014,.014,hex('#1a1414'),.05)}
  {const[px,pz]=P(.08,-.09);draw(M.cyl,hex('#3a2a1a'),TRS(px,Y(.25),pz,.012,.45*S0,.012,ry));draw(M.box,col,TRS(px+rx*.045,Y(.53),pz+rz*.045,.09*S0,.16*S0,.006,ry),.2);ball(.125,.61,-.085,.04,.04,.008,[1,1,1],.3)}}
 if(T=='immortal'){seg(L[0]-.01,.04,L[0]-.01,.42,L[2]+.05,.17,.018,hex('#c9a66b'),.05);for(let i=1;i<6;i++)seg(L[0]-.095,.04+i*.063,L[0]+.075,.04+i*.063,L[2]+.062,.006,.006,hex('#8a6a3a'),.05);
  for(const o of[-.05,0,.05])seg(L[0]-.01+o,.04,L[0]-.01+o,.42,L[2]+.063,.006,.006,hex('#8a6a3a'),.05);spear(R[0],.0,.72,0,R[2]);ball(R[0],.0,R[2],.04,.04,.04,gold,.4);quiver(.08,.18,-.08,-.3)}
 // ---- health bar, ranks or the special-troop star, above the head
 const yb=Y(hc+D*.5)+.09+(T=='knight'?.07:T=='samurai'?.12:0);
 if(OPT.hp!='damaged'||u.hp<u.maxhp)hpBar(a.x,yb,a.z,u.hp/u.maxhp,.5,u.id);
 if(u.relic){const rc=hex(RELIC_COL[u.relic]||'#fff'),sp=t*2+u.id,yy=yb+.42+Math.sin(t*3)*.03;draw(M.pyr,rc,TRS(a.x,yy,a.z,.12,.1,.12,sp),.8);draw(M.pyr,rc,TRS(a.x,yy,a.z,.12,.1,.12,sp,Math.PI),.8)}
 if(T=='hero'){const cg=u.weak?hex('#b8b0a0'):gold;draw(M.cyl,cg,TRS(a.x,yb+.1,a.z,.2,.06,.2),u.weak?.1:.6);for(let i=0;i<3;i++){const o=(i-1)*.07;draw(M.pyr,cg,TRS(a.x+Math.cos(ry)*o,yb+.17,a.z-Math.sin(ry)*o,.05,.09,.05,ry),u.weak?.1:.6)}}
 else if(S.unit_info&&S.unit_info[T]&&S.unit_info[T].unique){draw(M.sph,hex('#ffcf3a'),TRS(a.x,yb+.12,a.z,.08,.08,.08),.6);draw(M.cone,hex('#ffcf3a'),TRS(a.x,yb+.16,a.z,.06,.06,.06),.6)}
 else if(u.rank==3){draw(M.cyl,hex('#ffcf3a'),TRS(a.x,yb+.1,a.z,.2,.06,.2),.55);for(let i=0;i<5;i++){const an=i/5*6.283;draw(M.pyr,hex('#ffcf3a'),TRS(a.x+Math.cos(an)*.08,yb+.16,a.z+Math.sin(an)*.08,.05,.08,.05),.55)}}
 else if(u.rank){for(let i=0;i<u.rank;i++){const o=(i-(u.rank-1)/2)*.13;draw(M.pyr,hex('#ffcf3a'),TRS(a.x+Math.cos(ry)*o,yb+.11,a.z-Math.sin(ry)*o,.09,.11,.09,ry+Math.PI/4),.55)}}
 return [a.x,Y(hc),a.z]}

// the old round Ironling, kept for the dragon
function drawBlobLegacy(u,a,t){const k=S.kingdoms[u.owner];let col=hex(k.color);
 if(S.me&&S.me.my_turn&&u.owner==S.me.idx){const inf=S.me.units[u.id];if(inf&&!inf.moves.length&&!inf.attacks.length&&!inf.capture&&!(inf.heals||[]).length)col=mix(col,[0,0,0],.45)}
 const T=u.type,dragon=T=='dragon',mounted=T=='horseman'||T=='horse_archer'||T=='paladin',chariot=T=='chariot';
 const r=dragon?.42:(mounted||chariot)?.19:T=='legionary'||T=='immortal'?.27:.26;
 const bob=Math.sin(t*3+u.id)*.03;const hover=dragon?.35+Math.sin(t*2+u.id)*.06:0;
 let x=a.x,z=a.z,base=(S.terrain[Math.floor(z)]&&S.terrain[Math.floor(z)][Math.floor(x)]=='~'?HW:HL)+hover;
 const ry=unitHeading(u,a,performance.now()/1000);const fx=Math.sin(ry),fz=Math.cos(ry),rx=Math.cos(ry),rz=-Math.sin(ry); // face where it flies
 const steel=hex('#c9d1d8'),dsteel=hex('#8d969f'),wood=hex('#7a4a22'),gold=hex('#e8c547'),leather=hex('#5b3a1e');
 if(mounted)base=drawHorse(x,z,base,ry,rx,rz,fx,fz,col,t,u.id,T=='paladin'?{K:1.08,caparison:col,coat:['#e9e4da','#8a8278']}:T=='horse_archer'?{K:.95,fur:true}:{});
 if(chariot){const g=base,cx=x-rx*.17,cz=z-rz*.17;drawHorse(x+rx*.2,z+rz*.2,g,ry,rx,rz,fx,fz,col,t,u.id,{K:.72});
  const Q=(s,f)=>[cx+rx*s+fx*f,cz+rz*s+fz*f];
  for(const f of[-.17,.17]){const[wx,wz]=Q(0,f);draw(M.cyl,hex('#6b4423'),TRS(wx,g+.15,wz,.3,.025,.3,ry+Math.PI/2,Math.PI/2));draw(M.cyl,gold,TRS(wx,g+.15,wz,.08,.04,.08,ry+Math.PI/2,Math.PI/2),.3);
   for(let i=0;i<6;i++){const an=i/6*Math.PI+t*0;const[px,pz]=Q(0,f*1.05);draw(M.box,hex('#4a2f18'),TRS(px,g+.15,pz,.014,.14,.014,ry,an));draw(M.box,hex('#4a2f18'),TRS(px,g+.15,pz,.014,.14,.014,ry,an+Math.PI))}}
  {const[px,pz]=Q(0,0);draw(M.box,col,TRS(px,g+.15,pz,.28,.035,.32,ry),.1);
   const[fx2,fz2]=Q(.12,0);draw(M.box,col,TRS(fx2,g+.15,fz2,.04,.24,.32,ry),.1);draw(M.box,gold,TRS(fx2,g+.38,fz2,.05,.03,.34,ry),.35);
   for(const f of[-.15,.15]){const[sx,sz]=Q(0,f);draw(M.box,col,TRS(sx,g+.15,sz,.26,.13,.02,ry),.1);draw(M.box,gold,TRS(sx,g+.27,sz,.27,.025,.025,ry),.35)}
   const[p1x,p1z]=Q(.13,0);draw(M.box,wood,TRS(p1x,g+.2,p1z,.3,.025,.025,ry,0))}
  x=cx;z=cz;base=g+.19}
 const sq=1+bob;
 // body shape by type: warriors are broad and squat, archers slim and tall
 const bw=T=='warrior'||T=='legionary'||T=='berserker'?2.3:T=='archer'?1.65:(mounted||chariot)?2.1:2;
 const bh=T=='warrior'||T=='legionary'?1.6:T=='archer'?2.05:T=='immortal'||T=='samurai'?1.85:(mounted||chariot)?1.6:1.7;
 const top=base+r*bh*sq,eyeY=base+r*bh*.62*sq,ef=r*bw*.41,mid=base+r*bh*.5*sq;
 if(!mounted&&!chariot)draw(M.sph,[0,0,0],TRS(x,base+.005,z,r*bw*.95,.01,r*bw*.95)); // shadow
 const side=(s,f)=>[x+rx*s*r*bw*.52+fx*r*f,z+rz*s*r*bw*.52+fz*r*f];
 const P=(sr,sf)=>[x+rx*sr+fx*sf,z+rz*sr+fz*sf];   // point offset to the right (sr) and towards the camera (sf)
 const seg=(r0,y0,r1,y1,f,w,d,c,em,mesh)=>{const[px,pz]=P(r0,f);draw(mesh||M.box,c,TRS(px,y0,pz,w,Math.hypot(r1-r0,y1-y0),d,ry,-Math.atan2(r1-r0,y1-y0)),em||0)};
 // a straight sword or a curved katana, pointed: hand at (rh,yh), blade leaning by ang (0 = straight up)
 const sword=(rh,yh,ang,len,f,o)=>{o=o||{};const bwid=o.w||.05,n=o.curve?4:1,gc=o.guard||gold;
  seg(rh-Math.sin(ang)*(o.grip||.08),yh-Math.cos(ang)*(o.grip||.08),rh,yh,f,.038,.038,o.hilt||leather);
  if(o.tsuba){const[px,pz]=P(rh,f);draw(M.cyl,gc,TRS(px,yh,pz,.09,.015,.09,ry,-ang),.35)}
  else seg(rh-Math.cos(ang)*.09,yh+Math.sin(ang)*.09,rh+Math.cos(ang)*.09,yh-Math.sin(ang)*.09,f,.035,.04,gc,.25);
  let pr=rh,py=yh,an=ang;for(let i=0;i<n;i++){const L=len/n,nr=pr+Math.sin(an)*L,ny=py+Math.cos(an)*L;seg(pr,py,nr,ny,f,bwid,.018,steel,.3);pr=nr;py=ny;an+=o.curve||0}
  const[tx,tz]=P(pr,f);draw(M.cone,steel,TRS(tx,py,tz,bwid,.075,.018,ry,-an),.3)};
 const bow=(cr,cy,f,R,B)=>{const pts=[];for(let i=0;i<=6;i++){const an=-1.15+2.3*i/6;pts.push([cr-Math.cos(an)*B,cy+Math.sin(an)*R])}
  for(let i=0;i<6;i++)seg(pts[i][0],pts[i][1],pts[i+1][0],pts[i+1][1],f,.03,.03,wood,.1);seg(pts[0][0],pts[0][1],pts[6][0],pts[6][1],f,.01,.01,hex('#e8e2d0'),.4)};
 const quiver=(qr,qf,qy,tilt)=>{const[qx,qz]=P(qr,qf);draw(M.cyl,wood,TRS(qx,qy,qz,r*.34,r*1.1,r*.34,ry,tilt));
  for(const d of[-.05,0,.05]){const[ax,az]=P(qr+r*.38+d,qf);draw(M.box,hex('#e9e2c8'),TRS(ax,qy+r*1.0,az,.02,r*.42,.02,ry,tilt),.2);
   draw(M.box,hex('#c0392b'),TRS(ax+rx*r*.14,qy+r*1.38,az+rz*r*.14,.05,r*.14,.015,ry,tilt),.2)}};
 // ---- the body
 let body=col;if(T=='samurai')body=mix(col,[0,0,0],.15);
 draw(M.sph,body,TRS(x,mid,z,r*bw,r*bh*sq,r*bw,ry));
 draw(M.sph,mix(body,[1,1,1],.45),TRS(x-rx*r*.35+fx*r*.3,base+r*bh*.76*sq,z-rz*r*.35+fz*r*.3,r*.5,r*.32,r*.5,ry),.25);
 // armour and clothing bands for some special troops
 if(T=='legionary')for(const h of[.36,.5,.64])draw(M.cyl,dsteel,TRS(x,base+r*bh*h*sq,z,r*bw*1.005,.018,r*bw*1.005,ry),.15);
 if(T=='samurai'){for(const[h,c]of[[.18,'#2a1c1c'],[.3,'#2a1c1c'],[.42,'#2a1c1c']]){draw(M.cyl,hex(c),TRS(x,base+r*bh*h*sq,z,r*bw*1.01,.05,r*bw*1.01,ry),.05);draw(M.cyl,col,TRS(x,base+r*bh*h*sq+.05,z,r*bw*1.012,.008,r*bw*1.012,ry),.2)}}
 if(T=='immortal'){for(const[h,c]of[[.28,'#e8c547'],[.44,'#2e6fbd'],[.6,'#e8c547']])draw(M.cyl,hex(c),TRS(x,base+r*bh*h*sq,z,r*bw*1.005,.03,r*bw*1.005,ry),.15)}
 if(T=='woad_raider'){const blue=hex('#2048a8');for(const[sr,h,a2]of[[-.3,.35,.6],[.32,.4,-.5],[-.05,.22,0]]){const[px,pz]=P(sr*r*bw,r*bw*.46);draw(M.box,blue,TRS(px,base+r*bh*h,pz,r*.55,.025,.02,ry,a2),.15)}
  for(const sr of[-.28,.3]){const[px,pz]=P(sr*r*bw,r*bw*.47);draw(M.cyl,blue,TRS(px,base+r*bh*.32,pz,r*.3,.01,r*.3,ry+Math.PI/2,Math.PI/2),.15)}
  draw(M.cyl,gold,TRS(x,base+r*bh*.86,z,r*bw*.62,.025,r*bw*.62,ry),.35)}   // gold torc
 if(T=='berserker'){const fur=hex('#6b4a2e');const[cx2,cz2]=P(0,-r*.5);draw(M.sph,fur,TRS(cx2,mid+r*.1,cz2,r*bw*1.05,r*bh*.95,r*.6,ry));
  for(const s2 of[-1,1]){const[px,pz]=P(s2*r*.4,r*bw*.44);draw(M.box,hex('#9b1c1c'),TRS(px,eyeY-r*.05,pz,r*.35,r*.08,.02,ry,s2*.5),.2)}}
 for(const s of[-1,1]){const ex=x+rx*s*r*.36+fx*ef,ez=z+rz*s*r*.36+fz*ef;
  draw(M.sph,[1,1,1],TRS(ex,eyeY,ez,r*.42,r*.48,r*.42),.3);draw(M.sph,[.05,.05,.07],TRS(ex+fx*r*.13,eyeY,ez+fz*r*.13,r*.22,r*.26,r*.22))}
 // headgear: special troops have their own, the rest wear their civilization's
 drawHead(k.civ,T,{x,z,top,eyeY,ef,r,bw,ry,fx,fz,rx,rz,col,P});
 // ---- weapons and gear
 if(T=='warrior'){
  {const[sx,sz]=P(-r*bw*.5,r*.45);draw(M.cyl,hex('#6b7380'),TRS(sx,base+r*.85,sz,r*1.25,.04,r*1.25,ry+Math.PI/2,Math.PI/2));
   const[s2x,s2z]=P(-r*bw*.5,r*.45+.045);draw(M.cyl,col,TRS(s2x,base+r*.85,s2z,r*1.0,.012,r*1.0,ry+Math.PI/2,Math.PI/2),.1);
   const[s3x,s3z]=P(-r*bw*.5,r*.45+.06);draw(M.sph,steel,TRS(s3x,base+r*.85,s3z,r*.28,r*.28,r*.28),.2)}
  sword(r*bw*.52,base+r*.95,.12,r*1.8,r*.15)}
 if(T=='legionary'){// the big curved scutum, with its boss and gold edging, and a short gladius
  const sr=-r*bw*.52,sf=r*.55,sy=base+r*.12,red=mix(col,hex('#9e1b14'),.55);
  for(const[o,ang]of[[-.075,.35],[0,0],[.075,-.35]]){const[px,pz]=P(sr+o*Math.cos(ry*0),sf+Math.abs(o)*-.6);draw(M.box,red,TRS(px,sy,pz,.08,r*1.55,.02,ry+ang*.5),.08)}
  {const[px,pz]=P(sr,sf+.018);draw(M.box,gold,TRS(px,sy+r*1.55-.02,pz,.24,.025,.02,ry),.35);draw(M.box,gold,TRS(px,sy,pz,.24,.025,.02,ry),.35);
   draw(M.box,gold,TRS(px,sy+r*.65,pz,.03,r*.45,.02,ry),.35);draw(M.sph,steel,TRS(px,sy+r*.75,pz,r*.3,r*.3,r*.2),.3)}
  sword(r*bw*.52,base+r*.9,.25,r*1.15,r*.2,{w:.055})}
 if(T=='woad_raider'){// a long Celtic sword and a tall oval shield
  {const[px,pz]=P(-r*bw*.52,r*.5);draw(M.sph,hex('#2e5a3a'),TRS(px,base+r*.95,pz,r*.95,r*1.7,r*.12,ry),.08);draw(M.sph,gold,TRS(px+fx*.02,base+r*.95,pz+fz*.02,r*.28,r*.28,r*.14),.35);
   draw(M.box,hex('#1b3a24'),TRS(px+fx*.03,base+r*.15,pz+fz*.03,.02,r*1.6,.02,ry),.1)}
  sword(r*bw*.55,base+r*.85,.3,r*2.3,r*.15,{w:.045})}
 if(T=='archer'){bow(-r*bw*.62,base+r*1.25*Math.sin(1.15)+r*.12,r*.25,r*1.25,r*.45);quiver(r*.3,-r*.55,base+r*.75,-.35)}
 if(T=='horseman'){const[sx,sz]=side(1,.15),L=r*3.4,a2=-.3;draw(M.cyl,hex('#7a5532'),TRS(sx,base+r*.1,sz,.03,L,.03,ry,a2));
  const tx=sx+rx*Math.sin(-a2)*L,ty=base+r*.1+Math.cos(a2)*L,tz=sz+rz*Math.sin(-a2)*L;draw(M.cone,steel,TRS(tx,ty,tz,.06,.11,.06,ry,a2),.25);
  draw(M.box,col,TRS(sx+rx*Math.sin(-a2)*L*.8,base+r*.1+Math.cos(a2)*L*.8,sz+rz*Math.sin(-a2)*L*.8,.12,.07,.01,ry,a2),.2)}
 if(T=='horse_archer'){bow(-r*bw*.62,base+r*1.25*Math.sin(1.15)+r*.1,r*.3,r*1.25,r*.5);quiver(-r*bw*.2,-r*.6,base-r*.6,.5);
  const[px,pz]=P(r*.4,-r*.3);draw(M.cyl,hex('#4a3a2a'),TRS(px,base,pz,.02,r*3.6,.02,ry,-.1));draw(M.box,col,TRS(px+rx*.02,base+r*3.3,pz+rz*.02,.13,.08,.01,ry,-.1),.25)}
 if(T=='chariot'){bow(-r*bw*.62,base+r*1.25*Math.sin(1.15)+r*.1,r*.3,r*1.3,r*.5);quiver(r*bw*.4,-r*.5,base-r*.2,-.2)}
 if(T=='knight'){draw(M.sph,hex('#ffcf3a'),TRS(x,top+r*.55,z,r*.3,r*.5,r*.3),.4);const[sx,sz]=side(1,.1);draw(M.cyl,hex('#cfd6de'),TRS(sx,base+r*.85,sz,.04,r*2.6,.04,ry,-.28))}
 if(T=='paladin'){// lance with a pennant, and a kite shield with a golden lily
  const[sx,sz]=side(1,.2),L=r*4.2,a2=-.22;draw(M.cyl,hex('#d8d0c0'),TRS(sx,base-r*.2,sz,.035,L,.035,ry,a2));
  const tx=sx+rx*Math.sin(-a2)*L,ty=base-r*.2+Math.cos(a2)*L,tz=sz+rz*Math.sin(-a2)*L;draw(M.cone,steel,TRS(tx,ty,tz,.06,.12,.06,ry,a2),.3);
  draw(M.box,col,TRS(sx+rx*Math.sin(-a2)*L*.82,base-r*.2+Math.cos(a2)*L*.82,sz+rz*Math.sin(-a2)*L*.82,.16,.09,.01,ry,a2),.25);
  const[kx,kz]=P(-r*bw*.55,r*.5);draw(M.box,mix(col,[1,1,1],.1),TRS(kx,base+r*.5,kz,r*1.05,r*1.1,.025,ry),.1);draw(M.cone,mix(col,[1,1,1],.1),TRS(kx,base+r*.5,kz,r*1.05,r*.8,.025,ry,Math.PI),.1);
  draw(M.cone,gold,TRS(kx+fx*.02,base+r*.85,kz+fz*.02,r*.28,r*.4,.02,ry),.4);draw(M.box,gold,TRS(kx+fx*.02,base+r*1.55,kz+fz*.02,r*1.05,.025,.03,ry),.35)}
 if(T=='berserker'){// two bearded axes, raised
  for(const s2 of[-1,1]){const hr=s2*r*bw*.55,hy=base+r*.7,ang=s2*.45,L=r*1.9;seg(hr,hy,hr+Math.sin(ang)*L,hy+Math.cos(ang)*L,r*.2,.035,.035,wood);
   const er=hr+Math.sin(ang)*L*.84,ey=hy+Math.cos(ang)*L*.84,ox=Math.cos(ang)*s2,oy=-Math.sin(ang)*s2;
   seg(er,ey,er+ox*r*.3,ey+oy*r*.3,r*.22,r*.22,.03,dsteel,.2);   // the socket
   const[bx,bz]=P(er+ox*r*.42,r*.22);draw(M.cyl,steel,TRS(bx,ey+oy*r*.42,bz,r*.8,.02,r*.62,ry+Math.PI/2,Math.PI/2),.3);   // the bearded blade
   const[cx3,cz3]=P(er+ox*r*.1,r*.225);draw(M.cyl,leather,TRS(cx3,ey+oy*r*.1,cz3,r*.34,.025,r*.34,ry+Math.PI/2,Math.PI/2))}}
 if(T=='samurai'){// katana in hand, a tall yumi bow and a sashimono banner on the back
  sword(r*bw*.55,base+r*.8,.55,r*2.3,r*.2,{curve:-.08,w:.04,tsuba:true,guard:gold,hilt:hex('#1a1414'),grip:.12});
  {const R=r*2.1,B=r*.35,pts=[];for(let i=0;i<=6;i++){const an=-1.2+2.4*i/6;pts.push([-r*.2-Math.cos(an)*B,base+r*1.1+Math.sin(an)*R*(an>0?1.15:.85)])}
   for(let i=0;i<6;i++)seg(pts[i][0],pts[i][1],pts[i+1][0],pts[i+1][1],-r*.6,.028,.028,hex('#1a1414'),.05)}
  {const[px,pz]=P(r*.55,-r*.55);draw(M.cyl,hex('#3a2a1a'),TRS(px,base+r,pz,.02,r*3.2,.02,ry));draw(M.box,col,TRS(px+rx*.07,base+r*2.9,pz+rz*.07,.14,.26,.01,ry),.2);
   draw(M.sph,[1,1,1],TRS(px+rx*.07+fx*.008,base+r*2.9+.13,pz+rz*.07+fz*.008,.07,.07,.01,ry),.3)}}
 if(T=='immortal'){// the tall wicker spara shield, a spear with a golden pomegranate, and a quiver
  const[px,pz]=P(-r*bw*.5,r*.55);draw(M.box,hex('#c9a66b'),TRS(px,base+r*.08,pz,r*1.25,r*2.1,.025,ry),.05);
  for(let i=1;i<6;i++)draw(M.box,hex('#8a6a3a'),TRS(px+fx*.015,base+r*.08+i*r*.35,pz+fz*.015,r*1.25,.012,.01,ry),.05);
  for(const o of[-.3,0,.3])draw(M.box,hex('#8a6a3a'),TRS(px+rx*o*r+fx*.016,base+r*.08,pz+rz*o*r+fz*.016,.012,r*2.1,.01,ry),.05);
  const L=r*4,a2=-.08;const[sx,sz]=side(1,.25);draw(M.cyl,wood,TRS(sx,base-r*.1,sz,.03,L,.03,ry,a2));draw(M.sph,gold,TRS(sx,base-r*.1,sz,.06,.06,.06),.4);
  const tx=sx+rx*Math.sin(-a2)*L,ty=base-r*.1+Math.cos(a2)*L,tz=sz+rz*Math.sin(-a2)*L;draw(M.cone,steel,TRS(tx,ty,tz,.05,.13,.05,ry,a2),.3);
  quiver(r*.35,-r*.6,base+r*.6,-.3)}
 if(T=='defender'){const[sx,sz]=side(-.6,.75);draw(M.box,hex('#8a96a3'),TRS(sx,base+r*.25,sz,r*1.1,r*1.3,.06,ry),.1);draw(M.box,col,TRS(sx+fx*.035,base+r*.6,sz+fz*.035,r*.35,r*.35,.03,ry),.2)}
 if(dragon){const fl=Math.sin(t*6+u.id)*.35;for(const s of[-1,1]){draw(M.box,mix(col,[0,0,0],.25),TRS(x+rx*s*r*1.6,base+r*1.1,z+rz*s*r*1.6,r*2.2,.04,r*1.1,ry,s*fl))}
  for(const s of[-1,1])draw(M.cone,hex('#ffd34d'),TRS(x+rx*s*r*.45,base+r*1.55,z+rz*s*r*.45,.1,.28,.1),.3)}
 // special troops carry a small gold star badge instead of ranks
 const yb=base+r*2.1+(T=='knight'?r*.9:T=='samurai'?r*.9:0);
 if(OPT.hp!='damaged'||u.hp<u.maxhp)hpBar(a.x,yb,a.z,u.hp/u.maxhp,dragon?.9:.5,u.id);
 if(S.unit_info&&S.unit_info[T]&&S.unit_info[T].unique){draw(M.sph,hex('#ffcf3a'),TRS(a.x,yb+.12,a.z,.09,.09,.09),.6);draw(M.cone,hex('#ffcf3a'),TRS(a.x,yb+.17,a.z,.07,.07,.07),.6)}
 else if(u.rank==3){draw(M.cyl,hex('#ffcf3a'),TRS(a.x,yb+.1,a.z,.2,.06,.2),.55);for(let i=0;i<5;i++){const an=i/5*6.283;draw(M.pyr,hex('#ffcf3a'),TRS(a.x+Math.cos(an)*.08,yb+.16,a.z+Math.sin(an)*.08,.05,.08,.05),.55)}}
 else if(u.rank){for(let i=0;i<u.rank;i++){const o=(i-(u.rank-1)/2)*.13;draw(M.pyr,hex('#ffcf3a'),TRS(a.x+Math.cos(ry)*o,yb+.11,a.z-Math.sin(ry)*o,.09,.11,.09,ry+Math.PI/4),.55)}}
 return [a.x,base+r*1.9,a.z]}

// barbarian camps: hide tents, a skull totem and a campfire
function drawGrave(c,t){const x=c.x+.5,z=c.y+.5,h=tileTop(c.x,c.y),open=!c.sealed;
 draw(M.cyl,hex('#3a3328'),TRS(x,h+.004,z,.95,.012,.95));draw(M.sph,hex('#4a3f30'),TRS(x,h-.02,z,.7,.16,.5));   // the churned mound
 for(const[dx,dz,ry2,tl]of[[-.3,-.22,.2,.15],[.28,-.25,-.15,-.2],[-.32,.22,.1,.25],[.33,.2,-.3,-.1]]){draw(M.box,hex('#8d8a82'),TRS(x+dx,h,z+dz,.13,.24,.05,ry2,tl));draw(M.sph,hex('#8d8a82'),TRS(x+dx,h+.235,z+dz,.065,.05,.025,ry2))}
 if(open){draw(M.cyl,hex('#120f0c'),TRS(x,h+.01,z,.36,.012,.24));const g=.5+.35*Math.sin(t*2.2+c.x);draw(M.cyl,hex('#7dff6a'),TRS(x,h+.02,z,.28,.006,.18),g);
  for(let i=0;i<3;i++){const ph=(t*.5+i/3)%1;draw(M.sph,hex('#9dff8a'),TRS(x+Math.sin(i*2.1+t)*.08,h+.05+ph*.5,z+Math.cos(i*1.7)*.05,.05*(1-ph),.05*(1-ph),.05*(1-ph)),.8)}   // a green wisp
  const[hx,hz]=[x+.06,z+.02];draw(M.cyl,hex('#7d9466'),TRS(hx,h,hz,.04,.16,.04,0,.3));for(let f=0;f<3;f++)draw(M.cyl,hex('#7d9466'),TRS(hx+.03+f*.012,h+.15,hz,.012,.06,.012,0,.6))}   // a hand clawing out
 else draw(M.box,hex('#6f6a60'),TRS(x,h+.02,z,.4,.05,.28));   // sealed under a stone slab
 if(c.hp<c.maxhp&&open)hpBar(x,h+.7,z,c.hp/c.maxhp,.5)}
function drawCamps(t){for(const c of S.camps||[]){if(c.grave){drawGrave(c,t);continue}const x=c.x+.5,z=c.y+.5,h=tileTop(c.x,c.y);
 draw(M.cyl,hex('#3b2f25'),TRS(x,h+.004,z,.9,.01,.9));
 for(const[dx,dz,s]of[[-.2,-.15,1],[.22,-.1,.8],[0,.24,.7]]){draw(M.cone,hex('#8a6a48'),TRS(x+dx,h,z+dz,.34*s,.36*s,.34*s));draw(M.box,hex('#2a1c12'),TRS(x+dx,h,z+dz+.12*s,.08*s,.14*s,.06*s))}
 draw(M.cyl,hex('#4a3a2a'),TRS(x+.3,h,z+.25,.04,.6,.04));draw(M.sph,hex('#efe6d2'),TRS(x+.3,h+.6,z+.25,.09,.1,.09),.2);
 for(const s of[-1,1])draw(M.cone,hex('#efe6d2'),TRS(x+.3+s*.08,h+.64,z+.25,.03,.12,.03,0,-s*.8),.2);
 const fl=.9+Math.sin(t*9+c.x)*.15+Math.sin(t*13+c.y)*.08;draw(M.cyl,hex('#3a3a3a'),TRS(x-.05,h,z+.02,.22,.04,.22));
 draw(M.cone,hex('#ff8a1a'),TRS(x-.05,h+.03,z+.02,.14,.24*fl,.14),.9);draw(M.cone,hex('#ffd34d'),TRS(x-.05,h+.03,z+.02,.08,.15*fl,.08),1);
 if(c.hp<c.maxhp)hpBar(x,h+.85,z,c.hp/c.maxhp,.5)}}
// the island quest: a treasure chest or the hill's banner
function drawQuest(t){const Q=S.quest;if(!Q||!Q.at)return;const[x0,z0]=Q.at;
 const cloud=S.fog&&S.explored&&S.explored[z0]&&S.explored[z0][x0]=='0';   // unexplored: stand it on top of the clouds
 const x=x0+.5,z=z0+.5,h=cloud?1.8:tileTop(x0,z0),g=hex('#ffcf3a');
 draw(M.cyl,g,TRS(x,h+.005,z,.86+Math.sin(t*3)*.04,.01,.86+Math.sin(t*3)*.04),.5);
 if(Q.kind=='treasure'){const b=Math.sin(t*2)*.03;draw(M.box,hex('#7a4a22'),TRS(x,h+b,z,.42,.24,.3,.4));draw(M.box,hex('#5a3418'),TRS(x,h+.24+b,z,.44,.08,.32,.4));
  draw(M.box,g,TRS(x,h+.1+b,z,.45,.04,.31,.4),.5);draw(M.box,g,TRS(x,h+.12+b,z,.08,.12,.33,.4),.6);
  for(let i=0;i<3;i++)draw(M.sph,g,TRS(x+Math.cos(t*1.5+i*2.1)*.28,h+.55+Math.sin(t*2+i)*.06,z+Math.sin(t*1.5+i*2.1)*.28,.05,.05,.05),.8)}
 else{const hc=Q.holder?hex((S.kingdoms.find(k=>k.name==Q.holder)||{}).color||'#ffcf3a'):hex('#f2efe6');
  draw(M.rock,hex('#9a9484'),TRS(x,h,z,.34,.14,.34));draw(M.cyl,hex('#4a3a2a'),TRS(x,h,z,.035,1.25,.035));
  draw(M.box,hc,TRS(x+.2,h+1.05,z,.4,.24,.02,Math.sin(t*2.2)*.2),.25);draw(M.sph,g,TRS(x,h+1.27,z,.07,.07,.07),.6)}}
function drawEgg(t,carrierTop){const e=S.egg;if(!e||e.hatched)return;let x=e.x+.5,z=e.y+.5,y=HL;
 if(carrierTop){[x,y,z]=carrierTop;y+=.25}
 const b=Math.sin(t*2.5)*.05+(e.nest_owner!=null?.15:0);const sc=e.nest_owner!=null?1.25:1;
 draw(M.sph,hex('#f5e6b8'),TRS(x,y+.05+b,z,.3*sc,.42*sc,.3*sc),.15+.15*Math.sin(t*4));
 for(const[dx,dy,dz]of[[.1,.2,.1],[-.09,.12,.11],[.02,.3,-.13],[-.1,.08,-.09]])draw(M.sph,hex('#c0392b'),TRS(x+dx*sc,y+.05+b+dy*sc,z+dz*sc,.07,.07,.07));
 if(!carrierTop){for(let i=0;i<8;i++){const a=i/8*6.283+t;draw(M.box,hex('#ffd166'),TRS(x+Math.cos(a)*.42,HL+.02,z+Math.sin(a)*.42,.08,.03,.08,a),.6)}}}

// ---------------------------------------------------------------- frame loop
let last=performance.now();
// ---------------- battle effects: lunges, arrows, sparks, smoke and damage numbers ----------------
let FX=[];const FXT=[];
function fxReset(){FX=[];for(const e of FXT)e.el.remove();FXT.length=0}
function seenAt(x,y){return !S.fog||!S.visible||(S.visible[y]&&S.visible[y][x]=='1')}
function fxText(x,y,z,txt,cls){if(FXT.length>40)return;const el=document.createElement('div');el.textContent=txt;if(cls)el.className=cls;document.getElementById('fxtext').appendChild(el);FXT.push({el,x,y,z,t0:performance.now()/1000})}
function fxDiff(A,B){const now=performance.now()/1000,old={};for(const u of A.units)old[u.id]=u;const cur={};for(const u of B.units)cur[u.id]=u;
 const near=(v,r)=>B.units.filter(o=>o.owner!==v.owner&&o.id!==v.id&&Math.max(Math.abs(o.x-v.x),Math.abs(o.y-v.y))<=r).sort((p,q)=>Math.max(Math.abs(p.x-v.x),Math.abs(p.y-v.y))-Math.max(Math.abs(q.x-v.x),Math.abs(q.y-v.y)));
 const blow=(a,v)=>{const now=performance.now()/1000;const d=Math.max(Math.abs(a.x-v.x),Math.abs(a.y-v.y));
  const civ=(S.kingdoms[a.owner]||{}).civ;if(civ&&CRY[civ])sfxAt('cry_'+civ,a.x+.5,a.y+.5,2.2);if(a.type=='kraken')sfxAt('roar',a.x+.5,a.y+.5,1.5);
  if(d<=1){const an=anim[a.id];if(an)an.lunge={dx:v.x-a.x,dz:v.y-a.y,t0:now};sfxAt('clash',v.x+.5,v.y+.5,.12)}
  else{sfxAt('arrow',v.x+.5,v.y+.5,.15);FX.push({k:'arrow',x0:a.x+.5,z0:a.y+.5,x1:v.x+.5,z1:v.y+.5,t0:now,dur:.45,naval:a.type=='warship'});const an=anim[a.id];if(an)an.aim={x:v.x+.5,z:v.y+.5,t0:now}}};
 const strike=v=>{if(done.has(v.id))return;const c=near(v,3);if(c.length)blow(c[0],v)};   // damage nobody reported (fire, a relic): best guess
 // the engine reports every attack: the Ironling that attacked lunges or shoots, and the defender hits back if it did
 const done=new Set(),zs=B.strikes||[],top=zs.reduce((m,z)=>Math.max(m,z.n),0);
 if(fxDiff.n==null||top<fxDiff.n)fxDiff.n=top;   // first look at this game: don't replay old fights
 for(const z of zs){if(z.n<=fxDiff.n)continue;
  const au=cur[z.a]||old[z.a],tu=cur[z.t]||old[z.t];
  const A={id:z.a,x:z.ax,y:z.ay,owner:au?au.owner:null,type:z.kraken?'kraken':z.naval?'warship':(au&&au.type)},T={id:z.t,x:z.tx,y:z.ty,owner:tu?tu.owner:null,type:tu&&tu.type};
  blow(A,T);done.add(z.t);
  if(z.back){setTimeout(()=>blow(T,A),350);done.add(z.a)}}
 fxDiff.n=Math.max(fxDiff.n,top);
 for(const u of B.units){const p=old[u.id];if(!p||!seenAt(u.x,u.y))continue;
  if(u.hp<p.hp){strike(u);FX.push({k:'hit',x:u.x+.5,z:u.y+.5,t0:now+.12,dur:.7});fxText(u.x+.5,.9,u.y+.5,'-'+(Math.round((p.hp-u.hp)*10)/10))}
  else if(u.hp>p.hp+.5&&u.type!=='dragon'){FX.push({k:'heal',x:u.x+.5,z:u.y+.5,t0:now,dur:1.1});fxText(u.x+.5,.9,u.y+.5,'+'+(Math.round((u.hp-p.hp)*10)/10),'heal')}}
 for(const p of A.units){if(cur[p.id]||!seenAt(p.x,p.y))continue;
  if(B.units.some(o=>(o.cargo||[]).some(c=>c.id===p.id)))continue;   // climbed aboard a warship
  if(B.fallen&&!B.fallen.includes(p.id))continue;   // it sailed or walked out of sight: nothing happened to it
  if(p.type=='warship'||p.type=='scout_ship'||p.type=='merchant'){const an=anim[p.id];SINKS.push({u:Object.assign({},p),x:an?an.x:p.x+.5,z:an?an.z:p.y+.5,hd:an&&an.hd!=null?an.hd:0,t0:now+.2,side:Math.random()<.5?-1:1});strike(p);sfxAt('sink',p.x+.5,p.y+.5,.5);continue}   // ships don't burst: they sink
  const mover=B.units.some(o=>o.owner===p.owner&&o.type===p.type&&Math.max(Math.abs(o.x-p.x),Math.abs(o.y-p.y))<=4&&!old[o.id]);if(mover)continue;
  strike(p);sfxAt('fall',p.x+.5,p.y+.5,.2);FX.push({k:'death',x:p.x+.5,z:p.y+.5,t0:now+.15,dur:1.6,sea:(p.type=='warship'||p.type=='scout_ship'||p.type=='kraken')})}
 const oc={};for(const c of A.cities)oc[c.x+','+c.y]=c.owner;
 for(const c of B.cities){const o=oc[c.x+','+c.y];if(o!==undefined&&o!==c.owner&&seenAt(c.x,c.y)){const me=S.me?S.me.idx:-1;
  if(c.owner===me){SFXV=1;sfx('cheer',1)}else if(o===me){SFXV=1;sfx('groan',1)}else sfxAt('drums',c.x+.5,c.y+.5,1);FX.push({k:'capture',x:c.x+.5,z:c.y+.5,col:c.owner==null?'#cfcfcf':S.kingdoms[c.owner].color,t0:now,dur:2.2});
  if(DEMO)cineEvent(c)}}}
function drawFx(t,VP){const keep=[];for(const f of FX){const a=(t-f.t0)/f.dur;if(a>1)continue;keep.push(f);if(a<0)continue;
  if(f.k=='hit'){const h=tileTop(Math.floor(f.x),Math.floor(f.z))+.35;draw(M.sph,hex('#ffd2a0'),TRS(f.x,h,f.z,.3*(1-a)+.05,.3*(1-a)+.05,.3*(1-a)+.05),1.2*(1-a));
   for(let i=0;i<7;i++){const an=i*2.39+f.t0*7,r=.08+a*.42;draw(M.sph,hex(i%2?'#ffb347':'#ff5a3a'),TRS(f.x+Math.cos(an)*r,h+a*.25-a*a*.5+.1,f.z+Math.sin(an)*r,.05*(1-a),.05*(1-a),.05*(1-a)),1.3)}}
  else if(f.k=='heal'){const h=tileTop(Math.floor(f.x),Math.floor(f.z));for(let i=0;i<6;i++){const an=i*1.05+t*2,r=.22;draw(M.sph,hex('#9dff8a'),TRS(f.x+Math.cos(an)*r,h+.15+a*.8+i*.04,f.z+Math.sin(an)*r,.05,.05,.05),1.2*(1-a))}}
  else if(f.k=='arrow'){const x=f.x0+(f.x1-f.x0)*a,z=f.z0+(f.z1-f.z0)*a,d=Math.hypot(f.x1-f.x0,f.z1-f.z0),h0=f.naval?HW+.4:tileTop(Math.floor(f.x0),Math.floor(f.z0))+.5,h1=tileTop(Math.floor(f.x1),Math.floor(f.z1))+.35;
   const y=h0+(h1-h0)*a+Math.sin(a*Math.PI)*d*.28;for(let i=0;i<4;i++){const b=Math.max(0,a-i*.04),xb=f.x0+(f.x1-f.x0)*b,zb=f.z0+(f.z1-f.z0)*b,yb=h0+(h1-h0)*b+Math.sin(b*Math.PI)*d*.28;
    draw(M.sph,hex(f.naval?'#3a3a3a':'#e8d7a8'),TRS(xb,yb,zb,(f.naval?.09:.045)*(1-i*.2),(f.naval?.09:.045)*(1-i*.2),(f.naval?.09:.045)*(1-i*.2)),f.naval?0:.4)}}
  else if(f.k=='death'){const h=f.sea?HW:tileTop(Math.floor(f.x),Math.floor(f.z));
   for(let i=0;i<9;i++){const an=i*.7+f.t0,r=.1+a*.35+(i%3)*.05,sz=.12+a*.3;draw(M.sph,f.sea?hex('#e8f4ff'):mix(hex('#5a5550'),hex('#a9a39a'),a),TRS(f.x+Math.cos(an)*r,h+.1+a*(.5+(i%4)*.12),f.z+Math.sin(an)*r,sz,sz,sz),f.sea?.4:0)}
   if(a<.25)draw(M.sph,hex('#ff9b4a'),TRS(f.x,h+.25,f.z,.5*(1-a*4)+.1,.5*(1-a*4)+.1,.5*(1-a*4)+.1),1.4)}
  else if(f.k=='capture'){const h=tileTop(Math.floor(f.x),Math.floor(f.z));for(let j=0;j<2;j++){const b=Math.max(0,a-j*.15),r=.3+b*2.2;
   draw(M.cyl,hex(f.col),TRS(f.x,h+.05+j*.02,f.z,r,.02,r),1.1*(1-b));draw(M.cyl,hex('#ffe08a'),TRS(f.x,h+.06+j*.02,f.z,r*.96,.021,r*.96),.6*(1-b))}
   for(let i=0;i<10;i++){const an=i*.63+t,r=.25+a*.3;draw(M.sph,hex('#ffe08a'),TRS(f.x+Math.cos(an)*r,h+a*1.6+(i%3)*.1,f.z+Math.sin(an)*r,.05,.05,.05),1.3*(1-a))}}}
 FX=keep;
 const rc=cv.getBoundingClientRect(),nowT=performance.now()/1000;for(let i=FXT.length-1;i>=0;i--){const e=FXT[i],a=(nowT-e.t0)/1.2;if(a>1){e.el.remove();FXT.splice(i,1);continue}
  const p=[e.x,tileTop(Math.floor(e.x),Math.floor(e.z))+e.y+a*.6,e.z,1],o=[0,0,0,0];for(let k=0;k<4;k++)o[k]=VP[k]*p[0]+VP[4+k]*p[1]+VP[8+k]*p[2]+VP[12+k]*p[3];
  if(o[3]<=0){e.el.style.display='none';continue}e.el.style.display='';e.el.style.left=((o[0]/o[3]+1)/2*rc.width)+'px';e.el.style.top=((1-o[1]/o[3])/2*rc.height)+'px';e.el.style.opacity=String(Math.min(1,(1-a)*2.5))}}
function lungeOff(a,t){const L=a.lunge;if(!L)return null;const g=(t-L.t0)/.38;if(g<0)return null;if(g>1){a.lunge=null;return null}const n=Math.hypot(L.dx,L.dz)||1,k=Math.sin(g*Math.PI)*.38;return[L.dx/n*k,L.dz/n*k]}

// ---------------- the cinematic director: shots, cuts and captions behind the main menu ----------------
const CINE={shot:null,capT:0,lastCap:'',lastEv:0};
const ease=x=>x<0?0:x>1?1:x*x*(3-2*x);
function hotspot(){let best=null,bs=0;const U=S.units;for(const u of U){if(UNIT_NAVAL(u))continue;let s2=0;for(const o of U)if(o.owner!==u.owner&&Math.max(Math.abs(o.x-u.x),Math.abs(o.y-u.y))<=2)s2+=Math.max(Math.abs(o.x-u.x),Math.abs(o.y-u.y))<=1?2:1;
  for(const c of S.cities)if(c.owner!==u.owner&&Math.max(Math.abs(c.x-u.x),Math.abs(c.y-u.y))<=1)s2+=2;if(s2>bs){bs=s2;best=u}}return best&&bs>=2?{x:best.x+.5,z:best.y+.5,s:bs}:null}
function UNIT_NAVAL(u){return u.type=='warship'||u.type=='scout_ship'||u.type=='kraken'}
function pickShot(t){const r=Math.random(),N=S.N,hs=hotspot(),y0=Math.random()*6.283,dir=Math.random()<.5?-1:1;
 const caps=S.cities.filter(c=>c.owner!=null),movers=S.units.filter(u=>!UNIT_NAVAL(u)&&anim[u.id]&&u.owner!==S.barb);
 if(hs&&r<.5)return{k:'battle',x:hs.x,z:hs.z,y0,ys:dir*.06,p0:.5,p1:.42,d0:10,d1:7.5,dur:8.5,t0:t};
 if(r<.68&&caps.length){const c=caps.find(c=>c.holy)||caps[Math.floor(Math.random()*caps.length)];return{k:'city',x:c.x+.5,z:c.y+.5,y0,ys:dir*.08,p0:.55,p1:.46,d0:11,d1:9,dur:7.5,t0:t}}
 if(r<.84&&movers.length){const u=movers[Math.floor(Math.random()*movers.length)];return{k:'follow',id:u.id,y0,ys:dir*.05,p0:.5,p1:.44,d0:9,d1:7.5,dur:7,t0:t}}
 const ax=N*(.2+Math.random()*.15),az=N*(.2+Math.random()*.6),bx=N-ax,bz=N*(.25+Math.random()*.5),flip=Math.random()<.5;
 return{k:'fly',x0:flip?bx:ax,z0:az,x1:flip?ax:bx,z1:bz,y0:Math.atan2((flip?ax:bx)-(flip?bx:ax),bz-az)+Math.PI,ys:.02,p0:.62,p1:.55,d0:N*.5,d1:N*.45,dur:11,t0:t}}
function cineCam(t){if(!S)return;let s2=CINE.shot;const fade=document.getElementById('cinefade');
 if(!s2||t-s2.t0>s2.dur){s2=CINE.shot=pickShot(t);fade.style.transition='none';fade.style.opacity='1';void fade.offsetWidth;fade.style.transition='opacity .9s ease';fade.style.opacity='0'}
 const a=(t-s2.t0)/s2.dur,e=ease(a);if(a>s2.dur*0+.93&&fade.style.opacity!=='1'&&s2.dur-(t-s2.t0)<.55){fade.style.transition='opacity .5s ease';fade.style.opacity='1'}
 let tx,tz;if(s2.k=='fly'){tx=s2.x0+(s2.x1-s2.x0)*e;tz=s2.z0+(s2.z1-s2.z0)*e}
 else if(s2.k=='follow'){const an=anim[s2.id];if(an){s2.x=an.x;s2.z=an.z}tx=s2.x;tz=s2.z;if(!an&&s2.x==null){CINE.shot=null;return}}
 else{tx=s2.x;tz=s2.z}
 cam.yaw=s2.y0+s2.ys*(t-s2.t0);cam.pitch=s2.p0+(s2.p1-s2.p0)*e;cam.dist=s2.d0+(s2.d1-s2.d0)*e;
 const off=window.innerWidth>820?cam.dist*.2:0;tx-=Math.cos(cam.yaw)*off;tz+=Math.sin(cam.yaw)*off;   // frame the action right of the menu
 cam.tx+=(tx-cam.tx)*(s2.k=='follow'?.06:1);cam.tz+=(tz-cam.tz)*(s2.k=='follow'?.06:1);if(t-s2.t0<.05){cam.tx=tx;cam.tz=tz}
 cineCaption(t)}
const WORLD_TITLE={continent:'The Continent',two_shores:'Two Shores',highlands:'The Highlands',king_hill:'King of the Hill',delta:'The River Delta',frozen:'The Frozen North',pangaea:'Pangaea Rising',isles:'The Isles'};
function cineEvent(c){const k=c.owner!=null&&S.kingdoms[c.owner];const zone=(S.zombie?'Zombie Siege':WORLD_TITLE[S.map_type]||'The Continent')+' · Day '+S.day;
 if(k)cineSay(zone,`${k.name} takes ${c.name}${c.capital?', a capital':''}.`);else if(S.zombie)cineSay(zone,`The dead overrun ${c.name}.`);CINE.lastEv=performance.now()/1000}
function cineSay(k,txt){const cap=document.getElementById('cinecap');document.getElementById('cinek').textContent=k;document.getElementById('cinet').textContent=txt;cap.classList.add('on');CINE.capT=performance.now()/1000}
const CINE_EV=/CAPTURED|captured|conquered|has fallen|FELL|OVERRAN|WAVE \d|KRAKEN rises|SLEW THE KRAKEN|SEALED|CTHULHU|EARTH SHAKES|WINTER|WONDER|wonder is|Holy City|HATCHED|hatched|DECLARED|rebellion|declares war|THE DEAD RISE|new GRAVE|LEGENDS AWAKEN|claimed|Idol/;
function cineClean(x){return x.replace(/\s*(?:at|near|to|from)?\s*\[\d+,\s*\d+\]/g,'').replace(/\s+([.,!;:])/g,'$1').replace(/\(\s*\)/g,'').replace(/\s{2,}/g,' ').trim()}
function cineCaption(t){if(CINE.capT&&t-CINE.capT>6){document.getElementById('cinecap').classList.remove('on');CINE.capT=0}
 if(CINE.capT||t-CINE.lastEv<8)return;CINE.lastEv=t;
 const ev=(S.events||[]).slice(-15).reverse().find(e=>CINE_EV.test(e.text)&&!/#\d/.test(e.text)&&e.text!==CINE.lastCap&&e.text.length<190);
 const zone=(S.zombie?'Zombie Siege':WORLD_TITLE[S.map_type]||'The Continent')+' · Day '+S.day;
 if(!ev){const alive=S.kingdoms.filter((k,i)=>k.alive&&i!==S.barb).length;
  cineSay(zone,S.zombie?`Wave ${S.zombie.wave}. ${S.zombie.undead} of the dead walk the island.`:`${alive} kingdoms still stand.`);CINE.lastCap='';return}
 CINE.lastCap=ev.text;cineSay(zone,cineClean(ev.text))}
// ---------------------------------------------------------------- day, night and weather (looks only)
const CB_PAL=['#E69F00','#56B4E9','#009E73','#F0E442','#0072B2','#D55E00','#CC79A7','#F5F5F5'];
function cbApply(s){if(!s||!s.kingdoms)return;s.kingdoms.forEach((k,i)=>{if(k._c==null)k._c=k.color;if(i===s.barb){k.color=k._c;return}
 k.color=OPT.cb?CB_PAL[i%CB_PAL.length]:k._c})}
const ENV={amb:[1,1,1],sun:[1,1,1],fog:[.06,.08,.11],near:1,far:1,fmax:.55,rain:0,snow:0,night:0,dayF:null,kind:'clear',tod:'day'};
const TOD={day:{amb:[1,1,1],sun:[1,1,1],fog:[.06,.08,.11]},dusk:{amb:[1,.84,.78],sun:[1.12,.74,.48],fog:[.16,.09,.08]},
 night:{amb:[.46,.56,.9],sun:[.26,.33,.58],fog:[.03,.04,.08]},dawn:{amb:[.92,.86,.88],sun:[1.06,.86,.72],fog:[.11,.09,.11]}};
function hash1(n){n=Math.sin(n*127.1+311.7)*43758.5453;return n-Math.floor(n)}
function weatherFor(day){if(!S||(S.tutorial&&!S.tutorial.scenario)||!OPT.weather)return'clear';const r=hash1((S.seed||1)*.013+Math.floor(day/3)*7.31);
 const cold=S.map_type=='frozen'||S.winter||S.season=='winter';if(cold)return r<.34?'snow':r<.44?'fog':'clear';if(S.season=='autumn')return r<.24?'rain':r<.38?'fog':r<.44?'storm':'clear';if(S.season=='summer')return r<.08?'rain':r<.12?'storm':'clear';return r<.16?'rain':r<.27?'fog':r<.31?'storm':'clear'}
function todAt(f){// one cycle every 8 days: five of daylight, then dusk, night and dawn. f is a smooth day count
 const p=((f%8)+8)%8;const K=['day','day','day','day','day','dusk','night','dawn'];const i=Math.floor(p),fr=p-i,a=TOD[K[i]],b=TOD[K[(i+1)%8]];
 const e=fr<.7?0:(fr-.7)/.3,m=(x,y)=>x.map((v,j)=>v+(y[j]-v)*e);return{amb:m(a.amb,b.amb),sun:m(a.sun,b.sun),fog:m(a.fog,b.fog),night:(K[i]=='night'?1-e:0)+(K[(i+1)%8]=='night'?e:0),name:e>.5?K[(i+1)%8]:K[i]}}
function envStep(dt,t){const d=S&&S.day!=null?S.day:0;if(ENV.dayF==null||Math.abs(ENV.dayF-d)>3)ENV.dayF=d;ENV.dayF+=(d-ENV.dayF)*Math.min(1,dt*.8);
 const on=OPT.daynight!==false&&!(S&&S.tutorial&&!S.tutorial.scenario);const T=on?todAt(ENV.dayF+.0):todAt(0);const w=weatherFor(d);ENV.kind=w;ENV.tod=T.name;
 let amb=T.amb.slice(),sun=T.sun.slice(),fog=T.fog.slice(),near=1,far=1,fmax=.55,rain=0,snow=0;
 if(w=='rain'||w=='storm'){amb=amb.map(v=>v*.84);sun=sun.map(v=>v*(w=='storm'?.5:.62));fog=fog.map((v,j)=>v*.5+[.16,.18,.21][j]*.5);near=.7;far=.85;fmax=.62;rain=w=='storm'?1:.65}
 if(w=='fog'){sun=sun.map(v=>v*.7);const lum=.25+.45*(1-T.night);fog=[.62,.65,.68].map(v=>v*lum);near=.12;far=.4;fmax=.8}
 if(w=='snow'){amb=[amb[0]*1.02,amb[1]*1.04,amb[2]*1.1];sun=sun.map(v=>v*.82);fog=fog.map((v,j)=>v*.5+[.5,.54,.6][j]*.5*(1-.6*T.night));near=.8;far=.9;fmax=.6;snow=1}
 if(w=='storm'&&Math.sin(t*1.7)*Math.sin(t*.53)>.985){amb=amb.map(v=>v*1.9);sun=sun.map(v=>v*1.7)}   // a lightning flash now and then
 const k=Math.min(1,dt*1.5),L=(o,n)=>o.map((v,j)=>v+(n[j]-v)*k),l=(o,n)=>o+(n-o)*k;
 ENV.amb=L(ENV.amb,amb);ENV.sun=L(ENV.sun,sun);ENV.fog=L(ENV.fog,fog);ENV.near=l(ENV.near,near);ENV.far=l(ENV.far,far);ENV.fmax=l(ENV.fmax,fmax);ENV.rain=l(ENV.rain,rain);ENV.snow=l(ENV.snow,snow);ENV.night=l(ENV.night,on?T.night:0)}
function envIcon(){const w=ENV.kind,n=ENV.tod;return(w=='rain'?'🌧':w=='storm'?'⛈':w=='fog'?'🌫':w=='snow'?'🌨':n=='night'?'🌙':n=='dusk'?'🌇':n=='dawn'?'🌅':'☀')}
function drawNightLights(t){if(ENV.night<.08||!S)return;const nv=ENV.night;
 for(const c of S.cities){if(S.fog&&S.explored&&S.explored[c.y]&&S.explored[c.y][c.x]=='0')continue;const h=tileTop(c.x,c.y),n=c.capital?7:4;
  for(let i=0;i<n;i++){const a=hash1(c.x*31+c.y*17+i)*6.283,r=.12+.24*hash1(i*9+c.x),fl=.75+.25*Math.sin(t*3+i*2.1+c.x);
   draw(M.box,[1,.72,.32],TRS(c.x+.5+Math.cos(a)*r,h+.16+.12*hash1(i+c.y),c.y+.5+Math.sin(a)*r,.055,.05,.055),2.2*nv*fl)}
  gl.enable(gl.BLEND);gl.depthMask(false);gl.uniform1f(U.uA,.14*nv);draw(M.sph,[1,.65,.3],TRS(c.x+.5,h+.3,c.y+.5,.75,.35,.75),1.2);gl.uniform1f(U.uA,1);gl.depthMask(true);gl.disable(gl.BLEND)}}
function drawWeather(t){const R=ENV.rain,Sn=ENV.snow;if(R<.05&&Sn<.05)return;const rad=Math.max(7,Math.min(24,cam.dist*.7)),H=Math.min(3.2,Math.max(2,cam.dist*.22)),N=Math.round((R>Sn?90:140)*Math.max(R,Sn));
 gl.enable(gl.BLEND);gl.depthMask(false);
 for(let i=0;i<N;i++){const hx=hash1(i*1.37),hz=hash1(i*2.71+5),hy=hash1(i*3.33+9);
  if(R>=Sn){gl.uniform1f(U.uA,.15*R);const y=H-((t*11+hy*H)%H),x=cam.tx+(hx*2-1)*rad,z=cam.tz+(hz*2-1)*rad;draw(M.box,[.8,.86,.95],TRS(x,y,z,.007,.16,.007,0,.12),.4)}
  else{gl.uniform1f(U.uA,.85*Sn);const y=H-((t*1.1+hy*H)%H),x=cam.tx+(hx*2-1)*rad+Math.sin(t*.8+i)*.3,z=cam.tz+(hz*2-1)*rad+Math.cos(t*.6+i)*.3;draw(M.sph,[1,1,1],TRS(x,y,z,.05,.05,.05),.9)}}
 gl.uniform1f(U.uA,1);gl.depthMask(true);gl.disable(gl.BLEND)}
// automatic graphics quality: on a device that can't keep up, step the quality down once and say so
const FPSM={n:0,sum:0,done:false};
function fpsTick(rawDt){if(FPSM.done||OPT.resManual||document.hidden||!(rawDt>0)||rawDt>.5)return;FPSM.n++;FPSM.sum+=rawDt;
 if(FPSM.n<240)return;const fps=FPSM.n/FPSM.sum;FPSM.n=0;FPSM.sum=0;
 if(fps<26&&OPT.res!='low'){const to=OPT.res=='high'?'medium':'low';OPT.res=to;saveOpts();
  toast(`Graphics set to ${to=='medium'?'Medium':'Low'} to keep things smooth (${Math.round(fps)} frames a second). Change it in Options → Graphics.`,true)}
 else FPSM.done=true}
function frame(now){requestAnimationFrame(frame);if(!gl||!S||!terrainBuf)return;const rawDt=(now-last)/1000;fpsTick(rawDt);const dt=Math.min(.1,rawDt);last=now;const t=now/1000;
 if(INTRO&&introCam());else if(DEMO)cineCam(t);else if(menuOpen)cam.yaw+=dt*.04;else if(TCAM)tcamStep(dt);
 const dpr=OPT.res=='low'?.6:OPT.res=='medium'?1:Math.min(2,window.devicePixelRatio||1);const W=cv.clientWidth*dpr|0,H=cv.clientHeight*dpr|0;if(cv.width!=W||cv.height!=H){cv.width=W;cv.height=H}
 envStep(dt,t);gl.viewport(0,0,W,H);gl.clearColor(ENV.fog[0],ENV.fog[1],ENV.fog[2],1);gl.clear(gl.COLOR_BUFFER_BIT|gl.DEPTH_BUFFER_BIT);
 const eye=[cam.tx+Math.sin(cam.yaw)*Math.cos(cam.pitch)*cam.dist,Math.sin(cam.pitch)*cam.dist,cam.tz+Math.cos(cam.yaw)*Math.cos(cam.pitch)*cam.dist];
 const VP=mmul(persp(0.75,W/H,0.1,200),lookAt(eye,[cam.tx,0,cam.tz],[0,1,0]));VPM=VP;
 gl.uniformMatrix4fv(U.uVP,false,VP);gl.uniform3fv(U.uL,(()=>{const l=[.45,.85,.35];const n=Math.hypot(...l);return l.map(v=>v/n)})());
 gl.uniform3fv(U.uCam,eye);gl.uniform1f(U.uT,t);gl.uniform2f(U.uFogR,(cam.dist*0.9+8)*ENV.near,(cam.dist*1.4+30)*ENV.far);gl.uniform3fv(U.uAmb,ENV.amb);gl.uniform3fv(U.uSun,ENV.sun);gl.uniform3fv(U.uFogC,ENV.fog);gl.uniform1f(U.uFogM,ENV.fmax);
 gl.uniform1f(U.uTf,t);fogUpdate();drawTerrain();drawCityAreas();drawObjects();
 cityOccUpdate();drawFish(t);drawWildlife(t);for(const c of S.cities)if(onScr(c.x+.5,.5,c.y+.5,2.4))drawCity(c,t);
 for(const tw of S.towers||[])if(onScr(tw.x+.5,.5,tw.y+.5,1.2))drawTower(tw,t);
 let carrierTop=null;const live=new Set();window.__eye=eye;const cityTile=new Set(S.cities.map(c=>c.x+','+c.y));for(const q of[...(S.huts||[]),...(S.sites||[]),...(S.harbours||[]),...(S.towers||[])])if(q)cityTile.add((q.x??q[0])+','+(q.y??q[1]));   // tiles with a building on themwindow.__undeadN=S.units.reduce((n,u)=>n+(UNDEAD[u.type]?1:0),0);
 for(const u of S.units){live.add(String(u.id));const a=anim[u.id];if(sailCheck(u,a,t))sailStep(u,a,t);else{const k=Math.min(1,dt*(DEMO?3.2:7));a.x+=(u.x+.5-a.x)*k;a.z+=(u.y+.5-a.z)*k}
  let lo=lungeOff(a,t);
  if(!u.afloat&&cityTile.has(u.x+','+u.y)){   // in a city or by a building: step out to the side facing the camera, clear of the roofs
   const ex=eye[0]-(u.x+.5),ez=eye[2]-(u.y+.5),el=Math.hypot(ex,ez)||1,gx=ex/el*.43,gz=ez/el*.43,w=Math.max(0,1-Math.hypot(a.x-u.x-.5,a.z-u.y-.5)*2);
   lo=[(lo?lo[0]:0)+gx*w,(lo?lo[1]:0)+gz*w]}
  if(lo){a.x+=lo[0];a.z+=lo[1]}
  const car=S.egg&&S.egg.carrier==u.id;if(!car&&!onScr(a.x,.4,a.z,1.6)){if(lo){a.x-=lo[0];a.z-=lo[1]}continue}   // off screen: nothing to draw
  const top=drawBlob(u,a,t);if(lo){a.x-=lo[0];a.z-=lo[1]}if(car)carrierTop=top}
 for(const id in anim)if(!live.has(id))delete anim[id];
 drawWakes(t);drawSinking(t);
 drawEgg(t,carrierTop);
 drawNightLights(t);drawCamps(t);drawAltar(t);drawFortunes(t);drawProjects(t);drawFx(t,VP);if(!DEMO){drawHighlights(t);drawPath(t);tutDraw(t)}noFog(()=>{drawRelics(t);drawQuest(t)});drawWeather(t);   // the quest spot is public, so it shows through the fog
 if((window.__frames||0)%3==0)updateLabels(VP);
 window.__VP=VP;window.__frames=(window.__frames||0)+1;
 tooltip(VP)}
requestAnimationFrame(frame);

// ---------------------------------------------------------------- hover tooltip (ray -> ground plane)
const labEls={};let showNames=true;
function updateLabels(VP){const box=document.getElementById('labels');const rc=cv.getBoundingClientRect();const live=new Set();
 if(showNames&&cam.dist<46&&!drag)for(const c of S.cities){if(S.fog&&S.explored&&S.explored[c.y][c.x]=='0')continue;
  const p=[c.x+.5,HL+(c.capital?1.15:.75),c.y+.5,1];const o=[0,0,0,0];for(let i=0;i<4;i++)o[i]=VP[i]*p[0]+VP[4+i]*p[1]+VP[8+i]*p[2]+VP[12+i]*p[3];
  if(o[3]<=0)continue;const sx=(o[0]/o[3]+1)/2*rc.width,sy=(1-o[1]/o[3])/2*rc.height;if(sx<-60||sy<-20||sx>rc.width+60||sy>rc.height+20)continue;
  const key=c.x+','+c.y;live.add(key);let el=labEls[key];if(!el){el=document.createElement('div');box.appendChild(el);labEls[key]=el}
  el.className='clab'+(c.capital?' cap':'');el.textContent=(c.capital?'★ ':'')+c.name;el.style.borderLeftColor=c.owner==null?'#bbb':S.kingdoms[c.owner].color;
  el.style.left=sx+'px';el.style.top=sy+'px';el.style.opacity=cam.dist>34?'.65':'1'}
 for(const k in labEls)if(!live.has(k)){labEls[k].remove();delete labEls[k]}}
function pick(cx,cy){const VP=window.__VP;if(!VP||!S)return null;const rc=cv.getBoundingClientRect();const mx=(cx-rc.left)/rc.width*2-1,my=1-(cy-rc.top)/rc.height*2;
 if(mx<-1||mx>1||my<-1||my>1)return null;
 const I=inv(VP);if(!I)return null;const un=(z)=>{const v=[mx,my,z,1];const o=[0,0,0,0];for(let i=0;i<4;i++)o[i]=I[i]*v[0]+I[4+i]*v[1]+I[8+i]*v[2]+I[12+i]*v[3];return o.slice(0,3).map(q=>q/o[3])};
 const a=un(-1),b=un(1);const tt=(HL-a[1])/(b[1]-a[1]);const x=Math.floor(a[0]+(b[0]-a[0])*tt),y=Math.floor(a[2]+(b[2]-a[2])*tt);
 return(x<0||y<0||x>=S.N||y>=S.N)?null:[x,y]}
let HOV=null;
function selInfo(){return sel&&sel.kind=='unit'&&S.me&&S.me.units?S.me.units[sel.id]:null}
function forecastCard(x,y){const el=document.getElementById('fcast'),inf=selInfo(),f=inf&&inf.forecast&&inf.forecast[x+','+y];
 if(!f||!mouse||!S.me||!S.me.my_turn){el.style.display='none';return}const[dmg,back,kill,die,fl,cov]=f;const t=S.units.find(q=>q.x==x&&q.y==y),me=S.units.find(q=>q.id==sel.id);
 el.innerHTML=`<div class="fh">⚔ Battle forecast</div>
  <div class="fr"><span>You deal</span><b class="${kill?'kill':''}">${dmg}${kill?' - defeated!':` (${t?t.hp-dmg:'?'} hp left)`}</b></div>
  <div class="fr"><span>They hit back</span><b class="${die?'die':back?'':'none'}">${kill?'-':back?back+(die?' - you fall!':` (${me?me.hp-back:'?'} hp left)`):'nothing'}</b></div>
  ${fl?`<div class="fn">👥 Surrounded: +${fl}% attack</div>`:''}${cov>1.05?`<div class="fn">🛡 They have cover: x${cov} defence</div>`:''}
  ${!kill&&!back?'<div class="fn">🏹 Out of their reach - they can\'t hit back</div>':''}`;
 el.style.display='block';const rc=cv.getBoundingClientRect();el.style.left=Math.min(innerWidth-230,mouse.x+18)+'px';el.style.top=Math.max(50,mouse.y-110)+'px'}
function routeTo(x,y){const inf=selInfo();if(!inf||!inf.route||!inf.route[x+','+y])return null;const u=S.units.find(q=>q.id==sel.id);if(!u)return null;
 const out=[[x,y]];let k=x+','+y,n=0;while(inf.route[k]&&n++<40){const[px,py]=inf.route[k];if(px==u.x&&py==u.y)break;out.push([px,py]);k=px+','+py}out.push([u.x,u.y]);return out.reverse()}
function drawPath(t){if(!HOV||!S.me||!S.me.my_turn)return;const p=routeTo(HOV[0],HOV[1]);if(!p||p.length<2)return;
 for(let i=1;i<p.length;i++){const[a,b]=[p[i-1],p[i]],ice=S.terrain[b[1]][b[0]]=='i',fo=S.terrain[b[1]][b[0]]=='f',col=hex(ice?'#1fa8ff':fo?'#ff8a1a':'#ffd34d');
  for(let k=1;k<=4;k++){const f=k/5,x=a[0]+.5+(b[0]-a[0])*f,z=a[1]+.5+(b[1]-a[1])*f,h=Math.max(tileTop(a[0],a[1]),tileTop(b[0],b[1]))+.08,s2=.08+.03*Math.sin(t*6-i*1.5-k);draw(M.sph,col,TRS(x,h,z,s2,s2*.7,s2),.35)}
  const last=i==p.length-1;draw(M.sph,col,TRS(b[0]+.5,tileTop(b[0],b[1])+.09,b[1]+.5,last?.24:.14,.07,last?.24:.14),.45)}}   // ice blue, forest orange, open ground gold
function tooltip(VP){const tip=document.getElementById('tip');if(!mouse||drag){tip.style.display='none';HOV=null;document.getElementById('fcast').style.display='none';return}
 const pp=pick(mouse.x,mouse.y);if(!pp){tip.style.display='none';HOV=null;document.getElementById('fcast').style.display='none';return}const[x,y]=pp;const rc=cv.getBoundingClientRect();HOV=pp;forecastCard(x,y);
 if(S.fog&&S.explored[y][x]=='0'){tip.textContent=`[${x},${y}] Unexplored`;tip.style.display='block';tip.style.left=(mouse.x-rc.left+14)+'px';tip.style.top=(mouse.y-rc.top+14)+'px';return}
 const tn={'~':'Water','.':'Plains','f':'Forest','^':'Mountain','r':'River (stops movement)','i':'Ice - slippery: each step uses only half a move, but crossing it costs 1 health'}[S.terrain[y][x]];const L=[`[${x},${y}] ${tn}`];
 const c=S.cities.find(c=>c.x==x&&c.y==y);if(c)L.push(`${c.name}${c.capital?' (capital)':''} — ${c.owner==null?'neutral':S.kingdoms[c.owner].name}\nWalls: ${c.wall}/${c.wallmax}${c.wonder?'\n🗿 Has a wonder':''}${c.stale?' (last seen)':''}`);
 if(hl[x+','+y])L.push(hl[x+','+y].tip);
 {const inf=selInfo(),r=inf&&inf.route&&inf.route[x+','+y];if(r){const p=routeTo(x,y)||[];const ice=p.slice(1).some(q=>S.terrain[q[1]][q[0]]=='i');
  L.push(`Uses ${r[2]} of ${inf.mv} move${inf.mv==1?'':'s'}${ice?'\n❄ Crosses ice: -1 health':''}`)}}
 const ar=areaOf[x+','+y];if(ar&&ar!==c)L.push(`City area of ${ar.name}`);
 const rs=(S.resources||[]).find(q=>q.x==x&&q.y==y);if(rs)L.push({fruit:'🍎 Fruit',fish:'🐟 Fish',ore:'⛏ Ore'}[rs.kind]+(rs.done?' (harvested)':' - harvest from a city next to it'));
 if((S.farms||[]).some(q=>q[0]==x&&q[1]==y))L.push('🌾 Farm (+1 food)');
 const hb=(S.harbours||[]).find(q=>q.x==x&&q.y==y);if(hb)L.push(`⚓ Harbour${hb.owner!=null?' of '+S.kingdoms[hb.owner].name:''} - troops here can board boats`);
 const hu=(S.huts||[]).find(q=>q.x==x&&q.y==y);if(hu)L.push('🛖 Fishing hut - '+(hu.kind=='fish'?'fish nearby: +1 food every day':hu.kind=='water'?`open water: 50/50 each day (${hu.lucky?'+1 food today':'no catch today'})`:'no water next to it: catches nothing'));
 if(!S.city_at&&S.terrain[y][x]=='f')L.push('🌲 Forest: costs 2 moves, defence x1.3');
 if((S.ruins||[]).some(q=>q[0]==x&&q[1]==y))L.push('🏛 Ruins - move an Ironling here to explore');
 const fo=(S.fortunes||[]).find(q=>q.x==x&&q.y==y);if(fo)L.push(`💰 Fortune: ${fo.what} (${fo.left} days left)\nThe first Ironling here finds gold - or nothing - or a trap.`);
 if(S.altar&&S.altar.x==x&&S.altar.y==y)L.push(S.altar.risen?'🐙 The Drowned Altar - silent; its Idol is out in the world':`🐙 The Drowned Altar\nGive Cthulhu 3 Ironlings (stand one on or next to it) and win the Idol of Cthulhu.${S.me&&S.altar.offered?` You have given ${S.altar.offered[S.me.idx]||0}/3.`:''}`);
 const tw=(S.towers||[]).find(q=>q.x==x&&q.y==y);if(tw)L.push(`${S.kingdoms[tw.owner].name} tower — hp ${tw.hp}/${tw.maxhp}`);
 const cp=(S.camps||[]).find(q=>q.x==x&&q.y==y);if(cp)L.push(cp.grave?(cp.sealed?`🪦 Sealed grave — opens again in ${cp.sealed} day${cp.sealed==1?'':'s'}`:`🪦 Open grave — hp ${cp.hp}/${cp.maxhp}\nThe dead climb out of it every wave. Attack this tile to seal it for a while.`):`☠ Barbarian camp — hp ${cp.hp}/${cp.maxhp}\nSends out raiders. Attack this tile to burn it for loot.`);
 const Q=S.quest;if(Q&&Q.at&&Q.at[0]==x&&Q.at[1]==y)L.push(Q.kind=='treasure'?`💰 Lost treasure - first Ironling here claims ${Q.prize}★`:`🚩 The hill - hold it ${3} days in a row for ${Q.prize}★${Q.holder?`\nHeld by ${Q.holder} (${Q.held} day${Q.held==1?'':'s'})`:''}`);
 const st=(S.sites||[]).find(q=>q.x==x&&q.y==y);if(st)L.push(`${SITE_IC[st.kind]} ${SITE_NM[st.kind]} site`+(st.camp?(st.owner!=null?` - camp of ${S.kingdoms[st.owner].name} (+1 a day)`:' - abandoned camp: stand on it to take it'):st.build?` - being built (${st.build.left} days left)`:' - a Builder can put a camp here'));
 for(const r of S.relics||[])if(r.carrier==null&&r.x==x&&r.y==y)L.push(`✨ ${r.name} - ${r.home?r.site:'dropped here'}\n${r.gives}\n${r.awake?'Awake! A Hero, a Lord or a named Hero can claim it.':'Sleeping until day '+S.relic_day}`);
 if(c&&c.project)L.push(`🔨 Building a ${c.project.kind} (${c.project.left} days of work left)`);
 const u=S.units.find(q=>q.x==x&&q.y==y);if(u)L.push(`${S.kingdoms[u.owner].name} ${u.name?u.name+', ':''}${u.hero?'Hero'+(u.weak?' (half strength)':''):(u.rank?['','Veteran ','Hero ','Lord '][u.rank]:'')+uname(u.type)} #${u.id} — hp ${u.hp}/${u.maxhp}${u.relic?`\n✨ carries ${((S.relics||[]).find(r=>r.key==u.relic)||{}).name||u.relic}`:''}${S.egg&&S.egg.carrier==u.id?'\nCarrying the dragon egg!':''}`);
 if(S.egg&&!S.egg.hatched&&S.egg.x==x&&S.egg.y==y&&S.egg.carrier==null)L.push(S.egg.nest_owner!=null?`Dragon egg nesting: ${S.egg.nest_days} days`:'Dragon egg!');
 tip.textContent=L.join('\n');tip.style.display='block';tip.style.left=(mouse.x-rc.left+14)+'px';tip.style.top=(mouse.y-rc.top+14)+'px'}

// ---------------------------------------------------------------- side panel
// ---- top bar with your kingdom at a glance, and the turn buttons by the minimap
function topbar(){const el=document.getElementById('topbar'),mc=document.getElementById('mapctl');const me=S.me,R=S.rules||{};
 const wN={clear:'',rain:'Rain',storm:'Thunderstorm',fog:'Fog',snow:'Snow'}[weatherFor(S.day)]||'',tN={day:'Daytime',dusk:'Dusk',night:'Night',dawn:'Dawn'}[OPT.daynight===false?'day':todAt(S.day).name];
 const tl=S.turn_left!=null?Math.max(0,S.turn_left-Math.floor((performance.now()-(S._rx||performance.now()))/1000)):null;
 const timer=tl!=null&&S.waiting_for!=null?`<span class="tb" title="Time left for this turn" style="${tl<=15?'color:#ff6b5b':''}">⏱ <b>${Math.floor(tl/60)}:${String(tl%60).padStart(2,'0')}</b></span>`:'';
 const SN={spring:['🌸','Spring','normal food'],summer:['🌻','Summer','harvest: +25% food'],autumn:['🍂','Autumn','normal food - winter is coming'],winter:['❄','Winter','-1/3 food, ships move 1 less, no merchants']}[S.season];
 const day=timer+`<span class="tb" title="Day · ${tN}${wN?' · '+wN:''} (looks only)">${envIcon()} <b>Day ${S.day}</b><small>/ ${R.max_days||'?'}</small></span>`+(SN?`<span class="tb" title="${SN[1]}: ${SN[2]} (${S.season_left} days left)">${SN[0]} <b>${SN[1]}</b></span>`:'');
 if(!me){const alive=S.kingdoms.filter((k,i)=>k.alive&&i!==S.barb).length;el.innerHTML=`<span class="tb-name">Iron Feud</span>${day}<span class="tb">🏰 <b>${alive}</b><small>kingdoms left</small></span><span class="tb-turn">${S.over?'Game over':S.paused?'Paused':'Watching'}</span>`;mc.style.display='none';return}
 const k=S.kingdoms[me.idx],D=S.diplomacy||{};const nv=(D.overlord||[]).filter((o,j)=>o==me.idx&&S.kingdoms[j].alive).length;
 const m=S.missions&&S.missions[me.idx];
 el.innerHTML=`<span class="tb-name"><i style="background:${k.color}"></i>${esc(k.name)}</span>${day}
  <span class="tb" title="Stars (income per day)">⭐ <b>${me.stars}</b><small>+${me.income}/day</small></span>
  <span class="tb" title="Cities">🏠 <b>${me.cities.length}</b><small>cities</small></span>
  <span class="tb" title="Food raises your troop limit">🍞 <b>${me.food}</b><small>food</small></span>
  ${me.res?`<span class="tb" title="Wood · stone · iron (from camps on resource sites)">🪵 <b>${me.res.wood}</b> 🪨 <b>${me.res.stone}</b> ⛓ <b>${me.res.iron}</b></span>`:''}
  <span class="tb" title="Ironlings / troop limit">🫧 <b>${me.units_n}</b><small>/ ${me.cap} troops</small></span>
  ${k.score!=null?`<span class="tb" title="Score">🏆 <b>${k.score}</b></span>`:''}
  ${nv?`<span class="tb" title="Vassals">👑 <b>${nv}</b><small>vassal${nv>1?'s':''}</small></span>`:''}
  ${m&&m.text?`<span class="tb" title="${esc(m.text)}">🎯 <b>${m.have}/${m.need}</b></span>`:''}
  ${S.world_event&&S.world_event.lasting?`<span class="tb" title="${esc(S.world_event.text)}">🌍 <b>${{gold_rush:'Gold rush',drought:'Drought'}[S.world_event.kind]||''}</b><small>${S.world_event.days_left}d</small></span>`:''}
  <span class="tb-turn ${me.my_turn?'mine':''}">${S.over?'Game over':!k.alive?'Fallen':me.my_turn?'▶ Your turn':'⏳ Others are moving…'}</span>`;
 mc.style.display=S.over||!k.alive?'none':'flex';const nb=document.getElementById('ntbtn');nb.disabled=!me.my_turn;nb.textContent=me.my_turn?'End turn ▶':'⏳ Waiting…'}
function nextCity(d){const me=S&&S.me;if(!me||!me.cities.length)return;const L=me.cities.slice().sort((a,b)=>(b.capital-a.capital));
 let cur=sel&&sel.kind!='unit'?L.findIndex(c=>c.x==sel.x&&c.y==sel.y):-1;const c=L[((cur+d)%L.length+L.length)%L.length];
 sel={kind:'city',x:c.x,y:c.y};TCAM=null;cam.tx=c.x+.5;cam.tz=c.y+.5;sfx('select',.05);renderPlay(true)}
function eventBox(){const E=S.world_event;if(!E)return'';return `<div class="qbox" style="background:#14262a;border-color:#2b6f78"><b>🌍 World event</b><div>${esc(E.text)}</div>${E.lasting?`<div class="muted">${E.days_left} day${E.days_left==1?'':'s'} left</div>`:''}</div>`}
const SITE_IC={lumber:'🪵',quarry:'🪨',mine:'⛓'},SITE_NM={lumber:'Lumber camp',quarry:'Quarry',mine:'Iron mine'},RES_IC={wood:'🪵',stone:'🪨',iron:'⛓'};
function costTxt(c){return Object.entries(c).map(([k,v])=>k=='stars'?`${v}★`:`${v}${RES_IC[k]||k}`).join(' ')}
// ================================================================ talking to rival leaders: letters back and forth, and deals answered on the spot
let TALK=null;
function talkSeen(nm){return(LS.get('talkseen',{})[(S.seed||'')+':'+nm])||0}
function talkUnread(d){const n=(d.talk||[]).filter(m=>!m.mine).length;return Math.max(0,n-talkSeen(d.name))}
function talkOpen(name){TALK={name,busy:false};let el=document.getElementById('talk');
 if(!el){el=document.createElement('div');el.id='talk';el.onclick=e=>{if(e.target===el)talkClose()};document.body.appendChild(el)}
 el.classList.add('on');talkRender(true)}
function talkClose(){TALK=null;const el=document.getElementById('talk');if(el)el.classList.remove('on');if(typeof renderPlay=='function')renderPlay(true)}
function talkRender(focus){const el=document.getElementById('talk');if(!TALK||!el||!S||!S.me)return;const d=(S.me.diplomacy||[]).find(x=>x.name===TALK.name);if(!d){talkClose();return}
 const ls=LS.get('talkseen',{});ls[(S.seed||'')+':'+d.name]=(d.talk||[]).filter(m=>!m.mine).length;LS.set('talkseen',ls);
 const MD={friendly:'😊 friendly',neutral:'😐 neutral',wary:'🤨 wary of you',hostile:'😠 holds a grudge',furious:'🤬 furious with you'}[d.mood]||'';
 const T=S.me.my_turn&&!TALK.busy,others=(S.me.diplomacy||[]).filter(x=>x.name!==d.name&&x.alive!==false).map(x=>x.name);
 const dealTxt=m=>{if(!m.deal||m.deal.kind=='none')return'';const k=m.deal.kind,a=m.deal.answer;const what={peace:'🕊 peace',gift:`🎁 ${m.deal.stars}★ gift`,attack:`⚔ war on ${esc(m.deal.target||'')}`,tribute:`💰 ${m.deal.stars}★ tribute`}[k]||'';
  return m.mine?`<small>${what} proposed</small>`:`<small class="${a?'ok':'no'}">${a?'✓ ':'✗ '}${what} ${a?'- '+esc(m.result||'agreed'):'- refused'}</small>`};
 const thread=(d.talk||[]).map(m=>`<div class="m ${m.mine?'me':'them'}">${esc(m.text)}${dealTxt(m)}${!m.mine&&!m.deal?'':''}</div>`).join('')||`<div class="typing">Write to ${esc(d.leader||d.name)}. ${d.ai?'An AI model plays this ruler and will answer in character.':'They answer at once.'}</div>`;
 el.innerHTML=`<div class="tk"><div class="th"><span class="cr">${crest(d.civ,d.color)}</span><div><b>${esc(d.leader||d.name)}</b><small>${esc(d.name)} · ${MD}${d.peace!=null?' · at peace':' · at war'}${d.ai?' · AI':''}</small></div><button class="x" onclick="talkClose()" title="Close">✕</button></div>
  <div class="tl" id="tkl">${thread}${TALK.busy?`<div class="typing">${esc(d.leader||d.name)} is writing…</div>`:''}</div>
  <div class="deals"><button ${T&&d.peace==null&&!S.me.oathbreaker?'':'disabled'} onclick="talkSend({kind:'peace'})">🕊 Propose peace</button>
   <select ${T?'':'disabled'} onchange="if(this.value)talkSend({kind:'gift',stars:+this.value});this.value=''"><option value="">🎁 Send a gift…</option>${[5,10,20,40].filter(n=>n<=S.me.stars).map(n=>`<option value="${n}">${n}★</option>`).join('')}</select>
   <select ${T&&others.length?'':'disabled'} onchange="if(this.value)talkSend({kind:'attack',target:this.value});this.value=''"><option value="">⚔ Ask them to attack…</option>${others.map(n=>`<option>${esc(n)}</option>`).join('')}</select>
   <select ${T&&d.peace==null?'':'disabled'} onchange="if(this.value)talkSend({kind:'tribute',stars:+this.value});this.value=''"><option value="">💰 Demand tribute…</option>${[5,10,20].map(n=>`<option value="${n}">${n}★</option>`).join('')}</select></div>
  ${S.me.my_turn?'':'<div class="hint">You can talk on your turn.</div>'}
  <form onsubmit="event.preventDefault();talkSend()"><input id="tkin" maxlength="300" placeholder="Write to ${esc(d.leader||d.name)}…" ${T?'':'disabled'} autocomplete="off"><button ${T?'':'disabled'}>Send</button></form></div>`;
 const tl=document.getElementById('tkl');tl.scrollTop=tl.scrollHeight;if(focus&&T){const i=document.getElementById('tkin');if(i&&matchMedia('(pointer:fine)').matches)i.focus()}}
async function talkSend(deal){if(!TALK||TALK.busy)return;const inp=document.getElementById('tkin'),text=inp?inp.value.trim():'';if(!text&&!deal)return;
 TALK.busy=true;const d=(S.me.diplomacy||[]).find(x=>x.name===TALK.name);if(d){d.talk=(d.talk||[]).concat([{mine:true,text:text||'…',deal}])}talkRender();sfx('click');
 let r;try{r=await(await fetch('/talk',{method:'POST',body:JSON.stringify({kingdom:S.me.idx,token:MP.tok||'',to:TALK.name,text,deal:deal||{kind:'none'}})})).json()}catch(e){r={ok:false,error:'no connection'}}
 if(!TALK)return;TALK.busy=false;if(!r.ok){toast(r.error||'They did not answer');}else{sfx(r.accept===true?'build':r.accept===false?'error':'select');if(r.accept===true&&deal&&deal.kind=='peace')achGive('peacemaker')}
 await poll();talkRender(true)}
function treatyHTML(me){const T=me.my_turn,min=S.treaty_min||10;
 let h=`<details class="rbox" ${OPT.dipOpen!==false?'open':''} ontoggle="OPT.dipOpen=this.open;saveOpts()"><summary>🕊 Treaties <span class="muted">${me.oathbreaker?`· you're an OATHBREAKER until day ${me.oathbreaker}`:'· peace and war'}</span></summary>`;
 for(const d of me.diplomacy){const nm=esc(d.name),q=JSON.stringify(d.name).replace(/"/g,'&quot;');let st,btn='';
  if(d.peace!=null){const left=min-(S.day-d.peace);st=`<span class="ok">at peace</span> <span class="muted">since day ${d.peace}</span>`;
   btn=`<button ${T?'':'disabled'} style="background:#7a2222" title="${left>0?`Breaking it in the next ${left} days makes you an oathbreaker: a fine and nobody will treat with you for 20 days`:'End the treaty'}" onclick="if(confirm('${left>0?'Break your oath and declare war':'Declare war'} on ${nm.replace(/'/g,'')}?'))act({war:${q}})">⚔ ${left>0?'Break treaty':'Declare war'}</button>`}
  else if(d.offer_in){st=`<b style="color:#ffd166">offers you peace!</b>`;btn=`<button ${T?'':'disabled'} style="background:#2e8b57" onclick="act({accept_peace:${q}})">Accept</button><button ${T?'':'disabled'} onclick="act({decline_peace:${q}})">Decline</button>`}
  else if(d.offered){st='<span class="muted">war - you offered peace</span>'}
  else{st='<span style="color:#f87171">war</span>'+(d.oath?' <span class="muted">(oathbreaker)</span>':'');btn=`<button ${(T&&!me.oathbreaker)?'':'disabled'} onclick="act({peace:${q}})">🕊 Offer peace</button>`}
  const MD={friendly:['😊','friendly'],neutral:['😐','neutral'],wary:['🤨','wary of you'],hostile:['😠','holds a grudge'],furious:['🤬','furious with you']}[d.mood]||null;
  h+=`<div class="rrow"><div><b style="color:${readable(d.color)}">${nm}</b>${MD?` <span title="How they feel about you. Attacks, taking their cities and broken treaties are remembered, and slowly forgiven." style="font-size:12px">${MD[0]} <span class="muted">${MD[1]}</span></span>`:''}: ${st}</div><div>${d.talkable?`<button title="Talk to ${esc(d.leader||d.name)}" onclick="talkOpen(${q})">💬${talkUnread(d)?`<span class="tkn">${talkUnread(d)}</span>`:''}</button>`:''}${btn}</div></div>`;
  if(d.demand)h+=`<div class="rrow" style="background:#3a1d1d;border-radius:6px;padding:6px"><div>⚠ <b>${nm}</b> demands <b>${d.demand.stars}★</b> or it marches on <b>${esc(d.demand.city||'')}</b> <span class="muted">(${d.demand.left} day${d.demand.left==1?'':'s'} left)</span></div><div><button ${T&&me.stars>=d.demand.stars?'':'disabled'} style="background:#2e8b57" onclick="act({pay_demand:${q}})">Pay for peace</button><button ${T?'':'disabled'} style="background:#7a2222" onclick="act({refuse_demand:${q}})">Refuse</button></div></div>`}
 return h+'<div class="muted" style="font-size:11px">At peace neither side can attack the other or enter its cities. A treaty holds at least '+min+' days.</div></details>'}
function researchHTML(me){if(!me.research)return'';const T=me.my_turn;
 let h=`<details class="rbox" ${OPT.resOpen?'open':''} ontoggle="OPT.resOpen=this.open;saveOpts()"><summary>🔬 Research <span class="muted">at your capital · one a day${me.researched_today?' · done today':''}</span></summary>`;
 for(const r of me.research){const top=r.level>=r.tiers.length-1;
  h+=`<div class="rrow"><div><b>${esc(r.name)}</b>: ${r.tiers.map((n,i)=>i<=r.level?`<span class="ok">${esc(n)}</span>`:`<span class="muted">${esc(n)}</span>`).join(' › ')}<div class="muted" style="font-size:11px">${esc(r.gives)}</div></div>
   ${top?'<span class="ok">✓</span>':`<button ${(!T||r.block)?'disabled':''} title="${esc(r.block||'')}" onclick="act({research:'${r.key}'})">${esc(r.tiers[r.level+1])} ${costTxt(r.cost)}</button>`}</div>`}
 return h+'</details>'}
function relicBox(){const R=S.relics||[];if(!R.length&&!S.relic_day)return'';
 if(!S.relics_awake)return `<div class="qbox" style="background:#1d1a2a;border-color:#5b4b8a"><b>✨ Legendary relics</b><div class="muted">Sleeping on the island until day <b>${S.relic_day}</b>. Then a Hero, a Lord or your named Hero can claim one.${R.length?` You have seen ${R.length}.`:''}</div></div>`;
 return `<div class="qbox" style="background:#1d1a2a;border-color:#8a6bd0"><b>✨ Relics awake</b>${R.map(r=>`<div>${esc(r.name)} <span class="muted">(${esc(r.gives)})</span> - ${r.carrier!=null?`held by <b>${r.owner!=null&&S.kingdoms[r.owner]?esc(S.kingdoms[r.owner].name):'?'}</b>`:`at [${r.x},${r.y}]${r.home?'':' (dropped)'}`}</div>`).join('')}</div>`}
function utitle(u){const nm=u.name?`<b>${esc(u.name)}</b>, `:'';return u.hero?`${nm}${esc(S.kingdoms[u.owner].people?'Hero of the '+S.kingdoms[u.owner].people:'Hero')}`:`${nm}${u.rank?['','Veteran ','Hero ','Lord '][u.rank]:''}${esc(uname(u.type))}`}
function uname(t){const i=S&&S.unit_info&&S.unit_info[t];return i?i.name:t}
function questBox(){if(!S.quests_on)return'';const Q=S.quest;let h='<div class="qbox"><b>📜 Island quest</b>';
 if(Q){h+=`<div>${esc(Q.text)}</div><div class="muted">${Q.days_left} day${Q.days_left==1?'':'s'} left`;
  if(Q.kind=='bounty')h+=` · leading: ${Q.leader&&Q.leader.length?esc(Q.leader.join(', '))+' ('+Q.score+')':'nobody yet'}${Q.mine!=null?` · you: ${Q.mine}`:''}`;
  if(Q.kind=='hill')h+=Q.holder?` · held by ${esc(Q.holder)} for ${Q.held} day${Q.held==1?'':'s'}`:' · nobody holds it';
  h+='</div>'}else h+='<div class="muted">No quest right now - a new one comes soon.</div>';
 const me=S.me;const m=me&&S.missions&&S.missions[me.idx];
 if(m&&m.text){const pc=Math.round(100*m.have/m.need);h+=`<div style="margin-top:6px"><b>🎯 Your secret mission</b> <span class="muted">(${m.done} done)</span><div>${esc(m.text)}</div>
  <div class="pbar"><i style="width:${pc}%"></i></div><div class="muted">${m.have}/${m.need} · reward: a Veteran knight and 5★</div></div>`}
 return h+'</div>'}
function missionLine(i){const m=S.missions&&S.missions[i];if(!m)return'';if(S.me&&i!=S.me.idx)return m.done?`<div class="muted" style="font-size:11px">🎯 ${m.done} secret mission${m.done==1?'':'s'} done</div>`:'';
 if(S.me)return'';return m.text?`<div class="muted" style="font-size:11px">🎯 ${esc(m.text)} - ${m.have}/${m.need}${m.done?` · ${m.done} done`:''}</div>`:''}
function ofThe(p){p=String(p||'');return esc(/^the /i.test(p)?'of '+p:'of the '+p)}
function readable(col){const n=parseInt(String(col).slice(1),16);const r=n>>16&255,g=n>>8&255,b=n&255;const l=.299*r+.587*g+.114*b;
 if(l>=110)return col;const f=(110-l)/255+.35;const m=v=>Math.round(v+(255-v)*f);return`rgb(${m(r)},${m(g)},${m(b)})`}
function fealtyHTML(me){const F=me.fealty,T=me.my_turn;let h='';
 if(F.request)h+=`<div class="dip" style="border-left-color:#c0392b"><b>${esc(F.request.by)}</b> demands ${esc(F.request.name)} back.<div class="btns">
  <button ${T?'':'disabled'} onclick="act({answer:'accept'})">Hand it over</button><button class="rebel" ${T?'':'disabled'} onclick="if(confirm('Refuse? This starts a war of independence.'))act({answer:'refuse'})">⚔ Refuse</button></div>
  <div class="muted">If you don't answer by tomorrow, you hand it over.</div></div>`;
 if(F.overlord&&F.overlord.gifts.length)h+=`<div class="muted" style="margin-top:6px">Give a village to ${esc(F.overlord.name)} (+10 loyalty):</div><div class="btns">${F.overlord.gifts.map(c=>`<button ${T?'':'disabled'} onclick="if(confirm('Give ${esc(c.name)} to ${esc(F.overlord.name)}?'))act({give:[${c.x},${c.y}]})">🎁 ${esc(c.name)}</button>`).join('')}</div>`;
 if(F.vassals.length){h+=`<div class="dip" style="border-left-color:#c9a457"><b>👑 Your vassals</b>`;
  for(const v of F.vassals){h+=`<div style="margin-top:5px"><span style="color:${readable(v.color)};font-weight:600">${esc(v.name)}</span> · ${v.tribute}% tribute · loyalty ${v.loyalty}
   <div class="pbar"><i style="width:${v.loyalty}%;background:${v.loyalty<40?'#c0392b':v.loyalty<60?'#c9a457':'#2e8b57'}"></i></div>`;
   const rv=v.cities.filter(c=>!c.seat);if(rv.length)h+=`<div class="btns">${rv.map(c=>`<button ${(!T||c.block)?'disabled':''} title="${esc(c.block||'Demand this village back')}" onclick="act({revoke:[${c.x},${c.y}]})">↩ ${esc(c.name)}</button>`).join('')}</div>`;
   h+='</div>'}
  h+=`<div class="muted">You can demand a village back when a vassal's loyalty is under 40. It may refuse and break away.</div></div>`}
 if(F.surrender.length)h+=`<div class="dip" style="border-left-color:#888"><b>🏳 Your capital has fallen.</b> You can surrender and serve as a vassal instead of fighting on:<div class="btns">${F.surrender.map(o=>`<button ${T?'':'disabled'} onclick="if(confirm('Surrender to ${esc(o.name)}? You will pay 35% tribute.'))act({surrender:${o.idx}})">Surrender to ${esc(o.name)}</button>`).join('')}</div></div>`;
 return h}
function dipBadge(i){const D=S.diplomacy||{};const b=(t,c,tip)=>`<span class="badge" title="${tip}" style="background:${c}">${t}</span>`;
 if(D.mode!='rebellion'){if(!D.vassals)return'';const w=D.indep_war&&D.indep_war[i];
  if(w)return b(`⚔ Breaking away · ${w.days_left}d`,'#8b1e1e',`War of independence against ${S.kingdoms[w.parent].name}`);
  if(D.overlord[i]!=null)return b(`Vassal of ${esc(S.kingdoms[D.overlord[i]].name)}${D.loyalty&&D.loyalty[i]!=null?` · loyalty ${D.loyalty[i]}`:''}`,'#3d4552',`Pays ${D.tribute[i]}% tribute`);
  const nv=D.overlord.filter((o,j)=>o==i&&(S.kingdoms[j]||{}).alive).length;return nv?b(`👑 ${nv} vassal${nv>1?'s':''}`,'#7a5b12','Its vassals pay it tribute and count towards its domination'):''}
 if(i==D.liege)return b('👑 Empire','#7a5b12','The liege lord: everyone else started as its vassal');
 if(D.rebels.includes(i))return b('⚔ Rebel','#8b1e1e','At war with the empire'+(D.rebel_streak[i]?` - out-holding it for ${D.rebel_streak[i]} days`:''));
 if(D.loyalists.includes(i))return b('🛡 Loyalist','#2f4f7f','A vassal fighting for the empire');
 if(D.overlord[i]!=null)return b(`Vassal · ${D.tribute[i]}% tribute`,'#3d4552','Pays tribute to the empire and is at peace with it');return''}
function side(){
 topbar();
 document.getElementById('day').textContent=`day ${S.day} · seed ${S.seed}${S.over?' · FINISHED':''}${S.paused?' · paused':''}`;
 document.getElementById('spdv').textContent=S.delay;
 const bn=document.getElementById('banner');if(S.over){bn.style.display='block';bn.textContent=S.win_reason=='survived'?`🧟 The living SURVIVED the Zombie Siege to day ${S.day}! (${S.kingdoms.filter((kk,j)=>kk.alive&&j!==S.barb).map(kk=>kk.name).join(', ')})`:S.win_reason=='overrun'?`🧟 The dead overran every kingdom on day ${S.day}.`:S.win_team!=null?'Team '+S.win_team+' ('+S.kingdoms.filter((kk,j)=>S.teams&&S.teams[j]==S.win_team).map(kk=>kk.name).join(', ')+') wins'+({domination:' by domination!',wonder:' with a wonder!',conquest:' by conquest!',score:' on score!',hill:' by holding the Holy City!'}[S.win_reason]||'!'):S.winner!=null?S.kingdoms[S.winner].name+' wins'+({domination:' by domination!',wonder:' with a wonder!',conquest:' by conquest!',score:' on score!',hill:' by holding the Holy City!',rebellion:' - the rebellion toppled the empire!',independence:' - independence won!',empire:' - the empire endured!',crushed:' - the rebellion was crushed!'}[S.win_reason]||'!'):'Nobody wins'}
else bn.style.display='none';
 const vw=document.getElementById('vw');const V=S.victory||[];const R=S.rules||{};const D=S.diplomacy||{};
 vw.innerHTML=(V.length?'<div class="vbox"><b>🏆 Victory watch</b>'+V.map(v=>`<div>${esc(S.kingdoms[v.kingdom].name)}: ${v.kind=='wonder'?`🗿 wonder at [${v.at}]`:v.kind=='wonder_build'?`🔨 building a wonder at [${v.at}] (${v.days_left} days of work left, then it must stand ${v.hold} days)`:v.kind=='hill'?`⛪ holds the Holy City`:v.kind=='independence'?'⚔ holds more cities than the empire':`👑 holds ${v.share}% of cities`} - wins in <b>${v.days_left}</b> days</div>`).join('')+'</div>':'')+
  eventBox()+(D.mode=='rebellion'?`<div class="muted">⚔ Rebellion: rebels win by taking ${esc(S.kingdoms[D.liege].name)}'s capital or holding more cities than the empire for ${R.rebel_hold_days} days · the empire wins on day ${R.max_days}</div>`:
  S.zombie?zombieBox():`<div class="muted">Ways to win${S.teams?' (team against team)':''}: conquest${R.domination?` · domination (${S.teams?Math.max(75,R.domination_share):R.domination_share}% of cities${S.teams?' for the team':''} for ${R.domination_days} days)`:''}${R.wonder?` · wonder (${R.wonder_cost}★, hold ${R.wonder_days} days)`:''}${S.map_type=='king_hill'?' · hold the ⛪ Holy City for 20 days':''} · score on day ${R.max_days}</div>`+
  (S.map_name&&S.map_type!='continent'?`<div class="muted">🗺 ${esc(S.map_name)}${S.winter?' · <b style="color:#bfe6ff">❄ WINTER</b> - everyone moves 1 less, healing only at home':''}${S.map_type=='pangaea'&&S.bridges?' · bridges: '+S.bridges.map(b=>b.done?'✓ risen':'day '+b.day).join(', '):''}</div>`:''));
 document.getElementById('pq').innerHTML=questBox()||'<div class="muted">Quests are switched off in this game.</div>';
 document.getElementById('pr').innerHTML=relicBox()||'<div class="muted">No relics on this island.</div>';
 dockUpdate();
 document.getElementById('ks').innerHTML=S.kingdoms.map((k,i)=>{
  if(i===S.barb){const n=S.units.filter(u=>u.owner==i).length,c=(S.camps||[]).length;if(S.zombie)return `<div class="k" style="border-color:${k.color};padding:6px 8px"><b>🧟 The Undead</b> <span class="muted">${n} in sight · ${c} grave${c==1?'':'s'} known</span></div>`;return `<div class="k" style="border-color:${k.color};padding:6px 8px"><b>☠ Barbarians</b> <span class="muted">raid everyone · ${c} camp${c==1?'':'s'} known · ${n} raider${n==1?'':'s'} in sight</span></div>`}const tw=(S.towers||[]).filter(t=>t.owner==i).length,wl=S.cities.filter(c=>c.owner==i&&c.wall>0).length;
  return `<div class="k ${k.alive?'':'dead'}" style="border-color:${k.color}">
  <b>${esc(k.name)}</b> ${S.teams&&S.teams[i]?`<span class="badge" style="background:${S.teams[i]==1?'#2b5fa8':'#a83a2b'}">Team ${S.teams[i]}</span>`:''}${dipBadge(i)}${(S.treaties||[]).filter(t=>t.a==i||t.b==i).map(t=>`<span class="badge" style="background:#2e6b4a" title="Treaty since day ${t.since}">🕊 ${esc(S.kingdoms[t.a==i?t.b:t.a].name)}</span>`).join('')}${(S.oathbreaker||{})[i]!=null?'<span class="badge" style="background:#7a2222">oathbreaker</span>':''} <span class="muted">${ofThe(k.people)} · ${k.provider=='human'?'human player':esc(k.provider)}${!['bot','human'].includes(k.provider)?' · '+esc(k.model):''}</span>${k.alive?'':' — fallen'}
  <div class="row">${k.stars==null?'<span class="muted">details hidden by fog of war</span>':`<span>⭐ ${k.stars}</span><span>🏠 ${k.cities}</span><span>🫧 ${k.units}${S.caps&&S.caps[i]!=null?'/'+S.caps[i]:''}</span>${S.food&&S.food[i]!=null?`<span>🍞 ${S.food[i]}</span>`:''}<span>🧱 ${wl}</span><span>🗼 ${tw}</span><span>score ${k.score}</span>`}
  ${!['bot','human'].includes(k.provider)&&k.stars!=null?`<span>calls ${k.calls} · tok ${k.in_tokens}/${k.out_tokens}${k.errors?' · errors '+k.errors:''}</span>`:''}</div>
  <div class="muted" style="font-size:11px">🏛 ${esc(k.bonus||'')}</div>${k.tech?`<div class="muted" style="font-size:11px">⚔ ${['Wooden','Stone','Iron','Steel'][k.tech.weapons||0]} weapons · 🛡 ${['Cloth','Leather','Chain','Plate'][k.tech.armour||0]}${k.tech.stables?' · 🐎 stables':''}${k.tech.masonry?' · 🧱 stone walls':''}${k.res?` · 🪵${k.res.wood} 🪨${k.res.stone} ⛓${k.res.iron}`:''}${k.hero_name?` · 👑 ${esc(k.hero_name)}${k.hero_ready?'':' (weak)'}`:''}</div>`:''}${missionLine(i)}
  ${k.thoughts&&!['bot','human'].includes(k.provider)?`<div class="th">💭 ${esc(k.thoughts)}</div>`:''}</div>`}).join('');
 document.getElementById('log').innerHTML=S.events.slice().reverse().map(e=>{
  const cls=e.text.startsWith('[message]')?'msg':/(EGG|egg|DRAGON|fallen|captured|GAME OVER|BREACHED|walls around|toppled|PEACE|WAR:|OATHBREAKER)/.test(e.text)?'big':'';
  return `<div class="${cls}"><span class="muted">d${e.day}</span> ${esc(e.text)}</div>`}).join('');
}
// ---------------------------------------------------------------- playing as a human
let sel=null;            // {kind:'unit',id} | {kind:'city',x,y} | {kind:'tower',x,y}
let hl={};               // "x,y" -> {col, tip}
let lastSig='', passedFor=null, wasMyTurn=false, busy=false;
const has=(arr,x,y)=>arr&&arr.some(p=>p[0]==x&&p[1]==y);
function toast(t,ok){const el=document.getElementById('toast');el.textContent=t;el.style.background=ok?'#1f5a2e':'#5a1f1f';el.style.display='block';
 clearTimeout(toast.h);toast.h=setTimeout(()=>el.style.display='none',3200)}
async function act(order,extra){if(busy)return;busy=true;
 try{const r=await fetch('/act',{method:'POST',body:JSON.stringify(Object.assign({kingdom:S.me.idx,order,token:MP.tok},extra||{}))});const d=await r.json();
  if(!d.ok&&d.errors&&d.errors.length){toast(d.errors.join(' · '));sfx('error')}
  else if(order)sfx(order.declare?'war':order.capture?'capture':order.attack?'attack':order.move?'move':order.train?'train':order.build?(order.build=='wonder'?'capture':'build'):'click');
  else if(extra&&extra.message)sfx('page')}catch(e){toast('Could not reach the game')}
 busy=false;await poll()}
async function endTurn(){if(!S.me||!S.me.my_turn||menuOpen)return;
 if(!TUT&&OPT.confirmEnd&&Object.values(S.me.units).some(u=>u.moves.length||u.attacks.length||u.capture)&&!confirm('Some Ironlings can still act. End your turn anyway?'))return;sel=null;
 await fetch('/endturn',{method:'POST',body:JSON.stringify({kingdom:S.me.idx,token:MP.tok})});await poll()}
async function sendMsg(){const to=document.getElementById('msgto').value,el=document.getElementById('msgtext'),text=el.value.trim();
 if(!text||!S.me)return;if(!S.me.my_turn)return toast('You can send messages on your turn.');
 await act(null,{message:{to,text}});el.value='';toast('Message sent to '+to,true)}
function passOK(){passedFor=S.me.idx;document.getElementById('pass').style.display='none'}
function nextUnit(){const me=S.me;if(!me)return;sfx('select',.05);const ids=Object.keys(me.units).filter(id=>{const u=me.units[id];return u.moves.length||u.attacks.length||u.capture});
 if(!ids.length)return toast('Every Ironling has done what it can. End your turn when ready.',true);
 const cur=sel&&sel.kind=='unit'?ids.indexOf(String(sel.id)):-1;const id=ids[(cur+1)%ids.length];sel={kind:'unit',id:+id};
 TCAM=null;const mine=S.me.idx,u=S.units.find(q=>q.id==id&&q.owner===mine)||S.units.find(q=>q.owner===mine&&(q.cargo||[]).some(c=>c.id==id));if(u){cam.tx=u.x+.5;cam.tz=u.y+.5}renderPlay(true)}

function onTap(cx,cy){const p=pick(cx,cy);const me=S&&S.me;
 if(!me||!me.my_turn){if(p&&me){const u=S.units.find(q=>q.x==p[0]&&q.y==p[1]&&q.owner==me.idx);sel=u?{kind:'unit',id:u.id}:null;renderPlay(true)}return}
 if(!p){sel=null;return renderPlay(true)}
 const[x,y]=p;
 if(sel&&sel.kind=='tower'){const c=me.cities.find(c=>c.x==sel.x&&c.y==sel.y);
  if(c&&has(c.tower_spots,x,y)){sel={kind:'city',x:c.x,y:c.y};return act({build:'tower',at:[x,y]})}
  sel={kind:'city',x:sel.x,y:sel.y};return renderPlay(true)}
 if(sel&&sel.kind=='harbour'){const c=me.cities.find(c=>c.x==sel.x&&c.y==sel.y);
  if(c&&has(c.harbour_spots,x,y)){sel={kind:'city',x:c.x,y:c.y};return act({build:'harbour',at:[x,y]})}
  sel={kind:'city',x:sel.x,y:sel.y};return renderPlay(true)}
 if(sel&&sel.kind=='hut'){const c=me.cities.find(c=>c.x==sel.x&&c.y==sel.y);
  if(c&&(c.hut_spots||[]).some(s=>s.x==x&&s.y==y)){sel={kind:'city',x:c.x,y:c.y};return act({build:'hut',at:[x,y]})}
  sel={kind:'city',x:sel.x,y:sel.y};return renderPlay(true)}
 if(sel&&sel.kind=='farm'){const c=me.cities.find(c=>c.x==sel.x&&c.y==sel.y);
  if(c&&has(c.farm_spots,x,y)){sel={kind:'city',x:c.x,y:c.y};return act({build:'farm',at:[x,y]})}
  sel={kind:'city',x:sel.x,y:sel.y};return renderPlay(true)}
 if(sel&&sel.kind=='unit'){const inf=me.units[sel.id];
  if(inf){if(has(inf.moves,x,y))return act({unit:sel.id,move:[x,y]});if(has(inf.attacks,x,y))return act({unit:sel.id,attack:[x,y]});if(has(inf.heals||[],x,y))return act({unit:sel.id,heal:[x,y]});
   if((inf.camps||[]).some(c=>c.x==x&&c.y==y))return act({build:'camp',at:[x,y]})}
  const su=S.units.find(q=>q.id==sel.id);const myc=me.cities.find(c=>c.x==x&&c.y==y);
  if(su&&su.x==x&&su.y==y&&myc){sel={kind:'city',x,y};return renderPlay(true)}}
 const u=S.units.find(q=>q.x==x&&q.y==y&&q.owner==me.idx);if(u){sel={kind:'unit',id:u.id};window.__hupP=({romans:1,britons:.92,mongols:.85,egyptians:1.1,franks:.96,norse:.8,japanese:1.15,persians:1.05}[(S.kingdoms[me.idx]||{}).civ]||1)*(u.type=='hero'?.8:u.type=='builder'?1.15:1);sfx('hup',.08);return renderPlay(true)}
 const c=me.cities.find(c=>c.x==x&&c.y==y);if(c){sel={kind:'city',x,y};return renderPlay(true)}
 sel=null;renderPlay(true)}

function computeHL(){hl={};const me=S.me;if(!me)return;
 if(sel&&sel.kind=='unit'&&me.units[sel.id]&&me.my_turn){const inf=me.units[sel.id];
  for(const[x,y]of inf.moves)hl[x+','+y]={col:hex('#4ade80'),tip:inf.aboard!=null?'Click to land here':'Click to move here'};
  for(const[x,y]of inf.boards||[])hl[x+','+y]={col:hex('#38bdf8'),tip:'Click to climb aboard the warship'};
  for(const[x,y]of(inf.heals||[]))hl[x+','+y]={col:hex('#facc15'),tip:'Click to heal'};
  for(const[x,y]of inf.attacks){const f=(inf.flank||{})[x+','+y];hl[x+','+y]={col:hex('#f87171'),tip:'Click to attack'+(f?` (surrounded: +${f}%)`:'')}}
  for(const c of inf.camps||[])if(!hl[c.x+','+c.y])hl[c.x+','+c.y]={col:hex('#b48cff'),tip:`Click to start a ${SITE_NM[c.kind].toLowerCase()} (${c.cost}★)`}}
 if(sel&&sel.kind=='tower'){const c=me.cities.find(c=>c.x==sel.x&&c.y==sel.y);if(c)for(const[x,y]of c.tower_spots)hl[x+','+y]={col:hex('#60a5fa'),tip:'Click to build a tower here'}}
 if(sel&&sel.kind=='harbour'){const c=me.cities.find(c=>c.x==sel.x&&c.y==sel.y);if(c)for(const[x,y]of c.harbour_spots||[])hl[x+','+y]={col:hex('#38bdf8'),tip:'Click to build the harbour here'}}
 if(sel&&sel.kind=='hut'){const c=me.cities.find(c=>c.x==sel.x&&c.y==sel.y);if(c)for(const s of c.hut_spots||[])hl[s.x+','+s.y]={col:hex(s.kind=='fish'?'#22d3ee':s.kind=='water'?'#60a5fa':'#9ca3af'),tip:s.kind=='fish'?'Fish nearby: +1 food every day':s.kind=='water'?'Open water: a 50/50 chance of +1 food each day':'No water next to it - a hut here catches nothing'}}
 if(sel&&sel.kind=='farm'){const c=me.cities.find(c=>c.x==sel.x&&c.y==sel.y);if(c)for(const[x,y]of c.farm_spots)hl[x+','+y]={col:hex('#facc15'),tip:'Click to build a farm here'}}}
function drawHighlights(t){computeHL();const pulse=.35+.25*Math.sin(t*5);
 for(const k in hl){const[x,y]=k.split(',').map(Number);const top=tileTop(x,y)+.02,c=hl[k].col;
  for(const[cx,cz,sx,sz]of[[x+.5,y+.07,.86,.07],[x+.5,y+.93,.86,.07],[x+.07,y+.5,.07,.86],[x+.93,y+.5,.07,.86]])draw(M.box,c,TRS(cx,top,cz,sx,.05,sz),pulse);
  gl.enable(gl.BLEND);gl.depthMask(false);gl.uniform1f(U.uA,.32);draw(M.box,c,TRS(x+.5,top,y+.5,.86,.03,.86),.4);gl.uniform1f(U.uA,1);gl.depthMask(true);gl.disable(gl.BLEND)}
 let sx=null,sy=null;
 if(sel&&sel.kind=='unit'){const a=anim[sel.id];if(a){sx=a.x-.5;sy=a.z-.5}}
 if(sel&&(sel.kind=='city'||sel.kind=='tower'||sel.kind=='farm'||sel.kind=='hut'||sel.kind=='harbour')){sx=sel.x;sy=sel.y}
 if(sx!=null){const top=HL+.03,c=hex('#ffd166');for(let i=0;i<16;i++){const a=i/16*6.283+t*.8;draw(M.box,c,TRS(sx+.5+Math.cos(a)*.47,top,sy+.5+Math.sin(a)*.47,.09,.04,.05,-a),.7)}}}
// ---- resources, farms and ruins (rebuilt only when they change)
let objSig='',objBuf=null;
function drawObjects(){const sig=JSON.stringify([S.resources,S.farms,S.ruins,S.sites,S.huts,S.harbours,mapKey]);
 if(sig!==objSig){objSig=sig;freeBaked(objBuf);const it=[];const B=(m,c,mat)=>it.push([m,hex(c),mat]);
  for(const r of S.resources||[]){const x=r.x,z=r.y,h=tileTop(x,z);
   if(r.kind=='fruit'){const bx=x+.74,bz=z+.26,s=r.done?1.25:1;
    B(M.sph,'#3f8f3a',TRS(bx,h+.1*s,bz,.36*s,.3*s,.36*s));B(M.sph,'#4fa548',TRS(bx-.08,h+.2*s,bz+.06,.24*s,.2*s,.24*s));
    for(const[dx,dy,dz]of[[.12,.16,.08],[-.1,.12,.12],[.04,.24,-.1],[-.14,.2,-.04],[.15,.08,-.09]])B(M.sph,'#d6283b',TRS(bx+dx*s,h+dy*s,bz+dz*s,.07,.07,.07));
    if(r.done){B(M.cyl,'#8a5a2b',TRS(x+.3,h,z+.25,.2,.12,.2));for(const d of[-.04,.04])B(M.sph,'#e0303f',TRS(x+.3+d,h+.13,z+.25,.07,.07,.07))}}
   if(r.kind=='fish'){const bx=x+.5,bz=z+.5,wy=HW+.02;
    if(r.done){B(M.box,'#8a5a2b',TRS(x+.5,HW+.05,z+.18,.7,.05,.18));for(const d of[-.28,.28])B(M.cyl,'#6b4423',TRS(x+.5+d,HW-.1,z+.12,.06,.22,.06))}}
   if(r.kind=='ore'){const bx=x+.7,bz=z+.3;
    for(const[dx,dz,hh,ww]of[[0,0,.42,.2],[.1,.09,.28,.15],[-.1,.06,.22,.13]]){B(M.rock,'#6f7480',TRS(bx+dx,h,bz+dz,ww,hh,ww,dx*9));B(M.pyr,'#f2c230',TRS(bx+dx,h+hh*.7,bz+dz,ww*.45,hh*.32,ww*.45,dx*5))}
    if(r.done){B(M.box,'#2a2420',TRS(x+.3,h,z+.65,.26,.24,.06));B(M.box,'#7a4a22',TRS(x+.3,h+.24,z+.66,.34,.05,.08));
     for(const d of[-.15,.15])B(M.box,'#7a4a22',TRS(x+.3+d,h,z+.66,.05,.25,.08));B(M.sph,'#f2c230',TRS(x+.5,h+.04,z+.75,.16,.08,.12))}}}
  for(const[x,z]of S.farms||[]){const h=tileTop(x,z);B(M.box,'#7a5532',TRS(x+.5,h,z+.5,.84,.03,.84));
   for(const d of[-.27,0,.27])B(M.box,'#c9b440',TRS(x+.5+d,h+.03,z+.5,.12,.07,.78));B(M.box,'#5a3c22',TRS(x+.14,h,z+.86,.05,.28,.05))}
  for(const[x,z]of S.ruins||[]){const h=tileTop(x,z);B(M.box,'#8d8a80',TRS(x+.5,h,z+.5,.72,.05,.72));
   for(const[dx,dz,hh]of[[-.22,-.2,.55],[.22,-.2,.36],[-.22,.2,.22],[.2,.22,.48]])B(M.cyl,'#b4ae9e',TRS(x+.5+dx,h+.05,z+.5+dz,.13,hh,.13));
   B(M.box,'#a49e8e',TRS(x+.42,h+.05,z+.5,.42,.1,.14,.6));B(M.box,'#b4ae9e',TRS(x+.2,h+.6,z+.3,.2,.06,.2));B(M.sph,'#5d8a3c',TRS(x+.62,h+.07,z+.62,.16,.08,.16));
   B(M.sph,'#ffd166',TRS(x+.5,h+.75,z+.5,.08,.08,.08))}
  for(const s of S.sites||[])bakeSite(B,s);
  for(const hu of S.huts||[])bakeHut(B,hu);
  for(const hb of S.harbours||[])bakeHarbour(B,hb);
  objBuf=makeBaked(it)}
 drawBaked(objBuf,.06)}
let fogSig='',fogClouds=null,fogDim=null;
// The fog lives in a small soft texture (4 texels per tile, blurred) that the shader reads: unexplored land is
// covered in drifting cloud, land you've seen but can't see now is dimmed, and every edge fades smoothly.
let fogTex=null,fogKey='';
const VTF=gl.getParameter(gl.MAX_VERTEX_TEXTURE_IMAGE_UNITS)>0;
function fogUpdate(){const on=!!(S&&S.fog&&S.explored&&S.visible);gl.uniform1f(U.uFogOn,on?1:0);gl.uniform1f(U.uFogV,on&&VTF?1:0);if(!on)return;
 const N=S.N,key=S.explored.join('')+'|'+S.visible.join('')+'|'+N;gl.activeTexture(gl.TEXTURE0);
 if(!fogTex){fogTex=gl.createTexture();gl.bindTexture(gl.TEXTURE_2D,fogTex);
  for(const[p,v]of[[gl.TEXTURE_MIN_FILTER,gl.LINEAR],[gl.TEXTURE_MAG_FILTER,gl.LINEAR],[gl.TEXTURE_WRAP_S,gl.CLAMP_TO_EDGE],[gl.TEXTURE_WRAP_T,gl.CLAMP_TO_EDGE]])gl.texParameteri(gl.TEXTURE_2D,p,v)}
 gl.bindTexture(gl.TEXTURE_2D,fogTex);gl.uniform1i(U.uFogT,0);gl.uniform1f(U.uN,N);gl.uniform1f(U.uNv,N);
 if(key!==fogKey){fogKey=key;const R=4,W=N*R,data=new Uint8Array(W*W*4),k2=2*.5*.5;
  const E=(x,y)=>(x<0||y<0||x>=N||y>=N)?0:S.explored[y][x]=='1'?1:0,V=(x,y)=>(x<0||y<0||x>=N||y>=N)?0:S.visible[y][x]=='1'?1:0;
  for(let ty=0;ty<W;ty++)for(let tx=0;tx<W;tx++){const px=(tx+.5)/R,pz=(ty+.5)/R,cx=Math.floor(px),cz=Math.floor(pz);let ws=0,e=0,v=0;
   for(let z=cz-1;z<=cz+1;z++)for(let x=cx-1;x<=cx+1;x++){const w=Math.exp(-((px-x-.5)**2+(pz-z-.5)**2)/k2);ws+=w;e+=w*E(x,z);v+=w*V(x,z)}
   const o=(ty*W+tx)*4;data[o]=e/ws*255;data[o+1]=v/ws*255;data[o+3]=255}
  gl.texImage2D(gl.TEXTURE_2D,0,gl.RGBA,W,W,0,gl.RGBA,gl.UNSIGNED_BYTE,data)}}
function noFog(fn){const on=!!(S&&S.fog);gl.uniform1f(U.uFogOn,0);gl.uniform1f(U.uFogV,0);try{fn()}finally{gl.uniform1f(U.uFogOn,on?1:0);gl.uniform1f(U.uFogV,on&&VTF?1:0)}}
function drawFog(t){}

// ---- minimap
const mini=document.getElementById('mini'),mg=mini.getContext('2d');let miniBase=null,miniKey='';
function drawMini(){if(!S)return;const N=S.N,W=mini.width,s=W/N;
 if(miniKey!==mapKey){miniKey=mapKey;miniBase=document.createElement('canvas');miniBase.width=miniBase.height=W;const b=miniBase.getContext('2d');
  const MC={'~':'#2a6a9e','.':'#76b05e','f':'#4f8a43','^':'#8f8a7f','r':'#4a9be0','i':'#cfe6f2'};for(let y=0;y<N;y++)for(let x=0;x<N;x++){b.fillStyle=MC[S.terrain[y][x]];b.fillRect(x*s,y*s,s+.5,s+.5)}}
 mg.setTransform(1,0,0,1,0,0);mg.clearRect(0,0,W,W);mg.fillStyle='#0f1318';mg.fillRect(0,0,W,W);const Z=miniZ(),O=miniFrozen||miniOrigin(Z);
 mg.setTransform(Z,0,0,Z,-O[0]*s*Z,-O[1]*s*Z);mg.drawImage(miniBase,0,0);
 for(const c of S.cities){if(c.owner==null)continue;mg.globalAlpha=.45;mg.fillStyle=S.kingdoms[c.owner].color;for(const[x,y]of c.area)mg.fillRect(x*s,y*s,s+.5,s+.5)}mg.globalAlpha=1;
 for(const c of S.cities){mg.fillStyle=c.owner==null?'#dddddd':S.kingdoms[c.owner].color;mg.strokeStyle='#000';mg.lineWidth=Math.max(1,s*.15);
  const r=c.capital?s*1.1:s*.8;mg.fillRect(c.x*s+s/2-r/2,c.y*s+s/2-r/2,r,r);mg.strokeRect(c.x*s+s/2-r/2,c.y*s+s/2-r/2,r,r)}
 mg.fillStyle='#ffe066';for(const f of S.fortunes||[]){mg.fillRect(f.x*s+s*.2,f.y*s+s*.2,s*.6,s*.6)}if(S.altar){mg.fillStyle='#5dffb0';mg.fillRect(S.altar.x*s,S.altar.y*s,s,s)}
 mg.fillStyle='#ffd166';for(const[x,y]of S.ruins||[]){mg.beginPath();mg.arc(x*s+s/2,y*s+s/2,Math.max(1.5,s*.3),0,7);mg.fill()}
 mg.lineWidth=2;for(const c of S.camps||[]){mg.strokeStyle=c.grave?(c.sealed?'#8d8a82':'#7dff6a'):'#ff5a3a';const cx=c.x*s+s/2,cy=c.y*s+s/2,d=Math.max(3,s*.5);mg.beginPath();mg.moveTo(cx-d,cy-d);mg.lineTo(cx+d,cy+d);mg.moveTo(cx+d,cy-d);mg.lineTo(cx-d,cy+d);mg.stroke()}
 if(S.quest&&S.quest.at){const[x,y]=S.quest.at;mg.strokeStyle='#ffcf3a';mg.lineWidth=2;mg.beginPath();mg.arc(x*s+s/2,y*s+s/2,Math.max(4,s*.8),0,7);mg.stroke()}
 for(const u of S.units){mg.fillStyle=S.kingdoms[u.owner].color;mg.beginPath();mg.arc(u.x*s+s/2,u.y*s+s/2,Math.max(1.5,s*.38),0,7);mg.fill()}
 if(S.fog){for(let y=0;y<N;y++)for(let x=0;x<N;x++){const e=S.explored[y][x]=='1',v=S.visible[y][x]=='1';if(!v){mg.fillStyle=e?'rgba(8,10,14,.45)':'rgba(40,48,58,.95)';mg.fillRect(x*s,y*s,s+.5,s+.5)}}}
 const h=cam.dist*.45;mg.strokeStyle='#ffd166';mg.lineWidth=2/Z;mg.strokeRect((cam.tx-h)*s,(cam.tz-h)*s,2*h*s,2*h*s);mg.setTransform(1,0,0,1,0,0)}
// minimap zoom: 1x shows the whole island, higher zooms follow the camera
const MINI_Z=[1,1.5,2,3,4];
function miniZ(){return MINI_Z[Math.max(0,Math.min(MINI_Z.length-1,OPT.miniZ||0))]}
function miniOrigin(Z){if(!S||Z<=1)return[0,0];const N=S.N,w=N/Z;return[Math.max(0,Math.min(N-w,cam.tx-w/2)),Math.max(0,Math.min(N-w,cam.tz-w/2))]}
function miniZoom(d){OPT.miniZ=Math.max(0,Math.min(MINI_Z.length-1,(OPT.miniZ||0)+d));saveOpts();document.getElementById('minizl').textContent=miniZ()+'×';miniFrozen=null;drawMini()}
let miniFrozen=null;   // while dragging on a zoomed minimap, keep the view still so it doesn't run away under the pointer
function miniJump(e){const r=mini.getBoundingClientRect(),Z=miniZ(),O=miniFrozen||miniOrigin(Z),N=S.N;
 TCAM=null;cam.tx=O[0]+(e.clientX-r.left)/r.width*N/Z;cam.tz=O[1]+(e.clientY-r.top)/r.height*N/Z;drawMini()}
mini.addEventListener('wheel',e=>{e.preventDefault();miniZoom(e.deltaY<0?1:-1)},{passive:false});
mini.addEventListener('pointerdown',e=>{e.preventDefault();miniFrozen=miniOrigin(miniZ());miniJump(e);const mv=ev=>miniJump(ev),up=()=>{miniFrozen=null;window.removeEventListener('pointermove',mv);window.removeEventListener('pointerup',up)};
 window.addEventListener('pointermove',mv);window.addEventListener('pointerup',up)});
setInterval(()=>{if(S)drawMini()},250);
setTimeout(()=>{document.getElementById('minizl').textContent=miniZ()+'×'},0);
// ---- saves
async function openSaves(){document.getElementById('sv').style.display='flex';document.getElementById('svname').value=`Day ${S?S.day:0} - ${new Date().toLocaleDateString()}`;
 document.getElementById('svmsg').textContent='';await listSaves()}
async function listSaves(){const r=await fetch('/saves');const L=await r.json();
 document.getElementById('svlist').innerHTML=L.length?L.map(x=>`<div class="srow"><div><b>${esc(x.name)}</b><div class="muted">day ${x.day} · ${x.map}×${x.map} · ${esc(x.kingdoms.join(', '))}${x.over?' · finished':''} · saved ${esc(x.saved_at||'')}</div></div>
  <button onclick='doLoad(${JSON.stringify(x.name)})'>Load</button></div>`).join(''):'<div class="muted">No saves yet.</div>'}
async function doSave(){const name=document.getElementById('svname').value;const r=await fetch('/save',{method:'POST',body:JSON.stringify({name})});const d=await r.json();
 document.getElementById('svmsg').innerHTML=d.ok?`<span class=ok>Saved (end of day ${d.day}).</span>`:`<span class=bad>${esc(d.error)}</span>`;listSaves()}
async function doLoad(name){if(!confirm('Load "'+name+'"? The current game is replaced (it is autosaved every few days).'))return;
 const r=await fetch('/load',{method:'POST',body:JSON.stringify({name})});const d=await r.json();
 if(d.ok){document.getElementById('sv').style.display='none';sel=null;mapKey=null;passedFor=null;poll()}else document.getElementById('svmsg').innerHTML=`<span class=bad>${esc(d.error)}</span>`}
let lastNotice='';
function afterState(){menuBoot();if(typeof TALK!='undefined'&&TALK&&!TALK.busy&&S.me){const d=(S.me.diplomacy||[]).find(x=>x.name===TALK.name),n=d?(d.talk||[]).length+'/'+S.me.my_turn:'';if(n!==TALK.n){TALK.n=n;const v=(document.getElementById('tkin')||{}).value;talkRender();const i=document.getElementById('tkin');if(i&&v)i.value=v}}try{tutWatch()}catch(e){console.error(e)}endCheck();soundEvents();const me=S.me;if(S.notice&&S.notice!==lastNotice){lastNotice=S.notice;toast(S.notice,true)}const play=document.getElementById('play');
 document.getElementById('revealbox').style.display=(S.humans&&S.humans.length)?'block':'none';
 if(!me){play.style.display=(S.humans&&S.humans.length)?'block':'none';
  if(play.style.display=='block'){document.getElementById('playin').innerHTML='<div class="muted">Spectator mode: untick "Show whole map" to see your own view and give orders.</div>';document.getElementById('msgs').style.display='none'}
  lastSig='';return}
 document.getElementById('msgs').style.display='block';play.style.display='block';
 if(sel&&sel.kind=='unit'&&!S.units.some(u=>u.id==sel.id&&u.owner==me.idx)&&!(me.units&&me.units[sel.id]&&me.units[sel.id].aboard!=null))sel=null;
 if(sel&&sel.kind!='unit'&&!me.cities.some(c=>c.x==sel.x&&c.y==sel.y))sel=null;
 // hot-seat: more than one human -> cover the screen until the next player is ready
 const multi=S.humans.length>1;
 if(multi&&!mySeat()&&me.my_turn&&passedFor!==me.idx){document.getElementById('passname').textContent=`${me.name}'s turn`;document.getElementById('pass').style.display='flex'}
 if(me.my_turn&&!wasMyTurn){toast(`Your turn - day ${S.day}`,true);if(OPT.turnSound)sfx('turn');if(!sel&&!TUT)nextUnitQuiet()}
 if(!me.my_turn&&wasMyTurn){sel=null;if(multi)passedFor=null}
 wasMyTurn=me.my_turn;document.title=(me.my_turn?'▶ Your turn · ':'')+'Iron Feud';
 renderPlay(false)}
// ---------------- the icon dock and its pop-ups
let POP=null,evRead=null;
function popToggle(n){POP=POP==n?null:n;popShow()}
function popClose(){POP=null;popShow()}
function popShow(){document.querySelectorAll('#pops .pop').forEach(p=>p.classList.toggle('open',p.id=='pop_'+POP));
 document.querySelectorAll('#dock button').forEach(b=>b.classList.toggle('on',b.dataset.pop==POP));if(POP=='events'&&S)evRead=evKey(S.events[S.events.length-1]);dockUpdate()}
const evKey=e=>e?e.day+'|'+e.text:'';
function dockUpdate(){if(!S||DEMO)return;const me=S.me,show=(n,on)=>{const b=document.querySelector(`#dock button[data-pop="${n}"]`);if(b)b.classList.toggle('hide',!on);if(!on&&POP==n)popClose()};
 show('chat',!!(S.humans&&S.humans.length));chatUpdate();
 show('quests',!!S.quests_on);show('relics',!!((S.relics||[]).length||S.relic_day));show('research',!!(me&&me.research));show('diplo',!!(me&&((me.diplomacy&&me.diplomacy.length)||(me.others&&me.others.length))));
 const E=S.events||[];if(evRead===null)evRead=evKey(E[E.length-1]);let n=0;if(POP!='events'){for(let i=E.length-1;i>=0&&evKey(E[i])!==evRead;i--)n++}else evRead=evKey(E[E.length-1]);
 const be=document.getElementById('bdg_events');be.textContent=n>99?'99+':n;be.classList.toggle('on',n>0);
 const bd=document.getElementById('bdg_diplo'),m=me?(me.inbox||[]).length+((me.diplomacy||[]).filter(d=>d.offer_in).length):0;bd.textContent=m;bd.classList.toggle('on',m>0&&POP!='diplo');
 document.getElementById('bdg_world').classList.toggle('on',!!((S.victory||[]).length||S.world_event)&&POP!='world');
 document.getElementById('bdg_research').classList.toggle('on',!!(me&&me.my_turn&&me.research&&!me.researched_today)&&POP!='research');
 const play=document.getElementById('play');document.getElementById('selcard').style.display=play.style.display=='none'?'none':''}
function selFold(){document.getElementById('selcard').classList.toggle('fold')}
function nextUnitQuiet(){const me=S.me;const id=Object.keys(me.units).find(id=>{const u=me.units[id];return u.moves.length||u.attacks.length||u.capture});if(id)sel={kind:'unit',id:+id}}

function renderPlay(force){const me=S.me;if(!me)return;
 const sig=JSON.stringify([me,sel,S.day,S.over]);if(!force&&sig==lastSig)return;lastSig=sig;
 const k=S.kingdoms[me.idx];const play=document.getElementById('play');play.className=me.my_turn?'turn':'';
 let h=`<div class="hd"><div><span class="big2" style="color:${readable(k.color)}">${esc(me.name)}</span> <span class="muted">(you)</span></div>
  <div class="row"><span>⭐ ${me.stars} (+${me.income}/day)</span><span title="Food raises your troop limit">🍞 ${me.food}</span><span title="Ironlings / troop limit (4 + 2 per city + food)">🫧 ${me.units_n}/${me.cap}</span></div></div>`;
 if(me.status)h+=`<div class="dip">${esc(me.status)}</div>`;
 if(me.fealty&&!S.over&&k.alive)h+=fealtyHTML(me);
 if(me.can_declare&&!S.over&&k.alive)h+=`<div class="btns"><button class="rebel" ${(!me.my_turn||me.declare_block)?'disabled':''} title="${esc(me.declare_block||'Break free from your liege')}"
   onclick="if(confirm('Declare independence? You will be at war with the empire. Other vassals will pick a side by their loyalty.'))act({declare:'independence'})">⚔ Declare independence</button>${me.declare_block?`<span class="muted"> ${esc(me.declare_block)}</span>`:''}</div>`;
 if(S.over)h+=`<div class="hint">The war is over.</div>`;
 else if(!k.alive)h+=`<div class="hint">Your kingdom has fallen. You can keep watching.</div>`;
 else if(!me.my_turn){const ws=(S.seats||[]).find(s2=>s2.idx===S.waiting_for);h+=`<div class="muted" style="margin-top:6px">⏳ ${ws?`Waiting for <b style="color:${ws.color}">${esc(ws.player||ws.name)}</b> (${esc(ws.name)})`:'Waiting for the other kingdoms…'} (day ${S.day})${S.paused?' - press Play to continue':''}</div>`}
 else h+=`<div class="hint">▶ Your turn - day ${S.day}</div><div class="btns"><button onclick="nextUnit()">Next Ironling</button><button class="endt" onclick="endTurn()">End turn ⏎</button></div>`;
 if(sel&&sel.kind=='unit'&&me.units[sel.id]&&me.units[sel.id].aboard!=null){const inf=me.units[sel.id],sh=S.units.find(q=>q.id==inf.aboard),c=sh&&(sh.cargo||[]).find(q=>q.id==sel.id);
  if(sh&&c){h+=`<div class="sel">${esc(c.name||uname(c.type))} <span class="muted">#${c.id} · ${uname(c.type)}</span>${c.rank?' '+'⭐'.repeat(c.rank):''} · hp ${c.hp}/${c.maxhp}
   <div class="hint">⚓ Aboard your warship. ${inf.moved?'It climbed aboard today - it can land from tomorrow.':inf.moves.length?'Click a <span style="color:#4ade80">green</span> tile next to the ship to land. It can still attack after landing.':'Sail the ship next to free land to put it ashore.'}</div>
   <div class="btns"><button onclick="sel={kind:'unit',id:${sh.id}};renderPlay(true)">◂ Back to the warship</button></div></div>`}}
 else if(sel&&sel.kind=='unit'){const u=S.units.find(q=>q.id==sel.id),inf=me.units[sel.id];
  if(u&&inf){const ui=(S.unit_info||{})[u.type]||{};h+=`<div class="sel">${utitle(u)} <span class="muted">#${u.id}</span>${u.rank?' '+'⭐'.repeat(u.rank):''} · hp ${u.hp}/${u.maxhp} <span class="muted">${u.hero?(u.weak?'· ⚠ half strength until your first secret mission is done':'· 👑 full power'):u.type=='builder'?'· 🔨 builds, never fights':ui.unique?'· ★ special troop (no ranks)':`· victories ${u.xp||0}${u.rank<3?` (${['Veteran at 2','Hero at 5','Lord at 8'][u.rank||0]})`:''}`}</span>
   ${u.relic?`<div style="color:${RELIC_COL[u.relic]||'#fff'}">✨ Carries ${esc(((S.relics||[]).find(r=>r.key==u.relic)||{}).name||u.relic)} <span class="muted">(${esc(((S.relics||[]).find(r=>r.key==u.relic)||{}).gives||'')})</span></div>`:''}<div class="muted">atk ${inf.atk} · def ${inf.df} · move ${inf.move} · range ${inf.rng}</div>${ui.unique?`<div class="muted" style="color:#e6d8b8">${esc(ui.desc)}</div>`:''}`;
   const tips=[];if(inf.moves.length)tips.push('<span style="color:#4ade80">green</span> = move');if(inf.attacks.length)tips.push('<span style="color:#f87171">red</span> = attack');
   if(me.my_turn)h+=`<div class="hint">${tips.length?'Click a tile: '+tips.join(', '):(inf.capture?'':'This Ironling is done for today.')}</div>`;
   if(inf.move_or_shoot&&me.my_turn&&!inf.acted)h+=`<div class="hint">🏹 Archers either move <b>or</b> shoot each turn - ${inf.moved?'it has moved, so no shot this turn':'shoot first if a red tile is in reach'}.</div>`;
   if(S.egg&&S.egg.carrier==u.id)h+=`<div class="hint">🥚 Carrying the dragon egg - get it to your capital!</div>`;
   if(inf.lord&&me.my_turn&&me.fealty)h+=`<div class="btns"><button style="background:#7c561a" ${inf.grant_block?'disabled':''} title="${esc(inf.grant_block||'')}" onclick="if(confirm('Grant this village to your Lord? It becomes a vassal kingdom that pays you tribute.'))act({grant:${u.id}})">👑 Grant this village to the Lord</button></div>${inf.grant_block?`<div class="muted">${esc(inf.grant_block)}</div>`:''}`;
   if(inf.capture&&me.my_turn)h+=`<div class="btns"><button style="background:#2e8b57" onclick="act({unit:${u.id},capture:true})">🏳 Capture this city</button></div>`;
   if(inf.claim&&me.my_turn)h+=`<div class="btns"><button style="background:#6b4fb0" onclick="act({unit:${u.id},claim:true})">✨ Claim the relic</button></div>`;
   if(inf.sacrifice&&me.my_turn)h+=`<div class="btns"><button style="background:#2f5a46" onclick="if(confirm('Give this Ironling to Cthulhu? It is gone for good. The first kingdom to give 3 wins the Idol of Cthulhu.'))act({unit:${u.id},sacrifice:true})">🐙 Sacrifice at the Drowned Altar (${(S.altar&&S.altar.offered&&S.altar.offered[me.idx])||0}/3)</button></div>`;
   else if(me.my_turn&&S.relics_awake&&(S.relics||[]).some(r=>r.carrier==null&&r.x==u.x&&r.y==u.y)&&!inf.can_claim)h+=`<div class="muted">Only a Hero (5 victories), a Lord or your named Hero can claim this relic.</div>`;
   if(u.type=='builder'&&me.my_turn&&inf.camps&&inf.camps.length)h+=`<div class="muted" style="margin-top:6px">Start a camp out here:</div><div class="btns">${inf.camps.map(c=>`<button ${me.stars<c.cost?'disabled':''} onclick="act({build:'camp',at:[${c.x},${c.y}]})">${SITE_IC[c.kind]} ${SITE_NM[c.kind]} [${c.x},${c.y}] ${c.cost}★</button>`).join('')}</div>`;
   if(u.afloat)h+=`<div class="hint">⛵ In a boat: one troop per boat. Sails 3 tiles, can step ashore anywhere, but defends at only x0.6.</div>`;
   if((inf.boards||[]).length&&me.my_turn)h+=`<div class="hint">⚓ A warship with room is in reach: click the <span style="color:#38bdf8">blue</span> tile to climb aboard.</div>`;
   if(u.type=='warship'){const cg=u.cargo||[];h+=`<div class="hint">⚓ A warship: sails 3, shoots 2 tiles (also after moving), and never leaves the water. It carries up to ${u.hold||3} troops: move a troop onto it from next to it.</div>`;
    h+=`<div class="muted" style="margin-top:6px">🪖 Aboard ${cg.length}/${u.hold||3}${cg.length?' - pick one to land it:':' - empty'}</div>`;
    if((inf.boarding||[]).length&&me.my_turn)h+=`<div class="btns">${inf.boarding.map(b=>`<button style="background:#7a3b8f" title="Your marines storm the enemy ship: win and it's yours, lose and one of them falls" onclick="act({unit:${u.id},board:[${b.x},${b.y}]})">⚔ Board the ship at [${b.x},${b.y}] - ${b.odds}% chance</button>`).join('')}</div>`;
    if(u.burn)h+=`<div class="hint" style="color:#ffb066">🔥 On fire: loses 2 health a day for ${u.burn} more day${u.burn==1?'':'s'}.</div>`;
    if(cg.length)h+=`<div class="btns">${cg.map(c=>{const ci=me.units[c.id]||{};return `<button title="${ci.moved?'Boarded today - can land tomorrow':(ci.moves||[]).length?'Choose where to land':'No free land next to the ship'}" onclick="sel={kind:'unit',id:${c.id}};renderPlay(true)">${uname(c.type)}${c.name?' '+esc(c.name):''} · ${c.hp}/${c.maxhp}${ci.moved?' ⏳':(ci.moves||[]).length?' ▸ Land':''}</button>`}).join('')}</div>`}
   else if(u.type=='scout_ship')h+=`<div class="hint">🔭 A scout ship: sails 5 and sees 4 tiles, but can't attack. Keep it away from warships.</div>${u.burn?`<div class="hint" style="color:#ffb066">🔥 On fire for ${u.burn} more day${u.burn==1?'':'s'}.</div>`:''}`;
   else if(u.type=='monk'){const pts=(inf.heals||[]);h+=`<div class="hint">✚ A monk: ${pts.length&&!inf.acted?'click a <span style="color:#facc15">gold</span> tile to heal that Ironling (25-90% of its health)':'stand it next to a hurt Ironling of yours to heal it'}.</div>`}
   else if(me.my_turn&&(S.harbours||[]).some(hb=>hb.x==u.x&&hb.y==u.y&&hb.owner==me.idx)&&u.type!='builder')h+=`<div class="hint">⚓ On your harbour: the water tiles in reach are where it can sail.</div>`;
   if(u.type=='builder'&&me.my_turn)h+=`<div class="hint">🔨 Stand a Builder in a city's area, then pick the city to build. Projects only move on while a Builder stays there.</div>`;
   h+='</div>'}}
 if(sel&&(sel.kind=='city'||sel.kind=='tower'||sel.kind=='farm'||sel.kind=='hut'||sel.kind=='harbour')){const c=me.cities.find(c=>c.x==sel.x&&c.y==sel.y);
  if(c){const why=c.trained?'already trained today':c.occupied?'move the Ironling off the city first':me.units_n>=me.cap?'unit limit reached':(c.sieged&&c.siege_rule)?'under siege - no training while an enemy is next to the city':'';
   h+=`<div class="sel"><b>${esc(c.name)}</b>${c.capital?' 👑':''}<div class="muted">walls ${c.wall}/${c.wallmax||15} · towers ${c.towers}/2${c.sieged?' · <span style="color:#f87171">under siege</span>':''}</div>`;
   if(c.project)h+=`<div class="hint">🔨 Building a <b>${esc(c.project.kind)}</b>${c.project.at[0]!=c.x||c.project.at[1]!=c.y?` at [${c.project.at}]`:''}: ${c.project.left} day${c.project.left==1?'':'s'} of work left${c.builder?'':' - <span style="color:#f87171">no Builder here, so the work has stopped</span>'}</div>`;
   else if(!c.builder)h+=`<div class="muted" style="color:#e0b070">🔨 No Builder in this city's area - move one here (or train one) to build.</div>`;
   if(me.my_turn){h+=`<div class="muted" style="margin-top:6px">Train an Ironling${why?' - '+why:''}:</div><div class="btns">`;
    for(const t of(me.trainable||['warrior','horseman','archer','defender','knight'])){const cost=(c.train_costs||me.costs)[t];const sp=t==me.special;
     if((t=='warship'||t=='scout_ship')&&!c.harbour&&!me.sailing)continue;
     const tb=t=='warship'?c.warship_block:t=='scout_ship'?c.scout_block:(me.train_block||{})[t];
     h+=`<button ${sp?'class="spbtn"':''} title="${esc(tb||(sp?uname(t)+' - '+((S.unit_info[t]||{}).desc||''):t=='builder'?'Builders build walls, towers, farms, harvests, camps and wonders':t=='monk'?'Monks heal a hurt Ironling next to them by 25-90% of its health':t=='scout_ship'?'Fast scout ship: sails 5, sees far, cannot attack':''))}" ${(!c.can_train||me.stars<cost||tb)?'disabled':''} onclick="act({train:'${t}',city:[${c.x},${c.y}]})">${sp?'★ ':t=='builder'?'🔨 ':t=='monk'?'✚ ':t=='scout_ship'?'🔭 ':''}${uname(t)} ${cost}★${t=='knight'?' +1⛓':t=='warship'?' +2🪵':t=='scout_ship'?' +1🪵':''}${tb?' 🔒':''}</button>`}
    const nb=!c.builder,wwhy=c.built?'this city is already building something':nb?'needs a Builder in the city area':c.wall>=(c.wallmax||15)?'walls are full':c.sieged?'enemy next to the city':'';
    h+=`</div><div class="muted" style="margin-top:6px">Build${c.built?' - one project at a time':''}:</div><div class="btns">
     <button ${(!c.can_wall||nb||me.stars<me.costs.wall)?'disabled':''} title="${wwhy}" onclick="act({build:'wall',city:[${c.x},${c.y}]})">🧱 ${c.wall>0?'Repair':'Build'} walls ${me.costs.wall}★</button>
     <button ${(!c.tower_spots.length||nb||me.stars<me.costs.tower)?'disabled':''} title="${nb?'needs a Builder in the city area':''}" onclick="sel={kind:'tower',x:${c.x},y:${c.y}};renderPlay(true)">🗼 Build tower ${me.costs.tower}★</button>
     ${c.capital&&me.wonders_on?(c.wonder?'<span class="muted">🗿 Your wonder stands here</span>':(()=>{const R=S.rules||{},ws=R.wonder_stone||0,wi=R.wonder_iron||0,res=me.res||{},short=me.stars<me.costs.wonder||(res.stone||0)<ws||(res.iron||0)<wi;
      return `<button ${(!c.can_wonder||nb||short)?'disabled':''} title="Needs ${me.costs.wonder}★, ${ws} stone and ${wi} iron. ${R.wonder_build||5} days of Builder work, then it must stand ${R.wonder_days} days. Every kingdom is told, your treaties are torn up and nobody will make peace with you."
       onclick="if(confirm('Start a wonder? It costs ${me.costs.wonder} stars, ${ws} stone and ${wi} iron, takes ${R.wonder_build||5} days of Builder work, and must then stand for ${R.wonder_days} days.\\n\\nEVERY kingdom will be told at once. Your treaties are torn up and the whole island will come for your capital.'))act({build:'wonder',city:[${c.x},${c.y}]})">🗿 Build wonder ${me.costs.wonder}★ ${ws}🪨 ${wi}⛓</button>`})()):''}</div>`;
    const ic={fruit:'🍎',fish:'🐟',ore:'⛏'},gain={fruit:'+1 food',fish:'+1 food',ore:'+1★/day, +1⛓ every 3 days'};
    if(c.harvest.length||c.farm_spots.length||(c.camp_spots||[]).length||(c.hut_spots||[]).length||(me.sailing&&!c.harbour&&(c.harbour_spots||[]).length)){h+=`<div class="muted" style="margin-top:6px">Grow (food ${c.food} here):</div><div class="btns">`;
     for(const r of c.harvest)h+=`<button ${(me.stars<r.cost||nb)?'disabled':''} title="${gain[r.kind]}" onclick="act({build:'harvest',at:[${r.x},${r.y}]})">${ic[r.kind]} Harvest ${r.kind} ${r.cost}★ <span class="muted">(${gain[r.kind]})</span></button>`;
     for(const r of c.camp_spots||[])h+=`<button ${(me.stars<r.cost||nb)?'disabled':''} title="+1 ${({lumber:'wood',quarry:'stone',mine:'iron'})[r.kind]} a day" onclick="act({build:'camp',at:[${r.x},${r.y}]})">${SITE_IC[r.kind]} ${SITE_NM[r.kind]} ${r.cost}★ <span class="muted">(+1 ${({lumber:'wood',quarry:'stone',mine:'iron'})[r.kind]}/day)</span></button>`;
     if(c.farm_spots.length)h+=`<button ${(me.stars<me.farm_cost||nb)?'disabled':''} onclick="sel={kind:'farm',x:${c.x},y:${c.y}};renderPlay(true)">🌾 Build farm ${me.farm_cost}★ <span class="muted">(+${me.farm_food||1} food)</span></button>`;
     if(me.sailing&&!c.harbour&&(c.harbour_spots||[]).length)h+=`<button ${(me.stars<(me.harbour_cost||5)||nb)?'disabled':''} title="Troops on the harbour can sail out in boats; the city can train warships" onclick="sel={kind:'harbour',x:${c.x},y:${c.y}};renderPlay(true)">⚓ Harbour ${me.harbour_cost||5}★</button>`;
     if((c.hut_spots||[]).length)h+=`<button ${(me.stars<(me.hut_cost||2)||nb)?'disabled':''} title="Next to fish: +1 food a day. Next to water: a 50/50 chance each day. Away from water: nothing." onclick="sel={kind:'hut',x:${c.x},y:${c.y}};renderPlay(true)">🛖 Fishing hut ${me.hut_cost||2}★ <span class="muted">(${c.huts||0}/2)</span></button>`;
     h+='</div>'}
    if(sel.kind=='tower')h+=`<div class="hint">Click a <span style="color:#60a5fa">blue</span> tile in the city area to place the tower.</div>`;
    if(sel.kind=='farm')h+=`<div class="hint">Click a <span style="color:#facc15">yellow</span> tile next to the city to place the farm.</div>`;
    if(sel.kind=='harbour')h+=`<div class="hint">Click a <span style="color:#38bdf8">light blue</span> shore tile to build the harbour.</div>`;
    if(sel.kind=='hut')h+=`<div class="hint">Click a tile for the fishing hut: <span style="color:#22d3ee">cyan</span> = fish nearby (+1 food a day), <span style="color:#60a5fa">blue</span> = open water (50/50 each day), <span style="color:#9ca3af">grey</span> = no water (nothing).</div>`}
   h+='</div>'}}
 if(!sel&&me.my_turn)h+=`<div class="sel muted">Click one of your Ironlings or cities to give it orders.</div>`;
 if(me.hero&&!S.over&&k.alive&&!S.tutorial)h+=`<div class="muted" style="margin-top:6px">👑 ${esc(me.hero.name)}: ${!me.hero.alive?(me.hero.back?`fallen - returns to your capital on day ${me.hero.back}`:'fallen'):me.hero.ready?'<span class="ok">full power</span>':'half strength until your first secret mission is done'}</div>`;
 if(me.team&&S.teams)h+=`<div class="muted" style="margin-top:6px">🤝 Team ${me.team} with ${S.kingdoms.map((kk,j)=>j!=me.idx&&S.teams[j]==me.team?`<b style="color:${readable(kk.color)}">${esc(kk.name)}</b>`:'').filter(Boolean).join(', ')} - you share what you see and win together.</div>`;
 const openD=x=>x.replace(/<details class="rbox"[^>]*>/,'<details class="rbox" open>');
 document.getElementById('research').innerHTML=(!S.over&&k.alive&&me.research)?openD(researchHTML(me)):'<div class="muted">Nothing to research right now.</div>';
 document.getElementById('treaties').innerHTML=(!S.over&&k.alive&&me.diplomacy&&me.diplomacy.length)?openD(treatyHTML(me)):'';
 document.getElementById('playin').innerHTML=h;dockUpdate();
 const to=document.getElementById('msgto'),opts=me.others.join('|');if(to.dataset.o!==opts){to.innerHTML=me.others.map(n=>`<option>${esc(n)}</option>`).join('');to.dataset.o=opts}
 document.getElementById('inbox').innerHTML=me.inbox.length?'<div class="muted">Messages this turn:</div>'+me.inbox.map(m=>`<div class="msg">✉ <b>${esc(m.from)}</b>: ${esc(m.text)}</div>`).join(''):''}
window.addEventListener('keydown',e=>{if(e.target.tagName=='INPUT'||e.target.tagName=='SELECT')return;
 if(!menuOpen&&!e.ctrlKey&&!e.metaKey&&!e.altKey){const P2={e:'events',k:'kingdoms',v:'world',q:'quests',r:'research',t:'diplo',g:'game'}[e.key.toLowerCase()];
  if(P2){const b=document.querySelector(`#dock button[data-pop="${P2}"]`);if(b&&!b.classList.contains('hide')){popToggle(P2);e.preventDefault();return}}
  if(e.key=='Escape'&&POP){popClose();e.preventDefault();return}}
 if(e.key=='Enter'&&S&&S.me&&S.me.my_turn)endTurn();if(e.key=='n'||e.key==' '){e.preventDefault();nextUnit()}if(e.key=='Escape'){sel=null;renderPlay(true)}});
// ---------------------------------------------------------------- settings screen
const PRESETS={
 'You (human player)':{provider:'human',base_url:'',api_key_env:'',model:''},
 'Built-in bot (free)':{provider:'bot',base_url:'',api_key_env:'',model:''},
 'Claude (Anthropic)':{provider:'anthropic',base_url:'https://api.anthropic.com',api_key_env:'ANTHROPIC_API_KEY'},
 'OpenAI':{provider:'openai',base_url:'https://api.openai.com/v1',api_key_env:'OPENAI_API_KEY'},
 'Grok (xAI)':{provider:'openai',base_url:'https://api.x.ai/v1',api_key_env:'XAI_API_KEY'},
 'OpenRouter':{provider:'openai',base_url:'https://openrouter.ai/api/v1',api_key_env:'OPENROUTER_API_KEY'},
 'Ollama (local)':{provider:'openai',base_url:'http://localhost:11434/v1',api_key_env:'',model:'llama3.1:8b'},
 'LM Studio (local)':{provider:'openai',base_url:'http://localhost:1234/v1',api_key_env:'',model:''}};
function modeUI(){const reb=document.getElementById('g_mode').value=='rebellion';document.querySelectorAll('.rebonly').forEach(e=>e.style.display=reb?'':'none');
 if(CFG){const sel=document.getElementById('g_liege'),v=sel.value||String(CFG.liege);readKSafe();
  sel.innerHTML='<option value="-1">Automatic (first AI kingdom)</option>'+CFG.kingdoms.map((k,i)=>`<option value="${i}">${esc(k.name)} (${esc((CIVS[k.civ]||{}).people||'')})</option>`).join('');sel.value=v}}
function readKSafe(){try{if(document.querySelectorAll('.kc').length==CFG.kingdoms.length)readK()}catch(e){}}
const GKEYS=['turn_timer','tribute_percent','rebel_hold_days','autosave_days','map_size','villages','max_days','egg_day','hatch_days','turn_delay_seconds','max_ai_calls_per_kingdom','max_output_tokens','request_timeout_seconds','domination_share','domination_days','wonder_cost','wonder_days'];
const BKEYS=['win_domination','win_wonder','eggs','siege_blocks_training','quests','vassals','barbarians','world_events','seasons'];
let CFG=null,KEYSET={};
async function openSettings(){const r=await fetch('/config');const d=await r.json();CFG=JSON.parse(JSON.stringify(d.config));KEYSET=d.keys_set;
 document.getElementById('cfgpath').textContent=d.config_path;for(const k of GKEYS)document.getElementById('g_'+k).value=CFG[k];document.getElementById('g_allow_phones').checked=!!CFG.allow_phones;for(const k of BKEYS)document.getElementById('g_'+k).checked=!!CFG[k];
 document.getElementById('g_mode').value=CFG.mode||'standard';document.getElementById('g_liege').value=String(CFG.liege);
 renderK();document.getElementById('g_liege').value='';modeUI();document.getElementById('g_liege').value=String(CFG.liege??-1);document.getElementById('savemsg').textContent='';document.getElementById('set').style.display='flex'}
function closeSettings(){document.getElementById('set').style.display='none'}
const CIVS=/*__CIVS__*/null,CIV_ORDER=Object.keys(CIVS||{}).filter(c=>c!='barbarians'&&c!='undead');   // barbarians and the undead are never a player civilization
function setCiv(i,civ){readK();const k=CFG.kingdoms[i],old=CIVS[k.civ];
 // swap with whoever already has this civilization so every kingdom stays unique
 const other=CFG.kingdoms.find((o,j)=>j!=i&&o.civ==civ);
 const restyle=(kk,from,to)=>{if(!from||kk.name==from.leader||kk.name==from.full||!kk.name)kk.name=to.leader;if(!from||kk.color==from.color)kk.color=to.color};
 if(other){restyle(other,CIVS[civ],old);other.civ=k.civ}
 restyle(k,old,CIVS[civ]);k.civ=civ;renderK()}
function readK(){document.querySelectorAll('.kc').forEach((el,i)=>{const k=CFG.kingdoms[i];for(const f of['name','color','provider','model','base_url','api_key_env'])k[f]=el.querySelector('[data-f='+f+']').value;
 k._key=el.querySelector('[data-f=key]').value})}
function renderK(){setTimeout(()=>{if(document.getElementById('g_mode'))modeUI()},0);const box=document.getElementById('kcs');box.innerHTML=CFG.kingdoms.map((k,i)=>{const env=k.api_key_env;const st=['bot','human'].includes(k.provider)?'':env?(KEYSET[env]?'<span class=ok>key saved ✓</span>':'<span class=bad>no key saved</span>'):'<span class=muted>no key needed</span>';
 const cv=CIVS[k.civ]||{};
 return `<div class="kc" style="border-color:${k.color}"><div class="grid">
 <label>Civilization<select onchange="setCiv(${i},this.value)">${CIV_ORDER.map(c=>`<option value="${c}" ${k.civ==c?'selected':''}>${CIVS[c].people}</option>`).join('')}</select></label>
 <label>Name<input data-f="name" value="${esc(k.name)}"></label>
 <div class="muted" style="grid-column:1/-1;font-size:11px">Capital: <b>${esc(cv.capital||'')}</b> · 🏛 ${esc(cv.bonus||'')}</div>
 <label>Colour<input data-f="color" type="color" value="${esc(k.color)}"></label>
 <label>Provider<select data-f="provider" onchange="readK();renderK()">${['human','bot','anthropic','openai'].map(p=>`<option value="${p}" ${k.provider==p?'selected':''}>${{human:'You (human player)',bot:'Built-in bot (free)',anthropic:'Anthropic API',openai:'OpenAI-compatible API'}[p]}</option>`).join('')}</select></label>
 <label>Model ID<input data-f="model" value="${esc(k.model)}" placeholder="e.g. claude-fable-5-2"></label>
 <label>API address (base URL)<input data-f="base_url" value="${esc(k.base_url)}"></label>
 <label>Key variable name<input data-f="api_key_env" value="${esc(k.api_key_env)}" placeholder="blank for local models"></label>
 <label>API key ${st}<input data-f="key" type="password" value="${esc(k._key||'')}" placeholder="paste to save or replace" autocomplete="off"></label></div>
 <div class="presets">Quick setup: ${Object.keys(PRESETS).map(p=>`<button onclick="preset(${i},'${p}')">${p}</button>`).join('')}</div>
 <div style="margin-top:6px"><button onclick="testK(${i})">Test connection</button> <span id="tr${i}" class="note"></span>
 ${CFG.kingdoms.length>2?`<button onclick="readK();CFG.kingdoms.splice(${i},1);renderK()" style="float:right;background:#6b2b2b">Remove</button>`:''}</div></div>`}).join('')}
function preset(i,p){readK();Object.assign(CFG.kingdoms[i],PRESETS[p]);if(PRESETS[p].model===undefined&&!CFG.kingdoms[i].model)CFG.kingdoms[i].model='';renderK()}
function newKingdom(){const used=new Set(CFG.kingdoms.map(k=>k.civ));const c=CIV_ORDER.find(c=>!used.has(c));
 return{name:CIVS[c].leader,civ:c,color:CIVS[c].color,provider:'bot',model:'',base_url:'',api_key_env:''}}
function addKingdom(){readK();if(CFG.kingdoms.length>=8)return alert('8 kingdoms is the maximum.');CFG.kingdoms.push(newKingdom());renderK()}
function preset2(kind){readK();const P=kind=='campaign'?
  {map_size:48,villages:36,max_days:500,domination_share:50,domination_days:20,wonder_cost:500,wonder_days:30,autosave_days:5,n:6}:
  {map_size:16,villages:8,max_days:150,domination_share:60,domination_days:10,wonder_cost:350,wonder_days:20,autosave_days:5,n:4};
 for(const k in P)if(k!='n')document.getElementById('g_'+k).value=P[k];
 document.getElementById('g_win_domination').checked=true;document.getElementById('g_win_wonder').checked=true;
 while(CFG.kingdoms.length<P.n)CFG.kingdoms.push(newKingdom());
 if(CFG.kingdoms.length>P.n&&confirm(`This preset uses ${P.n} kingdoms. Remove the last ${CFG.kingdoms.length-P.n}?`))CFG.kingdoms.length=P.n;
 renderK()}
async function testK(i){readK();const el=document.getElementById('tr'+i);el.textContent='testing…';el.className='note';const k=CFG.kingdoms[i];
 try{const r=await fetch('/test',{method:'POST',body:JSON.stringify({kingdom:k,key:k._key||''})});const d=await r.json();
  el.innerHTML=d.ok?`<span class=ok>✓ working</span> — reply: ${esc(d.reply)}`:`<span class=bad>✗ ${esc(d.error)}</span>`}catch(e){el.innerHTML='<span class=bad>✗ could not reach the game</span>'}}
async function saveSettings(){readK();const cfg=JSON.parse(JSON.stringify(CFG));for(const k of GKEYS)cfg[k]=Number(document.getElementById('g_'+k).value);cfg.allow_phones=document.getElementById('g_allow_phones').checked;for(const k of BKEYS)cfg[k]=document.getElementById('g_'+k).checked;
 cfg.mode=document.getElementById('g_mode').value;cfg.liege=Number(document.getElementById('g_liege').value);
 const keys={};for(const k of CFG.kingdoms){if(k._key&&k.api_key_env)keys[k.api_key_env]=k._key}
 for(const k of cfg.kingdoms)delete k._key;
 const missing=CFG.kingdoms.filter(k=>!['bot','human'].includes(k.provider)&&k.api_key_env&&!KEYSET[k.api_key_env]&&!k._key).map(k=>k.name);
 if(missing.length&&!confirm('No API key saved for: '+missing.join(', ')+'. They will fall back to the built-in bot. Save anyway?'))return;
 const r=await fetch('/config',{method:'POST',body:JSON.stringify({config:cfg,keys})});const d=await r.json();
 if(d.ok){closeSettings();mapKey=null;poll()}else document.getElementById('savemsg').innerHTML='<span class=bad>'+esc(d.error)+'</span>'}
// ---------------------------------------------------------------- player options and profile (kept in this browser)
const LS={get(k,d){try{const v=localStorage.getItem('ironfeud.'+k);return v?Object.assign({},d,JSON.parse(v)):Object.assign({},d)}catch(e){return Object.assign({},d)}},
 set(k,v){try{localStorage.setItem('ironfeud.'+k,JSON.stringify(v))}catch(e){}}};
Object.assign(MP,LS.get('mp',{tok:'',name:'',chatSeen:0}));const mpSave=()=>LS.set('mp',{tok:MP.tok,name:MP.name,chatSeen:MP.chatSeen});
const OPT=LS.get('opts',{master:80,music:45,fx:80,mute:false,res:'high',names:true,hp:'always',water:true,menubg:true,confirmEnd:true,turnSound:true,speed:0.6});
if(OPT.daynight===undefined)OPT.daynight=true;if(OPT.voice===undefined)OPT.voice=true;if(OPT.amb===undefined)OPT.amb=60;if(OPT.touch1===undefined)OPT.touch1='pan';if(OPT.areas===undefined)OPT.areas='selected';if(OPT.weather===undefined)OPT.weather=true;if(OPT.cb===undefined)OPT.cb=false;
const PROFILE=LS.get('profile',{civ:'romans',people:'',hero:'',capital:'',color:''});
const SETUP=LS.get('setup',{});
showNames=OPT.names;
function saveOpts(){LS.set('opts',OPT);auVol()}

// ---------------------------------------------------------------- sound: made on the fly with Web Audio, no sound files
const AU={ctx:null};
document.addEventListener('visibilitychange',()=>{if(document.hidden){voxStop();if(AU.ctx&&AU.ctx.state=='running')AU.ctx.suspend().catch(()=>{})}
 else if(AU.ctx&&AU.ctx.state!='running'&&!OPT.mute)AU.ctx.resume().catch(()=>{})});
addEventListener('pagehide',()=>{voxStop();if(AU.ctx)AU.ctx.suspend().catch(()=>{})});
addEventListener('pageshow',()=>{if(AU.ctx&&!document.hidden&&!OPT.mute)AU.ctx.resume().catch(()=>{})});
function auInit(){
 if(AU.ctx){if(AU.ctx.state=='suspended'&&!document.hidden)AU.ctx.resume();return}
 try{const C=window.AudioContext||window.webkitAudioContext;if(!C)return;const c=new C();AU.ctx=c;
  AU.master=c.createGain();AU.master.connect(c.destination);
  AU.music=c.createGain();AU.music.connect(AU.master);AU.brass=c.createBiquadFilter();AU.brass.type='lowpass';AU.brass.frequency.value=1100;AU.brass.Q.value=.7;AU.brass.connect(AU.music);AU.fx=c.createGain();AU.fx.connect(AU.master);
  AU.echo=c.createDelay(1);AU.echo.delayTime.value=.31;const fb=c.createGain();fb.gain.value=.3;const wet=c.createGain();wet.gain.value=.45;
  AU.echo.connect(fb);fb.connect(AU.echo);AU.echo.connect(wet);wet.connect(AU.music);
  const b=c.createBuffer(1,c.sampleRate,c.sampleRate),d=b.getChannelData(0);for(let i=0;i<d.length;i++)d[i]=Math.random()*2-1;AU.noise=b;
  auVol();musicStart()}catch(e){AU.ctx=null}}
function auVol(){if(!AU.ctx)return;const t=AU.ctx.currentTime;AU.master.gain.setTargetAtTime(OPT.mute?0:OPT.master/100,t,.05);
 AU.music.gain.setTargetAtTime(OPT.music/100*.55,t,.3);if(AU.amb)AU.amb.gain.setTargetAtTime(OPT.mute?0:OPT.amb/100,t,.3);AU.fx.gain.setTargetAtTime(OPT.fx/100,t,.05)}
function tone(f,t0,dur,type,vol,dest,slide){const c=AU.ctx,o=c.createOscillator(),g=c.createGain();o.type=type||'sine';o.frequency.setValueAtTime(f,t0);
 if(slide)o.frequency.exponentialRampToValueAtTime(slide,t0+dur);g.gain.setValueAtTime(.0001,t0);g.gain.exponentialRampToValueAtTime(vol,t0+.012);
 g.gain.exponentialRampToValueAtTime(.0001,t0+dur);o.connect(g);g.connect(dest||AU.fx);o.start(t0);o.stop(t0+dur+.05);return g}
function noise(t0,dur,vol,ft,freq,dest){const c=AU.ctx,s=c.createBufferSource(),f=c.createBiquadFilter(),g=c.createGain();s.buffer=AU.noise;
 f.type=ft||'bandpass';f.frequency.value=freq||1000;g.gain.setValueAtTime(vol,t0);g.gain.exponentialRampToValueAtTime(.0001,t0+dur);
 s.connect(f);f.connect(g);g.connect(dest||AU.fx);s.start(t0,Math.random()*.5);s.stop(t0+dur+.05)}
const SFX={
 click:t=>tone(720,t,.05,'triangle',.08),
 select:t=>{tone(520,t,.08,'triangle',.12);tone(780,t+.06,.1,'triangle',.1)},
 move:t=>{noise(t,.13,.22,'lowpass',520);tone(150,t,.12,'sine',.16,null,90)},
 attack:t=>{noise(t,.16,.35,'highpass',2600);tone(1900,t,.38,'triangle',.06,null,1700);tone(2700,t,.3,'sine',.04);tone(120,t,.18,'sine',.22,null,60)},
 build:t=>{for(const d of[0,.14]){tone(230,t+d,.09,'square',.06,null,180);noise(t+d,.07,.25,'bandpass',900)}},
 train:t=>[392,494,587].forEach((f,i)=>tone(f,t+i*.07,.2,'triangle',.11)),
 capture:t=>[523,659,784,1047].forEach((f,i)=>tone(f,t+i*.11,i==3?.7:.2,'square',.055)),
 turn:t=>{tone(880,t,1.2,'sine',.15);tone(1320,t,.9,'sine',.05);tone(660,t+.2,1.3,'sine',.1)},
 error:t=>tone(160,t,.2,'sawtooth',.06,null,110),
 war:t=>{for(const d of[0,.22,.44,.56]){noise(t+d,.28,.45,'lowpass',200);tone(75,t+d,.32,'sine',.35,null,45)}},
 victory:t=>[523,523,659,784,659,784,1047].forEach((f,i)=>tone(f,t+[0,.15,.3,.45,.72,.87,1.02][i],i==6?1.3:.22,'square',.06)),
 defeat:t=>[392,370,330,262].forEach((f,i)=>tone(f,t+i*.38,.6,'triangle',.11)),
 page:t=>noise(t,.2,.1,'bandpass',3200)};
// ---- the sound pass: war cries for each civilization, steel and arrows, falls, crowds, ships and the kraken
let SFXV=1;   // loudness for the sound being played: set from how far it is from the camera
function vtone(f,t,d,ty,v,dest,sl){if(v*SFXV>.0002)tone(f,t,d,ty,v*SFXV,dest,sl)}
function snoise(t,d,v,ft,fr,dest){if(v*SFXV>.0002)noise(t,d,v*SFXV,ft,fr,dest)}
function vib(f,t,d,ty,v,rate,depth,slide){const c=AU.ctx,o=c.createOscillator(),g=c.createGain(),l=c.createOscillator(),lg=c.createGain(),fl=c.createBiquadFilter();
 o.type=ty;o.frequency.setValueAtTime(f,t);if(slide)o.frequency.exponentialRampToValueAtTime(slide,t+d*.7);l.frequency.value=rate;lg.gain.value=f*depth;l.connect(lg);lg.connect(o.frequency);
 fl.type='lowpass';fl.frequency.value=f*5;g.gain.setValueAtTime(.0001,t);g.gain.exponentialRampToValueAtTime(Math.max(.0002,v*SFXV),t+.06);g.gain.setValueAtTime(Math.max(.0002,v*SFXV),t+d*.7);g.gain.exponentialRampToValueAtTime(.0001,t+d);
 o.connect(fl);fl.connect(g);g.connect(AU.fx);o.start(t);l.start(t);o.stop(t+d+.05);l.stop(t+d+.05)}
const CRY={   // a short signature call for each people, played when their troops attack
 romans:t=>{vib(392,t,.32,'sawtooth',.05,5,.01);vib(587,t+.3,.5,'sawtooth',.05,5,.012)},                       // the cornu
 britons:t=>{vib(220,t,.7,'sawtooth',.05,7,.03,330);vib(223,t,.7,'square',.025,6,.03,334)},                    // the carnyx, buzzing upwards
 mongols:t=>{for(const d of[0,.11,.22,.42,.53,.64])snoise(t+d,.07,.45,'lowpass',260);vtone(1800,t+.15,.4,'sine',.06,null,2600)},   // hooves and a whistle
 egyptians:t=>{for(let i=0;i<7;i++)snoise(t+i*.055,.05,.14,'bandpass',6200+i*150);vtone(660,t,.45,'triangle',.09,null,700)},         // the sistrum and a reed
 franks:t=>{for(const[p,v]of[[1,.07],[2.4,.035],[3,.025],[4.2,.015]])vtone(330*p,t,1.2,'sine',v)},             // a bell
 norse:t=>{vib(110,t,1.0,'sawtooth',.07,4,.02,147)},                                                           // the lur horn
 japanese:t=>{snoise(t,.35,.4,'lowpass',180);vtone(70,t,.35,'sine',.3,null,45);snoise(t+.18,.18,.16,'bandpass',750);snoise(t+.18,.16,.1,'bandpass',1250)},   // taiko and a shout
 persians:t=>{vib(294,t,.9,'square',.035,5.5,.008,311)}};                                                      // the karnay
Object.assign(SFX,{
 clash:t=>{const p=.85+Math.random()*.35;snoise(t,.09,.3,'highpass',3200);vtone(2100*p,t,.32,'triangle',.05,null,1900*p);vtone(3150*p,t,.22,'sine',.035);vtone(130,t,.12,'sine',.12,null,80)},
 arrow:t=>{snoise(t,.28,.12,'bandpass',2400);vtone(900,t,.25,'sine',.02,null,500);snoise(t+.42,.06,.25,'lowpass',700)},
 fall:t=>{snoise(t,.18,.2,'bandpass',500);vtone(240,t,.22,'triangle',.05,null,140);snoise(t+.14,.22,.35,'lowpass',160)},
 cheer:t=>{for(let i=0;i<14;i++){const d=Math.random()*.9;snoise(t+d,.35+Math.random()*.4,.05,'bandpass',600+Math.random()*1100)}
  for(let i=0;i<5;i++)vtone(300+Math.random()*250,t+Math.random()*.6,.6,'sawtooth',.008,null,420+Math.random()*250);[523,659,784].forEach((f,i)=>vtone(f,t+.5+i*.12,.5,'square',.035))},
 groan:t=>{for(let i=0;i<10;i++)snoise(t+Math.random()*.5,.6,.04,'bandpass',500+Math.random()*500);for(let i=0;i<4;i++)vtone(260+Math.random()*80,t+Math.random()*.3,.9,'sawtooth',.008,null,160);[392,349,294].forEach((f,i)=>vtone(f,t+.3+i*.25,.45,'triangle',.06))},
 drums:t=>{for(const d of[0,.2,.4]){snoise(t+d,.25,.3,'lowpass',180);vtone(70,t+d,.22,'sine',.14,null,50)}},
 creak:t=>{const f=90+Math.random()*60;vtone(f,t,.5,'sawtooth',.05,null,f*1.4);snoise(t,.4,.16,'bandpass',300)},
 sink:t=>{snoise(t,1.2,.18,'lowpass',400);vtone(120,t,1.1,'sawtooth',.02,null,60);for(let i=0;i<6;i++)vtone(400+Math.random()*600,t+.4+i*.12,.08,'sine',.03,null,900)},
 roar:t=>{snoise(t,1.1,.35,'lowpass',260);vtone(70,t,1.0,'sawtooth',.06,null,40);vtone(140,t+.1,.9,'square',.02,null,70)},
 crackle:t=>{for(let i=0;i<8;i++)snoise(t+Math.random()*.5,.03,.12,'highpass',2500)},
 hup:t=>{const p=window.__hupP||1;snoise(t,.07,.18,'bandpass',800*p);vtone(330*p,t,.11,'triangle',.06,null,420*p)}});
for(const c in CRY)SFX['cry_'+c]=CRY[c];
function sfxAt(n,x,z,gap){if(!AU.ctx||!S)return;const d=Math.hypot(x-cam.tx,z-cam.tz),r=cam.dist*.9+5,v=Math.max(0,Math.min(1,1.25-d/r))*(.55+.45*Math.min(1,14/cam.dist));
 if(v<.06)return;SFXV=v;try{sfx(n,gap)}finally{SFXV=1}}
let lastSfx={};
function sfx(n,gap){if(!AU.ctx||OPT.mute||!OPT.fx)return;if((menuOpen||INTRO)&&!['click','select','page','build','error'].includes(n))return;const now=AU.ctx.currentTime;if(gap&&lastSfx[n]&&now-lastSfx[n]<gap)return;lastSfx[n]=now;try{SFX[n](now)}catch(e){}}
// ---- ambient soundscape: sea, wind, rain, birds, gulls, crickets and owls, mixed by what the camera is looking at
function ambInit(){const c=AU.ctx;if(!c||AU.amb)return;AU.amb=c.createGain();AU.amb.gain.value=0;AU.amb.connect(AU.master);
 const len=c.sampleRate*4,b=c.createBuffer(2,len,c.sampleRate);for(let ch=0;ch<2;ch++){const d=b.getChannelData(ch);let br=0;for(let i=0;i<len;i++){const w=Math.random()*2-1;br=(br+.02*w)/1.02;d[i]=w*.4+br*3.2}}
 const bed=(ft,f,q)=>{const s=c.createBufferSource();s.buffer=b;s.loop=true;const fl=c.createBiquadFilter();fl.type=ft;fl.frequency.value=f;if(q)fl.Q.value=q;const g=c.createGain();g.gain.value=0;s.connect(fl);fl.connect(g);g.connect(AU.amb);s.start(0,Math.random()*3);return{g,fl}};
 AU.sea=bed('lowpass',420);AU.surf=bed('bandpass',900,.7);AU.wind=bed('bandpass',520,1.4);AU.rainB=bed('highpass',2600);AU.amix={sea:0,land:0,forest:0,close:0};auVol()}
function ambMix(){if(!S||!S.terrain)return null;const H=S.terrain.length,W=S.terrain[0].length,R=Math.max(4,Math.min(12,cam.dist*.5));let sea=0,land=0,forest=0,coast=0,n=0;
 for(let z=Math.floor(cam.tz-R);z<=cam.tz+R;z+=1)for(let x=Math.floor(cam.tx-R);x<=cam.tx+R;x+=1){n++;
  if(x<0||z<0||x>=W||z>=H){sea++;continue}if(S.fog&&S.explored&&S.explored[z]&&S.explored[z][x]=='0')continue;const t=S.terrain[z][x];
  if(t=='~'){sea++;const nb=[[1,0],[-1,0],[0,1],[0,-1]].some(([a,b2])=>{const r=S.terrain[z+b2];return r&&r[x+a]&&r[x+a]!='~'});if(nb)coast++}else{land++;if(t=='f')forest++}}
 return{sea:sea/n,land:land/n,forest:forest/n,coast:coast/n,close:Math.max(.15,Math.min(1,1.25-cam.dist/30))}}
function ambTick(){if(!AU.ctx||!AU.amb)return;const c=AU.ctx,now=c.currentTime,m=ambMix(),on=!OPT.mute&&OPT.amb>0&&!document.hidden;
 AU.amb.gain.setTargetAtTime(on&&!menuOpen&&!INTRO?OPT.amb/100:0,now,.8);if(!m||!on)return;
 const night=ENV.night||0,rain=ENV.rain||0,snow=ENV.snow||0,sw=1+.5*Math.sin(now*.35)+.3*Math.sin(now*.13);
 AU.sea.g.gain.setTargetAtTime(.06*m.sea*(.6+.4*sw)*(.5+.5*m.close)+(rain>.5?.02:0),now,.6);
 AU.surf.g.gain.setTargetAtTime(.05*Math.min(1,m.coast*5)*m.close*Math.max(0,Math.sin(now*.9)+.3),now,.4);
 AU.wind.g.gain.setTargetAtTime(.012+.03*(1-m.close)+.03*snow+.02*rain,now,1.2);AU.wind.fl.frequency.setTargetAtTime(420+160*Math.sin(now*.21),now,1);
 AU.rainB.g.gain.setTargetAtTime(.07*rain,now,.8);
 const lucky=p=>Math.random()<p,dest=AU.amb,day=1-night,dry=1-Math.max(rain,snow)*.8;
 // birdsong over grass and woods, by day
 if(lucky(.22*m.land*day*dry*m.close)){const b=2600+Math.random()*1600,k=2+Math.floor(Math.random()*4);for(let i=0;i<k;i++){const t0=now+i*(.09+Math.random()*.05);tone(b*(1+Math.random()*.15),t0,.07,'sine',.025,dest,b*(.75+Math.random()*.5))}}
 // a woodland bird that calls in two notes
 if(lucky(.05*m.forest*day*dry*m.close)){const b=1500+Math.random()*300;tone(b,now,.22,'sine',.03,dest,b*.98);tone(b*.8,now+.3,.3,'sine',.03,dest,b*.78)}
 // gulls over the sea
 if(lucky(.07*Math.min(1,m.sea*1.5)*day*dry)){const b=1100+Math.random()*300;for(let i=0;i<1+Math.floor(Math.random()*3);i++){const t0=now+i*.32;tone(b,t0,.28,'sawtooth',.008,dest,b*1.5);tone(b*1.5,t0+.12,.22,'triangle',.012,dest,b*.9)}}
 // crickets and an owl at night
 if(night>.45&&m.land>.1&&lucky(.5*m.land*dry)){const t0=now+Math.random()*.2;for(let i=0;i<6;i++)tone(4400+Math.random()*200,t0+i*.045,.03,'sine',.012*night,dest)}
 if(night>.6&&m.forest>.05&&lucky(.025)){tone(420,now,.35,'sine',.05,dest,380);tone(400,now+.55,.6,'sine',.05,dest,350)}
 // ships creak and fires crackle near the camera
 if(m.close>.4){let ships=0,burn=0;for(const u of S.units){if(Math.abs(u.x+.5-cam.tx)>7||Math.abs(u.y+.5-cam.tz)>7)continue;if(u.type=='warship'||u.type=='scout_ship'||u.type=='merchant'||u.afloat)ships++;if(u.burn)burn++}
  if(ships&&lucky(.09*Math.min(3,ships))){SFXV=.6*m.close;sfx('creak',.6);SFXV=1}if(burn&&lucky(.5)){SFXV=.7;sfx('crackle',.3);SFXV=1}}
 // sheep, when zoomed in on grassland
 if(m.close>.75&&day>.4&&lucky(.012*m.land)){const t0=now;tone(380,t0,.45,'sawtooth',.012,dest,340);noise(t0,.45,.02,'bandpass',900,dest)}}
setInterval(()=>{try{if(AU.ctx&&!AU.amb)ambInit();ambTick()}catch(e){}},350);
// music: a slow modal tune - drone, plucked lute and a frame drum. Calmer in battle than in the menu.
const MODE=[0,2,3,5,7,9,10];
const hz=(deg,base)=>{const o=Math.floor(deg/7),n=((deg%7)+7)%7;return 440*Math.pow(2,(base+12*o+MODE[n]-69)/12)};
// battle music for the menu and the intro: taiko drums, low strings and horns in D minor
function battleStep(t,step,tempo){const bar=Math.floor(step/8),b=step%8,prog=[[0,3,7],[-4,0,3],[-2,2,5],[0,3,7],[0,3,7],[-4,0,3],[-7,-3,0],[-5,-1,2]],ch=prog[bar%8],root=ch[0];
 const D=n=>440*Math.pow(2,(50+n-69)/12),M=AU.music,dest=AU.brass||M;
 // drums: a big taiko on 1, then a driving pattern, with a roll every fourth bar
 if(b==0||b==3||b==6||(bar%4==3&&b>=4)){const big=b==0;noise(t,big?.45:.22,big?.34:.2,'lowpass',big?170:240,M);tone(big?52:64,t,big?.55:.3,'sine',big?.42:.26,M,36)}
 if(b==2||b==6)noise(t,.14,.09,'bandpass',1700,M);
 if(b%2==1)noise(t,.05,.03,'highpass',6500,M);
 // low strings: an eighth-note ostinato on the root and fifth
 tone(D(root-12+(b%2?7:0)),t,tempo*.9,'sawtooth',.035,dest);
 // horns: the chord swells in at the start of each bar
 if(b==0)for(const n of ch){const g=tone(D(n),t,tempo*7.8,'sawtooth',.03,dest);}
 // a heroic call every other bar
 if(bar%2==1){const mel=[0,null,3,5,7,null,5,3][b];if(mel!=null)tone(D(root+12+mel),t,tempo*1.6,'square',.022,dest)}}
function musicStart(){if(AU.mt)return;const c=AU.ctx;let step=0,next=c.currentTime+.4;const prog=[0,3,4,0,5,3,6,4];
 AU.mt=setInterval(()=>{if(!AU.ctx||OPT.mute||!OPT.music){next=c.currentTime+.2;return}
  while(next<c.currentTime+.5){if(menuOpen||INTRO){const tp=.2;battleStep(next,step,tp);next+=tp;step++;continue}
   const tempo=.46,beat=step%8,root=prog[Math.floor(step/8)%prog.length];
   if(beat==0)for(const d of[0,4,7]){const g=tone(hz(root+d,45),next,tempo*8.4,'sawtooth',.018,AU.music);}
   if(Math.random()<(beat%2?.45:.85)){const deg=root+[0,2,4,7,4,2,4,1][beat]+(Math.random()<.18?7:0);
    const g=tone(hz(deg,62),next,tempo*2.2,'triangle',.07,AU.music);g.connect(AU.echo)}
   if(beat==0||beat==5){noise(next,.22,.12,'lowpass',160,AU.music);tone(82,next,.25,'sine',.12,AU.music,52)}
   next+=tempo;step++}},150)}
document.addEventListener('pointerdown',()=>auInit(),{capture:true});
document.addEventListener('click',e=>{if(e.target.closest('button'))sfx('click',.03)},{capture:true});

// sounds for what happens in the game (read from the event log)
let evSeen=null;
// ================================================================ the end-of-game summary
let ENDKEY=null,ENDTAB=1;
function endCheck(){if(!S||DEMO||!S.over||!S.summary||S.tutorial)return;const key=S.seed+':'+S.day;if(ENDKEY===key)return;ENDKEY=key;setTimeout(()=>endShow(),2200)}
function endShow(){if(!S||!S.summary)return;const el=document.getElementById('endscreen');el.innerHTML=endHTML();el.classList.add('on');sfx(endMine()===false?'defeat':'victory')}
function endClose(){document.getElementById('endscreen').classList.remove('on')}
function endMine(){if(!S.me)return null;if(S.win_team!=null&&S.teams)return S.teams[S.me.idx]===S.win_team;if(S.win_reason=='survived')return S.kingdoms[S.me.idx].alive;return S.winner===S.me.idx}
function endHTML(){const Sm=S.summary,H=Sm.history||[],K=S.kingdoms,mine=endMine(),w=S.winner!=null?K[S.winner]:null;
 const title=S.win_reason=='survived'?'The living endured':S.win_reason=='overrun'?'The dead have won':mine===true?'Victory!':mine===false?'Defeat':w?`${w.name} wins`:'The war is over';
 const how={domination:'by domination',wonder:'with a wonder',conquest:'by conquest',score:'on score at the day limit',hill:'by holding the Holy City',rebellion:'by rebellion',independence:'by winning independence',
  empire:'- the empire endured',crushed:'- every rebellion was crushed',survived:'by surviving the siege',overrun:''}[S.win_reason]||'';
 const sub=w&&S.win_reason!='survived'&&S.win_reason!='overrun'?`${esc(w.name)} won ${how} on day ${S.day}.`:`Day ${S.day}.`;
 const tabs=['Cities','Army','Score'];
 return `<div class="eb"><div class="ehead ${mine===false?'lose':mine===true?'win':''}"><div class="ecrest">${mine===false?'🏳':'🏆'}</div><div><h2>${title}</h2><div class="esub">${sub}</div></div>
   <button class="px" onclick="endClose()" title="Keep looking around">✕</button></div>
  <div class="etabs">${tabs.map((t,i)=>`<button class="${ENDTAB==i?'on':''}" onclick="ENDTAB=${i};document.getElementById('endscreen').innerHTML=endHTML();document.getElementById('endscreen').classList.add('on')">${t}</button>`).join('')}</div>
  <div class="echart">${endChart(H,K,ENDTAB,Sm.moments||[])}</div>
  <div class="elegend">${K.map((k,i)=>S.barb===i?'':`<span><i style="background:${k.color}"></i>${esc(k.name)}</span>`).join('')}</div>
  <div class="ecols"><div><h4>Key moments</h4><div class="emoments">${(Sm.moments||[]).map(m=>`<div><b>Day ${m.day}</b> ${esc(m.text)}</div>`).join('')||'<div class="muted">A quiet war.</div>'}</div></div>
   <div><h4>The kingdoms</h4><table class="etable"><tr><th></th><th>Kills</th><th>Cities taken</th><th>Ruins</th><th>End</th></tr>
    ${K.map((k,i)=>S.barb===i?'':`<tr class="${S.me&&S.me.idx===i?'me':''}"><td><i style="background:${k.color}"></i>${esc(k.name)}</td><td>${(Sm.stats[i]||{}).kills||0}</td><td>${(Sm.stats[i]||{}).captures||0}</td><td>${(Sm.stats[i]||{}).ruins||0}</td>
     <td>${S.winner===i||(S.win_team!=null&&S.teams&&S.teams[i]===S.win_team)?'👑 won':k.alive?'standing':'fell day '+(Sm.fell[i]||'?')}</td></tr>`).join('')}</table></div></div>
  <div class="ebtns"><button class="alt" onclick="endClose()">Look around the island</button><button class="alt" onclick="replayOpen()">🎬 Watch the replay</button><button class="go" onclick="endClose();menuOpenFn();menuShow(mode&&mode!='campaign'?mode:'skirmish')">⚔ New war</button></div></div>`}
function endChart(H,K,col,moments){if(H.length<2)return'<div class="muted" style="padding:30px;text-align:center">Too short a war to chart.</div>';
 const W=620,Hh=190,P=28,d0=H[0][0],d1=H[H.length-1][0],mx=Math.max(1,...H.map(r=>Math.max(...r[1].map(v=>v[col]))));
 const X=d=>P+(d-d0)/Math.max(1,d1-d0)*(W-P-8),Y=v=>Hh-18-(v/mx)*(Hh-34);
 let g=`<svg viewBox="0 0 ${W} ${Hh}" class="esvg"><rect x="0" y="0" width="${W}" height="${Hh}" fill="none"/>`;
 for(let i=0;i<=4;i++){const v=Math.round(mx*i/4),y=Y(v);g+=`<line x1="${P}" x2="${W-8}" y1="${y}" y2="${y}" stroke="#2a3340" stroke-width="1"/><text x="${P-6}" y="${y+4}" text-anchor="end" font-size="10" fill="#7d8896">${v}</text>`}
 for(const m of moments.filter(m=>/captured the capital|has fallen|WONDER|GAME OVER|KRAKEN|DOMINATION/.test(m.text))){const x=X(m.day);g+=`<line x1="${x}" x2="${x}" y1="14" y2="${Hh-18}" stroke="#e2b65a" stroke-opacity=".25" stroke-dasharray="3 3"><title>Day ${m.day}: ${esc(m.text)}</title></line>`}
 K.forEach((k,i)=>{if(S.barb===i)return;const pts=H.map(r=>`${X(r[0]).toFixed(1)},${Y((r[1][i]||[0,0,0])[col]).toFixed(1)}`).join(' ');
  g+=`<polyline points="${pts}" fill="none" stroke="${k.color}" stroke-width="${S.me&&S.me.idx===i?3.2:2}" stroke-linejoin="round" stroke-linecap="round" opacity=".95"/>`});
 g+=`<text x="${P}" y="${Hh-3}" font-size="10" fill="#7d8896">day ${d0}</text><text x="${W-8}" y="${Hh-3}" font-size="10" text-anchor="end" fill="#7d8896">day ${d1}</text></svg>`;return g}
function wonderAlert(t){if(DEMO)return;const b=document.getElementById('banner');b.style.display='block';b.style.fontSize='30px';b.textContent=t.includes('completed')?'🗿 A WONDER STANDS!':'🗿 A WONDER IS RISING!';
 setTimeout(()=>{if(S&&!S.over){b.style.display='none';b.style.fontSize=''}},3200)}
function soundEvents(){if(!S||!S.events)return;const sig=e=>e.day+'|'+e.text;const ev=S.events;
 if(evSeen===null||!ev.length){evSeen=ev.length?sig(ev[ev.length-1]):'';return}
 let i=ev.length-1;while(i>=0&&sig(ev[i])!==evSeen)i--;const fresh=ev.slice(i+1);evSeen=ev.length?sig(ev[ev.length-1]):'';
 if(fresh.length>40)return;const mine=S.me?S.me.name+' ':'\u0000';
 for(const e of fresh){const t=e.text;
  if(t.includes('GAME OVER')){sfx(S.me&&((S.win_team!=null&&S.teams)?S.teams[S.me.idx]!==S.win_team:(S.winner!=null&&S.winner!==S.me.idx))?'defeat':'victory');continue}
  if(/DECLARED INDEPENDENCE|has fallen|CRUSHED|breaks away|SURRENDERS|REFUSES/.test(t)){sfx('war',1);continue}
  if(t.startsWith('👑')||t.startsWith('🎉')){sfx('capture',.5);continue}
  if(t.startsWith('🌍')){sfx(/UPRISING|PLAGUE|DROUGHT/.test(t)?'war':'turn',1);continue}
  if(/started building a WONDER|completed a WONDER/.test(t)){sfx('war',1);toast(t.replace(/\s*\[\d+,\s*\d+\]/g,''),true);wonderAlert(t);continue}
  if(t.startsWith('🔥')){sfx(t.includes('burned')?'capture':'error',.5);continue}
  if(t.startsWith('📜')){sfx(/wins|claims|share/.test(t)?'capture':'page',.5);continue}
  if(t.startsWith(mine)&&t.includes('completed a secret mission:')){sfx('capture');toast('🎯 Secret mission complete! A Veteran knight joins you.',true);continue}
  if(t.startsWith(mine)&&/is now a (VETERAN|HERO)/.test(t)){sfx('train',.3);continue}
  if(t.startsWith(mine))continue;
  if(t.includes(' captured '))sfx('capture',.5);
  else if(/ hit | shot /.test(t))sfx('attack',.22)}}

// ---------------------------------------------------------------- civilization crests
const CREST={romans:'🦅',britons:'🐗',mongols:'🐎',egyptians:'☥',franks:'⚜',norse:'🪓',japanese:'⛩',persians:'🦁'};
function crest(civ,col){const c=col||(CIVS[civ]||{}).color||'#777';
 return `<svg class="crest" viewBox="0 0 84 100"><defs><linearGradient id="cg${civ}" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#fff" stop-opacity=".35"/><stop offset=".5" stop-color="#fff" stop-opacity="0"/></linearGradient></defs>
 <path d="M42 3 L80 14 V46 C80 72 63 88 42 97 C21 88 4 72 4 46 V14 Z" fill="${c}" stroke="#e2b65a" stroke-width="3.5"/>
 <path d="M42 3 L80 14 V46 C80 72 63 88 42 97 C21 88 4 72 4 46 V14 Z" fill="url(#cg${civ})"/>
 <text x="42" y="60" text-anchor="middle" font-size="38" style="font-family:'Segoe UI Emoji','Apple Color Emoji','Noto Color Emoji',serif" fill="#fff">${CREST[civ]||'★'}</text></svg>`}
const prof=()=>{const c=CIVS[PROFILE.civ]?PROFILE.civ:'romans';const d=CIVS[c];
 return{civ:c,people:PROFILE.people||d.people,hero:PROFILE.hero||d.full,capital:PROFILE.capital||d.capital,color:PROFILE.color||d.color,bonus:d.bonus}};

// ---------------------------------------------------------------- the menu
let menuOpen=false,menuPanel='home',menuPaused=false,mode='skirmish';
function menuOpenFn(first){menuOpen=true;const m=document.getElementById('menu');m.classList.add('open');m.classList.toggle('guest',GUEST());
 if(GUEST()&&(!menuPanel||menuPanel=='home'))menuPanel='friends';
 if(!first&&REAL&&!REAL.paused&&!REAL.over&&!GUEST()){menuPaused=true;ctl('pause')}
 document.getElementById('mfoot').textContent='Iron Feud · '+(REAL&&REAL.version?'version '+REAL.version:'home edition');
 menuShow(menuPanel||'home')}
function menuClose(){menuOpen=false;document.getElementById('menu').classList.remove('open');drawerClose();if(DEMO){demoStop();poll()}}
function inGame(){return REAL&&!REAL.over&&!(REAL.fresh&&!REAL.day)&&(REAL.day>0||(REAL.humans&&REAL.humans.length))}
async function menuContinue(){menuClose();if(REAL&&!REAL.over&&!GUEST()&&(menuPaused||REAL.paused)){menuPaused=false;await ctl('resume')}}
function menuShow(p){menuPanel=p;document.querySelectorAll('.mbtn[data-p]').forEach(b=>b.classList.toggle('on',b.dataset.p==p));
 const cont=document.getElementById('mb_continue');const g=inGame();const R0=REAL||S;cont.style.display=R0&&!(R0.fresh&&!R0.day)?'flex':'none';
 document.getElementById('mb_contsub').textContent=REAL?(REAL.over?'The last game has ended - look around':`Day ${REAL.day} · ${REAL.kingdoms.length} kingdoms${REAL.diplomacy&&REAL.diplomacy.mode=='rebellion'?' · Rebellion':''}`):'';
 const el=document.getElementById('mpanel');
 if(p=='skirmish'||p=='campaign'||p=='rebellion'||p=='zombie'){mode=p;el.innerHTML=setupHTML(p)}
 else if(p=='options')el.innerHTML=optionsHTML();
 else if(p=='howto')el.innerHTML=lessonsHTML();
 else if(p=='challenges')el.innerHTML=challengesHTML();
 else if(p=='friends')el.innerHTML=friendsHTML();
 else if(p=='story')el.innerHTML=storyHTML();
 else if(p=='maps'){el.innerHTML=mapsHTML();mapsFill()}
 else if(p=='feedback')el.innerHTML=feedbackHTML();
 else if(p=='load'){el.innerHTML='<h2>Load game</h2><p class="lead">Saves live in the <b>saves</b> folder next to the game. The game also autosaves every few days.</p><div id="mloads" class="muted">Loading…</div><h4 style="margin-top:18px">🎬 Replays</h4><p class="muted" style="margin:0 0 6px">Watch a whole game again, day by day, with its big moments marked. Every finished game saves one in the <b>replays</b> folder.</p><div class="btns" style="margin-bottom:8px">'+(REAL&&REAL.day>0?'<button onclick="replayOpen()">🎬 Replay this game so far</button>':'')+'<button class="ghost" onclick="replayImport()">📂 Open a replay file…</button></div><div id="mreps" class="muted">Loading…</div>';menuLoads();replaysFill()}
 else el.innerHTML=homeHTML();
 el.style.animation='none';el.offsetHeight;el.style.animation='';const mn=document.getElementById('menu');mn.classList.toggle('panel',!!p&&p!='home');if(innerWidth<=820)mn.scrollTop=0}
function homeHTML(){const P=prof();
 let g='';if(REAL&&!(REAL.fresh&&!REAL.day)){const D=REAL.diplomacy||{};g=`<h4>${REAL.over?'Last game':'Game in progress'}</h4><div class="gamecard">Day <b>${REAL.day}</b> · map ${REAL.N}×${REAL.N}${D.mode=='rebellion'?' · Rebellion':''}${REAL.over?' · finished':''}
  <div class="dots">${REAL.kingdoms.map(k=>`<span style="background:${k.color};opacity:${k.alive?1:.4}">${esc(k.name)}${k.provider=='human'?' (you)':''}</span>`).join('')}</div></div>`}
 return `<h2>Welcome, ${esc(P.hero)}</h2><p class="lead">Choose a war from the menu. Your civilization goes with you into every game.</p>
 <div class="civcard" style="--cc:${P.color}">${crest(P.civ,P.color)}<div><div class="nm">${esc(P.people)}</div><div class="hero">Led by ${esc(P.hero)}</div>
  <div class="det">Capital: <b>${esc(P.capital)}</b><br>🏛 ${esc(P.bonus)}</div>
  <button class="ghost" style="margin-top:10px" onclick="drawerOpen()">✎ Change civilization</button></div></div>${newsCard()}${learnCard()}${g}`}
// ---- what's new: shown on the menu until the player closes it, once per version
const NEWS_VER='3.5';
function newsCard(){if(LS.get('news',{}).v===NEWS_VER)return'';
 const it=[['🌍','Play online',"menuShow('friends')"],['💬','Talk to rivals',"menuShow('skirmish')"],['📖','Story Book II',"menuShow('story')"],['🥁','Battle sounds',"menuShow('options')"],['⚡','Faster big maps',"menuShow('skirmish')"],['📣','Send feedback',"menuShow('feedback')"]];
 return `<div class="news"><div class="nh"><b>✨ New in ${NEWS_VER}</b><button class="ghost" title="Hide" onclick="LS.set('news',{v:NEWS_VER});menuShow('home')">✕</button></div>
  <p>Thanks for testing! This version adds the things below. Found a problem or have an idea? <a href="#" onclick="menuShow('feedback');return false">Tell us</a>.</p>
  <div class="nb">${it.map(([i,t,f])=>`<button class="ghost" onclick="${f}">${i} ${t}</button>`).join('')}</div>
  <small>Seasons: summer harvests, hard winters at sea. Rivals now hold grudges, gang up on the leader and may demand tribute. Every finished game saves a replay.</small></div>`}
function learnCard(){const D=tutDone(),n=LESSON_META.filter(m=>D[m[0]]).length,next=LESSON_META.find(m=>!D[m[0]]);
 if(!next)return `<div class="learn done"><span>🎓</span><div><b>You've finished every lesson.</b><small>Need a refresher? <a href="#" onclick="menuShow('howto');return false">How to play</a></small></div></div>`;
 return `<div class="learn"><span>🎓</span><div><b>${n?'Carry on learning':'New to Iron Feud?'}</b><small>${n?`${n} of ${LESSON_META.length} lessons done. Next: ${next[1]}.`:'Nine short, hands-on lessons teach you everything - about 25 minutes in all.'}</small></div>
  <button class="go" onclick="tutStart('${next[0]}')">${n?'Next lesson ▸':'Start learning ▸'}</button></div>`}

// ---- game setup (skirmish / campaign / rebellion)
const ISLE_MAPS={skirmish:[['Small',24,8],['Medium',32,14],['Large',40,22]],campaign:[['Large',48,30],['Huge',56,40],['Epic',64,56]]};
const WORLDS=[['continent','🏞 The Continent','one big island'],['isles','🏝 The Isles','an island each · death match'],
 ['two_shores','🌊 Two Shores','two lands, a strait between'],['highlands','⛰ Highlands','hills and passes'],
 ['king_hill','👑 King of the Hill','hold the Holy City'],['delta','🏞 River Delta','rivers to cross'],
 ['frozen','❄ Frozen North','snow · winters slow you'],['pangaea','🌉 Pangaea Rising','isles joined by bridges'],['custom','✏ My map','made in the map editor']];
const BIG_WORLDS={isles:1,pangaea:1};
const WORLD_NOTE={isles:'Death match: no wonder or domination win - wipe out your rivals, or have the best score when time runs out.',
 two_shores:'Two lands split by a narrow strait. Cross at the fords, or land behind the enemy by boat.',
 highlands:'Mountain ranges split the land, with narrow passes between. Hold the passes and you hold the land.',
 king_hill:'The Holy City stands in the middle. It pays +5 stars a day and counts triple for domination. Hold it for 20 days in a row to win. No wonders.',
 delta:'Rivers everywhere - stepping into one ends a move, so armies crawl; sailing round is often faster. Lots of fish.',
 frozen:'A cold land. Every 20 days a 5-day winter falls: Ironlings move 1 less and only heal in their own cities.',
 pangaea:'Each kingdom starts on its own island with Sailing and a harbour. Land bridges rise from the sea on day 30 and day 60.'};
const NOWORLD={rebellion:1,zombie:1};
function worldOf(p,s){return NOWORLD[p]?'continent':(s.world||'continent')}
function mapFor(p,s){let m=((BIG_WORLDS[worldOf(p,s)]&&ISLE_MAPS[p])||MAPS[p])[s.map];const n=1+teamSize(s)*2-1;
 const big=BIG_WORLDS[worldOf(p,s)];if(s.teams&&s.teams!='ffa'&&n>=6&&m[1]<(big?32:24))m=[m[0],big?32:24,Math.max(m[2],12)];return m}
function teamSize(s){return {'2v2':2,'3v3':3,'4v4':4}[s.teams]||0}
const MAPS={skirmish:[['Small',16,8],['Medium',24,14],['Large',32,22]],campaign:[['Large',40,26],['Huge',48,36],['Epic',64,60]],rebellion:[['Small',16,8],['Medium',24,14],['Large',32,22]],zombie:[['Small',24,12],['Medium',32,16],['Large',40,22]]};
const MODEDEF={skirmish:{map:0,rivals:3,days:150},campaign:{map:1,rivals:5,days:500},rebellion:{map:1,rivals:4,days:200},zombie:{map:1,rivals:3,days:150}};
function st(p){const d=MODEDEF[p];return Object.assign({map:d.map,rivals:d.rivals,days:d.days,diff:'normal',brains:'bot',humans:1,dom:true,wonder:true,quests:true,vassals:true,barbs:true,events:true,eggs:true,empire:'random',seed:'',world:'continent',teams:'ffa'},SETUP[p]||{})}
function setSt(k,v){const s=st(mode);s[k]=v;SETUP[mode]=s;LS.set('setup',SETUP);document.getElementById('mpanel').innerHTML=setupHTML(mode)}
function seg(k,opts,cur){return `<div class="seg">${opts.map(([v,l,sub])=>`<button class="${String(v)==String(cur)?'on':''}" onclick='setSt(${JSON.stringify(k)},${JSON.stringify(v)})'>${l}${sub?`<small>${sub}</small>`:''}</button>`).join('')}</div>`}
function setupHTML(p){const s=st(p),P=prof();
 const T={skirmish:['⚔ Skirmish','A fast war on a small island. Take cities, build a wonder or wipe out your rivals - usually done in an evening.'],
  campaign:['🗺 Campaign','A long war on a big map for 6 or more kingdoms. Autosaves every few days, so you can play it over a few weekends.'],
  rebellion:['🔥 Rebellion','You start as a vassal of a great empire, paying it tribute. Grow strong, declare independence when you are ready, and win your freedom - by taking the emperor\'s capital or by out-growing the empire.'],
  zombie:['🧟 Zombie Siege','The dead are rising. Every kingdom stands together against waves that never stop - and grow every few days. How long can the living hold?']}[p];
 const maxR=Math.min(7,CIV_ORDER.length-1);const others=CIV_ORDER.filter(c=>c!=P.civ);
 const haveAI=CFG_AIS().length>0;
 let h=`<h2>${T[0]}</h2><p class="lead">${T[1]}</p>
 <div class="civcard" style="--cc:${P.color};padding:10px 14px">${crest(P.civ,P.color).replace('class="crest"','class="crest" style="width:48px;height:58px"')}
  <div style="flex:1"><div class="nm" style="font-size:18px">${esc(P.people)} · ${esc(P.hero)}</div><div class="det" style="margin-top:2px">🏛 ${esc(P.bonus)}</div></div>
  <button class="ghost" onclick="drawerOpen()">✎ Change</button></div>
 ${!NOWORLD[p]?`<h4>World</h4><div class="worlds">${seg('world',WORLDS,s.world)}</div>${WORLD_NOTE[s.world]?`<div class="note">${WORLD_NOTE[s.world]}</div>`:''}`:''}
 ${s.world=='custom'&&!NOWORLD[p]?customPick(s):''}${s.world=='custom'&&!NOWORLD[p]?'':`<h4>Map size</h4>${seg('map',((BIG_WORLDS[worldOf(p,s)]&&ISLE_MAPS[p])||MAPS[p]).map((m,i)=>[i,m[0],`${m[1]}×${m[1]} · ${m[2]} villages`]),s.map)}`}
 ${!NOWORLD[p]?`<h4>Sides</h4>${seg('teams',[['ffa','Free-for-all','everyone for themselves'],['2v2','2 v 2','teams'],['3v3','3 v 3','teams'],['4v4','4 v 4','teams']],s.teams)}
  ${s.teams!='ffa'?`<div class="note">You and ${teamSize(s)-1} ${teamSize(s)>2?'allies':'ally'} against ${teamSize(s)} rivals. Team-mates start side by side, share what they see and win together - by holding ${75}% of the cities, a team-mate's wonder, or wiping out the other team.</div>`:''}`:''}
 ${NOWORLD[p]||s.teams=='ffa'?`<h4>${p=='rebellion'?'Other kingdoms (the empire and fellow vassals)':p=='zombie'?'Allies (the other living kingdoms)':'Rivals'}</h4>${seg('rivals',Array.from({length:maxR},(_,i)=>[i+1,String(i+1)]).filter(x=>p!='rebellion'||x[0]>=2),Math.max(p=='rebellion'?2:1,s.rivals))}`:''}
 <div class="mrow" style="margin-top:4px">
  <div><h4>Difficulty</h4>${seg('diff',[['easy','Easy','rivals earn less'],['normal','Normal'],['hard','Hard','rivals earn more']],s.diff)}</div>
  <div><h4>Rival commanders</h4>${seg('brains',[['bot','Built-in bots','free, instant'],['ai','AI models',haveAI?'from AI setup':'none set up yet']],haveAI?s.brains:'bot')}</div>
 </div>
 <div class="mrow"><div><h4>Players on this PC</h4>${seg('humans',[[0,'Watch only'],[1,'Just me'],[2,'2'],[3,'3'],[4,'4']],s.humans)}
  <div class="note">More than one: you pass the device between turns (hot-seat).</div></div>`;
 if(p=='rebellion')h+=`<div><h4>The empire</h4><select onchange="setSt('empire',this.value)"><option value="random">A random rival</option>${others.map(c=>`<option value="${c}" ${s.empire==c?'selected':''}>${CIVS[c].people} - ${CIVS[c].full}</option>`).join('')}</select>
  <div class="note">${s.humans==0?'':'You and the other kingdoms start as its vassals.'}</div>
  <label class="chk" style="margin-top:8px"><input type="checkbox" ${s.quests?'checked':''} onchange="setSt('quests',this.checked)"> Quests &amp; secret missions</label>
  <label class="chk"><input type="checkbox" ${s.barbs?'checked':''} onchange="setSt('barbs',this.checked)"> Barbarian camps</label>
  <label class="chk"><input type="checkbox" ${s.events?'checked':''} onchange="setSt('events',this.checked)"> World events</label><label class="chk"><input type="checkbox" ${s.seasons!==false?'checked':''} onchange="setSt('seasons',this.checked)"> Seasons</label></div>`;
 else if(p=='zombie')h+=`<div><h4>How it works</h4><div class="note" style="margin-top:0">Every kingdom is on one side. The dead rise every 4 days - from graves and from the wild earth - more each wave, and stronger as the days go by: zombies, then ghouls, then abominations. Open cities are overrun. Attack a grave to seal it for a while.<br><b>Survive to the day limit together.</b> If every living kingdom falls, the dead win.</div>
  <label class="chk" style="margin-top:8px"><input type="checkbox" ${s.quests?'checked':''} onchange="setSt('quests',this.checked)"> Quests &amp; secret missions</label>
  <label class="chk"><input type="checkbox" ${s.events?'checked':''} onchange="setSt('events',this.checked)"> World events</label><label class="chk"><input type="checkbox" ${s.seasons!==false?'checked':''} onchange="setSt('seasons',this.checked)"> Seasons</label>
  <label class="chk"><input type="checkbox" ${s.eggs!==false?'checked':''} onchange="setSt('eggs',this.checked)"> Dragon egg</label></div>`;
 else h+=`<div><h4>Ways to win</h4><label class="chk"><input type="checkbox" ${s.dom?'checked':''} onchange="setSt('dom',this.checked)"> Domination (hold most of the cities)</label>
  <label class="chk"><input type="checkbox" ${s.wonder?'checked':''} onchange="setSt('wonder',this.checked)"> Wonder (build one and defend it)</label>
  <label class="chk"><input type="checkbox" ${s.quests?'checked':''} onchange="setSt('quests',this.checked)"> Quests &amp; secret missions (rewards, not a win)</label>
  <label class="chk"><input type="checkbox" ${s.vassals?'checked':''} onchange="setSt('vassals',this.checked)"> Vassal kingdoms (grant villages to Lords, surrender)</label>
  <label class="chk"><input type="checkbox" ${s.barbs?'checked':''} onchange="setSt('barbs',this.checked)"> Barbarian camps</label>
  <label class="chk"><input type="checkbox" ${s.events?'checked':''} onchange="setSt('events',this.checked)"> World events (gold rush, drought, plague…)</label>
  <label class="chk"><input type="checkbox" ${s.seasons!==false?'checked':''} onchange="setSt('seasons',this.checked)"> Seasons (a summer harvest, hard winters at sea)</label>
  <label class="chk"><input type="checkbox" ${s.eggs!==false?'checked':''} onchange="setSt('eggs',this.checked)"> Dragon egg (hatch a dragon in your capital)</label>
  <div class="note">Conquest always counts, and the best score wins at the day limit.</div></div>`;
 h+=`</div><div class="mrow"><div><h4>Day limit</h4><input type="number" min="20" max="1000" value="${s.days}" onchange="setSt('days',Math.max(20,Math.min(1000,+this.value||150)))"></div>
  <div><h4>Map seed</h4><input type="text" placeholder="blank = a new island" value="${esc(s.seed)}" onchange="setSt('seed',this.value.replace(/\\D/g,'').slice(0,9))"></div></div>
 <div class="begin"><button class="bigbtn" onclick="beginGame()">⚔ Begin</button>${inGame()?'<span class="note">Your current game is kept as the save "last game".</span>':''}<span id="beginmsg" class="note"></span></div>`;
 return h}
let CFG_CACHE=null;
function CFG_AIS(){return CFG_CACHE?CFG_CACHE.kingdoms.filter(k=>!['bot','human'].includes(k.provider)):[]}
async function loadCfgCache(){try{const r=await fetch('/config');const d=await r.json();CFG_CACHE=d.config}catch(e){}}
function shuffle(a){for(let i=a.length-1;i>0;i--){const j=Math.floor(Math.random()*(i+1));[a[i],a[j]]=[a[j],a[i]]}return a}
async function beginGame(){const s=st(mode),P=prof();const msg=document.getElementById('beginmsg');msg.textContent='Raising the armies…';
 await loadCfgCache();const base=JSON.parse(JSON.stringify(CFG_CACHE||{}));const ais=CFG_AIS();
 const TS=!NOWORLD[mode]?teamSize(s):0;const m=NOWORLD[mode]?MAPS[mode][s.map]:mapFor(mode,s);const nR=TS?TS*2-1:Math.max(mode=='rebellion'?2:1,s.rivals);
 const pool=shuffle(CIV_ORDER.filter(c=>c!=P.civ));let rivals=pool.slice(0,nR);
 if(mode=='rebellion'&&s.empire!='random'&&!rivals.includes(s.empire)){rivals[0]=s.empire}
 const ks=[];const short=n=>n.replace(/[^\w \-]/g,'').trim().slice(0,20);
 const humanK=(civ,custom)=>{const d=CIVS[civ];return Object.assign({civ,provider:'human',model:'',base_url:'',api_key_env:''},
   custom?{name:short(P.hero)||d.leader,color:P.color,people:P.people,hero:P.hero,capital:P.capital}:{name:d.leader,color:d.color})};
 if(s.humans>0)ks.push(humanK(P.civ,true));else rivals.unshift(P.civ);
 let ai=0;rivals.forEach((c,i)=>{const d=CIVS[c];
  if(s.humans>1&&i<s.humans-1){ks.push(humanK(c,false));return}
  const k={name:d.leader,civ:c,color:d.color,provider:'bot',model:'',base_url:'',api_key_env:''};
  if(s.brains=='ai'&&ais.length){const a=ais[ai++%ais.length];Object.assign(k,{provider:a.provider,model:a.model,base_url:a.base_url,api_key_env:a.api_key_env})}
  if(c==P.civ&&s.humans==0)Object.assign(k,{name:short(P.hero)||d.leader,color:P.color,people:P.people,hero:P.hero,capital:P.capital});
  ks.push(k)});
 if(TS)ks.forEach((k,j)=>{k.team=j<TS?1:2});else ks.forEach(k=>{delete k.team});
 const cfg=Object.assign(base,{map_type:worldOf(mode,s),map_size:m[1],villages:m[2],max_days:s.days,kingdoms:ks.slice(0,8),difficulty:s.diff,seed:+s.seed||0,
  mode:mode=='rebellion'?'rebellion':mode=='zombie'?'zombie':'standard',win_domination:!!s.dom&&worldOf(mode,s)!='isles',quests:s.quests!==false,vassals:s.vassals!==false,barbarians:s.barbs!==false,world_events:s.events!==false,seasons:s.seasons!==false,eggs:s.eggs!==false,egg_day:mode=='campaign'?120:40,hatch_days:12,win_wonder:!!s.wonder&&!{isles:1,king_hill:1}[worldOf(mode,s)],turn_delay_seconds:OPT.speed});
 if(cfg.map_type=='custom'){const f=s.cmap||(MAPLIST[0]||{}).file;const r=f?await mapsPost('load',{name:f}):null;if(!r||!r.ok){msg.innerHTML='<span class=bad>Pick a map you made in the map editor first.</span>';sfx('error');return}
  Object.assign(cfg,{custom_map:r.map,map_size:r.map.size,villages:r.map.villages.length})}
 if(mode=='campaign')Object.assign(cfg,{domination_share:50,domination_days:20,wonder_cost:500,wonder_days:30,autosave_days:5});
 else Object.assign(cfg,{domination_share:60,domination_days:10,wonder_cost:350,wonder_days:20});
 if(mode=='rebellion'){const ei=ks.findIndex(k=>k.civ==(s.empire!='random'?s.empire:rivals[s.humans>0?0:1]||rivals[0])&&k.provider!='human');cfg.liege=ei>=0?ei:-1}
 STATEGEN++;const r=await fetch('/config',{method:'POST',body:JSON.stringify({config:cfg,keys:{}})});const d=await r.json();STATEGEN++;
 if(!d.ok){msg.innerHTML='<span class=bad>'+esc(d.error||'Could not start')+'</span>';sfx('error');return}
 sel=null;mapKey=null;passedFor=null;evSeen=null;evRead=null;await ctl('resume');menuPaused=false;menuClose();sfx('war');
 toast(mode=='rebellion'?'The empire demands its tribute. Grow strong - and choose your moment.':mode=='zombie'?'The graves are stirring. Stand together - and hold until the end.':'The war begins!',true)}

// ---- loading
// ================================================================ replays: play a whole game back, with its big moments marked
let REPLAY=null;
async function replayOpen(name){toast('Loading the replay…',true);let r=null;
 try{r=await(await fetch(name?'/replays/load':'/replays/current',{method:'POST',body:JSON.stringify({name})})).json()}catch(e){}
 if(!r||!r.frames||!r.frames.length){toast((r&&r.error)||'Could not open that replay');return}replayStart(r)}
function replayImport(){const i=document.createElement('input');i.type='file';i.accept='.json,application/json';i.onchange=async()=>{try{const r=JSON.parse(await i.files[0].text());if(!r.frames||!r.template)throw 0;replayStart(r)}catch(e){toast("That file isn't an Iron Feud replay")}};i.click()}
function replayStart(d){if(typeof endClose=='function')try{endClose()}catch(e){}menuClose();
 REPLAY={d,i:-1,play:true,speed:1,acc:0,units:new Map(),parts:{},log:[]};document.body.classList.add('replay');
 for(const k in anim)delete anim[k];mapKey=null;evSeen=null;FX.length=0;
 let el=document.getElementById('rpbar');if(!el){el=document.createElement('div');el.id='rpbar';document.body.appendChild(el)}
 const D=d.frames[d.frames.length-1].day||1,mk=(d.moments||[]).map(m=>`<i style="left:${(m.day/D*100).toFixed(2)}%" title="Day ${m.day}: ${esc(m.text)}" onclick="replaySeekDay(${m.day}-1)"></i>`).join('');
 el.innerHTML=`<div class="rt"><b class="rd" id="rpday">Day 0</b><button onclick="replaySeek(0)" title="Back to the start">⏮</button><button onclick="replayStep(-1)" title="Day before">◀</button>
  <button id="rpplay" onclick="REPLAY.play=!REPLAY.play;replayUI()">⏸</button><button onclick="replayStep(1)" title="Next day">▶</button>
  <span class="seg" id="rpspd">${[1,2,4,8].map(v=>`<button onclick="REPLAY.speed=${v};replayUI()">${v}×</button>`).join('')}</span>
  <select class="hl" onchange="if(this.value)replaySeekDay(+this.value-1);this.value=''"><option value="">★ Big moments…</option>${(d.moments||[]).map(m=>`<option value="${m.day}">Day ${m.day}: ${esc(m.text.slice(0,60))}</option>`).join('')}</select>
  <span style="flex:1"></span><button onclick="replayDownload()" title="Save this replay as a file to share">⬇</button><button onclick="replayStop()">✕ Leave replay</button></div>
  <div id="rpline">${mk}<input type="range" min="0" max="${d.frames.length-1}" value="0" oninput="REPLAY.play=false;replaySeek(+this.value)"></div><div id="rpcap"></div>`;
 el.style.display='block';replaySeek(0);sfx('war')}
function replayStop(){if(!REPLAY)return;REPLAY=null;document.body.classList.remove('replay');const el=document.getElementById('rpbar');if(el)el.style.display='none';
 for(const k in anim)delete anim[k];mapKey=null;evSeen=null;FX.length=0;if(REAL)onState(REAL);poll()}
function replayDownload(){const d=REPLAY.d;ifSave(('Iron Feud replay '+(d.map_name||'')+' '+(d.saved_at||'')).replace(/[^\w -]/g,'').trim()+'.json',JSON.stringify(d),'application/json')}
function replayUI(){if(!REPLAY)return;const p=document.getElementById('rpplay');if(p)p.textContent=REPLAY.play?'⏸':'⏵';
 document.querySelectorAll('#rpspd button').forEach((b,i)=>b.classList.toggle('on',[1,2,4,8][i]==REPLAY.speed))}
function replaySeekDay(day){const f=REPLAY.d.frames;let i=f.findIndex(x=>x.day>=day);if(i<0)i=f.length-1;REPLAY.play=true;replaySeek(Math.max(0,i))}
function replayStep(n){REPLAY.play=false;replaySeek(REPLAY.i+n)}
function replaySeek(i){const R=REPLAY,F=R.d.frames;i=Math.max(0,Math.min(F.length-1,i));
 if(i<R.i){R.i=-1;R.units=new Map();R.parts={};R.log=[];for(const k in anim)delete anim[k];FX.length=0}
 const jump=i-R.i>1;
 while(R.i<i){R.i++;const f=F[R.i];if(f.g)for(const id of f.g)R.units.delete(id);if(f.u)for(const r of f.u)R.units.set(r[0],r);
  for(const k of['c','t','k','egg','farms','harbours','huts','terrain','res','season','winter','over','winner'])if(f[k]!==undefined)R.parts[k]=f[k];
  if(f.e)for(const e of f.e)R.log.push({day:f.day,text:e[0],who:e[1]});if(R.log.length>80)R.log.splice(0,R.log.length-80)}
 if(jump){for(const k in anim)delete anim[k]}
 const st=replayState();if(jump)evSeen=st.events.length?null:evSeen;onState(st);
 const f=F[R.i],mo=(R.d.moments||[]).filter(m=>m.day==f.day);
 document.getElementById('rpday').textContent=`Day ${f.day}`;const inp=document.querySelector('#rpline input');if(inp)inp.value=R.i;
 const cap=document.getElementById('rpcap'),cl=x=>(typeof cineClean=='function'?cineClean(x):x).replace(/#\d+/g,'');if(cap)cap.textContent=mo.length?'★ '+mo.map(m=>cl(m.text)).join('  ·  '):(f.e&&f.e.length?cl(f.e[f.e.length-1][0]):'');
 if(mo.length&&!jump)sfx('capture');replayUI()}
function replayState(){const R=REPLAY,d=R.d,P=R.parts,T=d.template,K=d.unit_keys,f=d.frames[R.i];const s=JSON.parse(JSON.stringify(T));
 s.day=f.day;s.demo=false;s.me=null;s.replay=true;s.over=!!P.over;s.winner=P.winner;s.summary=null;
 s.units=[...R.units.values()].map(r=>{const u={};K.forEach((k,j)=>u[k]=r[j]);u.hero=!!u.hero;u.afloat=!!u.afloat;u.cargo=u.cargo||[];u.relic=u.relic||null;u.name=d.names[String(u.id)]||'';u.xp=0;u.weak=false;u.wt=0;u.at=1;return u});
 if(P.c)s.cities.forEach((c,j)=>{const q=P.c[j];if(!q)return;[c.owner,c.wall,c.wallmax,c.held,c.size]=q;c.wonder=!!q[5];c.ocv=q[6];c.stone=!!q[7];c.project=null});
 if(P.k)s.kingdoms.forEach((k,j)=>{const q=P.k[j];if(q){k.alive=!!q[0];k.stars=q[1]}});
 for(const k of['egg','farms','harbours','huts','terrain','season','winter'])if(P[k]!==undefined)s[k]=P[k];
 if(P.t)s.towers=P.t;if(P.res&&s.resources)s.resources.forEach((r,j)=>{r.done=!!P.res[j]});
 s.events=R.log.slice();s.fallen=[];s.fallen_all=[];return s}
setInterval(()=>{if(!REPLAY||!REPLAY.play)return;REPLAY.acc+=.25*REPLAY.speed;if(REPLAY.acc>=1.6){REPLAY.acc=0;if(REPLAY.i>=REPLAY.d.frames.length-1){REPLAY.play=false;replayUI();if(REPLAY.watched>=REPLAY.d.frames.length*.8)achGive('historian');return}REPLAY.watched=(REPLAY.watched||0)+1;replaySeek(REPLAY.i+1)}},250);
async function replaysFill(){const el=document.getElementById('mreps');if(!el)return;let L=[];try{L=await(await fetch('/replays')).json()}catch(e){}
 el.innerHTML=(L.length?L.slice(0,30).map(x=>`<div class="srow"><div><b>${esc(x.name)}</b><div class="muted">${(x.size/1024|0)} KB</div></div><button onclick='replayOpen(${JSON.stringify(x.name)})'>🎬 Watch</button><button class="ghost" onclick='replayDel(${JSON.stringify(x.name)})'>🗑</button></div>`).join(''):'<div class="muted">No replays yet - every finished game saves one here.</div>')}
async function replayDel(n){if(!confirm('Delete this replay?'))return;await fetch('/replays/delete',{method:'POST',body:JSON.stringify({name:n})});replaysFill()}
// ================================================================ feedback from testers: a note with the details that help fix things
async function fbPost(kind,text,details){const G=REAL||S||{};
 try{const r=await fetch(fbTo(),{method:'POST',headers:{'Content-Type':'text/plain'},body:JSON.stringify({kind,text,details,name:(MP&&MP.name)||'',version:G.version,build:G.build,platform:fbPlatform()})});
  const d=await r.json().catch(()=>({}));return r.ok&&d.ok?d:{ok:false,error:d.error||'The feedback server didn\'t answer.'}}catch(e){return{ok:false,error:'Couldn\'t reach the feedback server (no internet?).'}}}
// ---- when the game itself trips up: it pauses, says so, and offers a crash report
function crashCheck(s){if(!s||!s.crash||s.host===false)return;const id=s.crash.t+'#'+s.crash.n;if(crashCheck.id===id)return;crashCheck.id=id;
 if(LS.get('crash_seen',{id:''}).id===id)return;LS.set('crash_seen',{id});
 let el=document.getElementById('crashbox');if(!el){el=document.createElement('div');el.id='crashbox';document.body.appendChild(el)}
 el.innerHTML=`<b>💥 Something went wrong on ${esc(s.crash.where)}.</b><div class="muted">The game paused so nothing else breaks. A crash report helps get it fixed - it only holds what went wrong and your game's details.</div>
  <div class="btns">${s.feedback_to?'<button class="go" onclick="crashSend()">📨 Send crash report</button>':'<button class="go" onclick="crashOpen()">Report it</button>'}<button class="ghost" onclick="crashClose(true)">Carry on</button></div><div id="crashmsg" class="muted"></div>`;el.classList.add('show')}
function crashClose(go){const el=document.getElementById('crashbox');if(el)el.classList.remove('show');if(go&&REAL&&REAL.paused&&!menuOpen)ctl('resume')}
function crashOpen(){crashClose(false);FBK='crash';menuOpenFn();menuShow('feedback')}
async function crashSend(){const m=document.getElementById('crashmsg');m.textContent='Sending…';const G=REAL||S||{};
 const r=await fbPost('crash',`The game hit an error on ${G.crash?G.crash.where:'?'}: ${G.crash?G.crash.msg:''}`,fbDetails()+'\n'+(await fbCrashes()));
 m.innerHTML=r.ok?'<span style="color:#4ade80">Sent - thank you!</span>':`<span style="color:#f87171">${esc(r.error)}</span>`;if(r.ok)setTimeout(()=>crashClose(true),1400)}
// ---- a newer build is out: say so once, with the right way to get it on this device
async function updCheck(){const G=REAL||S;if(!G||!G.site||!G.build||G.build=='dev'||RELAY||G.host===false)return;
 try{const j=await(await fetch(G.site+'version.json?t='+Date.now(),{cache:'no-store'})).json();if(!(+j.build>+G.build))return;
  if(String(LS.get('upd_skip',{b:''}).b)===String(j.build))return;
  let el=document.getElementById('updbar');if(!el){el=document.createElement('div');el.id='updbar';document.body.appendChild(el)}
  const app=!!window.Capacitor,web=window.IF_WEB&&!app;
  el.innerHTML=`⬆ <b>A new version of Iron Feud is out</b> <span class="muted">(build ${esc(String(j.build))}${j.date?', '+esc(j.date):''})</span>
   ${web?'<button class="go" onclick="location.reload()">Reload to update</button>':`<button class="go" onclick="window.open('${esc(G.site)}downloads.html','_blank')">Get it</button>`}
   <button class="ghost" onclick="LS.set('upd_skip',{b:'${esc(String(j.build))}'});this.parentElement.remove()">Later</button>
   ${(j.notes||[]).length?`<details class="updn"><summary>What's new</summary><ul>${j.notes.map(x=>`<li>${esc(x)}</li>`).join('')}</ul></details>`:''}`}catch(e){}}
setInterval(updCheck,20*60*1000);
const ERRLOG=[];window.addEventListener('error',e=>{ERRLOG.push(`${new Date().toISOString().slice(11,19)} ${e.message} @${(e.filename||'').split('/').pop()}:${e.lineno}:${e.colno}${e.error&&e.error.stack?'\n  '+String(e.error.stack).split('\n').slice(1,4).join('\n  '):''}`);if(ERRLOG.length>15)ERRLOG.shift();
 if(ERRLOG.length>=3&&!ERRLOG.told&&typeof toast=='function'){ERRLOG.told=1;toast('Something isn\'t working right. Menu → Send feedback includes the details.',false)}});
window.addEventListener('unhandledrejection',e=>{ERRLOG.push('promise: '+String(e.reason).slice(0,160));if(ERRLOG.length>15)ERRLOG.shift()});
let FBK='bug';
function feedbackHTML(){const kinds=[['bug','🐞 Something broke'],['crash','💥 It crashed'],['idea','💡 An idea'],['balance','⚖ Too hard / too easy'],['looks','🎨 Looks or sound'],['other','💬 Something else']];
 return `<h2>💬 Send feedback</h2><p class="lead">Thanks for testing Iron Feud! Tell us what happened or what you'd change. The game adds a few details (version, day, map, device) that help track problems down.</p>
 <h4>What is it about?</h4><div class="seg" id="fbkinds">${kinds.map(([k,l])=>`<button class="${FBK==k?'on':''}" onclick="FBK='${k}';document.querySelectorAll('#fbkinds button').forEach(b=>b.classList.toggle('on',b.dataset.k=='${k}'))" data-k="${k}">${l}</button>`).join('')}</div>
 <h4>Your note</h4><textarea id="fbtext" rows="7" style="width:100%;box-sizing:border-box;border-radius:8px;background:#0f141b;color:#eee;border:1px solid #2c3542;padding:10px;font:14px system-ui" placeholder="${FBK=='bug'?'What were you doing, what did you expect, and what happened instead?':'Tell us anything…'}"></textarea>
 <label class="chk"><input type="checkbox" id="fbdetails" checked> Include game details (version, day, map, device, recent errors)</label>
 <div class="btns" style="margin-top:10px;flex-wrap:wrap">${fbTo()?`<button class="go" onclick="fbSend('send')">📨 Send it</button>`:''}<button ${fbTo()?'class="ghost"':''} onclick="fbSend('save')">💾 Save it</button><button class="ghost" onclick="fbSend('copy')">📋 Copy to clipboard</button><button class="ghost" onclick="fbSend('mail')">✉ Email it</button><button class="ghost" onclick="fbSend('file')">⬇ Download as a file</button></div>
 <div id="fbmsg" class="note">${fbTo()?'<b>Send it</b> goes straight to the person making the game, with the details ticked above. ':''}${window.IF_WEB?'<b>Save it</b> keeps the note in this browser - use Copy or Email to send it to whoever shared the game with you.':'<b>Save it</b> puts the note in the <b>feedback</b> folder next to the game - send that folder (or use Copy or Email) to whoever shared the game with you.'}</div>`}
const fbTo=()=>{const G=REAL||S||{};return G.feedback_to||''};
function fbDetails(){const G=REAL||S||{};return `version ${G.version||'?'} build ${G.build||'dev'}${window.IF_WEB?' (web)':''}${RELAY?' (online guest)':''} · day ${G.day} · ${G.map_name||G.map_type||''} ${G.N}×${G.N} · ${(G.kingdoms||[]).length} kingdoms${G.season?' · '+G.season:''}${G.tutorial?' · lesson':''}
device ${navigator.userAgent}\nscreen ${innerWidth}×${innerHeight} @${devicePixelRatio} · graphics ${OPT.res}\nwhen ${new Date().toString()}\n${ERRLOG.length?'page errors:\n'+ERRLOG.join('\n'):'no page errors seen'}`}
async function fbCrashes(){const G=REAL||S||{};if(!G.crash||G.host===false)return'';try{const d=await(await fetch('/crashes')).json();return (d.crashes||[]).slice(-3).map(c=>`---- game error #${c.n} (${c.t}, ${c.where}) ----\n${c.tb}`).join('\n')}catch(e){return''}}
function fbPlatform(){return window.Capacitor?'Android app':window.IF_WEB?'Web browser':RELAY?'Online guest':(/Mac/.test(navigator.platform)?'Mac':/Win/.test(navigator.platform)?'Windows':navigator.platform)+' desktop'}
function fbText(){const t=(document.getElementById('fbtext')||{}).value||'',inc=(document.getElementById('fbdetails')||{}).checked!==false,G=REAL||S||{};
 let s=`Iron Feud feedback - ${FBK}\n\n${t.trim()}\n`;
 if(inc)s+=`\n---- details ----\nversion ${G.version||'?'}${window.IF_WEB?' (web)':''} · day ${G.day} · ${G.map_name||G.map_type||''} ${G.N}×${G.N} · ${(G.kingdoms||[]).length} kingdoms${G.season?' · '+G.season:''}${G.tutorial?' · lesson':''}
device ${navigator.userAgent}\nscreen ${innerWidth}×${innerHeight} @${devicePixelRatio} · graphics ${OPT.res}\nwhen ${new Date().toString()}\n${ERRLOG.length?'errors:\n'+ERRLOG.join('\n'):'no errors seen'}\n`;
 return s}
async function fbSend(how){const txt=fbText(),msg=document.getElementById('fbmsg');if(!(document.getElementById('fbtext')||{}).value.trim()){msg.innerHTML='<span class=bad>Write a few words first.</span>';return}
 if(how=='send'){const inc=(document.getElementById('fbdetails')||{}).checked!==false;msg.innerHTML='Sending…';
  const r=await fbPost(FBK,(document.getElementById('fbtext')||{}).value.trim(),inc?fbDetails()+'\n'+(await fbCrashes()):'');
  msg.innerHTML=r.ok?`<span class=ok>Sent - thank you! (It's number ${r.issue}.)</span>`:`<span class=bad>${esc(r.error||'Could not send it.')} You can still Save, Copy or Email it.</span>`;if(r.ok)document.getElementById('fbtext').value='';return}
 if(how=='save'){try{const r=await(await fetch('/feedback',{method:'POST',body:JSON.stringify({kind:FBK,text:txt})})).json();msg.innerHTML=r.ok?`<span class=ok>Saved as "${esc(r.file)}". Thank you!</span>`:'<span class=bad>Could not save it - try Copy instead.</span>'}catch(e){msg.innerHTML='<span class=bad>Could not save it - try Copy instead.</span>'}}
 if(how=='copy'){try{await navigator.clipboard.writeText(txt);msg.innerHTML='<span class=ok>Copied - paste it into a message. Thank you!</span>'}catch(e){msg.innerHTML='<span class=bad>Your browser blocked copying. Use Download instead.</span>'}}
 if(how=='mail')location.href='mailto:?subject='+encodeURIComponent('Iron Feud feedback ('+FBK+')')+'&body='+encodeURIComponent(txt.slice(0,1800));
 if(how=='file')ifSave('Iron Feud feedback '+new Date().toISOString().slice(0,16).replace(/[:T]/g,'-')+'.txt',txt,'text/plain');
 sfx('select')}
// ================================================================ the intro: a short story told over the island, with battle music
let INTRO=null;
// ---- the narrator: the device's own voice reads the intro (free, works offline). Deep, slow, British if it can find one.
const VOX={v:null,ready:false};
function voxPick(){const S2=window.speechSynthesis;if(!S2)return null;const vs=S2.getVoices().filter(v=>/^en/i.test(v.lang));if(!vs.length)return null;
 const score=v=>{const n=v.name;let k=0;if(/en-GB/i.test(v.lang))k+=4;if(/premium|enhanced|natural|neural|online/i.test(n))k+=6;
  if(/Daniel|Arthur|Oliver|George|Ryan|Thomas|Alfie|Guy|Brian|Google UK English Male|Male/i.test(n))k+=5;
  if(/Female|Samantha|Karen|Moira|Tessa|Fiona|Serena|Kate|Libby|Sonia|Martha|Victoria|Zira|Hazel|Susan/i.test(n))k-=4;
  if(/Albert|Bad News|Bahh|Bells|Boing|Bubbles|Cellos|Wobble|Good News|Jester|Organ|Superstar|Trinoids|Whisper|Zarvox|Fred|Junior|Ralph|Grandpa|Rocko|Eddy|Reed|Shelley|Sandy|Flo/i.test(n))k-=20;
  if(v.localService)k+=1;return k};
 return vs.sort((a,b)=>score(b)-score(a))[0]}
function voxInit(){if(VOX.ready||!window.speechSynthesis)return;VOX.ready=true;const S2=speechSynthesis;VOX.v=voxPick();
 S2.onvoiceschanged=()=>{VOX.v=voxPick()};try{const u=new SpeechSynthesisUtterance(' ');u.volume=0;S2.speak(u)}catch(e){}}   // a silent word, so phones allow speech later
const voxOn=()=>!!window.speechSynthesis&&OPT.voice!==false&&!OPT.mute&&OPT.master>0;
function voxSay(txt,rate){return new Promise(res=>{if(!voxOn())return res(false);
 try{const S2=speechSynthesis,u=new SpeechSynthesisUtterance(txt.replace(/…/g,', ').replace(/\.\.\./g,', '));if(!VOX.v)VOX.v=voxPick();if(VOX.v)u.voice=VOX.v;
  u.lang=(VOX.v&&VOX.v.lang)||'en-GB';u.rate=rate||.86;u.pitch=.78;u.volume=Math.min(1,OPT.master/100*1.15);
  let done=false;const fin=()=>{if(!done){done=true;voxDuck(false);res(true)}};u.onend=fin;u.onerror=fin;setTimeout(fin,(txt.length*95+2500)/(rate||.86));
  voxDuck(true);S2.speak(u)}catch(e){res(false)}})}
function voxStop(){try{if(window.speechSynthesis)speechSynthesis.cancel()}catch(e){}voxDuck(false)}
function voxDuck(on){if(!AU.ctx||!AU.music)return;AU.music.gain.setTargetAtTime(OPT.music/100*.55*(on?.35:1),AU.ctx.currentTime,on?.15:.6)}
const INTRO_LINES=[
 ['In the age before kings, the island knew one law…',0],
 ['…the Iron Crown, which bound eight peoples in peace.',1],
 ['Then the Crown was shattered, and its pieces were lost to the sea.',2],
 ['CIVS',3],
 ['Each swore the island would be theirs alone.',4],
 ['Villages burned. Walls fell. Heroes were made, and broken.',5],
 ['Now a new ruler rises to end the feud…',6],
 ['…and that ruler is you.',7]];
function cssMix(h,k){const n=parseInt(h.slice(1),16),c=[n>>16,(n>>8)&255,n&255].map(v=>Math.round(v+(255-v)*k));return`rgb(${c})`}
function introSplash(){const d=document.createElement('div');d.id='isplash';d.innerHTML='<b>IRON <i>FEUD</i></b><span>Click to begin</span>';
 const go=()=>{d.remove();document.removeEventListener('keydown',kd,true);auInit();voxInit();introPlay()};const kd=e=>{e.preventDefault();go()};
 d.onclick=go;document.addEventListener('keydown',kd,true);document.body.appendChild(d)}
function introShots(){const N=S&&S.N||16,c=N/2,caps=(S.cities||[]).filter(x=>x.capital),cap=caps[0]||{x:c,y:c};
 let fight={x:c,y:c},best=1e9;const U=S.units||[];for(let i=0;i<U.length;i++)for(let j=i+1;j<U.length;j++){const a=U[i],b=U[j];if(a.owner===b.owner)continue;const d=Math.max(Math.abs(a.x-b.x),Math.abs(a.y-b.y))+Math.hypot(a.x-c,a.y-c)*.05;if(d<best){best=d;fight={x:(a.x+b.x)/2,y:(a.y+b.y)/2}}}
 const P=(x,z,dist,pitch,yaw)=>({tx:x+.5,tz:z+.5,dist,pitch,yaw});
 return[[P(c,c,34,1.15,-.3),P(c,c,24,.85,.5)],[P(c,c,20,.8,.5),P(cap.x,cap.y,11,.55,1.1)],[P(-1,c,9,.22,1.57),P(c*.4,N+1,7,.2,2.4)],
  null,[P(cap.x,cap.y,6,.35,2.6),P(cap.x,cap.y,9,.6,3.6)],[P(fight.x,fight.y,7,.3,4),P(fight.x,fight.y,5,.42,4.8)],
  [P(fight.x,fight.y,5,.3,5),P(c,c,16,.7,5.6)],[P(c,c,16,.7,5.6),P(c,c,30,1.05,6.2)]]}
async function introPlay(){if(INTRO)return;voxInit();let el=document.getElementById('intro');
 if(!el){el=document.createElement('div');el.id='intro';el.innerHTML='<div class="vig"></div><div class="bar t"></div><div class="bar b"></div><div class="civs"></div><div class="ln"></div><div class="ttl"><b>IRON <i>FEUD</i></b><small>Eight civilizations · One island · No mercy</small></div><div class="blk"></div><button class="skip" onclick="introEnd()">Skip intro ▸</button>';document.body.appendChild(el)}
 const I=INTRO={done:false,cam:null};let wake=null;I.stop=()=>{I.done=true;if(wake)wake()};const nap=ms=>new Promise(r=>{wake=r;setTimeout(r,ms)});
 menuOpen=false;document.getElementById('menu').classList.remove('open');document.body.classList.add('intro');el.classList.add('on');
 const blk=el.querySelector('.blk'),ln=el.querySelector('.ln'),tt=el.querySelector('.ttl'),cv2=el.querySelector('.civs');blk.style.opacity='1';ln.classList.remove('on');tt.classList.remove('on');
 const kd=e=>{if(['Escape',' ','Enter'].includes(e.key)){e.preventDefault();introEnd()}};document.addEventListener('keydown',kd,true);I.kd=kd;
 for(let w=0;w<40&&!I.done&&!(DEMO&&S&&S.demo);w++)await nap(150);   // wait for the battle on the island to load
 const shots=introShots();
 const camRun=(A,B,secs)=>{const t0=performance.now();I.cam={A,B,t0,secs}};
 await nap(400);blk.style.opacity='0';
 for(let k=0;k<INTRO_LINES.length&&!I.done;k++){const[txt,si]=INTRO_LINES[k];
  if(txt=='CIVS'){const caps=(S.cities||[]).filter(x=>x.capital);const order=CIV_ORDER.slice(0,8);
   for(let j=0;j<order.length&&!I.done;j++){const cv=CIVS[order[j]],cp=caps[j%Math.max(1,caps.length)]||{x:S.N/2,y:S.N/2};
    camRun({tx:cp.x+.5,tz:cp.y+.5,dist:8,pitch:.5,yaw:j*.8},{tx:cp.x+.5,tz:cp.y+.5,dist:6.5,pitch:.42,yaw:j*.8+.35},1.3);
    cv2.textContent=cv.people;cv2.style.color=cssMix(cv.color,.45);cv2.style.textShadow=`0 0 3px #000,0 0 18px #000,0 0 34px ${cv.color},0 3px 10px #000`;cv2.classList.add('on');try{introDrum(j==order.length-1)}catch(e){}const said=voxSay(cv.people,1.02);await nap(1050);if(voxOn())await Promise.race([said,nap(900)]);cv2.classList.remove('on');await nap(200)}
   continue}
  const sh=shots[si]||shots[0];camRun(sh[0],sh[1],7.5);ln.textContent=txt;ln.classList.add('on');await nap(500);const said=voxSay(txt);await nap(4100+txt.length*20);if(voxOn()&&!I.done)await Promise.race([said.then(()=>nap(500)),nap(9000)]);ln.classList.remove('on');await nap(1100)}
 if(!I.done){tt.classList.add('on');setTimeout(()=>{if(!I.done)voxSay('Iron Feud.',.8)},700);await nap(5200)}
 introEnd()}
function introEnd(){const I=INTRO;if(!I)return;I.done=true;if(I.stop)I.stop();voxStop();document.removeEventListener('keydown',I.kd,true);
 const el=document.getElementById('intro');const blk=el.querySelector('.blk');blk.style.opacity='1';LS.set('introSeen',{v:1});
 setTimeout(()=>{el.classList.remove('on');el.querySelectorAll('.on').forEach(x=>x.classList.remove('on'));document.body.classList.remove('intro');INTRO=null;menuOpenFn(true)},1300)}
function introCam(){const I=INTRO;if(!I||!I.cam)return false;const{A,B,t0,secs}=I.cam,k=Math.min(1,(performance.now()-t0)/1000/secs),e=k*k*(3-2*k);
 for(const q of['tx','tz','dist','pitch','yaw'])cam[q]=A[q]+(B[q]-A[q])*e;return true}
function introDrum(big){if(!AU.ctx||OPT.mute)return;const t=AU.ctx.currentTime;noise(t,.5,big?.5:.3,'lowpass',180,AU.music);tone(big?55:68,t,.6,'sine',big?.5:.32,AU.music,38)}
async function menuLoads(){const el=document.getElementById('mloads');try{const r=await fetch('/saves');const L=await r.json();
 el.innerHTML=L.length?L.map(x=>`<div class="srow"><div><b>${esc(x.name)}</b><div class="muted">day ${x.day} · ${x.map}×${x.map} · ${esc(x.kingdoms.join(', '))}${x.over?' · finished':''} · ${esc(x.saved_at||'')}</div></div>
  <button onclick='menuLoad(${JSON.stringify(x.name)})'>Load</button></div>`).join(''):'No saved games yet.'}catch(e){el.textContent='Could not reach the game.'}}
async function menuLoad(name){STATEGEN++;const r=await fetch('/load',{method:'POST',body:JSON.stringify({name})});const d=await r.json();
 if(d.ok){sel=null;mapKey=null;passedFor=null;evSeen=null;evRead=null;await poll();menuPaused=true;menuContinue()}else toast(d.error||'Could not load')}

// ---- options
let optTab='audio';
function optTabSet(t){optTab=t;document.getElementById('mpanel').innerHTML=optionsHTML()}
function optSet(k,v){OPT[k]=v;if(k=='res')OPT.resManual=true;saveOpts();if(k=='cb'&&S)onState(Object.assign({},S));if(k=='names'){showNames=v;const nb=document.getElementById('namesbox');if(nb)nb.checked=v}if(k=='speed')ctl('speed',v);
 if(['mute','res','hp','water','confirmEnd','turnSound','names','touch1'].includes(k))document.getElementById('mpanel').innerHTML=optionsHTML();
 else{const b=document.getElementById('ov_'+k);if(b)b.textContent=k=='speed'?(+v).toFixed(1)+'s':v}}
function sl(k,label,min,max,stp,fmt){const v=OPT[k];return `<div class="slider"><span>${label}</span><input type="range" min="${min}" max="${max}" step="${stp}" value="${v}" oninput="optSet('${k}',+this.value)"><b id="ov_${k}">${fmt?fmt(v):v}</b></div>`}
function ck(k,label){return `<label class="chk"><input type="checkbox" ${OPT[k]?'checked':''} onchange="optSet('${k}',this.checked)"> ${label}</label>`}
function optionsHTML(){const tabs=[['audio','🔊 Audio'],['graphics','🖥 Graphics'],['gameplay','🎲 Gameplay'],['controls','🎮 Controls']];
 let h=`<h2>Options</h2><p class="lead">Saved in this browser. They apply straight away.</p><div class="tabs">${tabs.map(([k,l])=>`<button class="${optTab==k?'on':''}" onclick="optTabSet('${k}')">${l}</button>`).join('')}</div>`;
 if(optTab=='audio')h+=sl('master','Master volume',0,100,1)+sl('music','Music',0,100,1)+sl('fx','Sound effects',0,100,1)+sl('amb','Nature sounds',0,100,1)+ck('voice','Narrator voice in the intro')+ck('mute','Mute everything')+ck('turnSound','Play a bell when it is your turn')+
  `<div class="btns" style="margin-top:10px"><button class="ghost" onclick="auInit();sfx('capture')">▶ Test effects</button><button class="ghost" onclick="auInit();sfx('war')">▶ War drums</button></div>
  <div class="note">All sound is made live by the game - there are no sound files. The music is a slow tune on a lute and drum that never quite repeats. Nature sounds follow the camera: waves and gulls by the sea, birdsong over fields and woods, crickets and owls at night, rain and wind in bad weather.</div>`;
 if(optTab=='graphics')h+=`<h4>Render quality</h4>${optSeg('res',[['low','Low','fastest'],['medium','Medium'],['high','High','sharpest']])}
  <h4>On the map</h4>${ck('names','Show city names')}${ck('water','Animated water')}${ck('menubg','Cinematic battle behind the main menu')}<label class="setting">City area borders <select onchange="optSet('areas',this.value)"><option value="selected" ${OPT.areas!='always'?'selected':''}>Only for the city I select or point at</option><option value="always" ${OPT.areas=='always'?'selected':''}>Always, for every city</option></select></label>${ck('daynight','Day and night (the light changes as the days pass)')}${ck('weather','Weather (rain, fog and snow - looks only, no effect on play)')}
  <h4>Accessibility</h4>${ck('cb','Colour-blind friendly kingdom colours')}<div class="note">Swaps every kingdom to a palette that stays easy to tell apart with red-green or blue-yellow colour blindness.</div>
  <h4>Health bars</h4>${optSeg('hp',[['always','Always'],['damaged','Only when hurt']])}`;
 if(optTab=='gameplay')h+=`<h4>Speed of computer turns</h4>`+sl('speed','Seconds per day',0,3,.1,v=>(+v).toFixed(1)+'s')+
  `<div class="note">How long the game waits between days when only computer players are moving. You can also change this in the side panel.</div>
  <h4>Turns</h4>${ck('confirmEnd','Ask before ending a turn while Ironlings can still act')}
  <h4>Rules and AI</h4><button class="ghost" onclick="openSettings()">🧠 Open AI &amp; advanced rules</button>`;
 if(optTab=='controls')h+=`<h4>Touch screens</h4>${optSeg('touch1',[['pan','One finger moves the map','twist two fingers to turn'],['rotate','One finger turns the view','two fingers to move']])}<div class="note">On a phone or tablet: tap to select or give an order, pinch to zoom, and press and hold on a tile to see what's there.</div><h4>Keys and mouse</h4><div class="keys"><span>Select / give an order</span><span>Left click (tap on a phone)</span><span>Rotate the view</span><span>Left drag</span>
  <span>Pan the view</span><span>Right drag or <kbd>Shift</kbd> + drag</span><span>Zoom</span><span>Mouse wheel (pinch on a phone)</span><span>Reset the view</span><span>Double click</span>
  <span>Next Ironling</span><span><kbd>N</kbd> or <kbd>Space</kbd></span><span>Next / previous city</span><span><kbd>C</kbd> / <kbd>Shift</kbd>+<kbd>C</kbd>, or 🏠 under the minimap</span><span>End turn</span><span><kbd>Enter</kbd></span><span>Deselect</span><span><kbd>Esc</kbd></span>
  <span>Open this menu</span><span><kbd>M</kbd> or the ☰ Menu button</span><span>Jump on the map</span><span>Click the minimap</span></div>`;
 return h}
function optSeg(k,opts){return `<div class="seg">${opts.map(([v,l,sub])=>`<button class="${OPT[k]==v?'on':''}" onclick="optSet('${k}','${v}')">${l}${sub?`<small>${sub}</small>`:''}</button>`).join('')}</div>`}
// save a file for the player: through the host's download service when the page is hosted as an artifact, else a plain download
let DLNS;if(window.claude&&window.claude.use)window.claude.use('downloads').then(n=>{DLNS=n}).catch(()=>{});
async function ifSave(name,text,type){if(DLNS){try{await DLNS.save({filename:name,data:text});return true}catch(e){toast('The file was not saved');return false}}
 const b=new Blob([text],{type:type||'application/octet-stream'}),a=document.createElement('a');a.href=URL.createObjectURL(b);a.download=name;document.body.appendChild(a);a.click();a.remove();return true}
// ================================================================ map editor: draw your own island, save it, share it, play it
const ED={m:null,tool:'.',brush:1,undo:[],file:null,down:false};
const ED_T={'~':['🌊','Sea','#2b78b4'],'.':['🌿','Grass','#7cc25a'],'f':['🌲','Forest','#3f8a3a'],'^':['⛰','Mountain','#8c8677'],'r':['〰','River','#4fb0e0']};
const ED_M={cap:['🏰','Capital spot'],vil:['🏠','Village'],fish:['🐟','Fish'],fruit:['🍎','Fruit'],ore:['⛏','Ore'],erase:['✖','Clear spot']};
async function mapsList(){try{return await(await fetch('/maps')).json()}catch(e){return[]}}
async function mapsPost(a,d){try{return await(await fetch('/maps/'+a,{method:'POST',body:JSON.stringify(d)})).json()}catch(e){return{ok:false,error:'no connection'}}}
let MAPLIST=[];
async function mapsRefresh(){MAPLIST=await mapsList();return MAPLIST}
function customPick(s){if(!customPick.loaded){customPick.loaded=1;mapsRefresh().then(()=>{if(menuOpen&&(menuPanel=='skirmish'||menuPanel=='campaign'))document.getElementById('mpanel').innerHTML=setupHTML(mode)})}
 return `<h4>Your map</h4>${MAPLIST.length?`<select onchange="setSt('cmap',this.value)">${MAPLIST.map(m=>`<option value="${esc(m.file)}" ${s.cmap==m.file?'selected':''}>${esc(m.name)} (${m.size}×${m.size}, ${m.capitals} capital spots, ${m.villages} villages)</option>`).join('')}</select>`:'<div class="note" style="margin-top:0">You have no maps yet.</div>'}
  <div class="btns" style="margin-top:6px"><button class="ghost" onclick="menuShow('maps')">✏ Open the map editor</button></div>`}
function mapsHTML(){return `<h2>✏ Map editor</h2><p class="lead">Draw your own island - sea, grass, forest, mountains and rivers - then place capitals, villages and resources. Save it, play it, or share the file with friends.</p>
 <h4>Start a new map</h4><div class="btns" style="flex-wrap:wrap"><button onclick="edNew('random',16)">🎲 Random island (small)</button><button onclick="edNew('random',24)">🎲 Random island (medium)</button><button onclick="edNew('random',32)">🎲 Random island (large)</button>
 <button class="ghost" onclick="edNew('sea',20)">🌊 Empty sea</button><button class="ghost" onclick="edNew('land',20)">🌿 All grass</button><button class="ghost" onclick="edImport()">📂 Open a map file…</button></div>
 <h4>Your maps</h4><div id="mapslist" class="muted">Loading…</div>
 <div class="note">Maps are saved in the <b>maps</b> folder next to the game. To play one, pick <b>✏ My map</b> under World in Skirmish or Campaign.</div>`}
async function mapsFill(){const el=document.getElementById('mapslist');if(!el)return;const L=await mapsRefresh();
 el.innerHTML=L.length?L.map(m=>`<div class="loadrow" style="display:flex;align-items:center;gap:8px;margin:4px 0"><span style="flex:1"><b>${esc(m.name)}</b> <small class="muted">${m.size}×${m.size} · ${m.capitals} capital spots · ${m.villages} villages</small></span>
  <button class="ghost" onclick="edOpen('${esc(m.file)}')">✏ Edit</button><button onclick="edPlay('${esc(m.file)}')">▶ Play</button><button class="ghost" onclick="edDel('${esc(m.file)}')">🗑</button></div>`).join(''):'No maps yet - start one above.'}
async function edDel(f){if(!confirm('Delete this map?'))return;await mapsPost('delete',{name:f});mapsFill()}
function edPlay(f){customPick.loaded=0;const s=st('skirmish');s.world='custom';s.cmap=f;SETUP.skirmish=s;LS.set('setup',SETUP);edClose();menuShow('skirmish')}
async function edNew(kind,n){let m;if(kind=='random'){toast('Raising an island…',true);const r=await mapsPost('random',{size:n,kind:'continent'});if(!r.ok){toast(r.error||'Could not make a map');return}m=r.map;m.name='My island'}
 else m={name:kind=='sea'?'My sea map':'My map',size:n,terrain:Array.from({length:n},(_,y)=>Array.from({length:n},(_,x)=>kind=='sea'||x==0||y==0||x==n-1||y==n-1?'~':'.').join('')),capitals:[],villages:[],resources:[]};
 ED.file=null;edStart(m)}
async function edOpen(f){const r=await mapsPost('load',{name:f});if(!r.ok||!r.map){toast('Could not open that map');return}ED.file=f;edStart(r.map)}
function edImport(){const i=document.createElement('input');i.type='file';i.accept='.json,.ifmap,application/json';i.onchange=async()=>{try{const t=await i.files[0].text();const r=await mapsPost('check',{map:JSON.parse(t)});if(!r.ok)throw 0;ED.file=null;edStart(r.map)}catch(e){toast("That file isn't an Iron Feud map")}};i.click()}
function edStart(m){ED.m={name:m.name,size:m.size,author:m.author||'',terrain:m.terrain.map(r=>r.split('')),capitals:m.capitals.map(p=>p.slice()),villages:m.villages.map(p=>p.slice()),resources:(m.resources||[]).map(p=>p.slice())};ED.undo=[];
 let el=document.getElementById('editor');if(!el){el=document.createElement('div');el.id='editor';document.body.appendChild(el)}
 el.innerHTML=`<div id="edcan"><canvas id="edc"></canvas><div id="edhelp">Click or drag to paint · Ctrl+Z to undo · Esc to close</div></div><div id="edside"></div>`;el.classList.add('open');
 const cv=document.getElementById('edc');const at=e=>{const r=cv.getBoundingClientRect(),n=ED.m.size;return[Math.floor((e.clientX-r.left)/r.width*n),Math.floor((e.clientY-r.top)/r.height*n)]};
 cv.onpointerdown=e=>{if(e.button==2)return;cv.setPointerCapture(e.pointerId);ED.down=true;edPush();edPaint(...at(e),true)};
 cv.onpointermove=e=>{const p=at(e);ED.hover=p;if(ED.down)edPaint(...p,false);else edDraw()};cv.onpointerup=cv.onpointercancel=()=>{ED.down=false;edSide()};cv.oncontextmenu=e=>e.preventDefault();
 window.addEventListener('resize',edDraw);edSide();edDraw()}
function edClose(){const el=document.getElementById('editor');if(el)el.classList.remove('open');if(menuOpen&&menuPanel=='maps')mapsFill()}
function edPush(){ED.undo.push(JSON.stringify(ED.m));if(ED.undo.length>60)ED.undo.shift()}
function edUndo(){const u=ED.undo.pop();if(u){ED.m=JSON.parse(u);edSide();edDraw()}}
document.addEventListener('keydown',e=>{const el=document.getElementById('editor');if(!el||!el.classList.contains('open'))return;if((e.ctrlKey||e.metaKey)&&e.key=='z'){e.preventDefault();edUndo()}if(e.key=='Escape')edClose()},true);
const edEq=(p,x,y)=>p[0]==x&&p[1]==y;
function edPaint(x,y,first){const m=ED.m,n=m.size;if(x<0||y<0||x>=n||y>=n)return;const T=m.terrain,tool=ED.tool;
 if(ED_T[tool]){const b=ED.brush-1;for(let dy=-b;dy<=b;dy++)for(let dx=-b;dx<=b;dx++){const X=x+dx,Y=y+dy;if(X<0||Y<0||X>=n||Y>=n)continue;T[Y][X]=tool;
   if(tool=='~'){m.capitals=m.capitals.filter(p=>!edEq(p,X,Y));m.villages=m.villages.filter(p=>!edEq(p,X,Y));m.resources=m.resources.filter(p=>!edEq(p,X,Y)||p[2]=='fish')}
   else m.resources=m.resources.filter(p=>!edEq(p,X,Y)||p[2]!='fish')}}
 else if(first){const clear=()=>{m.capitals=m.capitals.filter(p=>!edEq(p,x,y));m.villages=m.villages.filter(p=>!edEq(p,x,y));m.resources=m.resources.filter(p=>!edEq(p,x,y))};
  if(tool=='erase')clear();
  else if(tool=='cap'||tool=='vil'){if(tool=='cap'&&m.capitals.length>=8&&!m.capitals.some(p=>edEq(p,x,y))){toast('8 capital spots at most');return}clear();if(T[y][x]=='~'||T[y][x]=='^'||T[y][x]=='r')T[y][x]='.';(tool=='cap'?m.capitals:m.villages).push([x,y])}
  else{const sea=T[y][x]=='~';if((tool=='fish')!=sea){toast(tool=='fish'?'Fish go in the sea':'Put that on land');return}clear();m.resources.push([x,y,tool])}}
 edDraw()}
function edDraw(){const cv=document.getElementById('edc');if(!cv||!ED.m)return;const box=document.getElementById('edcan'),n=ED.m.size,px=Math.max(6,Math.floor(Math.min(box.clientWidth-30,box.clientHeight-50)/n));
 const W=px*n;if(cv.width!=W){cv.width=cv.height=W;cv.style.width=cv.style.height=W+'px'}const g=cv.getContext('2d');
 for(let y=0;y<n;y++)for(let x=0;x<n;x++){const t=ED.m.terrain[y][x];g.fillStyle=ED_T[t][2];g.fillRect(x*px,y*px,px,px);
  if(t=='f'){g.fillStyle='#2c6a2b';g.beginPath();g.moveTo(x*px+px*.5,y*px+px*.15);g.lineTo(x*px+px*.8,y*px+px*.8);g.lineTo(x*px+px*.2,y*px+px*.8);g.fill()}
  if(t=='^'){g.fillStyle='#d8d4c8';g.beginPath();g.moveTo(x*px+px*.5,y*px+px*.12);g.lineTo(x*px+px*.68,y*px+px*.42);g.lineTo(x*px+px*.32,y*px+px*.42);g.fill()}}
 g.strokeStyle='rgba(0,0,0,.12)';g.lineWidth=1;g.beginPath();for(let i=1;i<n;i++){g.moveTo(i*px+.5,0);g.lineTo(i*px+.5,W);g.moveTo(0,i*px+.5);g.lineTo(W,i*px+.5)}g.stroke();
 g.textAlign='center';g.textBaseline='middle';g.font=`${Math.floor(px*.72)}px system-ui`;
 const ico=(p,s)=>g.fillText(s,p[0]*px+px/2,p[1]*px+px/2+1);
 for(const r of ED.m.resources)ico(r,ED_M[r[2]][0]);for(const v of ED.m.villages)ico(v,'🏠');
 ED.m.capitals.forEach((c,i)=>{g.fillStyle='rgba(226,182,90,.25)';g.fillRect((c[0]-1)*px,(c[1]-1)*px,px*3,px*3);g.fillStyle='#000';ico(c,'🏰');g.font=`bold ${Math.floor(px*.42)}px system-ui`;g.fillStyle='#fff';g.fillText(i+1,c[0]*px+px*.85,c[1]*px+px*.2);g.font=`${Math.floor(px*.72)}px system-ui`});
 if(ED.hover&&!ED.down){const b=ED_T[ED.tool]?ED.brush-1:0;g.strokeStyle='#ffe28a';g.lineWidth=2;g.strokeRect((ED.hover[0]-b)*px+1,(ED.hover[1]-b)*px+1,(2*b+1)*px-2,(2*b+1)*px-2)}}
function edCheck(){const m=ED.m,w=[],n=m.size,T=m.terrain;let land=0;for(const r of T)for(const c of r)if(c!='~')land++;
 const all=[...m.capitals,...m.villages];for(let i=0;i<all.length;i++)for(let j=i+1;j<all.length;j++)if(Math.max(Math.abs(all[i][0]-all[j][0]),Math.abs(all[i][1]-all[j][1]))<3){w.push('Some cities are closer than 3 tiles - they will share land.');i=all.length;break}
 if(m.capitals.length<2)w.push(`Only ${m.capitals.length} capital spot${m.capitals.length==1?'':'s'} - the game will find spots for the rest.`);
 if(land<n*n*.2)w.push('Very little land.');if(!m.villages.length)w.push('No villages to fight over.');
 return{land,w}}
function edSide(){const m=ED.m,c=edCheck(),el=document.getElementById('edside');if(!el)return;
 el.innerHTML=`<h3>✏ Map editor</h3><input type="text" value="${esc(m.name)}" maxlength="40" onchange="ED.m.name=this.value||'My map'" placeholder="Map name">
 <h4>Paint the land</h4><div class="edtools">${Object.entries(ED_T).map(([k,v])=>`<button class="${ED.tool==k?'on':''}" onclick="ED.tool='${k}';edSide()"><i>${v[0]}</i>${v[1]}</button>`).join('')}</div>
 <h4>Brush size</h4><div class="edtools">${[1,2,3].map(b=>`<button class="${ED.brush==b?'on':''}" onclick="ED.brush=${b};edSide()">${b==1?'1 tile':b==2?'3×3':'5×5'}</button>`).join('')}</div>
 <h4>Place</h4><div class="edtools">${Object.entries(ED_M).map(([k,v])=>`<button class="${ED.tool==k?'on':''}" onclick="ED.tool='${k}';edSide()"><i>${v[0]}</i>${v[1]}</button>`).join('')}</div>
 <div id="edinfo">${m.size}×${m.size} · ${m.capitals.length} capital spots · ${m.villages.length} villages · ${m.resources.length} resources<br>
  ${c.w.length?c.w.map(x=>`<span class="bad">⚠ ${x}</span>`).join('<br>'):'<span class="good">✓ Ready to play</span>'}<br><small>Capital spots are shared out at random between the kingdoms. With no resources placed, the game adds its own.</small></div>
 <div class="edrow"><button class="ghost" onclick="edUndo()" ${ED.undo.length?'':'disabled'}>↶ Undo</button><button class="ghost" onclick="edPush();ED.m.resources=[];edSide();edDraw()">Clear resources</button></div>
 <div class="edrow"><button onclick="edSave()">💾 Save</button><button onclick="edSave(true)">▶ Save &amp; play</button></div>
 <div class="edrow"><button class="ghost" onclick="edExport()">⬇ Download file</button><button class="ghost" onclick="edClose()">✕ Close</button></div>`}
function edOut(){const m=ED.m;return{name:m.name,size:m.size,author:m.author,terrain:m.terrain.map(r=>r.join('')),capitals:m.capitals,villages:m.villages,resources:m.resources}}
async function edSave(play){const r=await mapsPost('save',{map:edOut()});if(!r.ok){toast(r.error||'Could not save');return}ED.file=r.file;toast('Saved "'+ED.m.name+'"',true);sfx('build');achGive('cartographer');if(play)edPlay(r.file)}
function edExport(){ifSave((ED.m.name||'map').replace(/[^\w -]/g,'')+'.ifmap.json',JSON.stringify(edOut()),'application/json')}
// ================================================================ How to play: guided lessons
const LESSON_META=[
 ['move','First steps','Select an Ironling, move it, and end your turn.','2 min'],
 ['fight','Fighting','Attack from range and up close, and use cover and numbers.','3 min'],
 ['capture','Taking cities','Capture villages to earn more stars every day.','3 min'],
 ['build','Training and building','Train Ironlings and raise walls with a Builder.','3 min'],
 ['grow','Growing and research','Harvest food for a bigger army, and research upgrades.','3 min'],
 ['kingdom','Your kingdom at a glance','The panels, the minimap, and how to win.','2 min'],
 ['sail','Boats and warships','Board a boat at a harbour, land on another shore, and sink an enemy boat.','3 min'],
 ['monk','Monks and healing','Patch up your wounded with a monk, and train one of your own.','2 min'],
 ['relic','Relics and quests','Race for a quest prize, and have your Hero claim a legendary relic.','3 min']];
let TUT=null,TCAM=null;
const tutDone=()=>LS.get('tutdone',{});
function lessonsHTML(){const D=tutDone();return `<h2>How to play</h2><p class="lead">Nine short lessons. In each one I'll show you how something works, then you try it yourself on a little practice island.</p>
 <div class="lessons">${LESSON_META.map(([id,t,d,m],i)=>`<button class="lesson ${D[id]?'done':''}" onclick="tutStart('${id}')"><span class="ln">${D[id]?'✓':i+1}</span><span><b>${t}</b><small>${d}</small></span><span class="lt">${m}</span></button>`).join('')}</div>
 <details class="rbox"><summary>📖 The rules in brief</summary>${howtoHTML().replace('<h2>How to play</h2>','')}</details>`}
// ---- helpers the lessons use
const TU=n=>S&&S.tutorial&&S.units.find(u=>u.id==S.tutorial.units[n]);
const TC=n=>{const p=S&&S.tutorial&&S.tutorial.cities[n];return p&&S.cities.find(c=>c.x==p[0]&&c.y==p[1])};
const TM=n=>S.tutorial.marks[n];
const sleep=ms=>new Promise(r=>setTimeout(r,ms));
function scr(x,z,h){const VP=window.__VP;if(!VP)return[innerWidth/2,innerHeight/2];const rc=cv.getBoundingClientRect(),p=[x,h==null?tileTop(Math.floor(x),Math.floor(z))+.15:h,z,1],o=[0,0,0,0];
 for(let i=0;i<4;i++)o[i]=VP[i]*p[0]+VP[4+i]*p[1]+VP[8+i]*p[2]+VP[12+i]*p[3];return[rc.left+(o[0]/o[3]+1)/2*rc.width,rc.top+(1-o[1]/o[3])/2*rc.height]}
function hand(){let h=document.getElementById('tuthand');if(!h){h=document.createElement('div');h.id='tuthand';
  h.innerHTML='<svg viewBox="0 0 40 40" width="44" height="44"><path d="M14 3c2 0 3 1.5 3 3.5V17l1-.3c1.8-.5 3.2.4 3.6 1.7l.2.6.8-.2c1.8-.4 3.1.6 3.4 2l.1.4.7-.1c2-.2 3.2 1.2 3.2 3v6.6c0 4.4-3.4 7.3-7.8 7.3h-3.4c-2.7 0-4.7-1.2-6.1-3.3l-5.7-8.6c-.9-1.4-.5-3.1.9-3.8 1.2-.6 2.5-.3 3.4.7L11 25V6.5C11 4.5 12 3 14 3z" fill="#fff6dd" stroke="#2a2214" stroke-width="1.8" stroke-linejoin="round"/></svg>';
  document.body.appendChild(h)}return h}
async function handTo(x,y,fast){const h=hand();if(!h.classList.contains('on')){h.style.transition='none';h.style.left=(innerWidth*.6)+'px';h.style.top=(innerHeight*.75)+'px';h.classList.add('on');void h.offsetWidth;h.style.transition=''}
 h.style.left=x+'px';h.style.top=y+'px';await sleep(fast?500:950)}
async function handTap(){const h=hand(),x=parseFloat(h.style.left),y=parseFloat(h.style.top);h.classList.remove('tap');void h.offsetWidth;h.classList.add('tap');
 const r=document.createElement('div');r.className='tutripple';r.style.left=x+'px';r.style.top=y+'px';document.body.appendChild(r);setTimeout(()=>r.remove(),700);sfx('click');await sleep(380)}
function handOff(){const h=document.getElementById('tuthand');if(h)h.classList.remove('on')}
async function handToTile(x,y){const a=[x+.5,y+.5];await handTo(...scr(a[0],a[1]))}
async function handToUnit(n){const u=TU(n),a=u&&anim[u.id];if(a)await handTo(...scr(a.x,a.z,tileTop(u.x,u.y)+.35))}
function findBtn(re){return[...document.querySelectorAll('#playin button,#research button,#pops button,#dock button,#mapctl button')].find(b=>re.test(b.textContent)&&b.offsetParent)}
async function handToBtn(re){for(let i=0;i<15;i++){const b=findBtn(re);if(b){const r=b.getBoundingClientRect();await handTo(r.left+Math.min(r.width*.5,60),r.top+r.height*.55);return b}await sleep(200)}return null}
function camTo(x,z,dist,pitch){TCAM={tx:x,tz:z,dist:dist||8,pitch:pitch==null?.75:pitch}}
function tcamStep(dt){if(!TCAM)return;const k=1-Math.pow(.02,dt);cam.tx+=(TCAM.tx-cam.tx)*k;cam.tz+=(TCAM.tz-cam.tz)*k;cam.dist+=(TCAM.dist-cam.dist)*k;cam.pitch+=(TCAM.pitch-cam.pitch)*k;
 if(Math.abs(TCAM.tx-cam.tx)+Math.abs(TCAM.tz-cam.tz)+Math.abs(TCAM.dist-cam.dist)<.03)TCAM=null}
const camUnit=(n,d)=>{const u=TU(n);if(u)camTo(u.x+.5,u.y+.5,d)};
const camAt=(x,y,d,p)=>camTo(x+.5,y+.5,d,p);
async function waitFor(f,ms=6000){const t0=Date.now();while(Date.now()-t0<ms){if(S&&f())return true;await sleep(150)}return false}
async function waitTurn(){await waitFor(()=>S.me&&S.me.my_turn,15000)}
function glowOn(sel){glowOff();if(!sel)return;document.querySelectorAll(sel).forEach(e=>e.classList.add('tutglow'))}
function glowOff(){document.querySelectorAll('.tutglow').forEach(e=>e.classList.remove('tutglow'))}
function block(on){const b=document.getElementById('tutblock');if(b)b.classList.toggle('on',on)}
function selUnit(n){const u=TU(n);if(u){sel={kind:'unit',id:u.id};renderPlay(true)}}
function selCity(n){const c=TC(n);if(c){sel={kind:'city',x:c.x,y:c.y};renderPlay(true)}}
// rings and a bouncing arrow on whatever the player should look at
function tutDraw(t){if(!TUT||!TUT.rings||!S||!S.tutorial)return;for(const r of TUT.rings){let x,z;
 if(r.unit){const u=TU(r.unit),a=u&&anim[u.id];if(!a)continue;x=a.x;z=a.z}else if(r.city){const c=TC(r.city);if(!c)continue;x=c.x+.5;z=c.y+.5}else{const p=r.mark?TM(r.mark):r.tile;if(!p)continue;x=p[0]+.5;z=p[1]+.5}
 const h=tileTop(Math.floor(x),Math.floor(z)),pu=.5+.5*Math.sin(t*4),col=hex(r.col||'#f0c96f'),R=.42+pu*.05;
 for(let k=0;k<22;k++){const an=k/22*6.283+t*.6,bs=.055+.02*Math.sin(t*5+k*.9);draw(M.sph,col,TRS(x+Math.cos(an)*R,h+.06,z+Math.sin(an)*R,bs,bs*.7,bs),1.1)}   // a turning ring of light
 if(!r.noArrow){const b=Math.abs(Math.sin(t*3))*.14;draw(M.cone,col,TRS(x,h+(r.unit?1.05:.75)+b,z,.22,.3,.22,t,Math.PI),.9)}}}
// ---- the coach card
function coachEl(){let c=document.getElementById('coach');if(c)return c;c=document.createElement('div');c.id='coach';
 c.innerHTML=`<div class="chd"><div class="cav">🧭</div><div><div class="ctl" id="coachT"></div></div><div class="cdots" id="coachD"></div></div>
 <div class="cbody" id="coachB"></div><div class="chint" id="coachH"></div><div class="cok" id="coachOK"></div>
 <div class="cbtns"><button class="skip" id="coachSkip" onclick="tutQuit()">Leave lesson</button><button class="alt" id="coachAlt" hidden></button><button class="go" id="coachGo" hidden>Continue ▸</button></div>`;
 document.body.appendChild(c);const b=document.createElement('div');b.id='tutblock';document.body.appendChild(b);return c}
async function coachSay(html,{hint,go,alt,altFn}={}){const c=coachEl(),B=document.getElementById('coachB');c.classList.add('on');
 B.classList.add('out');await sleep(220);B.innerHTML=html;B.classList.remove('out');
 const H=document.getElementById('coachH');H.classList.remove('on');H.innerHTML='';document.getElementById('coachOK').classList.remove('on');
 const G=document.getElementById('coachGo'),A=document.getElementById('coachAlt');G.hidden=!go;A.hidden=!alt;if(alt){A.textContent=alt;A.onclick=altFn}
 if(go){G.textContent=go===true?'Continue ▸':go;return new Promise(res=>{G.onclick=()=>{sfx('click');G.hidden=true;res()}})}}
function coachHint(html){const H=document.getElementById('coachH');if(!H||H.innerHTML==html)return;H.innerHTML=html;H.classList.toggle('on',!!html)}
function coachDots(){coachEl();const L=TUT.lesson,D=document.getElementById('coachD');D.innerHTML=L.steps.map((s,i)=>`<i class="${i<TUT.i?'d':i==TUT.i?'c':''}"></i>`).join('');
 const n=LESSON_META.findIndex(m=>m[0]==TUT.id),ch=CH_META.find(m=>m[0]==TUT.id),cp=CP_META.findIndex(m=>m[0]==TUT.id);document.getElementById('coachT').textContent=cp>=0?`${cp>=5?'Book II · ':''}Chapter ${ROMAN[cp%5]} · ${CP_META[cp][1]}`:ch?`Challenge · ${ch[1]}`:`Lesson ${n+1} · ${LESSON_META[n][1]}`}
async function coachOK(txt){const o=document.getElementById('coachOK');o.textContent='✓ '+(txt||'Well done!');o.classList.add('on');sfx('capture');await sleep(1150)}
// wait for the player: check() every moment, a hint that changes with what they've done, a nudge if they stall
async function task(check,hint,ok){const t0=Date.now();let nudged=false;while(TUT&&TUT.alive){if(S&&S.tutorial&&check()){coachHint('');await coachOK(ok);return true}
  const h=hint?hint(Date.now()-t0):'';if(h)coachHint(h);else if(!nudged&&Date.now()-t0>14000){nudged=true}await sleep(200)}return false}
// ---- running a lesson
async function tutStart(id){const P=prof();sfx('page');STATEGEN++;
 const r=await fetch('/tutorial',{method:'POST',body:JSON.stringify({lesson:id,me:{civ:P.civ,name:PROFILE.hero||'',color:PROFILE.color||'',capital:PROFILE.capital||''}})});const d=await r.json();
 if(!d.ok){toast(d.error||'Could not start the lesson');return}
 STATEGEN++;if(TUT)TUT.alive=false;sel=null;mapKey=null;passedFor=null;evSeen=null;evRead=null;popClose();
 TUT={id,lesson:LESSONS_JS[id]||(CP_META.find(m=>m[0]==id)?cpSteps(id):chSteps(id)),i:0,alive:true,parked:d.parked||(TUT&&TUT.parked),rings:[]};menuPaused=false;menuClose();
 await waitFor(()=>S&&S.tutorial&&S.tutorial.lesson==id&&S.me,8000);await waitTurn();
 const c=TC('home');if(c){cam.tx=c.x+.5;cam.tz=c.y+.5;cam.dist=16;cam.pitch=1.05;cam.yaw=.5}
 tutRun()}
async function tutRun(){const T=TUT;try{for(T.i=0;T.i<T.lesson.steps.length;T.i++){if(!T.alive)return;coachDots();T.rings=[];glowOff();
  await T.lesson.steps[T.i](T);handOff();block(false)}if(T.alive)tutComplete()}catch(e){console.error(e);block(false);handOff()}}
function tutComplete(){const D=tutDone();D[TUT.id]=1;LS.set('tutdone',D);TUT.rings=[];glowOff();
 const n=LESSON_META.findIndex(m=>m[0]==TUT.id),next=LESSON_META[n+1];
 document.getElementById('coachD').innerHTML=TUT.lesson.steps.map(()=>'<i class="d"></i>').join('');
 coachSay(`<b style="font-size:16px">Lesson complete!</b><br>${next?`Next up: <b>${next[1]}</b> - ${next[2].toLowerCase()}`:'That was the last lesson. You know everything you need - now go and win an island!'}`,
  {go:next?'Next lesson ▸':'Start a Skirmish ▸',alt:'All lessons',altFn:()=>{tutQuit(true)}}).then(()=>{if(next)tutStart(next[0]);else{tutQuit(true,'skirmish')}});sfx('war')}
async function tutQuit(toMenu,panel){if(!TUT)return;STATEGEN++;const parked=TUT.parked;TUT.alive=false;TUT=null;TCAM=null;glowOff();handOff();block(false);
 document.getElementById('coach').classList.remove('on');
 if(parked){await fetch('/load',{method:'POST',body:JSON.stringify({name:'last game'})});sel=null;mapKey=null;passedFor=null;evSeen=null;evRead=null;await poll()}
 else{await ctl('reset')}
 menuOpenFn();menuShow(panel||'howto')}
function tutWatch(){if(TUT&&S&&S.tutorial&&S.tutorial.lesson===TUT.id)TUT.seen=true;
 if(TUT&&TUT.seen&&S&&!S.demo&&!DEMO&&(!S.tutorial||S.tutorial.lesson!==TUT.id)){TUT.alive=false;TUT=null;glowOff();handOff();block(false);const c=document.getElementById('coach');if(c)c.classList.remove('on')}}
const G='<span class="g">green</span>',RD='<span class="r">red</span>';
const atMark=(n,m)=>{const u=TU(n),p=TM(m);return u&&p&&u.x==p[0]&&u.y==p[1]};
const selIs=n=>{const u=TU(n);return sel&&sel.kind=='unit'&&u&&sel.id==u.id};
const dayNow=()=>S.day;
// ---- the lessons themselves: each step shows, then lets the player do it
const myType=t=>S&&S.me&&S.units.find(u=>u.owner==S.me.idx&&u.type==t);
// ================================================================ playing together: seats, chat, emotes
// ---- the lobby: a friend who hasn't picked a kingdom yet sees only who is in the game
function lobbyShow(s){let el=document.getElementById('lobby');if(!el){el=document.createElement('div');el.id='lobby';document.body.appendChild(el)}
 const cur=(document.getElementById('lbname')||{}).value;if(cur!=null)MP.name=cur;
 const sig=JSON.stringify([s.seats,s.over,s.day]);if(el.dataset.sig===sig)return;el.dataset.sig=sig;
 const seats=s.seats||[];
 el.innerHTML=`<div class="lbx"><div class="lbt">⚔ IRON FEUD</div><p class="lead">You've been invited to a game${s.day?` (day ${s.day})`:''}. Pick the kingdom you'll play - you'll only ever see your own kingdom's view.</p>
  <label class="lbn">Your name <input id="lbname" maxlength="20" value="${esc(MP.name||'')}" placeholder="e.g. Alex" onchange="MP.name=this.value;mpSave()"></label>
  <div class="seats">${seats.map(x=>`<div class="seat"><span class="sw" style="background:${x.color}"></span><b>${esc(x.name)}</b>
   <span class="muted">${x.player?esc(x.player)+(x.online?' <span style="color:#4ade80">● online</span>':' ○ away'):'free'}</span>
   ${x.alive===false?'<span class="muted">fallen</span>':x.player&&x.online?'<span class="muted">taken</span>':`<button class="go" onclick="lobbyClaim(${x.idx})">${x.player?'Take over':'Play'}</button>`}</div>`).join('')
   ||`<div class="muted">The host hasn't made a seat for you yet. They start a new game with your kingdom set to <b>Human</b> - this page updates by itself.</div>`}</div>
  <div class="muted" style="margin-top:12px">${s.over?'This game has ended. Wait for the host to start a new one.':'Waiting here is fine - the list updates by itself.'}</div></div>`}
function lobbyHide(){const el=document.getElementById('lobby');if(el)el.remove()}
async function lobbyClaim(i){const nm=((document.getElementById('lbname')||{}).value||MP.name||'Player').trim().slice(0,20)||'Player';MP.name=nm;mpSave();
 try{const r=await fetch('/claim',{method:'POST',body:JSON.stringify({seat:i,player:nm,token:MP.tok})});const d=await r.json();
  if(!d.ok)return toast(d.error||'Could not take that seat',false);MP.tok=d.token;mpSave();toast('You joined the game. Good luck!',true);await poll()}catch(e){toast('Could not reach the game',false)}}
// ---- online rooms (the host): friends anywhere join through a relay, no router settings
function onlineHTML(){const o=(S&&S.online)||{state:'off'},st=o.state;
 if(GUEST())return olGuide(false)+`<h3 style="margin-top:14px">You're a guest</h3><div class="muted">You joined ${RELAY?'online':'over Wi-Fi'}. The host runs the game: only they can start games, load saves or change settings.</div>`;
 if(window.IF_WEB)return '';
 if(st=='on'||st=='reconnecting')return olGuide(false)+`<h3 style="margin-top:14px">🌍 Online room <b>${esc(o.room||'')}</b></h3>
  <div class="invite"><code>${esc(o.link||'')}</code><button onclick="navigator.clipboard&&navigator.clipboard.writeText(${esc(JSON.stringify(o.link||''))});toast('Online invite copied',true)">Copy</button></div>
  <div class="muted">${st=='reconnecting'?'<span style="color:#fbbf24">⚠ Reconnecting to the relay…</span>':'<span style="color:#4ade80">● Open.</span> Friends anywhere open this link in their browser and pick a kingdom. It includes the access code, so only share it with friends.'}
  Keep this window open and the PC awake while you play.</div>
  <button style="margin-top:8px" onclick="onlineSet(false)">Close the room</button>`;
 return olGuide(false)+`<h3 style="margin-top:14px">🌍 Over the internet</h3><div class="muted">Open an online room and friends anywhere can join with a link - no router settings. It goes through your <b>relay</b>, a tiny free server you set up once (the README shows how, about 10 minutes).</div>
  <div class="setting"><label style="display:block">Relay address <input id="relayurl" style="width:100%" placeholder="https://your-relay.onrender.com" value="${esc(o.relay||'')}"></label></div>
  <button class="go" ${st=='connecting'?'disabled':''} onclick="onlineSet(true)">${st=='connecting'?'Connecting…':'Open an online room'}</button>
  ${st=='connecting'?'<div class="muted" style="margin-top:6px">Waking the relay - a free one can take up to a minute the first time.</div>':''}
  ${st=='error'?`<div class="muted" style="color:#f87171;margin-top:6px">${esc(o.error||'Something went wrong.')}</div>`:''}
  <div class="muted" style="margin-top:8px">Your own kingdom is kept for you. Prefer no relay? A private network like Tailscale works too (see the README).</div>`}
async function onlineSet(on){try{
 const relay=((document.getElementById('relayurl')||{}).value||'').trim();
 if(on&&S&&S.me&&!mySeat()&&S.seats&&S.seats.some(x=>x.idx==S.me.idx&&!x.player))await seatClaim(S.me.idx);   // keep the host's kingdom for the host
 const r=await fetch('/online',{method:'POST',body:JSON.stringify({start:on,relay})}),d=await r.json();if(!d.ok&&d.error)toast(d.error,false)}catch(e){toast('Could not reach the game',false)}
 for(const w of[0,1200,3000,6000]){setTimeout(async()=>{await poll();if(menuOpen&&menuPanel=='friends')menuShow('friends')},w)}}
const EMOTES=['👍','😂','😮','😡','⚔','🏳','🤝','🎉','💀','🙏'];
function mySeat(){return S&&S.seats&&S.seats.find(s=>s.you)}
async function seatClaim(i){const nm=(document.getElementById('mpname')||{}).value||MP.name||(()=>{try{return prof().hero}catch(e){return''}})()||'Player';MP.name=nm.trim().slice(0,20)||'Player';mpSave();
 const r=await fetch('/claim',{method:'POST',body:JSON.stringify({seat:i,player:MP.name,token:MP.tok})});const d=await r.json();
 if(!d.ok)return toast(d.error||'Could not take that seat',true);MP.tok=d.token;mpSave();toast(`You are playing ${S.kingdoms[i].name}`,true);await poll();if(menuOpen)menuShow('friends');chatUpdate(true)}
async function seatLeave(i){await fetch('/claim',{method:'POST',body:JSON.stringify({seat:i,release:true,token:MP.tok})});MP.tok='';mpSave();await poll();if(menuOpen)menuShow('friends');chatUpdate(true)}
function seatsHTML(){const seats=(S&&S.seats)||[];if(!seats.length)return `<div class="muted">This game has no kingdoms played by people. Start a new game and set two or more kingdoms to <b>Human</b> - then each friend takes one here.</div>`;
 return `<div class="seats">${seats.map(s=>`<div class="seat ${s.you?'you':''}"><span class="sw" style="background:${s.color}"></span><b>${esc(s.name)}</b>
  <span class="muted">${s.player?esc(s.player)+(s.online?' <span style="color:#4ade80">● online</span>':' <span class="muted">○ away</span>'):'free seat'}</span>
  ${s.you?`<button onclick="seatLeave(${s.idx})">Leave</button>`:!s.player||!s.online?`<button class="go" onclick="seatClaim(${s.idx})">${s.player?'Take over':'Play this kingdom'}</button>`:''}</div>`).join('')}</div>`}
// ---- how online play works, step by step (open the first time, folded after)
function olGuide(open){const step=(n,t,d)=>`<li><b>${t}</b><span>${d}</span></li>`;
 const host=[step(1,'Start a game with a seat for each friend','In <b>New game → Skirmish</b>, set your friends\' kingdoms to <b>Human</b>.'),
  step(2,'Open an online room','Come back to <b>Play with friends</b> and press <b>Open an online room</b>. Your own kingdom is kept for you.'),
  step(3,'Send the invite','Press <b>Copy</b> and send the link by WhatsApp, text or email. It holds the access code, so only send it to friends.'),
  step(4,'Play','Friends show <span style="color:#4ade80">● online</span> when they\'re in. Keep the game open and your computer awake until you finish.')];
 const join=[step(1,'Open the link','On any phone, tablet or computer. Nothing to install.'),
  step(2,'Pick your kingdom','Type your name and tap <b>Play</b> next to a free kingdom.'),
  step(3,'Take your turns','A bell rings when it\'s your go. Chat and emotes are in 💬. You only ever see your own kingdom.')];
 const seen=LS.get('olguide',{s:0}).s;if(!seen)LS.set('olguide',{s:1});
 return `<details class="olg" ${open||!seen?'open':''}><summary>📖 How online play works</summary>
  <div class="olc"><div><h4>🏠 Hosting${window.IF_WEB?' <small>(needs the Windows or Mac version)</small>':''}</h4><ol>${host.join('')}</ol></div>
  <div><h4>🎟 Joining</h4><ol>${join.join('')}</ol></div></div>
  <div class="muted">Link says the game "isn't open any more"? Ask your host for a new one. If nobody has played for a while, the first join can take up to a minute.</div></details>`}
function friendsHTML(){const inv=S&&S.invite;
 if(window.IF_WEB)return `<h2>Play with friends</h2><p class="lead">You're playing the <b>web version</b>, which runs entirely inside this page, so friends on other devices can't join it.</p>
  <div class="muted">You can still play together on <b>this</b> device: start a new game with two or more kingdoms set to <b>Human</b> and pass the device between turns.<br><br>
  To play on separate phones and PCs, use the desktop version (<b>IronFeud.exe</b> on Windows, <b>Iron Feud.app</b> on a Mac): one person runs it, and everyone else just opens the invite link in their browser.</div>${olGuide(true)}`;
 return `<h2>Play with friends</h2><p class="lead">Everyone plays in their own browser, on their own phone, tablet or PC. Each person takes one kingdom; you only ever see your own kingdom's view.</p>
 <div class="setting"><label>Your name <input id="mpname" maxlength="20" value="${esc(MP.name||'')}" placeholder="e.g. Sam" onchange="MP.name=this.value;mpSave()"></label></div>
 <h3>Kingdoms played by people</h3>${seatsHTML()}
 <h3 style="margin-top:14px">${RELAY||GUEST()?'Invite link':'📶 On the same Wi-Fi'}</h3>${inv?`<div class="invite"><code id="invl">${esc(inv)}</code><button onclick="navigator.clipboard&&navigator.clipboard.writeText('${esc(inv)}');toast('Invite link copied',true)">Copy</button></div>
  <div class="muted">${RELAY?'Your host shared this link. Anyone with it can join, so keep it to your friends.':'Friends on the same Wi-Fi open this link. It includes the access code, so keep it to your friends.'}</div>`:
  `<div class="muted">For phones and tablets in the same house: tick <b>Let phones and tablets join</b> in Settings (or start with <code>--lan</code>) and a Wi-Fi link appears here.</div>`}
 ${onlineHTML()}
 ${GUEST()?'':`<h3 style="margin-top:14px">Turn timer</h3>`}${GUEST()?'':`<div class="muted">${S&&S.rules&&S.rules.turn_timer?`Each person has <b>${S.rules.turn_timer} seconds</b> a turn.`:'No time limit.'} Change it in <b>Settings → Turn timer</b> before starting a game.</div>`}`}
let chatSig='';
function chatUpdate(force){if(!S)return;const C=S.chat||[],box=document.getElementById('chatlog');if(!box)return;
 const last=C.length?C[C.length-1].id:0;
 for(const m of C)if(m.id>MP.chatSeen&&m.emote&&!force){emoteFloat(m)}
 if(POP=='chat'&&last>MP.chatSeen){MP.chatSeen=last;mpSave()}
 if(last<MP.chatSeen){MP.chatSeen=last;mpSave()}   // a new game
 const unread=C.filter(m=>m.id>MP.chatSeen).length,b=document.getElementById('bdg_chat');if(b){b.textContent=unread;b.classList.toggle('on',unread>0)}
 for(const m of C)if(m.id>(chatUpdate.toasted||0)){if(chatUpdate.toasted&&!m.emote&&m.text&&POP!='chat'&&m.kingdom!=(S.me&&S.me.idx))toast(`💬 ${m.player||m.who?(m.player||m.who)+': ':''}${m.text}`,false)}
 chatUpdate.toasted=last;
 const sig=last+'|'+JSON.stringify(S.seats||[]);if(sig===chatSig&&!force)return;chatSig=sig;
 document.getElementById('mpbox').innerHTML=seatsHTML();
 box.innerHTML=C.map(m=>m.who==null&&!m.kingdom?`<div class="cm sys">${esc(m.text)}</div>`:`<div class="cm"><b style="color:${m.color}">${esc(m.player||m.who)}</b>${m.player&&m.who?` <span class="muted">(${esc(m.who)})</span>`:''}: ${m.emote?`<span class="em">${esc(m.emote)}</span> `:''}${esc(m.text||'')}</div>`).join('')||'<div class="muted">No messages yet. Say hello!</div>';
 box.scrollTop=box.scrollHeight;
 const em=document.querySelector('#pop_chat .emotes');if(em&&!em.dataset.on){em.dataset.on=1;em.innerHTML=EMOTES.map(e=>`<button onclick="chatSend('${e}')">${e}</button>`).join('')}}
async function chatSend(emote){const inp=document.getElementById('chattxt'),text=emote?'':(inp.value||'').trim();if(!text&&!emote)return;inp.value='';
 await fetch('/chat',{method:'POST',body:JSON.stringify({text,emote:emote||'',token:MP.tok,kingdom:S.me?S.me.idx:-1})});await poll()}
const EMF=new Set();
function emoteFloat(m){if(EMF.has(m.id))return;EMF.add(m.id);const cap=S.cities.find(c=>c.capital&&c.owner===m.kingdom);
 const d=document.createElement('div');d.className='emfloat';d.innerHTML=`<span>${esc(m.emote)}</span><small style="color:${m.color}">${esc(m.player||m.who||'')}</small>`;document.body.appendChild(d);
 const place=()=>{let x=innerWidth/2,y=innerHeight*.3;if(cap){const p=scr(cap.x+.5,cap.y+.5,HL+1.2);x=p[0];y=p[1]}d.style.left=x+'px';d.style.top=y+'px'};place();
 const t0=performance.now();const tick=()=>{const k=(performance.now()-t0)/2600;if(k>=1){d.remove();return}place();d.style.transform=`translate(-50%,${-60*k-100}%) scale(${1+.3*Math.sin(Math.min(1,k*4)*Math.PI)})`;d.style.opacity=k<.8?1:(1-k)*5;requestAnimationFrame(tick)};tick();try{sfx('click')}catch(e){}}
// ================================================================ Challenges: short battles with a goal, on the practice islands
const CH_META=[
 ['ch_bandit','The Bandit King','Five Ironlings, one walled fortress. Take the Bandit King\'s capital within 25 days.','⚔',25,'conquer'],
 ['ch_sea','Across the Water','The Sea Wolves hide across a channel. Build a fleet, land an army and take their capital within 40 days.','⚓',40,'conquer'],
 ['ch_hold','Hold the Line','The Iron Horde is coming. Keep your capital standing for 20 days.','🛡',20,'survive']];
const chDone=()=>LS.get('chdone',{});
// ================================================================ the story campaign: The Iron Crown
const ROMAN=['I','II','III','IV','V'];
const CP_META=[
 ['cp1','Landfall','capture',20,'Capture Ashford within 20 days',
  ['Long ago, the Iron Crown bound every kingdom of the islands in peace.','Then the Crown was stolen - and the islands fell into feud.','Now {K} lands on a wild shore, with a handful of brave Ironlings and an old map.','Ashford lies ahead. Take it, and we have a foothold.'],
  ['Ashford is ours.','The townsfolk whisper of a warlord in the eastern hills who knows where the Crown was taken.']],
 ['cp2',"The Warlord's Hold",'conquer',30,'Take Warlord Hrok\'s walled capital within 30 days',
  ['Warlord Hrok rules the eastern hills from behind stout walls.','He boasts that he once held the Iron Crown - and sold it to the Sea Kings for a ship full of gold.','Break his hold, and the road to the sea lies open.'],
  ["Hrok's hold has fallen.",'In his vaults: a chart of the strait, and the seal of the Sea Kings.']],
 ['cp3','Across the Strait','conquer',40,'Take the Sea Kings\' capital across the water within 40 days',
  ['The Sea Kings guard the strait with warships and fire.','Our warship can carry three Ironlings at a time.','Ferry the army over, land beside their capital, and take it.'],
  ['The Sea Kings are broken.','Their last captain names the true thief: the Iron King - and his endless Horde.']],
 ['cp4','The Iron Horde','survive',20,'Hold your capital for 20 days',
  ['The Iron King has heard of {K}. His Horde is marching.','We cannot beat them in the open field.','Hold the capital for twenty days, and the Horde will break against our walls.'],
  ['The Horde is spent. Their banners lie in the mud.','Now we march on the Iron King himself.']],
 ['cp5','The Iron Crown','conquer',40,'Take the Iron King\'s capital within 40 days',
  ['Beyond the fortress of Ashford Gate sits the Iron King, the stolen Crown upon his brow.','Every kingdom of the islands is watching.','Take his capital - and bring the Iron Crown home.'],
  ['The Iron King has fallen.','{H} lifts the Iron Crown, and the islands kneel - not in fear, but in peace.','The feud is over. For now...']],
 // Book II: The Broken Oath
 ['cp6','The Envoy','treaty',16,"Win Queen Aelith's trust and sign a treaty with her within 16 days - and keep her alive",
  ['Years have passed since the Iron Crown came home.','But in the north, Warlord Grask has gathered what is left of the Horde.','Queen Aelith of the southern shore stands in his way - alone, and wary of {K}.','Win her trust. Talk to her: a gift opens doors that swords cannot.'],
  ['Aelith takes your hand.','"Grask will come for us both," she says. "Then let him find us together."']],
 ['cp7','Winter March','capture',48,'Take Frostholm from Grask by day 48',
  ['Autumn is ending. Grask has pulled back to Frostholm for the winter.','He thinks nobody marches in the snow.','Food will run short and the days will be cold. Strike before the thaw.'],
  ['Frostholm falls in a storm of snow.',"Among Grask's letters: a pact with the Sea Raiders of the eastern isle."]],
 ['cp8','Fire on the Water','capture',45,"Take the Sea Raiders' capital across the strait within 45 days",
  ['The Sea Raiders burn every ship that sails the strait.','Our warships carry three Ironlings each - and they can set an enemy ship ablaze.','Ferry the army across, and take their capital.'],
  ["The Raiders' fleet lies at the bottom of the strait.",'But a rider brings dark news: Grask the Younger has risen - and he is whispering to Aelith.']],
 ['cp9','The Broken Oath','survive',34,'Hold your capital until day 34',
  ["Grask the Younger marches south with his father's Horde.",'Queen Aelith has sworn to stand with us.','Hold the capital. Whatever happens - hold it.'],
  ["The walls held. Aelith's banners withdraw in shame.",'Behind it all, a single name: the Usurper, who sits on a stolen throne at the heart of the island.']],
 ['cp10','The Last Feud','conquer',95,'Defeat the Usurper by day 95',
  ['The Usurper rules from the heart of the island, behind double walls.','Harald the Wanderer has sworn to stand with {K}. Aelith still hates us.','Make friends where you can. Then end this feud - for good.'],
  ['The Usurper is gone.','{H} stands where every feud began - and, for the first time, nobody draws a sword.','The End of Book II.']]];
const cpDone=()=>LS.get('cpdone',{});
function cpFill(s){const k=S&&S.me?S.kingdoms[S.me.idx]:{},h=(typeof PROFILE!='undefined'&&PROFILE.hero)||k.name||'Our leader';return s.replace(/\{K\}/g,k.name||'Our kingdom').replace(/\{H\}/g,h)}
let CUT=null;
async function cutscene(o){   // o: {kicker, title, lines, cams:[from,to], end}
 let el=document.getElementById('cut');if(!el){el=document.createElement('div');el.id='cut';el.innerHTML='<div class="bar t"></div><div class="bar b"></div><div class="ttl"><small></small><b></b></div><div class="line"></div><button class="skip" onclick="CUT&&CUT.skip()">Skip ▸</button>';document.body.appendChild(el)}
 const C={done:false};CUT=C;let wake=null;C.skip=()=>{C.done=true;if(wake)wake()};const nap=ms=>new Promise(r=>{wake=r;setTimeout(r,ms)});
 document.body.classList.add('cut');el.classList.add('on');const T=el.querySelector('.ttl'),L=el.querySelector('.line');T.classList.remove('on');L.textContent='';
 T.querySelector('small').textContent=o.kicker||'';T.querySelector('b').textContent=o.title||'';
 const lines=o.lines.map(cpFill),total=2.6+lines.reduce((a,l)=>a+1.9+l.length*.045,0),t0=performance.now(),[A,B]=o.cams;
 const camTick=()=>{if(C.done||CUT!==C)return;const k=Math.min(1,(performance.now()-t0)/1000/total),e=k*k*(3-2*k);for(const q of['tx','tz','dist','pitch','yaw'])cam[q]=A[q]+(B[q]-A[q])*e;requestAnimationFrame(camTick)};camTick();
 try{sfx('page')}catch(e){}
 if(o.title){await nap(600);T.classList.add('on');await nap(2200);T.classList.remove('on');await nap(500)}
 for(const l of lines){if(C.done)break;L.textContent='';for(let i=1;i<=l.length&&!C.done;i++){L.textContent=l.slice(0,i);await nap(28)}L.textContent=l;await nap(1500+l.length*12)}
 el.classList.remove('on');document.body.classList.remove('cut');await new Promise(r=>setTimeout(r,500));el.style.display='';CUT=null}
function cpSteps(id){const n=CP_META.findIndex(m=>m[0]==id),M=CP_META[n];return{steps:[
  async T=>{const N=S.N||12,h=TC('home'),f=TC('far')||{x:N-2,y:N/2};
   await cutscene({kicker:`${n>=5?'Book II · ':''}Chapter ${ROMAN[n%5]}`,title:M[1],lines:M[5],cams:[{tx:N/2,tz:N/2,dist:22,pitch:.95,yaw:.2},{tx:(h.x+f.x)/2+.5,tz:(h.y+f.y)/2+.5,dist:11,pitch:.5,yaw:.75}]});
   camAt(h.x+.5,h.y+.5,10,.9);await coachSay(`<b style="font-size:16px">👑 ${M[1]}</b><br><b>Goal:</b> ${M[4]}.${M[2]=='survive'?'':' <span class="muted">Lose your capital and the chapter is lost.</span>'}${M[2]=='treaty'?'<br><span class="muted">Open <b>🕊 Treaties</b> and press <b>💬</b> next to Queen Aelith to talk to her. She doesn\'t trust you yet - a gift helps.</span>':''}`,{go:'To battle ▸'})},
  async T=>{const left=()=>Math.max(0,M[3]-S.day);coachSay(`<b>Goal:</b> ${M[4]}.`);
   await task(()=>S.over,()=>S.over?'':`📅 Day ${S.day} of ${M[3]} - <b>${left()}</b> day${left()==1?'':'s'} left.`,'')},
  async T=>{const won=S.winner===S.me.idx;T.alive=false;TUT.rings=[];document.getElementById('coachD').innerHTML='';
   if(won){const D=cpDone();D[id]=1;LS.set('cpdone',D);sfx('victory');const N=S.N||12,h=TC('home')||{x:N/2,y:N/2};
    const fin=n==4||n==9;
    await cutscene({kicker:fin?'Epilogue':'Victory',title:n==4?'The Iron Crown':n==9?'The Broken Oath':'',lines:M[6],cams:[{tx:h.x+.5,tz:h.y+.5,dist:8,pitch:.4,yaw:cam.yaw},{tx:N/2,tz:N/2,dist:20,pitch:1.0,yaw:cam.yaw+.6}]});
    if(n==4)achGive('crown');if(n==9)achGive('oath');const nx=CP_META[n+1];
    coachSay(n==4?'<b style="font-size:17px">👑 THE END of Book I</b><br>You have won The Iron Crown. Book II, <b>The Broken Oath</b>, is waiting in the Story menu.':n==9?'<b style="font-size:17px">👑 THE END</b><br>You have finished The Broken Oath. Thank you for playing!':`<b style="font-size:17px">🏆 Chapter ${ROMAN[n%5]} won!</b><br>Next: <b>${nx[1]}</b>.`,{go:fin?'Back to the menu':'Next chapter ▸',alt:'Story',altFn:()=>tutQuit(true,'story')}).then(()=>{if(!fin)tutStart(nx[0]);else tutQuit(true,'story')})}
   else{sfx('defeat');coachSay(`<b style="font-size:17px">Defeat</b><br>${S.win_reason=='time'?'We ran out of days.':S.win_reason=='ally lost'?'Queen Aelith has fallen - there is nobody left to make peace with.':S.win_reason=='fallen'?'Our kingdom has fallen.':'Our capital has fallen.'} The story isn't over - try again.`,{go:'Try again ↻',alt:'Story',altFn:()=>tutQuit(true,'story')}).then(()=>tutStart(id))}}]}}
function storyHTML(){const D=cpDone();let open=true;
 return `<h2>The Iron Crown</h2><p class="lead">A story told in two books of five chapters. Each battle is on its own island with one goal and a day limit, and the story is told in cutscenes between them. Your own civilization, hero and colours carry through the whole tale.</p>
 ${CP_META.map((m,i)=>{if(i==0||i==5)open=true;const can=open;open=open&&!!D[m[0]];const hd=i==0?'<h4 style="margin-top:4px">Book I · The Iron Crown</h4>':i==5?'<h4 style="margin-top:14px">Book II · The Broken Oath <span class="muted" style="text-transform:none;letter-spacing:0">- bigger islands, allies, winter and betrayal</span></h4>':'';return hd+(()=>{return `<button class="chcard ${D[m[0]]?'done':''}" ${can?`onclick="tutStart('${m[0]}')"`:'disabled style="opacity:.45"'}><span class="ci">${D[m[0]]?'✓':can?ROMAN[i%5]:'🔒'}</span><span><b>Chapter ${ROMAN[i%5]} · ${esc(m[1])}</b><small>${esc(m[4])}</small></span><span class="lt">${m[2]=='survive'?'Hold '+cpLen(m)+' days':cpLen(m)+' days'}</span></button>`})()}).join('')}`}
const CP_START={cp7:24,cp9:10,cp10:50};const cpLen=m=>m[3]-(CP_START[m[0]]||0);   // Book II chapters can start part-way through a year
function chSteps(id){const M=CH_META.find(m=>m[0]==id);return{steps:[
  async T=>{const c=TC('home');camTo(6,6,15,1.0);
   await coachSay(`<b style="font-size:16px">${M[3]} ${M[1]}</b><br>${M[2]}<br><span class="muted">${M[5]=='survive'?'If your capital still flies your banner at the end of day '+M[4]+', you win.':'Lose your capital, or run out of days, and the challenge is lost.'}</span>`,{go:'To battle ▸'})},
  async T=>{camAt(TC('home').x,TC('home').y,10,.9);
   coachSay(`<b>Goal:</b> ${M[5]=='survive'?'hold your capital for '+M[4]+' days':'take the enemy capital within '+M[4]+' days'}. Good luck!`);
   const left=()=>Math.max(0,M[4]-S.day);
   await task(()=>S.over,()=>S.over?'':`📅 Day ${S.day} of ${M[4]} - <b>${left()}</b> day${left()==1?'':'s'} left.`,'')},
  async T=>{const won=S.winner===S.me.idx;T.alive=false;TUT.rings=[];
   if(won){const D=chDone();D[id]=Math.max(D[id]||0,1);LS.set('chdone',D);achGive('ch_'+id.slice(3));if(CH_META.every(m=>chDone()[m[0]]))achGive('challenger');sfx('victory')}
   else sfx('defeat');
   const i=CH_META.findIndex(m=>m[0]==id),nx=CH_META[i+1];document.getElementById('coachD').innerHTML='';
   coachSay(won?`<b style="font-size:17px">🏆 Victory!</b><br>${M[5]=='survive'?'The line held. Your capital still stands.':'The enemy capital is yours, with '+Math.max(0,M[4]-S.day)+' days to spare.'}`:
    `<b style="font-size:17px">Defeat</b><br>${S.win_reason=='time'?'You ran out of days.':'Your capital has fallen.'} Every great general loses a battle or two - try a different plan.`,
    {go:won?(nx?'Next challenge ▸':'Back to the menu'):'Try again ↻',alt:'Challenges',altFn:()=>{tutQuit(true,'challenges')}}).then(()=>{if(won&&nx)tutStart(nx[0]);else if(won)tutQuit(true,'challenges');else tutStart(id)})}]}}
function challengesHTML(){const D=chDone(),A=achGot();
 return `<h2>Challenges</h2><p class="lead">Short battles on the practice islands, each with one goal and a day limit, against a real computer opponent.</p>
 ${CH_META.map(([id,t,d,ic,days,g])=>`<button class="chcard ${D[id]?'done':''}" onclick="tutStart('${id}')"><span class="ci">${D[id]?'✓':ic}</span><span><b>${t}</b><small>${d}</small></span><span class="lt">${g=='survive'?'Hold '+days+' days':days+' days'}</span></button>`).join('')}
 <h2 style="margin-top:18px">Achievements <span class="muted" style="font-size:14px">${ACH.filter(a=>A[a[0]]).length} / ${ACH.length}</span></h2>
 <div class="achgrid">${ACH.map(([id,ic,t,d])=>`<div class="ach ${A[id]?'got':''}" title="${A[id]?'Unlocked '+new Date(A[id]).toLocaleDateString():'Locked'}"><span class="ai">${ic}</span><span><b>${t}</b><small>${d}</small></span></div>`).join('')}</div>`}
// ================================================================ Achievements (kept in this browser)
const ACH=[
 ['scholar','🎓','Scholar','Finish every How to play lesson.'],
 ['first_blood','🩸','First blood','Destroy an enemy Ironling.'],
 ['landlord','🏘','Landlord','Hold 5 cities at once.'],
 ['empire','🏯','Empire','Hold 12 cities at once.'],
 ['regicide','🗡','Regicide','Capture an enemy capital.'],
 ['victor','🏆','Victor','Win a game.'],
 ['wonder','🗿','Wonder of the World','Win a game with a wonder.'],
 ['dominator','👑','Overlord','Win a game by domination.'],
 ['survivor','🧟','Last of the living','Survive a Zombie Siege to the end.'],
 ['admiral','⚓','Admiral','Command 3 warships at once.'],
 ['legend','✨','Legend','Claim a relic.'],
 ['kraken','🐙','Kraken slayer','Slay a kraken.'],
 ['treasure','💰','Treasure hunter','Win a quest.'],
 ['medic','✚','Field medic','Heal an Ironling with a monk.'],
 ['lord','🎖','Lord of war','Raise an Ironling to the rank of Lord.'],
 ['explorer','🧭','Explorer','Explore 60% of a map.'],
 ['ch_bandit','⚔','Bandit hunter','Win the Bandit King challenge.'],
 ['ch_sea','🌊','Sea wolf','Win the Across the Water challenge.'],
 ['ch_hold','🛡','Unbreakable','Win the Hold the Line challenge.'],
 ['challenger','🏅','Champion','Win every challenge.'],
 ['crown','👑','The Iron Crown','Finish Book I of the story.'],
 ['oath','📜','The Broken Oath','Finish Book II of the story.'],
 ['cartographer','✏','Cartographer','Save a map you drew in the map editor.'],
 ['own_terms','🗺','On my own terms','Win a game on a map you made.'],
 ['historian','🎬','Historian','Watch a replay all the way to the end.'],
 ['winter_wolf','❄','Winter wolf','Capture a city in the depths of winter.'],
 ['peacemaker','🕊','Peacemaker','Sign a peace treaty with a rival kingdom.'],
 ['defiant','✊','Defiant','Refuse a rival\'s demand for tribute.']];
const achGot=()=>LS.get('ach',{});let achQ=[],achBusy=false;
function achGive(id){const A=achGot();if(A[id])return;const a=ACH.find(x=>x[0]==id);if(!a)return;A[id]=Date.now();LS.set('ach',A);achQ.push(a);achShow()}
async function achShow(){if(achBusy||!achQ.length)return;achBusy=true;const a=achQ.shift();let el=document.getElementById('achpop');
 if(!el){el=document.createElement('div');el.id='achpop';document.body.appendChild(el)}
 el.innerHTML=`<span class="ai">${a[1]}</span><span><small>Achievement unlocked</small><b>${esc(a[2])}</b><div class="muted" style="font-size:12px">${esc(a[3])}</div></span>`;
 try{sfx('capture')}catch(e){}el.classList.add('on');await sleep(3600);el.classList.remove('on');await sleep(500);achBusy=false;achShow()}
function achScan(s){if(!s||!s.me||DEMO)return;const D=tutDone();if(LESSON_META.every(m=>D[m[0]]))achGive('scholar');
 if(s.tutorial&&!s.tutorial.scenario)return;   // lessons don't count, challenges do
 const me=s.me.idx,K=s.kingdoms[me].name,mine=s.units.filter(u=>u.owner==me);
 for(const e of s.events||[]){const t=e.text||'';if(!t.includes(K))continue;
  if(t.startsWith(K+' ')&&/destroyed it/.test(t))achGive('first_blood');
  if(t.startsWith(K+' captured the capital'))achGive('regicide');
  if(new RegExp('of '+K.replace(/[.*+?^${}()|[\]\\]/g,'\\$&')+' claimed').test(t))achGive('legend');
  if(/SLEW THE KRAKEN/.test(t)&&t.includes(K+' SLEW'))achGive('kraken');
  if(/^📜/.test(t)&&new RegExp(K.replace(/[.*+?^${}()|[\]\\]/g,'\\$&')+' (found|wins|won|claims|holds)').test(t))achGive('treasure');
  if(t.startsWith('✚ '+K+' '))achGive('medic');
  if(/PEACE:/.test(t))achGive('peacemaker');
  if(t.startsWith('⚔ '+K+' refused to pay'))achGive('defiant');
  if(s.season=='winter'&&e.day==s.day&&t.startsWith(K+' ')&&/ captured /.test(t))achGive('winter_wolf')}
 const nc=(s.me.cities||[]).length;if(nc>=5)achGive('landlord');if(nc>=12)achGive('empire');
 if(mine.filter(u=>u.type=='warship').length>=3)achGive('admiral');if(mine.some(u=>u.rank>=3))achGive('lord');
 if(s.explored){let a=0,n=0;for(const r of s.explored){n+=r.length;for(const ch of r)if(ch=='1')a++}if(n&&a/n>=.6)achGive('explorer')}
 if(s.over&&!s.tutorial){const won=s.winner===me||(s.win_team&&s.teams&&s.teams[me]==s.win_team);
  if(s.zombie&&s.win_reason=='survived'&&s.kingdoms[me].alive)achGive('survivor');
  if(won&&!s.zombie){achGive('victor');if(s.map_type=='custom')achGive('own_terms');if(s.win_reason=='wonder')achGive('wonder');if(s.win_reason=='domination')achGive('dominator')}}}
const LESSONS_JS={
 sail:{steps:[
  async T=>{const c=TC('home'),f=TC('far');camAt(7,6,11,.9);T.rings=[{city:'home',noArrow:true},{city:'far',col:'#f87171'}];
   await coachSay(`A channel of sea cuts the island in two. The enemy capital${f?`, <b>${esc(f.name)}</b>,`:''} is on the far side - and there's no way across on foot.<br>To cross water you need <b>Sailing</b> (research) and a <b>⚓ harbour</b>.`,{go:true})},
  async T=>{camAt(6.5,5.5,7.5,.8);T.rings=[{unit:'war'},{mark:'a',col:'#4ade80',noArrow:true}];
   coachSay(`Your warrior is standing on <b>${esc(TC('home').name)}'s harbour</b>. Troops at a harbour can <b>board a boat</b> and sail up to 3 tiles.<br>Click him, then click the glowing <b>water</b> tile.`);
   await task(()=>atMark('war','a'),()=>selIs('war')?`Click the ${G} water tile with the ring on it.`:'','All aboard!')},
  async T=>{T.rings=[];glowOn('#ntbtn');const d0=dayNow();coachSay(`He's afloat now. <b>Careful:</b> troops in boats fight badly - keep them away from warships. <b>End your turn</b>.`);
   await task(()=>dayNow()>d0,()=>'','A new day!');glowOff()},
  async T=>{camAt(7.5,3.5,7,.8);T.rings=[{unit:'war'},{mark:'b',col:'#4ade80',noArrow:true}];
   coachSay(`Boats sail 3 tiles a day and can <b>step ashore</b> on any beach. Land him on the far side - click the glowing tile.`);
   await task(()=>atMark('war','b'),()=>selIs('war')?`Click the ${G} beach tile.`:'','Landed! A beachhead on enemy soil.')},
  async T=>{const c=TC('home');camAt(c.x+.5,c.y+.5,8,.8);T.rings=[{city:'home'}];await coachSay(`Now the navy. A city with a harbour can train <b>warships</b>: they sail 3, shoot 2 tiles and never leave the water. Watch.`);await sleep(900);block(true);
   await handToTile(c.x,c.y);await handTap();selCity('home');await sleep(900);const b=await handToBtn(/Warship/);await handTap();if(b)b.click();await sleep(1300);sel=null;renderPlay(true);handOff();block(false);
   const bt=TU('boat');if(bt)camAt(7,7.5,9,.85);T.rings=[{unit:'boat',col:'#f87171'}];
   await coachSay(`Your warship is ready. And look - a <b>bandit boat</b> is creeping down the channel! New Ironlings can act from tomorrow.`);await sleep(1800)},
  async T=>{T.rings=[];glowOn('#ntbtn');const d0=dayNow();coachSay(`<b>End your turn</b>, then we'll sink it.`);await task(()=>dayNow()>d0,()=>'','');glowOff()},
  async T=>{const hp0=(TU('boat')||{}).hp;T.rings=[{unit:'boat',col:'#f87171'}];
   coachSay(`Select your <b>warship</b>, sail within 2 tiles of the boat, then click its ${RD} tile. Warships can sail and shoot on the same day.`);
   await task(()=>!TU('boat')||TU('boat').hp<hp0,()=>{const w=myType('warship');return w&&sel&&sel.id==w.id?`Get within 2 tiles, then click the bandit boat's ${RD} tile.`:'Click your warship - it is on the water by your harbour.'},'Direct hit!')},
  async T=>{await coachSay(`That's the sea! <b>Scout ships</b> sail 5 and see far but can't fight. On <b>The Isles</b> every kingdom starts with a harbour - and every war is a sea invasion.`,{go:'Finish ▸'})}]},
 monk:{steps:[
  async T=>{camAt(5.5,6.5,7.5,.8);T.rings=[{unit:'war',col:'#f87171'},{unit:'arch',col:'#f87171'}];
   await coachSay(`A hard battle has left your warrior and archer <b>badly hurt</b> - look at their health bars. Ironlings heal a little each day on their own, but a <b>monk</b> is much faster.`,{go:true})},
  async T=>{T.rings=[{unit:'monk'}];await coachSay(`Watch: I select the monk, and every hurt friend <b>next to</b> him gets a <span style="color:#facc15">gold</span> tile.`);await sleep(1000);block(true);
   await handToUnit('monk');await handTap();selUnit('monk');await sleep(900);T.rings=[{unit:'war',col:'#facc15'}];await handToUnit('war');await handTap();
   await act({unit:TU('monk').id,heal:[TU('war').x,TU('war').y]});await sleep(1300);sel=null;renderPlay(true);handOff();block(false);
   await coachSay(`Healed! A monk restores a random <b>25% to 90%</b> of an Ironling's health. Each monk heals <b>once a day</b>.`);await sleep(1800)},
  async T=>{T.rings=[];glowOn('#ntbtn');const d0=dayNow();coachSay(`<b>End your turn</b> so the monk can heal again.`);await task(()=>dayNow()>d0,()=>'','');glowOff()},
  async T=>{const hp0=(TU('arch')||{}).hp;T.rings=[{unit:'monk'},{unit:'arch',col:'#facc15',noArrow:true}];
   coachSay(`Your turn: select the <b>monk</b>, then click the <span style="color:#facc15">gold</span> tile under the archer.`);
   await task(()=>TU('arch')&&TU('arch').hp>hp0,()=>selIs('monk')?'Click the archer\'s gold tile.':'','Patched up!')},
  async T=>{const c=TC('home');camAt(c.x+.5,c.y+.5,7.5,.8);T.rings=[{city:'home'}];const n0=S.units.filter(u=>S.me&&u.owner==S.me.idx&&u.type=='monk').length;
   coachSay(`Monks need the <b>Faith</b> research - you have it. Train a second monk: click <b>${esc(c.name)}</b>, then press <b>✚ Monk</b>.`);
   await task(()=>S.units.filter(u=>S.me&&u.owner==S.me.idx&&u.type=='monk').length>n0,()=>sel&&sel.kind=='city'?'Press the <b>✚ Monk</b> button.':'Click your capital.','A new monk!')},
  async T=>{await coachSay(`Monks are fragile and <b>can't capture cities</b>, so keep them one step behind the front line, next to the fighters who need them.`,{go:'Finish ▸'})}]},
 relic:{steps:[
  async T=>{const q=S.quest;camAt(q.at[0]-.5,q.at[1]-.5,8,.8);T.rings=[{tile:q.at,col:'#facc15'}];
   await coachSay(`📜 <b>Quests</b> pop up for every kingdom every so often: a <b>lost treasure</b> to grab, a <b>hill</b> to hold for 3 days, or a <b>bounty</b> on enemy Ironlings. The winner takes a pile of stars.<br>A treasure chest has washed up here!`,{go:true})},
  async T=>{T.rings=[{unit:'hor'},{mark:'t',col:'#facc15',noArrow:true}];const s0=S.me.stars;
   coachSay(`Be first! Ride your <b>horseman</b> onto the chest.`);
   await task(()=>!S.quest||S.me.stars>s0,()=>selIs('hor')?'Click the tile with the gold ring.':'','Treasure! +15 ⭐')},
  async T=>{camAt(5.5,4.5,7,.8);T.rings=[{mark:'r',col:'#c084fc'}];
   await coachSay(`✨ <b>Relics</b> are legendary items. They sleep until mid-game, then wake - here, <b>Excalibur</b> (+2 attack) is already awake.<br>Only your <b>named Hero</b>, a <b>Hero</b> (5 victories) or a <b>Lord</b> can claim one.`,{go:true})},
  async T=>{const h=TU('hero');T.rings=[{unit:'hero'},{mark:'r',col:'#c084fc',noArrow:true}];
   coachSay(`<b>${esc(h.name||'Your Hero')}</b> is your named Hero. Walk him onto the sword in the stone.`);
   await task(()=>atMark('hero','r'),()=>selIs('hero')?'Click the glowing tile.':'','He stands before the stone.')},
  async T=>{T.rings=[];glowOn('#ntbtn');const d0=dayNow();coachSay(`Claiming takes a <b>whole turn</b>: he must <b>start the day</b> on the relic and not move. <b>End your turn</b>.`);
   await task(()=>dayNow()>d0,()=>'','');glowOff()},
  async T=>{T.rings=[{unit:'hero'}];coachSay(`Now select him and press <b>✨ Claim the relic</b>.`);
   await task(()=>(S.relics||[]).some(r=>{const h=TU('hero');return h&&r.carrier==h.id}),()=>selIs('hero')?'The purple <b>Claim the relic</b> button is in the panel.':'Click your Hero.','Excalibur is yours!')},
  async T=>{await coachSay(`Each relic is one of a kind: the <b>Aegis</b> shield, <b>Winged Sandals</b>, the <b>Iron Crown</b> and more. If the carrier falls, the relic drops where he stood - for anyone to take.<br>And somewhere a <b>Drowned Altar</b> hides the darkest relic of all...`,{go:'Finish ▸'})}]},
 move:{steps:[
  async T=>{const c=TC('home');camAt(c.x+1.5,c.y,9,.8);T.rings=[{city:'home',noArrow:true},{unit:'A'},{unit:'B'}];
   await coachSay(`Welcome to <b>Iron Feud</b>! This is <b>${esc(c.name)}</b>, your capital, and these two are your <b>Ironlings</b> - your soldiers.<br>In every lesson I'll show you something first, then you'll have a go.`,{go:true})},
  async T=>{const y0=cam.yaw,d0=cam.dist,p0=cam.pitch;
   coachSay(`First, the camera. <b>Drag</b> on the map to turn the island and <b>scroll</b> to zoom in and out.<br><span class="muted">On a phone: drag with one finger, pinch to zoom.</span> Try it now.`,{alt:'Skip',altFn:()=>{T.skipCam=true}});
   await task(()=>T.skipCam||Math.abs(cam.yaw-y0)>.35||Math.abs(cam.dist-d0)>2.5||Math.abs(cam.pitch-p0)>.25,ms=>ms>9000?'Hold the left mouse button down on the map and move the mouse.':'','Nice camera work!')},
  async T=>{camAt(5.5,5,8.5,.85);T.rings=[{unit:'A'}];await coachSay(`Watch me move your <b>horseman</b>. First I click him to select him...`);await sleep(900);block(true);
   await handToUnit('A');await handTap();selUnit('A');await sleep(500);
   await coachSay(`...and the ${G} tiles show everywhere he can go today. Horsemen ride up to <b>3 tiles</b>. Now I click where he should go.`);T.rings=[{mark:'a',col:'#4ade80'}];await sleep(1600);
   const a=TM('a');await handToTile(a[0],a[1]);await handTap();await act({unit:TU('A').id,move:a});await sleep(900);sel=null;renderPlay(true);handOff();block(false);
   await coachSay(`There he goes.`);await sleep(900)},
  async T=>{camAt(4.5,6.5,7.5,.85);T.rings=[{unit:'B'},{mark:'b',col:'#4ade80',noArrow:true}];
   coachSay(`Your turn! Click your <b>warrior</b>, then click the glowing tile next to him.<br><span class="muted">Warriors are tough, but slow: they walk 1 tile a day.</span>`);
   await task(()=>atMark('B','b'),()=>selIs('B')?`Good - now click the ${G} tile with the ring on it.`:sel&&sel.kind=='unit'?'That one has moved already - click the warrior.':'',"Perfect!")},
  async T=>{T.rings=[];glowOn('#ntbtn');const d0=dayNow();
   coachSay(`Each Ironling can move <b>once a day</b>. Forests cost 2 moves, mountains block the way, and rivers stop you where you step in.<br>When all your orders are given, press <b>End turn</b> (or Enter).`);
   await task(()=>dayNow()>d0,ms=>ms>8000?'The big gold <b>End turn</b> button is on the right, under the minimap.':'','A new day begins!');glowOff()},
  async T=>{camAt(5.5,6,10,.9);await coachSay(`The other kingdoms took their turns, and it's a new day - your Ironlings can move again.<br>That's the heart of the game: <b>move, then end your turn</b>.`,{go:'Finish ▸'})}]},
 fight:{steps:[
  async T=>{camAt(5.5,5.5,9,.8);T.rings=[{unit:'e1',col:'#f87171'},{unit:'e2',col:'#f87171'}];
   await coachSay(`Bandits have walked right up to your capital! When an enemy is in reach, the tile under it turns ${RD}.<br>How hard you hit depends on <b>attack</b>, <b>defence</b> and <b>health</b> - a wounded Ironling hits back weaker.`,{go:true})},
  async T=>{T.rings=[{unit:'arch'}];await coachSay(`<b>Archers</b> shoot from up to 3 tiles away, and the target can't hit back. Watch.`);await sleep(1100);block(true);
   await handToUnit('arch');await handTap();selUnit('arch');await sleep(700);T.rings=[{unit:'e1',col:'#f87171'}];await coachSay(`The ${RD} tile is a target in range. Fire!`);await sleep(900);
   const e=TU('e1');await handToUnit('e1');await handTap();await act({unit:TU('arch').id,attack:[e.x,e.y]});await sleep(1300);sel=null;renderPlay(true);handOff();block(false);
   await coachSay(`A direct hit - the bandit is badly hurt.`);await sleep(1000)},
  async T=>{T.rings=[{unit:'war'},{unit:'e1',col:'#f87171',noArrow:true}];
   coachSay(`Finish him off! Click your <b>warrior</b>, then click the ${RD} tile.<br><span class="muted">Warriors must stand next to their target, and they take a hit back.</span>`);
   await task(()=>!TU('e1'),()=>selIs('war')?`Now click the bandit on the ${RD} tile.`:'','Bandit defeated!')},
  async T=>{camAt(6.5,7,8,.8);T.rings=[{unit:'e2',col:'#f87171'}];
   await coachSay(`This one is hiding in the <b>forest</b>, so he's harder to beat. Ironlings defend <b>+30% in forests</b>, <b>+50% in their own cities</b> and even more behind <b>walls</b>.<br>But numbers help: every friend <b>next to the target</b> adds to your attack.`,{go:true})},
  async T=>{T.rings=[{unit:'hor'},{unit:'e2',col:'#f87171',noArrow:true}];const hp0=(TU('e2')||{}).hp;
   coachSay(`Your <b>horseman</b> can ride and still attack on the same day. Click him, ride next to the bandit, then click the ${RD} tile.`);
   await task(()=>!TU('e2')||TU('e2').hp<hp0,()=>{const u=TU('hor'),e=TU('e2');if(!u||!e)return'';const nx=Math.max(Math.abs(u.x-e.x),Math.abs(u.y-e.y))<=1;return nx?`Now attack: click the bandit's ${RD} tile.`:selIs('hor')?`Pick a ${G} tile right next to the bandit.`:''},'Charge!')},
  async T=>{await coachSay(`Each Ironling can <b>move and attack once a day</b> (archers move <b>or</b> shoot). Hurt Ironlings heal a little every day, and faster in your own cities.`,{go:'Finish ▸'})}]},
 capture:{steps:[
  async T=>{const v=TC('vA');camAt(v.x,v.y+1,8,.8);T.rings=[{city:'vA'}];
   await coachSay(`<b>Cities are everything.</b> Each one pays you ⭐ stars every day, and stars buy troops, walls and research.<br>Your horseman is standing in the village of <b>${esc(v.name)}</b>.`,{go:true})},
  async T=>{T.rings=[{unit:'hor'}];await coachSay(`To take a city, an Ironling has to <b>start its day standing on it</b>. Then you press <b>Capture</b>. Watch.`);await sleep(1100);block(true);
   await handToUnit('hor');await handTap();selUnit('hor');await sleep(800);const b=await handToBtn(/Capture this city/);await handTap();if(b)b.click();await sleep(1200);handOff();block(false);
   glowOn('#topbar');await coachSay(`<b>${esc(TC('vA').name)}</b> is yours! Look at the top bar: your stars per day just went up.`);await sleep(2600);glowOff()},
  async T=>{const v=TC('vB');camAt(v.x-.5,v.y,7.5,.8);T.rings=[{unit:'war'},{city:'vB',col:'#4ade80',noArrow:true}];
   coachSay(`Now the village of <b>${esc(v.name)}</b>. Move your <b>warrior</b> onto it.`);
   await task(()=>atMark('war','b'),()=>selIs('war')?`Click the village tile - it's ${G}.`:'','He made it!')},
  async T=>{T.rings=[];glowOn('#ntbtn');const d0=dayNow();
   coachSay(`He can't capture yet - he only just arrived. <b>End your turn</b>, and he'll start tomorrow standing on the village.`);
   await task(()=>dayNow()>d0,()=>'','A new day!');glowOff()},
  async T=>{T.rings=[{unit:'war'}];coachSay(`Now: select your warrior and press <b>🏳 Capture this city</b>.`);
   await task(()=>{const c=TC('vB');return c&&S.me&&c.owner==S.me.idx},()=>selIs('war')?'The green <b>Capture</b> button is in the panel at the bottom right.':'','Another city!')},
  async T=>{await coachSay(`Careful: enemies take cities from you the same way. A city with <b>standing walls</b> can't be captured until the walls are knocked down - and a capital is worth guarding well.`,{go:'Finish ▸'})}]},
 build:{steps:[
  async T=>{const c=TC('home');camAt(c.x,c.y+.5,7.5,.8);T.rings=[{city:'home'}];await coachSay(`You spend stars in your cities. Let's train a new Ironling. I click the capital...`);await sleep(900);block(true);
   await handToTile(c.x,c.y);await handTap();selCity('home');await sleep(900);await coachSay(`...and pick what to train. A warrior costs 2⭐.`);await sleep(900);
   const b=await handToBtn(/^Warrior/);await handTap();if(b)b.click();await sleep(1300);sel=null;renderPlay(true);handOff();block(false);
   await coachSay(`A fresh warrior! Each city trains <b>one Ironling a day</b>, and only while its own tile is empty.`);await sleep(1600)},
  async T=>{glowOn('#topbar');await coachSay(`How many Ironlings you can keep is your <b>troop limit</b> - the 🫧 counter at the top. More cities and more food raise it.`,{go:true});glowOff()},
  async T=>{const c=TC('home');T.rings=[{city:'home'},{unit:'bld',noArrow:true}];
   coachSay(`<b>Builders</b> build things. Yours is standing in ${esc(c.name)}'s area, so the city can build. Click <b>${esc(c.name)}</b>, then press <b>🧱 Build walls</b>.`);
   await task(()=>{const c2=TC('home');return c2&&S.me&&(S.me.cities.some(q=>q.x==c2.x&&q.y==c2.y&&q.project&&q.project.kind=='wall')||c2.wall>0)},
    ()=>sel&&sel.kind=='city'?'Press the <b>🧱 Build walls</b> button in the panel.':'Click the capital (the big building).','Walls ordered!')},
  async T=>{T.rings=[];glowOn('#ntbtn');const d0=dayNow();coachSay(`Building takes time - walls need a day of work, and the Builder must stay nearby. <b>End your turn</b>.`);
   await task(()=>dayNow()>d0,()=>'','Done!');glowOff()},
  async T=>{const c=TC('home');camAt(c.x,c.y,6.5,.65);T.rings=[{city:'home',noArrow:true}];
   await coachSay(`The walls are up! Ironlings behind walls are much harder to beat, and the city can't be captured while they stand. Builders can also raise <b>towers</b> that shoot at nearby enemies.`,{go:'Finish ▸'})}]},
 grow:{steps:[
  async T=>{const c=TC('home');camAt(c.x+.5,c.y-.5,7.5,.8);T.rings=[{tile:[5,5]}];
   coachSay(`<b>Food</b> raises your troop limit. There's fruit next to your capital. Click your capital, then press <b>🍎 Harvest fruit</b>.`);
   await task(()=>S.me&&(S.me.food>0||S.me.cities.some(q=>q.project&&/harvest|fruit/.test(q.project.kind))),()=>sel&&sel.kind=='city'?'Press <b>🍎 Harvest fruit</b> in the panel.':'Click the capital first.','Harvest started!')},
  async T=>{T.rings=[{tile:[3,4]}];await coachSay(`Other things work the same way: <b>ore</b> pays extra stars, <b>fish</b> gives food, and Builders can set up camps for <b>wood</b> and <b>stone</b>, which research needs.`,{go:true})},
  async T=>{T.rings=[];glowOn('#dock button[data-pop="research"]');coachSay(`<b>Research</b> makes your whole kingdom stronger. Open the <b>🔬 Research</b> panel on the left.`);
   await task(()=>POP=='research',()=>'','');glowOff()},
  async T=>{coachSay(`Pick something! <b>Weapons</b> gives every Ironling more attack, <b>Armour</b> more defence. You can research <b>one thing a day</b>.`);
   await task(()=>S.me&&S.me.researched_today,()=>'Press one of the research buttons on the right of each line.','Researched!');popClose()},
  async T=>{await coachSay(`Over a game you can unlock stone walls, stables for horsemen and knights, sailing and warships, monks and more.`,{go:'Finish ▸'})}]},
 kingdom:{steps:[
  async T=>{camAt(5.5,6,11,.9);glowOn('#dock button[data-pop="events"]');coachSay(`The buttons on the left open everything you need to know. <b>📜 Events</b> tells you what's happening on the island. Open it.`);
   await task(()=>POP=='events',()=>'','');glowOff();await sleep(1200)},
  async T=>{glowOn('#dock button[data-pop="kingdoms"]');coachSay(`<b>👑 Kingdoms</b> shows every kingdom: cities, troops and score. Open it.`);await task(()=>POP=='kingdoms',()=>'','');glowOff();await sleep(1300)},
  async T=>{glowOn('#dock button[data-pop="world"]');coachSay(`<b>🏆 Victory</b> shows how this game can be won - and warns you when someone is close. Open it.`);await task(()=>POP=='world',()=>'','');glowOff();await sleep(1500)},
  async T=>{popClose();glowOn('#minizoom');coachSay(`The <b>minimap</b> shows the whole island - click it to jump anywhere. Press <b>+</b> to zoom it in.`);
   await task(()=>miniZ()>1,()=>'','');glowOff()},
  async T=>{glowOn('#dock button[data-pop="game"]');await coachSay(`<b>⚙ Game</b> has pause, speed and saving. Press <b>M</b> at any time for the main menu.`,{go:true});glowOff()},
  async T=>{await coachSay(`<b>How to win:</b> <b>conquest</b> (be the last kingdom standing), <b>domination</b> (hold most of the cities for a while), a <b>wonder</b> (build one and defend it), or the best <b>score</b> when time runs out.<br>You're ready, commander!`,{go:'Finish ▸'})}]}};

function howtoHTML(){return `<h2>How to play</h2><div class="howto">
 <p><b>Goal:</b> win by conquest, by holding most of the island's cities (domination), by building a wonder and defending it, or by having the best score at the day limit. In <b>Rebellion</b>, break free from the empire.</p>
 <ul><li><b>Each day</b> every kingdom moves once. Click an Ironling: green tiles are moves, red tiles are attacks. Then press <b>End turn</b>.</li>
 <li><b>Ironlings:</b> warriors (tough, fight next to the enemy), horsemen (a warrior on a horse - rides 3 tiles), archers (shoot 3 tiles, but move <i>or</i> shoot), defenders (hold cities), knights (fast and hard-hitting).</li>
 <li><b>Special troops</b> ★: every civilization has one troop only it can train - Roman Legionaries, Woad Raiders, Mongol Keshig horse archers, Egyptian Chariot Archers, Frankish Paladins, Norse Berserkers, Samurai and Persian Immortals. They never gain ranks.</li>
 <li><b>Zombie Siege</b> 🧟: all the living on one side against endless waves of the dead. Graves (🪦) can be sealed for a while; survive to the day limit to win together.</li>
 <li><b>Monks</b> ✚ (research Faith) heal a hurt Ironling next to them by 25-90% of its health. <b>Scout ships</b> 🔭 sail 5 and see far, but can't fight.</li>
 <li><b>Barbarians</b> ☠ live in wild camps and raid everyone - they steal stars from cities without walls. Burn a camp (attack its tile) for loot.</li>
 <li><b>World events</b> 🌍 hit the whole island every couple of weeks: gold rush, drought, plague, festival or a barbarian uprising.</li>
 <li><b>Cities</b> give stars every day. Train Ironlings in them. To capture a city, stand on it at the start of your turn and press Capture.</li>
 <li><b>Builders</b> 🔨 do all the building: walls, towers, farms, harvests, camps and the wonder. Stand one in a city's area, then pick the city to build. The work only moves on while the Builder stays there.</li>
 <li><b>Resources:</b> put camps on 🪵 lumber, 🪨 quarry and ⛓ iron sites (iron is rare - fight for it). Each camp gives 1 a day.</li>
 <li><b>Research</b> 🔬 at your capital, one a day: weapons (wooden → stone → iron → steel), armour (cloth → leather → chain → plate), stone walls, irrigation and stables (needed for horsemen and knights).</li>
 <li><b>Your named Hero</b> 👑 (Scipio, Caratacus, Subutai…) fights at half strength until you finish your first secret mission - then at full power.</li>
 <li><b>Legendary relics</b> ✨ such as Excalibur, the Aegis Shield and the Golden Fleece wake in mid-game. Only a Hero, a Lord or your named Hero can claim one. If the carrier falls, the relic drops.</li>
 <li><b>Surround</b> enemies: every friend next to the target adds attack power (+20%, then +40%).</li>
 <li><b>Terrain:</b> forests slow you down (2 moves per forest tile, 1 less move when you start in one) but give cover (x1.3). Rivers end your move, and mountains and water block the way.</li>
 <li><b>Defence:</b> garrisoned in your own village or city x1.5, x1.7 behind standing walls, x1.1 anywhere else in your own city areas.</li>
 <li><b>Worlds and sides:</b> eight worlds - The Continent, The Isles (death match, an island each), Two Shores, Highlands, King of the Hill, River Delta, Frozen North and Pangaea Rising. Play free-for-all or in teams (2v2, 3v3, 4v4). Team-mates share what they see and win together.</li>
 <li><b>Seas:</b> research Sailing, build a ⚓ harbour, and troops on it can sail out in boats (3 tiles, weak defence). Harbour cities train warships. Small islands hide pirate hoards.</li>
 <li><b>Treaties</b> 🕊: offer peace to a kingdom. Peace holds at least 10 days; breaking it early makes you an oathbreaker.</li>
 <li><b>Dragon egg</b> 🥚 appears on day 40: carry it to your capital and hold it 12 days to hatch a dragon.</li>
 <li><b>Fishing huts</b> 🛖 on the shore: +1 food a day next to fish, a 50/50 chance next to open water, nothing away from water.</li>
 <li><b>Food</b> (farms, fruit, fish) raises how many Ironlings you can keep.</li>
 <li><b>Ruins</b> hide treasure, recruits, maps or traps. Explore them early.</li>
 <li><b>Your civilization's bonus</b> works while you hold your own capital - so guard it.</li>
 <li><b>Ranks:</b> an Ironling that wins 2 fights (or takes cities) becomes a ⭐ Veteran (+1 attack); at 5 it is a ⭐⭐ Hero (+1 defence too).</li>
 <li><b>Quests:</b> every so often the whole island gets a quest - a bounty for the most kills, a lost treasure chest, or a hill to hold for 3 days. Watch the 📜 box.</li>
 <li><b>Secret mission:</b> only you know it. Finish it for a Veteran knight (and to wake your Hero's full power), then you get a new one.</li>
 <li><b>Lords and vassals:</b> at 8 victories an Ironling becomes a 👑 Lord. Stand it in one of your villages and grant it - the village becomes a new kingdom that serves you, pays tribute and counts towards your domination. Keep vassals loyal, or they may break away. Lost your capital? You can surrender and serve instead of being wiped out.</li></ul>
 <p>The full rules are in the README next to the game.</p></div>`}

// ---- the civilization drawer
let dsel=null;
function drawerOpen(){const P=prof();dsel={civ:P.civ,people:PROFILE.people,hero:PROFILE.hero,capital:PROFILE.capital,color:PROFILE.color};drawerRender();
 document.getElementById('drawer').classList.add('open');document.getElementById('scrim').classList.add('open');sfx('page')}
function drawerClose(){document.getElementById('drawer').classList.remove('open');document.getElementById('scrim').classList.remove('open')}
function drawerPick(c){if(c!=dsel.civ){dsel={civ:c,people:'',hero:'',capital:'',color:''};drawerRender();sfx('select')}}
function drawerReset(){dsel={civ:dsel.civ,people:'',hero:'',capital:'',color:''};drawerRender()}
function dset(k,v){dsel[k]=v;const pv=document.getElementById('dprev');if(pv)pv.outerHTML=drawerPreview()}
function drawerPreview(){const d=CIVS[dsel.civ],col=dsel.color||d.color;
 return `<div id="dprev" class="civcard" style="--cc:${col};margin:14px 0 0">${crest(dsel.civ,col)}<div><div class="nm">${esc(dsel.people||d.people)}</div>
  <div class="hero">Led by ${esc(dsel.hero||d.full)}</div><div class="det">Capital: <b>${esc(dsel.capital||d.capital)}</b><br>🏛 ${esc(d.bonus)}</div></div></div>`}
function drawerRender(){const d=CIVS[dsel.civ];const cols=['#b3261e','#2b6cb0','#e07b00','#1aa39a','#6d3fc0','#3a3f47','#d6336c','#2f9e44','#c9a457','#8b5a2b','#111827','#e5e7eb'];
 document.getElementById('drawerbody').innerHTML=`<div class="civgrid">${CIV_ORDER.map(c=>`<button class="civopt ${c==dsel.civ?'on':''}" onclick="drawerPick('${c}')">${crest(c)}<span>${CIVS[c].people}</span></button>`).join('')}</div>
 <div class="civinfo"><b>${d.people}</b> - historically led by <b>${d.full}</b>, ruling from <b>${d.capital}</b>.<br>🏛 ${esc(d.bonus)}</div>
 <label class="field">Civilization name<input type="text" maxlength="30" placeholder="${esc(d.people)}" value="${esc(dsel.people)}" oninput="dset('people',this.value)"><span class="hint2">What your people are called, e.g. "The Iron Legion".</span></label>
 <label class="field">Hero<input type="text" maxlength="30" placeholder="${esc(d.full)}" value="${esc(dsel.hero)}" oninput="dset('hero',this.value)"><span class="hint2">Your ruler. Kingdoms call you by the first 20 letters.</span></label>
 <label class="field">Capital name<input type="text" maxlength="30" placeholder="${esc(d.capital)}" value="${esc(dsel.capital)}" oninput="dset('capital',this.value)"></label>
 <div class="field">Banner colour<div class="swatches">${cols.map(c=>`<button style="background:${c}" class="${(dsel.color||d.color)==c?'on':''}" onclick="dset('color','${c}');this.parentNode.querySelectorAll('button').forEach(b=>b.classList.remove('on'));this.classList.add('on')"></button>`).join('')}
  <input type="color" value="${dsel.color||d.color}" oninput="dset('color',this.value)" title="Any colour"></div></div>${drawerPreview()}`}
function drawerSave(){const clean=v=>String(v||'').replace(/[^\w \-'.]/g,'').trim().slice(0,30);
 Object.assign(PROFILE,{civ:dsel.civ,people:clean(dsel.people),hero:clean(dsel.hero),capital:clean(dsel.capital),color:dsel.color||''});LS.set('profile',PROFILE);
 drawerClose();sfx('train');menuShow(menuPanel);toast('Saved. Your civilization is used in the next game you start.',true)}

// ---- quitting
async function menuQuit(){if(window.IF_WEB){try{await ctl('quit')}catch(e){}toast('Your game is saved in this browser. Close the tab whenever you like.',true);return}
 if(!confirm('Quit Iron Feud? Your game is saved first.'))return;try{await ctl('quit')}catch(e){}
 document.body.innerHTML='<div style="margin:auto;text-align:center;font:18px Georgia,serif;color:#e6d8b8">Iron Feud has closed and your game is saved.<br><span style="font:14px system-ui;color:#8b97a6">You can close this tab.</span></div>'}

window.addEventListener('keydown',e=>{if(e.target.tagName=='INPUT'||e.target.tagName=='SELECT')return;
 if(e.key=='m'||e.key=='M'){menuOpen?menuContinue():menuOpenFn()}
 else if((e.key=='c'||e.key=='C')&&!menuOpen)nextCity(e.shiftKey?-1:1)
 else if(e.key=='Escape'&&menuOpen){if(document.getElementById('drawer').classList.contains('open'))drawerClose();else if(REAL)menuContinue()}});
let menuBooted=false;
function menuBoot(){if(menuBooted||!S)return;menuBooted=true;REAL=REAL||S;const nb=document.getElementById('namesbox');if(nb)nb.checked=OPT.names;loadCfgCache();if(/nomenu/.test(location.search)||GUEST())return;if(!LS.get('introSeen',{}).v&&!/nointro|nodemo/.test(location.search))introSplash();else menuOpenFn(true)}

poll();
</script></body></html>
"""
PAGE = PAGE.replace("/*__CIVS__*/null", json.dumps(CIVS))



class Runner:
    # ------------------------------------------------------------ online play through a relay
    def online_info(self):
        o = dict(self.online)
        o.pop("secret", None)
        o["relay"] = o.get("relay") or self.cfg.get("relay_url") or DEFAULT_RELAY or ""
        return o

    def start_online(self, relay):
        relay = str(relay or "").strip().rstrip("/")
        if not re.match(r"^https?://[\w.-]+(:\d+)?(/[\w./-]*)?$", relay):
            return "That doesn't look like a relay address (it should start with https://)."
        if self.online.get("state") in ("connecting", "on", "reconnecting"):
            return None
        if not self.access_code or len(self.access_code) < 10:
            # over the internet the code must be hard to guess, not six digits
            self.access_code = secrets.token_urlsafe(9)
            if self.lan_base:
                self.lan_url = f"{self.lan_base}/?code={self.access_code}"
        stop = threading.Event()
        self._online_stop = stop
        self.online = {"state": "connecting", "relay": relay}
        threading.Thread(target=self._tunnel, args=(relay, stop), daemon=True).start()
        return None

    def stop_online(self):
        if self._online_stop:
            self._online_stop.set()
        self._online_stop = None
        self.online = {"state": "off"}

    def _tunnel(self, relay, stop):
        """Keep a room open on the relay: pull friends' requests, answer them from this game, push the answers back."""
        import urllib.request
        import urllib.error
        from concurrent.futures import ThreadPoolExecutor
        from urllib.parse import quote

        def call(method, url, data=None, timeout=30):
            rq = urllib.request.Request(url, data=data, method=method, headers={
                "Content-Type": "application/json", "User-Agent": "IronFeud/" + GAME_VERSION})
            with urllib.request.urlopen(rq, timeout=timeout) as r:
                return json.loads(r.read() or b"{}")
        try:
            d = call("POST", relay + "/host/open", b"{}", timeout=90)   # a free relay may need a minute to wake up
            room, secret = d["room"], d["secret"]
        except Exception as e:
            if not stop.is_set():
                self.online = {"state": "error", "relay": relay,
                               "error": f"Couldn't reach the relay ({str(e)[:120]}). Check the address and your internet."}
            return
        qs = f"?room={room}&secret={quote(secret)}"
        link = f"{relay}/r/{room}/?code={self.access_code}"
        self.online = {"state": "on", "relay": relay, "room": room, "link": link}
        self.say(None, "An online room is open. Share the invite link with your friends.")
        local = urllib.request.build_opener(urllib.request.ProxyHandler({}))   # straight to this PC, never via a proxy
        pool = ThreadPoolExecutor(6)

        def one(rq):
            hd = {"X-IronFeud-Relay": "1"}   # marks it as a remote player: they only get a remote player's rights
            for k in ("Cookie", "Content-Type"):
                if (rq.get("h") or {}).get(k):
                    hd[k] = rq["h"][k]
            body = base64.b64decode(rq.get("b") or "") if rq.get("m") == "POST" else None
            path = str(rq.get("p") or "/")
            if not path.startswith("/"):
                path = "/"
            try:
                r = local.open(urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", data=body,
                                                      method="POST" if rq.get("m") == "POST" else "GET", headers=hd),
                               timeout=60)
                status, data, heads = r.status, r.read(), r.headers
            except urllib.error.HTTPError as e:
                status, data, heads = e.code, e.read(), e.headers
            except Exception as e:
                status, data, heads = 502, str(e).encode(), {}
            out = {"Content-Type": heads.get("Content-Type", "application/octet-stream")}
            sc = heads.get("Set-Cookie")
            if sc:
                out["Set-Cookie"] = sc.replace("Path=/;", f"Path=/r/{room}/;")
            if len(data) > 600 and "gzip" in ((rq.get("h") or {}).get("Accept-Encoding") or ""):
                data = gzip.compress(data, 5)
                out["Content-Encoding"] = "gzip"
            try:
                call("POST", relay + "/host/push" + qs, json.dumps(
                    {"id": rq.get("id"), "s": status, "h": out, "b": base64.b64encode(data).decode()}).encode())
            except Exception:
                pass

        fails = 0
        while not stop.is_set():
            try:
                d = call("GET", relay + "/host/pull" + qs, timeout=40)
                fails = 0
                if self.online.get("state") != "on" and not stop.is_set():
                    self.online = {"state": "on", "relay": relay, "room": room, "link": link}
            except urllib.error.HTTPError as e:
                if e.code == 404:
                    if not stop.is_set():
                        self.online = {"state": "error", "relay": relay,
                                       "error": "The relay closed the room (was the PC asleep?). Open a new one and send the new link."}
                    break
                fails += 1
                d = {}
            except Exception:
                fails += 1
                d = {}
            if fails:
                if fails > 40:
                    if not stop.is_set():
                        self.online = {"state": "error", "relay": relay, "error": "Lost the relay. Check your internet and open a new room."}
                    break
                if not stop.is_set():
                    self.online = {"state": "reconnecting", "relay": relay, "room": room, "link": link}
                stop.wait(min(10, 1 + fails))
                continue
            for rq in d.get("reqs") or []:
                pool.submit(one, rq)
        try:
            call("POST", relay + "/host/close" + qs, b"{}", timeout=5)
        except Exception:
            pass
        pool.shutdown(wait=False)

    def seat_of(self, token):
        if not token:
            return None
        return next((i for i, v in self.seats.items() if v["token"] == token), None)

    def seat_info(self, token):
        g = self.game
        now = time.time()
        out = []
        for i in g.humans():
            k = g.kingdoms[i]
            v = self.seats.get(i)
            out.append(dict(idx=i, name=k["name"], civ=k["civ"], color=k["color"], alive=k["alive"],
                            player=v["player"] if v else None, online=bool(v and now - v["seen"] < 15),
                            you=bool(v and token and v["token"] == token)))
        return out

    def say(self, i, text, emote=""):
        g = self.game
        self.chat_n += 1
        who = g.kingdoms[i]["name"] if i is not None and 0 <= i < len(g.kingdoms) else None
        player = self.seats.get(i, {}).get("player") if i is not None else None
        self.chat.append(dict(id=self.chat_n, day=g.day, who=who, player=player, kingdom=i,
                              color=g.kingdoms[i]["color"] if who else "#9aa6b4", text=text, emote=emote))
        self.chat = self.chat[-100:]

    def __init__(self, cfg, seed, config_path=CONFIG_PATH):
        self.config_path = config_path
        self.cfg = cfg
        self.seed = seed
        self.lock = threading.RLock()
        self.game = Game(cfg, seed)
        self.game.fresh = True   # made at start-up, not by the player: the menu offers no "Continue" for it
        self.paused = True
        self.step_once = False
        self.delay = float(cfg["turn_delay_seconds"])
        self.logfile = os.path.join(HERE, "ironfeud_log.txt")
        self.access_code = None
        self.lan_url = None
        self.lan_base = None   # http://ip:port of the Wi-Fi link, so a new access code can rebuild it
        self.port = None
        self.online = {"state": "off"}   # the online room through a relay: off / connecting / on / reconnecting / error
        self._online_stop = None
        self.seats = {}      # human seat -> {player, token, seen}: who is playing which kingdom from which device
        self.chat = []       # the table talk: [{id, t, day, who, color, text, emote}]
        self.chat_n = 0
        self._logged = 0
        self.snapshot = self.game.to_save()   # state at the end of the last finished day (what Save writes)
        self.notice = ""

    def apply_config(self, cfg):
        save_config(cfg, self.config_path)
        self.cfg = cfg
        self.delay = float(cfg["turn_delay_seconds"])
        self.reset()

    def reset(self):
        with self.lock:
            old = self.game
            if old.day > 0 and not old.over and not getattr(old, "lesson", None):
                try:   # starting a new game: keep the unfinished one, so it can be loaded again
                    write_save(self.snapshot, "last game")
                except Exception:
                    pass
            old.aborted = True
            old.human_done.set()
            self.game = Game(self.cfg, int(self.cfg.get("seed") or 0) or None)
            self.paused = True
            self._logged = 0
            self.snapshot = self.game.to_save()

    def start_lesson(self, lesson, me=None):
        """How to play: park the game in progress (as the save "last game") and open a lesson island."""
        with self.lock:
            old = self.game
            parked = False
            if old.day > 0 and not old.over and not getattr(old, "lesson", None):
                try:
                    write_save(self.snapshot, "last game")
                    parked = True
                except Exception:
                    pass
            old.aborted = True
            old.human_done.set()
            self.game = Game(lesson_config(lesson, me), 1000 + LESSON_ORDER.index(lesson) if lesson in LESSON_ORDER else random.randrange(10 ** 6))
            self.game.lesson_parked = parked or getattr(old, "lesson_parked", False)
            self.paused = False
            self._logged = len(self.game.events)
            self.snapshot = self.game.to_save()
            return self.game.lesson_parked

    def load(self, name):
        g = Game.from_save(read_save(name))
        with self.lock:
            old = self.game
            old.aborted = True
            old.human_done.set()
            self.game = g
            self.paused = True
            self._logged = len(g.events)
            self.snapshot = g.to_save()

    def flush_log(self):
        with self.lock:
            new = self.game.events[self._logged:]
            self._logged = len(self.game.events)
        if new:
            with open(self.logfile, "a", encoding="utf-8") as f:
                for e in new:
                    f.write(f"day {e['day']:3d}  {e['text']}\n")

    def loop(self):
        while True:
            if self.game.over or (self.paused and not self.step_once):
                time.sleep(0.1)
                continue
            self.step_once = False
            g = self.game
            try:
                play_day(g, self.lock)
            except Exception:
                note_crash(f"day {g.day}")
                self.paused = True        # stop here rather than crash again and again; the player can send a report
                time.sleep(0.5)
                continue
            if g is not self.game or g.aborted:
                continue
            if getattr(g, "lesson", None):
                time.sleep(0.2)
                continue
            self.flush_log()
            with self.lock:
                self.snapshot = g.to_save()
            if g.over or g.day % int(self.cfg.get("autosave_days", 5)) == 0:
                try:
                    write_save(self.snapshot, "autosave")
                except OSError as e:
                    print("Autosave failed:", e)
            if g.over and not getattr(g, "replay_written", False):
                g.replay_written = True
                try:
                    write_replay(g)
                except Exception:
                    pass
            time.sleep(self.delay)


REMOTE_GET = {"/", "/state", "/demo", "/manifest.json", "/icon.png"}   # everything else (like /crashes) is the host's
REMOTE_POST = {"/act", "/endturn", "/talk", "/claim", "/chat", "/feedback"}


def lobby_state(g):
    """What a friend sees before they pick a kingdom: who is in the game, and nothing about the map."""
    return dict(lobby=True, day=g.day, N=g.N, over=g.over, me=None,
                kingdoms=[dict(idx=k["idx"], name=k["name"], civ=k["civ"], color=k["color"], alive=k["alive"],
                               human=k["cfg"].get("provider") == "human") for k in g.kingdoms])


def make_handler(runner):
    from urllib.parse import urlparse, parse_qs

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code, body, ctype, extra=None):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Cache-Control", "no-store")
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def _remote(self):
            """A friend's device (Wi-Fi or through the online relay), not the PC running the game."""
            return bool(self.headers.get("X-IronFeud-Relay")) or self.client_address[0] not in ("127.0.0.1", "::1")

        def _host_only(self):
            return self._send(403, json.dumps({"ok": False, "error": "Only the host can do that, on the PC running the game.",
                                               "errors": ["Only the host can do that."]}).encode(), "application/json")

        def _authorized(self):
            """This PC is always allowed. Phones on the Wi-Fi and friends online need the access code."""
            if not self._remote():
                return True
            code = runner.access_code
            if not code:
                return False
            q = parse_qs(urlparse(self.path).query)
            if q.get("code", [""])[0] == code:
                return True
            return f"bw_code={code}" in (self.headers.get("Cookie") or "")

        def do_GET(self):
            if not self._authorized():
                return self._send(403, ("<h2>Iron Feud</h2><p>Open the link shown in the game window on the PC "
                                        "(it includes the access code).</p>").encode(), "text/html")
            path = urlparse(self.path).path
            q = parse_qs(urlparse(self.path).query)
            remote = self._remote()
            if remote and not (path in REMOTE_GET or path.startswith("/index")):
                return self._host_only()
            if path == "/crashes":   # the host's crash report: what went wrong, where
                return self._json(200, {"crashes": CRASHES, "version": GAME_VERSION, "build": BUILD})
            if path == "/manifest.json":
                return self._send(200, json.dumps(MANIFEST).encode(), "application/manifest+json")
            if path == "/icon.png":
                import base64
                return self._send(200, base64.b64decode(ICON_PNG_B64), "image/png")
            if path == "/state":
                with runner.lock:
                    g = runner.game
                    humans = g.humans()
                    reveal = q.get("reveal", ["0"])[0] == "1" and not remote
                    mine = runner.seat_of(q.get("token", [""])[0])
                    if mine is not None:
                        runner.seats[mine]["seen"] = time.time()
                        reveal = False   # a networked player only ever sees their own kingdom's view
                    if humans and not reveal:
                        try:
                            view = int(q.get("view", ["-1"])[0])
                        except ValueError:
                            view = -1
                        if mine is not None:
                            view = mine
                        elif view in runner.seats:
                            view = -1    # someone else's claimed seat: no peeking
                        if view not in humans:
                            view = g.waiting_for if g.waiting_for in humans else (
                                g.last_human if g.last_human is not None else humans[0])
                        if remote and mine is None:
                            view = None   # a friend who hasn't picked a kingdom sees the lobby, never someone's map
                        st = g.human_view(view) if view is not None else lobby_state(g)
                    else:
                        st = g.spectator_state()
                st["tutorial"] = g.tut_info()
                if g.over:
                    st["summary"] = g.summary()
                st["paused"] = runner.paused
                st["delay"] = runner.delay
                st["chat"] = runner.chat[-40:]
                st["seats"] = runner.seat_info(q.get("token", [""])[0])
                dl = getattr(g, "turn_deadline", None)
                st["turn_left"] = max(0, int(dl - time.time())) if dl else None
                st["invite"] = runner.lan_url
                st["notice"] = runner.notice
                st["version"] = GAME_VERSION
                st["fresh"] = bool(getattr(runner.game, "fresh", False))
                st["host"] = not remote
                st["build"], st["site"] = BUILD, SITE_URL
                relay = (runner.cfg.get("relay_url") or DEFAULT_RELAY or "").rstrip("/")
                st["feedback_to"] = relay + "/feedback" if relay else ""
                if not remote and CRASHES:
                    c = CRASHES[-1]
                    st["crash"] = dict(n=c["n"], where=c["where"], msg=c["msg"], t=c["t"])
                if not remote:
                    st["online"] = runner.online_info()
                elif runner.online.get("link"):
                    st["invite"] = runner.online["link"] if self.headers.get("X-IronFeud-Relay") else runner.lan_url
                return self._send(200, json.dumps(st).encode("utf-8"), "application/json")
            if path == "/demo":
                return self._send(200, json.dumps(SHOWCASE.state()).encode("utf-8"), "application/json")
            if path == "/" and "code" in q and runner.access_code:
                return self._send(200, PAGE.encode("utf-8"), "text/html; charset=utf-8",
                                  {"Set-Cookie": f"bw_code={runner.access_code}; Path=/; Max-Age=31536000; SameSite=Lax"})
            if path == "/saves":
                return self._send(200, json.dumps(list_saves()).encode("utf-8"), "application/json")
            if path == "/maps":
                return self._json(200, list_maps())
            if path == "/replays":
                return self._json(200, list_replays())
            if path == "/config":
                envs = {kc["api_key_env"] for kc in runner.cfg["kingdoms"] if kc.get("api_key_env")}
                envs |= {"ANTHROPIC_API_KEY", "OPENAI_API_KEY", "XAI_API_KEY", "OPENROUTER_API_KEY"}
                body = dict(config=runner.cfg, keys_set={e: bool(os.environ.get(e)) for e in sorted(envs)},
                            config_path=runner.config_path)
                return self._send(200, json.dumps(body).encode("utf-8"), "application/json")
            if path == "/" or path.startswith("/index"):
                self._send(200, PAGE.encode("utf-8"), "text/html; charset=utf-8")
            else:
                self._send(404, b"not found", "text/plain")

        def _json(self, code, obj):
            self._send(code, json.dumps(obj).encode("utf-8"), "application/json")

        def do_POST(self):
            if not self._authorized():
                return self._send(403, b"forbidden", "text/plain")
            remote = self._remote()
            if remote and self.path not in REMOTE_POST:
                return self._host_only()
            n = int(self.headers.get("Content-Length", 0) or 0)
            if n > 512 * 1024:
                return self._send(413, b"too big", "text/plain")
            try:
                d = json.loads(self.rfile.read(n) or b"{}")
            except Exception:
                d = {}
            if self.path == "/online":   # open or close a room on the online relay
                if d.get("start"):
                    relay = str(d.get("relay") or runner.cfg.get("relay_url") or DEFAULT_RELAY or "").strip()
                    err = runner.start_online(relay)
                    if not err and relay and relay != runner.cfg.get("relay_url"):
                        try:
                            cfg = dict(runner.cfg, relay_url=relay.rstrip("/"))
                            save_config(cfg, runner.config_path)
                            runner.cfg = cfg
                        except Exception:
                            pass
                    return self._json(200, {"ok": not err, "error": err, "online": runner.online_info()})
                runner.stop_online()
                return self._json(200, {"ok": True, "online": runner.online_info()})
            if self.path == "/config":
                try:
                    cfg = clean_config(d.get("config") or {})
                    save_env_keys(d.get("keys") or {}, ENV_PATH)
                    runner.apply_config(cfg)
                    return self._json(200, {"ok": True})
                except Exception as e:
                    return self._json(400, {"ok": False, "error": str(e)})
            if self.path == "/save":
                try:
                    with runner.lock:
                        snap = runner.snapshot
                    write_save(snap, d.get("name"))
                    return self._json(200, {"ok": True, "day": snap["day"]})
                except Exception as e:
                    return self._json(200, {"ok": False, "error": str(e)[:200]})
            if self.path == "/feedback":
                try:
                    return self._json(200, {"ok": True, "file": write_feedback(d)})
                except Exception as e:
                    return self._json(200, {"ok": False, "error": str(e)[:200]})
            if self.path.startswith("/replays/"):
                try:
                    act = self.path[9:]
                    if act == "save":   # keep a replay of the game so far
                        with runner.lock:
                            nm = write_replay(runner.game, d.get("name"))
                        return self._json(200, {"ok": bool(nm), "name": nm, "error": None if nm else "nothing to replay yet"})
                    if act == "load":
                        with open(os.path.join(REPLAY_DIR, safe_save_name(d.get("name")) + ".json"), encoding="utf-8") as f:
                            return self._send(200, f.read().encode("utf-8"), "application/json")
                    if act == "current":
                        with runner.lock:
                            r = runner.game.replay_file()
                        return self._json(200, r or {"error": "nothing to replay yet"})
                    if act == "delete":
                        os.remove(os.path.join(REPLAY_DIR, safe_save_name(d.get("name")) + ".json"))
                        return self._json(200, {"ok": True})
                except Exception as e:
                    return self._json(200, {"ok": False, "error": str(e)[:200]})
                return self._json(404, {"ok": False})
            if self.path.startswith("/maps/"):   # the map editor
                try:
                    act = self.path[6:]
                    if act == "save":
                        return self._json(200, {"ok": True, "file": write_map(d.get("map"))})
                    if act == "load":
                        m = read_map(d.get("name"))
                        return self._json(200, {"ok": bool(m), "map": m})
                    if act == "delete":
                        os.remove(os.path.join(MAP_DIR, safe_save_name(d.get("name")) + ".json"))
                        return self._json(200, {"ok": True})
                    if act == "random":
                        return self._json(200, {"ok": True, "map": random_map_for_editor(d.get("size") or 16, d.get("kind"))})
                    if act == "check":
                        m = clean_custom_map(d.get("map"))
                        return self._json(200, {"ok": bool(m), "map": m})
                except Exception as e:
                    return self._json(200, {"ok": False, "error": str(e)[:200]})
                return self._json(404, {"ok": False})
            if self.path == "/load":
                try:
                    runner.load(d.get("name"))
                    runner.notice = f"Loaded '{safe_save_name(d.get('name'))}' (day {runner.game.day})."
                    return self._json(200, {"ok": True})
                except Exception as e:
                    return self._json(200, {"ok": False, "error": str(e)[:200]})
            if self.path == "/claim":   # take (or let go of) a human kingdom's seat for this device
                with runner.lock:
                    try:
                        i = int(d.get("seat", -1))
                    except (TypeError, ValueError):
                        i = -1
                    if d.get("release"):
                        if i in runner.seats and runner.seats[i]["token"] == str(d.get("token") or ""):
                            del runner.seats[i]
                        return self._json(200, {"ok": True})
                    if i not in runner.game.humans():
                        return self._json(200, {"ok": False, "error": "that kingdom isn't played by a person"})
                    cur = runner.seats.get(i)
                    if cur and cur["token"] != str(d.get("token") or "") and time.time() - cur["seen"] < 120:
                        return self._json(200, {"ok": False, "error": f"{cur['player']} already plays that kingdom"})
                    tok = str(d.get("token") or "") or secrets.token_hex(12)
                    for j in [j for j, v in runner.seats.items() if v["token"] == tok]:
                        del runner.seats[j]
                    name = re.sub(r"[^\w .'-]", "", str(d.get("player") or "Player"))[:20] or "Player"
                    runner.seats[i] = dict(player=name, token=tok, seen=time.time())
                    runner.say(None, f"{name} joined as {runner.game.kingdoms[i]['name']}.")
                    return self._json(200, {"ok": True, "token": tok, "seat": i})
            if self.path == "/chat":
                text = re.sub(r"\s+", " ", str(d.get("text") or "")).strip()[:200]
                emote = str(d.get("emote") or "")[:8]
                if not text and not emote:
                    return self._json(200, {"ok": False})
                with runner.lock:
                    i = runner.seat_of(str(d.get("token") or ""))
                    if i is None:
                        try:
                            i = int(d.get("kingdom", -1))
                        except (TypeError, ValueError):
                            i = -1
                        if i in runner.seats or i not in runner.game.humans():
                            i = None
                    runner.say(i, text, emote)
                return self._json(200, {"ok": True})
            if self.path == "/tutorial":
                lesson = d.get("lesson")
                if lesson not in LESSONS:
                    return self._json(200, {"ok": False, "error": "no such lesson"})
                parked = runner.start_lesson(lesson, d.get("me") if isinstance(d.get("me"), dict) else None)
                return self._json(200, {"ok": True, "parked": parked})
            if remote and self.path in ("/act", "/endturn", "/talk"):
                try:
                    i = int(d.get("kingdom", -1))
                except (TypeError, ValueError):
                    i = -1
                if runner.seat_of(str(d.get("token") or "")) != i:
                    return self._json(200, {"ok": False, "error": "Pick your kingdom in Play with friends first.",
                                            "errors": ["Pick your kingdom in Play with friends first."]})
            if self.path in ("/act", "/endturn"):
                try:
                    i = int(d.get("kingdom", -1))
                except (TypeError, ValueError):
                    i = -1
                with runner.lock:
                    g = runner.game
                    if g.waiting_for != i or i < 0:
                        return self._json(200, {"ok": False, "errors": ["It isn't your turn."]})
                    if i in runner.seats and runner.seats[i]["token"] != str(d.get("token") or ""):
                        return self._json(200, {"ok": False, "errors": [f"{runner.seats[i]['player']} is playing this kingdom."]})
                    if self.path == "/endturn":
                        g.human_done.set()
                        return self._json(200, {"ok": True})
                    plan = {"orders": [d["order"]] if isinstance(d.get("order"), dict) else [],
                            "messages": [d["message"]] if isinstance(d.get("message"), dict) else []}
                    errors = apply_orders(g, i, plan)
                    for kk in g.kingdoms:
                        if kk["alive"]:
                            g._update_knowledge(kk)
                return self._json(200, {"ok": not errors, "errors": [e.rsplit("}: ", 1)[-1] for e in errors]})
            if self.path == "/talk":   # talk to a rival leader, and maybe strike a deal
                try:
                    i = int(d.get("kingdom", -1))
                except (TypeError, ValueError):
                    i = -1
                text = str(d.get("text") or "").strip()[:300]
                deal = d.get("deal") if isinstance(d.get("deal"), dict) else {"kind": "none"}
                deal = {k2: deal.get(k2) for k2 in ("kind", "stars", "target") if deal.get(k2) is not None}
                deal.setdefault("kind", "none")
                with runner.lock:
                    g = runner.game
                    if g.waiting_for != i or i < 0:
                        return self._json(200, {"ok": False, "error": "You can talk to other rulers on your turn."})
                    if i in runner.seats and runner.seats[i]["token"] != str(d.get("token") or ""):
                        return self._json(200, {"ok": False, "error": "That isn't your kingdom."})
                    j = g.name_to_idx(d.get("to"))
                    if j is None or j == i or not g.kingdoms[j]["alive"] or g.is_barb(j) or g.kingdoms[j]["cfg"].get("provider") == "human":
                        return self._json(200, {"ok": False, "error": "You can't talk to them."})
                    if not text and deal["kind"] == "none":
                        return self._json(200, {"ok": False, "error": "Write something first."})
                    err = g.deal_check(i, j, deal)
                    if err:
                        return self._json(200, {"ok": False, "error": err})
                    g.chat_add(i, j, text or {"peace": "I propose a treaty of peace.", "gift": f"Accept these {deal.get('stars')} stars as a gift.",
                                               "attack": f"Join me against {deal.get('target')}.",
                                               "tribute": f"Pay me {deal.get('stars')} stars, and you will have peace."}.get(deal["kind"], ""),
                               deal if deal["kind"] != "none" else None)
                    kc = dict(g.kingdoms[j]["cfg"])
                    use_ai = kc.get("provider") in ("anthropic", "openai") and not WEB
                    prompt = g.ai_talk_prompt(j, i, text, deal) if use_ai else None
                    if use_ai and text:
                        g.kingdoms[j]["inbox"].append({"from": g.kingdoms[i]["name"], "text": text})
                    answer = None if use_ai else g.bot_answer(j, i, text, deal)
                if use_ai:   # ask the AI model in character - outside the lock, so the game doesn't freeze while it thinks
                    try:
                        tcfg = dict(runner.cfg, request_timeout_seconds=40, max_output_tokens=400)
                        raw, _a, _b = call_model(kc, prompt[0], prompt[1], tcfg)
                        js = parse_orders(raw)
                        acc = js.get("accept")
                        answer = (bool(acc) if isinstance(acc, bool) else None, str(js.get("reply") or "...")[:400])
                    except Exception:
                        answer = None
                with runner.lock:
                    g = runner.game
                    if answer is None:
                        answer = g.bot_answer(j, i, text, deal)
                    acc, reply = answer
                    if deal["kind"] == "gift":
                        acc = True
                    elif deal["kind"] == "none":
                        acc = None
                    elif acc is None:
                        acc = False
                    if deal["kind"] != "none" and g.deal_check(i, j, deal):   # the world moved on while they thought
                        acc = False
                    result = g.apply_talk_deal(i, j, deal, acc) if deal["kind"] != "none" else None
                    g.chat_add(j, i, reply, dict(deal, answer=acc) if deal["kind"] != "none" else None, result)
                    for kk in g.kingdoms:
                        if kk["alive"]:
                            g._update_knowledge(kk)
                return self._json(200, {"ok": True, "reply": reply, "accept": acc, "result": result})
            if self.path == "/test":
                try:
                    kc = clean_config({"kingdoms": [d.get("kingdom") or {}, {"name": "x"}]})["kingdoms"][0]
                    if kc["provider"] in ("bot", "human"):
                        return self._json(200, {"ok": True, "reply": "No connection needed for this one."})
                    key = str(d.get("key") or "").strip()
                    if key:
                        kc = dict(kc, api_key=key)
                    tcfg = dict(runner.cfg, request_timeout_seconds=45, max_output_tokens=300)
                    text, tin, tout = call_model(kc, "You are a connectivity test.",
                                                 'Reply with exactly this JSON and nothing else: {"ok": true}', tcfg)
                    return self._json(200, {"ok": True, "reply": text.strip()[:200]})
                except Exception as e:
                    return self._json(200, {"ok": False, "error": str(e)[:300]})
            if self.path != "/control":
                return self._send(404, b"not found", "text/plain")
            a = d.get("action")
            if a == "pause":
                runner.paused = True
            elif a == "resume":
                runner.paused = False
            elif a == "step":
                runner.paused = True
                runner.step_once = True
            elif a == "reset":
                runner.reset()
            elif a == "quit":   # "Quit to desktop" in the menu: save, then close the game window
                try:
                    with runner.lock:
                        snap = runner.snapshot   # the end of the last full day, like every other save
                    write_save(snap, "autosave")
                except Exception:
                    pass
                if not WEB:   # (in the web version there's nothing to close: the tab is the game)
                    threading.Timer(0.6, lambda: os._exit(0)).start()
            elif a == "speed":
                try:
                    runner.delay = max(0.0, min(10.0, float(d.get("value"))))
                except Exception:
                    pass
            self._send(200, b'{"ok":true}', "application/json")
    def guarded(fn):
        def run(self):
            try:
                return fn(self)
            except (BrokenPipeError, ConnectionResetError):
                pass
            except Exception:
                note_crash(f"{self.command} {self.path.split('?')[0]}")
                try:
                    self._send(500, b'{"ok": false, "error": "Something went wrong in the game. It has been noted for the crash report."}',
                               "application/json")
                except Exception:
                    pass
        return run
    H.do_GET, H.do_POST = guarded(H.do_GET), guarded(H.do_POST)
    return H


# --------------------------------------------------------------------------
# Main
# --------------------------------------------------------------------------

def local_ip():
    import socket
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("192.168.0.1", 9))   # no traffic is sent; this just picks the Wi-Fi/LAN address
        ip = s.getsockname()[0]
        s.close()
        return ip
    except OSError:
        return "YOUR-PC-IP"


def summary_line(game):
    parts = []
    for k in game.kingdoms:
        if k["alive"]:
            parts.append(f"{k['name']}: {len(game.cities_of(k['idx']))}c {len(game.units_of(k['idx']))}u {k['stars']}*")
        else:
            parts.append(f"{k['name']}: fallen d{k['fell_on_day']}")
    return f"Day {game.day:3d} | " + " | ".join(parts)



# --------------------------------------------------------------------------
# The web version: the same game running inside a web page (Pyodide - Python compiled to WebAssembly).
# There are no threads in a web page, so instead of the background loops the page calls web_tick() a few times a
# second, and each call does one small piece of work (one kingdom's turn) and returns. The page's own requests
# (/state, /act, ...) go straight to the same request handler the desktop server uses.
WEB = False


def web_day_steps(game, runner):
    """One day as a generator: yields after each kingdom's turn, and over and over while a person thinks."""
    with runner.lock:
        game.start_day()
        order = [k["idx"] for k in game.kingdoms]
        game.rng.shuffle(order)
        prov = {i: game.kingdoms[i]["cfg"].get("provider", "bot") for i in order}
    for i in order:   # people first, as on the desktop
        if prov[i] != "human" or not game.kingdoms[i]["alive"] or game.aborted:
            continue
        k = game.kingdoms[i]
        with runner.lock:
            game._update_knowledge(k)
            k["turn_inbox"] = k["inbox"][-10:]
            k["inbox"] = []
            game.human_done.clear()
            game.waiting_for = i
            game.last_human = i
            limit = int(game.cfg.get("turn_timer") or 0)
            game.turn_deadline = time.time() + limit if limit else None
        while not game.human_done.is_set():
            if game.aborted:
                return
            if game.turn_deadline and time.time() >= game.turn_deadline:
                game.log(f"⏱ {k['name']} ran out of time - the turn ends.", range(len(game.kingdoms)))
                break
            yield "wait"
        with runner.lock:
            game.waiting_for = None
            game.turn_deadline = None
            game.towers_fire(i)
            for kk in game.kingdoms:
                if kk["alive"]:
                    game._update_knowledge(kk)
        yield "turn"
    if not getattr(game, "web_noted", False):
        game.web_noted = True
        ai = [game.kingdoms[i]["name"] for i in order if prov[i] not in ("bot", "human", "barbarian", "dummy") and not game.is_barb(i)]
        if ai:
            game.log(f"🌐 In the web version the built-in bot plays {', '.join(ai)} (AI-model kingdoms need the desktop version).", range(len(game.kingdoms)))
    for i in order:
        if game.aborted:
            return
        if prov[i] == "human":
            continue
        with runner.lock:
            if not game.kingdoms[i]["alive"]:
                continue
            # AI-model kingdoms need the desktop version (a web page can't call the AI services): the bot plays them here
            plan = {"orders": []} if prov[i] == "dummy" else barbarian_orders(game, i) if game.is_barb(i) else bot_orders(game, i)
            apply_orders(game, i, plan)
            game.towers_fire(i)
            for kk in game.kingdoms:
                if kk["alive"]:
                    game._update_knowledge(kk)
            alive = sum(1 for k in game.kingdoms if k["alive"])
        yield "turn"
        if alive <= 1:
            break
    with runner.lock:
        game.end_check()


class WebRunner(Runner):
    def __init__(self, cfg, seed, config_path=CONFIG_PATH):
        super().__init__(cfg, seed, config_path)
        self.steps, self.steps_game, self.next_at = None, None, 0.0

    def tick(self):
        g = self.game
        if g.over or (self.paused and not self.step_once and self.steps is None):
            return "idle"
        if time.time() < self.next_at:
            return "wait"
        if self.steps is None or self.steps_game is not g:
            self.steps, self.steps_game = web_day_steps(g, self), g
            self.step_once = False
        try:
            r = next(self.steps)
            if r == "turn":
                self.next_at = time.time() + min(0.12, self.delay)
            return r
        except StopIteration:
            self.steps = None
        except Exception:
            note_crash(f"day {g.day}")
            self.steps, self.paused = None, True
            return "idle"
        if g is not self.game or g.aborted or getattr(g, "lesson", None):
            return "day"
        self.flush_log()
        with self.lock:
            self.snapshot = g.to_save()
        if g.over or g.day % int(self.cfg.get("autosave_days", 5)) == 0:
            try:
                write_save(self.snapshot, "autosave")
            except OSError:
                pass
        if g.over and not getattr(g, "replay_written", False):
            g.replay_written = True
            try:
                write_replay(g)
            except Exception:
                pass
        self.next_at = time.time() + self.delay
        return "day"


class WebShowcase(Showcase):
    """The battle behind the main menu, stepped by the page instead of a thread."""
    def poke(self):
        self.seen = time.time()

    def new_game(self):
        r = self.rng
        civs = r.sample(CIV_ORDER, 5)
        ks = [dict(name=CIVS[c]["leader"], civ=c, color=CIVS[c]["color"], provider="bot") for c in civs]
        cfg = clean_config(dict(DEFAULT_CONFIG, kingdoms=ks, map_size=20, villages=10, map_type=r.choice(DEMO_WORLDS),
                                barbarians=True, world_events=True, quests=False, eggs=True, max_days=140))
        g = Game(cfg, r.randrange(1, 10 ** 9))
        lock = threading.RLock()
        for _ in range(r.randint(8, 12)):   # a shorter run-up than the desktop: the page is waiting
            play_day(g, lock)
        self.web_steps, self.web_next = None, 0.0
        return g

    def tick(self):
        if self.game is None or time.time() - self.seen > DEMO_IDLE or time.time() < getattr(self, "web_next", 0):
            return
        g = self.game
        if g.over or g.day >= 120:
            self.game = self.new_game()
            return
        if getattr(self, "web_steps", None) is None:
            self.web_steps = self._day(g)
        try:
            next(self.web_steps)
            self.web_next = time.time() + DEMO_STEP
        except StopIteration:
            self.web_steps = None

    def _day(self, g):
        with self.lock:
            g.start_day()
            order = [k["idx"] for k in g.kingdoms]
            g.rng.shuffle(order)
        for i in order:
            with self.lock:
                if g.over or not g.kingdoms[i]["alive"]:
                    continue
                apply_orders(g, i, barbarian_orders(g, i) if g.is_barb(i) else bot_orders(g, i))
                g.towers_fire(i)
                for kk in g.kingdoms:
                    if kk["alive"]:
                        g._update_knowledge(kk)
            yield
        with self.lock:
            g.end_check()


WEB_RUNNER = None
WEB_HANDLER = None


def web_boot():
    """Start the game inside the web page. Returns a note for the loading screen."""
    global WEB, WEB_RUNNER, WEB_HANDLER, SHOWCASE
    WEB = True
    SHOWCASE = WebShowcase()
    os.makedirs(SAVE_DIR, exist_ok=True)
    cfg = load_config(CONFIG_PATH)
    WEB_RUNNER = WebRunner(cfg, None, CONFIG_PATH)
    note = ""
    if os.path.exists(os.path.join(SAVE_DIR, "autosave.json")):
        try:
            if not read_save("autosave").get("over"):
                WEB_RUNNER.load("autosave")
                WEB_RUNNER.notice = f"Resumed your last game (day {WEB_RUNNER.game.day}). Press New game for a fresh one."
                note = "resumed"
        except Exception:
            pass
    WEB_HANDLER = make_handler(WEB_RUNNER)
    return note


def web_tick():
    """Called by the page a few times a second."""
    r = WEB_RUNNER.tick()
    try:
        SHOWCASE.tick()
    except Exception:
        traceback.print_exc()
    return r


def web_request(method, url, body=""):
    """The page's fetch() of /state, /act etc., answered by the normal request handler. Returns [status, type, text]."""
    import io
    from email.message import Message
    h = WEB_HANDLER.__new__(WEB_HANDLER)
    raw = (body or "").encode("utf-8")
    hd = Message()
    hd["Content-Length"] = str(len(raw))
    hd["Content-Type"] = "application/json"
    h.headers, h.rfile, h.wfile = hd, io.BytesIO(raw), io.BytesIO()
    h.path, h.command, h.request_version = url, method, "HTTP/1.1"
    h.requestline = f"{method} {url} HTTP/1.1"
    h.client_address, h.server, h.close_connection = ("127.0.0.1", 0), None, True
    try:
        (h.do_POST if method == "POST" else h.do_GET)()
    except Exception as e:
        note_crash(f"{method} {url.split('?')[0]}")
        return [500, "text/plain", f"error: {e}"]
    out = h.wfile.getvalue()
    head, _, payload = out.partition(b"\r\n\r\n")
    lines = head.decode("latin-1").split("\r\n")
    status = int(lines[0].split()[1]) if lines and len(lines[0].split()) > 1 else 200
    ctype = next((l.split(":", 1)[1].strip() for l in lines[1:] if l.lower().startswith("content-type:")), "text/plain")
    return [status, ctype, payload.decode("utf-8", "replace")]


def main():
    for name in ("stdout", "stderr"):   # a windowed app (the Mac app) may have nowhere to print to
        if getattr(sys, name) is None:
            setattr(sys, name, open(os.devnull, "w"))
    ap = argparse.ArgumentParser(description="Iron Feud home edition")
    ap.add_argument("--config", default=CONFIG_PATH)
    ap.add_argument("--seed", type=int, default=None)
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--headless", action="store_true", help="run in the terminal without the viewer")
    ap.add_argument("--quiet", action="store_true")
    ap.add_argument("--lan", action="store_true", help="let phones/tablets on your Wi-Fi join (with an access code)")
    ap.add_argument("--new", action="store_true", help="start a new game instead of resuming the autosave")
    ap.add_argument("--online", metavar="RELAY_URL", nargs="?", const="", default=None,
                    help="open an online room on your relay so friends anywhere can join (uses relay_url from the config if no address is given)")
    args = ap.parse_args()

    load_dotenv(ENV_PATH)
    cfg = load_config(args.config)

    for kc in cfg["kingdoms"]:
        p = kc.get("provider", "bot")
        if p not in ("bot", "human") and kc.get("api_key_env") and not os.environ.get(kc["api_key_env"]) and not kc.get("api_key"):
            print(f"WARNING: {kc['name']} uses {p} but {kc['api_key_env']} is not set - it will fall back to the bot.")

    if args.headless:
        for kc in cfg["kingdoms"]:
            if kc.get("provider") == "human":
                print(f"{kc['name']} is set to human - the built-in bot plays it in headless mode.")
                kc["provider"] = "bot"
        lock = threading.RLock()
        game = Game(cfg, args.seed)
        print(f"Seed {game.seed}")
        shown = 0
        while not game.over:
            play_day(game, lock)
            if not args.quiet:
                for e in game.events[shown:]:
                    print(f"  d{e['day']:3d} {e['text']}")
            shown = len(game.events)
            if not args.quiet or game.day % 20 == 0:
                print(summary_line(game))
        print(summary_line(game))
        w = game.kingdoms[game.winner]["name"] if game.winner is not None else "nobody"
        print(f"Winner: {w}")
        for k in game.kingdoms:
            if k["cfg"].get("provider", "bot") != "bot":
                print(f"  {k['name']}: {k['calls']} calls, {k['in_tokens']} in / {k['out_tokens']} out tokens, {k['errors']} errors")
        return

    runner = Runner(cfg, args.seed, args.config)
    if not args.new and args.seed is None and os.path.exists(os.path.join(SAVE_DIR, "autosave.json")):
        try:
            peek = read_save("autosave")
            if not peek.get("over"):
                runner.load("autosave")
                runner.notice = f"Resumed your last game (day {runner.game.day}). Press New game for a fresh one."
                print(f"  Resumed your last game from the autosave (day {runner.game.day}).")
        except Exception as e:
            print("  Could not resume the autosave:", e)
    threading.Thread(target=runner.loop, daemon=True).start()
    lan = args.lan or cfg.get("allow_phones")
    if lan:
        runner.access_code = str(random.SystemRandom().randrange(100000, 1000000))
    srv = None
    for port in range(args.port, args.port + 20):
        try:
            srv = ThreadingHTTPServer(("0.0.0.0" if lan else "127.0.0.1", port), make_handler(runner))
            break
        except OSError:
            continue
    if srv is None:
        raise SystemExit(f"Could not open a local port between {args.port} and {args.port + 19}.")
    url = f"http://localhost:{port}"
    runner.port = port
    print("=" * 60)
    print("  IRON FEUD is running.")
    print(f"  Open {url} in your browser (it should open by itself).")
    print("  Use the Settings button in the page to choose AI models.")
    print("  Keep this window open while you play. Close it to quit.")
    if lan:
        ip = local_ip()
        print("")
        print("  PHONES / TABLETS on the same Wi-Fi can play at:")
        print(f"     http://{ip}:{port}/?code={runner.access_code}")
        runner.lan_base = f"http://{ip}:{port}"
        runner.lan_url = f"http://{ip}:{port}/?code={runner.access_code}"
        print("  (If it won't load, allow IronFeud through Windows Firewall")
        print("   for Private networks when Windows asks.)")
    print("=" * 60)
    if args.online is not None:
        err = runner.start_online(args.online or cfg.get("relay_url") or DEFAULT_RELAY or "")
        if err:
            print("  Online room:", err)
        else:
            for _ in range(40):
                time.sleep(0.25)
                if runner.online.get("state") in ("on", "error"):
                    break
            o = runner.online
            print(f"  ONLINE ROOM: send friends  {o['link']}" if o.get("link") else f"  Online room: {o.get('error', 'still connecting')}")
    try:
        import webbrowser
        webbrowser.open(url)
    except Exception:
        pass
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\nBye.")


if __name__ == "__main__":
    try:
        main()
    except SystemExit as e:
        if getattr(sys, "frozen", False) and e.code not in (None, 0):
            print(e)
            input("Press Enter to close...")
        raise
    except Exception:
        import traceback
        traceback.print_exc()
        if getattr(sys, "frozen", False):
            input("Something went wrong (details above). Press Enter to close...")
        sys.exit(1)
