"""
# Technical Fix: IMDb Scraper
Trend Manager Module
Fetches trending movies from various sources (IMDb, Google Trends).
"""

import datetime
from typing import List, Optional
import asyncio
import json
import re
import httpx
from loguru import logger
from bs4 import BeautifulSoup
from pytrends.request import TrendReq

from config.settings import settings
from utils.retry import async_retry_on_api_error
from modules.tmdb import TMDBClient
from utils.user_agents import get_random_ua


class TrendProvider:
    """Base class for trend providers"""
    def get_trends(self, limit: int = 10) -> List[str]:
        raise NotImplementedError


class IMDbProvider(TrendProvider):
    """
    Scrapes IMDb's "Most Popular Movies" (MovieMeter)
    URL: https://www.imdb.com/search/title/?moviemeter=,10
    """
    def __init__(self):
        self.url = getattr(settings, "imdb_trend_url", "https://www.imdb.com/search/title/?moviemeter=,10")
    def _get_headers(self) -> dict:
        return {
            "User-Agent": get_random_ua(),
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
            "Accept-Encoding": "gzip, deflate, br",
            "Referer": "https://www.google.com/",
            "DNT": "1",
            "Connection": "keep-alive",
            "Upgrade-Insecure-Requests": "1",
        }

    @staticmethod
    def _normalize_ranked_title(text: str) -> str:
        t = (text or "").strip()
        t = re.sub(r"^\d+\.\s*", "", t)
        return t.strip()

    def _extract_titles_from_json_ld(self, soup: BeautifulSoup) -> List[str]:
        titles: List[str] = []
        for script in soup.select('script[type="application/ld+json"]'):
            raw = (script.string or script.get_text() or "").strip()
            if not raw:
                continue
            try:
                payload = json.loads(raw)
            except Exception:
                continue
            candidates = payload if isinstance(payload, list) else [payload]
            for item in candidates:
                if not isinstance(item, dict):
                    continue
                elements = item.get("itemListElement", [])
                if not isinstance(elements, list):
                    continue
                for el in elements:
                    if isinstance(el, dict):
                        name = (
                            el.get("name")
                            or (el.get("item", {}) or {}).get("name")
                        )
                        if isinstance(name, str) and name.strip():
                            titles.append(name.strip())
        return titles

    def _extract_titles_from_links(self, soup: BeautifulSoup) -> List[str]:
        titles: List[str] = []
        for a in soup.select('a[href*="/title/tt"]'):
            text = a.get_text(" ", strip=True)
            if not text:
                continue
            clean = self._normalize_ranked_title(text)
            if len(clean) < 2:
                continue
            low = clean.lower()
            if low in {"advanced search", "recently viewed", "watch options"}:
                continue
            if any(token in low for token in ["video", "trailer", "photos", "cast", "episode"]):
                continue
            if not any(ch.isalpha() for ch in clean):
                continue
            titles.append(clean)
        return titles

    async def get_trends_async(self, limit: int = 10) -> List[str]:
        try:
            logger.info(f"IMDb: Scraping trends from {self.url}...")
            async with httpx.AsyncClient(timeout=15.0) as client:
                response = await client.get(self.url, headers=self._get_headers())
            
            if response.status_code == 202 or response.status_code == 403:
                logger.warning(f"IMDb: Request was blocked (Status {response.status_code}).")
                # We can't do much without a real browser here if headers fail,
                # but at least we log it correctly.
            
            response.raise_for_status()

            soup = BeautifulSoup(response.text, "lxml")
            titles: List[str] = []

            # Strategy 1: modern heading selector (List items)
            for el in soup.select("h3.ipc-title__text, .ipc-title-link-wrapper h3"):
                clean = self._normalize_ranked_title(el.get_text(strip=True))
                if clean and clean.lower() not in {"recently viewed", "advanced search", "recently viewed", "trending tracks"}:
                    titles.append(clean)

            # Strategy 2: generic title links (fallback for different list types)
            if not titles:
                logger.warning("IMDb: Modern selector failed, trying detailed title-link fallback...")
                titles.extend(self._extract_titles_from_links(soup))

            # Strategy 3: JSON-LD itemListElement
            if not titles:
                logger.warning("IMDb: Title links failed, trying JSON-LD fallback...")
                titles.extend(self._extract_titles_from_json_ld(soup))

            titles = list(dict.fromkeys(titles))
            
            if not titles and response.status_code == 202:
                logger.error(f"IMDb: Request was blocked (202 Accepted). Scraper cannot proceed without a real browser.")
                
            logger.success(f"IMDb: Found {len(titles)} trending titles: {titles[:3]}...")
            return titles[:limit]

        except Exception as e:
            logger.error(f"IMDb: Failed to fetch trends: {e}")
            return []

    def get_trends(self, limit: int = 10) -> List[str]:
        """
        Sync compatibility wrapper.
        Prefer `get_trends_async` in async contexts.
        """
        try:
            return asyncio.run(self.get_trends_async(limit=limit))
        except RuntimeError:
            logger.error("IMDbProvider.get_trends() called inside a running event loop.")
            return []


