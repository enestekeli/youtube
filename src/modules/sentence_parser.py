"""
Sentence parsing for trivia text with timing extraction from Deepgram transcripts.

Supports NLTK sentence tokenization with regex fallback for reliability.
"""

from typing import List, Tuple, Optional
import re
from difflib import SequenceMatcher
from loguru import logger


class SentenceParser:
    """Parse trivia text into sentences using NLTK or regex fallback."""

    def __init__(self):
        try:
            import nltk
            try:
                nltk.data.find("tokenizers/punkt")
            except LookupError:
                logger.info("Downloading NLTK punkt tokenizer...")
                nltk.download("punkt", quiet=True)
            self.use_nltk = True
            logger.debug("SentenceParser initialized with NLTK")
        except ImportError:
            logger.warning("NLTK not installed, using regex fallback for sentence parsing")
            self.use_nltk = False

    def parse_sentences(self, text: str) -> List[str]:
        """
        Split text into sentences.

        Args:
            text: Input text to parse

        Returns:
            List of sentence strings (e.g., ["Sentence 1.", "Sentence 2.", "Follow for more."])
        """
        if not text or not text.strip():
            logger.warning("Empty text provided to sentence parser")
            return []

        raw_sents = []
        if self.use_nltk:
            try:
                import nltk
                sentences = nltk.sent_tokenize(text)
                logger.debug(f"NLTK parsed {len(sentences)} sentences")
                raw_sents = [s.strip() for s in sentences if s.strip()]
            except Exception as e:
                logger.warning(f"NLTK tokenization failed: {e}, falling back to regex")
                self.use_nltk = False

        if not raw_sents:
            sentences = re.split(r"(?<=[.!?])\s+", text.strip())
            raw_sents = [s.strip() for s in sentences if s.strip()]
            logger.debug(f"Regex parsed {len(raw_sents)} sentences")

        # Post-processing: Merge fragments that shouldn't have been split
        # (e.g. after '...' or abbreviations where the next word is lowercase)
        merged = []
        for s in raw_sents:
            if merged and (s[0].islower() or merged[-1].endswith("...")):
                merged[-1] = merged[-1] + " " + s
            else:
                merged.append(s)

        return merged

    def extract_sentence_timing(
        self,
        sentences: List[str],
        transcript_data: dict
    ) -> List[Tuple[float, float, str]]:
        """
        Extract timing for each sentence from Deepgram word-level timestamps.

        Uses sequential fuzzy token alignment to reduce drift.
        """
        if not sentences:
            logger.warning("No sentences to extract timing for")
            return []

        try:
            words = transcript_data["results"]["channels"][0]["alternatives"][0]["words"]
        except (KeyError, IndexError, TypeError) as e:
            logger.error(f"Invalid Deepgram transcript data structure: {e}")
            raise ValueError("Invalid transcript data: missing required fields") from e

        if not words:
            logger.warning("No words found in transcript data")
            return []

        timed_words = self._build_timed_words(words)
        if not timed_words:
            logger.error("No valid timed words extracted from transcript")
            raise ValueError("Failed to extract timed words from transcript")

        logger.debug(
            f"Extracting timing for {len(sentences)} sentences from {len(timed_words)} valid timed words"
        )

        sentence_timings: List[Tuple[float, float, str]] = []
        cursor = 0

        for sent_idx, sentence in enumerate(sentences):
            target_tokens = self._tokenize_text(sentence)
            if not target_tokens:
                logger.warning(f"Sentence {sent_idx} is empty after normalization")
                continue

            start_idx, end_idx, score = self._find_best_sentence_window(
                timed_words=timed_words,
                target_tokens=target_tokens,
                cursor=cursor,
            )
            if start_idx is None or end_idx is None:
                logger.warning(f"Could not align sentence {sent_idx}: '{sentence[:50]}...'")
                continue

            start_time = float(timed_words[start_idx]["start"])
            end_time = float(timed_words[end_idx]["end"])

            if end_time <= start_time:
                end_time = start_time + 0.1
            if (end_time - start_time) > 30.0:
                end_time = start_time + 30.0

            sentence_timings.append((start_time, end_time, sentence))
            logger.debug(
                f"Sentence {sent_idx}: {start_time:.2f}s - {end_time:.2f}s "
                f"({end_time - start_time:.2f}s, align_score={score:.3f}, words={start_idx}-{end_idx})"
            )
            cursor = end_idx + 1

        if not sentence_timings:
            logger.error("No valid sentence timings extracted")
            raise ValueError("Failed to extract any sentence timings from transcript")

        logger.success(f"Extracted timing for {len(sentence_timings)}/{len(sentences)} sentences")
        return sentence_timings

    @staticmethod
    def _tokenize_text(text: str) -> List[str]:
        clean = re.sub(r"[^\w\s']", " ", str(text).lower())
        return [tok for tok in clean.split() if tok]

    @staticmethod
    def _build_timed_words(words: List[dict]) -> List[dict]:
        timed_words: List[dict] = []
        for idx, word_data in enumerate(words):
            if not isinstance(word_data, dict):
                logger.warning(f"Invalid word data at index {idx}: {word_data}")
                continue
            if "start" not in word_data or "end" not in word_data:
                logger.warning(f"Word missing timing at index {idx}: {word_data}")
                continue

            raw_word = str(word_data.get("word", "")).strip()
            punctuated = str(word_data.get("punctuated_word", raw_word)).strip()
            norm = SentenceParser._tokenize_text(raw_word)
            if not norm:
                continue

            timed_words.append(
                {
                    "norm": norm[0],
                    "start": float(word_data["start"]),
                    "end": float(word_data["end"]),
                    "sentence_break": punctuated.endswith((".", "!", "?", ";", ":")),
                }
            )
        return timed_words

    @staticmethod
    def _token_overlap_score(a_tokens: List[str], b_tokens: List[str]) -> float:
        if not a_tokens or not b_tokens:
            return 0.0
        b_set = set(b_tokens)
        common = sum(1 for tok in a_tokens if tok in b_set)
        return common / float(len(a_tokens))

    def _find_best_sentence_window(
        self,
        timed_words: List[dict],
        target_tokens: List[str],
        cursor: int,
    ) -> Tuple[Optional[int], Optional[int], float]:
        n = len(timed_words)
        if cursor >= n:
            return None, None, 0.0

        expected_len = len(target_tokens)
        start_max_lookahead = min(10, max(2, expected_len // 2 + 2))
        end_flex = max(4, expected_len // 2 + 2)
        max_window_len = expected_len + end_flex + 6

        target_text = " ".join(target_tokens)
        best_score = -1.0
        best_start: Optional[int] = None
        best_end: Optional[int] = None

        start_lo = cursor
        start_hi = min(n - 1, cursor + start_max_lookahead)

        for s in range(start_lo, start_hi + 1):
            e_min = s
            e_max = min(n - 1, s + max_window_len - 1)
            for e in range(e_min, e_max + 1):
                cand_tokens = [timed_words[i]["norm"] for i in range(s, e + 1)]
                if not cand_tokens:
                    continue

                cand_text = " ".join(cand_tokens)
                seq_ratio = SequenceMatcher(None, target_text, cand_text).ratio()
                overlap = self._token_overlap_score(target_tokens, cand_tokens)
                len_delta = abs(len(cand_tokens) - expected_len) / max(1.0, float(expected_len))
                len_penalty = min(1.0, len_delta)
                punct_bonus = 0.05 if timed_words[e]["sentence_break"] else 0.0

                score = (0.62 * seq_ratio) + (0.38 * overlap) - (0.12 * len_penalty) + punct_bonus
                if score > best_score:
                    best_score = score
                    best_start = s
                    best_end = e

        if best_start is None or best_end is None:
            return None, None, 0.0

        # Guardrail for weak matches.
        if best_score < 0.32:
            fallback_start = cursor
            fallback_end = min(n - 1, cursor + max(0, expected_len - 1))
            return fallback_start, fallback_end, best_score

        return best_start, best_end, best_score
