"""
Facebook Page video uploader using Facebook Graph API.

Features:
- Facebook Graph API v21.0 for Page videos
- Page Access Token authentication
- Resumable uploads for large files
- Video description with hashtags
- Published vs draft mode
"""

from pathlib import Path
from typing import Dict, List, Optional
import httpx

from loguru import logger

from config.settings import settings
from modules.upload.base_uploader import (
    BaseUploader,
    AuthenticationError,
    RateLimitError,
    UploadError,
)


class FacebookUploader(BaseUploader):
    """
    Facebook Page video uploader using Graph API.

    Supports:
    - Page video uploads
    - Video description with hashtags
    - Thumbnail/cover photo
    - Published vs draft mode
    - Cross-posting to Instagram
    """

    platform = "facebook"

    def __init__(self):
        super().__init__()

        self.page_access_token = settings.facebook_page_access_token
        self.page_id = settings.facebook_page_id
        self.base_url = "https://graph.facebook.com/v21.0"
        self._resolved_page_token = False

    async def _ensure_page_token(self, client: httpx.AsyncClient) -> None:
        """
        Accept either a real Page token or a User token in settings.
        If a User token is provided, resolve the target page's access_token via /me/accounts
        and switch to it in-memory for this run.
        """
        if self._resolved_page_token:
            return

        # Probe token identity. For a real Page token, /me usually returns the page itself.
        me_resp = await client.get(
            f"{self.base_url}/me",
            params={"fields": "id,name", "access_token": self.page_access_token},
            timeout=30.0,
        )
        me_resp.raise_for_status()
        me_data = me_resp.json()
        me_id = str(me_data.get("id", ""))

        if me_id == str(self.page_id):
            self._resolved_page_token = True
            return

        # Looks like a user token. Try to derive the page token automatically.
        accounts_resp = await client.get(
            f"{self.base_url}/me/accounts",
            params={
                "fields": "id,name,access_token,tasks",
                "access_token": self.page_access_token,
            },
            timeout=30.0,
        )
        accounts_resp.raise_for_status()
        accounts = accounts_resp.json().get("data", [])
        target = next((a for a in accounts if str(a.get("id")) == str(self.page_id)), None)

        if not target:
            raise AuthenticationError(
                platform=self.platform,
                message=(
                    "FACEBOOK_PAGE_ACCESS_TOKEN appears to be a USER token, and the target page "
                    f"'{self.page_id}' was not found in /me/accounts. Ensure the user has page access."
                ),
            )

        page_token = target.get("access_token")
        if not page_token:
            raise AuthenticationError(
                platform=self.platform,
                message=(
                    "FACEBOOK_PAGE_ACCESS_TOKEN appears to be a USER token, but /me/accounts did not "
                    "return a page access_token for the target page."
                ),
            )

        logger.warning(
            "Facebook: USER token detected in FACEBOOK_PAGE_ACCESS_TOKEN. "
            f"Auto-resolved Page token for '{target.get('name', self.page_id)}' via /me/accounts for this run."
        )
        self.page_access_token = page_token
        self._resolved_page_token = True

    async def authenticate(self) -> None:
        """
        Validate Facebook Page access token.

        Raises:
            AuthenticationError: If token is missing or invalid
        """
        if not self.page_access_token:
            raise AuthenticationError(
                platform=self.platform,
                message="Facebook Page access token not configured. "
                        "See docs/UPLOAD_SETUP.md for setup instructions."
            )

        if not self.page_id:
            raise AuthenticationError(
                platform=self.platform,
                message="Facebook Page ID not configured. "
                        "See docs/UPLOAD_SETUP.md for setup instructions."
            )

        # Validate token by checking page info
        try:
            async with httpx.AsyncClient() as client:
                await self._ensure_page_token(client)
                response = await client.get(
                    f"{self.base_url}/{self.page_id}",
                    params={
                        'fields': 'id,name',
                        'access_token': self.page_access_token
                    },
                    timeout=30.0
                )
                response.raise_for_status()

                data = response.json()
                page_name = data.get('name', 'Unknown')
                logger.success(f"Facebook authentication validated for page: {page_name}")

                # Validate required permissions for video publishing.
                # "pages_manage_posts" is required for Page feed/video publishing.
                perm_resp = await client.get(
                    f"{self.base_url}/me/permissions",
                    params={"access_token": self.page_access_token},
                    timeout=30.0,
                )
                if perm_resp.status_code == 200:
                    perm_data = perm_resp.json().get("data", [])
                    granted = {
                        p.get("permission")
                        for p in perm_data
                        if p.get("status") == "granted"
                    }
                    required = {"pages_manage_posts", "pages_read_engagement"}
                    missing = sorted(required - granted)
                    if missing:
                        raise AuthenticationError(
                            platform=self.platform,
                            message=(
                                "Facebook token is missing required permissions: "
                                f"{', '.join(missing)}. "
                                "Re-authorize user token with these scopes and regenerate page token."
                            ),
                        )

        except httpx.HTTPStatusError as e:
            raise AuthenticationError(
                platform=self.platform,
                message=f"Invalid Page access token: {e.response.text}",
                original=e
            )
        except Exception as e:
            raise AuthenticationError(
                platform=self.platform,
                message="Token validation failed",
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
        Upload video to Facebook Page.

        Args:
            video_path: Path to video file
            title: Video title
            description: Video description with hashtags
            tags: Tags to append to description
            thumbnail_path: Optional cover photo
            **kwargs: Additional options:
                - published: Publish immediately (default) or save as draft

        Returns:
            Dict with 'video_id' and 'url'

        Raises:
            UploadError: On upload failure
        """
        # Ensure authenticated
        await self.authenticate()

        # Build description with hashtags
        caption = self._build_caption(title, description, tags)
        self._validate_metadata(
            title=title,
            description=caption,
            tags=tags,
            max_title_len=255,  # Facebook title limit
            max_desc_len=63206,  # Facebook description limit
            max_tags=50
        )

        try:
            # Upload video file
            video_id = await self._upload_video(
                video_path=video_path,
                title=title,
                description=caption,
                published=kwargs.get('published', settings.facebook_published)
            )

            # Upload thumbnail if provided
            if thumbnail_path and thumbnail_path.exists():
                try:
                    await self._upload_thumbnail(video_id, thumbnail_path)
                except Exception as e:
                    logger.warning(f"Thumbnail upload failed: {e}")
                    # Don't fail entire upload for thumbnail issue

            # Generate Facebook video URL
            facebook_url = f"https://www.facebook.com/{self.page_id}/videos/{video_id}"

            logger.success(f"Facebook video uploaded successfully: {facebook_url}")

            return {
                'video_id': video_id,
                'url': facebook_url
            }

        except httpx.HTTPStatusError as e:
            if e.response.status_code == 429:
                raise RateLimitError(
                    platform=self.platform,
                    message="Facebook rate limit exceeded",
                    original=e
                )
            raise UploadError(
                platform=self.platform,
                reason=f"Upload failed: {e.response.text}",
                original=e
            )

    async def _upload_video(
        self,
        video_path: Path,
        title: str,
        description: str,
        published: bool
    ) -> str:
        """
        Upload video file to Facebook Page.

        Args:
            video_path: Path to video file
            title: Video title
            description: Video description
            published: Publish immediately or save as draft

        Returns:
            Facebook video ID

        Raises:
            UploadError: On upload failure
        """
        try:
            logger.info(f"Uploading video to Facebook: {video_path.name}")

            # Open video file
            with open(video_path, 'rb') as video_file:
                # Upload using multipart form data
                async with httpx.AsyncClient() as client:
                    response = await client.post(
                        f"{self.base_url}/{self.page_id}/videos",
                        params={
                            'access_token': self.page_access_token
                        },
                        data={
                            'title': title,
                            'description': description,
                            'published': str(published).lower(),
                        },
                        files={
                            'source': ('video.mp4', video_file, 'video/mp4')
                        },
                        timeout=600.0  # 10 minutes for large files
                    )
                    response.raise_for_status()

                    data = response.json()
                    video_id = data.get('id')

                    if not video_id:
                        raise UploadError(
                            platform=self.platform,
                            reason="No video ID in upload response"
                        )

                    logger.success(f"Video uploaded to Facebook: {video_id}")
                    return video_id

        except httpx.HTTPStatusError as e:
            response_text = ""
            try:
                response_text = e.response.text
            except Exception:
                response_text = str(e)
            if "No permission to publish the video" in response_text:
                raise AuthenticationError(
                    platform=self.platform,
                    message=(
                        "Page token exists but lacks publish permission for this Page. "
                        "Common causes: token is not a valid Page token, the user lost Page task/role "
                        "(Create Content / Admin), app permissions were changed and token was not regenerated, "
                        "or the app is not in Live mode for this user/page."
                    ),
                    original=e,
                )
            raise UploadError(
                platform=self.platform,
                reason=f"Video upload failed: {response_text}",
                original=e
            )
        except Exception as e:
            raise UploadError(
                platform=self.platform,
                reason="Video upload failed",
                original=e
            )

    async def _upload_thumbnail(self, video_id: str, thumbnail_path: Path):
        """
        Upload custom thumbnail for video.

        Args:
            video_id: Facebook video ID
            thumbnail_path: Path to thumbnail image

        Raises:
            UploadError: On thumbnail upload failure
        """
        try:
            logger.info(f"Uploading thumbnail for video {video_id}")

            with open(thumbnail_path, 'rb') as thumb_file:
                async with httpx.AsyncClient() as client:
                    response = await client.post(
                        f"{self.base_url}/{video_id}",
                        params={
                            'access_token': self.page_access_token
                        },
                        files={
                            'thumb': ('thumbnail.jpg', thumb_file, 'image/jpeg')
                        },
                        timeout=60.0
                    )
                    response.raise_for_status()

            logger.success("Thumbnail uploaded successfully")

        except Exception as e:
            raise UploadError(
                platform=self.platform,
                reason="Thumbnail upload failed",
                original=e
            )

    def _build_caption(self, title: str, description: str, tags: List[str]) -> str:
        """Build Facebook description with title and hashtags"""
        # Convert tags to hashtags
        hashtags = [f"#{tag.strip().replace(' ', '')}" for tag in tags if tag.strip()]

        # Combine title + description + hashtags
        caption_parts = []

        # Facebook supports title in the title field, so just use description
        if description:
            caption_parts.append(description.strip())

        if hashtags:
            caption_parts.append("\n\n" + " ".join(hashtags))

        return "".join(caption_parts)
