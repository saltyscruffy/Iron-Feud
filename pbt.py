"""Play-by-turns games for the Iron Feud relay.

The relay itself runs these games with the normal game engine (ironfeud.py), so nobody's PC has to stay on.
Players take their turns whenever they like; the next player is told it's their go by a browser notification
and, if the game has one, a message in a Discord channel.

Games are kept in the same private GitHub repository as the friends league (LEAGUE_REPO / LEAGUE_TOKEN), as
small gzipped files in pbt/. Without that the games still work, but are forgotten when the relay restarts.
Standard library only, like the relay.
"""
import base64
import gzip
import hashlib
import hmac
import io
import json
import os
import re
import secrets
import threading
import time
import urllib.error
import urllib.request
from email.message import Message
from urllib.parse import urlparse

E = None              # the game engine, loaded on first use
LOCK = threading.RLock()
GAMES = {}            # id -> Entry (games in memory)
INDEX = {}            # id -> short summary of every game (kept in pbt/index.json)
SHAS = {}             # path in the repo -> sha of the stored file
MAX_LOADED = 24
MAX_GAMES = 400
TURN_HOURS = (0, 24, 48, 72)
ID_RE = re.compile(r"^[a-z0-9]{10}$")
REPO = os.environ.get("LEAGUE_REPO", "").strip()
TOKEN = os.environ.get("LEAGUE_TOKEN", "").strip()
API = os.environ.get("FEEDBACK_API", "https://api.github.com").rstrip("/")
BASE = os.environ.get("PUBLIC_URL", "").rstrip("/")     # e.g. https://ironfeud-relay.onrender.com (found from requests if unset)
VAPID = {}            # the relay's own key for browser notifications: d (private), pub (65 bytes, base64url)


def engine():
    global E
    if E is None:
        import ironfeud as eng
        if not eng.SITE_URL:   # the source on the relay isn't stamped by the build: point narration and updates at the website
            eng.SITE_URL = (os.environ.get("SITE_URL") or "https://saltyscruffy.github.io/Iron-Feud").rstrip("/") + "/"
        E = eng
    return E


def saved():
    return bool(REPO and TOKEN)


# ---------------------------------------------------------------- storage in the private repository
def _gh(method, path, data=None, raw=False):
    rq = urllib.request.Request(f"{API}/repos/{REPO}/contents/{path}", method=method,
                                data=json.dumps(data).encode() if data is not None else None, headers={
                                    "Authorization": f"Bearer {TOKEN}", "X-GitHub-Api-Version": "2022-11-28",
                                    "Accept": "application/vnd.github.raw" if raw else "application/vnd.github+json",
                                    "User-Agent": "IronFeudRelay", "Content-Type": "application/json"})
    with urllib.request.urlopen(rq, timeout=25) as r:
        body = r.read()
        return body if raw else json.loads(body or b"{}")


def store_get(path):
    """The stored bytes, or None."""
    if not saved():
        return None
    try:
        meta = _gh("GET", path)
        SHAS[path] = meta.get("sha")
        if meta.get("content"):
            return base64.b64decode(meta["content"])
        return _gh("GET", path, raw=True)   # big files come raw
    except urllib.error.HTTPError as e:
        if e.code != 404:
            print("pbt: couldn't read", path, e)
        return None
    except Exception as e:
        print("pbt: couldn't read", path, e)
        return None


def store_put(path, data, note="Play-by-turns"):
    if not saved():
        return False
    for _ in range(3):
        req = {"message": note, "content": base64.b64encode(data).decode()}
        if SHAS.get(path):
            req["sha"] = SHAS[path]
        try:
            d = _gh("PUT", path, req)
            SHAS[path] = (d.get("content") or {}).get("sha")
            return True
        except urllib.error.HTTPError as e:
            if e.code in (409, 422):   # our sha is old: fetch the current one and try again
                try:
                    SHAS[path] = _gh("GET", path).get("sha")
                except Exception:
                    SHAS[path] = None
                continue
            print("pbt: couldn't save", path, e)
            return False
        except Exception as e:
            print("pbt: couldn't save", path, e)
            time.sleep(2)
    return False


