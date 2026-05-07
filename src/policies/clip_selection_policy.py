"""
Logic for selecting and falling back between video sources.
"""

from typing import Optional, Dict
from datetime import datetime, timedelta
from loguru import logger
from config.settings import settings
from utils.failure_tracker import FailureTracker, FailureType
from database.registry import VideoRegistry
from database.run_registry import RunRegistry

class ClipSelectionPolicy:
    """ Manages video clip selection and blacklisting of broken sources. """
    
    def __init__(self, tracker: FailureTracker):
        self.tracker = tracker
        self.registry = VideoRegistry()
        self.run_registry = RunRegistry()
        
    def _is_new_release(self, release_date_str: str) -> bool:
        """Check if movie was released in the last 90 days"""
        if not release_date_str:
            return False
        try:
            rel_date = datetime.strptime(release_date_str, "%Y-%m-%d")
            delta = datetime.now() - rel_date
            # Strictly recently released (0 to 90 days ago)
            return 0 <= delta.days <= 90
        except ValueError:
            return False

    def _is_unreleased(self, release_date_str: str) -> bool:
        """Check if movie is yet to be released (future date)"""
        if not release_date_str:
            return False
        try:
            rel_date = datetime.strptime(release_date_str, "%Y-%m-%d")
            delta = datetime.now() - rel_date
            # If delta.days is negative, it's in the future
            return delta.days < 0
        except ValueError:
            return False

    def _is_too_new_for_clips(self, release_date_str: str) -> bool:
        """Movies released in the last 15 days or future often lack clips."""
        if not release_date_str:
            return False
        try:
            rel_date = datetime.strptime(release_date_str, "%Y-%m-%d")
            delta = datetime.now() - rel_date
            # Future or < 15 days old
            return delta.days < 15
        except ValueError:
            return False
        
    async def select_clip(
        self,
        video_module,
        tmdb_client=None,
        preferred_url: Optional[str] = None,
        calendar_manager=None,
        trend_manager=None,
        preferred_clip_info: Optional[Dict] = None,
    ) -> Dict:
        """
        Selects a clip. Prioritizes trending movies if available, else random.
        Ensures it hasn't hit failure thresholds.
        """
        if preferred_url:
            quality_failure_types = [
                FailureType.OCR_DIRTY,
                FailureType.VALIDATION_FAILED,
                FailureType.DUPLICATE_VISUAL,
            ]
            # Check explicit URL validity
            if self.tracker.is_exhausted(preferred_url, FailureType.CLIP_UNAVAILABLE) or \
               self.tracker.is_exhausted(preferred_url, FailureType.OCR_DIRTY) or \
               self.tracker.is_exhausted(preferred_url, FailureType.VALIDATION_FAILED) or \
               self.tracker.is_exhausted(preferred_url, FailureType.DUPLICATE_VISUAL):
                logger.warning(f"Preferred URL {preferred_url} is exhausted. Falling back to auto-selection.")
            elif self.tracker.has_any_failure(preferred_url, quality_failure_types):
                logger.warning(
                    f"Preferred URL {preferred_url} already had quality failure. "
                    "Forcing new clip selection."
                )
            else:
                try:
                    clip_info = video_module.get_clip_info(preferred_url)
                    if preferred_clip_info:
                        for key in ("search_movie_title", "tmdb_id", "release_date", "overview"):
                            value = preferred_clip_info.get(key)
                            if value not in (None, "", []):
                                clip_info[key] = value
                    return clip_info
                except Exception as e:
                    logger.error(f"Failed to get info for preferred URL: {e}")

        # Search for recent failed topics and URLs to exclude
        blocked_urls = self.run_registry.get_recent_failed_clip_urls(
            hours=int(settings.clip_recent_failure_cooldown_hours),
            limit=int(settings.clip_recent_failure_max_urls),
        )
        blocked_topics = self.run_registry.get_recent_failed_topics(
            hours=int(settings.clip_recent_failure_cooldown_hours)
        )

        # 0. Priority path: Trends / Custom Lists
        if settings.trends_enabled and trend_manager:
            logger.info("Policy: Checking enabled trends (IMDb Top 250 / Upcoming) before random selection...")
            try:
                # Fetch multiple trends to have options if clips aren't found
                trends = await trend_manager.get_current_trends(provider=settings.trends_provider, limit=5)
                for t in trends:
                    m_title = t.get("title")
                    if not m_title or m_title in blocked_topics:
                        continue
                    
                    # Prevent recent duplicate movies
                    if self.registry.is_title_processed_recently(m_title, limit=15):
                        logger.info(f"Policy: Skipping trend '{m_title}' - recently processed.")
                        continue

                    # Prevent "too new" movies that don't have clips yet
                    release_date = t.get("release_date")
                    if release_date and self._is_too_new_for_clips(release_date):
                        logger.info(f"Policy: Skipping trend '{m_title}' - released recently/future ({release_date}), clips likely missing.")
                        continue

                    # Try to find a clip for this masterpiece
                    trend_clip = await self._find_clip_for_title(
                        video_module,
                        m_title,
                        source="Trend",
                        allow_trailer=getattr(settings, "trend_fallback_to_trailer", True),
                        tmdb_id=t.get("tmdb_id"),
                        blocked_urls=blocked_urls
                    )
                    
                    if trend_clip:
                        # Pack the rich metadata back into the clip so Enrichstep doesn't have to search again
                        trend_clip["tmdb_id"] = t.get("tmdb_id")
                        trend_clip["release_date"] = t.get("release_date")
                        trend_clip["overview"] = t.get("overview")
                        logger.success(f"Policy: Successfully found clip for trend: {m_title}")
                        return trend_clip

                logger.warning("Policy: Could not find valid clips for any current trends. Falling back to random channel selection.")
            except Exception as e:
                logger.error(f"Policy: Error processing trends: {e}")

        
        # 1. Primary fallback: channel-score based clip selection
        blocked_video_ids = {
            video_module.extract_video_id(url)
            for url in blocked_urls
            if video_module.extract_video_id(url)
        }
        attempted_urls: set[str] = set()
        attempted_video_ids: set[str] = set()

        if blocked_urls:
            logger.info(
                f"Policy: preloading {len(blocked_urls)} recently failed clip URLs into exclusion set "
                f"({settings.clip_recent_failure_cooldown_hours}h cooldown)"
            )

        for attempt in range(int(settings.clip_selection_policy_max_rounds)):
            try:
                excluded_urls = blocked_urls | attempted_urls
                excluded_video_ids = blocked_video_ids | attempted_video_ids
                clip = await video_module.pick_random_channel_clip(
                    excluded_urls=list(excluded_urls),
                    excluded_video_ids=list(excluded_video_ids),
                )
                url = clip["url"]
                video_id = clip.get("id") or clip.get("video_id") or video_module.extract_video_id(url)

                # Double-check Registry (should already be filtered by use-case)
                if video_id and self.registry.is_clip_processed(video_id):
                    logger.warning(f"Policy: Skipping {video_id} (slipped through use-case filter)")
                    attempted_urls.add(url)
                    if video_id:
                        attempted_video_ids.add(video_id)
                    continue

                # Check Failure Tracker
                if self.tracker.is_exhausted(url, FailureType.CLIP_UNAVAILABLE):
                    logger.debug(f"Policy: Skipping {video_id} (exhausted: CLIP_UNAVAILABLE)")
                    attempted_urls.add(url)
                    if video_id:
                        attempted_video_ids.add(video_id)
                    continue
                if self.tracker.is_exhausted(url, FailureType.OCR_DIRTY):
                    logger.debug(f"Policy: Skipping {video_id} (exhausted: OCR_DIRTY)")
                    attempted_urls.add(url)
                    if video_id:
                        attempted_video_ids.add(video_id)
                    continue
                if self.tracker.is_exhausted(url, FailureType.VALIDATION_FAILED):
                    logger.debug(f"Policy: Skipping {video_id} (exhausted: VALIDATION_FAILED)")
                    attempted_urls.add(url)
                    if video_id:
                        attempted_video_ids.add(video_id)
                    continue
                if self.tracker.is_exhausted(url, FailureType.DUPLICATE_VISUAL):
                    logger.debug(f"Policy: Skipping {video_id} (exhausted: DUPLICATE_VISUAL)")
                    attempted_urls.add(url)
                    if video_id:
                        attempted_video_ids.add(video_id)
                    continue

                # Diversity Check: Ensure we haven't processed a very similar title recently
                title = clip.get("title", "")
                if title:
                    recent_titles = self.registry.get_recent_titles(limit=10)
                    from difflib import SequenceMatcher
                    
                    is_similar = False
                    for recent in recent_titles:
                        # 1. Substring check (Robust for "Matrix" vs "The Matrix Scene")
                        if len(recent) > 4 and (recent.lower() in title.lower() or title.lower() in recent.lower()):
                            logger.warning(
                                f"Policy: Skipping {video_id} - Title '{title}' contains recent movie '{recent}'"
                            )
                            is_similar = True
                            break

                        # 2. Fuzzy match
                        similarity = SequenceMatcher(None, title.lower(), recent.lower()).ratio()
                        if similarity > 0.7:  # 70% match threshold
                            logger.warning(
                                f"Policy: Skipping {video_id} - Title '{title}' is too similar to recent '{recent}' ({similarity:.2f})"
                            )
                            is_similar = True
                            break
                    
                    if is_similar:
                        attempted_urls.add(url)
                        if video_id:
                            attempted_video_ids.add(video_id)
                        continue

                logger.success(f"Policy: Selected fresh clip {video_id} (attempt {attempt+1}/{settings.clip_selection_policy_max_rounds})")
                return clip
            except Exception as e:
                logger.warning(f"Random selection attempt {attempt+1} failed: {e}")
                continue

    async def _find_clip_for_title(self, video_module, movie_title: str, source: str, allow_trailer: bool = False, tmdb_id: int = None, blocked_urls: set[str] = None) -> Optional[Dict]:
        """
        Helper: Find a valid clip for a specific movie title.
        """
        try:
            logger.debug(f"{source}: Calling find_clean_clip for '{movie_title}' (allow_trailer={allow_trailer}, tmdb_id={tmdb_id})")
            # Search for a clean clip (optionally falling back to trailer)
            clip_url = await video_module.find_clean_clip(movie_title, allow_trailer=allow_trailer, tmdb_id=tmdb_id)
            logger.debug(f"{source}: find_clean_clip returned: {clip_url!r} for '{movie_title}'")
            if not clip_url:
                logger.warning(f"{source}: No clean clip (or trailer) found for '{movie_title}'")
                return None

            if blocked_urls and clip_url in blocked_urls:
                logger.warning(f"{source}: Clip {clip_url} recently failed (cooldown active). Skipping.")
                return None

            # Validate it's not a duplicate
            clip_info = video_module.get_clip_info(clip_url)
            
            # Normalize channel
            uploader = clip_info.get("uploader", "") or clip_info.get("channel", "")
            if hasattr(video_module, "normalize_channel_to_url"):
                normalized_channel = video_module.normalize_channel_to_url(uploader)
                if normalized_channel:
                    clip_info["channel"] = normalized_channel

            vid_id = clip_info.get("id")
            if vid_id and self.registry.is_clip_processed(vid_id):
                logger.info(f"Registry: {source} clip {vid_id} already processed. Skipping.")
                return None
            
            # Check tracker
            quality_failure_types = [FailureType.OCR_DIRTY, FailureType.VALIDATION_FAILED]
            if self.tracker.has_any_failure(clip_url, quality_failure_types):
                 logger.warning(f"{source}: Clip {clip_url} previously failed quality checks. Skipping.")
                 return None

            # Inject the search-intent title so downstream steps can use it reliably
            clip_info["search_movie_title"] = movie_title
            
            return clip_info

        except Exception as e:
            logger.error(f"{source}: Failed to find clip for '{movie_title}': {e}")
            return None
