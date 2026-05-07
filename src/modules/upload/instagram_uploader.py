"""
Instagram Reels uploader using Facebook Graph API.

Features:
- Facebook Graph API v21.0 for Reels
- Public video URL resolution (direct URL or temporary file host)
- Long-lived access token with auto-refresh
- Container-based upload flow
- Cover photo support
"""

from pathlib import Path
from typing import Dict, List, Optional
import asyncio
import socket
from datetime import datetime, timedelta
from aiohttp import web
import httpx

from loguru import logger

from config.settings import settings
from modules.upload.base_uploader import (
    BaseUploader,
    AuthenticationError,
    RateLimitError,
    ValidationError,
    UploadError,
)


class InstagramUploader(BaseUploader):
    """
    Instagram Reels uploader using Facebook Graph API.

    Upload Flow:
    1. Start temporary HTTP server serving video
    2. Create media container (POST to /me/media with video URL)
    3. Poll container status until ready
    4. Publish container (POST to /me/media_publish)
    5. Stop HTTP server

    Supports:
    - Instagram Reels (< 90 seconds, 9:16 aspect ratio)
    - Custom cover photo
    - Caption with hashtags
    - Long-lived token auto-refresh
    """

    platform = "instagram"

    def __init__(self):
        super().__init__()

        self.access_token = settings.instagram_access_token
        self.account_id = settings.instagram_account_id
        self.token_expiry = settings.instagram_token_expiry
        self.base_url = "https://graph.facebook.com/v21.0"

        self.http_server = None

    async def authenticate(self) -> None:
        """
        Validate and optionally refresh Instagram access token.

        Raises:
            AuthenticationError: If token is missing or invalid
        """
        if not self.access_token:
            raise AuthenticationError(
                platform=self.platform,
                message="Instagram access token not configured. "
                        "See docs/UPLOAD_SETUP.md for setup instructions."
            )

        if not self.account_id:
            raise AuthenticationError(
                platform=self.platform,
                message="Instagram account ID not configured. "
                        "See docs/UPLOAD_SETUP.md for setup instructions."
            )

        # Check token expiry and refresh if needed
        if self.token_expiry:
            try:
                expiry_date = datetime.fromisoformat(self.token_expiry)
                days_remaining = (expiry_date - datetime.now()).days

                if days_remaining < 7:
                    logger.warning(f"Instagram token expires in {days_remaining} days, refreshing...")
                    await self._refresh_token()
                else:
                    logger.debug(f"Instagram token valid for {days_remaining} more days")

            except Exception as e:
                logger.warning(f"Could not parse token expiry date: {e}")

        logger.success("Instagram authentication validated")

    async def _refresh_token(self):
        """
        Refresh Instagram long-lived access token.

        Long-lived tokens expire after 60 days but can be refreshed
        for another 60 days if done before expiry.

        Raises:
            AuthenticationError: If token refresh fails
        """
        try:
            async with httpx.AsyncClient() as client:
                response = await client.get(
                    f"{self.base_url}/oauth/access_token",
                    params={
                        'grant_type': 'ig_refresh_token',
                        'access_token': self.access_token
                    },
                    timeout=30.0
                )
                response.raise_for_status()

                data = response.json()
                new_token = data.get('access_token')
                expires_in = data.get('expires_in', 5184000)  # Default 60 days

                if new_token:
                    self.access_token = new_token
                    self.token_expiry = (datetime.now() + timedelta(seconds=expires_in)).isoformat()

                    logger.success("Instagram token refreshed successfully")
                    logger.warning(
                        f"IMPORTANT: Update .env file with new token:\n"
                        f"INSTAGRAM_ACCESS_TOKEN={new_token}\n"
                        f"INSTAGRAM_TOKEN_EXPIRY={self.token_expiry}"
                    )
                else:
                    raise AuthenticationError(
                        platform=self.platform,
                        message="Token refresh returned no new token"
                    )

        except httpx.HTTPStatusError as e:
            raise AuthenticationError(
                platform=self.platform,
                message=f"Token refresh failed: {e.response.text}",
                original=e
            )
        except Exception as e:
            raise AuthenticationError(
                platform=self.platform,
                message="Token refresh failed",
                original=e
            )

    async def _upload_impl(
        self,
        video_path: Path,
        title: str,
        description: str,
        tags: List[str],
        thumbnail_path: Optional[Path] = None,
        **kwargs
    ) -> Dict[str, str]:
        """
        Upload Instagram Reel with public video URL resolution.

        Args:
            video_path: Path to video file
            title: Video title (not used, Instagram has no separate title)
            description: Caption text with hashtags (max 2200 chars)
            tags: Tags to append to caption
            thumbnail_path: Optional cover photo
            **kwargs: Additional options:
                - share_to_feed: Also share to main Instagram feed

        Returns:
            Dict with 'video_id' (media_id) and 'url'

        Raises:
            UploadError: On upload failure
        """
        # Ensure authenticated
        await self.authenticate()

        # Validate metadata
        caption = self._build_caption(description, tags)
        self._validate_metadata(
            title=title,
            description=caption,
            tags=tags,
            max_title_len=100,
            max_desc_len=2200,  # Instagram caption limit
            max_tags=30
        )

        # Check video requirements
        duration = await self._get_video_duration(video_path)
        if duration > 90:
            raise ValidationError(
                platform=self.platform,
                message=f"Video too long for Instagram Reels: {duration}s (max 90s)"
            )

        try:
            # Step 1: Resolve a publicly reachable video URL
            video_url = await self._resolve_video_url(video_path)
            logger.info(f"Using video URL: {video_url}")

            # Step 2: Create media container
            container_id = await self._create_container(
                video_url=video_url,
                caption=caption,
                cover_url=await self._get_cover_url(thumbnail_path) if thumbnail_path else None,
                share_to_feed=kwargs.get('share_to_feed', settings.instagram_share_to_feed)
            )

            # Step 3: Poll until ready
            await self._wait_for_container_ready(container_id)

            # Step 4: Publish container
            media_id = await self._publish_container(container_id)

            # Generate Instagram URL
            instagram_url = f"https://www.instagram.com/reel/{media_id}"

            logger.success(f"Instagram Reel published successfully: {instagram_url}")

            return {
                'video_id': media_id,
                'url': instagram_url
            }

        finally:
            # Step 5: Always stop local HTTP server if used
            await self._stop_temp_server()

    async def _resolve_video_url(self, video_path: Path) -> str:
        """
        Resolve a publicly reachable video URL for Instagram ingestion.

        Priority:
        1) INSTAGRAM_PUBLIC_VIDEO_URL override (verbatim)
        2) Temporary file hosting upload (tmpfiles.org by default)
        3) Local temporary HTTP server fallback
        """
        direct_url = (settings.instagram_public_video_url or "").strip()
        if direct_url:
            logger.info("Using INSTAGRAM_PUBLIC_VIDEO_URL override from settings")
            return direct_url

        provider = (settings.instagram_video_url_provider or "auto").strip().lower()
        if provider in {"auto", "tmpfiles"}:
            try:
                url = await self._upload_video_to_tmpfiles(video_path)
                logger.info("Video uploaded to temporary host provider: tmpfiles")
                return url
            except Exception as e:
                logger.warning(f"tmpfiles upload failed: {e}")

        # Fallback to secondary provider: file.io
        if provider in {"auto", "fileio"}:
            try:
                url = await self._upload_video_to_fileio(video_path)
                logger.info("Video uploaded to temporary host provider: file.io")
                return url
            except Exception as e:
                logger.warning(f"file.io upload failed: {e}")

        video_url = await self._start_temp_server(video_path)
        
        # Check if URL is unreachable by external servers
        is_private = any(video_url.startswith(p) for p in ["http://192.168.", "http://10.", "http://172.", "http://localhost", "http://127.0.0.1"])
        if is_private:
            logger.warning(
                "CRITICAL: Instagram upload will likely FAIL (2207076). "
                f"The video URL '{video_url}' is not publicly accessible. "
                "Use a tunnel (e.g. ngrok) or ensure temporary hosting (tmpfiles) is working."
            )
            
        return video_url

    async def _upload_video_to_tmpfiles(self, video_path: Path) -> str:
        """
        Upload video to tmpfiles.org and return direct download URL.
        """
        with open(video_path, "rb") as video_file:
            files = {"file": (video_path.name, video_file, "video/mp4")}
            async with httpx.AsyncClient() as client:
                response = await client.post(
                    "https://tmpfiles.org/api/v1/upload",
                    files=files,
                    timeout=300.0,
                )
                response.raise_for_status()
                data = response.json()

        url = ((data or {}).get("data") or {}).get("url", "").strip()
        # tmpfiles returns a page URL; Graph API needs direct file URL.
        direct_url = (
            url.replace("https://tmpfiles.org/", "https://tmpfiles.org/dl/")
            .replace("http://tmpfiles.org/", "https://tmpfiles.org/dl/")
        )
        return direct_url

    async def _upload_video_to_fileio(self, video_path: Path) -> str:
        """
        Upload video to file.io (secondary provider).
        Expires after 1 download or 1 day.
        """
        with open(video_path, "rb") as video_file:
            files = {"file": (video_path.name, video_file, "video/mp4")}
            async with httpx.AsyncClient() as client:
                # file.io requires multipart upload
                response = await client.post(
                    "https://file.io",
                    files=files,
                    timeout=300.0,
                )
                response.raise_for_status()
                data = response.json()

        link = data.get("link")
        if not link:
            raise UploadError(
                platform=self.platform,
                reason=f"file.io upload response missing link: {data}",
            )
        return link

    async def _start_temp_server(self, video_path: Path) -> str:
        """
        Start temporary HTTP server to serve video file.

        Args:
            video_path: Path to video file

        Returns:
            Publicly accessible video URL

        Raises:
            UploadError: If server fails to start
        """
        port = settings.instagram_temp_server_port

        async def serve_video(request):
            """Serve video file"""
            return web.FileResponse(video_path)

        app = web.Application()
        app.router.add_get('/video.mp4', serve_video)

        try:
            runner = web.AppRunner(app)
            await runner.setup()
            site = web.TCPSite(runner, '0.0.0.0', port)
            await site.start()

            self.http_server = runner

            # Get local IP address
            local_ip = self._get_local_ip()
            video_url = f"http://{local_ip}:{port}/video.mp4"

            logger.info(f"Temporary HTTP server started on port {port}")
            return video_url

        except Exception as e:
            raise UploadError(
                platform=self.platform,
                reason="Failed to start temporary HTTP server",
                original=e
            )

    async def _stop_temp_server(self):
        """Stop temporary HTTP server"""
        if self.http_server:
            try:
                await self.http_server.cleanup()
                self.http_server = None
                logger.info("Temporary HTTP server stopped")
            except Exception as e:
                logger.warning(f"Error stopping HTTP server: {e}")

    def _get_local_ip(self) -> str:
        """Get local machine's IP address"""
        try:
            # Connect to external address to determine local IP
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect(("8.8.8.8", 80))
            local_ip = s.getsockname()[0]
            s.close()
            return local_ip
        except Exception:
            return "localhost"

    async def _create_container(
        self,
        video_url: str,
        caption: str,
        cover_url: Optional[str] = None,
        share_to_feed: bool = True
    ) -> str:
        """
        Create Instagram media container.

        Args:
            video_url: Publicly accessible video URL
            caption: Video caption
            cover_url: Optional cover photo URL
            share_to_feed: Share to main feed

        Returns:
            Container ID

        Raises:
            UploadError: On API error
        """
        try:
            params = {
                'media_type': 'REELS',
                'video_url': video_url,
                'caption': caption,
                'share_to_feed': str(share_to_feed).lower(),
                'access_token': self.access_token
            }

            if cover_url:
                params['thumb_offset'] = '0'  # Use first frame or custom cover

            async with httpx.AsyncClient() as client:
                response = await client.post(
                    f"{self.base_url}/{self.account_id}/media",
                    params=params,
                    timeout=60.0
                )

                if response.status_code == 429:
                    raise RateLimitError(
                        platform=self.platform,
                        message="Instagram rate limit exceeded"
                    )

                response.raise_for_status()
                data = response.json()
                container_id = data.get('id')

                if not container_id:
                    raise UploadError(
                        platform=self.platform,
                        reason="No container ID in response"
                    )

                logger.info(f"Created media container: {container_id}")
                return container_id

        except httpx.HTTPStatusError as e:
            error_data = e.response.json() if e.response.text else {}
            error_msg = error_data.get('error', {}).get('message', str(e))
            raise UploadError(
                platform=self.platform,
                reason=f"Container creation failed: {error_msg}",
                original=e
            )

    async def _wait_for_container_ready(self, container_id: str, max_wait: int = 300):
        """
        Poll container status until ready to publish.

        Args:
            container_id: Media container ID
            max_wait: Maximum wait time in seconds

        Raises:
            UploadError: If container fails or timeout
        """
        start_time = asyncio.get_event_loop().time()

        while True:
            try:
                async with httpx.AsyncClient() as client:
                    # Some IG versions reject extra fields on container nodes.
                    # Try richer fields first, then fall back to status_code-only.
                    response = await client.get(
                        f"{self.base_url}/{container_id}",
                        params={
                            'fields': 'status_code,status',
                            'access_token': self.access_token
                        },
                        timeout=30.0
                    )
                    if response.status_code == 400:
                        response = await client.get(
                            f"{self.base_url}/{container_id}",
                            params={
                                'fields': 'status_code',
                                'access_token': self.access_token
                            },
                            timeout=30.0
                        )
                    response.raise_for_status()
                    data = response.json()
                    status = data.get('status_code')

                    if status == 'FINISHED':
                        logger.success("Media container ready for publishing")
                        return
                    elif status == 'ERROR':
                        err_detail = data.get("status") or "unknown processing error"
                        raise UploadError(
                            platform=self.platform,
                            reason=f"Media container processing failed: {err_detail}"
                        )
                    else:
                        # Still processing
                        elapsed = asyncio.get_event_loop().time() - start_time
                        if elapsed > max_wait:
                            raise UploadError(
                                platform=self.platform,
                                reason=f"Container timeout after {max_wait}s"
                            )

                        logger.info(f"Container status: {status}, waiting...")
                        await asyncio.sleep(5)

            except httpx.HTTPStatusError as e:
                response_text = ""
                try:
                    response_text = e.response.text
                except Exception:
                    response_text = str(e)
                raise UploadError(
                    platform=self.platform,
                    reason=f"Failed to check container status: {response_text}",
                    original=e
                )

    async def _publish_container(self, container_id: str) -> str:
        """
        Publish media container to Instagram.

        Args:
            container_id: Media container ID

        Returns:
            Published media ID

        Raises:
            UploadError: On publish failure
        """
        try:
            async with httpx.AsyncClient() as client:
                response = await client.post(
                    f"{self.base_url}/{self.account_id}/media_publish",
                    params={
                        'creation_id': container_id,
                        'access_token': self.access_token
                    },
                    timeout=60.0
                )
                response.raise_for_status()
                data = response.json()
                media_id = data.get('id')

                if not media_id:
                    raise UploadError(
                        platform=self.platform,
                        reason="No media ID in publish response"
                    )

                logger.success(f"Media published: {media_id}")
                return media_id

        except httpx.HTTPStatusError as e:
            error_data = e.response.json() if e.response.text else {}
            error_msg = error_data.get('error', {}).get('message', str(e))
            raise UploadError(
                platform=self.platform,
                reason=f"Publish failed: {error_msg}",
                original=e
            )

    def _build_caption(self, description: str, tags: List[str]) -> str:
        """Build Instagram caption with hashtags"""
        # Convert tags to hashtags
        hashtags = [f"#{tag.strip().replace(' ', '')}" for tag in tags if tag.strip()]

        # Combine description + hashtags
        caption_parts = [description.strip()]

        if hashtags:
            caption_parts.append("\n\n" + " ".join(hashtags))

        return "".join(caption_parts)

    async def _get_video_duration(self, video_path: Path) -> float:
        """Get video duration in seconds"""
        # Use ffprobe to get duration
        from utils.ffmpeg_wrapper import get_video_duration
        return get_video_duration(video_path)

    async def _get_cover_url(self, thumbnail_path: Optional[Path]) -> Optional[str]:
        """Get cover photo URL (would need separate upload)"""
        # For simplicity, return None for now
        # In production, you'd upload thumbnail separately and return its URL
        return None
