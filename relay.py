#!/usr/bin/env python3
"""Iron Feud online relay.

A tiny go-between so friends anywhere can join a game running on someone's PC,
without opening ports on their router.

  * The host's game connects OUT to this relay and opens a room (a short code).
  * Friends open  https://<relay>/r/<ROOM>/?code=<ACCESS>  in any browser.
  * The relay passes each of their requests to the host's game and the answer back.

The relay stores nothing on disk, never sees API keys (the game never sends them),
and forgets a room a minute after its host goes away. The game itself still checks
the access code, and only lets remote players play their own kingdom.

It also takes testers' feedback and crash reports and files each one as an issue on
GitHub, so they all land in one place. That needs two settings on the server:
  FEEDBACK_REPO   owner/repo, e.g. saltyscruffy/Iron-Feud
  FEEDBACK_TOKEN  a fine-grained GitHub token for that one repo with Issues: read and write
The token stays on the server; the game never sees it.

The friends league (ranked online games) keeps everyone's rating in one small file, league.json, in a
private GitHub repository, so it survives the relay restarting. That needs two more settings:
  LEAGUE_REPO     owner/repo of a PRIVATE repository just for the league, e.g. saltyscruffy/Iron-Feud-League
  LEAGUE_TOKEN    a fine-grained GitHub token for that one repo with Contents: read and write
Without them the league still works, but forgets everything when the relay restarts.

Run:   python relay.py            (listens on $PORT, or 8780)
Needs: Python 3.8+, nothing else.
"""
import base64
import json
import re
import urllib.error
import urllib.request
import os
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

import pbt   # play-by-turns games, run here with the game engine

VERSION = "1"
MAX_ROOMS = 60
MAX_PENDING = 80           # waiting requests per room
MAX_BODY = 256 * 1024      # biggest request a player may send
MAX_REPLY = 8 * 1024 * 1024
CLIENT_WAIT = 35           # seconds a player's request waits for the host
PULL_WAIT = 20             # seconds the host's pull waits for work
HOST_GONE = 60             # seconds without a pull before a room closes
RATE = 40                  # requests per second per player address (burst)
ROOM_CHARS = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
FEEDBACK_REPO = os.environ.get("FEEDBACK_REPO", "").strip()
FEEDBACK_TOKEN = os.environ.get("FEEDBACK_TOKEN", "").strip()
FEEDBACK_API = os.environ.get("FEEDBACK_API", "https://api.github.com").rstrip("/")   # changeable for testing
FEEDBACK_MAX = 60 * 1024
FEEDBACK_PER_HOUR = 8      # per address, so nobody can flood the issues
FB_SEEN = {}
LEAGUE_REPO = os.environ.get("LEAGUE_REPO", "").strip()
LEAGUE_TOKEN = os.environ.get("LEAGUE_TOKEN", "").strip()
LEAGUE_MIN_SECONDS = int(os.environ.get("LEAGUE_MIN_SECONDS", "600"))   # a ranked game must last at least this long
LEAGUE_MIN_DAY = 8
LEAGUE_START = 1000
LEAGUE_K = 32
LEAGUE = {"players": {}, "games": []}
LEAGUE_SHA = [None]
LEAGUE_LOCK = threading.Lock()
KINDS = {"bug": "🐞 Bug", "idea": "💡 Idea", "balance": "⚖ Balance", "looks": "🎨 Looks or sound", "other": "💬 Other", "crash": "💥 Crash"}


def feedback_allowed(ip):
    now = time.time()
    with LOCK:
        ts = [t for t in FB_SEEN.get(ip, []) if now - t < 3600]
        if len(ts) >= FEEDBACK_PER_HOUR:
            FB_SEEN[ip] = ts
            return False
        ts.append(now)
        FB_SEEN[ip] = ts
        if len(FB_SEEN) > 5000:
            FB_SEEN.clear()
    return True


