import sys, asyncio, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import edge_tts
from pathlib import Path

SAMPLE_TEXT = "They were never supposed to survive this... Behind the scenes of Inception, Leonardo DiCaprio was hiding a SECRET that almost shut down the entire production."

VOICES = [
    ("en-US-GuyNeural", "Guy - enerjik"),
    ("en-US-EricNeural", "Eric - hype"),
    ("en-US-ChristopherNeural", "Christopher - su anki"),
    ("en-US-TonyNeural", "Tony - dramatik"),
    ("en-US-RogerNeural", "Roger - otoriter"),
    ("en-GB-RyanNeural", "Ryan - Ingiliz"),
    ("en-GB-ThomasNeural", "Thomas - Ingiliz otoriter"),
    ("en-US-JennyNeural", "Jenny - kadin, net"),
]

out = Path("data/tts_samples")
out.mkdir(parents=True, exist_ok=True)

async def generate(voice, label):
    path = out / f"{voice}.mp3"
    try:
        communicate = edge_tts.Communicate(SAMPLE_TEXT, voice, rate="+0%")
        await communicate.save(str(path))
        print(f"  OK: {label} -> {path.name}")
    except Exception as e:
        print(f"  FAIL: {label} - {e}")

async def main():
    print("Edge TTS ses karsilastirmasi\n")
    for voice, label in VOICES:
        await generate(voice, label)
    print(f"\n{out}/")

asyncio.run(main())
