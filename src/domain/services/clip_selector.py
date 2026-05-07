"""Clip selection service - Weighted random selection logic"""
import random
import math
from typing import List, Optional
from domain.entities import Clip, Channel
from config.settings import settings


class ClipSelector:
    """
    Domain service for selecting clips

    Implements weighted selection using Efraimidis-Spirakis algorithm
    """

    @staticmethod
    def select_random_clip(clips: List[Clip]) -> Optional[Clip]:
        """
        Select a random clip from list

        Args:
            clips: List of available clips

        Returns:
            Random clip or None if list is empty
        """
        if not clips:
            return None
        return random.choice(clips)

    @staticmethod
    def score_clip(
        clip: Clip,
        channel_weight: float = 1.0,
        rank_in_channel: int = 0
    ) -> float:
        """
        Heuristic quality score for clip selection.

        Higher is better. Uses:
        - title quality signals
        - channel trust weight
        - channel recency proxy (earlier listing index = fresher)
        """
        title = (clip.title or "").lower()
        score = float(settings.clip_selector_base_score)

        positive_keywords = dict(settings.clip_selector_positive_keywords or {})
        negative_keywords = dict(settings.clip_selector_negative_keywords or {})

        for key, value in positive_keywords.items():
            if key in title:
                score += value
        for key, value in negative_keywords.items():
            if key in title:
                score += value

        if clip.movie_title and clip.movie_title.strip().lower() != title:
            score += float(settings.clip_selector_movie_title_bonus)

        if len(title) > int(settings.clip_selector_long_title_threshold):
            score -= float(settings.clip_selector_long_title_penalty)

        recency_bonus = max(0.0, 1.0 - (rank_in_channel / float(settings.clip_selector_recency_divisor)))
        score += float(settings.clip_selector_recency_bonus_scale) * recency_bonus

        score *= max(float(settings.clip_selector_min_channel_weight), channel_weight)
        return score

    @staticmethod
    def select_from_ranked(
        ranked: List[tuple[float, Clip, Channel]],
        top_k: int = settings.clip_selection_top_k,
        exploration_rate: float = settings.clip_selection_exploration_rate
    ) -> Optional[tuple[Clip, Channel, float]]:
        """
        Select from ranked candidates.
        - Sort by score desc
        - Pick best by default
        - With exploration_rate, pick random clip within top_k
        """
        if not ranked:
            return None

        ordered = sorted(ranked, key=lambda x: x[0], reverse=True)
        k = max(1, min(top_k, len(ordered)))
        exploration_rate = max(0.0, min(1.0, exploration_rate))

        if random.random() < exploration_rate:
            score, clip, channel = random.choice(ordered[:k])
            return clip, channel, score

        score, clip, channel = ordered[0]
        return clip, channel, score

    @staticmethod
    def weighted_shuffle_channels(
        channels: List[Channel],
        fallback_last: List[str] = None
    ) -> List[Channel]:
        """
        Shuffle channels with weights (Efraimidis-Spirakis algorithm)

        Channels with higher weights appear earlier in shuffled list

        Args:
            channels: List of channels to shuffle
            fallback_last: Channel URLs to force to end of list

        Returns:
            Shuffled list of channels (weighted)

        Algorithm:
            For each channel with weight w:
                key = -log(random()) / w
            Sort by key (ascending)

        Properties:
            - Higher weight → smaller expected key → earlier position
            - Randomness preserved (not deterministic)
            - No replacement (each channel appears once)
        """
        if not channels:
            return []

        # Separate fallback channels
        fallback_urls = set(fallback_last or [])
        base_channels = [c for c in channels if c.url not in fallback_urls]
        fallback_channels = [c for c in channels if c.url in fallback_urls]

        # Weighted shuffle for base channels
        items = []
        for channel in base_channels:
            weight = channel.weight
            if weight <= 0:
                weight = float(settings.clip_selector_min_weight_fallback)  # Minimum weight

            # Efraimidis-Spirakis key
            key = -math.log(random.random()) / weight
            items.append((key, channel))

        # Sort by key (ascending)
        items.sort(key=lambda x: x[0])
        shuffled_base = [channel for _, channel in items]

        # Fallback channels go last
        return shuffled_base + fallback_channels

    @staticmethod
    def filter_by_uploader(
        clips: List[Clip],
        trusted_keywords: List[str]
    ) -> List[Clip]:
        """
        Filter clips by uploader keywords

        Args:
            clips: List of clips to filter
            trusted_keywords: Case-insensitive keywords to match

        Returns:
            Filtered clips matching at least one keyword
        """
        if not trusted_keywords:
            return clips

        keywords_lower = [k.lower() for k in trusted_keywords]
        filtered = []

        for clip in clips:
            channel_lower = clip.channel.lower()
            if any(keyword in channel_lower for keyword in keywords_lower):
                filtered.append(clip)

        return filtered

    @staticmethod
    def select_best_match(
        clips: List[Clip],
        preferred_uploader: Optional[str] = None
    ) -> Optional[Clip]:
        """
        Select best matching clip

        Priority:
        1. Preferred uploader match (if specified)
        2. First clip in list

        Args:
            clips: List of clips
            preferred_uploader: Preferred channel name (optional)

        Returns:
            Best matching clip or None
        """
        if not clips:
            return None

        if preferred_uploader:
            preferred_lower = preferred_uploader.lower()
            for clip in clips:
                if preferred_lower in clip.channel.lower():
                    return clip

        # Fallback to first clip
        return clips[0]
