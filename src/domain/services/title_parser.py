"""Title parsing service - Extract movie titles from clip titles"""
import re
from dataclasses import dataclass
from typing import Optional

from config.settings import settings


@dataclass
class TitleParsingConfig:
    """Configuration for title parsing"""

    max_word_count: int = settings.title_parser_max_word_count
    word_count_score: float = settings.title_parser_word_count_score
    length_score: float = settings.title_parser_length_score
    uppercase_ratio_threshold: float = settings.title_parser_uppercase_ratio_threshold
    uppercase_bonus: float = settings.title_parser_uppercase_bonus
    blacklist_penalty: float = settings.title_parser_blacklist_penalty
    blacklist_keywords: list = None

    def __post_init__(self):
        if self.blacklist_keywords is None:
            self.blacklist_keywords = list(settings.title_parser_blacklist_keywords)


class TitleParser:
    """
    Domain service for parsing movie titles from YouTube clip titles.

    Extracts the actual movie name from titles like:
    - "The Dark Knight - Joker Interrogation Scene"
    - "Inception | Dream Scene | HD"
    - "INTERSTELLAR - Docking Scene (4K)"
    """

    def __init__(self, config: Optional[TitleParsingConfig] = None):
        self.config = config or TitleParsingConfig()

    def parse(self, clip_title: str) -> str:
        """
        Extract movie title from clip title.

        Returns the best candidate part or the original cleaned title.
        """
        if not clip_title:
            return ""

        text = re.sub(r"[\u2013\u2014]", "-", clip_title)
        original_text = text

        # Remove bracketed tags for the primary scoring text, but keep the original
        # segments so year markers like "(2023)" can still influence scoring.
        text = re.sub(r"\[[^\]]*\]", "", text)
        text = re.sub(r"\([^)]*\)", "", text)

        parts = self._split_parts(text)
        original_parts = self._split_parts(original_text)

        scored_parts: list[tuple[str, float]] = []
        for idx, part in enumerate(parts):
            raw_part = (original_parts[idx] if idx < len(original_parts) else part).strip()
            for candidate in self._expand_candidates(part):
                scored_parts.append((candidate, self._score_candidate(candidate, raw_part=raw_part)))

        if not scored_parts:
            return self._clean_candidate(clip_title) or clip_title.strip()

        best_part, _ = max(scored_parts, key=lambda x: x[1])
        return best_part

    def _split_parts(self, text: str) -> list[str]:
        """Split title into fragments using common separators."""
        # Include common mojibake dashes seen in scraped titles.
        return re.split(r"[|\-â€“â€”]", text)

    def _expand_candidates(self, text: str) -> list[str]:
        """Generate candidate variants from a title fragment."""
        base = self._clean_candidate(text)
        if not base:
            return []

        candidates = [base]
        stripped = self._strip_noise_tokens(base)
        if stripped and stripped != base:
            candidates.append(stripped)

        deduped: list[str] = []
        seen: set[str] = set()
        for candidate in candidates:
            key = candidate.lower()
            if key in seen:
                continue
            seen.add(key)
            deduped.append(candidate)
        return deduped

    def _clean_candidate(self, text: str) -> str:
        """Clean and normalize a candidate part."""
        text = text.strip()

        suffixes = list(settings.title_parser_strip_suffixes)
        for suffix in suffixes:
            if text.upper().endswith(suffix):
                text = text[: -len(suffix)].strip()

        return text

    def _strip_noise_tokens(self, text: str) -> str:
        """Remove common clip/scenario descriptors to expose the movie title."""
        cleaned = text
        cleaned = re.sub(r"\b(19|20)\d{2}\b", " ", cleaned)
        cleaned = re.sub(
            r"\b(4k|uhd|hd|1080p|720p|2160p|1440p)\b",
            " ",
            cleaned,
            flags=re.IGNORECASE,
        )
        cleaned = re.sub(
            r"\b(movie\s*clips?|movieclip?s?|clip|scene|fight|ending|trailer|teaser|official|exclusive)\b",
            " ",
            cleaned,
            flags=re.IGNORECASE,
        )
        cleaned = re.sub(r"\s+", " ", cleaned).strip(" -|:")
        return cleaned.strip()

    def _score_candidate(self, text: str, raw_part: str = "") -> float:
        """
        Score a candidate title part.

        Higher score = more likely to be the movie title.
        """
        words = text.split()
        score = 0.0

        if 1 <= len(words) <= self.config.max_word_count:
            score += self.config.word_count_score

        if len(text) <= int(settings.title_parser_length_threshold):
            score += self.config.length_score

        letters = [c for c in text if c.isalpha()]
        if letters:
            uppercase_ratio = sum(1 for c in letters if c.isupper()) / len(letters)
            if uppercase_ratio >= self.config.uppercase_ratio_threshold:
                score += self.config.uppercase_bonus

        text_lower = text.lower()
        for keyword in self.config.blacklist_keywords:
            if keyword in text_lower:
                score -= self.config.blacklist_penalty
                break

        raw_lower = (raw_part or "").lower()
        if re.search(r"\b(19|20)\d{2}\b", raw_part or ""):
            score += 2.0

        if raw_lower and raw_lower != text_lower and (
            "movie clip" in raw_lower or re.search(r"\b(19|20)\d{2}\b", raw_part or "")
        ):
            score += 1.5

        if re.search(r"\b(?:ii|iii|iv|v|vi|vii|viii|ix|x)\b", text_lower):
            score += 0.75

        return score
