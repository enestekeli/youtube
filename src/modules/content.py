"""
Content generation using OpenAI

V2 Features:
- Prompt validation & versioning
- Real-time cost tracking
- Consistent hook variants
"""

import re
from typing import List, Optional
from openai import AsyncOpenAI
from loguru import logger

from config.settings import settings
from utils.retry import async_retry_on_api_error
from utils.prompt_validator import get_prompt_validator
from utils.cost_tracker import get_cost_tracker
from utils.cost_tracker import BudgetExceededError
from utils.rate_limiter import wait_for_rate_limit


class ContentGenerator:
    """OpenAI-based content generator with validation & cost tracking"""

    def __init__(self):
        if settings.opencode_go_enabled and settings.opencode_go_api_key:
            api_key = settings.opencode_go_api_key
            if api_key.startswith("opencode-go-"):
                api_key = api_key[len("opencode-go-"):]
            self.client = AsyncOpenAI(
                api_key=api_key,
                base_url=settings.opencode_go_base_url,
                timeout=180.0,
                max_retries=1,
            )
            self.model = settings.opencode_go_model
            logger.info(f"ContentGenerator: Using OpenCode Go ({self.model})")
        else:
            self.client = AsyncOpenAI(api_key=settings.openai_api_key)
            self.model = settings.openai_model
            logger.info(f"ContentGenerator: Using OpenAI ({self.model})")

        self.prompt_validator = get_prompt_validator()
        self.cost_tracker = get_cost_tracker()

    # Variant-specific hook instructions for A/B testing
    HOOK_VARIANTS = {
        "direct_question": (
            "Open with a question that assumes the viewer already loves this movie and challenges their knowledge. "
            "Example patterns: 'What did [character name] hide in every single scene?', "
            "'Why did the director refuse to film the ending?', "
            "'Can you spot the mistake the crew left in on purpose?' "
            "Make them feel like they're being tested, not lectured."
        ),
        "specific_number": (
            "Open with a hyper-specific number or statistic about this movie's production. "
            "Example patterns: 'The director filmed this scene [X] times before getting it right.', "
            "'[Actor name] trained [X] months for a role that lasted [Y] seconds on screen.', "
            "'Only [X]% of viewers ever notice this.' "
            "Specificity signals credibility and stops the scroll."
        ),
        "hidden_detail": (
            "Open by revealing a hidden detail or Easter egg that was deliberately placed by the filmmakers — "
            "something the viewer probably missed even after multiple watches. "
            "Example patterns: 'In every single scene, [character] is secretly...', "
            "'The director hid a clue in the background that reveals the ENTIRE plot.', "
            "'This tiny detail changes EVERYTHING you thought about [movie].' "
            "Make them feel like they're being let in on a filmmaker secret."
        ),
        "banned_scene": (
            "Open by revealing that a specific scene was censored, banned, or almost removed — "
            "then explain what made it so dangerous. "
            "Example patterns: 'This scene was BANNED in [country] for a reason nobody expected.', "
            "'They had to CUT this scene because test audiences couldn't handle it.', "
            "'[Actor] REFUSED to film this scene as written — here's what happened instead.' "
            "The forbidden/controversial angle triggers immediate curiosity."
        ),
        "shock_value": (
            "Open with the single most shocking production fact about this specific movie. "
            "Lead with the consequence before the cause: 'The entire cast almost quit...' or "
            "'This scene was banned in 11 countries...' — then explain why. "
            "Make the first 3 words impossible to scroll past."
        ),
        "false_assumption": (
            "Open by challenging a common assumption about this movie, then flip it with a verified fact. "
            "Example patterns: 'Everyone thinks this scene was improvised... it wasn't.', "
            "'Most fans blamed the actor, but the real reason was the director.'"
        ),    }

    @async_retry_on_api_error(max_attempts=settings.openai_api_retry_attempts)
    async def generate_trivia(
        self,
        title: str,
        overview: str,
        hook_variant: str = "direct_question",
        run_id: str = None,
        trivia_facts: Optional[List[str]] = None,
        clip_title: Optional[str] = None,
    ) -> str:
        """
        Generate trivia text for a movie.

        Args:
            title: Movie title
            overview: Movie overview
            hook_variant: A/B test variant for hook style
            run_id: Pipeline run ID (for cost tracking)
            trivia_facts: Verified real facts from IMDB/Wikipedia (prevents hallucination)

        Returns:
            Cleaned trivia text
        """
        if settings.viral_hooks_enabled:
            hook_instruction = self.HOOK_VARIANTS.get(
                hook_variant, self.HOOK_VARIANTS["direct_question"]
            )
        else:
            hook_instruction = "Start directly with the fact."

        # Gerçek fact'ler varsa prompt'a ekle
        facts_block = self._build_facts_block(trivia_facts)

        clip_context_block = ""
        if clip_title:
            clip_context_block = f"BACKGROUND VIDEO SCENE/CONTEXT:\nThe underlying video clip is titled or represents: '{clip_title}'. If possible, casually tie the hook or the events to this specific scene/context."

        try:
            prompt = self.prompt_validator.render(
                "trivia",
                title=title,
                overview=overview or "",
                hook_instruction=hook_instruction,
                facts_block=facts_block,
                clip_context_block=clip_context_block,
            )
        except Exception as e:
            logger.warning(f"Prompt validation failed, using fallback: {e}")
            prompt = settings.trivia_prompt_template.format(
                title=title,
                overview=overview or "",
                hook_instruction=hook_instruction,
                facts_block=facts_block,
                clip_context_block=clip_context_block,
            )

        fact_count = len(trivia_facts) if trivia_facts else 0
        logger.info(f"Generating viral trivia for: {title} ({fact_count} real facts available)")
        await wait_for_rate_limit("openai")

        response = await self.client.chat.completions.create(
            model=self.model,
            messages=[
                {"role": "system", "content": (
                    "You are an elite YouTube Shorts scriptwriter specializing in movie trivia. "
                    "Your scripts consistently achieve 85%+ average view duration because every sentence serves retention. "
                    "You write with SPECIFICITY — real names, real numbers, real scenes — never vague claims. "
                    "You understand that the YouTube algorithm rewards: loop replays, comments, and shares. "
                    "You engineer each script to trigger all three: loop closes (rewatch triggers), controversy or surprise (share triggers), and a specific comment-bait question (comment triggers). "
                    "NEVER use platform names ('Netflix', 'HBO'), generic calls-to-action ('subscribe for more', 'like and subscribe'), or unverifiable claims. "
                    "Output ONLY the narration text — no labels, no stage directions, no formatting."
                )},
                {"role": "user", "content": prompt}
            ],
            temperature=float(settings.openai_chat_temperature),
        )

        raw_text = response.choices[0].message.content

        # 🆕 Track API cost
        if run_id:
            try:
                usage = response.usage
                cost = self.cost_tracker.record_openai_call(
                    run_id=run_id,
                    input_tokens=usage.prompt_tokens,
                    output_tokens=usage.completion_tokens,
                    model=self.model
                )
                logger.debug(f"OpenAI call cost: ${cost:.6f} ({usage.total_tokens} tokens)")
            except BudgetExceededError:
                raise
            except Exception as e:
                logger.warning(f"Cost tracking failed: {e}")

        logger.debug(f"Raw GPT output: {raw_text}")

        # Clean the text
        cleaned = self.clean_text(raw_text)

        logger.success(f"Generated trivia: {cleaned[:50]}...")
        return cleaned

    async def detect_genre(self, title: str) -> str:
        """
        AI Fallback: Detect movie genre from title using GPT
        """
        logger.info(f"AI Genre Fallback for: {title}")
        
        prompt = (
            f"Determine the primary genre for the movie: '{title}'.\n"
            f"Choose ONLY ONE from this list: Action, Comedy, Drama, Horror, Sci-Fi, Thriller, Fantasy, War, Crime, Mystery.\n"
            "Return only the genre name. No metadata, no sentences."
        )
        
        try:
            await wait_for_rate_limit("openai")
            response = await self.client.chat.completions.create(
                model=self.model,
                messages=[
                    {"role": "system", "content": "You are a movie database assistant."},
                    {"role": "user", "content": prompt}
                ],
                temperature=0.3,
                max_tokens=10
            )
            
            genre = response.choices[0].message.content.strip().lower()
            valid_genres = ["action", "comedy", "drama", "horror", "sci-fi", "thriller", "fantasy", "war", "crime", "mystery"]
            for vg in valid_genres:
                if vg in genre:
                    logger.success(f"AI Detected Genre: {vg}")
                    return vg
            
            return "drama"
        except Exception:
            return "drama"

    @staticmethod
    def _build_facts_block(trivia_facts: Optional[List[str]]) -> str:
        """
        Gerçek trivia fact'lerinden prompt'a eklenecek metin bloğunu oluşturur.

        Fact varsa: GPT'ye bunları kullanması emredilir (hallucination engeli).
        Fact yoksa: Boş string döner, GPT genel bilgisini kullanır.
        """
        if not trivia_facts:
            return (
                "No verified facts available. Use your general knowledge about this film, "
                "but only state things that are widely documented. "
                "If you are uncertain about a specific claim, write it as 'reportedly' or 'according to cast interviews'."
            )
        numbered = "\n".join(f"{i+1}. {fact}" for i, fact in enumerate(trivia_facts[:8]))
        return (
            f"VERIFIED REAL FACTS (sourced from IMDB/Wikipedia — use these as your primary material):\n"
            f"{numbered}\n\n"
            "STRICT RULE: Build your script using ONLY facts from the list above. "
            "You may rephrase and combine them for narrative flow, but do NOT add any detail "
            "that is not present in the list. If a fact mentions a specific number or name, "
            "keep it exactly as stated."
        )

    @staticmethod
    def clean_text(text: str) -> str:
        """
        Clean trivia text

        Args:
            text: Raw text from GPT

        Returns:
            Cleaned text
        """
        # Replace literal \n and actual newlines with space
        text = text.replace("\\n", " ").replace("\n", " ").replace("\r", " ")

        # Remove asterisks
        text = text.replace("*", "")

        # Remove extra whitespace
        text = re.sub(r'\s+', ' ', text).strip()

        return text

    async def close(self) -> None:
        """Release API client resources to avoid hanging process on exit."""
        try:
            await self.client.close()
        except Exception:
            pass

