import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from modules.subtitle import SubtitleBuilder
from pathlib import Path

# Mock Deepgram transcript data
mock = {
    "results": {
        "channels": [{
            "alternatives": [{
                "words": [
                    {"word": "they", "start": 0.0, "end": 0.3, "punctuated_word": "They"},
                    {"word": "were", "start": 0.3, "end": 0.5},
                    {"word": "never", "start": 0.5, "end": 0.8},
                    {"word": "supposed", "start": 0.8, "end": 1.3, "punctuated_word": "supposed"},
                    {"word": "to", "start": 1.3, "end": 1.5},
                    {"word": "survive", "start": 1.5, "end": 2.0, "punctuated_word": "survive..."},
                    {"word": "Behind", "start": 2.5, "end": 2.8, "punctuated_word": "Behind"},
                    {"word": "the", "start": 2.8, "end": 2.9},
                    {"word": "scenes", "start": 2.9, "end": 3.3, "punctuated_word": "scenes"},
                    {"word": "of", "start": 3.3, "end": 3.5},
                    {"word": "Inception", "start": 3.5, "end": 4.0, "punctuated_word": "Inception"},
                ]
            }]
        }]
    }
}

builder = SubtitleBuilder()
out = Path("data/test.srt")
builder.build_srt_file(mock, out)
print(out.read_text())
