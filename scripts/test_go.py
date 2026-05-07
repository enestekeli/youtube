import sys, asyncio, os, time
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
from config.settings import settings
from openai import AsyncOpenAI

api_key = settings.opencode_go_api_key
if api_key.startswith("opencode-go-"):
    api_key = api_key[len("opencode-go-"):]

PROMPT = "Write a 70-word YouTube Shorts script about Inception movie trivia. Output ONLY the text."

async def test(model, label):
    client = AsyncOpenAI(api_key=api_key, base_url=settings.opencode_go_base_url, timeout=60, max_retries=0)
    t0 = time.time()
    try:
        r = await client.chat.completions.create(
            model=model,
            messages=[{"role": "user", "content": PROMPT}],
            temperature=0.8,
        )
        elapsed = time.time() - t0
        content = (r.choices[0].message.content or "")[:80]
        print(f"  {label:<25} {elapsed:5.1f}s  {r.usage.total_tokens:>5}t  {content}")
    except Exception as e:
        elapsed = time.time() - t0
        print(f"  {label:<25} {elapsed:5.1f}s  HATA: {str(e)[:80]}")

async def main():
    print("Model                       Sure   Token  Output")
    print("-" * 65)
    for model, label in [
        ("deepseek-v4-flash", "DeepSeek V4 Flash"),
        ("kimi-k2.6", "Kimi K2.6"),
        ("minimax-m2.7", "MiniMax M2.7"),
        ("qwen3.6-plus", "Qwen 3.6 Plus"),
    ]:
        await test(model, label)

asyncio.run(main())
