"""
YouTube Analytics Client
Handles fetching performance data (views, retention, CTR) for videos.
"""
from loguru import logger
from googleapiclient.discovery import build
from google_auth_oauthlib.flow import InstalledAppFlow
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from config.settings import settings

SCOPES = [
    'https://www.googleapis.com/auth/yt-analytics.readonly',
    'https://www.googleapis.com/auth/youtube.readonly'
]

class YouTubeAnalyticsClient:
    def __init__(self, secrets_file: str = "client_secret.json"):
        self.secrets_file = settings.root_dir / secrets_file
        self.token_file = self._resolve_token_file()
        self.service = None
        self.api_service = None # Data API for listing videos
        self.analytics_api_disabled = False

    def _resolve_token_file(self):
        """Use dedicated analytics token file; fall back from legacy token.json if needed."""
        dedicated_path = settings.root_dir / "youtube_analytics_token.json"
        legacy_path = settings.root_dir / "token.json"

        if dedicated_path.exists() and dedicated_path.is_dir():
            logger.warning(
                f"'{dedicated_path.name}' is a directory; analytics OAuth token will fall back to legacy token.json."
            )
        else:
            return dedicated_path

        if legacy_path.exists() and legacy_path.is_dir():
            # Both paths are directories — neither can be opened for writing.
            # Returning dedicated_path here would cause PermissionError inside
            # authenticate() at `open(self.token_file, 'w')`.  Raise early so
            # the error is actionable instead of cryptic.
            raise RuntimeError(
                f"Both '{dedicated_path}' and '{legacy_path}' are directories, not files. "
                "Docker bind-mount created them as directories before placeholder files existed. "
                "Fix: python scripts/preflight_check.py --fix  then restart the container."
            )
        return legacy_path

    def authenticate(self):
        """Authenticate with YouTube API using OAuth 2.0"""
        creds = None
        # The file token.json stores the user's access and refresh tokens
        if self.token_file.exists():
            try:
                creds = Credentials.from_authorized_user_file(str(self.token_file), SCOPES)
            except Exception as e:
                logger.warning(f"Invalid token.json, need re-auth: {e}")

        # If there are no (valid) credentials available, let the user log in.
        if not creds or not creds.valid:
            if creds and creds.expired and creds.refresh_token:
                try:
                    creds.refresh(Request())
                except Exception:
                    logger.warning("Token refresh failed, re-authenticating...")
                    creds = None
            
            if not creds:
                if not self.secrets_file.exists():
                    logger.error(f"Secrets file not found at {self.secrets_file}. Cannot authenticate.")
                    return False
                    
                flow = InstalledAppFlow.from_client_secrets_file(str(self.secrets_file), SCOPES)
                creds = flow.run_local_server(port=0)
            
            # Save the credentials for the next run
            with open(self.token_file, 'w') as token:
                token.write(creds.to_json())

        try:
            self.service = build('youtubeAnalytics', 'v2', credentials=creds)
            self.api_service = build('youtube', 'v3', credentials=creds)
            logger.success("Authenticated with YouTube Analytics API")
            return True
        except Exception as e:
            logger.error(f"Failed to build API service: {e}")
            return False

    def get_channel_id(self):
        """Get the authorized channel's ID"""
        if not self.api_service:
            return None
        response = self.api_service.channels().list(mine=True, part='id').execute()
        return response['items'][0]['id']

    def get_video_metrics(self, video_id: str):
        """
        Fetch metrics for a specific video.
        Returns: {
            'views': int,
            'avg_view_percentage': float,
            'likes': int,
            'dislikes': int,
            'comments': int,
            'shares': int
        }
        Uses averageViewPercentage as the correct Shorts retention metric
        (annotationClickThroughRate is NOT applicable to Shorts).
        """
        if self.analytics_api_disabled:
            return None

        if not self.service:
            if not self.authenticate():
                return None

        try:
            response = self.service.reports().query(
                ids='channel==MINE',
                startDate='2020-01-01',
                endDate='2030-12-31',
                metrics='views,averageViewPercentage,likes,dislikes,comments,shares',
                filters=f'video=={video_id}'
            ).execute()

            if 'rows' in response and response['rows']:
                row = response['rows'][0]
                return {
                    'views': row[0],
                    'avg_view_percentage': row[1] / 100.0 if row[1] else 0.0,
                    'likes': row[2] if len(row) > 2 else 0,
                    'dislikes': row[3] if len(row) > 3 else 0,
                    'comments': row[4] if len(row) > 4 else 0,
                    'shares': row[5] if len(row) > 5 else 0,
                }
            return None

        except Exception as e:
            error_text = str(e)
            if (
                "accessNotConfigured" in error_text
                or "youtubeanalytics.googleapis.com" in error_text and "disabled" in error_text
                or "YouTube Analytics API has not been used in project" in error_text
            ):
                self.analytics_api_disabled = True
                logger.warning(
                    "YouTube Analytics API is disabled or not enabled in Google Cloud for this project. "
                    "Skipping remaining analytics fetches for this run and using local proxy scores. "
                    "Enable 'YouTube Analytics API' in Google Cloud Console, then retry."
                )
                return None
            logger.error(f"Analytics query failed for {video_id}: {e}")
            return None

    def get_audience_retention(self, video_id: str):
        """
        Fetch audience retention data to identify drop-off points.
        Returns: list of (elapsed_seconds, relative_retention_pct) tuples
        or None if unavailable.
        """
        if self.analytics_api_disabled:
            return None

        if not self.service:
            if not self.authenticate():
                return None

        try:
            response = self.service.reports().query(
                ids='channel==MINE',
                startDate='2020-01-01',
                endDate='2030-12-31',
                metrics='audienceWatchRatio,relativeRetentionPerformance',
                filters=f'video=={video_id}',
                dimensions='elapsedVideoTimeRatio',
                sort='elapsedVideoTimeRatio',
            ).execute()

            if 'rows' in response and response['rows']:
                retention_data = []
                for row in response['rows']:
                    ratio = float(row[0])
                    watch_ratio = float(row[1])
                    retention = float(row[2])
                    retention_data.append({
                        'time_ratio': ratio,
                        'watch_ratio': watch_ratio,
                        'relative_retention': retention,
                    })
                return retention_data
            return None

        except Exception as e:
            logger.debug(f"Audience retention query failed for {video_id}: {e}")
            return None

    def query_channel_report(
        self,
        start_date: str,
        end_date: str,
        metrics: str,
        dimensions: str = "day",
        sort: str = "day",
    ):
        """
        Query channel-level YouTube Analytics report.
        Returns API response dict or None on auth failure.
        """
        if self.analytics_api_disabled:
            return None

        if not self.service:
            if not self.authenticate():
                return None

        kwargs = {
            "ids": "channel==MINE",
            "startDate": start_date,
            "endDate": end_date,
            "metrics": metrics,
        }
        if dimensions:
            kwargs["dimensions"] = dimensions
        if sort:
            kwargs["sort"] = sort
        return self.service.reports().query(**kwargs).execute()