def save_index():
    with LOCK:
        data = json.dumps(INDEX, ensure_ascii=False).encode()
    threading.Thread(target=store_put, args=("pbt/index.json", data, "Play-by-turns index"), daemon=True).start()


def load_all():
    """At start-up: the list of games and the notification key."""
    raw = store_get("pbt/index.json")
    if raw:
        try:
            INDEX.update(json.loads(raw))
        except ValueError:
            pass
    raw = store_get("pbt/vapid.json")
    if raw:
        try:
            VAPID.update(json.loads(raw))
        except ValueError:
            pass
    if not VAPID.get("d"):
        d = secrets.randbelow(_N - 1) + 1
        VAPID.update(d=d, pub=_b64u(_point_bytes(_mul(d, _G))))
        if saved():
            store_put("pbt/vapid.json", json.dumps(VAPID).encode(), "Play-by-turns notification key")
    print(f"pbt: {len(INDEX)} play-by-turns games" + ("" if saved() else " (kept in memory only: set LEAGUE_REPO and LEAGUE_TOKEN to keep them)"))


# ---------------------------------------------------------------- browser notifications (Web Push with a VAPID key, no payload)
# ECDSA on the P-256 curve, written out because the relay has no libraries. Signing happens once per notification.
_P = 0xffffffff00000001000000000000000000000000ffffffffffffffffffffffff
_A = _P - 3
_N = 0xffffffff00000000ffffffffffffffffbce6faada7179e84f3b9cac2fc632551
_G = (0x6b17d1f2e12c4247f8bce6e563a440f277037d812deb33a0f4a13945d898c296,
      0x4fe342e2fe1a7f9b8ee7eb4a7c0f9e162bce33576b315ececbb6406837bf51f5)


def _add(p, q):
    if p is None:
        return q
    if q is None:
        return p
    if p[0] == q[0] and (p[1] + q[1]) % _P == 0:
        return None
    if p == q:
        lam = (3 * p[0] * p[0] + _A) * pow(2 * p[1], -1, _P) % _P
    else:
        lam = (q[1] - p[1]) * pow(q[0] - p[0], -1, _P) % _P
    x = (lam * lam - p[0] - q[0]) % _P
    return (x, (lam * (p[0] - x) - p[1]) % _P)


def _mul(k, p):
    r = None
    while k:
        if k & 1:
            r = _add(r, p)
        p = _add(p, p)
        k >>= 1
    return r


def _point_bytes(p):
    return b"\x04" + p[0].to_bytes(32, "big") + p[1].to_bytes(32, "big")


def _b64u(b):
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def _sign(msg, d):
    """ES256 signature (r || s) of msg, with a deterministic nonce (RFC 6979 style, HMAC-SHA256)."""
    h = int.from_bytes(hashlib.sha256(msg).digest(), "big")
    x = d.to_bytes(32, "big")
    hb = (h % _N).to_bytes(32, "big")
    V, K = b"\x01" * 32, b"\x00" * 32
    K = hmac.new(K, V + b"\x00" + x + hb, hashlib.sha256).digest()
    V = hmac.new(K, V, hashlib.sha256).digest()
    K = hmac.new(K, V + b"\x01" + x + hb, hashlib.sha256).digest()
    V = hmac.new(K, V, hashlib.sha256).digest()
    while True:
        V = hmac.new(K, V, hashlib.sha256).digest()
        k = int.from_bytes(V, "big")
        if 1 <= k < _N:
            r = _mul(k, _G)[0] % _N
            s = pow(k, -1, _N) * (h + r * d) % _N
            if r and s:
                return r.to_bytes(32, "big") + s.to_bytes(32, "big")
        K = hmac.new(K, V + b"\x00", hashlib.sha256).digest()
        V = hmac.new(K, V, hashlib.sha256).digest()


