import asyncio

import pytest

from application.dto import DownloadClipRequest, SelectClipRequest
from application.use_cases.download_clip import (
    ClipBlacklistedError,
    DownloadClipUseCase,
    MaxRetriesExceededError,
)
from application.use_cases.select_clip import NoClipsAvailableError, SelectRandomClipUseCase
from domain.entities import Channel, Clip, VideoQuality
from domain.services import ClipSelector, TitleParser
from infrastructure.repositories.youtube_clip_repository import QualityNotAvailableError
from utils.failure_tracker import FailureType


class _FakeRegistry:
    def __init__(self, processed_ids=None, recent_titles=None):
        self._processed = set(processed_ids or [])
        self._recent_titles = list(recent_titles or [])

    def is_clip_processed(self, video_id: str) -> bool:
        return video_id in self._processed

    def get_recent_titles(self, limit: int = 20):
        return self._recent_titles[:limit]


class _FakeClipRepo:
    def __init__(self, per_channel=None, download_behaviors=None):
        self.per_channel = per_channel or {}
        self.download_behaviors = list(download_behaviors or [])

    async def get_channel_clips(self, channel, max_count=10):
        return list(self.per_channel.get(channel.url, []))[:max_count]

    async def search_clips(self, query, max_results=10, trusted_uploaders=None):
        return []

    async def download_clip(self, clip, quality, output_path):
        if self.download_behaviors:
            item = self.download_behaviors.pop(0)
            if isinstance(item, Exception):
                raise item
        return clip.with_local_path(output_path).with_duration(12.3)


class _FakeFailureTracker:
    def __init__(self, exhausted=False):
        self._exhausted = exhausted
        self.logged = []

    def is_exhausted(self, url, failure_type):
        return self._exhausted and failure_type == FailureType.CLIP_UNAVAILABLE

    def log_failure(self, url, failure_type):
        self.logged.append((url, failure_type))


def test_channel_entity_validations_and_from_url():
    with pytest.raises(ValueError):
        Channel(url="", weight=1.0)
    with pytest.raises(ValueError):
        Channel(url="https://youtube.com/@x", weight=0)

    c = Channel.from_url("https://youtube.com/@movieclips", weight=1.3)
    assert c.name == "movieclips"
    assert c.weight == 1.3
    assert c.keywords == []
    assert "weight=1.3" in str(c)


def test_clip_entity_helpers(tmp_path):
    with pytest.raises(ValueError):
        Clip(url="notaurl", title="t", movie_title="m", channel="c")
    with pytest.raises(ValueError):
        Clip(url="https://x", title="t", movie_title="m", channel="c", duration=-1)

    clip = Clip(url="https://x", title="Title", movie_title="Movie", channel="Chan", video_id="vid1")
    assert clip.is_downloaded() is False

    local = tmp_path / "clip.mp4"
    local.write_text("x", encoding="utf-8")
    clip2 = clip.with_local_path(local)
    assert clip.local_path is None
    assert clip2.local_path == local
    assert clip2.is_downloaded() is True

    clip3 = clip2.with_duration(33.0)
    assert clip3.duration == 33.0
    assert clip2.duration == 0.0

    from_data = Clip.from_dict(
        {"url": "https://y", "title": "A", "channel": "C", "video_id": "v42", "local_path": str(local)}
    )
    assert from_data.movie_title == "A"
    assert from_data.video_id == "v42"
    as_dict = from_data.to_dict()
    assert as_dict["id"] == "v42"
    assert as_dict["local_path"] == str(local)


def test_video_quality_paths():
    with pytest.raises(ValueError):
        VideoQuality(height=0)
    with pytest.raises(ValueError):
        VideoQuality(height=720, format="avi")

    q = VideoQuality(height=1080)
    assert q.quality_string == "1080p"
    assert str(q) == "1080p mp4"
    assert q.lower_quality().height == 720

    # Height not directly in chain falls back to next lower bucket.
    assert VideoQuality(height=1000).lower_quality().height == 720
    with pytest.raises(ValueError):
        VideoQuality(height=100).lower_quality()

    assert VideoQuality.from_string("best").height == 1080
    assert VideoQuality.from_string("720P").height == 720
    with pytest.raises(ValueError):
        VideoQuality.from_string("oops")


def test_title_parser_and_clip_selector_behaviors(monkeypatch):
    parser = TitleParser()
    assert parser.parse("") == ""
    parsed = parser.parse("The Dark Knight - Joker Scene (4K) [HD]")
    assert "Dark Knight" in parsed
    parsed_noisy = parser.parse("Washing Machine Trap Scene | SAW X (2023) Movie CLIP 4K")
    assert parsed_noisy.upper() == "SAW X"

    clips = [
        Clip(url="https://a", title="A", movie_title="A", channel="MovieClips", video_id="1"),
        Clip(url="https://b", title="B", movie_title="B", channel="Other", video_id="2"),
    ]
    selector = ClipSelector()
    assert selector.select_random_clip([]) is None

    ranked = [(0.2, clips[1], Channel.from_url("https://youtube.com/@other")), (0.9, clips[0], Channel.from_url("https://youtube.com/@mc"))]
    chosen = selector.select_from_ranked(ranked, top_k=1, exploration_rate=0.0)
    assert chosen is not None
    clip, _, score = chosen
    assert clip.video_id == "1"
    assert score == 0.9

    monkeypatch.setattr("random.random", lambda: 0.0)
    monkeypatch.setattr("random.choice", lambda seq: seq[-1])
    explored = selector.select_from_ranked(ranked, top_k=2, exploration_rate=1.0)
    assert explored is not None
    clip2, _, _ = explored
    assert clip2.video_id == "2"

    monkeypatch.setattr("random.random", lambda: 0.5)
    c1 = Channel.from_url("https://youtube.com/@a")
    c2 = Channel.from_url("https://youtube.com/@b")
    c3 = Channel.from_url("https://youtube.com/@c")
    shuffled = selector.weighted_shuffle_channels([c1, c2, c3], fallback_last=[c3.url])
    assert shuffled[-1].url == c3.url
    assert selector.filter_by_uploader(clips, ["movie"]) == [clips[0]]
    assert selector.select_best_match(clips, preferred_uploader="other") == clips[1]
    assert selector.select_best_match(clips, preferred_uploader="unknown") == clips[0]


