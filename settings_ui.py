import streamlit as st
import sys
from pathlib import Path
import json

# Ensure src is in path
sys.path.append(str(Path(__file__).parent / "src"))

from utils.env_manager import EnvManager
from config.settings import settings as app_settings

# Page Config
st.set_page_config(
    page_title="Shorts Otomasyon Ayarları",
    page_icon="⚙",
    layout="wide",
    initial_sidebar_state="expanded"
)

# Custom CSS for better readability
st.markdown("""
<style>
    .stTabs [data-baseweb="tab-list"] {
        gap: 2px;
    }
    .stTabs [data-baseweb="tab"] {
        height: 50px;
        white_space: pre-wrap;
        background-color: #f0f2f6;
        border-radius: 4px 4px 0px 0px;
        gap: 1px;
        padding-top: 10px;
        padding-bottom: 10px;
    }
    .stTabs [aria-selected="true"] {
        background-color: #ffffff;
        border-bottom: 2px solid #ff4b4b;
    }
    .main .block-container {
        padding-top: 2rem;
    }
</style>
""", unsafe_allow_html=True)

# Initialize EnvManager
ENV_PATH = Path(".env")
if "env_manager" not in st.session_state:
    st.session_state.env_manager = EnvManager(ENV_PATH)

env = st.session_state.env_manager

# --- Helper Functions ---
def get_setting(key, default=None):
    """
    Get setting priority:
    1. .env file value (via EnvManager)
    2. config.settings.py value (app_settings)
    3. Optional fallback (default)
    """
    # 1. Try .env
    val = env.get(key, None)
    if val is not None:
        return val
    
    # 2. Try app_settings (Pydantic defaults)
    # Convert KEY_NAME -> key_name
    attr_name = key.lower()
    if hasattr(app_settings, attr_name):
        return getattr(app_settings, attr_name)
        
    # 3. Fallback
    return default

def save_setting(key, value):
    env.set(key, value)

def json_setting(key, default_val, height=200, label=None):
    """Handle JSON list/dict settings with a text area fallback for editing."""
    current_val = get_setting(key, default_val)
    if isinstance(current_val, (dict, list)):
        text_val = json.dumps(current_val, indent=2)
    else:
        text_val = str(current_val)

    display_label = label if label else f"{key} (JSON)"
    new_text = st.text_area(display_label, value=text_val, height=height)
    
    try:
        new_json = json.loads(new_text)
        # Deep compare simplistic
        if json.dumps(new_json, sort_keys=True) != json.dumps(current_val, sort_keys=True):
            save_setting(key, new_json)
            return new_json
    except json.JSONDecodeError:
        st.error(f"Geçersiz JSON formatı: {key}")
    return current_val

def to_bool(val):
    """Safely convert any value to boolean."""
    if isinstance(val, bool):
        return val
    return str(val).lower() == "true"


def setting_default(key, fallback=None):
    """Read default value directly from app settings model when available."""
    attr_name = key.lower()
    if hasattr(app_settings, attr_name):
        return getattr(app_settings, attr_name)
    return fallback


def get_bool_setting(key, fallback=None):
    return to_bool(get_setting(key, setting_default(key, fallback)))


def get_int_setting(key, fallback=None):
    val = get_setting(key, setting_default(key, fallback))
    try:
        return int(val)
    except (TypeError, ValueError):
        return int(setting_default(key, fallback))


def get_float_setting(key, fallback=None):
    val = get_setting(key, setting_default(key, fallback))
    try:
        return float(val)
    except (TypeError, ValueError):
        return float(setting_default(key, fallback))

# --- Sidebar Navigation ---
st.sidebar.title("⚙ Yapılandırma Yöneticisi")
st.sidebar.caption(f"Dosya: `{ENV_PATH.absolute()}`")

if st.sidebar.button("💾 Tüm Değişiklikleri Kaydet", type="primary", use_container_width=True):
    env.save()
    st.sidebar.success("Ayarlar .env dosyasına kaydedildi!")
    st.session_state.env_manager = EnvManager(ENV_PATH)

st.sidebar.markdown("---")

section = st.sidebar.radio(
    "Kategoriler",
    [
        "1. API & Temel URL'ler",
        "2. Akıllı Kırpma & Yüz Takibi",
        "3. Video & Render İşlemleri",
        "4. Ses, Konuşma & Müzik",
        "5. İçerik & İstemler (Prompt)",
        "6. Klipler, Kaynaklar & Puanlama",
        "7. Küçük Resimler & Görseller",
        "8. OCR & Görüntü İşleme",
        "9. Sistem & İzleme"
    ]
)