class IMDbCustomListProvider(IMDbProvider):
    """
    Scrapes movies from custom IMDb lists (e.g. Top 100 Mind Bending Movies)
    """
    def __init__(self):
        super().__init__()
        import random
        lists = getattr(settings, "imdb_custom_lists", [])
        if lists:
            self.url = random.choice(lists)
        else:
            self.url = "https://www.imdb.com/list/ls004610270/"
        logger.info(f"IMDbCustomListProvider initialized with list URL: {self.url}")


class TMDBTrendProvider(TrendProvider):
    """
    Fetches trending movies from TMDB API (Day/Week)
    """
    def __init__(self):
        self.client = TMDBClient()

    async def get_trends_async(self, limit: int = 10) -> List[dict]:
        """
        Return list of dicts: {title, tmdb_id, release_date, overview}
        """
        try:
            logger.info("TMDB: Fetching trending movies...")
            movies = await self.client.get_trending_movies()
            if not movies:
                return []
            
            rich_trends = []
            for m in movies[:limit]:
                rich_trends.append({
                    "title": m.title,
                    "tmdb_id": m.id,
                    "release_date": m.release_date,
                    "overview": m.overview
                })

            logger.success(f"TMDB: Found {len(rich_trends)} trends")
            return rich_trends
        except Exception as e:
            logger.error(f"TMDB: Failed to fetch trends: {e}")
            return []

    def get_trends(self, limit: int = 10) -> List[str]:
        # Sync wrapper not supported for rich objects in this architecture
        raise NotImplementedError("Use get_trends_async instead")


class TMDBTopRatedProvider(TrendProvider):
    """
    Fetches top rated movies from TMDB API (IMDb Top 250 alternative)
    """
    def __init__(self):
        self.client = TMDBClient()

    async def get_trends_async(self, limit: int = 250) -> List[str]:
        """
        Return list of simple titles for the TrendManager to process.
        Returns random subset of the top rated pool.
        """
        try:
            logger.info("TMDB: Fetching top rated movies (IMDb fallback)...")
            # Fetch first 5 pages to get a good pool (~100 movies)
            all_movies = []
            for p in range(1, 6):
                movies = await self.client.get_top_rated_movies(page=p)
                if not movies:
                    break
                all_movies.extend(movies)
            
            if not all_movies:
                return []
            
            titles = [m.title for m in all_movies]
            logger.success(f"TMDB Top Rated: Pool of {len(titles)} movies loaded.")
            return titles
        except Exception as e:
            logger.error(f"TMDB Top Rated failed: {e}")
            return []