def push(endpoint):
    """Wake a browser's notification subscription. Returns False when the subscription is gone for good."""
    u = urlparse(endpoint)
    if u.scheme != "https" or not u.netloc:
        return False
    head = _b64u(json.dumps({"typ": "JWT", "alg": "ES256"}).encode())
    body = _b64u(json.dumps({"aud": f"{u.scheme}://{u.netloc}", "exp": int(time.time()) + 12 * 3600,
                             "sub": "https://github.com/saltyscruffy/Iron-Feud"}).encode())
    jwt = f"{head}.{body}." + _b64u(_sign(f"{head}.{body}".encode(), VAPID["d"]))
    rq = urllib.request.Request(endpoint, data=b"", method="POST", headers={
        "Authorization": f"vapid t={jwt}, k={VAPID['pub']}", "TTL": "86400", "Urgency": "high", "Content-Length": "0"})
    try:
        with urllib.request.urlopen(rq, timeout=15):
            return True
    except urllib.error.HTTPError as e:
        return e.code not in (404, 410)
    except Exception:
        return True


def discord(url, text):
    if not url:
        return
    try:
        rq = urllib.request.Request(url, data=json.dumps({"content": text[:1900]}).encode(), method="POST",
                                    headers={"Content-Type": "application/json", "User-Agent": "IronFeudRelay"})
        urllib.request.urlopen(rq, timeout=15).read()
    except Exception as e:
        print("pbt: discord message failed:", str(e)[:120])


# ---------------------------------------------------------------- one game
class Entry:
    def __init__(self, gid, runner, meta):
        self.id, self.runner, self.meta = gid, runner, meta
        self.handler = engine().make_handler(runner)
        self.dirty = False
        self.used = time.time()
        self.lock = threading.RLock()


def _runner(game, cfg):
    E = engine()
    r = E.Runner.__new__(E.Runner)
    r.config_path, r.cfg, r.seed = None, cfg, game.seed
    r.lock = threading.RLock()
    r.game = game
    r.paused, r.step_once, r.delay = False, False, 0.0
    r.logfile = os.devnull
    r.access_code = secrets.token_urlsafe(12)
    r.lan_url = r.lan_base = r.port = None
    r.online = {"state": "off"}
    r._online_stop = r._league = None
    r.seats, r.chat, r.chat_n, r._logged = {}, [], 0, 0
    r.snapshot = None
    r.notice = ""
    return r


def humans(g):
    return [k["idx"] for k in g.kingdoms if k["cfg"].get("provider") == "human"]


def advance(ent):
    """Run the game on until a person has to move (or it ends). Returns the seat whose turn it now is, or None."""
    E = engine()
    R, P = ent.runner, ent.meta["turn"]
    g = R.game
    for _ in range(400):   # whole days of computer kingdoms, at most
        if g.over:
            g.waiting_for = None
            return None
        if not P.get("started"):
            g.start_day()
            order = [k["idx"] for k in g.kingdoms]
            g.rng.shuffle(order)
            P.update(order=order, pos=0, started=True)
        order = P["order"]
        while P["pos"] < len(order):
            i = order[P["pos"]]
            k = g.kingdoms[i]
            if k["cfg"].get("provider") == "human" and k["alive"]:
                g._update_knowledge(k)
                k["turn_inbox"] = k["inbox"][-10:]
                k["inbox"] = []
                g.human_done.clear()
                g.waiting_for = g.last_human = i
                g.turn_deadline = None
                P["since"] = time.time()
                return i
            P["pos"] += 1
        for i in order:   # then the computer kingdoms, as in the web version
            if g.kingdoms[i]["cfg"].get("provider") == "human" or not g.kingdoms[i]["alive"]:
                continue
            plan = E.barbarian_orders(g, i) if g.is_barb(i) else E.bot_orders(g, i)
            E.apply_orders(g, i, plan)
            g.towers_fire(i)
            for kk in g.kingdoms:
                if kk["alive"]:
                    g._update_knowledge(kk)
            if sum(1 for kk in g.kingdoms if kk["alive"]) <= 1:
                break
        g.end_check()
        P["started"] = False
    return g.waiting_for


