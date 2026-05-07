import sys, asyncio, os, time
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
from config.settings import settings
from openai import AsyncOpenAI

api_key = settings.opencode_go_api_key
if api_key.startswith("opencode-go-"):
    api_key = api_key[len("opencode-go-"):]

SYS = "You are an elite YouTube Shorts scriptwriter. Output ONLY narration text — no labels, no formatting."

USER = """Create a viral YouTube Shorts script about "Inception".

RULES:
1. 70-80 words strictly
2. Punchy, suspenseful A2-level English. Use "..." for tension.
3. 1-2 ALL CAPS words for AI voiceover emphasis.
4. NEVER say "Did you know" or "In this movie".
5. Output ONLY the narration.

Generate ONLY the narration text."""

async def main():
    client = AsyncOpenAI(api_key=api_key, base_url=settings.opencode_go_base_url, timeout=120, max_retries=0)
    t0 = time.time()
    r = await client.chat.completions.create(
        model="qwen3.6-plus",
        messages=[{"role": "system", "content": SYS}, {"role": "user", "content": USER}],
        temperature=0.8,
    )
    content = r.choices[0].message.content or ""
    print(f"SURE: {time.time()-t0:.1f}s | {r.usage.total_tokens}t")
    print(f"---\n{content[:300]}\n---")

asyncio.run(main())
