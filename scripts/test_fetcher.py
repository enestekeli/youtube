import sys, os, httpx, asyncio
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from config.settings import settings

async def main():
    url = "https://www.imdb.com/title/tt1375666/trivia/"
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        "Accept-Language": "en-US,en;q=0.9",
    }
    async with httpx.AsyncClient(timeout=15, headers=headers, follow_redirects=True) as c:
        try:
            r = await c.get(url)
            print(f"Status: {r.status_code}")
            print(f"URL: {r.url}")
            body = r.text
            
            # Check for trivia blocks
            import re
            modern = re.findall(r'<div[^>]+class="[^"]*ipc-html-content[^"]*"[^>]*>(.*?)</div>', body, re.DOTALL)
            print(f"\nModern ipc-html-content matches: {len(modern)}")
            
            # Show first match
            if modern:
                text = re.sub(r'<[^>]+>', ' ', modern[0]).strip()
                text = re.sub(r'\s+', ' ', text)
                print(f"  Sample: {text[:200]}")
            
            # Any div with trivia class
            trivia_divs = re.findall(r'<div[^>]*trivia[^>]*>(.*?)</div>', body, re.DOTALL | re.IGNORECASE)
            print(f"\ntrivia class divs: {len(trivia_divs)}")
            
        except Exception as e:
            print(f"HATA: {e}")

asyncio.run(main())
