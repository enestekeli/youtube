"""
ASS subtitle builder
"""

from pathlib import Path
from typing import Dict, List
import random

from loguru import logger

from config.settings import settings


class SubtitleBuilder:
    """ASS subtitle file builder"""
    
    def __init__(self):
        self.color = settings.default_subtitle_color

    def _extract_proper_nouns(self, movie_title: str = "", trivia_text: str = "") -> set[str]:
        """Extract known proper nouns (movie titles, actor names) for capitalization."""
        proper = set()
        if movie_title:
            proper.add(movie_title.strip())
            for part in movie_title.strip().split():
                if len(part) > 2:
                    proper.add(part)
        if trivia_text:
            import re
            caps = re.findall(r'\b[A-Z][A-Z\s]{2,}\b', trivia_text)
            for c in caps:
                c = c.strip()
                if len(c) > 2:
                    proper.add(c)
        return proper

    def _color_for_genre(self, genre_name: str) -> str:
        if not genre_name:
            return settings.default_subtitle_color
        key = genre_name.strip().lower()
        return settings.genre_subtitle_colors.get(key, settings.default_subtitle_color)
    
    def build_ass_file(self, transcript_data: Dict, output_path: Path, genre_name: str = None, movie_title: str = "", trivia_text: str = "") -> Path:
        """
        Build ASS subtitle file from Deepgram transcript
        """
        logger.info("Building ASS subtitle file...")
        
        words = self._extract_words(transcript_data)
        if not words:
            raise ValueError("No words found in transcript")
        
        self.proper_nouns = self._extract_proper_nouns(movie_title, trivia_text)
        
        if genre_name:
            self.color = self._color_for_genre(genre_name)
        elif not self.color:
            self.color = random.choice(settings.subtitle_colors)

        ass_content = self._build_ass_content(words)
        output_path.write_text(ass_content, encoding="utf-8")
        
        logger.success(f"Subtitle file created: {output_path}")
        return output_path

    @staticmethod
    def _extract_words(transcript_data: Dict) -> List[Dict]:
        """Safely extract Deepgram words list."""
        try:
            results = transcript_data.get("results", {}) if isinstance(transcript_data, dict) else {}
            channels = results.get("channels", [])
            alternatives = channels[0].get("alternatives", []) if channels else []
            words = alternatives[0].get("words", []) if alternatives else []
        except Exception:
            words = []
        return words
    
    def _build_ass_content(self, words: List[Dict]) -> str:
        """Build complete ASS file content"""
        header = f"""[Script Info]
Title: Vertical Video Subtitles
ScriptType: v4.00+
PlayResX: {settings.video_width}
PlayResY: {settings.video_height}
Timer: 100.0000

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,ff-nort-bold,{int(settings.subtitle_font_size)},{self.color},&H000000FF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,{settings.subtitle_outline_width},{settings.subtitle_shadow_depth},2,10,10,{settings.subtitle_bottom_margin},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"""
        
        dialogue_lines = self._build_dialogue_lines(words)
        return header + "\n" + "\n".join(dialogue_lines)
    
    def _build_dialogue_lines(self, words: List[Dict]) -> List[str]:
        """Build dialogue lines with natural phrase grouping."""
        if not words:
            return []

        base_time = words[0]["start"]
        dialogue_lines: List[str] = []
        last_end = 0.0

        for group in self._group_words(words):
            start = group[0]["start"] - base_time
            end = group[-1]["end"] - base_time

            if start < last_end:
                start = last_end
            if end < start + float(settings.subtitle_min_display_sec):
                end = start + float(settings.subtitle_min_display_sec)

            text = self._group_text(group)
            fade = f"{{\\\\fad({int(settings.subtitle_fade_ms)},{int(settings.subtitle_fade_ms)})}}"
            dialogue_lines.append(
                f"Dialogue: 0,{self._format_timestamp(start)},{self._format_timestamp(end)},Default,,0,0,0,,{fade}{text}"
            )
            last_end = end

        return dialogue_lines

    def _group_words(self, words: List[Dict]) -> List[List[Dict]]:
        """Group words into short phrases (1-2 words)."""
        groups: List[List[Dict]] = []
        i = 0
        n = len(words)
        max_words = int(settings.subtitle_max_words)
        glue_words = {"the", "a", "an", "in", "on", "at", "to", "for", "of", "with", "is", "was", "and"}

        while i < n:
            group = [words[i]]
            j = i
            while j + 1 < n:
                nxt = words[j + 1]
                current_end = group[-1]["end"]
                next_gap = max(0.0, nxt["start"] - current_end)
                tail_word = str(group[-1].get("punctuated_word", group[-1].get("word", ""))).strip().lower()
                tail_has_break = any(c in tail_word for c in ".!?;:")

                if len(group) >= max_words:
                    if tail_word in glue_words and len(group) < max_words + 1 and next_gap < 0.2:
                        pass
                    else:
                        break
                if tail_has_break:
                    break
                if next_gap > float(settings.subtitle_break_gap_sec):
                    break

                group.append(nxt)
                j += 1
            groups.append(group)
            i = j + 1

        if len(groups) >= 2 and len(groups[-1]) < 1:
            groups[-2].extend(groups[-1])
            groups.pop()
        return groups

    def _group_text(self, group: List[Dict]) -> str:
        """Build display text for one subtitle group."""
        tokens = []
        for idx, w in enumerate(group):
            token = str(w.get("punctuated_word", w.get("word", ""))).strip()
            if not token:
                continue
            if idx == 0:
                token = self._capitalize(token)
            else:
                token = self._preserve_proper_noun(token)
            tokens.append(token)
        return " ".join(tokens)
    
    def _preserve_proper_noun(self, word: str) -> str:
        """Restore capitalization for known proper nouns."""
        if not word or not hasattr(self, 'proper_nouns'):
            return word
        for proper in self.proper_nouns:
            if word.lower() == proper.lower():
                return proper
        return word
    
    @staticmethod
    def _format_timestamp(seconds: float) -> str:
        """Format seconds to ASS timestamp (H:MM:SS.CS)"""
        h = int(seconds // 3600)
        m = int((seconds % 3600) // 60)
        s = int(seconds % 60)
        cs = int((seconds % 1) * 100)
        return f"{h}:{m:02d}:{s:02d}.{cs:02d}"
    
    @staticmethod
    def _capitalize(word: str) -> str:
        """Capitalize first letter"""
        return word[0].upper() + word[1:] if word else word

    def build_srt_file(self, transcript_data: Dict, output_path: Path) -> Path:
        """Build standard SRT subtitle file for YouTube captions."""
        words = self._extract_words(transcript_data)
        if not words:
            raise ValueError("No words found in transcript")

        lines = []
        base_time = words[0]["start"]
        for idx, group in enumerate(self._group_words(words), start=1):
            start = group[0]["start"] - base_time
            end = group[-1]["end"] - base_time

            text = " ".join(
                str(w.get("punctuated_word", w.get("word", ""))).strip()
                for w in group
            )

            lines.append(f"{idx}")
            lines.append(f"{self._format_srt_time(start)} --> {self._format_srt_time(end)}")
            lines.append(text)
            lines.append("")

        output_path.write_text("\n".join(lines), encoding="utf-8")
        logger.success(f"SRT subtitle file created: {output_path}")
        return output_path

    @staticmethod
    def _format_srt_time(seconds: float) -> str:
        h = int(seconds // 3600)
        m = int((seconds % 3600) // 60)
        s = int(seconds % 60)
        ms = int((seconds % 1) * 1000)
        return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"
