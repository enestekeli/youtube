"""
YouTube Shorts Automation System
Main entry point for the orchestration system
"""

import asyncio
import os
import sys
from pathlib import Path
from typing import Optional

# Add src to path
sys.path.insert(0, str(Path(__file__).parent / "src"))

import typer
from loguru import logger

# Configure loguru sinks/formatters
import utils.logger  # noqa: F401

from orchestrator import ShortsOrchestrator
from scheduler import ShortsScheduler
from config.settings import settings

app = typer.Typer(help="YouTube Shorts Automation System")

SHUTDOWN_TIMEOUT_SEC = 30


def _apply_performance_profile(perf_profile: str) -> None:
    profile = (perf_profile or "").strip().lower()
    if profile not in {"cpu_strict", "cpu_balanced", "gpu_turbo"}:
        raise typer.BadParameter("perf_profile must be one of: cpu_strict, cpu_balanced, gpu_turbo")

    cpu_count = os.cpu_count() or 4
    smart_workers = max(1, min(8, cpu_count))
    ocr_workers = max(1, min(8, max(2, cpu_count // 2)))

    settings.performance_profile = profile
    settings.smart_crop_parallel_enabled = True
    settings.smart_crop_workers = smart_workers
    settings.ocr_parallel_threads = ocr_workers
    settings.verify_ocr_workers = ocr_workers
    try:
        from modules.smart_crop import smart_cropper

        smart_cropper.parallel_enabled = True
        smart_cropper.parallel_workers = smart_workers
    except Exception:
        pass

    if profile == "cpu_strict":
        # Strict profile keeps quality gates while enabling CPU-oriented runtime behavior.
        settings.single_segment_render = True
        settings.ocr_use_adaptive_interval = True
        settings.cpu_only_mode = True
        settings.use_gpu = False
    elif profile == "cpu_balanced":
        settings.cpu_only_mode = True
        settings.use_gpu = False
    elif profile == "gpu_turbo":
        # Full GPU acceleration for both AI and Video
        settings.cpu_only_mode = False
        settings.use_gpu = True
        settings.face_tracking_use_gpu = False
        settings.gpu_encoder = "h264_nvenc"
        settings.video_quality = "p6" # High quality NVENC preset
        settings.single_segment_render = False # Can handle parallel better on GPU
        logger.info("🚀 Global GPU acceleration ENABLED (AI + NVENC)")


async def _run_batch(orchestrator: ShortsOrchestrator, count: int, clip_url: Optional[str]) -> int:

    """Internal helper to run multiple pipeline iterations in a single event loop"""
    success_count = 0
    for i in range(count):
        if count > 1:
            logger.info(f"\n Processing Video {i+1}/{count}")
            logger.info("-" * 30)

        try:
            result = await orchestrator.run_pipeline(clip_url=clip_url)
            logger.success(f"✅ Video {i+1} completed! Output: {result}")
            success_count += 1
        except Exception as e:
            logger.error(f"ERROR Video {i+1} failed: {e}")
            if count == 1:
                return 0, 1 # success_count, exit_code
            continue
    return success_count, 0

@app.command()
def run(
    clip_url: str = None,
    count: int = 1,
    perf_profile: str = typer.Option(
        "cpu_strict",
        "--perf-profile",
        help="Performance profile: cpu_strict | cpu_balanced | gpu_turbo",
    ),
):
    """Run the pipeline to generate one or more videos"""
    _apply_performance_profile(perf_profile)

    if count > 1:
        logger.info(f"🚀 Starting batch pipeline run for {count} videos...")
    else:
        logger.info("Starting single pipeline run...")
    
    orchestrator = ShortsOrchestrator()
    
    success_count = 0
    exit_code = 0
    try:
        # Run the entire batch (or single run) in one event loop call
        success_count, exit_code = asyncio.run(_run_batch(orchestrator, count, clip_url))
    except KeyboardInterrupt:
        logger.warning("Pipeline interrupted by user (Ctrl+C).")
        exit_code = 130
    finally:
        # Ensure long-lived clients and DB connections are closed before process exits.
        try:
            logger.info("Running shutdown sequence...")
            asyncio.run(asyncio.wait_for(orchestrator.shutdown(), timeout=SHUTDOWN_TIMEOUT_SEC))
            logger.success("Shutdown complete")
        except (asyncio.TimeoutError, TimeoutError):
            logger.warning(f"Shutdown timed out after {SHUTDOWN_TIMEOUT_SEC}s.")
        except Exception as e:
            logger.warning(f"Shutdown warning: {e}")

    if count > 1:
        logger.success(f"\n✨ Batch complete! Successfully created {success_count}/{count} videos.")
        typer.echo(f"✅ Created {success_count} videos in outputs/ directory.")
        if success_count == 0:
            exit_code = 1

    try:
        sys.stdout.flush()
        sys.stderr.flush()
    except Exception:
        pass

    if exit_code != 0:
        raise typer.Exit(code=exit_code)


@app.command()
def schedule():
    """Start the scheduler (runs daily at configured time)"""
    logger.info(f"Starting scheduler (daily at {settings.schedule_hour:02d}:{settings.schedule_minute:02d})")
    
    scheduler = ShortsScheduler()
    
    try:
        scheduler.start()
    except KeyboardInterrupt:
        logger.info("Scheduler stopped by user")
        typer.echo("\n👋 Scheduler stopped")


@app.command()
def test():
    """Test mode - validates configuration and dependencies"""
    typer.echo("🧪 Running system tests...\n")
    
    # Check FFmpeg
    import shutil
    if shutil.which("ffmpeg"):
        typer.echo("✅ FFmpeg found")
    else:
        typer.echo("ERROR FFmpeg not found in PATH", err=True)
        raise typer.Exit(1)
    
    # Check yt-dlp
    if shutil.which("yt-dlp"):
        typer.echo("✅ yt-dlp found")
    else:
        typer.echo("ERROR yt-dlp not found in PATH", err=True)
        raise typer.Exit(1)

    # Check Tesseract (local OCR) unless OCR is disabled
    if settings.ocr_mode.lower() != "off":
        if shutil.which("tesseract"):
            typer.echo("✅ Tesseract found")
        else:
            typer.echo("ERROR Tesseract not found in PATH", err=True)
            raise typer.Exit(1)
    else:
        typer.echo("⚠  OCR_MODE=off (Tesseract check skipped)", err=True)
    
    # Check API keys
    required_keys = [
        "openai_api_key",
        "deepgram_api_key",
    ]
    
    missing_keys = []
    for key in required_keys:
        if not getattr(settings, key, None):
            missing_keys.append(key)
    
    # Check optional keys
    if not settings.elevenlabs_api_key:
        typer.echo("⚠  ElevenLabs API key missing (using OpenAI TTS as primary)", err=True)

    if not settings.youtube_api_key:
        typer.echo("⚠  YouTube API key missing (using fallback music library)", err=True)
    
    if missing_keys:
        typer.echo(f"ERROR Missing API keys: {', '.join(missing_keys)}", err=True)
        raise typer.Exit(1)
    else:
        typer.echo("✅ All API keys configured")
    
    typer.echo("\n✨ All tests passed!")


@app.command()
def cleanup(
    temp: bool = typer.Option(True, help="Clean temporary files"),
    data: bool = typer.Option(True, help="Clean all data directory artifacts"),
    old_videos: bool = typer.Option(True, help="Clean old output videos"),
    keep: int = typer.Option(10, help="Number of recent videos to keep")
):
    """Clean up temporary files and old outputs"""
    from utils.cleanup import CleanupManager

    cleaner = CleanupManager()

    if temp:
        typer.echo("Cleaning temporary files...")
        deleted = cleaner.cleanup_temp_files()
        typer.echo(f"Deleted {deleted} temporary files")

    if data:
        typer.echo("Cleaning data directory artifacts...")
        deleted = cleaner.cleanup_data_dir()
        typer.echo(f"Deleted {deleted} data artifacts")

    if old_videos:
        typer.echo(f"Cleaning old videos (keeping last {keep})...")
        deleted = cleaner.cleanup_old_outputs(keep_last=keep)
        typer.echo(f"Deleted {deleted} old videos")

    size = cleaner.get_data_dir_size()
    typer.echo(f"\nData directory temp-size estimate: {size} MB")


@app.command()
def analytics():
    """Show analytics dashboard"""
    from modules.analytics import AnalyticsTracker

    tracker = AnalyticsTracker()
    tracker.print_dashboard()


@app.command(name="diagnose-14d")
def diagnose_14d():
    """Generate 14-day YouTube diagnosis report (API + local pipeline correlation)"""
    from modules.youtube_diagnosis import YouTube14DayDiagnoser

    diagnoser = YouTube14DayDiagnoser()
    try:
        report = diagnoser.run(days=14)
        json_path, md_path = diagnoser.write_reports(report)
    except Exception as e:
        typer.echo(f"ERROR: diagnose-14d failed: {e}", err=True)
        raise typer.Exit(1)

    typer.echo("14-day diagnosis completed.")
    typer.echo(f"JSON report: {json_path}")
    typer.echo(f"Markdown report: {md_path}")
    findings = report.get("findings", []) or []
    if findings:
        typer.echo("Top findings:")
        for item in findings[:3]:
            typer.echo(f"- {item}")


# =========================================================================
# SOCIAL MEDIA UPLOAD COMMANDS
# =========================================================================

@app.command(name="auth-youtube")
def auth_youtube():
    """Setup YouTube OAuth 2.0 credentials for upload"""
    typer.echo("\n🎬 YouTube Upload Authentication Setup\n")
    typer.echo("This will open a browser for OAuth 2.0 authentication.")
    typer.echo("Make sure you have created OAuth 2.0 credentials in Google Cloud Console.")
    typer.echo("See docs/UPLOAD_SETUP.md for detailed instructions.\n")

    from modules.upload.youtube_uploader import YouTubeUploader

    try:
        uploader = YouTubeUploader()
        asyncio.run(uploader.authenticate())
        typer.echo("\n✅ YouTube authentication successful!")
        typer.echo("📝 Credentials saved to youtube_upload_token.json")
        typer.echo("\n💡 You can now enable YouTube uploads in .env:")
        typer.echo("   YOUTUBE_UPLOAD_ENABLED=true")
    except Exception as e:
        typer.echo(f"\n❌ Authentication failed: {e}", err=True)
        raise typer.Exit(1)


@app.command(name="auth-tiktok")
def auth_tiktok():
    """Setup TikTok OAuth 2.0 credentials for upload (with PKCE)"""
    typer.echo("\n🎵 TikTok Upload Authentication Setup\n")

    if not settings.tiktok_client_key or not settings.tiktok_client_secret:
        typer.echo("❌ Missing TikTok credentials in .env file:", err=True)
        typer.echo("   Add TIKTOK_CLIENT_KEY and TIKTOK_CLIENT_SECRET", err=True)
        typer.echo("   See docs/UPLOAD_SETUP.md for detailed instructions.", err=True)
        raise typer.Exit(1)

    import webbrowser
    import secrets
    import hashlib
    import base64
    from urllib.parse import urlencode

    # Generate PKCE code_verifier and code_challenge
    # TikTok requires PKCE (Proof Key for Code Exchange)
    code_verifier = base64.urlsafe_b64encode(secrets.token_bytes(32)).decode('utf-8').rstrip('=')
    code_challenge = base64.urlsafe_b64encode(
        hashlib.sha256(code_verifier.encode('utf-8')).digest()
    ).decode('utf-8').rstrip('=')

    typer.echo(f"🔐 Generated PKCE code_verifier: {code_verifier[:20]}...")
    typer.echo(f"🔐 Generated code_challenge: {code_challenge[:20]}...\n")

    # Generate authorization URL with PKCE
    auth_params = {
        'client_key': settings.tiktok_client_key,
        'scope': 'video.upload,video.publish',
        'response_type': 'code',
        'redirect_uri': 'http://localhost:8000/callback',
        'state': 'tiktok_auth_state',
        'code_challenge': code_challenge,
        'code_challenge_method': 'S256'
    }
    auth_url = f"https://www.tiktok.com/v2/auth/authorize/?{urlencode(auth_params)}"

    typer.echo("📱 Opening TikTok authorization page in browser...")
    typer.echo(f"   If it doesn't open, visit: {auth_url}\n")

    webbrowser.open(auth_url)

    typer.echo("📋 After authorizing, you'll be redirected to:")
    typer.echo("   http://localhost:8000/callback?code=AUTH_CODE")
    typer.echo("\n⚠️  Copy the AUTH_CODE from the URL and paste it here:")

    auth_code = typer.prompt("Authorization Code")

    if not auth_code:
        typer.echo("❌ No authorization code provided", err=True)
        raise typer.Exit(1)

    # Exchange code for tokens (include code_verifier for PKCE)
    try:
        import httpx

        typer.echo("\n🔄 Exchanging authorization code for tokens (with PKCE)...")

        with httpx.Client() as client:
            response = client.post(
                "https://open.tiktokapis.com/v2/oauth/token/",
                headers={'Content-Type': 'application/x-www-form-urlencoded'},
                data={
                    'client_key': settings.tiktok_client_key,
                    'client_secret': settings.tiktok_client_secret,
                    'code': auth_code,
                    'grant_type': 'authorization_code',
                    'redirect_uri': 'http://localhost:8000/callback',
                    'code_verifier': code_verifier  # PKCE verification
                },
                timeout=30.0
            )
            response.raise_for_status()

            data = response.json()
            access_token = data.get('access_token')
            refresh_token = data.get('refresh_token')
            expires_in = data.get('expires_in', 86400)

            if not access_token or not refresh_token:
                typer.echo("❌ Token exchange failed: No tokens received", err=True)
                raise typer.Exit(1)

            from datetime import datetime, timedelta
            token_expiry = (datetime.now() + timedelta(seconds=expires_in)).isoformat()

            typer.echo("\n✅ TikTok authentication successful!")
            typer.echo("\n📝 Add these to your .env file:")
            typer.echo(f"   TIKTOK_ACCESS_TOKEN={access_token}")
            typer.echo(f"   TIKTOK_REFRESH_TOKEN={refresh_token}")
            typer.echo(f"   TIKTOK_TOKEN_EXPIRY={token_expiry}")
            typer.echo("\n💡 Enable TikTok uploads:")
            typer.echo("   TIKTOK_UPLOAD_ENABLED=true")

    except httpx.HTTPStatusError as e:
        typer.echo(f"\n❌ Token exchange failed: {e.response.text}", err=True)
        raise typer.Exit(1)
    except Exception as e:
        typer.echo(f"\n❌ Authentication failed: {e}", err=True)
        raise typer.Exit(1)


@app.command(name="refresh-instagram-token")
def refresh_instagram_token():
    """Refresh Instagram long-lived access token (60-day validity)"""
    typer.echo("\n📸 Instagram Token Refresh\n")

    if not settings.instagram_access_token:
        typer.echo("❌ No Instagram access token found in .env file", err=True)
        typer.echo("   See docs/UPLOAD_SETUP.md for initial setup instructions.", err=True)
        raise typer.Exit(1)

    from modules.upload.instagram_uploader import InstagramUploader

    try:
        uploader = InstagramUploader()
        typer.echo("🔄 Refreshing Instagram token...")
        asyncio.run(uploader._refresh_token())

        typer.echo("\n✅ Token refreshed successfully!")
        typer.echo("\n📝 IMPORTANT: Update your .env file with the new token:")
        typer.echo(f"   INSTAGRAM_ACCESS_TOKEN={uploader.access_token}")
        typer.echo(f"   INSTAGRAM_TOKEN_EXPIRY={uploader.token_expiry}")
        typer.echo("\n💡 Token is valid for another 60 days.")

    except Exception as e:
        typer.echo(f"\n❌ Token refresh failed: {e}", err=True)
        typer.echo("\n🔧 If token is expired, you need to generate a new one:")
        typer.echo("   See docs/UPLOAD_SETUP.md for instructions.", err=True)
        raise typer.Exit(1)


@app.command(name="retry-uploads")
def retry_uploads(
    run_id: str = typer.Argument(..., help="Run ID to retry uploads for")
):
    """Retry failed uploads for a specific pipeline run"""
    typer.echo(f"\n🔄 Retrying uploads for run: {run_id}\n")

    from database.upload_registry import UploadRegistry
    from pathlib import Path

    registry = UploadRegistry()

    # Get upload status for this run
    status = registry.get_upload_status(run_id)

    if not status:
        typer.echo(f"❌ No upload record found for run_id: {run_id}", err=True)
        raise typer.Exit(1)

    # Check for failed uploads
    failed = [p for p, s in status.items() if s['status'] == 'failed']

    if not failed:
        typer.echo("✅ No failed uploads found. All platforms succeeded!")
        return

    typer.echo(f"📋 Found {len(failed)} failed upload(s): {', '.join(failed)}")
    typer.echo("\n🔧 Attempting to retry...\n")

    # Get video path from first upload record
    video_path = None
    for platform_status in status.values():
        if 'video_path' in platform_status:
            video_path = Path(platform_status['video_path'])
            break

    if not video_path or not video_path.exists():
        typer.echo("❌ Video file not found. Cannot retry uploads.", err=True)
        raise typer.Exit(1)

    # Import uploaders
    from modules.upload.youtube_uploader import YouTubeUploader
    from modules.upload.instagram_uploader import InstagramUploader
    from modules.upload.tiktok_uploader import TikTokUploader
    from modules.upload.facebook_uploader import FacebookUploader

    uploaders = {
        'youtube': YouTubeUploader() if settings.youtube_upload_enabled else None,
        'instagram': InstagramUploader() if settings.instagram_upload_enabled else None,
        'tiktok': TikTokUploader() if settings.tiktok_upload_enabled else None,
        'facebook': FacebookUploader() if settings.facebook_upload_enabled else None,
    }

    # Load metadata from registry
    metadata = {
        'title': 'Retry Upload',
        'description': 'Retrying failed upload',
        'tags': ['shorts', 'retry']
    }

    success_count = 0

    for platform in failed:
        if platform not in uploaders or uploaders[platform] is None:
            typer.echo(f"⚠️  {platform}: Upload disabled in settings, skipping")
            continue

        try:
            typer.echo(f"🔄 Uploading to {platform}...")
            result = asyncio.run(uploaders[platform].upload(
                video_path=video_path,
                title=metadata['title'],
                description=metadata['description'],
                tags=metadata['tags']
            ))

            # Update registry
            registry.register_upload(
                run_id=run_id,
                platform=platform,
                video_path=str(video_path),
                video_id=result.get('video_id'),
                url=result.get('url'),
                status='success',
                metadata=metadata
            )

            typer.echo(f"   ✅ Success! URL: {result['url']}")
            success_count += 1

        except Exception as e:
            typer.echo(f"   ❌ Failed: {e}")
            registry.register_upload(
                run_id=run_id,
                platform=platform,
                video_path=str(video_path),
                status='failed',
                error=str(e),
                metadata=metadata
            )

    typer.echo(f"\n✨ Retry complete! {success_count}/{len(failed)} uploads succeeded.")


@app.command(name="check-upload-status")
def check_upload_status(
    run_id: str = typer.Option(None, help="Specific run ID to check")
):
    """Check upload status for recent videos"""
    from database.upload_registry import UploadRegistry
    from rich.console import Console
    from rich.table import Table

    registry = UploadRegistry()
    console = Console()

    if run_id:
        # Check specific run
        typer.echo(f"\n📊 Upload Status for Run: {run_id}\n")
        status = registry.get_upload_status(run_id)

        if not status:
            typer.echo(f"❌ No upload record found for run_id: {run_id}", err=True)
            raise typer.Exit(1)

        table = Table(title=f"Upload Status - {run_id}")
        table.add_column("Platform", style="cyan")
        table.add_column("Status", style="magenta")
        table.add_column("URL", style="green")
        table.add_column("Uploaded At", style="yellow")

        for platform, info in status.items():
            status_emoji = "✅" if info['status'] == 'success' else "❌"
            status_text = f"{status_emoji} {info['status']}"
            url = info.get('url', 'N/A')
            uploaded_at = info.get('uploaded_at', 'N/A')

            table.add_row(platform, status_text, url, uploaded_at)

        console.print(table)

    else:
        # Show recent uploads
        typer.echo("\n📊 Recent Upload Statistics\n")

        stats = registry.get_platform_stats(days=7)

        if not stats:
            typer.echo("ℹ️  No upload records found in the last 7 days.")
            return

        table = Table(title="Upload Statistics (Last 7 Days)")
        table.add_column("Platform", style="cyan")
        table.add_column("Total", style="magenta")
        table.add_column("Success", style="green")
        table.add_column("Failed", style="red")
        table.add_column("Success Rate", style="yellow")

        for platform, counts in stats.items():
            total = counts['total']
            success = counts['success']
            failed = counts['failed']
            rate = f"{(success/total*100):.1f}%" if total > 0 else "N/A"

            table.add_row(
                platform,
                str(total),
                str(success),
                str(failed),
                rate
            )

        console.print(table)

        # Show failed uploads
        failed_uploads = registry.get_failed_uploads(limit=50)

        if failed_uploads:
            typer.echo(f"\n⚠️  Found {len(failed_uploads)} failed upload(s)")
            typer.echo("💡 Use 'retry-uploads <run_id>' to retry failed uploads")


@app.command()
def tiktok_login():
    """
    TikTok RPA: Tarayıcıyı açar, giriş yapmanızı bekler ve cookies kaydeder.
    Bir kez çalıştırın — sonraki yüklemeler otomatik olur.
    """
    from modules.upload.tiktok_rpa_uploader import TikTokRPAUploader

    uploader = TikTokRPAUploader(headless=False)
    success = asyncio.run(uploader.login_interactive())
    if success:
        typer.echo("✅ TikTok giriş başarılı! Cookies kaydedildi.")
        typer.echo("   Artık 'python main.py run' ile üretilen videolar otomatik yüklenir.")
    else:
        typer.echo("❌ Giriş başarısız. Tekrar deneyin.")


@app.command()
def tiktok_upload(
    video: str = typer.Argument(..., help="Yüklenecek video dosyasının yolu"),
    caption: str = typer.Option("", "--caption", "-c", help="Video açıklaması"),
    tags: str = typer.Option(
        "moviefacts,shorts,cinema",
        "--tags",
        "-t",
        help="Virgülle ayrılmış hashtag'ler (# olmadan)",
    ),
    headless: bool = typer.Option(True, "--headless/--visible", help="Görünmez/görünür tarayıcı"),
):
    """
    TikTok RPA: Belirtilen videoyu TikTok'a yükler.
    Örnek: python main.py tiktok-upload outputs/short_xxx.mp4 -c "Harika bir sahne!" -t "horror,shorts"
    """
    from modules.upload.tiktok_rpa_uploader import TikTokRPAUploader

    video_path = Path(video)
    if not video_path.exists():
        typer.echo(f"❌ Video dosyası bulunamadı: {video_path}")
        raise typer.Exit(1)

    tag_list = [t.strip() for t in tags.split(",") if t.strip()]
    uploader = TikTokRPAUploader(headless=headless)

    typer.echo(f"TikTok'a yukleniyor: {video_path.name}")
    result = asyncio.run(uploader.upload(video_path, caption, tag_list))

    if result.get("status") == "success":
        typer.echo(f"✅ Yükleme başarılı! URL: {result.get('url', 'N/A')}")
    else:
        typer.echo(f"❌ Yükleme başarısız: {result.get('error', 'Bilinmeyen hata')}")
        raise typer.Exit(1)



@app.command()
def instagram_login():
    """
    Instagram RPA: Tarayıcıyı açar, giriş yapmanızı bekler ve cookies kaydeder.
    Bir kez çalıştırın — sonraki yüklemeler otomatik olur.
    """
    from modules.upload.instagram_rpa_uploader import InstagramRPAUploader

    uploader = InstagramRPAUploader(headless=False)
    success = asyncio.run(uploader.login_interactive())
    if success:
        typer.echo("✅ Instagram giriş başarılı! Cookies kaydedildi.")
        typer.echo("   Artık 'python main.py run' ile üretilen videolar otomatik yüklenir.")
    else:
        typer.echo("❌ Giriş başarısız. Tekrar deneyin.")


@app.command()
def instagram_upload(
    video: str = typer.Argument(..., help="Yüklenecek video dosyasının yolu"),
    caption: str = typer.Option("", "--caption", "-c", help="Video açıklaması"),
    tags: str = typer.Option(
        "moviefacts,shorts,reels",
        "--tags",
        "-t",
        help="Virgülle ayrılmış hashtag'ler (# olmadan)",
    ),
    headless: bool = typer.Option(True, "--headless/--visible", help="Görünmez/görünür tarayıcı"),
):
    """
    Instagram RPA: Belirtilen videoyu Instagram Reels olarak yükler.
    Örnek: python main.py instagram-upload outputs/short_xxx.mp4 -c "Harika sahne!" -t "horror,reels"
    """
    from modules.upload.instagram_rpa_uploader import InstagramRPAUploader

    video_path = Path(video)
    if not video_path.exists():
        typer.echo(f"❌ Video dosyası bulunamadı: {video_path}")
        raise typer.Exit(1)

    tag_list = [t.strip() for t in tags.split(",") if t.strip()]
    uploader = InstagramRPAUploader(headless=headless)

    typer.echo(f"Instagram'a yukleniyor: {video_path.name}")
    result = asyncio.run(uploader.upload(video_path, caption, tag_list))

    if result.get("status") == "success":
        typer.echo(f"✅ Yükleme başarılı! URL: {result.get('url', 'N/A')}")
    else:
        typer.echo(f"❌ Yükleme başarısız: {result.get('error', 'Bilinmeyen hata')}")
        raise typer.Exit(1)



@app.command()
def facebook_login():
    """
    Facebook RPA: Tarayıcıyı açar, kişisel hesabınızla giriş yapmanızı bekler ve cookies kaydeder.
    Bir kez çalıştırın — sonraki yüklemeler otomatik olur.
    NOT: Önce .env dosyasına FACEBOOK_PAGE_ID=sayfanizin_id ekleyin.
    """
    from modules.upload.facebook_rpa_uploader import FacebookRPAUploader

    uploader = FacebookRPAUploader(headless=False)
    success = asyncio.run(uploader.login_interactive())
    if success:
        typer.echo("✅ Facebook giriş başarılı! Cookies kaydedildi.")
        typer.echo("   Artık 'python main.py run' ile üretilen videolar otomatik yüklenir.")
    else:
        typer.echo("❌ Giriş başarısız. Tekrar deneyin.")


@app.command()
def facebook_upload(
    video: str = typer.Argument(..., help="Yüklenecek video dosyasının yolu"),
    caption: str = typer.Option("", "--caption", "-c", help="Video açıklaması"),
    tags: str = typer.Option(
        "moviefacts,shorts,cinema",
        "--tags",
        "-t",
        help="Virgülle ayrılmış hashtag'ler (# olmadan)",
    ),
    page_id: str = typer.Option("", "--page-id", "-p", help="Facebook Sayfa ID (boş bırakılırsa .env'den okunur)"),
    headless: bool = typer.Option(True, "--headless/--visible", help="Görünmez/görünür tarayıcı"),
):
    """
    Facebook RPA: Belirtilen videoyu Facebook Sayfasına yükler.
    Örnek: python main.py facebook-upload outputs/short_xxx.mp4 -c "Harika sahne!" -p mymoviepage
    """
    from modules.upload.facebook_rpa_uploader import FacebookRPAUploader

    video_path = Path(video)
    if not video_path.exists():
        typer.echo(f"❌ Video dosyası bulunamadı: {video_path}")
        raise typer.Exit(1)

    tag_list = [t.strip() for t in tags.split(",") if t.strip()]
    uploader = FacebookRPAUploader(headless=headless, page_id=page_id or None)

    typer.echo(f"Facebook Sayfasina yukleniyor: {video_path.name}")
    result = asyncio.run(uploader.upload(video_path, caption, tag_list))

    if result.get("status") == "success":
        typer.echo(f"✅ Yükleme başarılı! URL: {result.get('url', 'N/A')}")
    else:
        typer.echo(f"❌ Yükleme başarısız: {result.get('error', 'Bilinmeyen hata')}")
        raise typer.Exit(1)


if __name__ == "__main__":
    app()