st.title(f"{section}")
st.markdown("---")

# ==============================================================================
# 1. API & Base URLs
# ==============================================================================
if section == "1. API & Temel URL'ler":
    st.info("Kimlik doğrulama anahtarlarını ve servis uç noktalarını yönetin.")
    
    with st.expander("🔑 API Anahtarları", expanded=True):
        col1, col2 = st.columns(2)
        with col1:
            openai = st.text_input("OPENAI_API_KEY", value=get_setting("OPENAI_API_KEY"), type="password")
            if openai != get_setting("OPENAI_API_KEY"):
                save_setting("OPENAI_API_KEY", openai)
            
            tmdb = st.text_input("TMDB_API_KEY", value=get_setting("TMDB_API_KEY"), type="password")
            if tmdb != get_setting("TMDB_API_KEY"):
                save_setting("TMDB_API_KEY", tmdb)
            
            yt = st.text_input("YOUTUBE_API_KEY", value=get_setting("YOUTUBE_API_KEY"), type="password")
            if yt != get_setting("YOUTUBE_API_KEY"):
                save_setting("YOUTUBE_API_KEY", yt)

        with col2:
            eleven = st.text_input("ELEVENLABS_API_KEY", value=get_setting("ELEVENLABS_API_KEY"), type="password")
            if eleven != get_setting("ELEVENLABS_API_KEY"):
                save_setting("ELEVENLABS_API_KEY", eleven)
            
            deepgram = st.text_input("DEEPGRAM_API_KEY", value=get_setting("DEEPGRAM_API_KEY"), type="password")
            if deepgram != get_setting("DEEPGRAM_API_KEY"):
                save_setting("DEEPGRAM_API_KEY", deepgram)
            
            ocr = st.text_input("OCR_SPACE_API_KEY", value=get_setting("OCR_SPACE_API_KEY"), type="password")
            if ocr != get_setting("OCR_SPACE_API_KEY"):
                save_setting("OCR_SPACE_API_KEY", ocr)

    with st.expander(" Temel URL'ler (Gelişmiş)", expanded=False):
        st.caption("Yalnızca proxy veya özel uç noktalar kullanıyorsanız değiştirin.")
        tmdb_url = st.text_input("TMDB_BASE_URL", value=get_setting("TMDB_BASE_URL", "https://api.themoviedb.org/3"))
        if tmdb_url != get_setting("TMDB_BASE_URL"):
            save_setting("TMDB_BASE_URL", tmdb_url)

        el_url = st.text_input("ELEVENLABS_TTS_URL", value=get_setting("ELEVENLABS_TTS_URL", "https://api.elevenlabs.io/v1/text-to-speech"))
        if el_url != get_setting("ELEVENLABS_TTS_URL"):
            save_setting("ELEVENLABS_TTS_URL", el_url)

        dg_url = st.text_input("DEEPGRAM_API_URL", value=get_setting("DEEPGRAM_API_URL", "https://api.deepgram.com/v1/listen"))
        if dg_url != get_setting("DEEPGRAM_API_URL"):
            save_setting("DEEPGRAM_API_URL", dg_url)

        ocr_url = st.text_input("OCR_SPACE_URL", value=get_setting("OCR_SPACE_URL", "https://api.ocr.space/parse/image"))
        if ocr_url != get_setting("OCR_SPACE_URL"):
            save_setting("OCR_SPACE_URL", ocr_url)

        yt_url = st.text_input("YOUTUBE_SEARCH_URL", value=get_setting("YOUTUBE_SEARCH_URL", "https://www.googleapis.com/youtube/v3/search"))
        if yt_url != get_setting("YOUTUBE_SEARCH_URL"):
            save_setting("YOUTUBE_SEARCH_URL", yt_url)


