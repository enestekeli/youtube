"""
YouTube uploader with OAuth 2.0 and resumable uploads.

Features:
- OAuth 2.0 authentication with token refresh
- Resumable uploads for large video files (10MB chunks)
- Thumbnail upload and metadata management
- Privacy settings (public/unlisted/private)
- Playlist auto-add support
"""

from pathlib import Path
from typing import Dict, List, Optional
import time
import io
import asyncio

from loguru import logger
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload, MediaIoBaseUpload
from google_auth_oauthlib.flow import InstalledAppFlow
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.errors import HttpError

from config.settings import settings
from modules.upload.base_uploader import (
    BaseUploader,
    AuthenticationError,
    RateLimitError,
    ValidationError,
    UploadError,
)

# YouTube Data API v3 scopes for upload
YOUTUBE_UPLOAD_SCOPES = [
    'https://www.googleapis.com/auth/youtube.upload',
    'https://www.googleapis.com/auth/youtube',
    'https://www.googleapis.com/auth/youtube.force-ssl'
]


class YouTubeUploader(BaseUploader):
    """
    YouTube video uploader with resumable upload support.

    Supports:
    - OAuth 2.0 authentication
    - Resumable uploads (10MB chunks)
    - Custom thumbnails
    - Metadata (title, description, tags)
    - Privacy settings
    - Playlist assignment
    """

    platform = "youtube"

    def __init__(self):
        super().__init__()

        self.secrets_file = settings.root_dir / settings.youtube_client_secret_file
        self.token_file = settings.root_dir / settings.youtube_upload_token_file
        self.service = None

    async def authenticate(self) -> None:
        """
        Authenticate with YouTube Data API using OAuth 2.0.

        Raises:
            AuthenticationError: If authentication fails
        """
        creds = None

        # Load existing credentials
        if self.token_file.exists():
            try:
                creds = Credentials.from_authorized_user_file(
                    str(self.token_file),
                    YOUTUBE_UPLOAD_SCOPES
                )
                logger.debug("Loaded YouTube upload credentials from token file")
            except Exception as e:
                logger.warning(f"Invalid token file, need re-auth: {e}")

        # Refresh or create new credentials
        if not creds or not creds.valid:
            if creds and creds.expired and creds.refresh_token:
                try:
                    logger.info("Refreshing YouTube upload token...")
                    creds.refresh(Request())
                    logger.success("Token refreshed successfully")
                except Exception as e:
                    logger.warning(f"Token refresh failed: {e}, re-authenticating...")
                    creds = None

            if not creds:
                if not self.secrets_file.exists():
                    raise AuthenticationError(
                        platform=self.platform,
                        message=f"Client secrets file not found: {self.secrets_file}. "
                                f"See docs/UPLOAD_SETUP.md for setup instructions."
                    )

                try:
                    logger.info("Starting OAuth 2.0 flow for YouTube upload...")
                    flow = InstalledAppFlow.from_client_secrets_file(
                        str(self.secrets_file),
                        YOUTUBE_UPLOAD_SCOPES
                    )
                    creds = flow.run_local_server(port=0)
                    logger.success("OAuth flow completed successfully")
                except Exception as e:
                    raise AuthenticationError(
                        platform=self.platform,
                        message="OAuth flow failed",
                        original=e
                    )

            # Save credentials for next run
            try:
                with open(self.token_file, 'w') as token:
                    token.write(creds.to_json())
                logger.debug(f"Saved credentials to {self.token_file}")
            except Exception as e:
                logger.warning(f"Could not save token: {e}")

        # Build YouTube Data API service
        try:
            self.service = build('youtube', 'v3', credentials=creds)
            logger.success("YouTube Data API service initialized")
        except Exception as e:
            raise AuthenticationError(
                platform=self.platform,
                message="Failed to build YouTube API service",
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
        Upload video to YouTube with resumable upload.

        Args:
            video_path: Path to video file
            title: Video title (max 100 chars)
            description: Video description (max 5000 chars)
            tags: List of tags (max 500 chars total, 15 tags max)
            thumbnail_path: Optional custom thumbnail
            **kwargs: Additional options:
                - privacy: "public", "unlisted", or "private"
                - category_id: YouTube category ID (default: 24 = Entertainment)
                - playlist_id: Add to playlist
                - made_for_kids: Boolean
                - notify_subscribers: Boolean

        Returns:
            Dict with 'video_id' and 'url'

        Raises:
            UploadError: On upload failure
        """
        # Ensure authenticated
        if not self.service:
            await self.authenticate()

        # Validate metadata
        self._validate_metadata(
            title=title,
            description=description,
            tags=tags,
            max_title_len=100,
            max_desc_len=5000,
            max_tags=15
        )

        # Extract options
        privacy = kwargs.get('privacy', settings.youtube_upload_privacy)
        category_id = kwargs.get('category_id', settings.youtube_upload_category_id)
        made_for_kids = kwargs.get('made_for_kids', settings.youtube_upload_made_for_kids)
        notify_subscribers = kwargs.get('notify_subscribers', settings.youtube_upload_notify_subscribers)

        # Build request body
        body = {
            'snippet': {
                'title': title,
                'description': description,
                'tags': tags,
                'categoryId': category_id,
            },
            'status': {
                'privacyStatus': privacy,
                'selfDeclaredMadeForKids': made_for_kids,
            },
            'notifySubscribers': notify_subscribers,
        }

        # Create media upload
        media = MediaFileUpload(
            str(video_path),
            chunksize=10 * 1024 * 1024,  # 10MB chunks
            resumable=True,
            mimetype='video/mp4'
        )

        # Upload video
        try:
            logger.info(f"Uploading video to YouTube: {video_path.name}")
            logger.debug(f"Title: {title}")
            logger.debug(f"Privacy: {privacy}")

            request = self.service.videos().insert(
                part="snippet,status",
                body=body,
                media_body=media
            )

            response = None
            retries = 0
            max_retries = 5

            while response is None:
                try:
                    status, response = request.next_chunk()
                    if status:
                        progress = int(status.progress() * 100)
                        logger.info(f"Upload progress: {progress}%")
                except HttpError as e:
                    if e.resp.status in [500, 502, 503, 504]:
                        # Retriable server errors
                        retries += 1
                        if retries > max_retries:
                            raise UploadError(
                                platform=self.platform,
                                reason=f"Upload failed after {max_retries} retries",
                                original=e
                            )
                        logger.warning(f"Server error, retrying ({retries}/{max_retries})...")
                        time.sleep(2 ** retries)  # Exponential backoff
                    else:
                        # Non-retriable error
                        raise self._handle_http_error(e)

            video_id = response['id']
            video_url = f"https://youtu.be/{video_id}"

            logger.success(f"Video uploaded successfully: {video_url}")

        except HttpError as e:
            raise self._handle_http_error(e)
        except Exception as e:
            raise UploadError(
                platform=self.platform,
                reason="Upload failed",
                original=e
            )

        # Upload custom thumbnail if provided
        if thumbnail_path:
            if not thumbnail_path.exists():
                logger.error(f"❌ Thumbnail file not found: {thumbnail_path}")
            else:
                try:
                    logger.info(f"📸 Uploading thumbnail: {thumbnail_path.name}")
                    await self._upload_thumbnail(video_id, thumbnail_path)
                    logger.success("✅ Thumbnail uploaded successfully!")
                except Exception as e:
                    logger.error(f"❌ Thumbnail upload failed: {type(e).__name__}: {e}")
                    import traceback
                    logger.debug(f"Thumbnail upload error traceback:\n{traceback.format_exc()}")
                    # Don't fail entire upload for thumbnail issue
        else:
            logger.warning("⚠️ No thumbnail path provided for upload")

        # Add to playlist if specified
        playlist_id = kwargs.get('playlist_id') or settings.youtube_upload_playlist_id
        if playlist_id:
            try:
                await self._add_to_playlist(video_id, playlist_id)
            except Exception as e:
                logger.warning(f"Playlist add failed: {e}")
                # Don't fail entire upload for playlist issue

        # Upload SRT captions if provided
        srt_path = kwargs.get('srt_path')
        if srt_path and Path(srt_path).exists():
            try:
                logger.info(f"📝 Uploading SRT captions: {srt_path}")
                await self._upload_captions(video_id, Path(srt_path))
                logger.success("✅ SRT captions uploaded!")
            except Exception as e:
                logger.warning(f"❌ Caption upload failed (non-critical): {e}")

        # Pin engagement comment to boost early interaction
        comment_text = kwargs.get('pinned_comment')
        if comment_text:
            try:
                await self._pin_comment(video_id, str(comment_text))
            except Exception as e:
                logger.warning(f"❌ Comment pin failed (non-critical): {e}")

        return {
            'video_id': video_id,
            'url': video_url
        }

    async def _pin_comment(self, video_id: str, comment_text: str):
        """Post a comment and pin it to the video (drives early engagement)."""
        snippet = {
            "snippet": {
                "videoId": video_id,
                "topLevelComment": {
                    "snippet": {
                        "textOriginal": comment_text,
                    }
                }
            }
        }
        comment = await asyncio.to_thread(
            self.api_service.commentThreads().insert(
                part="snippet",
                body=snippet,
            ).execute
        )
        comment_id = comment["id"]
        logger.info(f"Comment posted: {comment_id}")

        # Pin it
        await asyncio.to_thread(
            self.api_service.commentThreads().update(
                part="id,snippet",
                body={
                    "id": comment_id,
                    "snippet": {
                        "videoId": video_id,
                        "isPinned": True,
                    }
                },
            ).execute
        )
        logger.success(f"Comment pinned: \"{comment_text[:60]}...\"")

    async def _upload_captions(self, video_id: str, srt_path: Path):
        """Upload SRT captions to YouTube video."""
        srt_content = srt_path.read_text(encoding="utf-8")
        snippet = {
            "snippet": {
                "videoId": video_id,
                "language": "en",
                "name": "English",
            }
        }
        media = MediaIoBaseUpload(
            io.BytesIO(srt_content.encode("utf-8")),
            mimetype="application/octet-stream",
            resumable=False,
        )
        caption = await asyncio.to_thread(
            self.api_service.captions().insert(
                part="snippet",
                body=snippet,
                media_body=media,
            ).execute
        )
        logger.info(f"Caption ID: {caption.get('id')}")

    async def _upload_thumbnail(self, video_id: str, thumbnail_path: Path):
        """
        Upload custom thumbnail for a video.

        Args:
            video_id: YouTube video ID
            thumbnail_path: Path to thumbnail image

        Raises:
            UploadError: On thumbnail upload failure
        """
        try:
            # Check file size (YouTube max: 2MB)
            file_size_mb = thumbnail_path.stat().st_size / (1024 * 1024)
            logger.info(f"Uploading thumbnail for video {video_id} (Size: {file_size_mb:.2f}MB)")

            if file_size_mb > 2.0:
                logger.warning(f"⚠️ Thumbnail file too large: {file_size_mb:.2f}MB (max 2MB)")
                raise UploadError(
                    platform=self.platform,
                    reason=f"Thumbnail file too large: {file_size_mb:.2f}MB (max 2MB)",
                    original=None
                )

            media = MediaFileUpload(
                str(thumbnail_path),
                mimetype='image/jpeg',
                resumable=False  # Small files don't need resumable upload
            )

            response = self.service.thumbnails().set(
                videoId=video_id,
                media_body=media
            ).execute()

            logger.success(f"✅ Thumbnail uploaded successfully! Response: {response}")
            logger.debug(f"Thumbnail upload response details: {response}")

        except HttpError as e:
            raise UploadError(
                platform=self.platform,
                reason="Thumbnail upload failed",
                original=e
            )

    async def _add_to_playlist(self, video_id: str, playlist_id: str):
        """
        Add video to a playlist.

        Args:
            video_id: YouTube video ID
            playlist_id: YouTube playlist ID

        Raises:
            UploadError: On playlist add failure
        """
        try:
            logger.info(f"Adding video {video_id} to playlist {playlist_id}")

            body = {
                'snippet': {
                    'playlistId': playlist_id,
                    'resourceId': {
                        'kind': 'youtube#video',
                        'videoId': video_id
                    }
                }
            }

            self.service.playlistItems().insert(
                part="snippet",
                body=body
            ).execute()

            logger.success("Video added to playlist successfully")

        except HttpError as e:
            raise UploadError(
                platform=self.platform,
                reason="Playlist add failed",
                original=e
            )

    def _handle_http_error(self, error: HttpError) -> UploadError:
        """
        Convert YouTube API HttpError to appropriate UploadError.

        Args:
            error: HttpError from YouTube API

        Returns:
            UploadError with appropriate type and message
        """
        status = error.resp.status
        reason = error.error_details[0].get('reason', 'Unknown') if error.error_details else 'Unknown'
        message = error.error_details[0].get('message', str(error)) if error.error_details else str(error)

        logger.error(f"YouTube API error {status}: {reason} - {message}")

        # Quota/rate limit errors
        if reason in ['quotaExceeded', 'uploadLimitExceeded']:
            return RateLimitError(
                platform=self.platform,
                message=f"{reason}: {message}",
                original=error
            )

        # Authentication errors
        if status in [401, 403]:
            return AuthenticationError(
                platform=self.platform,
                message=f"{reason}: {message}",
                original=error
            )

        # Validation errors
        if status == 400:
            return ValidationError(
                platform=self.platform,
                message=f"{reason}: {message}",
                original=error
            )

        # Generic upload error
        return UploadError(
            platform=self.platform,
            reason=f"{reason}: {message}",
            original=error,
            retry_able=(status >= 500)  # Retry on server errors
        )
