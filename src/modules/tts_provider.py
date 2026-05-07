"""
TTS Provider Abstraction Layer
Supports multiple TTS providers with automatic fallback
"""

from abc import ABC, abstractmethod
from pathlib import Path
from typing import Optional, List
import base64

from loguru import logger
from openai import OpenAI, AsyncOpenAI
import httpx
import edge_tts

from config.settings import settings
from utils.rate_limiter import wait_for_rate_limit


class TTSProvider(ABC):
    """Abstract base class for TTS providers"""
    
    @abstractmethod
    async def text_to_speech(self, text: str, output_path: Path) -> Path:
        """Convert text to speech"""
        pass
    
    @property
    @abstractmethod
    def name(self) -> str:
        """Provider name"""
        pass

    async def close(self) -> None:
        """Optional provider-specific cleanup."""
        return None


class EdgeTTS(TTSProvider):
    """Microsoft Edge TTS Provider (Studio Quality - Free)"""
    
    VOICE_MAP = {
        "guy": "en-US-GuyNeural",
        "ryan": "en-GB-RyanNeural",
    }
    
    def __init__(self):
        self.voice = settings.edge_voice
        speed_delta = int((settings.tts_speed - 1.0) * 100)
        prefix = "+" if speed_delta >= 0 else ""
        self.rate = f"{prefix}{speed_delta}%"
        
    async def text_to_speech(self, text: str, output_path: Path, voice: str = None) -> Path:
        """Generate speech using Microsoft Edge Neural voices"""
        if voice and voice in self.VOICE_MAP:
            selected = self.VOICE_MAP[voice]
        else:
            selected = self.voice
        logger.info(f"Generating TTS with Edge-TTS (voice: {selected})")
        
        try:
            communicate = edge_tts.Communicate(text, selected, rate=self.rate)
            await communicate.save(str(output_path))
            
            logger.success(f"TTS generated: {output_path}")
            return output_path
        except Exception as e:
            logger.error(f"Edge-TTS failed: {e}")
            raise

    @property
    def name(self) -> str:
        return "edge"


class OpenAITTS(TTSProvider):
    """OpenAI TTS Provider (Primary - High Quality)"""
    
    def __init__(self):
        self.client = AsyncOpenAI(api_key=settings.openai_api_key)
        self.model = settings.openai_tts_model  # "tts-1-hd" recommended
        self.voice = settings.openai_tts_voice  # "onyx" or "nova" recommended
    
    async def text_to_speech(self, text: str, output_path: Path) -> Path:
        """Generate speech using OpenAI TTS"""
        logger.info(f"Generating TTS with OpenAI ({self.model}, voice: {self.voice})")
        
        try:
            await wait_for_rate_limit("openai")
            response = await self.client.audio.speech.create(
                model=self.model,
                voice=self.voice,
                input=text,
                response_format="mp3"
            )
            
            # Use await response.astream_to_file
            await response.astream_to_file(output_path)
            
            logger.success(f"TTS generated: {output_path}")
            return output_path
            
        except Exception as e:
            logger.error(f"OpenAI TTS failed: {e}")
            raise
    
    @property
    def name(self) -> str:
        return "openai"

    async def close(self) -> None:
        try:
            await self.client.close()
        except Exception:
            pass


