"""Records the intro narration with Kokoro (an open-source, natural-sounding voice model).

  python voice/make_kokoro.py samples bm_george,bm_lewis,...   -> voice/samples/<voice>.mp3 (a few lines each, to choose from)
  python voice/make_kokoro.py pack bm_george                   -> voice/narration.json (every line, built into the game)
"""
import base64, json, os, subprocess, sys
import numpy as np, soundfile as sf
from kokoro import KPipeline

mode, voices = sys.argv[1], sys.argv[2].split(",")
speed = float(os.environ.get("SPEED", "0.9"))
lines = json.load(open("voice/lines.json", encoding="utf-8"))
pipes = {}


def say(text, voice, out_wav):
    lang = voice[0]   # b = British English, a = American
    if lang not in pipes:
        pipes[lang] = KPipeline(lang_code=lang)
    parts = [a for _, _, a in pipes[lang](text, voice=voice, speed=speed)]
    audio = np.concatenate([np.asarray(p) for p in parts]) if parts else np.zeros(2400)
    sf.write(out_wav, audio, 24000)


def mp3(wav, out, rate="48k"):
    # just a touch of hall and level it out - the voice itself is left natural
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", wav, "-af",
                    "aecho=0.85:0.5:45|90:0.07|0.035,loudnorm=I=-16:TP=-1.5", "-ac", "1", "-ar", "24000", "-b:a", rate, out], check=True)


if mode == "samples":
    os.makedirs("voice/samples", exist_ok=True)
    pick = [lines[0], lines[1], lines[4], lines[6], lines[7]]
    for v in voices:
        wavs = []
        for n, ln in enumerate(pick):
            w = f"voice/samples/{v}_{n}.wav"
            say(ln["say"], v, w)
            wavs.append(w)
        # join with short pauses
        joined = np.concatenate([np.concatenate([sf.read(w)[0], np.zeros(int(24000 * .7))]) for w in wavs])
        sf.write(f"voice/samples/{v}.wav", joined, 24000)
        mp3(f"voice/samples/{v}.wav", f"voice/samples/{v}.mp3", "64k")
        print("sample", v, os.path.getsize(f"voice/samples/{v}.mp3") // 1024, "KB")
else:
    v = voices[0]
    os.makedirs("voice/out", exist_ok=True)
    pack = {}
    for n, ln in enumerate(lines):
        w, m = f"voice/out/{n}.wav", f"voice/out/{n}.mp3"
        say(ln["say"], v, w)
        mp3(w, m)
        pack[ln["key"]] = base64.b64encode(open(m, "rb").read()).decode()
        print(f"{n}: {ln['say']} ({os.path.getsize(m) // 1024} KB)")
    json.dump({"voice": "kokoro:" + v, "clips": pack}, open("voice/narration.json", "w"), separators=(",", ":"), ensure_ascii=False)
    print("narration.json", os.path.getsize("voice/narration.json") // 1024, "KB")