class TrendManager:
    """
    Orchestrates fetching trends from enabled providers.
    Returns rich metadata objects.
    """
    def __init__(self):
        self.imdb = IMDbProvider()
        self.imdb_custom = IMDbCustomListProvider()
        self.tmdb_top_rated = TMDBTopRatedProvider()
        self.tmdb = TMDBTrendProvider()
        self.tmdb_client = TMDBClient() # For enriching IMDb results

    @staticmethod
    def _filter_niche_drift(items: List[dict]) -> List[dict]:
        blocked = [k.lower().strip() for k in settings.trend_block_keywords if str(k).strip()]
        if not blocked:
            return items
        filtered = []
        for item in items:
            title = str((item or {}).get("title", "")).lower()
            if any(k in title for k in blocked):
                logger.warning(f"Trend filtered by niche-drift guard: {item.get('title')}")
                continue
            filtered.append(item)
        return filtered

    async def get_current_trends(self, provider: str = "auto", limit: int = 5) -> List[dict]:
        """
        Get trending topics/movies with metadata.
        Returns: output list of dicts {title, tmdb_id, release_date, overview}
        """
        trends = []
        
        # Priority 0: Custom List (Evergreen content)
        if provider == "custom_list":
            try:
                # We fetch more limits to have a good pool to shuffle from
                # Custom lists have 100+ movies, let's grab top 50
                imdb_titles = await self.imdb_custom.get_trends_async(limit=50)
                
                # FALLBACK: If IMDb Top 250 scraping failed, use TMDB Top Rated
                if not imdb_titles and "chart/top" in self.imdb_custom.url:
                    logger.warning("IMDb Top 250 scraping failed. Falling back to TMDB Top Rated API...")
                    imdb_titles = await self.tmdb_top_rated.get_trends_async()

                if imdb_titles:
                    import random
                    random.shuffle(imdb_titles)
                    imdb_titles = imdb_titles[:limit] # Take random subset
                    
                    logger.info(f"Enriching {len(imdb_titles)} selected titles with TMDB data...")
                    rich_trends = []
                    for title in imdb_titles:
                        # Search TMDB for ID and details
                        try:
                            movie = await self.tmdb_client.search_movie(title)
                            if movie:
                                rich_trends.append({
                                    "title": movie.title,
                                    "tmdb_id": movie.id,
                                    "release_date": movie.release_date,
                                    "overview": movie.overview
                                })
                            else:
                                rich_trends.append({
                                    "title": title,
                                    "tmdb_id": None,
                                    "release_date": "",
                                    "overview": ""
                                })
                        except Exception as e:
                            logger.warning(f"Failed to enrich '{title}': {e}")
                            rich_trends.append({"title": title, "tmdb_id": None, "release_date": "", "overview": ""})
                    
                    return self._filter_niche_drift(rich_trends)
            except Exception as e:
                logger.error(f"Custom List fetch failed: {e}")

        # Priority 1: IMDb (Film specific)
        if provider in ["auto", "imdb"]:
            try:
                imdb_titles = await self.imdb.get_trends_async(limit=limit)
                
                # Enrich IMDb titles with TMDB data
                if imdb_titles:
                    logger.info(f"Enriching {len(imdb_titles)} IMDb titles with TMDB data...")
                    rich_trends = []
                    for title in imdb_titles:
                        # Search TMDB for ID and details
                        try:
                            movie = await self.tmdb_client.search_movie(title)
                            if movie:
                                rich_trends.append({
                                    "title": movie.title,
                                    "tmdb_id": movie.id,
                                    "release_date": movie.release_date,
                                    "overview": movie.overview
                                })
                            else:
                                # Fallback if not found on TMDB
                                rich_trends.append({
                                    "title": title,
                                    "tmdb_id": None,
                                    "release_date": "",
                                    "overview": ""
                                })
                        except Exception as e:
                            logger.warning(f"Failed to enrich '{title}': {e}")
                            rich_trends.append({"title": title, "tmdb_id": None, "release_date": "", "overview": ""})
                    
                    return self._filter_niche_drift(rich_trends)

                elif provider == "imdb":
                    logger.warning("IMDb returned no trends.")
            except Exception as e:
                logger.error(f"IMDb trend fetch failed: {e}")

        # Priority 2: TMDB (API based, cleaner)
        if provider in ["auto", "tmdb", "google"]: # Treat 'google' as alias for 'tmdb' now
            tmdb_trends = await self.tmdb.get_trends_async(limit=limit)
            if tmdb_trends:
                return self._filter_niche_drift(tmdb_trends)

        return []