def file_issue(d):
    """Turn one piece of feedback into a GitHub issue. Returns the issue number."""
    kind = d.get("kind") if d.get("kind") in KINDS else "other"
    text = str(d.get("text") or "").strip()[:20000]
    details = str(d.get("details") or "").strip()[:30000]
    name = str(d.get("name") or "").strip()[:40]
    first = next((ln.strip() for ln in text.splitlines() if ln.strip()), "No text")
    title = f"{KINDS[kind]}: {first[:80]}" + ("…" if len(first) > 80 else "")
    body = text.replace("@", "@\u200b")   # a stray @name must never notify a real GitHub user
    meta = [f"**From:** {name}" if name else "", f"**Version:** {str(d.get('version') or '?')[:20]} (build {str(d.get('build') or '?')[:12]})",
            f"**Platform:** {str(d.get('platform') or '?')[:60]}"]
    body = "\n".join(m for m in meta if m) + "\n\n" + body
    if details:
        body += "\n\n<details><summary>Game details</summary>\n\n```\n" + details.replace("```", "ˋˋˋ") + "\n```\n</details>"
    body += "\n\n_Sent from the game through the relay._"

    def post(labels):
        rq = urllib.request.Request(f"{FEEDBACK_API}/repos/{FEEDBACK_REPO}/issues", method="POST",
                                    data=json.dumps({"title": title, "body": body, "labels": labels}).encode(),
                                    headers={"Authorization": f"Bearer {FEEDBACK_TOKEN}", "Accept": "application/vnd.github+json",
                                             "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "IronFeudRelay",
                                             "Content-Type": "application/json"})
        with urllib.request.urlopen(rq, timeout=20) as r:
            return json.loads(r.read())["number"]
    try:
        return post(["feedback", kind])
    except urllib.error.HTTPError as e:
        if e.code == 422:          # labels it isn't allowed to make: file it without
            return post([])
        raise


