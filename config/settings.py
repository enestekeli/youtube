"""
Configuration settings using Pydantic
"""

from pydantic_settings import BaseSettings
from pydantic import model_validator
from pathlib import Path
from typing import Dict, List


class Settings(BaseSettings):
    # =========================================================================
    # API / MODEL / AUTH
    # =========================================================================
    # API Keys
    tmdb_api_key: str = ""
    openai_api_key: str = ""
    elevenlabs_api_key: str = ""
    deepgram_api_key: str = ""
    ocr_space_api_key: str = ""
    youtube_api_key: str = ""
    
    # API Base URLs
    tmdb_base_url: str = "https://api.themoviedb.org/3"
    elevenlabs_tts_url: str = "https://api.elevenlabs.io/v1/text-to-speech"
    deepgram_api_url: str = "https://api.deepgram.com/v1/listen"
    ocr_space_url: str = "https://api.ocr.space/parse/image"
    youtube_search_url: str = "https://www.googleapis.com/youtube/v3/search"
    
    # ElevenLabs Voice ID
    elevenlabs_voice_id: str = "t0jbNlBVZ17f02VDIeMI"
    
    # OpenAI / OpenCode Go Model Provider
    openai_model: str = "gpt-4o"  # Primary model for trivia generation
    openai_chat_temperature: float = 0.8  # Default temperature for creative text generation
    openai_metadata_max_tokens: int = 50  # Max tokens for metadata title generation
    openai_api_retry_attempts: int = 3  # Retry attempts for OpenAI-bound modules
    
    # OpenCode Go (DeepSeek V4 Pro via $10/mo subscription)
    opencode_go_enabled: bool = False  # Switch to OpenCode Go provider
    opencode_go_api_key: str = ""  # API key from opencode.ai/auth
    opencode_go_base_url: str = "https://opencode.ai/zen/go/v1"
    opencode_go_model: str = "qwen3.6-plus"  # OpenAI-compatible, non-reasoning, fast (3.3K req/5h)
    api_retry_attempts: int = 3  # Default retry attempts for non-OpenAI external API calls
    
    # =========================================================================
    # TTS / VOICE
    # =========================================================================
    # TTS Settings
    primary_tts_provider: str = "edge"  # edge | openai | tiktok | elevenlabs
    openai_tts_model: str = "tts-1-hd"
    openai_tts_voice: str = "onyx"     # "onyx" is deep/dramatic for movie recaps
    tiktok_voice: str = "en_us_006"     # Iconic "Jesse" voice
    edge_voice: str = "en-US-GuyNeural"  # Energetic YouTube-native male voice
    tts_speed: float = 1.15
    
    # =========================================================================
    # SCHEDULER / PATHS
    # =========================================================================
    # Scheduling
    schedule_hour: int = 6
    schedule_minute: int = 0
    schedule_jitter_min: int = 5  # Minutes (>=0)
    schedule_jitter_max: int = 15 # Minutes (>= schedule_jitter_min)
    # Interval mode: 0 = günlük tek sefer (schedule_hour:schedule_minute),
    #                >0 = her N saatte bir çalış (schedule_hour/minute görmezden gelinir)
    schedule_interval_hours: int = 0
    
    # Directories
    root_dir: Path = Path(__file__).resolve().parents[1]  # Base directory for all relative paths
    
    @property
    def data_dir(self) -> Path:
        """Data directory for temporary/runtime artifacts"""
        d = self.root_dir / "data"
        d.mkdir(parents=True, exist_ok=True)
        return d
    
    @property
    def ocr_frames_dir(self) -> Path:
        """Directory for storing ocr debug frames if enabled"""
        d = self.data_dir / "ocr_frames"
        d.mkdir(exist_ok=True)
        return d
    
    @property
    def output_dir(self) -> Path:
        """Directory for final rendered videos"""
        d = self.root_dir / "outputs"
        d.mkdir(parents=True, exist_ok=True)
        return d

    log_dir: Path = Path("./logs")  # Logs stay in subdirectory

    # =========================================================================
    # SOCIAL MEDIA UPLOAD SETTINGS
    # =========================================================================
    # Global Upload Control
    upload_enabled: bool = True  # Master kill-switch for all uploads

    # YouTube Upload (OAuth 2.0)
    youtube_upload_enabled: bool = True
    youtube_upload_privacy: str = "private"  # public | unlisted | private
    youtube_upload_category_id: str = "24"  # 24 = Entertainment
    youtube_upload_playlist_id: str = ""  # Optional: Auto-add to playlist
    youtube_upload_notify_subscribers: bool = False
    youtube_upload_made_for_kids: bool = False
    youtube_client_secret_file: str = "client_secret.json"
    youtube_upload_token_file: str = "youtube_upload_token.json"

    # Instagram Upload (Facebook Graph API)
    instagram_upload_enabled: bool = True
    instagram_access_token: str = ""
    instagram_account_id: str = ""
    instagram_token_expiry: str = ""  # ISO 8601 timestamp
    instagram_share_to_feed: bool = True  # Also post to main feed
    instagram_temp_server_port: int = 8000
    instagram_temp_server_timeout_sec: int = 300  # 5 minutes
    instagram_public_video_url: str = ""  # Optional: direct public MP4 URL override
    instagram_video_url_provider: str = "auto"  # auto | tmpfiles | local_server

    # TikTok Upload (OAuth 2.0)
    tiktok_upload_enabled: bool = True
    tiktok_client_key: str = ""
    tiktok_client_secret: str = ""
    tiktok_access_token: str = ""
    tiktok_refresh_token: str = ""
    tiktok_token_expiry: str = ""  # ISO 8601 timestamp
    tiktok_privacy_level: str = "PUBLIC_TO_EVERYONE"  # PUBLIC_TO_EVERYONE | SELF_ONLY | MUTUAL_FOLLOW_FRIENDS
    tiktok_disable_duet: bool = False
    tiktok_disable_stitch: bool = False
    tiktok_disable_comment: bool = False

    # Facebook Upload (RPA - Playwright tabanlı)
    facebook_upload_enabled: bool = True
    facebook_app_id: str = ""
    facebook_app_secret: str = ""
    facebook_page_access_token: str = ""
    facebook_page_id: str = ""
    facebook_published: bool = True  # false = draft mode
    facebook_crosspost_to_instagram: bool = False

    # Upload Error Handling (HARD-FAIL MODE)
    upload_timeout_sec: int = 600  # 10 minutes per platform
    upload_max_retries: int = 3  # Per-platform retry (via tenacity)
    upload_retry_delay_sec: float = 5.0  # Initial backoff delay
    social_rpa_headless: bool = False  # Browser-visible mode is generally more reliable for social RPA

    # Upload Monitoring
    upload_alert_on_success: bool = True
    upload_alert_on_failure: bool = True
    
    # =========================================================================
    # VIDEO / FFMPEG / SMART CROP
    # =========================================================================
    # Performance Profile
    performance_profile: str = "gpu_turbo"  # cpu_strict | cpu_balanced | gpu_turbo
    render_preset_cpu_strict: str = "veryfast"  # Faster CPU preset
    render_effects_parallel_prep: bool = True  # Precompute filter fragments to reduce Python overhead

    # FFmpeg Settings
    ffmpeg_threads: int = 0  # 0 = let FFmpeg auto-select optimal CPU threads
    use_gpu: bool = True               # Enable GPU acceleration globally
    gpu_encoder: str = "h264_nvenc"    # NVIDIA: h264_nvenc | Intel: h264_qsv | AMD: h264_vaapi
    face_tracking_use_gpu: bool = True # Enable GPU delegate for MediaPipe Face Detection
    cpu_only_mode: bool = False        # Override to force CPU-only (OFF)
    video_quality: str = "slow"        # Legacy quality profile (Keep for env compatibility)
    smart_crop: bool = True  # V3.0: Dynamic FaceFollower (Compatible with all Python versions)
    # Smart crop / face tracking tuning (single source of truth)
    smart_crop_sample_step: int = 3  # Face detection sampling step (lower=faster reaction, higher CPU)
    smart_crop_face_hold_secs: float = 1.0  # Keep face lock briefly before switching identity
    smart_crop_identity_max_jump_px: float = 150.0  # Max allowed jump to still treat as same face
    smart_crop_min_face_size: int = 52  # Minimum face size (px) for valid detection
    smart_crop_no_face_hold_secs: float = 1.6  # Hold last face center when face is temporarily lost
    smart_crop_center_return_speed: float = 80.0  # Return speed to frame center on no-face fallback (px/s) - REDUCED for smoother motion
    smart_crop_raw_pan_speed_limit: float = 120.0  # Clamp raw crop movement speed before smoothing (px/s) - REDUCED for sentence-based shorts
    smart_crop_max_pan_accel: float = 200.0  # Clamp pan acceleration (px/s^2) - REDUCED for gentler movement
    smart_crop_base_pan_speed: float = 120.0  # Main pan speed cap for normal segments (px/s) - REDUCED for sentence-based cuts
    smart_crop_face_deadband_px: float = 30.0  # Ignore tiny center movements to reduce jitter - INCREASED for stability
    smart_crop_use_center_return_after_face: bool = False  # Drift to center after face loss instead of holding last face
    smart_crop_use_motion_fallback: bool = False  # Use motion centroid if no face is detected
    smart_crop_long_segment_secs: float = 18.0  # Segment duration threshold for long-scene safety profile
    smart_crop_long_alpha: float = 0.22  # EMA alpha for long segments (lower=more stable, slower)
    smart_crop_long_max_pan_speed: float = 100.0  # Pan speed cap for long segments (px/s) - REDUCED
    smart_crop_long_max_pan_accel: float = 180.0  # Pan accel cap for long segments (px/s^2) - REDUCED
    smart_crop_long_min_pixel_delta: float = 14.0  # Min pixel delta to keep a point in long-segment expression
    smart_crop_long_min_time_delta: float = 0.50  # Min time delta to keep a point in long-segment expression
    smart_crop_long_max_points: int = 14  # Max interpolation points for long-segment FFmpeg expression
    smart_crop_short_max_points: int = 24  # Max interpolation points for short-segment FFmpeg expression
    smart_crop_noisy_speed_guard: float = 120.0  # Noise detector threshold (p95 pan speed) - REDUCED
    smart_crop_noisy_reversal_guard: int = 10  # Noise detector threshold (direction reversals)
    smart_crop_smooth_alpha: float = 0.18  # EMA smoothing factor (higher=faster follow, lower=smoother) - REDUCED for sentence-based shorts
    smart_crop_parallel_enabled: bool = True  # Parallel face detection on sampled frames
    smart_crop_workers: int = 6  # Process workers for smart-crop face detection
    smart_crop_detect_scale_factor: float = 1.1  # Haar detectMultiScale scale factor
    smart_crop_detect_min_neighbors: int = 5  # Haar detectMultiScale min neighbors
    smart_crop_motion_threshold: int = 18  # Motion fallback binary threshold
    smart_crop_compact_short_min_pixel_delta: float = 10.0  # Point keep threshold for short segments (px)
    smart_crop_compact_short_min_time_delta: float = 0.45  # Point keep threshold for short segments (sec)
    smart_crop_median_window: int = 5  # Median filter window size in tracking pipeline
    smart_crop_wide_swing_ratio: float = 0.75  # Noisy long-scene swing threshold ratio
    smart_crop_short_alpha: float = 0.38  # EMA alpha for short segments (higher=faster follow)
    smart_crop_fps_fallback: float = 24.0  # Fallback FPS when source metadata is missing
    smart_crop_sign_epsilon: float = 1e-3  # Near-zero speed epsilon for reversal detection
    video_crf: int = 15  # Legacy quality profile
    video_profile: str = "high"
    video_level: str = "4.1"
    video_tune: str = "film"  # Legacy quality tuning
    cpu_light_effects: bool = False  # Legacy behavior: keep full effect chain
    video_transition_duration: float = 0.3  # Overlap between segments
    video_transition_type: str = "fade"     # xfade transition type
    single_segment_render: bool = False     # Enable internal cuts; use multiple segments for sentence-based transitions
    # Source cleanup (non-OCR): hide burned-in watermark/subtitle bands
    source_overlay_cleanup: bool = True
    source_overlay_top_ratio: float = 0.11
    source_overlay_bottom_ratio: float = 0.16
    source_overlay_adaptive: bool = True
    source_overlay_adaptive_samples: int = 8
    
    ffmpeg_scene_detect_threshold: float = 0.3  # ffmpeg_wrapper scene threshold
    ffmpeg_scene_detect_black_max_ratio: float = 0.35  # Max scan ratio for black-bar detection
    ffmpeg_scene_detect_black_mean_max: float = 18.0  # Mean luminance threshold for black rows
    ffmpeg_scene_detect_black_std_max: float = 12.0  # Stddev threshold for black rows
    ffmpeg_scene_detect_bright_min: int = 170  # Bright pixel threshold in text-band detection
    ffmpeg_scene_detect_text_roi_start: float = 0.52  # Bottom text ROI start ratio
    ffmpeg_scene_detect_text_roi_end: float = 0.98  # Bottom text ROI end ratio
    ffmpeg_scene_detect_text_margin: float = 0.02  # Safety margin above detected subtitle band
    ffmpeg_overlay_top_min: float = 0.02  # Min adaptive top overlay cleanup ratio
    ffmpeg_overlay_top_max: float = 0.22  # Max adaptive top overlay cleanup ratio
    ffmpeg_overlay_bottom_min: float = 0.08  # Min adaptive bottom overlay cleanup ratio
    ffmpeg_overlay_bottom_max: float = 0.32  # Max adaptive bottom overlay cleanup ratio
    ffmpeg_overlay_bottom_percentile: float = 70.0  # Percentile for bottom ratio aggregation
    ffmpeg_target_fps: int = 24  # Target FPS for rendered output
    ffmpeg_effect_contrast_full: float = 1.15  # Contrast in full-effects path
    ffmpeg_effect_saturation_full: float = 1.2  # Saturation in full-effects path
    ffmpeg_effect_brightness_full: float = 0.03  # Brightness in full-effects path
    ffmpeg_effect_unsharp_luma_full: float = 0.5  # Unsharp amount in full-effects path
    ffmpeg_effect_vignette_full: float = 0.15  # Vignette intensity in full-effects path
    ffmpeg_effect_contrast_light: float = 1.08  # Contrast in light-effects path
    ffmpeg_effect_saturation_light: float = 1.08  # Saturation in light-effects path
    ffmpeg_effect_brightness_light: float = 0.02  # Brightness in light-effects path
    ffmpeg_effect_unsharp_luma_light: float = 0.25  # Unsharp amount in light-effects path

    # Video Color Grading Filter (Applied after all effects)
    video_filter_enabled: bool = True  # Enable/disable video color grading filter
    video_filter_type: str = "cinematic"  # Filter type: cinematic, vibrance, vintage, warm, cool, sharp, dreamy, vignette, high_contrast, moody
    video_filter_strength: float = 0.15  # Filter strength (0.0 = off, 1.0 = full) - lowered for subtlety

    # Sentence-Based Scene Transitions
    scene_per_sentence: bool = True  # Enable sentence-based scene changes (each sentence gets own video scene)
    scene_sentence_min_duration: float = 2.0  # Minimum duration per sentence in seconds (Reduced to 2.0 for better pacing in Shorts)
    scene_transition_type: str = "cut"  # Transition type: dissolve, fade, wipeleft, wiperight, slidedown, slideup, cut

    ffmpeg_audio_sidechain_threshold: float = 0.05  # Sidechain threshold
    ffmpeg_audio_sidechain_ratio: float = 4.0  # Sidechain ratio
    ffmpeg_audio_sidechain_attack_ms: int = 5  # Sidechain attack in ms
    ffmpeg_audio_sidechain_release_ms: int = 150  # Sidechain release in ms
    ffmpeg_audio_loudnorm_i: float = -16.0  # Loudnorm integrated target
    ffmpeg_audio_loudnorm_tp: float = -1.5  # Loudnorm true-peak target
    
    # Logging
    log_level: str = "INFO"
    retry_default_max_attempts: int = 3  # Default async retry attempts
    retry_default_delay_sec: float = 2.0  # Default async retry initial delay
    retry_default_backoff: float = 2.0  # Default async retry backoff multiplier
    rate_limit_enabled: bool = True  # Global toggle for client-side API rate limiting
    openai_rate_limit_rpm: int = 60  # Max OpenAI requests per minute across workers
    tmdb_rate_limit_rpm: int = 40  # Max TMDB requests per minute across workers
    deepgram_rate_limit_rpm: int = 20  # Max Deepgram requests per minute across workers
    
    # TMDB Settings (deprecated - now randomized)
    tmdb_trending_page: int = 5  # Not used anymore, kept for compatibility
    tmdb_trending_min_page: int = 1  # Min page for randomized TMDB trending fetch
    tmdb_trending_max_page: int = 10  # Max page for randomized TMDB trending fetch
    tmdb_http_timeout_sec: float = 30.0  # HTTP timeout for TMDB requests
    tmdb_search_top_k: int = 5  # Number of TMDB candidates to score for title confidence
    
    # =========================================================================
    # AUDIO / MUSIC
    # =========================================================================
    # Audio Settings
    narration_volume: float = 1.3  # Reduced slightly to blend better (was 1.5)
    music_volume: float = 0.35     # Increased for more energy (was 0.25)
    audio_bitrate: str = "320k"    # Better quality (was 192k)
    audio_sample_rate: int = 48000
    use_local_music: bool = True   # Favor assets/music/*.mp3 if available
    force_local_music: bool = False # If True, skip YouTube when local assets are missing
    default_music_keyword: str = "sigma phonk edit background music no lyrics"
    audio_ffmpeg_timeout_sec: int = 300  # Timeout for music download ffmpeg/yt-dlp subprocess calls
    audio_speed_adjust_timeout_sec: int = 60  # Timeout for atempo speed-adjust subprocess
    audio_silent_fallback_timeout_sec: int = 30  # Timeout for silent fallback generation
    ffmpeg_default_timeout_sec: int = 300  # Default timeout for FFmpeg operations (5 minutes)
    ytdlp_download_timeout_sec: int = 180  # Timeout for yt-dlp video downloads (3 minutes)
    download_cache_enabled: bool = True  # Reuse downloaded source clips by clip ID
    download_cache_ttl_hours: int = 24  # Download cache freshness window
    audio_find_music_max_results: int = 30  # Max YouTube results per music tier query (Increased for variety)
    audio_find_music_http_timeout_sec: float = 30.0  # Timeout for YouTube music search HTTP calls
    audio_transcribe_http_timeout_sec: float = 60.0  # Timeout for Deepgram transcription call
    audio_tier_variations: List[str] = ["", " instrumental", " no lyrics", " ambient", " epic", " cinematic"]  # Suffix pool for fallback queries
    audio_download_min_file_bytes: int = 1000  # Min file size to accept downloaded music
    audio_default_silent_duration_sec: float = 1.0  # Silent fallback duration
    audio_safe_fallback_pool: List[str] = ["v7B_Y3ia7_0", "mXmS_1U7D7A", "EP625xQIGzs"]  # Hardened fallback music IDs
    audio_diversity_candidate_pool: int = 20  # Random pick pool size from top search candidates (Increased)
    audio_recent_history_size: int = 50  # Number of recent music IDs kept for anti-repeat (Increased)
    audio_music_delay_ms: int = 1200  # Delay music start by N ms — creates dramatic silence on hook opening
    audio_tts_dynamic_speed_enabled: bool = False  # Disable variable speed curve
    audio_tts_speed_intro: float = 1.0   # Speed for first ~3s
    audio_tts_speed_middle: float = 1.0  # Normal speed
    audio_tts_speed_outro: float = 1.0   # Normal speed
    music_selection_mode: str = "auto"  # auto | strict_whitelist | local_only
    
    clip_energy_threshold: float = 0.20  # Energy score below this triggers Ken Burns zoom (0.0-1.0)
    clip_energy_ken_burns_enabled: bool = True  # Apply slow zoom on static/low-motion clips
    clip_energy_ken_burns_zoom_rate: float = 0.00025  # Zoom increment per frame (1.0 → ~1.08 over ~13s at 24fps)
    clip_energy_ken_burns_zoom_max: float = 1.08  # Max zoom cap (keeps zoom subtle)
    clip_energy_sample_count: int = 30  # Number of frame samples for energy scoring
    
    # Custom trimming rules (e.g., skip outros)
    channel_outro_durations: Dict[str, float] = {
        "@JoBloMovieClips": 30.0,
        "joblo": 30.0  # Alias/Keyword match
    }

    # Video Settings
    video_width: int = 1080
    video_height: int = 1920

    # =========================================================================
    # OCR / VISION
    # =========================================================================
    # OCR Settings (Environment-based presets available)
    # Presets: PRODUCTION (strict), STAGING (balanced), DEVELOPMENT (fast)
    ocr_preset: str = ""             # production | staging | development (optional)
    ocr_mode: str = "full"           # full | light | off (PRODUCTION DEFAULT)
    enforce_final_ocr_verified: bool = True  # Quality gate: require final OCR verification
    ocr_interval: float = 0.50       # Frame sampling interval (OPTIMIZED: was 0.60)
    ocr_min_segment: float = 0.8     # Min clean segment duration (STRICTER: was 0.6)
    ocr_padding: float = 0.5         # Padding around detected text (INCREASED: was 0.4)
    ocr_max_scan_dur: float = 300.0  # Max video duration to scan (Increased to 5 mins)
    ocr_min_clean_total_duration: float = 10.0  # Min total clean footage needed (below this = rejected)
    ocr_scan_buffer: float = 60.0     # Extra video to scan beyond audio duration
    ocr_verify_interval: float = 2.0 # Verify every 2s instead of 0.5s for speed
    verify_batch_extract_enabled: bool = True  # Batch frame extraction during final verification
    verify_ocr_workers: int = 6  # Concurrent OCR workers for final verification
    ocr_debug_frames: bool = False   # Save debug frames for inspection
    ocr_debug_max_frames: int = 150  # Max debug frames to save
    ocr_keep_frames: bool = False    # Keep all scanned frames (storage-heavy)
    ocr_soft_fail: bool = False      # PRODUCTION: Abort if text detected (was True)
    ocr_parallel_threads: int = 6    # Concurrent OCR tasks
    ocr_scene_detect_threshold: float = 0.4  # Scene score threshold in adaptive interval analysis
    ocr_scene_detect_timeout_sec: int = 30  # Timeout for scene-detection subprocess
    ocr_scan_timeout_sec: int = 240  # Hard timeout for OCR scanning step
    ocr_scene_detect_fallback_changes: int = 5  # Fallback scene count when detection fails
    ocr_adaptive_scan_buffer_sec: float = 5.0  # Extra seconds added to audio duration for adaptive scan rate
    ocr_adaptive_scan_cap_sec: float = 120.0  # Max duration for adaptive scene analysis
    ocr_adaptive_high_motion_rate: float = 15.0  # Scene changes/min threshold for high-motion profile
    ocr_adaptive_medium_motion_rate: float = 8.0  # Scene changes/min threshold for medium-motion profile
    ocr_adaptive_interval_high: float = 0.3  # OCR interval for high-motion clips
    ocr_adaptive_interval_medium: float = 0.5  # OCR interval for medium-motion clips
    ocr_adaptive_interval_low: float = 0.8  # OCR interval for low-motion clips
    ocr_generate_timestamps_interval: float = 0.5  # Legacy timestamp generation interval
    ocr_generate_timestamps_cap_sec: float = 60.0  # Legacy timestamp generation cap
    ocr_density_threshold: int = 10  # Alphanumeric density threshold for dirty classification
    ocr_segment_min_duration_sec: float = 0.5  # Min segment duration in clean-segment grouping
    ocr_temp_frames_pattern: str = "frame_%04d.jpg"  # Batch extraction filename pattern
    ocr_tesseract_oem: str = "1"  # Tesseract engine mode
    ocr_tesseract_psm_full: str = "3"  # Tesseract PSM for full-frame pass
    ocr_tesseract_psm_bottom: str = "11"  # Tesseract PSM for bottom subtitle-zone pass
    ocr_preprocess_contrast: float = 1.5  # Contrast boost before OCR
    ocr_preprocess_unsharp_radius: float = 2.0  # Unsharp radius
    ocr_preprocess_unsharp_percent: int = 150  # Unsharp strength
    ocr_preprocess_unsharp_threshold: int = 3  # Unsharp threshold
    ocr_bottom_zone_start_ratio: float = 0.7  # Start ratio for bottom subtitle ROI
    ocr_threshold_median_offset: int = 20  # Offset from median for adaptive thresholding
    ocr_threshold_min: int = 160  # Min clamp for adaptive threshold
    ocr_threshold_max: int = 200  # Max clamp for adaptive threshold

    # Experimental OCR Features (toggle via feature flags)
    ocr_use_adaptive_interval: bool = False    # Adaptive interval based on scene changes
    ocr_use_confidence_scoring: bool = False   # Filter low-confidence detections
    ocr_use_temporal_filtering: bool = True    # Require text in consecutive frames
    ocr_use_multi_language: bool = False       # Turkish + English OCR
    ocr_confidence_threshold: int = 60         # Min confidence score (0-100)
    ocr_temporal_window: float = 1.0           # Consecutive detection window (seconds)

    # =========================================================================
    # DEDUPLICATION / CONTENT QUALITY
    # =========================================================================
    # Semantic Trivia Deduplication
    semantic_dedupe_enabled: bool = True
    semantic_dedupe_model: str = "text-embedding-3-small"
    semantic_dedupe_threshold: float = 0.92
    semantic_dedupe_max_samples: int = 200
    
    # Viral Content Settings (Issue #8B)
    viral_hooks_enabled: bool = True
    viral_hook_style: str = "direct_question" # direct_question, hidden_detail, banned_scene, specific_number, shock_value

    # Visual Deduplication (Perceptual Hash)
    phash_enabled: bool = True
    phash_max_distance: int = 6
    phash_frame_percent: float = 0.2   # Use frame at 20% of trailer duration
    phash_frame_min_seconds: float = 5.0

    # =========================================================================
    # CALENDAR & TRENDS
    # =========================================================================
    calendar_enabled: bool = False
    trends_enabled: bool = True
    trends_provider: str = "custom_list"  # imdb | tmdb | auto | custom_list
    imdb_trend_url: str = "https://www.imdb.com/search/title/?moviemeter=,10"
    imdb_custom_lists: List[str] = [
        "https://www.imdb.com/chart/top/",  # Default: IMDb Top 250
    ]
    trend_fallback_to_trailer: bool = False  # Use trailer if no clips found for trend

    # =========================================================================
    # COPYRIGHT PROTECTION (MUSIC ONLY)
    # =========================================================================
    # Music Safety (CRITICAL for copyright protection)
    copyright_safe_music_only: bool = True  # Use only whitelisted safe channels
    copyright_music_query_enhancement: bool = True  # Add "royalty free no copyright" to searches

    # =========================================================================
    # NOTIFICATIONS / MONITORING
    # =========================================================================
    # Monitoring (Optional)
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""
    telegram_approval_enabled: bool = True
    telegram_approval_timeout_sec: int = 300
    telegram_send_video_for_approval: bool = False
    telegram_http_timeout_sec: int = 20  # Telegram message API timeout (seconds)
    telegram_poll_long_timeout_sec: int = 20  # Telegram getUpdates long-poll timeout parameter
    telegram_poll_request_timeout_sec: int = 30  # HTTP timeout for getUpdates call
    telegram_upload_timeout_sec: int = 180  # Telegram media upload timeout
    telegram_poll_sleep_sec: float = 2.0  # Sleep between poll attempts

    # =========================================================================
    # SYSTEM / OBSERVABILITY / BUDGET
    # =========================================================================
    # Cleanup Settings
    auto_cleanup: bool = True
    keep_last_outputs: int = 10  # Keep only last N output videos
    auto_cleanup_data_dir: bool = True  # Purge data/ artifacts after each run
    auto_cleanup_outputs: bool = True  # Prune outputs/ after each run
    auto_cleanup_keep_last_outputs: int = 1  # Keep last N outputs during auto cleanup
    max_retries: int = 3         # Max attempts per video generation
    failure_threshold: int = 3   # Max failures of the same type before hard skip
    observability_refresh_days: int = 7  # Refresh window for dashboard snapshots
    observability_default_days: int = 7  # Default day window when dashboard refresh called without args
    analytics_auto_report_enabled: bool = True  # Generate analytics summary automatically in scheduler runs
    analytics_weekly_report_enabled: bool = True  # Generate extra weekly analytics summary
    analytics_weekly_report_weekday: int = 0  # Monday=0 ... Sunday=6
    scheduler_failure_escalation_enabled: bool = True  # Escalate repeated scheduler failures
    scheduler_failure_escalation_streak: int = 2  # Consecutive failure threshold for critical escalation
    cost_daily_budget_usd: float = 5.0  # Daily budget for cost tracker
    cost_monthly_budget_usd: float = 100.0  # Monthly budget for cost tracker
    cost_alert_thresholds_pct: List[int] = [50, 75, 90, 95]  # Budget alert thresholds in percent
    analytics_top_genres_limit: int = 5  # Top genres count in analytics dashboard
    analytics_recent_videos_limit: int = 5  # Recent videos count in analytics dashboard
    prompt_template_min_length_default: int = 50  # Default min rendered prompt length
    prompt_template_max_length_default: int = 2000  # Default max rendered prompt length
    prompt_trivia_min_length: int = 200   # Min rendered length for trivia prompt template
    prompt_trivia_max_length: int = 8000  # Max rendered length (facts_block IMDB/Wikipedia verisi eklenince büyüyor)
    prompt_ab_max_deviation_ratio: float = 0.5  # Max A/B variant length deviation ratio before warning
    feedback_weight_adjustment: float = 0.05  # Per-cycle experiment weight delta
    feedback_min_samples: int = 3  # Min samples per variant before optimization
    feedback_recent_videos_limit: int = 100  # Max recent experiment rows to evaluate
    feedback_min_variant_weight: float = 0.05  # Floor weight for any experiment variant
    blocked_hook_variants: List[str] = ["banned_scene", "hidden_detail"]  # Force-disable weak hook variants
    trend_block_keywords: List[str] = [
        "stephen curry", "lebron", "messi", "ronaldo", "goat",
        "nba", "nfl", "mlb", "nhl", "ufc", "boxing",
        "soccer", "football", "cricket", "f1", "formula 1",
        "highlights", "match", "goal", "vs"
    ]  # Niche drift guard
    metadata_block_keywords: List[str] = [
        "stephen curry", "lebron", "messi", "ronaldo", "goat",
        "nba", "nfl", "mlb", "nhl", "ufc", "boxing",
        "soccer", "football", "cricket", "f1", "formula 1",
        "highlights", "match", "goal", "vs"
    ]  # Title safety filter

    # =========================================================================
    # CONTENT / VISUAL / SOURCE CONSTANTS
    # =========================================================================
    # --- Consolidated Constants ---
    
    # Genre Music Map (Primary search queries)
    genre_music_map: Dict[str, str] = {
        "action": "cinematic action music",
        "horror": "dark horror music",
        "drama": "emotional cinematic music",
        "comedy": "upbeat background music",
        "sci-fi": "synthwave music",
        "science fiction": "synthwave music",
        "romance": "romantic piano music",
        "thriller": "suspense music",
        "adventure": "epic orchestral music",
        "fantasy": "fantasy orchestral music",
        "war": "epic war music",
        "crime": "mystery music",
        "mystery": "mystery music",
    }

    # Multi-tier search strategy: Specific → Generic → Ultra-generic
    # If tier 1 fails, try tier 2, if that fails try tier 3
    genre_music_tiers: Dict[str, List[str]] = {
        "horror": [
            "dark ambient horror suspense music no lyrics",  # Tier 1: Specific
            "horror background music instrumental",           # Tier 2: Generic
            "dark music no copyright"                         # Tier 3: Ultra-generic
        ],
        "action": [
            "aggressive phonk sigmacore workout music no lyrics",
            "action background music instrumental",
            "epic music no copyright"
        ],
        "thriller": [
            "dark tense suspense heartbeat bass no lyrics",
            "thriller background music instrumental",
            "suspense music no copyright"
        ],
        "drama": [
            "emotional cinematic hans zimmer style epic climax no lyrics",
            "emotional background music instrumental",
            "cinematic music no copyright"
        ],
        "sci-fi": [
            "dark synthwave cyberpunk midtempo bass no lyrics",
            "sci-fi background music instrumental",
            "electronic music no copyright"
        ],
        "science fiction": [
            "dark synthwave cyberpunk midtempo bass no lyrics",
            "sci-fi background music instrumental",
            "electronic music no copyright"
        ],
        "fantasy": [
            "epic ethereal magical orchestral powerful no lyrics",
            "fantasy background music instrumental",
            "orchestral music no copyright"
        ],
        "comedy": [
            "fast upbeat funny meme background music no lyrics",
            "comedy background music instrumental",
            "happy music no copyright"
        ],
        "romance": [
            "emotional piano cinematic build up no lyrics",
            "romantic background music instrumental",
            "piano music no copyright"
        ],
        "adventure": [
            "epic viking war music aggressive orchestral no lyrics",
            "adventure background music instrumental",
            "epic music no copyright"
        ],
        "war": [
            "aggressive military drum epic war music no lyrics",
            "war background music instrumental",
            "epic music no copyright"
        ],
        "crime": [
            "dark investigation phonk mystery bass no lyrics",
            "crime background music instrumental",
            "dark music no copyright"
        ],
        "mystery": [
            "suspense tension dark ambient bass no lyrics",
            "mystery background music instrumental",
            "suspense music no copyright"
        ],
    }
    
    # Subtitle Colors
    subtitle_colors: List[str] = [
        "&H00FF8000&",  # Orange
        "&H0000FFFF&",  # Yellow
        "&H0000FF00&",  # Green
        "&H00FF00FF&",  # Magenta
        "&H0033CCFF&",  # Light Orange
    ]
    
    genre_subtitle_colors: Dict[str, str] = {
        "drama": "&H0007C1FF&",       # Gold (#FFC107)
        "action": "&H00FFE500&",      # Cyan (#00E5FF)
        "horror": "&H00303BFF&",      # Red (#FF3B30)
        "thriller": "&H00303BFF&",    # Red
        "crime": "&H00303BFF&",       # Red
        "mystery": "&H00303BFF&",     # Red
        "comedy": "&H0000FF00&",      # Green
        "family": "&H0000FF00&",      # Green
        "animation": "&H0000FF00&",   # Green
        "romance": "&H00C37BFF&",     # Pink (#FF7BC3)
        "fantasy": "&H00FF00FF&",     # Magenta
        "sci-fi": "&H00FFE500&",      # Cyan
        "science fiction": "&H00FFE500&",
        "adventure": "&H0033CCFF&",   # Light Orange
        "war": "&H00303BFF&",         # Red
    }
    
    default_subtitle_color: str = "&H0007C1FF&"  # Gold
    subtitle_font_size: int = 100  # Font size in ASS format (was 84, increased for better visibility)
    subtitle_outline_width: int = 4  # Outline/border thickness (black stroke)
    subtitle_shadow_depth: int = 3  # Shadow depth for text
    subtitle_bottom_margin: int = 680  # Moved slightly higher (was 600)
    subtitle_min_words: int = 1  # Allowed 1 word for short punchy phrases
    subtitle_max_words: int = 2  # STRICT 2-word limit (User requested)
    subtitle_break_gap_sec: float = 0.38  # Break group on pause longer than this gap
    subtitle_group_max_duration_sec: float = 1.50  # Max duration for a subtitle group (adjusted for pacing)
    subtitle_min_display_sec: float = 0.35  # Min subtitle on-screen duration
    subtitle_fade_ms: int = 100  # ASS fade in/out milliseconds
    subtitle_line_spacing_px: int = 10  # Vertical spacing between subtitle lines
    subtitle_wrap_max_width: int = 900  # Max subtitle text width in px

    # Thumbnail tuning (Shorts-first vertical format)
    thumbnail_width: int = 1080  # Vertical thumbnail width
    thumbnail_height: int = 1920  # Vertical thumbnail height
    thumbnail_default_timestamp_sec: float = 5.0  # Default extraction timestamp
    thumbnail_jpeg_quality: int = 85  # JPEG quality (keep under 2MB for YouTube)
    thumbnail_font_base_size: int = 120  # Base hook font size
    thumbnail_font_scale_dramatic: float = 1.1  # Dramatic style scale
    thumbnail_font_scale_clean: float = 1.0  # Clean style scale
    thumbnail_font_scale_pop: float = 1.2  # Pop style scale
    thumbnail_stroke_width_dramatic: int = 6  # Hook stroke width in dramatic variant
    thumbnail_stroke_width_clean: int = 4  # Hook stroke width in clean variant
    thumbnail_stroke_width_pop: int = 8  # Hook stroke width in pop variant
    thumbnail_movie_title_stroke_width: int = 4  # Movie title stroke width
    thumbnail_text_len_scale_1_threshold: int = 20  # Hook len threshold #1
    thumbnail_text_len_scale_1_factor: float = 0.8  # Hook downscale factor #1
    thumbnail_text_len_scale_2_threshold: int = 40  # Hook len threshold #2
    thumbnail_text_len_scale_2_factor: float = 0.7  # Hook downscale factor #2
    thumbnail_hook_center_x: int = 540  # Hook anchor X
    thumbnail_hook_center_y: int = 400  # Hook anchor Y
    thumbnail_wrap_max_width: int = 900  # Max text width before line wrap
    thumbnail_movie_title_x: int = 540  # Movie title anchor X
    thumbnail_movie_title_y: int = 1400  # Movie title anchor Y
    thumbnail_movie_title_size: int = 80  # Movie title font size
    thumbnail_pop_blur_radius: float = 2.0  # Pop style blur radius
    thumbnail_pop_color_boost: float = 1.6  # Pop style saturation boost factor
    thumbnail_dramatic_contrast: float = 1.3  # Dramatic contrast
    thumbnail_dramatic_color: float = 1.2  # Dramatic saturation
    thumbnail_dramatic_brightness: float = 0.9  # Dramatic brightness
    thumbnail_clean_brightness: float = 1.1  # Clean brightness
    thumbnail_clean_sharpness: float = 1.2  # Clean sharpness
    thumbnail_vignette_intensity: float = 0.6  # Vignette intensity
    thumbnail_vignette_steps: int = 10  # Vignette draw steps
    thumbnail_vignette_step_margin_px: int = 20  # Margin increment per vignette step
    thumbnail_vignette_outline_width_px: int = 20  # Outline width for vignette rectangles
    thumbnail_ffmpeg_quality_qv: int = 2  # FFmpeg q:v for frame extraction

    # TTS provider timeouts
    tts_http_timeout_elevenlabs_sec: float = 30.0  # ElevenLabs request timeout
    tts_http_timeout_tiktok_sec: float = 60.0  # TikTok request timeout
    
    trivia_prompt_template: str = """Create a viral, ultra-high-retention YouTube Shorts script about the movie "{title}" for a channel named "Volume of Secrets".

Movie overview: {overview}
{clip_context_block}

SOURCE MATERIAL:
{facts_block}

CRITICAL RULES (YOU WILL FAIL IF YOU IGNORE THESE):
1. FIRST 3 WORDS — THE SWIPE TEST: Your first 3 words are EVERYTHING. They must SHOCK, CHALLENGE, or CREATE a question the viewer MUST answer. If someone can scroll past the first 3 words without their brain going "WAIT WHAT?", you have FAILED. Examples of passing first 3 words: "They almost DIED...", "The director REFUSED...", "Nobody noticed THIS...", "This scene was BANNED...". Examples of FAILING first 3 words: "Behind the scenes...", "In this film...", "During the production...".
2. LENGTH: STRICTLY 70-80 words (approx. 26-30 seconds). Every single word must serve the narrative — cut all filler.
3. TONE: Use punchy, suspenseful A2-level English. Use "..." for extreme tension pauses.
4. EMPHASIS: Write exactly 1 or 2 emotionally or technically critical words in ALL CAPS for the AI voiceover (e.g., "FORBIDDEN", "SNAPPED", "DISAPPEARED").
5. VISUAL INDEPENDENCE & BRIDGE: The background clips are random. NEVER command the viewer to look at specific visual details on screen. Instead, use "Mismatch Bridges" like "Behind the scenes of this masterpiece..." or "While filming {title}..." to mentally connect the random footage to your story.
6. ATTENTION HACK (Auditory): Include one sentence that forces them to listen closer or forces them to rethink everything (e.g., "Listen carefully to the real reason...", "Most fans completely misunderstood this detail...").
7. BANNED: Do not use "Did you know", "In this movie", or "here's a secret". Never invent facts outside the SOURCE MATERIAL.

MANDATORY SCRIPT PACING (FOLLOW THIS EXACT STRUCTURE):
- SENTENCE 1 (THE ANOMALY HOOK): {hook_instruction} PRONOUNS ONLY — no actor name, no movie name. OPEN WITH YOUR STRONGEST 3 WORDS. (e.g., "They were never supposed to survive this...")
- SENTENCE 2 (REVEAL & BRIDGE): Name the exact actor and {title}. Use a bridge to set the mood. (e.g., "Behind the scenes of {title}, [Actor Name] was hiding a reality that almost destroyed the set.")
- SENTENCES 3-4 (ESCALATION): Build extreme tension using source material. Focus on the danger, the cost, or the cover-up. 
- SENTENCE 5 (MICRO RE-HOOK): Before the payoff, drop a detail that flips their assumption. (e.g., "But the real reason it was covered up had nothing to do with the director.")
- FINAL SENTENCE (LOOP ENDING — CRITICAL FOR REWATCH): End MID-THOUGHT. Fragment or abrupt shock. NEVER a closed sentence. NEVER a period that completes the story. The last word MUST be incomplete enough that their brain automatically loops back to Sentence 1. FAILURE PATTERNS TO AVOID: "...leaving chaos behind.", "...and that changed everything.", "...it was never the same again.", any sentence that feels FINISHED. SUCCESS PATTERNS: "...the scene that was never supposed to exist.", "...but what they actually found was", "...and then the footage just cuts out.", "...what happened next was even more disturbing". The viewer must feel UNSATISFIED enough to rewatch.

Generate ONLY the narration text. No labels, no formatting, no director notes."""

    # Video Sources
    trailer_fallback_priority: List[str] = ["Teaser", "Clip", "Featurette", "Behind the Scenes"]

    movie_clip_channel_urls: List[str] = [
        "https://www.youtube.com/@movieclips/videos",
        "https://www.youtube.com/@JoBloMovieClips/videos",
        "https://www.youtube.com/@BingeSociety/videos",
        "https://www.youtube.com/@KinoCheck/videos",
        "https://www.youtube.com/@RottenTomatoesTrailers/videos",
        "https://www.youtube.com/@Fandango/videos",
    ]
    
    movie_clip_channel_weights: Dict[str, float] = {
        "https://www.youtube.com/@movieclips/videos": 1.0,
        "https://www.youtube.com/@JoBloMovieClips/videos": 0.95,
        "https://www.youtube.com/@BingeSociety/videos": 0.80,
        "https://www.youtube.com/@KinoCheck/videos": 0.70,
        "https://www.youtube.com/@RottenTomatoesTrailers/videos": 0.70,
        "https://www.youtube.com/@Fandango/videos": 0.65,
    }
    
    movie_clip_channels_fallback_last: List[str] = []

    # Uploader/display-name -> canonical channel URL mapping (for normalization)
    movie_clip_channel_aliases: Dict[str, str] = {
        "movieclips": "https://www.youtube.com/@movieclips/videos",
        "joblomovieclips": "https://www.youtube.com/@JoBloMovieClips/videos",
        "joblo movie clips": "https://www.youtube.com/@JoBloMovieClips/videos",
        "bingesociety": "https://www.youtube.com/@BingeSociety/videos",
        "binge society": "https://www.youtube.com/@BingeSociety/videos",
        "kinocheck": "https://www.youtube.com/@KinoCheck/videos",
        "rotten tomatoes trailers": "https://www.youtube.com/@RottenTomatoesTrailers/videos",
        "fandango": "https://www.youtube.com/@Fandango/videos",
    }
    
    movie_clip_channels_search_keywords: List[str] = [
        "Movieclips",
        "Binge Society",
        "SceneCity",
        "Standard Clips",
        "All Clips",
        "Flashback FM",
        "Movieclips Coming Soon"
    ]

    # =========================================================================
    # CLIP PIPELINE / SOURCE SELECTION / DB TUNING
    # =========================================================================
    # Clip download performance/reliability
    clip_channel_cache_ttl_sec: int = 900          # In-memory channel listing cache TTL
    clip_channel_cache_max_entries: int = 128      # Max cached channel queries
    clip_search_max_results_default: int = 10      # Default max results for generic clip searches
    clip_repo_default_max_count: int = 200         # Default max clips per channel in repository layer
    clip_download_use_case_max_attempts: int = 3   # Download use-case retry attempts
    clip_selection_policy_max_rounds: int = 10     # Max rounds while searching for a valid fresh clip
    clip_recent_failure_cooldown_hours: int = 12   # Temporarily exclude clip URLs that recently failed
    clip_recent_failure_max_urls: int = 200        # Max failed clip URLs loaded into exclusion set
    clip_quality_fallback_chain: List[int] = [2160, 1440, 1080, 720, 480]
    clip_quality_allow_best_fallback: bool = True  # Try "best" after numeric chain
    clip_selection_top_k: int = 5                  # Select from top-K scored clips
    clip_selection_exploration_rate: float = 0.20  # Chance to pick random clip from top-K
    clip_selector_base_score: float = 1.0  # Base score in clip ranking
    clip_selector_movie_title_bonus: float = 0.6  # Bonus when parsed movie title differs from raw title
    clip_selector_long_title_penalty: float = 0.3  # Penalty for long/noisy titles
    clip_selector_long_title_threshold: int = 120  # Character count threshold for long-title penalty
    clip_selector_recency_divisor: float = 100.0  # Rank divisor in recency bonus formula
    clip_selector_recency_bonus_scale: float = 0.6  # Scale for recency bonus contribution
    clip_selector_min_channel_weight: float = 0.2  # Lower clamp for channel weight in scoring
    clip_selector_min_weight_fallback: float = 0.01  # Minimum weight in weighted channel shuffling
    clip_selector_positive_keywords: Dict[str, float] = {
        "scene": 0.8,
        "clip": 0.5,
        "ending": 0.7,
        "final scene": 0.8,
        "best scene": 0.9,
        "fight scene": 0.7,
    }  # Positive title signals and their score bonuses
    clip_selector_negative_keywords: Dict[str, float] = {
        "trailer": -1.4,
        "teaser": -1.0,
        "concept trailer": -2.0,
        "fan trailer": -2.0,
        "fake trailer": -2.0,
        "ai trailer": -2.0,
        "review": -1.0,
        "reaction": -1.2,
        "breakdown": -0.9,
        "explained": -0.9,
        "recap": -0.9,
        "full movie": -2.0,
    }  # Negative title signals and their penalties
    title_parser_max_word_count: int = 5  # Max preferred words for parsed movie title candidate
    title_parser_word_count_score: float = 3.0  # Bonus when candidate word count is in preferred range
    title_parser_length_score: float = 1.0  # Bonus for concise title candidates
    title_parser_length_threshold: int = 30  # Character threshold for concise-title bonus
    title_parser_uppercase_ratio_threshold: float = 0.6  # Uppercase ratio threshold for title bonus
    title_parser_uppercase_bonus: float = 1.5  # Bonus for strongly title-cased/uppercased candidates
    title_parser_blacklist_penalty: float = 2.5  # Penalty when candidate contains blacklisted words
    title_parser_blacklist_keywords: List[str] = [
        "scene", "clip", "movieclip", "movieclips",
        "official", "trailer", "episode", "season",
        "s01", "s1e", "s2e",
    ]  # Keywords that usually indicate non-title fragments
    title_parser_strip_suffixes: List[str] = ["HD", "4K", "UHD", "1080p", "720p"]  # Suffixes stripped before scoring
    clip_content_blacklist_keywords: List[str] = [
        "interview", "featurette", "behind the scenes",
        "junket", "red carpet", "premiere", "cast",
        "q&a", "panel", "press", "exclusive",
        "concept trailer", "fan trailer", "fake trailer", "ai trailer",
    ]  # Titles containing these terms are filtered out
    clip_channel_quality_min_samples: int = 8
    clip_channel_deprioritize_threshold: float = 0.60
    clip_channel_deprioritize_multiplier: float = 0.35
    clip_channel_deprioritize_min_multiplier: float = 0.05  # Lower clamp for deprioritize multiplier
    clip_channel_blacklist_threshold: float = 0.40
    clip_channel_blacklist_cooldown_hours: int = 24
    clip_channel_min_effective_weight: float = 0.05
    clip_channel_score_base: float = 1.0  # Base score before penalties/bonuses
    clip_channel_score_download_fail_weight: float = 0.35  # Penalty weight for download fail rate
    clip_channel_score_ocr_fail_weight: float = 0.25  # Penalty weight for OCR fail rate
    clip_channel_score_duplicate_fail_weight: float = 0.20  # Penalty weight for duplicate fail rate
    clip_channel_score_verified_bonus_weight: float = 0.30  # Bonus weight for verified success rate
    clip_channel_score_min: float = 0.0  # Min quality score clamp
    clip_channel_score_max: float = 1.5  # Max quality score clamp
    tmdb_search_min_confidence: float = 0.55
    tmdb_trending_clip_title_min_confidence: float = 0.45
    tmdb_trending_clip_selection_enabled: bool = False
    ytdlp_timeout_sec: int = 0  # yt-dlp command timeout in seconds (<=0 disables timeout)
    ytdlp_cookies_file: str = "" # Path to cookies.txt
    ytdlp_cookies_browser: str = "" # chrome | firefox | edge
    clip_trusted_search_max_results: int = 10  # Max results when searching trusted clips
    clip_fallback_search_max_results: int = 10  # Max results for generic clip fallback search
    clip_download_min_height: int = 1080  # Preferred minimum clip resolution
    clip_download_min_duration_sec: float = 20.0  # Reject clips shorter than this (intro/outro fragments)
    clip_channel_fetch_max_videos: int = 200  # Max recent videos fetched per channel listing
    final_verify_noise_threshold: int = 4  # Alphanumeric chars threshold for OCR fail in verification
    final_verify_quick_sample_count: int = 10  # Number of random verification timestamps in quick mode
    final_verify_min_edge_sec: float = 0.1  # Avoid first/last edge when sampling verification frames
    metadata_title_max_chars: int = 60  # Max title length for YouTube title generation
    metadata_title_hook_preview_chars: int = 50  # Fallback hook preview length when no question mark exists
    sqlite_pool_size_default: int = 5  # Default SQLite connection pool size
    sqlite_pool_timeout_sec: float = 30.0  # SQLite pool acquire/connect timeout
    phash_similarity_check_limit: int = 500  # Only check last N videos for phash similarity (performance)
    sqlite_pool_enable_wal: bool = True  # Enable SQLite WAL mode for concurrent access
    sqlite_cache_size_kb: int = -64000  # SQLite cache size PRAGMA value (negative means KiB)
    sqlite_mmap_size_bytes: int = 268435456  # SQLite mmap_size PRAGMA value
    
    def get_timestamp(self) -> str:
        """Generate current timestamp for file naming"""
        from datetime import datetime
        return datetime.now().strftime("%Y%m%d_%H%M%S")

    @model_validator(mode='after')
    def apply_ocr_preset(self):
        """
        Apply environment-based OCR presets for production/staging/development
        """
        preset = self.ocr_preset.lower() if self.ocr_preset else ""

        if preset == "production":
            # PRODUCTION: Maximum quality, strict text detection
            self.ocr_mode = "full"
            self.enforce_final_ocr_verified = True
            self.ocr_interval = 0.25  # HIGHER PRECISION: catch short-duration text
            self.ocr_min_segment = 0.8
            self.ocr_padding = 0.5
            self.ocr_soft_fail = False
            print("OCR PRESET: PRODUCTION (strict quality, 0.25s precision)")

        elif preset == "staging":
            # STAGING: Balanced accuracy/speed
            self.ocr_mode = "full"
            self.enforce_final_ocr_verified = True
            self.ocr_interval = 0.6
            self.ocr_min_segment = 0.7
            self.ocr_padding = 0.4
            self.ocr_soft_fail = False
            print("OCR PRESET: STAGING (balanced)")

        elif preset == "development":
            # DEVELOPMENT: Fast iteration, soft-fail enabled
            self.ocr_mode = "light"
            self.enforce_final_ocr_verified = False
            self.ocr_interval = 0.6
            self.ocr_min_segment = 0.6
            self.ocr_padding = 0.4
            self.ocr_soft_fail = True
            print("OCR PRESET: DEVELOPMENT (fast)")

        # If no preset or custom settings, use .env values directly
        # (already loaded by Pydantic)

        return self

    class Config:
        env_file = ".env"
        env_file_encoding = "utf-8"


# Global settings instance
settings = Settings()
