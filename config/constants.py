"""
Constants used throughout the application
"""

# TMDB API
TMDB_BASE_URL = "https://api.themoviedb.org/3"

# ElevenLabs API
ELEVENLABS_TTS_URL = "https://api.elevenlabs.io/v1/text-to-speech"

# Deepgram API
DEEPGRAM_API_URL = "https://api.deepgram.com/v1/listen"

# OCR.space API
OCR_SPACE_URL = "https://api.ocr.space/parse/image"

# YouTube API
YOUTUBE_SEARCH_URL = "https://www.googleapis.com/youtube/v3/search"

# Genre to Music Keyword Mapping (Viral/High-Impact)
GENRE_MUSIC_MAP = {
    "action": "aggressive phonk sigmacore workout music no lyrics",
    "horror": "creepy distorted phonk dark ambient horror no lyrics",
    "drama": "emotional cinematic hans zimmer style epic climax no lyrics",
    "comedy": "fast upbeat funny meme background music no lyrics",
    "sci-fi": "dark synthwave cyberpunk midtempo bass no lyrics",
    "science fiction": "dark synthwave cyberpunk midtempo bass no lyrics",
    "romance": "emotional piano cinematic build up no lyrics",
    "thriller": "dark tense suspense heartbeat bass no lyrics",
    "adventure": "epic viking war music aggressive orchestral no lyrics",
    "fantasy": "epic ethereal magical orchestral powerful no lyrics",
    "war": "aggressive military drum epic war music no lyrics",
    "crime": "dark investigation phonk mystery bass no lyrics",
    "mystery": "suspense tension dark ambient bass no lyrics",
}

DEFAULT_MUSIC_KEYWORD = "sigma phonk edit background music no lyrics"

# Subtitle Colors (BGR format for ASS)
SUBTITLE_COLORS = [
    "&H00FF8000&",  # Orange
    "&H0000FFFF&",  # Yellow
    "&H0000FF00&",  # Green
    "&H00FF00FF&",  # Magenta
    "&H0033CCFF&",  # Light Orange
]

# Genre-based subtitle colors (BGR format)
GENRE_SUBTITLE_COLORS = {
    "drama": "&H0007C1FF&",       # Gold (#FFC107)
    "action": "&H00FFE500&",      # Cyan (#00E5FF)
    "horror": "&H00303BFF&",      # Red (#FF3B30)
    "thriller": "&H00303BFF&",    # Red
    "crime": "&H00303BFF&",       # Red
    "mystery": "&H00303BFF&",     # Red
    "comedy": "&H0000FF00&",      # Green
    "family": "&H0000FF00&",      # Green
    "animation": "&H0000FF00&",   # Green
    "romance": "&H00C37BFF&",     # Pink (#FF7BC3)
    "fantasy": "&H00FF00FF&",     # Magenta
    "sci-fi": "&H00FFE500&",      # Cyan
    "science fiction": "&H00FFE500&",
    "adventure": "&H0033CCFF&",   # Light Orange
    "war": "&H00303BFF&",         # Red
}

DEFAULT_SUBTITLE_COLOR = "&H0007C1FF&"  # Gold

# Video Trailer Fallback Priority
TRAILER_FALLBACK_PRIORITY = ["Teaser", "Clip", "Featurette", "Behind the Scenes"]

# FFmpeg Scene Detection Threshold
SCENE_DETECTION_THRESHOLD = 0.3

# Frame Sampling Interval (seconds)
FRAME_SAMPLE_INTERVAL = 1.0

# OpenAI Prompt Template - Viral Hook Structure (15 second max!)
TRIVIA_PROMPT_TEMPLATE = """Generate a 5-WORD trivia fact about "{title}".

CRITICAL RULES:
1. EXACTLY 5-6 words ONLY (excluding "Follow for more")
2. NO "Did you know" - start IMMEDIATELY with fact
3. Must end with: "Follow for more"
4. Be shocking/mysterious
5. TOTAL output: under 10 words with "Follow for more"

Example: "Matrix code was sushi recipes. Follow for more."
Example: "Joker's laugh wasn't acting. Follow for more."

Generate ONLY the text:"""

# Trusted Movie Clip Channels (Top global channels for clean footage)
MOVIE_CLIP_CHANNEL_URLS = [
    "https://www.youtube.com/@movieclips/videos",
    "https://www.youtube.com/@JoBloMovieClips/videos",
    "https://www.youtube.com/@BingeSociety/videos",
    "https://www.youtube.com/@KinoCheck/videos",
    "https://www.youtube.com/@RottenTomatoesTrailers/videos",
    "https://www.youtube.com/@Fandango/videos",
]

# Channel ordering weights (higher = more likely earlier in weighted shuffle)
MOVIE_CLIP_CHANNEL_WEIGHTS = {
    "https://www.youtube.com/@movieclips/videos": 1.0,
    "https://www.youtube.com/@JoBloMovieClips/videos": 0.95,
    "https://www.youtube.com/@BingeSociety/videos": 0.80,
    "https://www.youtube.com/@KinoCheck/videos": 0.70,
    "https://www.youtube.com/@RottenTomatoesTrailers/videos": 0.70,
    "https://www.youtube.com/@Fandango/videos": 0.65,
}

# Channels that should be tried last, in this order
MOVIE_CLIP_CHANNELS_FALLBACK_LAST = []

# Fallback search keywords (used if channel URLs fail)
MOVIE_CLIP_CHANNELS = [
    "Movieclips",
    "Binge Society",
    "SceneCity",
    "Standard Clips",
    "All Clips",
    "Flashback FM",
    "Movieclips Coming Soon"
]

# =========================================================================
# COPYRIGHT PROTECTION SETTINGS (MUSIC ONLY)
# =========================================================================

# Safe Music Channels (Guaranteed royalty-free)
# YouTube Channel IDs for verified copyright-safe music
SAFE_MUSIC_CHANNELS = [
    "UCht8qITGkBvXKsR1Byln-wA",  # Audio Library — Music for content creators
    "UC_aEa8K-EOJ3D6gOs7HcyNg",  # NoCopyrightSounds
    "UCEickjZj99-JJIU8_IJ7J-Q",  # Vlog No Copyright Music
    "UCM9KEEuzacwVlkt9JfJad7g",  # Free Music for Videos
    "UCjSKXFcV8q5IpDFxbvQVVNQ",  # Audio Library - No Copyright Music
]
