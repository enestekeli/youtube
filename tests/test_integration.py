"""
Basic integration tests
"""

import pytest

def test_text_cleaning():
    """Test text cleaning"""
    from modules.content import ContentGenerator
    
    raw = "Did you know that?\\n\\nThis is a test.\\n"
    cleaned = ContentGenerator.clean_text(raw)
    
    assert "\\n" not in cleaned
    assert "\n" not in cleaned


@pytest.mark.asyncio
async def test_content_generator():
    """Test content generation with mocked OpenAI"""
    from modules.content import ContentGenerator
    from unittest.mock import AsyncMock, MagicMock, patch
    
    # Mock OpenAI client
    with patch("modules.content.AsyncOpenAI") as mock_openai:
        mock_client = AsyncMock()
        mock_openai.return_value = mock_client
        
        # Mock completions.create response
        mock_response = AsyncMock()
        mock_response.choices = [
            MagicMock(message=MagicMock(content="Mocked trivia fact!"))
        ]
        mock_client.chat.completions.create.return_value = mock_response
        
        generator = ContentGenerator()
        
        trivia = await generator.generate_trivia(
            title="Test Movie",
            overview="A test movie about testing."
        )
        
        assert len(trivia) > 0
        assert "Mocked" in trivia


@pytest.mark.asyncio
async def test_audio_pipeline():
    """Test audio pipeline initialization with mocks"""
    from unittest.mock import MagicMock, patch
    import sys
    
    # Mock edge_tts module before importing audio
    with patch.dict(sys.modules, {"edge_tts": MagicMock()}):
        from modules.audio import AudioPipeline
        
        # Mock settings to avoid file access
        with patch("modules.audio.settings") as mock_settings:
             mock_settings.genre_music_map = {"action": "rock"}
             
             pipeline = AudioPipeline()
             
             # Test genre mapping
             keyword = pipeline.map_genre_to_music(["Action", "Adventure"])
             assert "rock" in keyword.lower()


def test_subtitle_timestamp_formatting():
    """Test subtitle timestamp formatting"""
    from modules.subtitle import SubtitleBuilder
    
    builder = SubtitleBuilder()
    
    # Test timestamp formatting
    ts = builder._format_timestamp(65.5)
    assert ts == "0:01:05.50"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
