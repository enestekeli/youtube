# CLAUDE.md

Bu dosya, Claude Code (claude.ai/code) için bu repository'de çalışırken rehberlik sağlar.

## Proje Genel Bakış

YouTube Shorts Otomasyon Sistemi - Film kliplerinden otomatik olarak viral trivia videoları üreten AI destekli bir pipeline. Sistem TMDB'den trend filmleri çeker, OpenAI kullanarak trivia senaryoları üretir, klipleri indirir, TTS ile seslendirme yapar, OCR kalite kontrolü gerçekleştirir, kelime bazlı altyazılar oluşturur ve efektli dikey videolar (1080x1920) render eder.

**Mevcut Odak:** A/B testi, semantik deduplikasyon, çoklu TTS sağlayıcı yedekleme ve akıllı yeniden deneme mantığı ile production-ready otomasyon.

## Temel Mimari

### Orkestrasyon Yapısı
Sistem, [ShortsOrchestrator](src/orchestrator.py:43) tarafından yönetilen modüler bir **15 adımlı pipeline** kullanır. Her adım, [src/pipeline/steps.py](src/pipeline/steps.py) dosyasında tanımlanmış bağımsız bir `PipelineStep` sınıfıdır ve `PipelineContext` üzerinden durum yönetimini gerçekleştiren [PipelineExecutor](src/pipeline/executor.py) tarafından çalıştırılır.