def test_select_clip_use_case_success_and_filters():
    channel = Channel.from_url("https://youtube.com/@mc")
    clips = [
        Clip(url="https://youtu.be/1", title="Movie One - Scene", movie_title="Movie One - Scene", channel="mc", video_id="1"),
        Clip(url="https://youtu.be/2", title="Movie Two - Scene", movie_title="Movie Two - Scene", channel="mc", video_id="2"),
    ]
    repo = _FakeClipRepo(per_channel={channel.url: clips})
    use_case = SelectRandomClipUseCase(
        clip_repository=repo,
        clip_selector=ClipSelector(),
        title_parser=TitleParser(),
        registry=_FakeRegistry(processed_ids={"2"}),
    )
    req = SelectClipRequest(
        channels=[channel],
        selection_top_k=1,
        exploration_rate=0.0,
        excluded_urls=[],
        excluded_video_ids=[],
    )
    res = asyncio.run(use_case.execute(req))
    assert res.clip.video_id == "1"
    assert res.source_channel is not None
    assert res.clip.movie_title != ""


def test_select_clip_use_case_raises_when_empty():
    channel = Channel.from_url("https://youtube.com/@mc")
    repo = _FakeClipRepo(per_channel={channel.url: []})
    use_case = SelectRandomClipUseCase(
        clip_repository=repo,
        clip_selector=ClipSelector(),
        title_parser=TitleParser(),
        registry=_FakeRegistry(),
    )
    req = SelectClipRequest(channels=[channel], selection_top_k=1, exploration_rate=0.0)
    with pytest.raises(NoClipsAvailableError):
        asyncio.run(use_case.execute(req))


def test_select_clip_use_case_skips_recent_movie_title_variants():
    channel = Channel.from_url("https://youtube.com/@mc")
    clips = [
        Clip(
            url="https://youtu.be/scream1",
            title="Brutal Party Attack Scene | SCREAM (2022) Movie CLIP 4K",
            movie_title="SCREAM  Movie CLIP",
            channel="mc",
            video_id="Y-0LHTlaITs",
        ),
        Clip(
            url="https://youtu.be/other12345",
            title="Movie Two - Scene",
            movie_title="Movie Two",
            channel="mc",
            video_id="othervid001",
        ),
    ]
    repo = _FakeClipRepo(per_channel={channel.url: clips})
    use_case = SelectRandomClipUseCase(
        clip_repository=repo,
        clip_selector=ClipSelector(),
        title_parser=TitleParser(),
        registry=_FakeRegistry(recent_titles=["Scream"]),
    )
    req = SelectClipRequest(
        channels=[channel],
        selection_top_k=1,
        exploration_rate=0.0,
        excluded_urls=[],
        excluded_video_ids=[],
    )
    res = asyncio.run(use_case.execute(req))
    assert res.clip.video_id == "othervid001"


def test_download_clip_use_case_paths(monkeypatch, tmp_path):
    clip = Clip(url="https://youtu.be/abc", title="A", movie_title="A", channel="C", video_id="abc")
    request = DownloadClipRequest(
        clip=clip,
        quality=VideoQuality(height=1080),
        output_path=tmp_path / "out.mp4",
    )

    # Blacklisted path.
    use_case_blacklisted = DownloadClipUseCase(_FakeClipRepo(), _FakeFailureTracker(exhausted=True))
    with pytest.raises(ClipBlacklistedError):
        asyncio.run(use_case_blacklisted.execute(request))

    # Quality fallback path.
    monkeypatch.setattr("application.use_cases.download_clip.settings.clip_download_use_case_max_attempts", 3)
    repo_fallback = _FakeClipRepo(download_behaviors=[QualityNotAvailableError("no 1080p"), None])
    tracker = _FakeFailureTracker()
    use_case_fallback = DownloadClipUseCase(repo_fallback, tracker)
    response = asyncio.run(use_case_fallback.execute(request))
    assert response.clip.local_path == request.output_path
    assert response.actual_quality.height == 720

    # Max retries exceeded path.
    monkeypatch.setattr("application.use_cases.download_clip.settings.clip_download_use_case_max_attempts", 2)
    repo_retry_fail = _FakeClipRepo(download_behaviors=[Exception("x"), Exception("y")])
    tracker_retry = _FakeFailureTracker()
    use_case_retry_fail = DownloadClipUseCase(repo_retry_fail, tracker_retry)
    with pytest.raises(MaxRetriesExceededError):
        asyncio.run(use_case_retry_fail.execute(request))
    assert tracker_retry.logged
