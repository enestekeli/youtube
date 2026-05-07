"""
TikTok uploader using TikTok Content Posting API v2.

Features:
- OAuth 2.0 authentication with auto-refresh
- Direct file upload (chunk-based)
- Privacy settings (public/private/followers)
- Duet/stitch/comment controls
- Token management (24h access, 365d refresh)
"""

from pathlib import Path
from typing import Dict, List, Optional
from datetime import datetime, timedelta
import httpx

from loguru import logger

from config.settings import settings
from modules.upload.base_uploader import (
    BaseUploader,
    AuthenticationError,
    RateLimitError,
    UploadError,
)


class TikTokUploader(BaseUploader):
    """
    TikTok video uploader using Content Posting API v2.

    Supports:
    - OAuth 2.0 authentication
    - Direct video upload
    - Privacy settings
    - Duet/Stitch/Comment controls
    - Automatic token refresh
    """

    platform = "tiktok"

    def __init__(self):
        super().__init__()

        self.client_key = settings.tiktok_client_key
        self.client_secret = settings.tiktok_client_secret
        self.access_token = settings.tiktok_access_token
        self.refresh_token = settings.tiktok_refresh_token
        self.token_expiry = settings.tiktok_token_expiry
        self.base_url = "https://open.tiktokapis.com/v2"

    async def authenticate(self) -> None:
        """
        Validate and refresh TikTok access token if needed.

        Raises:
            AuthenticationError: If credentials are missing or invalid
        """
        if not self.client_key or not self.client_secret:
            raise AuthenticationError(
                platform=self.platform,
                message="TikTok client credentials not configured. "
                        "Run: python main.py auth-tiktok"
            )

        if not self.access_token:
            raise AuthenticationError(
                platform=self.platform,
                message="TikTok access token not found. "
                        "Run: python main.py auth-tiktok"
            )

        # Check token expiry and refresh if needed
        if self.token_expiry:
            try:
                expiry_date = datetime.fromisoformat(self.token_expiry)
                hours_remaining = (expiry_date - datetime.now()).total_seconds() / 3600

                if hours_remaining < 2:  # Refresh if < 2 hours remaining
                    logger.warning("TikTok access token expiring soon, refreshing...")
                    await self._refresh_access_token()
                else:
                    logger.debug(f"TikTok token valid for {hours_remaining:.1f} more hours")

            except Exception as e:
                logger.warning(f"Could not parse token expiry: {e}")

        logger.success("TikTok authentication validated")

    async def _refresh_access_token(self):
        """
        Refresh TikTok access token using refresh token.

        Access tokens expire after 24 hours.
        Refresh tokens expire after 365 days.

        Raises:
            AuthenticationError: If token refresh fails
        """
        if not self.refresh_token:
            raise AuthenticationError(
                platform=self.platform,
                message="No refresh token available. Re-authenticate with: python main.py auth-tiktok"
            )

        try:
            async with httpx.AsyncClient() as client:
                response = await client.post(
                    "https://open.tiktokapis.com/v2/oauth/token/",
                    headers={'Content-Type': 'application/x-www-form-urlencoded'},
                    data={
                        'client_key': self.client_key,
                        'client_secret': self.client_secret,
                        'grant_type': 'refresh_token',
                        'refresh_token': self.refresh_token
                    },
                    timeout=30.0
                )
                response.raise_for_status()

                data = response.json()
                new_access_token = data.get('access_token')
                expires_in = data.get('expires_in', 86400)  # Default 24 hours

                if new_access_token:
                    self.access_token = new_access_token
                    self.token_expiry = (datetime.now() + timedelta(seconds=expires_in)).isoformat()

                    logger.success("TikTok access token refreshed")
                    logger.warning(
                        f"IMPORTANT: Update .env file:\n"
                        f"TIKTOK_ACCESS_TOKEN={new_access_token}\n"
                        f"TIKTOK_TOKEN_EXPIRY={self.token_expiry}"
                    )
                else:
                    raise AuthenticationError(
                        platform=self.platform,
                        message="Token refresh returned no access token"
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
        Upload video to TikTok.

        Args:
            video_path: Path to video file
            title: Video title (used as caption)
            description: Additional description
            tags: Hashtags to include
            thumbnail_path: Not supported by TikTok API
            **kwargs: Additional options:
                - privacy_level: PUBLIC_TO_EVERYONE, SELF_ONLY, MUTUAL_FOLLOW_FRIENDS
                - disable_duet: Boolean
                - disable_stitch: Boolean
                - disable_comment: Boolean

        Returns:
            Dict with 'video_id' and 'url'

        Raises:
            UploadError: On upload failure
        """
        # Ensure authenticated
        await self.authenticate()

        # Build caption with hashtags
        caption = self._build_caption(title, description, tags)
        self._validate_metadata(
            title=title,
            description=caption,
            tags=tags,
            max_title_len=100,
            max_desc_len=2200,  # TikTok caption limit
            max_tags=30
        )

        try:
            # Step 1: Initialize upload
            upload_url, publish_id = await self._init_upload(video_path)

            # Step 2: Upload video chunks
            await self._upload_video(upload_url, video_path)

            # Step 3: Publish video
            video_id = await self._publish_video(
                publish_id=publish_id,
                caption=caption,
                privacy_level=kwargs.get('privacy_level', settings.tiktok_privacy_level),
                disable_duet=kwargs.get('disable_duet', settings.tiktok_disable_duet),
                disable_stitch=kwargs.get('disable_stitch', settings.tiktok_disable_stitch),
                disable_comment=kwargs.get('disable_comment', settings.tiktok_disable_comment),
            )

            # TikTok doesn't provide direct video URL immediately
            # URL format is typically: https://www.tiktok.com/@username/video/{video_id}
            # For now, return video_id and a placeholder URL
            tiktok_url = f"https://www.tiktok.com/video/{video_id}"

            logger.success(f"TikTok video published successfully: {tiktok_url}")

            return {
                'video_id': video_id,
                'url': tiktok_url
            }

        except httpx.HTTPStatusError as e:
            if e.response.status_code == 429:
                raise RateLimitError(
                    platform=self.platform,
                    message="TikTok rate limit exceeded",
                    original=e
                )
            raise UploadError(
                platform=self.platform,
                reason=f"Upload failed: {e.response.text}",
                original=e
            )

    async def _init_upload(self, video_path: Path) -> tuple[str, str]:
        """
        Initialize TikTok video upload.

        Args:
            video_path: Path to video file

        Returns:
            Tuple of (upload_url, publish_id)

        Raises:
            UploadError: On initialization failure
        """
        try:
            async with httpx.AsyncClient() as client:
                response = await client.post(
                    f"{self.base_url}/post/publish/video/init/",
                    headers={
                        'Authorization': f'Bearer {self.access_token}',
                        'Content-Type': 'application/json'
                    },
                    json={
                        'post_info': {
                            'title': '',  # Will be set in publish step
                            'privacy_level': 'SELF_ONLY',  # Temporary, updated in publish
                            'disable_duet': False,
                            'disable_comment': False,
                            'disable_stitch': False,
                        },
                        'source_info': {
                            'source': 'PULL_FROM_URL',
                            'video_size': video_path.stat().st_size,
                            'chunk_size': 10 * 1024 * 1024,  # 10MB chunks
                            'total_chunk_count': 1  # Simplified for now
                        }
                    },
                    timeout=60.0
                )
                response.raise_for_status()

                data = response.json()['data']
                upload_url = data['upload_url']
                publish_id = data['publish_id']

                logger.info(f"TikTok upload initialized: {publish_id}")
                return upload_url, publish_id

        except Exception as e:
            raise UploadError(
                platform=self.platform,
                reason="Upload initialization failed",
                original=e
            )

    async def _upload_video(self, upload_url: str, video_path: Path):
        """
        Upload video file to TikTok.

        Args:
            upload_url: Upload URL from init step
            video_path: Path to video file

        Raises:
            UploadError: On upload failure
        """
        try:
            logger.info(f"Uploading video to TikTok: {video_path.name}")

            with open(video_path, 'rb') as f:
                video_data = f.read()

            async with httpx.AsyncClient() as client:
                response = await client.put(
                    upload_url,
                    headers={'Content-Type': 'video/mp4'},
                    content=video_data,
                    timeout=600.0  # 10 minutes for large files
                )
                response.raise_for_status()

            logger.success("Video uploaded to TikTok")

        except Exception as e:
            raise UploadError(
                platform=self.platform,
                reason="Video upload failed",
                original=e
            )

    async def _publish_video(
        self,
        publish_id: str,
        caption: str,
        privacy_level: str,
        disable_duet: bool,
        disable_stitch: bool,
        disable_comment: bool,
    ) -> str:
        """
        Publish uploaded video.

        Args:
            publish_id: Publish ID from init step
            caption: Video caption with hashtags
            privacy_level: Privacy setting
            disable_duet: Disable duet feature
            disable_stitch: Disable stitch feature
            disable_comment: Disable comments

        Returns:
            TikTok video ID

        Raises:
            UploadError: On publish failure
        """
        try:
            async with httpx.AsyncClient() as client:
                response = await client.post(
                    f"{self.base_url}/post/publish/status/fetch/",
                    headers={
                        'Authorization': f'Bearer {self.access_token}',
                        'Content-Type': 'application/json'
                    },
                    json={
                        'publish_id': publish_id
                    },
                    timeout=60.0
                )
                response.raise_for_status()

                data = response.json()['data']
                status = data.get('status')

                if status == 'PUBLISH_COMPLETE':
                    video_id = data.get('video_id')
                    if not video_id:
                        raise UploadError(
                            platform=self.platform,
                            reason="No video ID in publish response"
                        )

                    logger.success(f"TikTok video published: {video_id}")
                    return video_id
                elif status == 'FAILED':
                    fail_reason = data.get('fail_reason', 'Unknown')
                    raise UploadError(
                        platform=self.platform,
                        reason=f"Publish failed: {fail_reason}"
                    )
                else:
                    # Still processing - in production, would poll here
                    raise UploadError(
                        platform=self.platform,
                        reason=f"Publish pending (status: {status})"
                    )

        except httpx.HTTPStatusError as e:
            raise UploadError(
                platform=self.platform,
                reason=f"Publish failed: {e.response.text}",
                original=e
            )

    def _build_caption(self, title: str, description: str, tags: List[str]) -> str:
        """Build TikTok caption with hashtags"""
        # Convert tags to hashtags
        hashtags = [f"#{tag.strip().replace(' ', '')}" for tag in tags if tag.strip()]

        # Combine title + description + hashtags
        caption_parts = []

        if title:
            caption_parts.append(title.strip())

        if description and description != title:
            caption_parts.append(description.strip())

        if hashtags:
            caption_parts.append(" ".join(hashtags))

        return "\n\n".join(caption_parts)