def finish_turn(ent):
    """The person whose turn it was pressed End turn (or ran out of time)."""
    R, P = ent.runner, ent.meta["turn"]
    g = R.game
    i = g.waiting_for
    if i is None:
        return
    g.waiting_for = None
    g.towers_fire(i)
    for kk in g.kingdoms:
        if kk["alive"]:
            g._update_knowledge(kk)
    P["pos"] = P.get("pos", 0) + 1


def summary(ent):
    g, m = ent.runner.game, ent.meta
    seats = []
    for i in humans(g):
        v = ent.runner.seats.get(i)
        seats.append(dict(idx=i, kingdom=g.kingdoms[i]["name"], color=g.kingdoms[i]["color"], player=v["player"] if v else None,
                          pid=hashlib.sha256((v or {}).get("pid", "").encode()).hexdigest()[:16] if v else None))
    return dict(id=ent.id, title=m["title"], code=m["code"], day=g.day, over=bool(g.over), winner=g.winner,
                waiting=g.waiting_for, seats=seats, updated=int(time.time()), created=m.get("created"))


def persist(ent, now=False):
    """Write the game to the repository (in the background) and refresh the index."""
    with ent.lock:
        R = ent.runner
        blob = gzip.compress(json.dumps(dict(save=R.game.to_save(), meta=ent.meta, seats=R.seats, chat=R.chat[-80:],
                                             chat_n=R.chat_n, waiting=R.game.waiting_for, code=R.access_code)).encode())
        ent.dirty = False
    with LOCK:
        INDEX[ent.id] = summary(ent)
    if saved():
        t = threading.Thread(target=store_put, args=(f"pbt/{ent.id}.json.gz", blob, f"Game {ent.id} day {ent.runner.game.day}"), daemon=True)
        t.start()
        if now:
            t.join(30)
    save_index()


def load(gid):
    """The game, from memory or the repository."""
    with LOCK:
        ent = GAMES.get(gid)
    if ent:
        ent.used = time.time()
        return ent
    if not ID_RE.match(gid or "") or gid not in INDEX:
        return None
    raw = store_get(f"pbt/{gid}.json.gz")
    if not raw:
        return None
    E = engine()
    d = json.loads(gzip.decompress(raw))
    g = E.Game.from_save(d["save"])
    R = _runner(g, g.cfg)
    R.access_code = d.get("code") or R.access_code
    R.seats = {int(k): v for k, v in (d.get("seats") or {}).items()}
    R.chat, R.chat_n = d.get("chat") or [], d.get("chat_n") or 0
    ent = Entry(gid, R, d["meta"])
    w = d.get("waiting")
    if w is not None and not g.over:   # pick up the turn where it was
        g.human_done.clear()
        g.waiting_for = g.last_human = w
    with LOCK:
        GAMES[gid] = ent
        if len(GAMES) > MAX_LOADED:   # forget the longest-unused game (it's saved)
            old = min((e for e in GAMES.values() if not e.dirty), key=lambda e: e.used, default=None)
            if old:
                GAMES.pop(old.id, None)
    return ent


def notify(ent, seat):
    """Tell the player whose turn it now is."""
    if seat is None:
        g = ent.runner.game
        if g.over:
            w = g.kingdoms[g.winner]["name"] if g.winner is not None else "nobody"
            threading.Thread(target=discord, args=(ent.meta.get("discord"), f"🏁 **{ent.meta['title']}** is over - {w} won on day {g.day}."), daemon=True).start()
        return
    g = ent.runner.game
    v = ent.runner.seats.get(seat) or {}
    who = v.get("player") or g.kingdoms[seat]["name"]
    link = f"{BASE}/p/{ent.id}/" if BASE else ""
    msg = f"⚔ It's **{who}**'s turn in **{ent.meta['title']}** (day {g.day})." + (f" {link}" if link else "")

    def go():
        discord(ent.meta.get("discord"), msg)
        subs = ent.meta.setdefault("push", {}).get(str(seat)) or []
        keep = [s for s in subs if push(s)]
        if len(keep) != len(subs):
            ent.meta["push"][str(seat)] = keep
    threading.Thread(target=go, daemon=True).start()


