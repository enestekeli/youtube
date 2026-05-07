"""
Tests for transition selection and short-segment xfade guards.
"""

from pathlib import Path

from utils import ffmpeg_wrapper as fw


def _run_render_and_get_filter(monkeypatch, segments, use_sentence_transitions):
    captured = {}

    def fake_run_ffmpeg(args, check=True, timeout=None):
        captured["args"] = args
        class _Dummy:
            returncode = 0
            stdout = ""
            stderr = ""
        return _Dummy()

    monkeypatch.setattr(fw, "run_ffmpeg", fake_run_ffmpeg)
    monkeypatch.setattr(fw.settings, "smart_crop", False)
    monkeypatch.setattr(fw.settings, "source_overlay_cleanup", False)
    monkeypatch.setattr(fw.settings, "video_filter_enabled", False)

    fw.render_high_fidelity_video(
        video_path=Path("input.mp4"),
        audio_path=Path("audio.wav"),
        subtitle_path=Path("subtitle.ass"),
        output_path=Path("output.mp4"),
        segments=segments,
        width=1080,
        height=1920,
        preset="fast",
        use_sentence_transitions=use_sentence_transitions,
    )

    args = captured["args"]
    filter_idx = args.index("-filter_complex") + 1
    return args[filter_idx]


def test_uses_sentence_transition_type_when_sentence_mode_succeeds(monkeypatch):
    monkeypatch.setattr(fw.settings, "scene_transition_type", "dissolve")
    monkeypatch.setattr(fw.settings, "video_transition_type", "fade")

    fc = _run_render_and_get_filter(
        monkeypatch=monkeypatch,
        segments=[(0.0, 1.0), (1.0, 2.0)],
        use_sentence_transitions=True,
    )

    assert "xfade=transition=dissolve" in fc


def test_uses_standard_transition_type_when_sentence_mode_falls_back(monkeypatch):
    monkeypatch.setattr(fw.settings, "scene_transition_type", "dissolve")
    monkeypatch.setattr(fw.settings, "video_transition_type", "fade")

    fc = _run_render_and_get_filter(
        monkeypatch=monkeypatch,
        segments=[(0.0, 1.0), (1.0, 2.0)],
        use_sentence_transitions=False,
    )

    assert "xfade=transition=fade" in fc


def test_short_segment_transition_is_clamped_to_avoid_negative_offset(monkeypatch):
    monkeypatch.setattr(fw.settings, "video_transition_duration", 0.3)
    monkeypatch.setattr(fw.settings, "video_transition_type", "fade")

    # First segment is shorter than configured transition duration.
    fc = _run_render_and_get_filter(
        monkeypatch=monkeypatch,
        segments=[(0.0, 0.2), (0.2, 1.0)],
        use_sentence_transitions=False,
    )

    # effective_transition ~= 0.199 with epsilon clamp
    assert "duration=0.199" in fc
    # offset should stay non-negative and tiny, not go negative
    assert "offset=0.001" in fc
