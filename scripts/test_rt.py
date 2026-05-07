import sys, asyncio, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from modules.trivia_fetcher import get_trivia_fetcher

async def main():
    fetcher = get_trivia_fetcher()
    movies = ["Inception", "The Dark Knight", "Jaws"]
    for m in movies:
        print(f"\n--- {m} ---")
        rt = await fetcher._fetch_rt_critic_consensus(m)
        print(f"  RT: {rt}")

asyncio.run(main())
