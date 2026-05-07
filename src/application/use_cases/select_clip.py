"""Select clip use case"""
import re
from difflib import SequenceMatcher
from typing import List
from loguru import logger

from domain.entities import Clip, Channel
from domain.repositories import ClipRepository
from domain.services import ClipSelector, TitleParser
from application.dto import SelectClipRequest, SelectClipResponse
from database.registry import VideoRegistry


class SelectRandomClipUseCase:
    """
    Use case: Select the best clip candidate from channels

    Workflow:
    1. Weighted shuffle channels
    2. For each channel (in order):
        a. Fetch clips
        b. Apply filters (including registry deduplication)
        c. Parse movie titles
        d. Score clip candidates
    3. Return selected clip
    """

    def __init__(
        self,
        clip_repository: ClipRepository,
        clip_selector: ClipSelector,
        title_parser: TitleParser,
        registry: VideoRegistry = None
    ):
        """
        Initialize use case

        Args:
            clip_repository: Repository for clip data access
            clip_selector: Service for clip selection logic
            title_parser: Service for title parsing
            registry: Registry for deduplication (optional)
        """
        self.clip_repo = clip_repository
        self.clip_selector = clip_selector
        self.title_parser = title_parser
        self.registry = registry or VideoRegistry()

    async def execute(
        self,
        request: SelectClipRequest
    ) -> SelectClipResponse:
        """
        Execute clip selection

        Args:
            request: Selection request with channels

        Returns:
            SelectClipResponse with selected clip

        Raises:
            NoClipsAvailableError: If no clips found in any channel
        """
        # Weighted shuffle channels
        shuffled_channels = self.clip_selector.weighted_shuffle_channels(
            channels=request.channels,
            fallback_last=request.fallback_last_urls
        )

        logger.info(f"Selecting clip from {len(shuffled_channels)} channels (with registry deduplication)")
        excluded_urls = {u for u in request.excluded_urls if u}
        excluded_video_ids = {vid for vid in request.excluded_video_ids if vid}

        # Aggregate candidates from channels (instead of early random pick)
        ranked_candidates: List[tuple[float, Clip, Channel]] = []
        total_clips_fetched = 0
        total_clips_skipped = 0
        total_clips_excluded = 0
        total_clips_skipped_movie_repeat = 0
        recent_titles = self.registry.get_recent_titles(limit=30) if hasattr(self.registry, "get_recent_titles") else []

        # Try each channel in order
        for channel in shuffled_channels:
            try:
                clips = await self._fetch_and_filter_clips(
                    channel=channel,
                    max_count=request.max_videos_per_channel
                )

                if not clips:
                    logger.warning(f"No clips found in channel: {channel.name}")
                    continue

                total_clips_fetched += len(clips)

                # Parse movie titles for all clips
                clips_with_titles = self._parse_movie_titles(clips)

                # Filter out already processed clips BEFORE scoring
                fresh_clips = []
                for clip in clips_with_titles:
                    if clip.video_id and self.registry.is_clip_processed(clip.video_id):
                        logger.debug(f"UseCase: Skipping {clip.video_id} (already processed)")
                        total_clips_skipped += 1
                        continue
                    if self._matches_recent_movie(clip, recent_titles):
                        logger.debug(
                            f"UseCase: Skipping {clip.video_id or clip.url} "
                            f"(recent_movie_repeat: {clip.movie_title or clip.title})"
                        )
                        total_clips_skipped_movie_repeat += 1
                        continue
                    if clip.url in excluded_urls:
                        logger.debug(f"UseCase: Skipping {clip.video_id or clip.url} (excluded_url)")
                        total_clips_excluded += 1
                        continue
                    if clip.video_id and clip.video_id in excluded_video_ids:
                        logger.debug(f"UseCase: Skipping {clip.video_id} (excluded_video_id)")
                        total_clips_excluded += 1
                        continue
                    fresh_clips.append(clip)

                if not fresh_clips:
                    logger.warning(f"All {len(clips_with_titles)} clips from {channel.name} already processed")
                    continue

                logger.debug(f"Channel {channel.name}: {len(fresh_clips)}/{len(clips_with_titles)} fresh clips")

                # Score only fresh clips
                for idx, clip in enumerate(fresh_clips):
                    base_score = self.clip_selector.score_clip(
                        clip=clip,
                        channel_weight=channel.weight,
                        rank_in_channel=idx,
                    )
                    quality_bonus = self._quality_title_bonus(clip.title)
                    score = base_score + quality_bonus
                    ranked_candidates.append((score, clip, channel))

            except Exception as e:
                logger.error(f"Error fetching from {channel.name}: {e}")
                continue

        # Reduce domination by keeping only the best scored clip per movie title.
        ranked_candidates = self._dedupe_ranked_candidates_by_movie(ranked_candidates)

        logger.info(
            "Deduplication stats: "
            f"{total_clips_fetched} fetched, "
            f"{total_clips_skipped} skipped_processed, "
            f"{total_clips_skipped_movie_repeat} skipped_recent_movie, "
            f"{total_clips_excluded} skipped_excluded, "
            f"{len(ranked_candidates)} candidates"
        )

        selected = self.clip_selector.select_from_ranked(
            ranked=ranked_candidates,
            top_k=request.selection_top_k,
            exploration_rate=request.exploration_rate,
        )
        if selected:
            clip, channel, score = selected
            logger.success(
                f"Selected scored clip: {clip.movie_title} from {channel.name} "
                f"(score={score:.2f}, top_k={request.selection_top_k}, exploration={request.exploration_rate:.2f})"
            )
            return SelectClipResponse(
                clip=clip,
                source_channel=channel
            )

        # No clips found in any channel
        if total_clips_skipped > 0 or total_clips_excluded > 0:
            raise NoClipsAvailableError(
                "No fresh clips available from any channel "
                f"({total_clips_fetched} total, "
                f"{total_clips_skipped} already processed, "
                f"{total_clips_excluded} excluded)"
            )
        raise NoClipsAvailableError("No clips available from any channel")

    async def _fetch_and_filter_clips(
        self,
        channel: Channel,
        max_count: int
    ) -> List[Clip]:
        """Fetch clips and apply basic filters"""
        clips = await self.clip_repo.get_channel_clips(
            channel=channel,
            max_count=max_count
        )
        return clips

    def _quality_title_bonus(self, title: str) -> float:
        """
        Prefer higher-quality sources using title hints (4K/2160p/1440p),
        while still allowing unlabeled clips through. Minimum 1080p is
        enforced at download stage.
        """
        t = (title or "").lower()
        if any(k in t for k in ("4k", "2160p", "uhd")):
            return 18.0
        if "1440p" in t:
            return 10.0
        if "1080p" in t or "full hd" in t:
            return 4.0
        return 0.0

    def _parse_movie_titles(self, clips: List[Clip]) -> List[Clip]:
        """Parse movie titles for all clips"""
        parsed_clips = []
        for clip in clips:
            movie_title = self.title_parser.parse(clip.title)
            # Create new clip with parsed movie_title
            parsed_clip = Clip(
                url=clip.url,
                title=clip.title,
                movie_title=movie_title,
                channel=clip.channel,
                video_id=clip.video_id,
                duration=clip.duration,
                local_path=clip.local_path
            )
            parsed_clips.append(parsed_clip)
        return parsed_clips

    def _dedupe_ranked_candidates_by_movie(
        self,
        ranked: List[tuple[float, Clip, Channel]],
    ) -> List[tuple[float, Clip, Channel]]:
        """Keep only the best-scored candidate per normalized movie title."""
        best_by_movie: dict[str, tuple[float, Clip, Channel]] = {}
        unique_fallback: list[tuple[float, Clip, Channel]] = []

        for score, clip, channel in ranked:
            key = self._movie_dedupe_key(clip)
            if not key:
                unique_fallback.append((score, clip, channel))
                continue
            current = best_by_movie.get(key)
            if current is None or score > current[0]:
                best_by_movie[key] = (score, clip, channel)

        return list(best_by_movie.values()) + unique_fallback

    def _matches_recent_movie(self, clip: Clip, recent_titles: List[str]) -> bool:
        """Movie-level dedupe against recently processed titles."""
        clip_keys = [k for k in {
            self._normalize_title_for_dedupe(clip.movie_title),
            self._normalize_title_for_dedupe(clip.title),
        } if k]
        if not clip_keys:
            return False

        recent_keys = [self._normalize_title_for_dedupe(t) for t in recent_titles if t]
        recent_keys = [k for k in recent_keys if k]
        for clip_key in clip_keys:
            for recent_key in recent_keys:
                if clip_key == recent_key:
                    return True
                if len(recent_key) >= 4 and recent_key in clip_key:
                    return True
                if len(clip_key) >= 4 and clip_key in recent_key:
                    return True
                if SequenceMatcher(None, clip_key, recent_key).ratio() >= 0.88:
                    return True
        return False

    def _movie_dedupe_key(self, clip: Clip) -> str:
        return self._normalize_title_for_dedupe(clip.movie_title) or self._normalize_title_for_dedupe(clip.title)

    def _normalize_title_for_dedupe(self, title: str) -> str:
        """
        Normalize noisy YouTube clip titles so movie-level dedupe can match:
        'Brutal Party Attack Scene | SCREAM (2022) Movie CLIP 4K' -> 'scream'
        """
        t = (title or "").lower().strip()
        if not t:
            return ""

        # Prefer the most movie-like segment after separators such as "|" or "-"
        parts = [p.strip() for p in re.split(r"[|:]+", t) if p.strip()]
        if parts:
            preferred = [p for p in parts if any(ch.isdigit() for ch in p) or "movie" in p or "film" in p]
            t = (preferred[-1] if preferred else parts[-1]).strip()

        t = re.sub(r"\((19|20)\d{2}\)", " ", t)
        t = re.sub(r"\b(4k|uhd|hd|full hd|2160p|1440p|1080p|720p)\b", " ", t)
        t = re.sub(r"\b(movie|clip|scene|official|exclusive|trailer|teaser)\b", " ", t)
        t = re.sub(r"[^a-z0-9 ]+", " ", t)
        tokens = [tok for tok in t.split() if tok not in {"the", "a", "an"}]
        return " ".join(tokens[:6]).strip()


class NoClipsAvailableError(Exception):
    """No clips available from any source"""
    pass