# ---------------------------------------------------------------- the API the relay routes to
def new_game(d):
    """{pid, name, title, civ, color, humans, bots, world, size, difficulty, personas, turn_hours, discord} -> id, token."""
    E = engine()
    if len(INDEX) >= MAX_GAMES:
        return {"ok": False, "error": "This relay is full of games - finish or delete some first."}
    pid = str(d.get("pid") or "")
    if not 16 <= len(pid) <= 64:
        return {"ok": False, "error": "bad player id"}
    name = " ".join(str(d.get("name") or "").split())[:20] or "Player 1"
    try:
        nh = max(2, min(6, int(d.get("humans") or 2)))
        nb = max(0, min(4, int(d.get("bots") or 0)))
    except (TypeError, ValueError):
        return {"ok": False, "error": "bad numbers"}
    hook = str(d.get("discord") or "").strip()
    if hook and not re.match(r"^https://(discord\.com|discordapp\.com|ptb\.discord\.com|canary\.discord\.com)/api/webhooks/\d+/[\w-]+$", hook):
        return {"ok": False, "error": "That doesn't look like a Discord webhook link (Server settings → Integrations → Webhooks → Copy webhook URL)."}
    civ = d.get("civ") if d.get("civ") in E.CIV_ORDER else E.CIV_ORDER[0]
    pool = [c for c in E.CIV_ORDER if c != civ]
    import random
    random.shuffle(pool)
    civs = [civ] + pool[:nh + nb - 1]
    ks = []
    for n, c in enumerate(civs):
        C = E.CIVS[c]
        k = dict(name=C["leader"], civ=c, color=C["color"], provider="human" if n < nh else "bot", model="", base_url="", api_key_env="")
        if n == 0 and re.fullmatch(r"#[0-9a-fA-F]{6}", str(d.get("color") or "")):
            k["color"] = d["color"]
        ks.append(k)
    size = {"small": (16, 8), "medium": (24, 14), "large": (32, 22)}.get(d.get("size"), (24, 14))
    world = d.get("world") if d.get("world") in ("continent", "isles", "highlands", "delta", "frozen", "king_hill", "pangaea") else "continent"
    cfg = dict(E.DEFAULT_CONFIG)
    cfg.update(map_type=world, map_size=size[0], villages=size[1], max_days=150, kingdoms=ks, mode="standard",
               difficulty=d.get("difficulty") if d.get("difficulty") in E.DIFFICULTIES else "normal",
               personas=d.get("personas") or "mixed", seed=0, turn_delay_seconds=0, win_domination=world != "isles",
               win_wonder=world not in ("isles", "king_hill"), domination_share=60, domination_days=10, wonder_cost=350, wonder_days=20)
    try:
        cfg = E.clean_config(cfg)
    except ValueError as e:
        return {"ok": False, "error": str(e)}
    gid = "".join(secrets.choice("abcdefghijkmnpqrstuvwxyz23456789") for _ in range(10))
    code = "".join(secrets.choice("ABCDEFGHJKLMNPQRSTUVWXYZ23456789") for _ in range(6))
    g = E.Game(cfg, None)
    R = _runner(g, cfg)
    th = int(d.get("turn_hours") or 0)
    meta = dict(title=re.sub(r"[^\w '!?.,&-]", "", str(d.get("title") or "")).strip()[:40] or f"{name}'s game",
                code=code, created=int(time.time()), turn_hours=th if th in TURN_HOURS else 0, discord=hook, turn={}, push={},
                owner=hashlib.sha256(pid.encode()).hexdigest()[:16])
    ent = Entry(gid, R, meta)
    tok = secrets.token_urlsafe(16)
    R.seats[0] = dict(player=name, token=tok, seen=time.time(), pid=pid)
    with ent.lock:
        seat = advance(ent)
    with LOCK:
        GAMES[gid] = ent
    persist(ent, now=True)
    notify(ent, seat) if seat not in (None, 0) else None
    return {"ok": True, "id": gid, "code": code, "token": tok, "seat": 0, "saved": saved()}


