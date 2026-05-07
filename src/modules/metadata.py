"""
Metadata generation for YouTube videos
"""

from typing import Dict, List
import re
import unicodedata

from loguru import logger
from openai import AsyncOpenAI

from config.settings import settings
from utils.rate_limiter import wait_for_rate_limit


class MetadataGenerator:
    """Generate YouTube metadata (title, description, tags)"""

    TITLE_VARIANTS = {
        "negative_title": (
            "Create a title using a negative spin — what went wrong, almost didn't happen, or nobody noticed."
        ),
        "curiosity_title": (
            "Create a curiosity-gap title that makes the viewer feel they're missing crucial info."
        ),
        "question_title": (
            "Create an open-ended question title that challenges the viewer's knowledge."
        ),
        "list_title": (
            "Create a list-format title with a count (e.g. '3 Details', '5 Seconds') — numbers in titles boost CTR."
        ),
        "vs_title": (
            "Create a title using contrast/comparison — what was expected vs. what actually happened, "
            "or how two versions differ. Creates natural curiosity through opposition."
        ),
    }

    def __init__(self):
        if settings.opencode_go_enabled and settings.opencode_go_api_key:
            api_key = settings.opencode_go_api_key
            if api_key.startswith("opencode-go-"):
                api_key = api_key[len("opencode-go-"):]
            self.client = AsyncOpenAI(
                api_key=api_key,
                base_url=settings.opencode_go_base_url,
                timeout=60.0,
            )
            self.model = settings.opencode_go_model
        else:
            self.client = AsyncOpenAI(api_key=settings.openai_api_key)
            self.model = settings.openai_model

    async def generate(self, movie_details: Dict, trivia_text: str, title_variant: str = "negative_title", description_variant: str = "question_desc") -> Dict:
        """
        Generate complete YouTube metadata

        Args:
            movie_details: Movie information from TMDB
            trivia_text: Generated trivia text
            title_variant: A/B test variant for title style
            description_variant: A/B test variant for description style

        Returns:
            Dictionary with title, description, and tags
        """
        logger.info("Generating YouTube metadata...")

        title = await self._generate_title(movie_details, trivia_text, title_variant)
        description = self._generate_description(movie_details, trivia_text, description_variant)
        tags = self._generate_tags(movie_details)

        metadata = {
            "title": title,
            "description": description,
            "tags": tags,
        }
        metadata = self._sanitize_metadata_payload(metadata)

        logger.success("Metadata generated")
        logger.debug(f"Title: {metadata.get('title', '')}")
        return metadata

    def _sanitize_metadata_payload(self, payload: Dict) -> Dict:
        """Normalize title/description/tags before file write to prevent mojibake artifacts."""
        clean = dict(payload)
        clean["title"] = self._sanitize_mojibake(str(clean.get("title", "")))
        clean["description"] = self._sanitize_mojibake(str(clean.get("description", "")))

        tags = clean.get("tags", [])
        if isinstance(tags, list):
            clean["tags"] = [self._sanitize_mojibake(str(tag)) for tag in tags if str(tag).strip()]
        else:
            clean["tags"] = []

        return clean

    async def _generate_title(self, movie_details: Dict, trivia_text: str, title_variant: str = "negative_title") -> str:
        """Generate catchy YouTube Shorts title with movie name for SEO"""

        movie_title = movie_details.get("title", "")
        hook = (
            trivia_text.split('?')[0] + '?'
            if '?' in trivia_text else trivia_text[: int(settings.metadata_title_hook_preview_chars)]
        )

        variant_instruction = self.TITLE_VARIANTS.get(
            title_variant, self.TITLE_VARIANTS["negative_title"]
        )

        variant_examples = {
            "negative_title": '"The Scene The Dark Knight Almost Deleted #Shorts"',
            "curiosity_title": '"The Secret Scene That Changed Inception Forever #Shorts"',
            "question_title": '"Why Did The Director Film The Ending Twice? #Shorts"',
            "list_title": '"3 Details In The Matrix Nobody Noticed #Shorts"',
            "vs_title": '"What Nolan Wrote vs What The Actors Actually Did #Shorts"',
        }
        example = variant_examples.get(title_variant, variant_examples["negative_title"])

        prompt = f"""Create a catchy YouTube Shorts title for this movie trivia.

Movie: {movie_title}
Trivia Hook: {hook}

Style Instruction: {variant_instruction}

Requirements:
- Maximum {int(settings.metadata_title_max_chars)} characters (STRICT!)
- Include #Shorts at the end
- MUST include the movie name naturally in the title
- MUST include the movie name exactly (or obvious close form): {movie_title}
- Clickbait but honest — the title must reflect what's actually in the video
- NO emojis
- Short, punchy action phrase + movie name

Example for this style: {example}

Generate ONLY the title, nothing else:"""

        await wait_for_rate_limit("openai")
        response = await self.client.chat.completions.create(
            model=self.model,
            messages=[{"role": "user", "content": prompt}],
            temperature=float(settings.openai_chat_temperature),
            max_tokens=int(settings.openai_metadata_max_tokens),
        )

        title = response.choices[0].message.content.strip()
        title = self._sanitize_mojibake(title)

        suffix = " #Shorts"
        if "#shorts" not in title.lower():
            title = f"{title}{suffix}"
        else:
            base = title.replace("#Shorts", "").replace("#shorts", "").strip()
            title = f"{base}{suffix}"

        if len(title) > int(settings.metadata_title_max_chars):
            base = title[:-len(suffix)].strip()
            max_base = max(1, int(settings.metadata_title_max_chars) - len(suffix))
            base = base[:max_base].rstrip()
            title = f"{base}{suffix}"

        title = self._enforce_movie_name(title, movie_title)
        title = self._apply_niche_filter(title, movie_title)

        return self._sanitize_mojibake(title)

    @staticmethod
    def _enforce_movie_name(title: str, movie_title: str) -> str:
        if not movie_title:
            return title
        t_low = title.lower()
        if movie_title.lower() in t_low:
            return title
        suffix = " #Shorts"
        base = title.replace(suffix, "").strip()
        updated = f"{movie_title}: {base}".strip(": ")
        if not updated.endswith("#Shorts"):
            updated = f"{updated}{suffix}"
        if len(updated) > int(settings.metadata_title_max_chars):
            max_base = max(1, int(settings.metadata_title_max_chars) - len(suffix))
            updated = f"{updated[:-len(suffix)][:max_base].rstrip()}{suffix}"
        return updated

    @staticmethod
    def _apply_niche_filter(title: str, movie_title: str) -> str:
        lowered = title.lower()
        blocked = [k.lower().strip() for k in settings.metadata_block_keywords if str(k).strip()]
        if not any(k in lowered for k in blocked):
            return title

        suffix = " #Shorts"
        safe_base = f"{movie_title}: Behind-The-Scenes Secret".strip(": ")
        max_base = max(1, int(settings.metadata_title_max_chars) - len(suffix))
        safe_base = safe_base[:max_base].rstrip()
        return f"{safe_base}{suffix}"

    def _generate_description(self, movie_details: Dict, trivia_text: str, variant: str = "question_desc") -> str:
        """Generate YouTube description with A/B variant style"""

        short_description = self._sanitize_mojibake(trivia_text)
        production_company = movie_details.get('production_company')
        if production_company:
            production_company = self._sanitize_mojibake(str(production_company))
            copyright_line = f"Footage Courtesy Of {production_company}"
        else:
            copyright_line = "All footage used under fair use"

        movie_title = movie_details.get("title", "this film")

        variant_bodies = {
            "question_desc": (
                f"{short_description}\n\n"
                f"Which fact about {movie_title} surprised you the most? Let us know in the comments! 👇\n\n"
            ),
            "story_desc": (
                f"The story behind {movie_title} is crazier than the movie itself.\n\n"
                f"{short_description}\n\n"
            ),
            "teaser_desc": (
                f"You probably missed this about {movie_title}...\n\n"
                f"{short_description}\n\n"
                f"Watch till the end for the most shocking detail.\n\n"
            ),
            "bullet_desc": (
                f"{short_description}\n\n"
                f" About {movie_title}:\n"
                f" Hidden production detail\n"
                f" What the cast didn't tell you\n"
                f" The scene that almost didn't happen\n\n"
            ),
        }

        body = variant_bodies.get(variant, variant_bodies["question_desc"])

        description = f"""{body}
{copyright_line}

This video is created for educational and entertainment purposes. No copyright infringement intended. All rights belong to their respective owners. This content falls under fair use guidelines for commentary and criticism.

#MovieTrivia #Shorts #MovieFacts #Cinema
"""
        return self._sanitize_mojibake(description)

    @staticmethod
    def _mojibake_score(text: str) -> int:
        bad_tokens = ("Ã", "Â", "â", "ğŸ", "Ä", "Å", "�")
        return sum(text.count(token) for token in bad_tokens)

    @classmethod
    def _has_mojibake(cls, text: str) -> bool:
        if not text:
            return False
        if cls._mojibake_score(text) > 0:
            return True
        return bool(re.search(r"[\u011f\u0178].{1,4}[\u0080-\u00ff]", text))

    @classmethod
    def _repair_mojibake(cls, text: str) -> str:
        """
        Attempt to recover UTF-8 text that was decoded with a wrong single-byte encoding.
        Tries common encodings seen in metadata artifacts.
        """
        best = text
        best_score = cls._mojibake_score(text)

        for _ in range(3):
            improved = False
            for enc in ("cp1254", "cp1252", "latin1"):
                try:
                    candidate = best.encode(enc).decode("utf-8")
                except Exception:
                    continue

                cand_score = cls._mojibake_score(candidate)
                if cand_score < best_score:
                    best = candidate
                    best_score = cand_score
                    improved = True

            if not improved:
                break

        return best

    @classmethod
    def _sanitize_mojibake(cls, text: str) -> str:
        """Best-effort cleanup for common mojibake artifacts."""
        if not text:
            return text

        if cls._has_mojibake(text):
            text = cls._repair_mojibake(text)

        replacements = {
            "Ã¢Â­Â": "\u2B50",
            "â€™": "'",
            "â€˜": "'",
            "â€œ": '"',
            "â€\x9d": '"',
            "â€”": "-",
            "â€“": "-",
            "â€¦": "...",
            "\u011f\u0178\u00a4\u00ab": "\U0001F92B",  # 🤫
            "\u011f\u0178\u008e\u00ac": "\U0001F3AC",  # 🎬
            "\u011f\u0178\u201c\u2026": "\U0001F4C5",  # 📅
            "\u011f\u0178\u008e\u00ad": "\U0001F3AD",  # 🎭
            "\u00e2\u00ad\u0090": "\u2B50",            # ⭐
            "\u200b": "",
            "\ufeff": "",
            "\xa0": " ",
            "Â": "",
        }
        for bad, good in replacements.items():
            text = text.replace(bad, good)

        text = unicodedata.normalize("NFC", text)
        text = re.sub(r"[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f-\u009f]", "", text)

        cleaned_lines = [" ".join(line.split()) for line in text.splitlines()]
        return "\n".join(cleaned_lines).strip()

    def _generate_tags(self, movie_details: Dict) -> List[str]:
        """Generate YouTube tags optimized for discoverability"""

        tags = [
            "movie trivia",
            "behind the scenes",
            "shorts",
            "movie facts",
            "film secrets",
            "movie details",
            "did you know",
            "movie easter eggs",
        ]

        title = movie_details.get('title', '')
        if title:
            clean_title = self._sanitize_mojibake(str(title))
            tags.append(clean_title)
            tags.append(clean_title.replace(' ', ''))
            tags.append(f"{clean_title} facts")
            tags.append(f"{clean_title} behind the scenes")
            tags.append(f"{clean_title} trivia")

        # Yıl tag'i (release_date'ten)
        release_date = movie_details.get('release_date', '')
        if release_date and len(str(release_date)) >= 4:
            year = str(release_date)[:4]
            tags.append(year)
            if title:
                tags.append(f"{self._sanitize_mojibake(str(title))} {year}")

        # Prodüksiyon şirketi
        production_company = movie_details.get('production_company', '')
        if production_company:
            tags.append(self._sanitize_mojibake(str(production_company)).lower())

        # Tür tag'leri
        genres = movie_details.get('genres', [])
        for genre in genres:
            if isinstance(genre, dict):
                genre_name = self._sanitize_mojibake(str(genre.get('name', '')))
            else:
                genre_name = self._sanitize_mojibake(str(genre))

            if genre_name:
                tags.append(genre_name.lower())
                tags.append(f"{genre_name.lower()} movie")

        # Tekrarları kaldır, boşları filtrele
        seen = set()
        unique_tags = []
        for tag in tags:
            tag = tag.strip()
            if tag and tag.lower() not in seen:
                seen.add(tag.lower())
                unique_tags.append(tag)

        return unique_tags[:12]

    async def close(self) -> None:
        """Release API client resources to avoid hanging process on exit."""
        try:
            await self.client.close()
        except Exception:
            pass