### Pipeline Akışı (15 Adım)
1. **SelectClipStep** - TMDB'den trend filmleri çek veya verilen URL'yi kullan
2. **EnrichTmdbStep** - Detaylı film metadata'sını al (türler, özet, puan)
3. **TriviaStep** - OpenAI GPT kullanarak AI trivia senaryosu üret (A/B testli hook'lar)
4. **TextDedupeStep** - Text hash kullanarak duplikasyon kontrolü yap
5. **TTSStep** - Seslendirme ses dosyası üret (4 katmanlı yedek: Edge → OpenAI → TikTok → ElevenLabs)
6. **TranscriptStep** - Deepgram'den kelime bazlı zamanlama al
7. **SubtitleStep** - Kelime bazlı animasyonlarla ASS altyazı dosyası oluştur
8. **MusicStep** - YouTube'dan türe uygun arka plan müziği çek (Creative Commons)
9. **AudioMixStep** - Seslendirme + müziği sidechain kompresyon & loudnorm ile mikse et
10. **ClipDownloadStep** - yt-dlp ile video klip indir
11. **PerceptualHashStep** - dHash kullanarak görsel duplikasyon kontrolü yap
12. **SemanticDedupeStep** - Embedding'ler kullanarak semantik benzerlik kontrolü yap
13. **OCRCleanSegmentStep** - OCR kullanarak yazısız segment bul (light/full/off modları)
14. **RenderStep** - Akıllı kırpma, efektler ve altyazılarla final videoyu render et
15. **MetadataStep** - Başlık, açıklama, etiketler ve thumbnail oluştur

### Ana Modüller

**İçerik Üretimi** ([src/modules/content.py](src/modules/content.py))
- OpenAI GPT tabanlı trivia üretimi
- Viral hook'lar için A/B test framework'ü
- Template bazlı prompt mühendisliği

**Ses Pipeline'ı** ([src/modules/audio.py](src/modules/audio.py))
- Otomatik yedekleme ile çoklu TTS sağlayıcı
- Sidechain kompresyon ile FFmpeg ses miksajı
- Ses seviyesi normalleştirme (EBU R128)

**Video Pipeline'ı** ([src/modules/video.py](src/modules/video.py))
- Klip indirme için yt-dlp entegrasyonu
- Yüz algılama ile akıllı kırpma (OpenCV Haar Cascade)
- Dikey video render (1080x1920)

**OCR İşleyici** ([src/modules/ocr.py](src/modules/ocr.py))
- Üç mod: `full` (tüm kareler), `light` (örneklenmiş), `off` (kapalı)
- İndirilen kliplerde yazısız segmentleri bulur
- Tesseract yedekli OCR.space API kullanımı

**Altyazı Oluşturucu** ([src/modules/subtitle.py](src/modules/subtitle.py))
- Deepgram'den kelime bazlı zamanlama ile ASS formatı
- Animasyonlu metin efektleri (fade, renk varyasyonları)
- Dikey video optimizasyonu

**Deduplikasyon Sistemi** ([src/utils/semantic_dedupe.py](src/utils/semantic_dedupe.py))
- Üç katmanlı deduplikasyon: text hash → perceptual hash → semantic embeddings
- Cosine similarity eşiği ile OpenAI embeddings
- Tüm üretilen içerik için SQLite kayıt sistemi

### Durum Yönetimi
- **PipelineContext** ([src/pipeline/context.py](src/pipeline/context.py)) - Adımlar arasında geçirilen değişmez (immutable) durum
- **VideoRegistry** ([src/database/registry.py](src/database/registry.py)) - Video metadata, hash'ler ve embedding'ler için SQLite veritabanı
- **RunRegistry** ([src/database/run_registry.py](src/database/run_registry.py)) - Adım seviyesinde izleme ile çalıştırma geçmişi
- **FailureTracker** ([src/utils/failure_tracker.py](src/utils/failure_tracker.py)) - Sorunlu klipleri/kaynakları kara listeler

### Yapılandırma Sistemi
Ayarlar [config/settings.py](config/settings.py) dosyasında Pydantic ile yönetilir. Tüm yapılandırma başlangıçta `.env` dosyasından yüklenir. Ana ayarlar:
- **TTS yedekleme zinciri**: `primary_tts_provider` (edge/openai/tiktok/elevenlabs)
- **OCR modu**: `ocr_mode` (full/light/off)
- **Akıllı kırpma**: `smart_crop` (true/false) - OpenCV Haar Cascade yüz algılama
- **Yeniden deneme limitleri**: `max_retries`, `failure_threshold`
- **A/B testi**: [src/utils/experiments.py](src/utils/experiments.py) tarafından yönetilir

## Sık Kullanılan Komutlar

### Geliştirme
```bash
# Sanal ortam kurulumu
python -m venv .venv
source .venv/Scripts/activate  # Windows
source .venv/bin/activate      # Linux/Mac

# Bağımlılıkları yükle
pip install -r requirements.txt

# API anahtarlarını yapılandır
cp .env.example .env
# .env dosyasını API anahtarlarınızla düzenleyin
```

### Pipeline'ı Çalıştırma
```bash
# Tek video üretimi
python main.py run

# Belirli bir klip URL'si ile üretim
python main.py run --clip-url https://youtu.be/VIDEO_ID

# Toplu üretim (5 video)
python main.py run --count 5

# Zamanlayıcıyı başlat (yapılandırılan saatte günlük çalışır)
python main.py schedule

# Yapılandırma ve bağımlılıkları test et
python main.py test
```

### Bakım
```bash
# Geçici dosyaları temizle
python main.py cleanup --temp

# Eski videoları temizle (son 10'u koru)
python main.py cleanup --old-videos --keep 10

# Analitik panosunu görüntüle
python main.py analytics

# Logları kontrol et
tail -f logs/pipeline.log
```

## Kritik Uygulama Detayları

### Yeniden Deneme ve Hata Yönetimi
Orkestratör [src/orchestrator.py](src/orchestrator.py:73) dosyasında akıllı yeniden deneme mantığı uygular:
1. **Deneme başına yeniden deneme**: Pipeline çalıştırması başına 3'e kadar deneme
2. **Klip kara listeye alma**: [FailureTracker](src/utils/failure_tracker.py) tekrarlanan hatalardan sonra klipleri kara listeye alır
3. **Otomatik klip değiştirme**: [RetryPolicy](src/policies/retry_policy.py) belirli hatalarda klip değişikliğini zorlar
4. **Adım seviyesinde izleme**: [RunRegistry](src/database/run_registry.py) hangi adımın başarısız olduğunu kaydeder

### Deduplikasyon Stratejisi
Üç katmanlı yaklaşım duplikasyon içeriği önler:
1. **Text Hash** (MD5): [TextDedupeStep](src/pipeline/steps.py) içinde hızlı kontrol
2. **Perceptual Hash** (dHash): [PerceptualHashStep](src/pipeline/steps.py) içinde görsel benzerlik
3. **Semantic Embeddings**: [SemanticDedupeStep](src/pipeline/steps.py) içinde OpenAI embeddings + cosine similarity (eşik: 0.85)

### TTS Yedekleme Zinciri
[src/modules/tts_provider.py](src/modules/tts_provider.py) dosyasında tanımlı:
1. **Edge-TTS** (Ücretsiz, hızlı, gerçekçi sesler)
2. **OpenAI TTS** (HD kalite, `tts-1-hd` model)
3. **TikTok TTS** (İkonik viral sesler)
4. **ElevenLabs** (Premium kalite, API anahtarı gerektirir)

Her sağlayıcı timeout + hata yönetimi içerir. Hata durumunda bir sonrakine geçer.

### OCR Kalite Kontrolü (Production-Ready v2.0)
[OCRProcessor](src/modules/ocr.py) hardcoded text/subtitles tespit eder ve yazısız segmentler bulur:

**Temel Özellikler:**
- **3 Çalışma Modu**: full (production), light (staging), off (development)
- **Tesseract OCR**: Multi-pass detection (full_fast + bottom_sub variants)
- **Environment Presets**: production/staging/development otomatik ayarları

**Gelişmiş Özellikler (v2.0 - 2026-02-13):**
- ✅ **Adaptive Interval** - Scene change detection ile otomatik interval ayarı (0.3s-0.8s)
- ✅ **Confidence Scoring** - TSV parsing ile düşük-güvenlik detections filtreleme (≥60%)
- ✅ **Temporal Filtering** - Ardışık frame kontrolü (false positive azaltma ~40%)
- ✅ **Multi-Language** - Turkish + English OCR desteği (`eng+tur`)
- ✅ **Enhanced Preprocessing** - Adaptive thresholding, noise reduction, contrast enhancement

**Production Ayarları (.env):**
```env
OCR_PRESET=production         # Environment preset (production/staging/development)
OCR_MODE=full                 # Full scan (0.5s interval)
OCR_SOFT_FAIL=false           # Hard fail if text detected
OCR_INTERVAL=0.50             # Frame sampling precision
OCR_MIN_SEGMENT=0.8           # Minimum clean segment duration

# Experimental Features (toggle individually)
OCR_USE_ADAPTIVE_INTERVAL=true      # Scene-aware scanning
OCR_USE_CONFIDENCE_SCORING=true     # Filter low-confidence detections
OCR_USE_TEMPORAL_FILTERING=true     # Consecutive frame requirement
OCR_USE_MULTI_LANGUAGE=true         # Turkish + English support
OCR_CONFIDENCE_THRESHOLD=60         # Minimum confidence (0-100)
```

**Performance:**
- Full mode: ~40-60s for 2min clip (high accuracy)
- Light mode: ~10-15s for 2min clip (fast, lower accuracy)
- Adaptive interval: 3x faster for static videos, 2x accuracy for action clips

**Detaylı Teknik Analiz:** [docs/OCR_TECHNICAL_ANALYSIS.md](docs/OCR_TECHNICAL_ANALYSIS.md)
**Risk Analizi:** [docs/OCR_RISK_ANALYSIS.md](docs/OCR_RISK_ANALYSIS.md)
**Benchmark Suite:** [tests/benchmark_ocr.py](tests/benchmark_ocr.py)

### Akıllı Kırpma ve Yüz Algılama
[VideoPipeline](src/modules/video.py) ve [SmartCropper](src/modules/smart_crop.py) akıllı kırpma uygular:
1. **OpenCV Haar Cascade** - Frontal yüz tespiti (CPU-friendly, tüm Python versiyonları)
2. **5 Aşamalı Sinyal Filtreleme** - Smooth pan hareketi (median, EMA, acceleration limiting)
3. **Merkez Kırpma** - Yüz algılanmadığında otomatik fallback

Yüzleri çerçevede tutarken dikey en-boy oranını (9:16) korur. Detaylı teknik analiz için bkz: [docs/FACE_TRACKING_TECHNICAL_ANALYSIS.md](docs/FACE_TRACKING_TECHNICAL_ANALYSIS.md)

### A/B Test Framework'ü
[ExperimentManager](src/utils/experiments.py) deneyleri yönetir:
- Varyant ataması (A/B/C dağılımları)
- Analitik DB'de metrik takibi
- Yapılandırma tabanlı deney tanımı

Örnek: `viral_hook_style` deneyi trivia üretiminde farklı açılış hook'larını test eder.

### Ses Miksajı
[AudioPipeline](src/modules/audio.py) profesyonel miksler oluşturur:
```
Seslendirme (volume: 1.3) → [sidechain] ← Müzik (volume: 0.35)
                             ↓
                     loudnorm (EBU R128)
                             ↓
                       Final master.wav
```

FFmpeg filtre zinciri seslendirmenin müziğin üzerinde her zaman duyulabilir olmasını sağlar.

## Dosya Organizasyonu

```
yt-automation/
├── config/              # Pydantic ayarlar + sabitler
├── src/
│   ├── modules/         # Temel özellik modülleri (tmdb, content, audio, vb.)
│   ├── pipeline/        # Adım tanımları + yürütücü + context
│   ├── policies/        # Yeniden deneme/seçim politikaları
│   ├── database/        # SQLite kayıt sistemleri
│   ├── utils/           # Paylaşılan yardımcılar (ffmpeg, dedupe, vb.)
│   ├── orchestrator.py  # Ana pipeline orkestratörü
│   └── scheduler.py     # Günlük otomasyon zamanlayıcı
├── data/                # Geçici işleme dosyaları
├── outputs/             # Final render edilmiş videolar
├── logs/                # Pipeline çalıştırma logları
├── tests/               # Pytest test paketi
├── main.py              # CLI giriş noktası (Typer)
└── ytotomasyon.json     # Eski n8n workflow (sadece referans)
```

## Ortam Gereksinimleri

### Sistem Bağımlılıkları
- **Python 3.10+** (3.8+ ile uyumlu)
- **FFmpeg** - Video/ses işleme (PATH'te olmalı)
- **yt-dlp** - YouTube klip indirme (PATH'te olmalı)
- **Tesseract** - OCR yedek (OCR_MODE=off ise opsiyonel)

### API Anahtarları (.env'de gerekli)
- **OPENAI_API_KEY** - GPT trivia üretimi + embeddings
- **DEEPGRAM_API_KEY** - Kelime seviyesinde transkripsiyon

### API Anahtarları (opsiyonel)
- **TMDB_API_KEY** - Film metadata'sı (yedek var)
- **ELEVENLABS_API_KEY** - Premium TTS (yedek var)
- **OCR_SPACE_API_KEY** - Bulut OCR (yedek var)
- **YOUTUBE_API_KEY** - Müzik arama (yedek var)
- **DISCORD_WEBHOOK_URL** - İzleme uyarıları

### Python Paketleri
[requirements.txt](requirements.txt) dosyasına bakın. Ana bağımlılıklar:
- `pydantic` / `pydantic-settings` - Yapılandırma yönetimi
- `loguru` - Yapılandırılmış loglama
- `typer` - CLI framework'ü
- `openai` - GPT + embeddings
- `deepgram-sdk` - Transkripsiyon
- `edge-tts` - Birincil TTS sağlayıcı
- `opencv-python` - Haar Cascade yüz algılama + video işleme
- `numpy` - Sinyal işleme ve array operasyonları

## Test ve Geliştirme

### Testleri Çalıştırma
```bash
# Tüm testleri çalıştır
pytest

# Kapsam raporuyla çalıştır
pytest --cov=src --cov-report=html

# Belirli test dosyasını çalıştır
pytest tests/test_content.py

# Belirli testi çalıştır
pytest tests/test_content.py::test_trivia_generation
```

### Yeni Pipeline Adımları Ekleme
1. [src/pipeline/steps.py](src/pipeline/steps.py) dosyasında adım sınıfı oluşturun:
```python
class MyNewStep(PipelineStep):
    name = "my_step"
    description = "Bir şey yapıyor"

    def __init__(self, orchestrator):
        self.orchestrator = orchestrator

    async def run(self, ctx: PipelineContext) -> dict:
        # Önceki adım verisine eriş
        data = ctx.require("previous_step_output")
        # İşi yap
        result = await self.orchestrator.my_module.process(data)
        # Context'e kaydet
        ctx.set("my_result", result)
        return {"key": "value"}  # Loglama için özet döndür
```

2. Doğru konumda `build_steps()` fonksiyonuna ekleyin

### Yeni TTS Sağlayıcıları Ekleme
[src/modules/tts_provider.py](src/modules/tts_provider.py) dosyasında arayüzü uygulayın:
```python
class MyTTSProvider:
    async def synthesize(self, text: str, output_path: Path, **kwargs) -> Path:
        # Uygulama
        return output_path
```

[AudioPipeline](src/modules/audio.py) içindeki yedekleme zincirine ekleyin.

## İzleme ve Uyarılar

[AlertManager](src/modules/monitoring.py) şunlar için Discord webhook'ları gönderir:
- **Başarı**: Video başarıyla render edildi (metadata içerir)
- **Kritik Hata**: Maksimum denemelerden sonra pipeline durduruldu
- **Uyarı**: Düşük performanslı işlem (örn. TTS yedek kullanıldı)

`.env` dosyasında `DISCORD_WEBHOOK_URL` ayarlayarak etkinleştirin.

## Sorun Giderme

### "FFmpeg not found"
FFmpeg'in kurulu ve PATH'te olduğundan emin olun:
```bash
ffmpeg -version
```

### "yt-dlp not found"
yt-dlp kurun:
```bash
pip install yt-dlp
# Veya sistem geneli: https://github.com/yt-dlp/yt-dlp#installation
```

### "OCR mode requires Tesseract"
Tesseract kurun veya `.env` dosyasında `OCR_MODE=off` ayarlayın:
```bash
# Ubuntu/Debian
sudo apt-get install tesseract-ocr

# macOS
brew install tesseract

# Windows
# Şuradan indirin: https://github.com/UB-Mannheim/tesseract/wiki
```

### "OpenAI API key missing"
`.env.example` dosyasını `.env` olarak kopyalayın ve API anahtarınızı ekleyin:
```env
OPENAI_API_KEY=sk-...
```

### Pipeline takıldı / yanıt vermiyor
Başarısız adım için logları kontrol edin:
```bash
tail -f logs/pipeline.log
```

Yaygın sebepler:
- FFmpeg subprocess timeout (ayarlarda artırın)
- OCR API rate limiti (light moda veya off'a geçin)
- Ağ sorunları (yt-dlp indirme hatası)

### "Duplicate content detected"
Deduplikasyon sistemi çalışıyor. Deneyin:
- Farklı bir kaynak belirtmek için `--clip-url` kullanın
- [config/settings.py](config/settings.py) dosyasında semantik benzerlik eşiğini ayarlayın
- Kayıt veritabanını temizleyin (geçmişi kaybeder): `rm automation_registry.db`

## Performans Optimizasyonu

### GPU Hızlandırma (Deneysel)
[config/settings.py](config/settings.py) dosyasında NVENC'i etkinleştirin:
```env
USE_GPU=true
GPU_ENCODER=h264_nvenc  # veya hevc_nvenc, h264_qsv
```

NVENC desteği olan NVIDIA GPU gerektirir.

### OCR Performansı
- 5 kat daha hızlı işlem için `OCR_MODE=light` kullanın
- OCR'yi tamamen atlamak için `OCR_MODE=off` kullanın (riskli)

### Paralel İşleme
Pipeline tasarım gereği sıralıdır (her adım bir öncekine bağlıdır). Toplu işleme için birden fazla örnek çalıştırın:
```bash
python main.py run --count 5
```

## Eski Referans

[ytotomasyon.json](ytotomasyon.json) orijinal n8n workflow'unu içerir. Bu sadece referans amaçlıdır ve mevcut Python implementasyonu tarafından kullanılmaz. Python pipeline tüm n8n node'larını geliştirilmiş hata yönetimi, yeniden deneme mantığı ve modülerlik ile yeniden implement eder.