def join_game(d):
    code = str(d.get("code") or "").strip().upper()
    pid = str(d.get("pid") or "")
    if not 16 <= len(pid) <= 64:
        return {"ok": False, "error": "bad player id"}
    with LOCK:
        gid = next((k for k, v in INDEX.items() if v.get("code") == code), None)
    ent = load(gid) if gid else None
    if not ent:
        return {"ok": False, "error": "No game has that code."}
    name = " ".join(str(d.get("name") or "").split())[:20] or "Player"
    with ent.lock:
        R = ent.runner
        g = R.game
        mine = next((i for i, v in R.seats.items() if v.get("pid") == pid), None)
        if mine is not None:
            return {"ok": True, "id": gid, "token": R.seats[mine]["token"], "seat": mine, "again": True}
        free = [i for i in humans(g) if i not in R.seats and g.kingdoms[i]["alive"]]
        if not free:
            return {"ok": False, "error": "That game is full."}
        i = free[0]
        tok = secrets.token_urlsafe(16)
        R.seats[i] = dict(player=name, token=tok, seen=time.time(), pid=pid)
        ent.dirty = True
    persist(ent)
    if ent.runner.game.waiting_for == i:
        notify(ent, i)
    return {"ok": True, "id": gid, "token": tok, "seat": i}


def my_games(pid):
    h = hashlib.sha256(str(pid).encode()).hexdigest()[:16]
    out = []
    with LOCK:
        items = list(INDEX.values())
    for s in items:
        me = next((x for x in s.get("seats", []) if x.get("pid") == h), None)
        if not me:
            continue
        w = next((x for x in s["seats"] if x["idx"] == s.get("waiting")), None)
        out.append(dict(id=s["id"], title=s["title"], code=s["code"], day=s["day"], over=s["over"], seat=me["idx"],
                        your_turn=s.get("waiting") == me["idx"] and not s["over"],
                        waiting_for=(w or {}).get("player") or (w or {}).get("kingdom"),
                        players=[x.get("player") or "(free seat)" for x in s["seats"]], updated=s.get("updated")))
    out.sort(key=lambda x: (not x["your_turn"], x["over"], -(x["updated"] or 0)))
    return out


def open_link(gid, pid):
    """/pbt/open: from a player's own list straight into the game, with their seat's token."""
    ent = load(gid) if ID_RE.match(gid or "") else None
    if not ent:
        return None
    tok = token_of(ent, pid)
    return f"/p/{gid}/?tok={tok}" if tok else None


def token_of(ent, pid):
    v = next((v for v in ent.runner.seats.values() if v.get("pid") == pid), None)
    return v["token"] if v else None


def subscribe(gid, d):
    ent = load(gid)
    if not ent:
        return {"ok": False}
    sub = d.get("subscription") or {}
    ep = str(sub.get("endpoint") or "")
    tok = str(d.get("token") or "")
    with ent.lock:
        seat = next((i for i, v in ent.runner.seats.items() if v["token"] == tok), None)
        if seat is None or not ep.startswith("https://"):
            return {"ok": False, "error": "not your game"}
        lst = ent.meta.setdefault("push", {}).setdefault(str(seat), [])
        if ep not in lst:
            lst.append(ep)
            del lst[:-4]
        ent.dirty = True
    persist(ent)
    return {"ok": True}