# ==============================================================================
# 2. Smart Crop & Face Track
# ==============================================================================
elif section == "2. Akıllı Kırpma & Yüz Takibi":
    st.info("Dinamik yüz takibi ve kırpma motoru (SmartCrop V3) yapılandırması.")
    
    col_t, col_s = st.columns([1, 3])
    with col_t:
        enable_sc = st.checkbox("Akıllı Kırpmayı Etkinleştir", value=get_bool_setting("SMART_CROP"))
        if enable_sc != get_bool_setting("SMART_CROP"):
            save_setting("SMART_CROP", str(enable_sc).lower())

    with st.expander("👤 Takip & Algılama", expanded=True):
        c1, c2, c3 = st.columns(3)
        with c1:
            step = st.number_input("Örnekleme Adımı (Kare)", 1, 10, get_int_setting("SMART_CROP_SAMPLE_STEP"), help="Yüzleri her N karede bir algıla. Düşük = daha akıcı ama daha yavaş.")
            if step != get_int_setting("SMART_CROP_SAMPLE_STEP"):
                save_setting("SMART_CROP_SAMPLE_STEP", step)
            
            min_face = st.number_input("Min Yüz Boyutu (px)", 20, 200, get_int_setting("SMART_CROP_MIN_FACE_SIZE"))
            if min_face != get_int_setting("SMART_CROP_MIN_FACE_SIZE"):
                save_setting("SMART_CROP_MIN_FACE_SIZE", min_face)

        with c2:
            hold = st.number_input("Yüz Tutma (sn)", 0.1, 5.0, get_float_setting("SMART_CROP_FACE_HOLD_SECS"), help="Başka bir yüze geçmeden önce mevcut yüzü ne kadar süre kilitli tutacağı.")
            if hold != get_float_setting("SMART_CROP_FACE_HOLD_SECS"):
                save_setting("SMART_CROP_FACE_HOLD_SECS", hold)
            
            drift = st.number_input("Maks Kimlik Atlaması (px)", 10.0, 500.0, get_float_setting("SMART_CROP_IDENTITY_MAX_JUMP_PX"))
            if drift != get_float_setting("SMART_CROP_IDENTITY_MAX_JUMP_PX"):
                save_setting("SMART_CROP_IDENTITY_MAX_JUMP_PX", drift)

        with c3:
            scale = st.number_input("Algılama Ölçek Faktörü", 1.01, 1.5, get_float_setting("SMART_CROP_DETECT_SCALE_FACTOR"))
            if scale != get_float_setting("SMART_CROP_DETECT_SCALE_FACTOR"):
                save_setting("SMART_CROP_DETECT_SCALE_FACTOR", scale)
            
            neighbors = st.number_input("Min Komşu Sayısı", 1, 10, get_int_setting("SMART_CROP_DETECT_MIN_NEIGHBORS"))
            if neighbors != get_int_setting("SMART_CROP_DETECT_MIN_NEIGHBORS"):
                save_setting("SMART_CROP_DETECT_MIN_NEIGHBORS", neighbors)

    with st.expander(" Pan & Hareket Fiziği", expanded=False):
        c1, c2 = st.columns(2)
        with c1:
            st.markdown("**Hız Limitleri**")
            base_spd = st.number_input("Temel Pan Hızı (px/sn)", 10.0, 1000.0, get_float_setting("SMART_CROP_BASE_PAN_SPEED"))
            if base_spd != get_float_setting("SMART_CROP_BASE_PAN_SPEED"):
                save_setting("SMART_CROP_BASE_PAN_SPEED", base_spd)

            max_acc = st.number_input("Maks İvmelenme (px/sn²)", 10.0, 2000.0, get_float_setting("SMART_CROP_MAX_PAN_ACCEL"))
            if max_acc != get_float_setting("SMART_CROP_MAX_PAN_ACCEL"):
                save_setting("SMART_CROP_MAX_PAN_ACCEL", max_acc)

            raw_lim = st.number_input("Ham Hız Limiti (px/sn)", 10.0, 1000.0, get_float_setting("SMART_CROP_RAW_PAN_SPEED_LIMIT"))
            if raw_lim != get_float_setting("SMART_CROP_RAW_PAN_SPEED_LIMIT"):
                save_setting("SMART_CROP_RAW_PAN_SPEED_LIMIT", raw_lim)

        with c2:
            st.markdown("**Yumuşatma (Smoothing)**")
            alpha = st.slider("Yumuşatma Alfası", 0.01, 1.0, get_float_setting("SMART_CROP_SMOOTH_ALPHA"), help="Yüksek = daha hızlı takip, Düşük = daha yumuşak dönüş.")
            if alpha != get_float_setting("SMART_CROP_SMOOTH_ALPHA"):
                save_setting("SMART_CROP_SMOOTH_ALPHA", alpha)
            
            deadband = st.number_input("Ölü Bölge (px)", 0.0, 50.0, get_float_setting("SMART_CROP_FACE_DEADBAND_PX"))
            if deadband != get_float_setting("SMART_CROP_FACE_DEADBAND_PX"):
                save_setting("SMART_CROP_FACE_DEADBAND_PX", deadband)
            
            median = st.number_input("Medyan Penceresi", 1, 15, get_int_setting("SMART_CROP_MEDIAN_WINDOW"))
            if median != get_int_setting("SMART_CROP_MEDIAN_WINDOW"):
                save_setting("SMART_CROP_MEDIAN_WINDOW", median)

    with st.expander("🛡 Geri Dönüş & Uzun Sahneler", expanded=False):
        c1, c2 = st.columns(2)
        with c1:
            st.markdown("**Yüz Kaybı Davranışı**")
            no_face_hold = st.number_input("Yüzsüz Bekleme (sn)", 0.0, 5.0, get_float_setting("SMART_CROP_NO_FACE_HOLD_SECS"))
            if no_face_hold != get_float_setting("SMART_CROP_NO_FACE_HOLD_SECS"):
                save_setting("SMART_CROP_NO_FACE_HOLD_SECS", no_face_hold)
            
            return_center = st.checkbox("Merkeze Dön", value=get_bool_setting("SMART_CROP_USE_CENTER_RETURN_AFTER_FACE"))
            if return_center != (get_bool_setting("SMART_CROP_USE_CENTER_RETURN_AFTER_FACE")):
                save_setting("SMART_CROP_USE_CENTER_RETURN_AFTER_FACE", str(return_center).lower())
            
            return_spd = st.number_input("Merkeze Dönüş Hızı", 10.0, 500.0, get_float_setting("SMART_CROP_CENTER_RETURN_SPEED"))
            if return_spd != get_float_setting("SMART_CROP_CENTER_RETURN_SPEED"):
                save_setting("SMART_CROP_CENTER_RETURN_SPEED", return_spd)

        with c2:
            st.markdown("**Uzun Bölüm Ayarları**")
            long_sec = st.number_input("Uzun Bölüm Eşiği (sn)", 5.0, 60.0, get_float_setting("SMART_CROP_LONG_SEGMENT_SECS"))
            if long_sec != get_float_setting("SMART_CROP_LONG_SEGMENT_SECS"):
                save_setting("SMART_CROP_LONG_SEGMENT_SECS", long_sec)
            
            long_alpha = st.slider("Uzun Alfa", 0.01, 1.0, get_float_setting("SMART_CROP_LONG_ALPHA"))
            if long_alpha != get_float_setting("SMART_CROP_LONG_ALPHA"):
                save_setting("SMART_CROP_LONG_ALPHA", long_alpha)


