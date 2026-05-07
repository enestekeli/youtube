import asyncio
from pathlib import Path


async def run_tts_sample() -> None:
    from src.modules.tts_provider import TTSManager

    manager = TTSManager()
    text = (
        "Did you know that in the movie Greenland, the comet shots were inspired by "
        "actual historical data? This professional voice is now our primary narrator."
    )
    output_path = Path("outputs/tts_sample.mp3")

    print(f"Generating sample to: {output_path}")
    await manager.text_to_speech(text, output_path)
    print("Success! You can now listen to outputs/tts_sample.mp3")


def test_tts_sample_script():
    """Pytest-safe placeholder: skip unless optional TTS deps are available."""
    try:
        import pytest
        __import__("edge_tts")
    except Exception:
        import pytest
        pytest.skip("edge_tts optional dependency not installed")


if __name__ == "__main__":
    asyncio.run(run_tts_sample())