def request(gid, method, path, query, body, headers):
    """A game page's own request (/state, /act, /endturn, /talk...), answered by the engine's handler as a friend's device."""
    ent = load(gid)
    if not ent:
        return 404, "application/json", json.dumps({"ok": False, "error": "That game doesn't exist (or was deleted)."}).encode()
    with ent.lock:
        R = ent.runner
        h = ent.handler.__new__(ent.handler)
        hd = Message()
        hd["Content-Length"] = str(len(body))
        hd["Content-Type"] = "application/json"
        hd["X-IronFeud-Relay"] = "1"
        hd["Cookie"] = f"bw_code={R.access_code}"   # the relay vouches for the request; seat tokens say who it is
        h.headers, h.rfile, h.wfile = hd, io.BytesIO(body), io.BytesIO()
        h.path, h.command, h.request_version = (f"{path}?{query}" if query and method == "GET" else path), method, "HTTP/1.1"
        h.requestline = f"{method} {path} HTTP/1.1"
        h.client_address, h.server, h.close_connection = ("10.9.9.9", 0), None, True
        if method == "POST" and path not in engine().REMOTE_POST:
            return 403, "application/json", b'{"ok":false,"error":"Not in a play-by-turns game."}'
        if method == "POST" and path == "/claim":
            return 403, "application/json", b'{"ok":false,"error":"Join with the game code instead."}'
        before = R.game.waiting_for
        try:
            (h.do_POST if method == "POST" else h.do_GET)()
        except Exception as e:
            print("pbt: request failed", path, e)
            return 500, "text/plain", b"error"
        out = h.wfile.getvalue()
        seat = None
        changed = method == "POST"
        if method == "POST" and path == "/endturn" and R.game.human_done.is_set() and before is not None and R.game.waiting_for == before:
            finish_turn(ent)
            seat = advance(ent)
        ent.dirty = ent.dirty or changed
    if seat is not None or (method == "POST" and path == "/endturn"):
        persist(ent)
        notify(ent, seat)
    head, _, payload = out.partition(b"\r\n\r\n")
    lines = head.decode("latin-1").split("\r\n")
    status = int(lines[0].split()[1]) if lines and len(lines[0].split()) > 1 else 200
    ctype = next((l.split(":", 1)[1].strip() for l in lines[1:] if l.lower().startswith("content-type:")), "text/plain")
    return status, ctype, payload


def sweeper():
    """Every minute: save games with unsaved moves, and end turns that ran past the game's time limit."""
    while True:
        time.sleep(60)
        try:
            sweep_once()
        except Exception as e:
            print("pbt: sweep failed", e)


def sweep_once():
    if True:
        with LOCK:
            ents = list(GAMES.values())
        for ent in ents:
            seat = None
            with ent.lock:
                g, m = ent.runner.game, ent.meta
                lim = m.get("turn_hours") or 0
                if lim and g.waiting_for is not None and not g.over and time.time() - m["turn"].get("since", time.time()) > lim * 3600:
                    k = g.kingdoms[g.waiting_for]
                    g.log(f"⏱ {k['name']} took longer than {lim} hours - the turn passes on.", range(len(g.kingdoms)))
                    g.human_done.set()
                    finish_turn(ent)
                    seat = advance(ent)
                    ent.dirty = True
                dirty = ent.dirty
            if dirty:
                persist(ent)
                if seat is not None or g.over:
                    notify(ent, seat)


def start():
    threading.Thread(target=lambda: (load_all(), sweeper()), daemon=True).start()


SW_JS = b"""// Iron Feud: tells you when it's your turn in a play-by-turns game
self.addEventListener('install',e=>self.skipWaiting());
self.addEventListener('activate',e=>e.waitUntil(self.clients.claim()));
self.addEventListener('push',e=>e.waitUntil(self.registration.showNotification('Iron Feud',{body:"It's your turn!",tag:'ironfeud-turn',renotify:true,icon:'/pbt/icon.png'})));
self.addEventListener('notificationclick',e=>{e.notification.close();e.waitUntil((async()=>{
 const cs=await self.clients.matchAll({type:'window',includeUncontrolled:true});for(const c of cs){if(c.url.includes('/p/')){c.focus();return}}
 let u='/';try{const r=await caches.match('/__ironfeud_last');if(r)u=await r.text()}catch(x){}return self.clients.openWindow(u)})())});
"""