# ==============================================================================
# 3. Video & Rendering
# ==============================================================================
elif section == "3. Video & Render İşlemleri":
    with st.expander("📺 Format & Kalite", expanded=True):
        col1, col2 = st.columns(2)
        with col1:
            w = st.number_input("Genişlik", value=int(get_setting("VIDEO_WIDTH", 1080)))
            if w != int(get_setting("VIDEO_WIDTH", 1080)):
                save_setting("VIDEO_WIDTH", w)
            
            h = st.number_input("Yükseklik", value=int(get_setting("VIDEO_HEIGHT", 1920)))
            if h != int(get_setting("VIDEO_HEIGHT", 1920)):
                save_setting("VIDEO_HEIGHT", h)

            fps = st.number_input("Hedef FPS", 10, 60, int(get_setting("FFMPEG_TARGET_FPS", 24)))
            if fps != int(get_setting("FFMPEG_TARGET_FPS", 24)):
                save_setting("FFMPEG_TARGET_FPS", fps)

        with col2:
            qual = st.selectbox("Ön Ayar (Preset)", ["ultrafast", "superfast", "veryfast", "faster", "fast", "medium", "slow", "slower", "veryslow"], index=["ultrafast", "superfast", "veryfast", "faster", "fast", "medium", "slow", "slower", "veryslow"].index(get_setting("VIDEO_QUALITY", "slow")))
            if qual != get_setting("VIDEO_QUALITY"):
                save_setting("VIDEO_QUALITY", qual)

            crf = st.slider("CRF (Kalite)", 0, 51, int(get_setting("VIDEO_CRF", 17)))
            if crf != int(get_setting("VIDEO_CRF", 17)):
                save_setting("VIDEO_CRF", crf)

    with st.expander("🛠 Gelişmiş FFmpeg", expanded=False):
        c1, c2 = st.columns(2)
        with c1:
            th = st.number_input("İş Parçacığı (Threads)", 0, 32, int(get_setting("FFMPEG_THREADS", 0)))
            if th != int(get_setting("FFMPEG_THREADS", 0)):
                save_setting("FFMPEG_THREADS", th)
            
            gpu = st.selectbox("GPU Kodlayıcı", ["h264_nvenc", "hevc_nvenc", "h264_qsv"], index=["h264_nvenc", "hevc_nvenc", "h264_qsv"].index(get_setting("GPU_ENCODER", "h264_nvenc")))
            if gpu != get_setting("GPU_ENCODER"):
                save_setting("GPU_ENCODER", gpu)

        with c2:
            trans_dur = st.number_input("Geçiş Süresi", 0.1, 2.0, float(get_setting("VIDEO_TRANSITION_DURATION", 0.3)))
            if trans_dur != float(get_setting("VIDEO_TRANSITION_DURATION", 0.3)):
                save_setting("VIDEO_TRANSITION_DURATION", trans_dur)
            
            trans_type = st.text_input("Geçiş Türü", value=get_setting("VIDEO_TRANSITION_TYPE", "fade"))
            if trans_type != get_setting("VIDEO_TRANSITION_TYPE"):
                save_setting("VIDEO_TRANSITION_TYPE", trans_type)

    with st.expander("🧹 Sahne & Katman Temizliği", expanded=False):
        c1, c2 = st.columns(2)
        with c1:
            cleanup_current = to_bool(get_setting("SOURCE_OVERLAY_CLEANUP", "true"))
            cleanup = st.checkbox("Katmanları Temizle", value=cleanup_current)
            if cleanup != cleanup_current:
                save_setting("SOURCE_OVERLAY_CLEANUP", str(cleanup).lower())

            adaptive_current = to_bool(get_setting("SOURCE_OVERLAY_ADAPTIVE", "true"))
            adaptive = st.checkbox("Adaptif Mod", value=adaptive_current)
            if adaptive != adaptive_current:
                save_setting("SOURCE_OVERLAY_ADAPTIVE", str(adaptive).lower())
        with c2:
            top_current = float(get_setting("SOURCE_OVERLAY_TOP_RATIO", 0.11))
            top_ratio = st.slider("Üst Bulanıklık Oranı", 0.0, 0.5, top_current)
            if top_ratio != top_current:
                save_setting("SOURCE_OVERLAY_TOP_RATIO", top_ratio)

            bottom_current = float(get_setting("SOURCE_OVERLAY_BOTTOM_RATIO", 0.16))
            bottom_ratio = st.slider("Alt Bulanıklık Oranı", 0.0, 0.5, bottom_current)
            if bottom_ratio != bottom_current:
                save_setting("SOURCE_OVERLAY_BOTTOM_RATIO", bottom_ratio)


