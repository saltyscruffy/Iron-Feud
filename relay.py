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

Run:   python relay.py            (listens on $PORT, or 8780)
Needs: Python 3.8+, nothing else.
"""
import base64
import json
import urllib.error
import urllib.request
import os
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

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
        if self.path.split("?")[0] == "/feedback":   # the website and the Android app send feedback from another address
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
        if p == "/" and method == "GET":
            with LOCK:
                n = len(ROOMS)
            return self.send(200, (PAGE % n).encode(), "text/html; charset=utf-8")
        if p == "/health":
            return self.send(200, b"ok", "text/plain")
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
            self.body(4096)
            with LOCK:
                if len(ROOMS) >= MAX_ROOMS:
                    return self.js(503, {"error": "The relay is full. Try again later."})
                r = Room()
                while r.code in ROOMS:
                    r = Room()
                ROOMS[r.code] = r
            return self.js(200, {"room": r.code, "secret": r.secret, "relay": VERSION})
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
    srv = ThreadingHTTPServer(("0.0.0.0", port), H)
    srv.daemon_threads = True
    print(f"Iron Feud relay listening on port {port}")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