HOME_HTML = """<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Iron Feud - play-by-turns games</title><link rel="icon" href="/pbt/icon.png">
<style>body{margin:0;font:16px/1.5 system-ui,sans-serif;color:#e8e2d0;background:#0d1014}main{max-width:560px;margin:0 auto;padding:28px 16px 60px}
h1{font:800 28px Georgia,serif;color:#e8c77a;margin:0 0 6px}h2{font-size:17px;color:#e8c77a;margin:24px 0 8px}.muted{color:#9aa3b2;font-size:14px}
input{font:inherit;padding:9px 10px;border-radius:8px;border:1px solid #3b4656;background:#161b22;color:#e8e2d0;width:100%;box-sizing:border-box;margin:4px 0 10px}
button{font:inherit;font-weight:700;padding:10px 16px;border-radius:9px;border:1px solid #f0c96f;background:linear-gradient(180deg,#d9a441,#8d6320);color:#fff;cursor:pointer}
.g{display:flex;justify-content:space-between;align-items:center;gap:10px;padding:10px 12px;border:1px solid #2a3340;border-radius:10px;margin:6px 0;background:#141a22}
.g.t{border-color:#e8c547;background:#2a2412}.bad{color:#f87171}a{color:#e2b65a}</style>
<main><h1>Iron Feud</h1><div class="muted">Play-by-turns games: everyone takes their turn whenever suits them.</div>
<h2>Join a game</h2><label class="muted">Your name</label><input id="nm" maxlength="20" placeholder="What your friends call you">
<label class="muted">Game code</label><input id="cd" maxlength="6" style="text-transform:uppercase;letter-spacing:3px" placeholder="ABC123">
<button onclick="join()">Join</button> <span id="msg" class="muted"></span>
<h2>Your games on this device</h2><div id="list" class="muted">Loading...</div>
<p class="muted" style="margin-top:30px">Want the full game? <a href="https://saltyscruffy.github.io/Iron-Feud/downloads.html">Download Iron Feud</a></p></main>
<script>
const pid=(()=>{let id='';try{id=localStorage.getItem('ironfeud.leagueId')||''}catch(e){}if(id.length<16){const a=new Uint8Array(18);crypto.getRandomValues(a);id=[...a].map(b=>b.toString(36).padStart(2,'0')).join('').slice(0,30);try{localStorage.setItem('ironfeud.leagueId',id)}catch(e){}}return id})();
const q=new URLSearchParams(location.search);document.getElementById('cd').value=(q.get('code')||'').toUpperCase();
try{document.getElementById('nm').value=JSON.parse(localStorage.getItem('ironfeud.mp')||'{}').name||''}catch(e){}
const esc=s=>String(s).replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
async function join(){const name=document.getElementById('nm').value.trim(),code=document.getElementById('cd').value.trim().toUpperCase(),m=document.getElementById('msg');
 if(!name||code.length<6){m.innerHTML='<span class="bad">Type your name and the 6-letter code.</span>';return}m.textContent='Joining...';
 try{const o=JSON.parse(localStorage.getItem('ironfeud.mp')||'{}');o.name=name;localStorage.setItem('ironfeud.mp',JSON.stringify(o))}catch(e){}
 const d=await(await fetch('/pbt/join',{method:'POST',body:JSON.stringify({code,pid,name})})).json();
 if(!d.ok){m.innerHTML='<span class="bad">'+esc(d.error||'Could not join')+'</span>';return}location.href='/p/'+d.id+'/?tok='+d.token}
(async()=>{const d=await(await fetch('/pbt/mine?pid='+pid)).json(),L=document.getElementById('list');
 L.innerHTML=d.games.length?d.games.map(g=>`<div class="g ${g.your_turn?'t':''}"><div><b>${esc(g.title)}</b><div class="muted">Day ${g.day} · ${g.over?'finished':g.your_turn?'<b style="color:#e8c547">your turn!</b>':'waiting for '+esc(g.waiting_for||'...')}</div></div><button onclick="location.href='/pbt/open?id=${g.id}&pid='+pid">Open</button></div>`).join(''):'None yet.'})();
</script></html>"""
