"""Records the intro narration with Piper (an open-source, offline text-to-speech voice) and packs it
into voice/narration.json, which stamp.py builds into the game. Run by the "Record the narration" workflow."""
import base64, json, os, subprocess, sys, wave

VOICE = os.environ.get("VOICE", "en_GB-alan-medium")
model = sys.argv[1]   # path to the .onnx voice
from piper import PiperVoice   # pip install piper-tts

v = PiperVoice.load(model)
lines = json.load(open("voice/lines.json", encoding="utf-8"))
pack = {}
os.makedirs("voice/out", exist_ok=True)
for n, ln in enumerate(lines):
    wav = f"voice/out/{n}.wav"
    with wave.open(wav, "wb") as w:
        try:
            from piper import SynthesisConfig   # newer piper-tts
            v.synthesize_wav(ln["say"], w, syn_config=SynthesisConfig(length_scale=1.18, noise_scale=0.55))
        except ImportError:
            v.synthesize(ln["say"], w, length_scale=1.18)
    mp3 = f"voice/out/{n}.mp3"
    # a little deeper and warmer, a touch of hall echo, then small mono MP3s
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", wav, "-af",
                    "asetrate=22050*0.93,aresample=22050,atempo=1.04,bass=g=4:f=140,aecho=0.8:0.6:60|120:0.18|0.1,loudnorm=I=-16:TP=-1.5",
                    "-ac", "1", "-ar", "22050", "-b:a", "40k", mp3], check=True)
    pack[ln["key"]] = base64.b64encode(open(mp3, "rb").read()).decode()
    print(f"{n}: {ln['say']}  ({os.path.getsize(mp3)//1024} KB)")
json.dump({"voice": VOICE, "clips": pack}, open("voice/narration.json", "w"), separators=(",", ":"), ensure_ascii=False)
print("narration.json", os.path.getsize("voice/narration.json") // 1024, "KB")
