"""
Unit tests for sentence timing extraction alignment.
"""

import pytest

from modules.sentence_parser import SentenceParser


def _build_transcript(words):
    return {
        "results": {
            "channels": [
                {
                    "alternatives": [
                        {
                            "words": words,
                        }
                    ]
                }
            ]
        }
    }


def test_extract_sentence_timing_basic_alignment():
    parser = SentenceParser()
    sentences = ["Hello there.", "Follow for more."]
    transcript_data = _build_transcript(
        [
            {"word": "hello", "punctuated_word": "Hello", "start": 0.00, "end": 0.20},
            {"word": "there", "punctuated_word": "there.", "start": 0.20, "end": 0.40},
            {"word": "follow", "punctuated_word": "Follow", "start": 0.50, "end": 0.70},
            {"word": "for", "punctuated_word": "for", "start": 0.70, "end": 0.85},
            {"word": "more", "punctuated_word": "more.", "start": 0.85, "end": 1.10},
        ]
    )

    out = parser.extract_sentence_timing(sentences, transcript_data)

    assert len(out) == 2
    assert out[0][0] == pytest.approx(0.00, abs=1e-3)
    assert out[0][1] == pytest.approx(0.40, abs=1e-3)
    assert out[1][0] == pytest.approx(0.50, abs=1e-3)
    assert out[1][1] == pytest.approx(1.10, abs=1e-3)


def test_extract_sentence_timing_skips_unrelated_middle_phrase():
    parser = SentenceParser()
    sentences = ["Hello there.", "Follow for more."]
    transcript_data = _build_transcript(
        [
            {"word": "hello", "punctuated_word": "Hello", "start": 0.00, "end": 0.20},
            {"word": "there", "punctuated_word": "there.", "start": 0.20, "end": 0.40},
            {"word": "this", "punctuated_word": "This", "start": 0.45, "end": 0.60},
            {"word": "is", "punctuated_word": "is", "start": 0.60, "end": 0.72},
            {"word": "bonus", "punctuated_word": "bonus.", "start": 0.72, "end": 0.92},
            {"word": "follow", "punctuated_word": "Follow", "start": 1.00, "end": 1.20},
            {"word": "for", "punctuated_word": "for", "start": 1.20, "end": 1.35},
            {"word": "more", "punctuated_word": "more.", "start": 1.35, "end": 1.55},
        ]
    )

    out = parser.extract_sentence_timing(sentences, transcript_data)

    assert len(out) == 2
    assert out[0][0] == pytest.approx(0.00, abs=1e-3)
    assert out[0][1] == pytest.approx(0.40, abs=1e-3)
    # The second sentence should align to the final "Follow for more." span, not middle noise.
    assert out[1][0] >= 1.00
    assert out[1][1] == pytest.approx(1.55, abs=1e-3)


def test_extract_sentence_timing_invalid_transcript_raises():
    parser = SentenceParser()
    with pytest.raises(ValueError):
        parser.extract_sentence_timing(["Test."], {"results": {}})