# ==============================================================================
# 4. Audio, Voice & Music
# ==============================================================================
elif section == "4. Ses, Konuşma & Müzik":
    with st.expander("🗣 Metin Okuma (TTS)", expanded=True):
        col1, col2 = st.columns(2)
        with col1:
            prov = st.selectbox("Sağlayıcı", ["edge", "openai", "tiktok", "elevenlabs"], index=["edge", "openai", "tiktok", "elevenlabs"].index(get_setting("PRIMARY_TTS_PROVIDER", "edge")))
            if prov != get_setting("PRIMARY_TTS_PROVIDER"):
                save_setting("PRIMARY_TTS_PROVIDER", prov)
            
            spd = st.slider("Hız", 0.5, 2.0, float(get_setting("TTS_SPEED", 1.15)))
            if spd != float(get_setting("TTS_SPEED", 1.15)):
                save_setting("TTS_SPEED", spd)

        with col2:
            if prov == "openai":
                v = st.selectbox("Ses (Voice)", ["alloy", "echo", "fable", "onyx", "nova", "shimmer"], index=["alloy", "echo", "fable", "onyx", "nova", "shimmer"].index(get_setting("OPENAI_TTS_VOICE", "shimmer")))
                if v != get_setting("OPENAI_TTS_VOICE"):
                    save_setting("OPENAI_TTS_VOICE", v)
            elif prov == "edge":
                v = st.text_input("Ses (Voice)", value=get_setting("EDGE_VOICE", "en-US-ChristopherNeural"))
                if v != get_setting("EDGE_VOICE"):
                    save_setting("EDGE_VOICE", v)
            elif prov == "tiktok":
                v = st.text_input("Ses (Voice)", value=get_setting("TIKTOK_VOICE", "en_us_006"))
                if v != get_setting("TIKTOK_VOICE"):
                    save_setting("TIKTOK_VOICE", v)

    with st.expander(" Müzik & Miksaj", expanded=True):
        c1, c2 = st.columns(2)
        with c1:
            narration_current = float(get_setting("NARRATION_VOLUME", 1.3))
            narration_vol = st.slider("Anlatım Sesi", 0.0, 3.0, narration_current)
            if narration_vol != narration_current:
                save_setting("NARRATION_VOLUME", narration_vol)

            music_current = float(get_setting("MUSIC_VOLUME", 0.35))
            music_vol = st.slider("Müzik Sesi", 0.0, 1.0, music_current)
            if music_vol != music_current:
                save_setting("MUSIC_VOLUME", music_vol)
        with c2:
            local_music_current = to_bool(get_setting("USE_LOCAL_MUSIC", "true"))
            local_music = st.checkbox("Yerel Müziği Kullan", value=local_music_current)
            if local_music != local_music_current:
                save_setting("USE_LOCAL_MUSIC", str(local_music).lower())

            music_keyword_current = get_setting("DEFAULT_MUSIC_KEYWORD", "sigma phonk edit background music no lyrics")
            music_keyword = st.text_input("Varsayılan Anahtar Kelime", value=music_keyword_current)
            if music_keyword != music_keyword_current:
                save_setting("DEFAULT_MUSIC_KEYWORD", music_keyword)

    with st.expander(" Tür Müzik Eşleşmesi", expanded=False):
        default_map = {
            "action": "aggressive phonk sigmacore workout music no lyrics",
            "horror": "dark ambient horror suspense music no lyrics",
        }
        json_setting("GENRE_MUSIC_MAP", default_map, height=300, label="Tür (Genre) Eşleşmeleri")


