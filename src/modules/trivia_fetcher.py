"""
Real movie trivia fetcher.

GPT hallucination'ı önlemek için gerçek veri kaynaklarından
doğrulanmış trivia fact'leri çeker.

Kaynak Önceliği:
1. IMDB Trivia sayfası (en zengin kaynak)
2. Wikipedia "Production" bölümü (güvenilir fallback)
3. Boş liste (GPT genel bilgisiyle yazsın, en az tercih edilen)
"""

import re
import html
import json
import random
from typing import List, Optional

import httpx
from loguru import logger
import asyncio

from config.settings import settings
from utils.rate_limiter import wait_for_rate_limit
from utils.user_agents import get_random_ua


class TriviaFetcher:
    """IMDB ve Wikipedia'dan gerçek film trivia'sı çeker."""

    TMDB_EXTERNAL_IDS_URL = "https://api.themoviedb.org/3/movie/{tmdb_id}/external_ids"
    IMDB_TRIVIA_URL = "https://www.imdb.com/title/{imdb_id}/trivia/"
    WIKIPEDIA_API_URL = "https://en.wikipedia.org/w/api.php"

    def _get_headers(self, is_wiki: bool = False) -> dict:
        """Get randomized headers for requests."""
        if is_wiki:
            return {
                "User-Agent": "FilmMaster-Automation/2.0 (https://github.com/filmmaster; bot-support@filmmaster.com)",
                "Accept": "application/json",
            }
        
        return {
            "User-Agent": get_random_ua(),
            "Accept-Language": "en-US,en;q=0.9",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Referer": "https://www.google.com/",
            "DNT": "1",
        }

    async def fetch(self, tmdb_id: int, movie_title: str) -> List[str]:
        """
        Film için gerçek trivia fact listesi döndürür.

        Args:
            tmdb_id: TMDB film ID'si
            movie_title: Film adı (Wikipedia fallback için)

        Returns:
            Doğrulanmış trivia fact stringleri listesi (max 10 madde).
            Hiçbir kaynak çalışmazsa boş liste döner.
        """
        facts: List[str] = []

        # 1. TMDB'den IMDB ID al
        imdb_id = await self._get_imdb_id(tmdb_id)

        # 2. IMDB trivia sayfasını çek
        if imdb_id:
            try:
                facts = await self._fetch_imdb_trivia(imdb_id)
                if facts:
                    logger.success(f"IMDB trivia: {len(facts)} fact bulundu ({imdb_id})")
                    return facts[:10]
            except Exception as e:
                logger.warning(f"IMDB trivia başarısız ({imdb_id}): {e}")

        # 3. Wikipedia fallback
        try:
            facts = await self._fetch_wikipedia_production(movie_title)
            if facts:
                logger.success(f"Wikipedia trivia: {len(facts)} cümle bulundu")
                # 4. Enrich with Rotten Tomatoes critic consensus
                rt = await self._fetch_rt_critic_consensus(movie_title)
                if rt:
                    facts.insert(0, rt)
                    logger.success("RT critic consensus eklendi")
                return facts[:10]
        except Exception as e:
            logger.warning(f"Wikipedia trivia başarısız ({movie_title}): {e}")

        logger.warning(f"Hiçbir trivia kaynağı çalışmadı: '{movie_title}' — GPT kendi bilgisiyle yazacak")
        return []

    async def _get_imdb_id(self, tmdb_id: int) -> Optional[str]:
        """TMDB API'den IMDB ID'yi çeker (tt1234567 formatında)."""
        if not tmdb_id:
            return None
        try:
            url = self.TMDB_EXTERNAL_IDS_URL.format(tmdb_id=tmdb_id)
            params = {"api_key": settings.tmdb_api_key}
            await wait_for_rate_limit("tmdb")
            async with httpx.AsyncClient(timeout=10.0) as client:
                r = await client.get(url, params=params)
                r.raise_for_status()
                data = r.json()
            imdb_id = data.get("imdb_id") or ""
            if imdb_id and imdb_id.startswith("tt"):
                logger.debug(f"IMDB ID bulundu: {imdb_id}")
                return imdb_id
        except Exception as e:
            logger.warning(f"TMDB external_ids başarısız (tmdb_id={tmdb_id}): {e}")
        return None

    async def _fetch_imdb_trivia(self, imdb_id: str) -> List[str]:
        """
        IMDB trivia sayfasını çekip fact listesi döndürür.
        """
        url = self.IMDB_TRIVIA_URL.format(imdb_id=imdb_id)
        attempts = 3
        for attempt in range(attempts):
            try:
                # IMDb is sensitive. Add a small jittered delay before each attempt.
                if attempt > 0:
                    await asyncio.sleep(random.uniform(1.0, 3.0) * attempt)
                
                async with httpx.AsyncClient(
                    timeout=15.0,
                    headers=self._get_headers(),
                    follow_redirects=True,
                ) as client:
                    r = await client.get(url)
                    if r.status_code == 403 or r.status_code == 429:
                        logger.warning(f"IMDb blocked (Status {r.status_code}). Retrying {attempt+1}/{attempts}...")
                        continue
                    r.raise_for_status()
                    body = r.text
                    break
            except Exception as e:
                if attempt == attempts - 1:
                    raise
                logger.warning(f"IMDb fetch error: {e}. Retrying...")
                await asyncio.sleep(1)
        else:
            return []

        facts = self._parse_imdb_trivia_html(body)
        return facts

    async def _fetch_rt_critic_consensus(self, movie_title: str) -> Optional[str]:
        """Rotten Tomatoes'tan critic consensus (dramatik tek cümlelik özet) çeker."""
        slug = re.sub(r'[^a-z0-9]+', '_', movie_title.lower().strip()).strip('_')
        url = f"https://www.rottentomatoes.com/m/{slug}"
        try:
            async with httpx.AsyncClient(
                timeout=15.0, headers=self._get_headers(), follow_redirects=True,
            ) as client:
                r = await client.get(url)
                if r.status_code != 200:
                    return None
                body = r.text

                # Try JSON-LD structured data
                import json as j
                for match in re.finditer(r'<script[^>]*type="application/ld\+json"[^>]*>(.*?)</script>', body, re.DOTALL):
                    try:
                        data = j.loads(match.group(1))
                        if isinstance(data, dict):
                            desc = data.get("description", "")
                            if desc and "Rotten Tomatoes" not in desc[:50]:
                                return f"Critics consensus: {html.unescape(desc)[:300]}"
                    except Exception:
                        continue

                # Fallback: search for criticConsensus in inline JS
                match = re.search(r'"criticConsensus"\s*:\s*"([^"]+)"', body)
                if match:
                    text = html.unescape(match.group(1)).strip()
                    if len(text) > 20:
                        return f"Critics consensus: {text[:300]}"

            return None
        except Exception as e:
            logger.debug(f"RT fetch failed ({movie_title}): {e}")
            return None


    @staticmethod
    def _parse_imdb_trivia_html(html_body: str) -> List[str]:
        """
        IMDB trivia sayfasının HTML'inden fact metinlerini çeker.

        IMDB'nin güncel markup'ında trivia maddeler <div class="ipc-html-content-inner-div">
        içinde yer alır. Fallback olarak eski <div class="sodatext"> de denenir.
        """
        facts: List[str] = []

        # Modern IMDB markup (2023+)
        # data-testid="sub-section-trivia" altındaki ipc-html-content blokları
        pattern_modern = re.compile(
            r'<div[^>]+class="[^"]*ipc-html-content-inner-div[^"]*"[^>]*>(.*?)</div>',
            re.DOTALL | re.IGNORECASE,
        )
        matches = pattern_modern.findall(html_body)

        # Eski markup fallback
        if not matches:
            pattern_legacy = re.compile(
                r'<div[^>]+class="[^"]*sodatext[^"]*"[^>]*>(.*?)</div>',
                re.DOTALL | re.IGNORECASE,
            )
            matches = pattern_legacy.findall(html_body)

        for raw in matches:
            # HTML tag'lerini temizle
            text = re.sub(r"<[^>]+>", " ", raw)
            # HTML entity decode
            text = html.unescape(text)
            # Fazla boşlukları temizle
            text = re.sub(r"\s+", " ", text).strip()

            # Çok kısa veya çok uzun olanları filtrele
            if len(text) < 40 or len(text) > 800:
                continue

            # Sadece üretim/kamera arkası bilgisi olan trivia'ları al
            # (Bağlantı referansları, "see also" gibi şeyleri atla)
            lower = text.lower()
            skip_patterns = ["see also", "external link", "references", "awards", "box office"]
            if any(p in lower for p in skip_patterns):
                continue

            facts.append(text)
            if len(facts) >= 15:
                break

        return facts

    async def _fetch_wikipedia_production(self, movie_title: str) -> List[str]:
        """
        Wikipedia'nın "Production" veya "Filming" bölümünden cümleler çeker.

        MediaWiki API kullanır — scraping gerektirmez, rate limit yoktur.
        """
        # 1. Sayfa adını bul (redirect'leri de takip eder)
        page_title = await self._resolve_wikipedia_title(movie_title)
        if not page_title:
            return []

        # 2. İlgili bölümlerin index'ini bul
        section_idx = await self._find_production_section(page_title)
        if section_idx is None:
            # Production bölümü yoksa özeti döndür
            return await self._fetch_wikipedia_intro(page_title)

        # 3. Bölüm içeriğini çek
        return await self._fetch_section_sentences(page_title, section_idx)

    async def _resolve_wikipedia_title(self, movie_title: str) -> Optional[str]:
        """Wikipedia'da filmin sayfa adını bulur."""
        # Wikipedia requires a small pause between API calls to avoid 429
        await asyncio.sleep(random.uniform(0.5, 1.2))
        
        params = {
            "action": "query",
            "list": "search",
            "srsearch": f"{movie_title} film",
            "srlimit": 3,
            "format": "json",
        }
        async with httpx.AsyncClient(timeout=10.0, headers=self._get_headers(is_wiki=True)) as client:
            r = await client.get(self.WIKIPEDIA_API_URL, params=params)
            if r.status_code == 429:
                logger.warning("Wikipedia 429 Too Many Requests. Skipping Wikipedia source.")
                return None
            r.raise_for_status()
            data = r.json()

        results = data.get("query", {}).get("search", [])
        if not results:
            return None

        # Film adını en iyi eşleşen sonuçla döndür
        title_lower = movie_title.lower()
        for result in results:
            page = result.get("title", "")
            if title_lower in page.lower() or "film" in page.lower():
                return page

        return results[0].get("title") if results else None

    async def _find_production_section(self, page_title: str) -> Optional[int]:
        """Wikipedia sayfasındaki Production/Filming/Making/Reception bölümünün index'ini bulur."""
        await asyncio.sleep(random.uniform(0.5, 1.2))

        # Try multiple sections in priority order
        section_names = [
            "Production", "Filming", "Development", "Casting",
            "Reception", "Critical response", "Box office",
            "Themes", "Analysis", "Legacy",
        ]
        
        params = {
            "action": "parse",
            "page": page_title,
            "prop": "sections",
            "format": "json",
        }
        async with httpx.AsyncClient(timeout=10.0, headers=self._get_headers(is_wiki=True)) as client:
            r = await client.get(self.WIKIPEDIA_API_URL, params=params)
            if r.status_code == 429:
                # Return empty/None on 429 to avoid crashing but skip source
                return None if "section" not in params else []
            r.raise_for_status()
            data = r.json()

        sections = data.get("parse", {}).get("sections", [])
        target_keywords = ["production", "filming", "making", "development", "casting", "behind",
                          "reception", "critical", "box office", "themes", "analysis", "legacy"]

        for keyword_group in [target_keywords[:6], target_keywords[6:]]:
            for section in sections:
                title_lower = section.get("line", "").lower()
                if any(kw in title_lower for kw in keyword_group):
                    return int(section.get("index", 0))

        return None

    async def _fetch_section_sentences(self, page_title: str, section_idx: int) -> List[str]:
        """Belirtilen Wikipedia bölümünden cümleler çeker."""
        # Wikipedia requires a small pause between API calls to avoid 429
        await asyncio.sleep(random.uniform(0.5, 1.2))

        params = {
            "action": "parse",
            "page": page_title,
            "prop": "wikitext",
            "section": section_idx,
            "format": "json",
        }
        async with httpx.AsyncClient(timeout=10.0, headers=self._get_headers(is_wiki=True)) as client:
            r = await client.get(self.WIKIPEDIA_API_URL, params=params)
            if r.status_code == 429:
                # Return empty/None on 429 to avoid crashing but skip source
                return None if "section" not in params else []
            r.raise_for_status()
            data = r.json()

        wikitext = data.get("parse", {}).get("wikitext", {}).get("*", "")
        return self._wikitext_to_sentences(wikitext)

    async def _fetch_wikipedia_intro(self, page_title: str) -> List[str]:
        """Production bölümü yoksa Wikipedia giriş paragrafından cümleler çeker."""
        # Wikipedia requires a small pause between API calls to avoid 429
        await asyncio.sleep(random.uniform(0.5, 1.2))

        params = {
            "action": "query",
            "titles": page_title,
            "prop": "extracts",
            "exintro": True,
            "explaintext": True,
            "format": "json",
        }
        async with httpx.AsyncClient(timeout=10.0, headers=self._get_headers(is_wiki=True)) as client:
            r = await client.get(self.WIKIPEDIA_API_URL, params=params)
            if r.status_code == 429:
                return []
            r.raise_for_status()
            data = r.json()

        pages = data.get("query", {}).get("pages", {})
        text = ""
        for page in pages.values():
            text = page.get("extract", "")
            break

        return self._text_to_sentences(text)[:8]

    @staticmethod
    def _wikitext_to_sentences(wikitext: str) -> List[str]:
        """Wikitext markup'ını temizleyip cümlelere böler."""
        # Wikitext template'lerini kaldır {{...}}
        text = re.sub(r"\{\{[^}]*\}\}", "", wikitext)
        # Wiki link'leri [[text|display]] → display
        text = re.sub(r"\[\[[^\]]*\|([^\]]*)\]\]", r"\1", text)
        # [[link]] → link
        text = re.sub(r"\[\[([^\]]*)\]\]", r"\1", text)
        # Başlıkları kaldır == başlık ==
        text = re.sub(r"=+[^=]+=+", "", text)
        # Ref tag'leri kaldır
        text = re.sub(r"<ref[^>]*>.*?</ref>", "", text, flags=re.DOTALL)
        text = re.sub(r"<[^>]+>", "", text)

        return TriviaFetcher._text_to_sentences(text)

    @staticmethod
    def _text_to_sentences(text: str) -> List[str]:
        """Düz metni anlamlı cümlelere böler ve filtreler."""
        # Normalize whitespace
        text = re.sub(r"\s+", " ", text).strip()

        # Basit cümle bölücü (nokta/ünlem/soru işaretinden sonra büyük harf)
        raw_sentences = re.split(r"(?<=[.!?])\s+(?=[A-Z])", text)

        sentences = []
        for s in raw_sentences:
            s = s.strip()
            # Çok kısa veya çok uzun olanları atla
            if len(s) < 40 or len(s) > 600:
                continue
            # Sadece gerçek cümle olsun (harf içermeli)
            if not re.search(r"[a-zA-Z]{3,}", s):
                continue
            sentences.append(s)
            if len(sentences) >= 10:
                break

        return sentences


# Singleton
_trivia_fetcher: Optional[TriviaFetcher] = None


def get_trivia_fetcher() -> TriviaFetcher:
    global _trivia_fetcher
    if _trivia_fetcher is None:
        _trivia_fetcher = TriviaFetcher()
    return _trivia_fetcher