def gh_league(method, data=None):
    url = f"{FEEDBACK_API}/repos/{LEAGUE_REPO}/contents/league.json"
    rq = urllib.request.Request(url, data=json.dumps(data).encode() if data is not None else None, method=method, headers={
        "Authorization": f"Bearer {LEAGUE_TOKEN}", "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "IronFeudRelay", "Content-Type": "application/json"})
    with urllib.request.urlopen(rq, timeout=20) as r:
        return json.loads(r.read() or b"{}")


def league_load():
    if not (LEAGUE_REPO and LEAGUE_TOKEN):
        return
    try:
        d = gh_league("GET")
        data = json.loads(base64.b64decode(d.get("content") or b"").decode() or "{}")
        with LEAGUE_LOCK:
            LEAGUE["players"] = data.get("players") or {}
            LEAGUE["games"] = data.get("games") or []
            LEAGUE_SHA[0] = d.get("sha")
        print("league loaded:", len(LEAGUE["players"]), "players")
    except urllib.error.HTTPError as e:
        print("league: no file yet" if e.code == 404 else f"league load failed: {e}")
    except Exception as e:
        print("league load failed:", e)


def league_save():
    """Write league.json back to the repository (in the background, a few tries)."""
    if not (LEAGUE_REPO and LEAGUE_TOKEN):
        return
    for _ in range(3):
        with LEAGUE_LOCK:
            body = json.dumps({"players": LEAGUE["players"], "games": LEAGUE["games"]}, indent=1, ensure_ascii=False)
            sha = LEAGUE_SHA[0]
        req = {"message": "League result", "content": base64.b64encode(body.encode()).decode()}
        if sha:
            req["sha"] = sha
        try:
            d = gh_league("PUT", req)
            with LEAGUE_LOCK:
                LEAGUE_SHA[0] = (d.get("content") or {}).get("sha")
            return
        except urllib.error.HTTPError as e:
            if e.code in (409, 422):   # someone else wrote it: take the current version's sha and try again
                try:
                    LEAGUE_SHA[0] = gh_league("GET").get("sha")
                except Exception:
                    pass
                continue
            print("league save failed:", e)
            return
        except Exception as e:
            print("league save failed:", e)
            time.sleep(3)


def league_name(pid, name):
    """Names are unique in the table: a second 'Alex' becomes 'Alex 2'."""
    name = " ".join(str(name or "").split())[:20] or "Player"
    taken = {v["name"].lower() for p, v in LEAGUE["players"].items() if p != pid}
    base, n = name, 2
    while name.lower() in taken:
        name = f"{base[:17]} {n}"
        n += 1
    return name


def league_result(room, winner, seats, day):
    """Score one finished ranked game. Every pair of players is an Elo match between the winner and each loser."""
    reg = {s: room.league.get(s) for s in seats}
    if any(v is None for v in reg.values()):
        return None, "Not every player joined the league for this game."
    pids = [v["pid"] for v in reg.values()]
    if len(set(pids)) < 2:
        return None, "A ranked game needs at least two different players."
    if winner not in reg:
        return None, "No player won this game, so it isn't ranked."
    if time.time() - room.made < LEAGUE_MIN_SECONDS or int(day or 0) < LEAGUE_MIN_DAY:
        return None, "That game was too short to count for the league."
    with LEAGUE_LOCK:
        P = LEAGUE["players"]
        for s, v in reg.items():
            p = P.setdefault(v["pid"], {"name": league_name(v["pid"], v["name"]), "rating": LEAGUE_START, "games": 0, "wins": 0, "losses": 0})
            p["name"] = league_name(v["pid"], v["name"])
        w = reg[winner]["pid"]
        losers = [v["pid"] for s, v in reg.items() if s != winner and v["pid"] != w]
        old = {pid: P[pid]["rating"] for pid in set(pids)}
        k = LEAGUE_K / max(1, len(losers)) ** 0.5
        for lpid in losers:
            exp = 1 / (1 + 10 ** ((old[lpid] - old[w]) / 400))
            P[w]["rating"] += k * (1 - exp)
            P[lpid]["rating"] -= k * (1 - exp)
        for pid in set(pids):
            P[pid]["rating"] = round(P[pid]["rating"], 1)
            P[pid]["games"] += 1
            P[pid]["last"] = int(time.time())
        P[w]["wins"] += 1
        for lpid in set(losers):
            P[lpid]["losses"] += 1
        changes = [{"name": P[pid]["name"], "old": round(old[pid]), "new": round(P[pid]["rating"]), "won": pid == w} for pid in set(pids)]
        LEAGUE["games"] = (LEAGUE["games"] + [{"t": int(time.time()), "day": int(day or 0), "winner": P[w]["name"],
                                                 "players": [P[pid]["name"] for pid in set(pids)]}])[-100:]
    threading.Thread(target=league_save, daemon=True).start()
    return sorted(changes, key=lambda c: -c["new"]), None


def league_table():
    with LEAGUE_LOCK:
        rows = [{k: v.get(k) for k in ("name", "rating", "games", "wins", "losses", "last")} for v in LEAGUE["players"].values()]
        games = list(LEAGUE["games"][-10:])
    rows.sort(key=lambda r: (-r["rating"], r["name"].lower()))
    for r in rows:
        r["rating"] = round(r["rating"])
    return {"players": rows[:200], "recent": games[::-1], "saved": bool(LEAGUE_REPO and LEAGUE_TOKEN)}


class Room:
    def __init__(self):
        self.code = "".join(secrets.choice(ROOM_CHARS) for _ in range(6))
        self.secret = secrets.token_urlsafe(24)
        self.cv = threading.Condition()
        self.queue = []       # requests waiting to be pulled by the host
        self.waiting = {}     # id -> [event, reply]
        self.n = 0
        self.seen = time.time()
        self.made = time.time()
        self.served = 0
        self.ranked = False
        self.league = {}      # seat -> {pid, name}: who plays each kingdom in a ranked game
        self.reported = False


ROOMS = {}
LOCK = threading.Lock()
BUCKETS = {}


def allow(ip):
    """A small token bucket per address so one browser can't flood a room."""
    now = time.time()
    with LOCK:
        tok, t = BUCKETS.get(ip, (RATE, now))
        tok = min(RATE, tok + (now - t) * RATE / 2)
        if tok < 1:
            BUCKETS[ip] = (tok, now)
            return False
        BUCKETS[ip] = (tok - 1, now)
        if len(BUCKETS) > 5000:
            BUCKETS.clear()
    return True


def sweeper():
    while True:
        time.sleep(15)
        now = time.time()
        with LOCK:
            for code in [c for c, r in ROOMS.items() if now - r.seen > HOST_GONE]:
                r = ROOMS.pop(code)
                with r.cv:
                    for ev in r.waiting.values():
                        ev[0].set()
                    r.cv.notify_all()


PAGE = """<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width">
<title>Iron Feud relay</title><body style="font:16px system-ui;background:#141820;color:#e8e2d0;max-width:560px;margin:60px auto;padding:0 20px">
<h1>⚔ Iron Feud relay</h1><p>This server links friends to a game running on someone's computer.</p>
<p>To join a game, open the invite link your host sent you. It looks like <code>/r/ABC123/?code=…</code></p>
<p style="color:#8a93a3">Rooms open: %d</p>"""


def gone(msg):
    return ("<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width'>"
            "<body style='font:16px system-ui;background:#141820;color:#e8e2d0;max-width:560px;margin:60px auto;padding:0 20px'>"
            f"<h2>⚔ Iron Feud</h2><p>{msg}</p></body>").encode()


class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "IronFeudRelay/" + VERSION

    def log_message(self, *a):
        pass

    def ip(self):
        fwd = self.headers.get("X-Forwarded-For")
        return (fwd.split(",")[0].strip() if fwd else self.client_address[0])

    def send(self, code, body, ctype="application/json", extra=None):
        self.send_response(code)
        if self.path.split("?")[0] in ("/feedback", "/league") or self.path.startswith("/pbt/"):   # the website, the app and the host's own game call these from another address
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Methods", "POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def js(self, code, obj):
        self.send(code, json.dumps(obj).encode())

    def body(self, limit):
        n = int(self.headers.get("Content-Length") or 0)
        if n < 0 or n > limit:
            return None
        return self.rfile.read(n) if n else b""

    def room_for_host(self, q):
        code = q.get("room", [""])[0]
        with LOCK:
            r = ROOMS.get(code)
        if r and secrets.compare_digest(r.secret, q.get("secret", [""])[0]):
            r.seen = time.time()
            return r
        return None

    # ---------------------------------------------------------------- routes
    def pbt_route(self, method, u, q, p):
        """Play-by-turns games, run here on the relay."""
        if not pbt.BASE and self.headers.get("Host"):
            proto = self.headers.get("X-Forwarded-Proto") or ("https" if "onrender.com" in self.headers["Host"] else "http")
            pbt.BASE = f"{proto}://{self.headers['Host']}"
        if p == "/sw.js":
            return self.send(200, pbt.SW_JS, "application/javascript")
        if p == "/pbt/icon.png":
            return self.send(200, base64.b64decode(pbt.engine().ICON_PNG_B64), "image/png", {"Cache-Control": "max-age=86400"})
        if p in ("/pbt", "/pbt/", "/pbt/join") and method == "GET":   # the join page and your list, for friends without the game
            return self.send(200, pbt.HOME_HTML.encode(), "text/html; charset=utf-8")
        if p == "/pbt/open":
            to = pbt.open_link(q.get("id", [""])[0], q.get("pid", [""])[0])
            return self.send(302, b"", "text/plain", {"Location": to or "/pbt/"})
        if p == "/pbt/vapid":
            return self.js(200, {"key": pbt.VAPID.get("pub"), "saved": pbt.saved()})
        if p == "/pbt/mine":
            return self.js(200, {"games": pbt.my_games(q.get("pid", [""])[0]), "saved": pbt.saved()})
        if method == "POST" and (p in ("/pbt/new", "/pbt/join") or p.startswith("/pbt/sub/")):
            if not allow(self.ip()):
                return self.js(429, {"ok": False, "error": "Too many requests - try again in a minute."})
            try:
                d = json.loads(self.body(8192) or b"{}")
                assert isinstance(d, dict)
            except Exception:
                return self.js(400, {"ok": False, "error": "bad request"})
            if p == "/pbt/new":
                return self.js(200, pbt.new_game(d))
            if p == "/pbt/join":
                return self.js(200, pbt.join_game(d))
            return self.js(200, pbt.subscribe(p.split("/")[3], d))
        m = re.match(r"^/p/([a-z0-9]{10})(/.*)?$", p)
        if not m:
            return self.js(404, {"ok": False})
        if not m.group(2):   # /p/<id> -> /p/<id>/ so the page's own requests land under it
            return self.send(301, b"", "text/plain", {"Location": f"/p/{m.group(1)}/" + (f"?{u.query}" if u.query else "")})
        body = self.body(65536) if method == "POST" else b""
        if body is None:
            return self.js(413, {"ok": False})
        code, ctype, data = pbt.request(m.group(1), method, m.group(2), u.query, body, self.headers)
        return self.send(code, data, ctype)

    def do_GET(self):
        self.route("GET")

    def do_HEAD(self):
        self.route("GET")

    def do_POST(self):
        self.route("POST")

    def do_OPTIONS(self):
        self.send(204, b"", "text/plain")

    def route(self, method):
        u = urlparse(self.path)
        q = parse_qs(u.query)
        p = u.path
        if p.startswith("/r/"):
            return self.player(method, u)
        if p.startswith("/p/") or p.startswith("/pbt/") or p == "/sw.js":
            return self.pbt_route(method, u, q, p)
        if p == "/" and method == "GET":
            with LOCK:
                n = len(ROOMS)
            return self.send(200, (PAGE % n).encode(), "text/html; charset=utf-8")
        if p == "/health":
            return self.send(200, b"ok", "text/plain")
        if p == "/league" and method == "GET":
            return self.js(200, league_table())
        if p == "/league/join" and method == "POST":   # a friend in a ranked room signs their seat in with their own league id
            if not allow(self.ip()):
                return self.js(429, {"ok": False})
            try:
                d = json.loads(self.body(4096) or b"{}")
                code, seat, pid = str(d.get("room") or "").upper(), int(d.get("seat")), str(d.get("pid") or "")
                assert 16 <= len(pid) <= 64 and 0 <= seat < 32
            except Exception:
                return self.js(400, {"ok": False, "error": "bad request"})
            with LOCK:
                r = ROOMS.get(code)
            if not r or not r.ranked:
                return self.js(404, {"ok": False, "error": "That isn't a ranked game."})
            cur = r.league.get(seat)
            if cur and (cur.get("host") or cur["pid"] != pid):   # the first player to sign a kingdom in keeps it for this game
                return self.js(403, {"ok": False, "error": "Someone else already plays that kingdom in this ranked game."})
            r.league[seat] = {"pid": pid, "name": str(d.get("name") or "")[:20]}
            return self.js(200, {"ok": True})
        if p == "/feedback" and method == "GET":
            return self.js(200, {"ok": bool(FEEDBACK_REPO and FEEDBACK_TOKEN)})
        if p == "/feedback" and method == "POST":
            if not (FEEDBACK_REPO and FEEDBACK_TOKEN):
                return self.js(503, {"ok": False, "error": "This relay isn't set up to take feedback yet."})
            if not feedback_allowed(self.ip()):
                return self.js(429, {"ok": False, "error": "That's a lot of feedback in one hour - thank you! Try again a bit later."})
            raw = self.body(FEEDBACK_MAX)
            try:
                d = json.loads(raw or b"{}")
                assert isinstance(d, dict) and str(d.get("text") or "").strip()
            except Exception:
                return self.js(400, {"ok": False, "error": "Write a few words first."})
            try:
                n = file_issue(d)
            except Exception as e:
                print("feedback failed:", e)
                return self.js(502, {"ok": False, "error": "Couldn't pass it on right now. Try again, or use Copy."})
            return self.js(200, {"ok": True, "issue": n})
        if p == "/host/open" and method == "POST":
            try:
                od = json.loads(self.body(4096) or b"{}")
            except ValueError:
                od = {}
            with LOCK:
                if len(ROOMS) >= MAX_ROOMS:
                    return self.js(503, {"error": "The relay is full. Try again later."})
                r = Room()
                while r.code in ROOMS:
                    r = Room()
                r.ranked = bool(isinstance(od, dict) and od.get("ranked"))
                ROOMS[r.code] = r
            return self.js(200, {"room": r.code, "secret": r.secret, "relay": VERSION, "ranked": r.ranked})
        if p == "/host/league" and method == "POST":   # the host signs in the kingdoms played on the host's own PC
            r = self.room_for_host(q)
            if not r or not r.ranked:
                return self.js(404, {"ok": False})
            try:
                d = json.loads(self.body(4096) or b"{}")
                seat, pid = int(d.get("seat")), str(d.get("pid") or "")
                assert 16 <= len(pid) <= 64 and 0 <= seat < 32
            except Exception:
                return self.js(400, {"ok": False})
            r.league[seat] = {"pid": pid, "name": str(d.get("name") or "")[:20], "host": True}
            return self.js(200, {"ok": True})
        if p == "/host/result" and method == "POST":   # a ranked game ended: score it, once
            r = self.room_for_host(q)
            if not r or not r.ranked:
                return self.js(404, {"ok": False, "error": "not a ranked room"})
            try:
                d = json.loads(self.body(4096) or b"{}")
                seats = sorted({int(x) for x in d.get("seats") or []})
                winner = int(d["winner"]) if d.get("winner") is not None else None
            except Exception:
                return self.js(400, {"ok": False, "error": "bad result"})
            if r.reported:
                return self.js(200, {"ok": False, "error": "This game was already scored."})
            changes, err = league_result(r, winner, seats, d.get("day"))
            if err:
                return self.js(200, {"ok": False, "error": err})
            r.reported = True
            return self.js(200, {"ok": True, "changes": changes, "saved": bool(LEAGUE_REPO and LEAGUE_TOKEN)})
        if p == "/host/pull" and method == "GET":
            r = self.room_for_host(q)
            if not r:
                return self.js(404, {"error": "no such room"})
            with r.cv:
                if not r.queue:
                    r.cv.wait(PULL_WAIT)
                reqs, r.queue = r.queue, []
            r.seen = time.time()
            return self.js(200, {"reqs": reqs})
        if p == "/host/push" and method == "POST":
            r = self.room_for_host(q)
            if not r:
                return self.js(404, {"error": "no such room"})
            raw = self.body(MAX_REPLY * 2)
            try:
                d = json.loads(raw or b"{}")
            except ValueError:
                return self.js(400, {"error": "bad reply"})
            with r.cv:
                ev = r.waiting.get(d.get("id"))
            if ev:
                ev[1] = d
                ev[0].set()
            return self.js(200, {"ok": True})
        if p == "/host/close" and method == "POST":
            r = self.room_for_host(q)
            if r:
                with LOCK:
                    ROOMS.pop(r.code, None)
                with r.cv:
                    for ev in r.waiting.values():
                        ev[0].set()
            return self.js(200, {"ok": True})
        self.send(404, b"not found", "text/plain")

    def player(self, method, u):
        parts = u.path.split("/", 3)          # ['', 'r', 'ROOM', 'rest']
        code = parts[2].upper() if len(parts) > 2 else ""
        if len(parts) < 4:                    # /r/ROOM  ->  /r/ROOM/
            return self.send(301, b"", "text/plain", {"Location": f"/r/{code}/" + (f"?{u.query}" if u.query else "")})
        with LOCK:
            r = ROOMS.get(code)
        if not r:
            return self.send(404, gone("That game isn't open any more. Ask your host for a new invite link."),
                             "text/html; charset=utf-8")
        if not allow(self.ip()):
            return self.send(429, b'{"error":"slow down"}')
        body = self.body(MAX_BODY) if method == "POST" else b""
        if body is None:
            return self.send(413, b'{"error":"too big"}')
        path = "/" + parts[3] + (f"?{u.query}" if u.query else "")
        hd = {k: self.headers.get(k) for k in ("Cookie", "Content-Type", "Accept-Encoding") if self.headers.get(k)}
        ev = [threading.Event(), None]
        with r.cv:
            if len(r.queue) >= MAX_PENDING:
                return self.send(503, b'{"error":"busy"}')
            r.n += 1
            rid = r.n
            r.waiting[rid] = ev
            r.queue.append({"id": rid, "m": method, "p": path, "h": hd,
                            "b": base64.b64encode(body).decode() if body else ""})
            r.cv.notify_all()
        ok = ev[0].wait(CLIENT_WAIT)
        with r.cv:
            r.waiting.pop(rid, None)
        rep = ev[1]
        if not ok or not rep:
            return self.send(504, gone("The host's game didn't answer. Their computer may be asleep or the game closed."),
                             "text/html; charset=utf-8")
        r.served += 1
        try:
            data = base64.b64decode(rep.get("b") or "")
        except ValueError:
            data = b""
        extra = {}
        for k, v in (rep.get("h") or {}).items():
            if k in ("Set-Cookie", "Content-Encoding"):
                extra[k] = v
        self.send(int(rep.get("s") or 502), data, (rep.get("h") or {}).get("Content-Type", "application/octet-stream"), extra)


def main():
    port = int(os.environ.get("PORT") or 8780)
    threading.Thread(target=sweeper, daemon=True).start()
    league_load()
    pbt.start()
    srv = ThreadingHTTPServer(("0.0.0.0", port), H)
    srv.daemon_threads = True
    print(f"Iron Feud relay listening on port {port}")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
