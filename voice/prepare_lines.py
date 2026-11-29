"""Turns the captured lines (voice/lines_all.json, made by playing every lesson and chapter) into what the narrator
reads: ids that match the game's own voHash, and text cleaned up for speaking."""
import json, re

def vohash(t):   # the same FNV-1a as the game's voHash (over UTF-16 code units), in base 36
    h = 0x811c9dc5
    b = t.encode("utf-16-le")
    for i in range(0, len(b), 2):
        h ^= b[i] | (b[i + 1] << 8)
        h = (h * 0x01000193) & 0xffffffff
    s, d = "", "0123456789abcdefghijklmnopqrstuvwxyz"
    while True:
        s = d[h % 36] + s
        h //= 36
        if not h:
            return s

STORY = {   # story lines that name your people or ruler: read them without the names
    "Now {K} lands on a wild shore, with a handful of brave Ironlings and an old map.": "Now our people land on a wild shore... with a handful of brave Ironlings, and an old map.",
    "The Iron King has heard of {K}. His Horde is marching.": "The Iron King has heard of us. His Horde is marching.",
    "{H} lifts the Iron Crown, and the islands kneel - not in fear, but in peace.": "Our ruler lifts the Iron Crown... and the islands kneel. Not in fear... but in peace.",
    "Queen Aelith of the southern shore stands in his way - alone, and wary of {K}.": "Queen Aelith of the southern shore stands in his way... alone, and wary of us.",
    "Harald the Wanderer has sworn to stand with {K}. Aelith still hates us.": "Harald the Wanderer has sworn to stand with us. Aelith still hates us.",
    "{H} stands where every feud began - and, for the first time, nobody draws a sword.": "Our ruler stands where every feud began... and, for the first time, nobody draws a sword.",
    "General Shen of the Jade Empire landed his riders on our shore - more horses than {K} has ever seen.": "General Shen of the Jade Empire landed his riders on our shore... more horses than we have ever seen.",
    "Their leader, Archon Theron, trusts no crown - not the Empress, and not {K}.": "Their leader, Archon Theron, trusts no crown... not the Empress, and not us.",
    "Archon Theron and the League march beside {K}.": "Archon Theron and the League march beside us.",
    "{H} stands on the shore of the eastern sea - and for the first time, both shores are friends.": "Our ruler stands on the shore of the eastern sea... and for the first time, both shores are friends.",
}

def speakable(t):
    t = re.sub(r"[\U0001F000-\U0001FFFF☀-➿⬀-⯿️←-⇿▸▶◀↻✚★⭐]", " ", t)
    t = t.replace("{C}'s", "your capital's").replace("{C}, your capital", "your capital").replace("{C}", "your capital")
    t = t.replace("{N} is your named Hero", "This is your named Hero").replace("{N}", "your Hero")
    t = re.sub(r"^\s*Defeat\s+(?=[A-Z])", "Defeat. ", t)   # the heading, then a pause
    t = t.replace("THE END", "The end")
    for r, w in (("V", "Five"), ("IV", "Four"), ("III", "Three"), ("II", "Two"), ("I", "One")):
        t = re.sub(r"\b(Chapter|Book) " + r + r"\b", r"\1 " + w, t)
    t = re.sub(r"\+(\d)", r"plus \1", t)
    t = re.sub(r"\bx(\d+(?:\.\d+)?)", r"times \1", t)
    t = re.sub(r"(\d+)/(\d+)", r"\1 of \2", t)
    t = t.replace(" - ", "... ").replace("…", "...")
    return re.sub(r"\s+", " ", t).strip()

rows = json.load(open("voice/lines_all.json", encoding="utf-8"))
out = []
for r in rows:
    text = r["text"]
    if r["kind"] == "lesson":   # lines naming the capital or Hero are keyed by a placeholder, so any civilization hears them
        for real, tok in (("Roma", "{C}"), ("Scipio", "{N}")):
            text = text.replace(real, tok)
    say = STORY.get(text) or speakable(text)
    out.append({"id": vohash(text), "kind": r["kind"], "text": text, "say": say,
                "speed": 0.8 if r["kind"] == "story" else 0.86})
json.dump(out, open("voice/lines_say.json", "w", encoding="utf-8"), indent=1, ensure_ascii=False)
print(len(out), "lines;", sum(len(o["say"]) for o in out), "characters to read")
