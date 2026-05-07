import asyncio
import functools
from loguru import logger
from config.settings import settings

def async_retry_on_api_error(max_attempts=None, delay=None, backoff=None):
    """
    Retry decorator for aiohttp/httpx API calls
    """
    if max_attempts is None:
        max_attempts = int(settings.retry_default_max_attempts)
    if delay is None:
        delay = float(settings.retry_default_delay_sec)
    if backoff is None:
        backoff = float(settings.retry_default_backoff)
    def decorator(func):
        @functools.wraps(func)
        async def wrapper(*args, **kwargs):
            attempts = 0
            current_delay = delay
            
            while attempts < max_attempts:
                try:
                    return await func(*args, **kwargs)
                except Exception as e:
                    attempts += 1
                    if attempts == max_attempts:
                        logger.error(f"Max attempts ({max_attempts}) reached for {func.__name__}: {e}")
                        raise e
                    
                    logger.warning(f"Attempt {attempts} failed for {func.__name__}: {e}. Retrying in {current_delay}s...")
                    await asyncio.sleep(current_delay)
                    current_delay *= backoff
            return await func(*args, **kwargs)
        return wrapper
    return decorator