class ElevenLabsTTS(TTSProvider):
    """ElevenLabs TTS Provider (The Premium Standard)"""
    
    def __init__(self):
        self.api_key = settings.elevenlabs_api_key
        self.voice_id = settings.elevenlabs_voice_id
        self.model = "eleven_multilingual_v2"
    
    async def text_to_speech(self, text: str, output_path: Path) -> Path:
        """Generate speech using ElevenLabs"""
        if not self.api_key:
            raise ValueError("ElevenLabs API Key is missing in .env")

        logger.info(f"Generating TTS with ElevenLabs (voice: {self.voice_id})")
        
        url = f"https://api.elevenlabs.io/v1/text-to-speech/{self.voice_id}"
        
        headers = {
            "Accept": "audio/mpeg",
            "Content-Type": "application/json",
            "xi-api-key": self.api_key
        }
        
        data = {
            "text": text,
            "model_id": self.model,
            "voice_settings": {
                "stability": 0.5,
                "similarity_boost": 0.75
            }
        }
        
        async with httpx.AsyncClient(timeout=float(settings.tts_http_timeout_elevenlabs_sec)) as client:
            response = await client.post(url, json=data, headers=headers)
            response.raise_for_status()
            
            with open(output_path, 'wb') as f:
                f.write(response.content)
        
        logger.success(f"TTS generated: {output_path}")
        return output_path
    
    @property
    def name(self) -> str:
        return "elevenlabs"


class TikTokTTS(TTSProvider):
    """TikTok TTS Provider (Free & Iconic Tone)"""
    
    def __init__(self):
        # Using a reliable community endpoint
        self.url = "https://tiktok-tts.weilbyte.dev/api/generate"
        self.voice = settings.tiktok_voice
    
    async def text_to_speech(self, text: str, output_path: Path) -> Path:
        """Generate speech using TikTok's community API"""
        logger.info(f"Generating TTS with TikTok (voice: {self.voice})")
        
        data = {
            "text": text,
            "voice": self.voice
        }
        
        async with httpx.AsyncClient(timeout=float(settings.tts_http_timeout_tiktok_sec)) as client:
            response = await client.post(self.url, json=data)
            response.raise_for_status()
            
            result = response.json()
            if "data" not in result:
                raise Exception(f"TikTok TTS error: {result.get('error', 'Unknown error')}")
                
            audio_data = base64.b64decode(result["data"])
            
            with open(output_path, 'wb') as f:
                f.write(audio_data)
        
        logger.success(f"TTS generated: {output_path}")
        return output_path
    
    @property
    def name(self) -> str:
        return "tiktok"


class TTSManager:
    """
    TTS Manager with dynamic provider selection and automatic fallback.
    """
    
    def __init__(self):
        self._provider_map = {
            "edge": EdgeTTS(),
            "openai": OpenAITTS(),
            "tiktok": TikTokTTS(),
            "elevenlabs": ElevenLabsTTS()
        }
        self.last_provider: Optional[str] = None
        logger.info(f"TTS Manager initialized with {len(self._provider_map)} providers")
    
    def _get_provider_list(self) -> List[TTSProvider]:
        """Builds fallback list starting with preferred provider"""
        primary = settings.primary_tts_provider.lower()
        
        ordered: List[TTSProvider] = []
        if primary in self._provider_map:
            ordered.append(self._provider_map[primary])
            
        # Add others as fallbacks
        for name, provider in self._provider_map.items():
            if name != primary:
                ordered.append(provider)
                
        return ordered

    async def text_to_speech(self, text: str, output_path: Path, voice: str = None) -> Path:
        """Generate speech with automatic fallback"""
        providers = self._get_provider_list()
        last_error = None
        for provider in providers:
            try:
                logger.info(f"Trying TTS Provider: {provider.name}...")
                if voice and hasattr(provider, 'text_to_speech'):
                    import inspect
                    sig = inspect.signature(provider.text_to_speech)
                    if 'voice' in sig.parameters:
                        result = await provider.text_to_speech(text, output_path, voice=voice)
                    else:
                        result = await provider.text_to_speech(text, output_path)
                else:
                    result = await provider.text_to_speech(text, output_path)
                logger.success(f"{provider.name} succeeded")
                self.last_provider = provider.name
                return result
            except Exception as e:
                logger.warning(f"{provider.name} failed: {e}")
                last_error = e
                continue
        
        raise Exception(f"All TTS providers failed. Last error: {last_error}")

    async def close(self) -> None:
        """Close providers that keep persistent clients."""
        for provider in self._provider_map.values():
            try:
                await provider.close()
            except Exception:
                pass
