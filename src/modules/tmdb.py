"""
TMDB API Client
"""

from typing import List, Optional
from dataclasses import dataclass
import random
import re
from difflib import SequenceMatcher

import httpx
from loguru import logger

from config.settings import settings

from utils.retry import async_retry_on_api_error
from utils.rate_limiter import wait_for_rate_limit


@dataclass
class Movie:
    """Movie data class"""
    id: int
    title: str
    overview: str
    release_date: str


@dataclass
class MovieDetails:
    """Detailed movie information"""
    id: int
    title: str
    overview: str
    release_date: str
    genres: List[str]
    vote_average: float
    production_company: Optional[str] = None
    trailer_url: Optional[str] = None
    cast_names: List[str] = None


class TMDBClient:
    """TMDB API client"""
    
    def __init__(self):
        self.api_key = settings.tmdb_api_key
        self.base_url = settings.tmdb_base_url

    @staticmethod
    def _normalize_title(text: str) -> str:
        if not text:
            return ""
        t = text.lower().strip()
        
        # Strip common YouTube "junk" words that break TMDB search
        junk_patterns = [
            r"\bscene\b", r"\bfull movie\b", r"\bclip\b", r"\b4k\b", r"\b1080p\b", 
            r"\b60fps\b", r"\bbluray\b", r"\bhd\b", r"\bpart\b", r"\bedit\b", 
            r"\bofficial\b", r"\btrailer\b"
        ]
        for pattern in junk_patterns:
            t = re.sub(pattern, "", t)

        t = re.sub(r"\([^)]*\)", "", t)
        t = re.sub(r"[^a-z0-9\s]", " ", t)
        t = re.sub(r"\s+", " ", t).strip()
        return t

    @classmethod
    def title_confidence(cls, expected: str, candidate: str) -> float:
        """
        0..1 confidence that two movie titles refer to same movie.
        """
        a = cls._normalize_title(expected)
        b = cls._normalize_title(candidate)
        if not a or not b:
            return 0.0

        ratio = SequenceMatcher(None, a, b).ratio()
        a_tokens = set(a.split())
        b_tokens = set(b.split())
        if not a_tokens or not b_tokens:
            return ratio
        jacc = len(a_tokens & b_tokens) / max(1, len(a_tokens | b_tokens))
        return max(0.0, min(1.0, 0.65 * ratio + 0.35 * jacc))
        
    @async_retry_on_api_error(max_attempts=settings.api_retry_attempts)
    async def get_trending_movies(self, page: int = None) -> List[Movie]:
        """
        Fetch trending movies
        
        Args:
            page: Page number (default: random 1-10 for variety)
            
        Returns:
            List of Movie objects
        """
        if page is None:
            # Randomize page to get different movies each day
            page = random.randint(
                int(settings.tmdb_trending_min_page),
                int(settings.tmdb_trending_max_page),
            )
            
        url = f"{self.base_url}/trending/movie/day"
        params = {
            "api_key": self.api_key,
            "page": page,
        }
        
        logger.info(f"Fetching trending movies (page {page})...")
        await wait_for_rate_limit("tmdb")
        
        async with httpx.AsyncClient(timeout=float(settings.tmdb_http_timeout_sec)) as client:
            response = await client.get(url, params=params)
            response.raise_for_status()
            data = response.json()
            
        movies = [
            Movie(
                id=m["id"],
                title=m["title"],
                overview=m.get("overview", ""),
                release_date=m.get("release_date", ""),
            )
            for m in data.get("results", [])
        ]
        
        logger.success(f"Found {len(movies)} trending movies")
        return movies

    @async_retry_on_api_error(max_attempts=settings.api_retry_attempts)
    async def get_top_rated_movies(self, page: int = 1) -> List[Movie]:
        """
        Fetch top rated movies (IMDb Top 250 equivalent from TMDB)
        """
        url = f"{self.base_url}/movie/top_rated"
        params = {
            "api_key": self.api_key,
            "page": page,
            "language": "en-US"
        }
        
        logger.info(f"Fetching top rated movies (page {page})...")
        await wait_for_rate_limit("tmdb")
        
        async with httpx.AsyncClient(timeout=float(settings.tmdb_http_timeout_sec)) as client:
            response = await client.get(url, params=params)
            response.raise_for_status()
            data = response.json()
            
        movies = [
            Movie(
                id=m["id"],
                title=m["title"],
                overview=m.get("overview", ""),
                release_date=m.get("release_date", ""),
            )
            for m in data.get("results", [])
        ]
        
        logger.success(f"Found {len(movies)} top rated movies")
        return movies
    
    async def get_random_trending_movie(self) -> Movie:
        """Get a random trending movie"""
        movies = await self.get_trending_movies()
        
        if not movies:
            raise ValueError("No trending movies found")
        
        movie = random.choice(movies)
        logger.info(f"Selected random movie: {movie.title}")
        return movie
    
    @async_retry_on_api_error(max_attempts=settings.api_retry_attempts)
    async def get_movie_details(self, movie_id: int) -> MovieDetails:
        """
        Get detailed movie information
        
        Args:
            movie_id: TMDB movie ID
            
        Returns:
            MovieDetails object
        """
        url = f"{self.base_url}/movie/{movie_id}"
        params = {
            "api_key": self.api_key,
            "language": "en-US",
        }
        
        logger.info(f"Fetching details for movie ID {movie_id}...")
        await wait_for_rate_limit("tmdb")
        
        cast_names: List[str] = []
        async with httpx.AsyncClient(timeout=float(settings.tmdb_http_timeout_sec)) as client:
            response = await client.get(url, params=params)
            response.raise_for_status()
            data = response.json()
            try:
                credits_url = f"{self.base_url}/movie/{movie_id}/credits"
                credits_res = await client.get(
                    credits_url,
                    params={"api_key": self.api_key, "language": "en-US"},
                )
                credits_res.raise_for_status()
                credits = credits_res.json() or {}
                cast = credits.get("cast", []) or []
                cast_names = [str(c.get("name", "")).strip() for c in cast[:8] if str(c.get("name", "")).strip()]
            except Exception as e:
                logger.debug(f"Could not fetch TMDB cast for {movie_id}: {e}")
        
        genres = [g["name"] for g in data.get("genres", [])]

        # Extract production company (use first/primary company)
        production_companies = data.get("production_companies", [])
        production_company = None
        if production_companies:
            # Prefer US-based companies, fallback to first company
            us_companies = [pc for pc in production_companies if pc.get("origin_country") == "US"]
            if us_companies:
                production_company = us_companies[0].get("name")
            else:
                production_company = production_companies[0].get("name")

        details = MovieDetails(
            id=data["id"],
            title=data["title"],
            overview=data["overview"],
            release_date=data.get("release_date", ""),
            genres=genres,
            vote_average=float(data.get("vote_average") or 0),
            production_company=production_company,
            cast_names=cast_names,
        )
        
        company_info = f", production: {production_company}" if production_company else ""
        logger.success(f"Got details for: {details.title} (genres: {', '.join(genres)}{company_info})")
        return details
    
    @async_retry_on_api_error(max_attempts=settings.api_retry_attempts)
    async def get_trailer_url(self, movie_id: int) -> str:
        """
        Get YouTube trailer URL for a movie
        
        Args:
            movie_id: TMDB movie ID
            
        Returns:
            YouTube URL
        """
        url = f"{self.base_url}/movie/{movie_id}/videos"
        params = {
            "api_key": self.api_key,
            "language": "en-US",
        }
        
        logger.info(f"Fetching trailer for movie ID {movie_id}...")
        await wait_for_rate_limit("tmdb")
        
        async with httpx.AsyncClient(timeout=float(settings.tmdb_http_timeout_sec)) as client:
            response = await client.get(url, params=params)
            response.raise_for_status()
            data = response.json()
        
        videos = data.get("results", [])
        
        # Filter for YouTube trailers
        trailers = [
            v for v in videos
            if v["site"] == "YouTube"
            and v["type"] == "Trailer"
            and "trailer" in v["name"].lower()
        ]
        
        # If no trailers, try fallback types
        if not trailers:
            for video_type in settings.trailer_fallback_priority:
                trailers = [
                    v for v in videos
                    if v["site"] == "YouTube" and v["type"] == video_type
                ]
                if trailers:
                    logger.warning(f"No trailer found, using {video_type} instead")
                    break
        
        if not trailers:
            raise ValueError(f"No suitable trailer found for movie ID {movie_id}")
        
        video = trailers[0]
        youtube_url = f"https://youtu.be/{video['key']}"
        
        logger.success(f"Found trailer: {video['name']} ({video['type']})")
        return youtube_url

    @async_retry_on_api_error(max_attempts=settings.api_retry_attempts)
    async def search_movie(self, query: str) -> Optional[Movie]:
        """
        Search for a movie by title
        
        Args:
            query: Movie title to search for
            
        Returns:
            Movie object if found, else None
        """
        url = f"{self.base_url}/search/movie"
        params = {
            "api_key": self.api_key,
            "query": query,
            "language": "en-US",
            "page": 1,
            "include_adult": "false",
        }
        
        logger.info(f"Searching TMDB for: {query}")
        await wait_for_rate_limit("tmdb")
        
        async with httpx.AsyncClient(timeout=float(settings.tmdb_http_timeout_sec)) as client:
            response = await client.get(url, params=params)
            response.raise_for_status()
            data = response.json()
            
        results = data.get("results", [])
        if not results:
            logger.warning(f"No results found on TMDB for: {query}")
            return None

        best = None
        best_score = -1.0
        for m in results[: int(settings.tmdb_search_top_k)]:
            score = self.title_confidence(query, m.get("title", ""))
            if score > best_score:
                best = m
                best_score = score

        if not best:
            logger.warning(f"No valid TMDB candidate for: {query}")
            return None

        if best_score < float(settings.tmdb_search_min_confidence):
            logger.warning(
                f"TMDB match confidence too low for '{query}' -> '{best.get('title','')}' "
                f"(score={best_score:.2f}, min={settings.tmdb_search_min_confidence:.2f})"
            )
            return None

        movie = Movie(
            id=best["id"],
            title=best["title"],
            overview=best.get("overview", ""),
            release_date=best.get("release_date", ""),
        )

        logger.success(
            f"Found TMDB match: {movie.title} ({movie.release_date}) "
            f"confidence={best_score:.2f}"
        )
        return movie