# ==============================================================================
# 5. Content & Prompts
# ==============================================================================
elif section == "5. İçerik & İstemler (Prompt)":
    col1, col2 = st.columns(2)
    with col1:
        st.subheader("Model Ayarları")
        mod = st.text_input("Model", value=get_setting("OPENAI_MODEL", "gpt-4o-mini"))
        if mod != get_setting("OPENAI_MODEL"):
            save_setting("OPENAI_MODEL", mod)
        
        temp = st.number_input("Sıcaklık (Temperature)", 0.0, 2.0, float(get_setting("OPENAI_CHAT_TEMPERATURE", 0.8)))
        if temp != float(get_setting("OPENAI_CHAT_TEMPERATURE", 0.8)):
            save_setting("OPENAI_CHAT_TEMPERATURE", temp)

    with col2:
        st.subheader("Viral Kancalar (Hooks)")
        hooks_current = to_bool(get_setting("VIRAL_HOOKS_ENABLED", "true"))
        hooks = st.checkbox("Kancalar Etkin", value=hooks_current)
        if hooks != hooks_current:
            save_setting("VIRAL_HOOKS_ENABLED", str(hooks).lower())

        style_current = get_setting("VIRAL_HOOK_STYLE", "curiosity_gap")
        style = st.selectbox("Kanca Stili", ["curiosity_gap", "shock_value", "direct_question"], index=["curiosity_gap", "shock_value", "direct_question"].index(style_current))
        if style != style_current:
            save_setting("VIRAL_HOOK_STYLE", style)

    st.subheader(" Trivia Bilgi İstemi (Prompt)")
    prompt = st.text_area("ablon", value=get_setting("TRIVIA_PROMPT_TEMPLATE", "").replace("\\n", "\n"), height=300)
    escaped = prompt.replace("\n", "\\n")
    if escaped != get_setting("TRIVIA_PROMPT_TEMPLATE"):
        save_setting("TRIVIA_PROMPT_TEMPLATE", escaped)


