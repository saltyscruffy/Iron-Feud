"""Build the browser version of Iron Feud (no Python needed by players).

  python build_web.py                 -> IronFeud.html, one file you can send to anyone
  python build_web.py --site site     -> a folder for a website (GitHub Pages): the same page, plus an
                                         app manifest, icons and an offline cache, so it installs like an app
Run it next to ironfeud.py and boot.js."""
import base64, json, os, sys, tempfile, shutil
HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(HERE, "ironfeud.py") if os.path.exists(os.path.join(HERE, "ironfeud.py")) else "ironfeud.py"
site = None
args = sys.argv[1:]
if "--site" in args:
    i = args.index("--site"); site = args[i + 1]; del args[i:i + 2]
OUT = args[0] if args else os.path.join(HERE, "IronFeud.html")
d = tempfile.mkdtemp()
shutil.copy(SRC, d)
sys.path.insert(0, d)
import ironfeud as I
I.web_boot()
page = I.web_request("GET", "/")[2]          # exactly the page the desktop server sends
boot = open(os.path.join(HERE, "boot.js")).read()
code = base64.b64encode(open(SRC, "rb").read()).decode()
assert "<head>" in page
icon = "data:image/png;base64," + I.ICON_PNG_B64
if site:   # a real web address: link the manifest and register the offline cache
    head = ('<link rel="manifest" href="manifest.webmanifest">\n<meta name="theme-color" content="#0e1218">\n'
            '<script>if("serviceWorker" in navigator&&(location.protocol=="https:"||location.hostname=="localhost"))navigator.serviceWorker.register("sw.js").catch(()=>{})</script>')
    page = page.replace('<link rel="manifest" href="/manifest.json">', head, 1).replace('href="/icon.png"', 'href="icon-192.png"')
else:
    page = page.replace('<link rel="manifest" href="/manifest.json">', "", 1).replace('href="/icon.png"', 'href="' + icon + '"')
page = page.replace("<head>", "<head>\n<script>\n" + boot + "\n</script>", 1)
page = page.replace("</body>", f'<script type="text/plain" id="ifsrc">{code}</script>\n</body>', 1)
if site:
    os.makedirs(site, exist_ok=True)
    open(os.path.join(site, "index.html"), "w").write(page)
    for sz in (192, 512):
        src = os.path.join(HERE, f"icon-{sz}.png")
        if os.path.exists(src):
            shutil.copy(src, site)
        else:
            open(os.path.join(site, f"icon-{sz}.png"), "wb").write(base64.b64decode(I.ICON_PNG_B64))
    json.dump({"name": "Iron Feud", "short_name": "Iron Feud", "start_url": "./", "scope": "./", "display": "fullscreen",
               "orientation": "any", "background_color": "#0e1218", "theme_color": "#0e1218",
               "description": "Eight civilizations. One island. No mercy.",
               "icons": [{"src": "icon-192.png", "sizes": "192x192", "type": "image/png", "purpose": "any maskable"},
                         {"src": "icon-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any maskable"}]},
              open(os.path.join(site, "manifest.webmanifest"), "w"), indent=1)
    ver = I.GAME_VERSION + "-" + str(abs(hash(page)) % 10**8)
    open(os.path.join(site, "sw.js"), "w").write(f"""// Iron Feud offline cache: the game page and the Python engine it downloads are kept after the first visit
const V='ironfeud-{ver}';
self.addEventListener('install',e=>{{self.skipWaiting();e.waitUntil(caches.open(V).then(c=>c.addAll(['./','index.html','manifest.webmanifest','icon-192.png','icon-512.png'])))}});
self.addEventListener('activate',e=>e.waitUntil(caches.keys().then(ks=>Promise.all(ks.filter(k=>k!==V).map(k=>caches.delete(k)))).then(()=>self.clients.claim())));
self.addEventListener('fetch',e=>{{const r=e.request;if(r.method!=='GET')return;const u=new URL(r.url);
 const engine=u.hostname=='cdn.jsdelivr.net'&&u.pathname.includes('/pyodide/');
 if(u.origin!==location.origin&&!engine)return;
 if(engine){{e.respondWith(caches.open(V).then(c=>c.match(r).then(hit=>hit||fetch(r).then(res=>{{if(res.ok)c.put(r,res.clone());return res}}))));return}}
 // the page itself: try the network first so updates arrive, fall back to the copy kept for offline play
 e.respondWith(fetch(r).then(res=>{{if(res.ok){{const cp=res.clone();caches.open(V).then(c=>c.put(r,cp))}}return res}}).catch(()=>caches.match(r).then(h=>h||caches.match('index.html'))))}});
""")
    print(site, "website ready:", sorted(os.listdir(site)))
else:
    open(OUT, "w").write(page)
    print(OUT, round(os.path.getsize(OUT) / 1e6, 2), "MB")
