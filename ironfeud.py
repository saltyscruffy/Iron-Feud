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
                 a