# ==============================================================================
# 6. Clips, Sources & Scoring
# ==============================================================================
elif section == "6. Klipler, Kaynaklar & Puanlama":
    with st.expander(" Arama & Seçim", expanded=True):
        c1, c2 = st.columns(2)
        with c1:
            topk = st.number_input("Seçim Top-K", 1, 50, int(get_setting("CLIP_SELECTION_TOP_K", 5)))
            if topk != int(get_setting("CLIP_SELECTION_TOP_K", 5)):
                save_setting("CLIP_SELECTION_TOP_K", topk)
            
            expl = st.slider("Keşif Oranı", 0.0, 1.0, float(get_setting("CLIP_SELECTION_EXPLORATION_RATE", 0.2)))
            if expl != float(get_setting("CLIP_SELECTION_EXPLORATION_RATE", 0.2)):
                save_setting("CLIP_SELECTION_EXPLORATION_RATE", expl)
        with c2:
            ttl = st.number_input("Önbellek Süresi (TTL)", 60, 3600, int(get_setting("CLIP_CHANNEL_CACHE_TTL_SEC", 900)))
            if ttl != int(get_setting("CLIP_CHANNEL_CACHE_TTL_SEC", 900)):
                save_setting("CLIP_CHANNEL_CACHE_TTL_SEC", ttl)
            
            dl_min = st.number_input("Min Klip Yüksekliği", 360, 2160, int(get_setting("CLIP_DOWNLOAD_MIN_HEIGHT", 1080)))
            if dl_min != int(get_setting("CLIP_DOWNLOAD_MIN_HEIGHT", 1080)):
                save_setting("CLIP_DOWNLOAD_MIN_HEIGHT", dl_min)

    with st.expander("📺 Kanal Kaynakları", expanded=False):
        st.caption("Klip taranacak YouTube Kanal Listesi.")
        json_setting("MOVIE_CLIP_CHANNEL_URLS", [], height=200, label="Kanal URL Listesi")
        
        st.caption("Her kanal için ağırlıklar.")
        json_setting("MOVIE_CLIP_CHANNEL_WEIGHTS", {}, height=200, label="Kanal Ağırlıkları")

    with st.expander("⚖ Puanlama Kelimeleri", expanded=False):
        st.caption("Pozitif Kelimeler (Bonus)")
        json_setting("CLIP_SELECTOR_POSITIVE_KEYWORDS", {}, height=150, label="Pozitif")
        
        st.caption("Negatif Kelimeler (Ceza)")
        json_setting("CLIP_SELECTOR_NEGATIVE_KEYWORDS", {}, height=150, label="Negatif")
        
        st.caption("Kara Liste Kelimeleri (Filtrele)")
        json_setting("CLIP_CONTENT_BLACKLIST_KEYWORDS", [], height=150, label="Kara Liste")


# ==============================================================================
# 7. Thumbnails & Visuals
# ==============================================================================
elif section == "7. Küçük Resimler & Görseller":
    with st.expander("🖼 Küçük Resim (Thumbnail) Oluşturma", expanded=True):
        c1, c2 = st.columns(2)
        with c1:
            width_current = int(get_setting("THUMBNAIL_WIDTH", 1080))
            width = st.number_input("Genişlik", value=width_current)
            if width != width_current:
                save_setting("THUMBNAIL_WIDTH", width)

            height_current = int(get_setting("THUMBNAIL_HEIGHT", 1920))
            height = st.number_input("Yükseklik", value=height_current)
            if height != height_current:
                save_setting("THUMBNAIL_HEIGHT", height)

            quality_current = int(get_setting("THUMBNAIL_JPEG_QUALITY", 95))
            quality = st.number_input("JPEG Kalitesi", 1, 100, quality_current)
            if quality != quality_current:
                save_setting("THUMBNAIL_JPEG_QUALITY", quality)
        with c2:
            font_current = int(get_setting("THUMBNAIL_FONT_BASE_SIZE", 120))
            font = st.number_input("Temel Yazı Boyutu", 10, 500, font_current)
            if font != font_current:
                save_setting("THUMBNAIL_FONT_BASE_SIZE", font)

            vignette_current = float(get_setting("THUMBNAIL_VIGNETTE_INTENSITY", 0.6))
            vignette = st.slider("Vinyet Yoğunluğu", 0.0, 1.0, vignette_current)
            if vignette != vignette_current:
                save_setting("THUMBNAIL_VIGNETTE_INTENSITY", vignette)

    with st.expander(" Altyazılar & Renkler", expanded=False):
        c1, c2 = st.columns(2)
        with c1:
            st.color_picker("Varsayılan Renk", value="#FFC107") # Hex placeholder (TODO: integrate with ASS)

            ass_color_current = get_setting("DEFAULT_SUBTITLE_COLOR", "&H0007C1FF&")
            ass_color = st.text_input("ASS Renk Kodu", value=ass_color_current)
            if ass_color != ass_color_current:
                save_setting("DEFAULT_SUBTITLE_COLOR", ass_color)
        with c2:
            st.caption("Tür Renkleri (Dict)")
            json_setting("GENRE_SUBTITLE_COLORS", {}, label="Tür Renkleri")
            st.caption("Palet Listesi")
            json_setting("SUBTITLE_COLORS", [], label="Renk Paleti")


