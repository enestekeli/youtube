# YouTube Shorts Otomasyon Sistemi

🎬 Film klip kanallarından otomatik YouTube Shorts trivia videoları üreten AI-powered pipeline.

## 🌟 Özellikler

- ✅ **TMDB Trend Seçimi:** Günün popüler filmlerinden otomatik kaynak seçimi
- ✅ **AI Senaryo Üretimi:** OpenAI GPT ile viral trivia metni (A/B test altyapısı)
- ✅ **Çok Katmanlı Dedupe:** Text hash + semantik vektör + perceptual hash
- ✅ **Profesyonel Ses:** 4 kademe TTS fallback + sidechain/loudnorm miksaj
- ✅ **Akıllı Altyazılar:** Deepgram word-timing ile kelime bazlı ASS altyazı
- ✅ **OCR Kalite Kontrolü:** Yazısız segment seçimi (light/full/off mod)
- ✅ **Metadata + Thumbnail:** OpenAI ile başlık/açıklama/etiket + otomatik thumbnail
- ✅ **Shorts Formatı:** 1080x1920 dikey, efektli video çıktısı
- ✅ **Zamanlayıcı:** Günlük otomatik çalıştırma (`scheduler.py`)
- ✅ **Modüler Pipeline:** 15 adımlı, genişletilebilir step mimarisi

## 📋 Gereksinimler

### Sistem
- Python 3.10+
- FFmpeg (PATH'te)
- yt-dlp (PATH'te)

### API Anahtarları
1. **OpenAI** — https://platform.openai.com/api-keys
2. **ElevenLabs** — https://elevenlabs.io/
3. **Deepgram** — https://deepgram.com/
4. **OCR.space** — https://ocr.space/ocrapi
5. **TMDB** — https://www.themoviedb.org/settings/api

## 🚀 Kurulum

```bash
# Bağımlılıklar
pip install -r requirements.txt

# Konfigürasyon
cp config/.env.example .env
# .env dosyasına API anahtarlarınızı ekleyin
```

## 💻 Kullanım

```bash
# Tek seferlik üretim
python main.py run

# Belirli klip ile
python main.py run --clip-url https://youtu.be/VIDEO_ID

# Zamanlayıcı (günlük otomatik)
python main.py schedule
```

## 📁 Proje Yapısı

```
yt-automation/
├── config/
│   ├── settings.py          # Pydantic ayarlar
│   ├── constants.py         # Sabitler
│   └── .env.example         # API key şablonu
├── src/
│   ├── modules/
│   │   ├── tmdb.py          # TMDB trend film API
│   │   ├── content.py       # OpenAI trivia üretimi
│   │   ├── audio.py         # TTS + müzik + miksaj
│   │   ├── tts_provider.py  # Multi-provider TTS fallback
│   │   ├── subtitle.py      # ASS altyazı üretimi
│   │   ├── ocr.py           # OCR temiz segment tespiti
│   │   ├── video.py         # Klip indirme + render
│   │   ├── metadata.py      # Başlık/açıklama/etiket üretimi
│   │   ├── thumbnail.py     # Otomatik thumbnail
│   │   ├── analytics.py     # Veritabanı kaydı
│   │   ├── smart_crop.py    # Akıllı kırpma
│   │   └── monitoring.py    # Alert yönetimi
│   ├── pipeline/
│   │   ├── steps.py         # 15 pipeline adımı
│   │   ├── executor.py      # Adım çalıştırıcı
│   │   └── context.py       # Pipeline durum yönetimi
│   ├── policies/
│   │   ├── clip_selection_policy.py
│   │   └── retry_policy.py
│   ├── database/
│   │   ├── registry.py      # Video kayıt veritabanı
│   │   └── run_registry.py  # Çalıştırma geçmişi
│   ├── utils/
│   │   ├── ffmpeg_wrapper.py
│   │   ├── semantic_dedupe.py
│   │   ├── failure_tracker.py
│   │   ├── experiments.py   # A/B test framework
│   │   └── cleanup.py
│   ├── orchestrator.py      # Ana orkestrasyon
│   └── scheduler.py         # Günlük zamanlayıcı
├── docs/                    # Proje dokümantasyonu
│   ├── ARCHITECTURE.md      # Mimari ve tasarım
│   ├── CONTENT_ENGINE.md    # İçerik motoru detayı
│   └── ROADMAP.md           # Yol haritası ve riskler
├── data/                    # Geçici dosyalar
├── outputs/                 # Final videolar
├── logs/                    # Log dosyaları
└── main.py                  # Giriş noktası
```

## 🎯 Pipeline Akışı

```mermaid
graph TD
    A[YouTube Kanalları: Klip Seç] --> B[TMDB: Film Detayları]
    B --> C[OpenAI: Trivia Üret]
    C --> D[TTS: Seslendirme]
    D --> E[Deepgram: Transkript + Müzik]
    E --> F[ASS: Altyazı Oluştur]
    A --> G[yt-dlp: Klip İndir]
    G --> H[dHash: Görsel Dedupe]
    H --> I[OCR: Temiz Segment]
    I --> J[FFmpeg: Render]
    F --> J
    E --> J
    J --> K[OCR: Final Doğrulama]
    K --> L[Metadata + Thumbnail]
    L --> M[Registry Kayıt]
```

## 🔧 Ayarlar (`.env`)

```env
SCHEDULE_HOUR=6
SCHEDULE_MINUTE=0
NARRATION_VOLUME=1.3
MUSIC_VOLUME=0.35
OCR_MODE=light          # full | light | off
VIDEO_WIDTH=1080
VIDEO_HEIGHT=1920
FFMPEG_THREADS=4
TTS_SPEED=1.15
LOG_LEVEL=INFO
```

## 📊 Çıktı

```
outputs/
├── short_20260205_060015.mp4
├── short_20260206_060012.mp4
└── ...
```

Her video: 1080x1920, renkli animasyonlu altyazı, narrasyon + müzik, görsel efektler.

## 📚 Dokümantasyon

Detaylı teknik belgeler için `docs/` klasörüne bakın:
- [Mimari ve Tasarım](docs/ARCHITECTURE.md)
- [İçerik Motoru](docs/CONTENT_ENGINE.md)
- [Yol Haritası ve Riskler](docs/ROADMAP.md)

## 📝 Lisans

Bu proje kişisel kullanım içindir. API kullanımları için ilgili servislerin kullanım koşullarına uyun.