# ==============================================================================
# 8. OCR & Vision
# ==============================================================================
elif section == "8. OCR & Görüntü İşleme":
    with st.expander(" OCR Ayarları", expanded=True):
        c1, c2 = st.columns(2)
        with c1:
            preset = st.selectbox("Ön Ayar (Preset)", ["", "production", "staging", "development"], index=["", "production", "staging", "development"].index(get_setting("OCR_PRESET", "").lower()))
            if preset != get_setting("OCR_PRESET"):
                save_setting("OCR_PRESET", preset)
            
            mode = st.radio("Mod", ["full", "light", "off"], index=["full", "light", "off"].index(get_setting("OCR_MODE", "full")), horizontal=True)
            if mode != get_setting("OCR_MODE"):
                save_setting("OCR_MODE", mode)

        with c2:
            interval = st.number_input("Aralık (sn)", 0.1, 5.0, float(get_setting("OCR_INTERVAL", 0.25)))
            if interval != float(get_setting("OCR_INTERVAL", 0.25)):
                save_setting("OCR_INTERVAL", interval)
            
            padding = st.number_input("Dolgu (Padding)", 0.0, 2.0, float(get_setting("OCR_PADDING", 0.5)))
            if padding != float(get_setting("OCR_PADDING", 0.5)):
                save_setting("OCR_PADDING", padding)

    with st.expander("🧪 Deneysel / İnce Ayar", expanded=False):
        debug_current = to_bool(get_setting("OCR_DEBUG_FRAMES", "false"))
        debug = st.checkbox("Hata Ayıklama Karelerini Kaydet", value=debug_current)
        if debug != debug_current:
            save_setting("OCR_DEBUG_FRAMES", str(debug).lower())

        soft_fail_current = to_bool(get_setting("OCR_SOFT_FAIL", "false"))
        soft_fail = st.checkbox("Yumuşak Hata (Soft Fail)", value=soft_fail_current)
        if soft_fail != soft_fail_current:
            save_setting("OCR_SOFT_FAIL", str(soft_fail).lower())

        adaptive_current = to_bool(get_setting("OCR_USE_ADAPTIVE_INTERVAL", "false"))
        adaptive = st.checkbox("Adaptif Aralık", value=adaptive_current)
        if adaptive != adaptive_current:
            save_setting("OCR_USE_ADAPTIVE_INTERVAL", str(adaptive).lower())


# ==============================================================================
# 9. System & Monitoring
# ==============================================================================
elif section == "9. Sistem & İzleme":
    col1, col2 = st.columns(2)
    with col1:
        st.subheader("Görevler & Temizlik")
        cleanup_current = to_bool(get_setting("AUTO_CLEANUP", "true"))
        cleanup = st.checkbox("Otomatik Temizlik", value=cleanup_current)
        if cleanup != cleanup_current:
            save_setting("AUTO_CLEANUP", str(cleanup).lower())

        keep_current = int(get_setting("KEEP_LAST_OUTPUTS", 10))
        keep = st.number_input("Son N Videoyu Tut", 1, 100, keep_current)
        if keep != keep_current:
            save_setting("KEEP_LAST_OUTPUTS", keep)

        retries_current = int(get_setting("MAX_RETRIES", 3))
        retries = st.number_input("Maks Yeniden Deneme", 1, 10, retries_current)
        if retries != retries_current:
            save_setting("MAX_RETRIES", retries)

    with col2:
        st.subheader("Zamanlama")
        hour_current = int(get_setting("SCHEDULE_HOUR", 6))
        hour = st.number_input("Saat", 0, 23, hour_current)
        if hour != hour_current:
            save_setting("SCHEDULE_HOUR", hour)

        minute_current = int(get_setting("SCHEDULE_MINUTE", 0))
        minute = st.number_input("Dakika", 0, 59, minute_current)
        if minute != minute_current:
            save_setting("SCHEDULE_MINUTE", minute)

    st.markdown("---")
    st.subheader("🔔 Bildirimler")
    telegram_token_current = get_setting("TELEGRAM_BOT_TOKEN", "")
    telegram_token = st.text_input("Telegram Token", value=telegram_token_current, type="password")
    if telegram_token != telegram_token_current:
        save_setting("TELEGRAM_BOT_TOKEN", telegram_token)

    telegram_chat_current = get_setting("TELEGRAM_CHAT_ID", "")
    telegram_chat = st.text_input("Telegram Sohbet ID", value=telegram_chat_current)
    if telegram_chat != telegram_chat_current:
        save_setting("TELEGRAM_CHAT_ID", telegram_chat)

    st.caption("Onay Mekanizması")
    approval_current = to_bool(get_setting("TELEGRAM_APPROVAL_ENABLED", "false"))
    approval_enabled = st.checkbox("Telegram Onayını Etkinleştir", value=approval_current)
    if approval_enabled != approval_current:
        save_setting("TELEGRAM_APPROVAL_ENABLED", str(approval_enabled).lower())

