# Film Automation - Kurulum ve Baska PC'ye Tasima Rehberi

Bu dokuman, projeyi `.rar` ile baska bir bilgisayara tasidiginizda sifirdan calistirmak icin hazirlandi.

Hedef:
- Proje manuel calissin
- Otomatik calissin (Windows Task Scheduler)
- Her calisma arasi random `50-70 dakika` olsun

## 1. Gerekenler (Yeni PC)

Windows icin gerekli kurulumlar:

1. `Python 3.13.x` (onerilen: mevcut makine ile ayni major/minor)
2. `FFmpeg` (PATH'e ekli olmali)
3. (Opsiyonel ama genelde gerekli) `Git`
4. (TikTok/Instagram RPA icin) Modern browser + Playwright browser binaries

Not:
- Bu proje Windows'ta `cron` yerine `Task Scheduler` kullanir.
- TikTok RPA / bazi browser otomasyonlari icin kullanici oturumu acik olmali.

## 2. RAR Ile Tasirken Neleri Gonderelim?

### Gonder (onerilen)

1. Proje klasorunun tamami (`Film/`)
2. `.env`
3. `client_secret.json` (YouTube OAuth gerekiyorsa)
4. Token dosyalari (yeniden auth istemiyorsaniz)
5. Veritabani dosyalari (gecmisi korumak istiyorsaniz)

### Gonderme (onerilen)

1. `.venv/` (yeni PC'de yeniden kurmak daha saglikli)
2. `.pytest_cache/`, `.ruff_cache/`, `__pycache__/`
3. `outputs/` (buyuk olabilir)
4. `data/` icindeki gecici medya dosyalari (buyuk olabilir)
5. `logs/` (istege bagli)

## 3. Token / DB Tasima Karari (Onemli)

### A) Gecmisi ve tekrar korumasini TASIMAK istiyorsan (onerilen)

Su dosyalari da kopyala:
- `automation_registry.db` (duplicate/processed clip gecmisi)
- `analytics.db` (analytics gecmisi)
- `youtube_upload_token.json`
- `youtube_analytics_token.json`
- `token.json` (varsa kullandigin auth akisina gore)

Bu sayede:
- Ayni filmleri/klipleri tekrar cekme ihtimali azalir
- Eski upload/analytics gecmisi korunur

### B) Temiz baslangic istiyorsan

Bu dosyalari kopyalama. Yeni PC'de sifirdan olusur / yeniden auth gerekir.

## 4. Yeni PC'de Kurulum (Adim Adim)

Proje klasorunu ac:

```powershell
cd C:\Users\Windows\Desktop\Youtube\Film
```

### 4.1 Virtual environment olustur

```powershell
python -m venv .venv
```

### 4.2 Venv aktive et

```powershell
.venv\Scripts\Activate.ps1
```

Eger PowerShell execution policy hatasi verirse:

```powershell
Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
```

### 4.3 Python paketlerini kur

```powershell
pip install --upgrade pip
pip install -r requirements.txt
```

### 4.4 Playwright browser kur (RPA kullaniyorsan)

```powershell
python -m playwright install chromium
```

Not:
- TikTok/Instagram RPA icin genelde gerekli.

## 5. FFmpeg Kurulumu (Zorunlu)

### Kontrol

```powershell
ffmpeg -version
```

Calismiyorsa:

1. FFmpeg indir
2. `bin` klasorunu PATH'e ekle
3. Terminali kapatip tekrar ac

Tekrar kontrol:

```powershell
ffmpeg -version
```

## 6. .env Ayari

`.env` dosyani yeni PC'ye kopyala.

Minimum kritik anahtarlar (preflight script de bunlari kontrol eder):
- `OPENAI_API_KEY`
- `TMDB_API_KEY`
- `DEEPGRAM_API_KEY`

Sosyal medya uploadlari icin ilgili alanlarin da dolu oldugundan emin ol:
- YouTube OAuth / token dosyalari
- TikTok client / token ayarlari (kullanim sekline gore)
- Facebook/Instagram Graph API tokenlari

Not:
- Instagram Graph API upload'inda private/local URL (`192.168.x.x`, `172.x.x.x`) genelde calismaz.
- Public URL gereklidir (aksi halde container processing fail olabilir).

## 7. Preflight Kontrol (Onerilir)

Proje kokunde:

```powershell
.venv\Scripts\python.exe .\scripts\preflight_check.py --fix
```

Bu komut:
- eksik runtime dosyalarini placeholder olarak olusturabilir
- `ffmpeg` / `yt-dlp` kontrol eder
- `.env` icinde kritik key'leri kontrol eder

## 8. Ilk Manuel Test (Scheduler Kurmadan Once)

Tek video test:

```powershell
.venv\Scripts\python.exe .\main.py run --perf-profile cpu_strict
```

Sadece auth/test amacli komutlar (gerektikce):

```powershell
.venv\Scripts\python.exe .\main.py auth-youtube
.venv\Scripts\python.exe .\main.py auth-tiktok
.venv\Scripts\python.exe .\main.py refresh-instagram-token
```

Instagram RPA kullaniyorsan (opsiyonel):

```powershell
.venv\Scripts\python.exe .\main.py instagram-login
```

## 9. Otomatik Calisma (Windows Task Scheduler)

Bu repo icinde iki script var:

- `scripts\run_jitter_loop.ps1`
  - Pipeline'i sonsuz loop ile calistirir
  - Her calisma baslangici arasinda random `50-70 dk` bekler
  - Global mutex ile duplicate loop'u engeller

- `scripts\install_hourly_task.ps1`
  - Windows Task Scheduler'a bu loop'u kurar
  - `AtLogOn` trigger kullanir (RPA/browsers icin daha saglikli)

### 9.1 Task'i kur (random 50-70 dk)

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\install_hourly_task.ps1 -MinMinutes 50 -MaxMinutes 70 -Force
```

Default task adi:
- `FilmAutoRandom50to70`

### 9.2 Task'i hemen baslat (opsiyonel)

```powershell
Start-ScheduledTask -TaskName "FilmAutoRandom50to70"
```

### 9.3 Durum kontrol

```powershell
Get-ScheduledTask -TaskName "FilmAutoRandom50to70"
Get-Content .\logs\scheduler_runner.log -Tail 100
```

### 9.4 Task'i durdur

```powershell
Stop-ScheduledTask -TaskName "FilmAutoRandom50to70"
```

Not:
- Bu task bir loop baslatir; interval'i Task Scheduler degil loop scripti yonetir.
- TikTok RPA kullaniliyorsa kullanici oturumu acik olmali.

## 10. Baska PC'de Calismasi Icin Kritik Noktalar

1. `Start in / Working Directory` dogru olmali
2. `FFmpeg` PATH'te olmali
3. `.env` ve token dosyalari dogru olmali
4. Browser automation kullaniliyorsa:
   - oturum acik olmali
   - Playwright browser kurulu olmali
5. Ayni anda birden fazla `main.py run` acilmamali
   - Scheduler task ayarinda `IgnoreNew`
   - Loop scriptte mutex var

## 11. Hata Giderme (Kisa)

### Sorun: `ffmpeg not found`

Sebep:
- FFmpeg PATH'te degil

Cozum:
- FFmpeg `bin` klasorunu PATH'e ekle
- PowerShell'i yeniden ac

### Sorun: YouTube upload auth/token hatasi

Cozum:
- `client_secret.json` var mi kontrol et
- `python main.py auth-youtube` ile yeniden auth yap

### Sorun: TikTok / Instagram RPA calismiyor

Cozum:
- Kullanici oturumu acik mi?
- `python -m playwright install chromium` calisti mi?
- Anti-bot / login expired olabilir, tekrar login yap

### Sorun: Instagram Graph API upload fail (container processing / 2207076 vb.)

Sebep (cok yaygin):
- Instagram'a verilen video URL public degil (local IP / local server)

Cozum:
- Public URL sagla (S3 / Cloudinary / public host)
- Veya Instagram RPA moduna gec

### Sorun: Ayni anda 2 pipeline calisiyor

Kontrol:

```powershell
Get-CimInstance Win32_Process | Where-Object { $_.Name -eq 'python.exe' } | Select-Object ProcessId,CommandLine
```

## 12. Hızlı Kurulum Ozeti (Kopyala-Calistir)

```powershell
cd C:\Users\Windows\Desktop\Youtube\Film
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install --upgrade pip
pip install -r requirements.txt
python -m playwright install chromium
.venv\Scripts\python.exe .\scripts\preflight_check.py --fix
.venv\Scripts\python.exe .\main.py run --perf-profile cpu_strict
powershell -ExecutionPolicy Bypass -File .\scripts\install_hourly_task.ps1 -MinMinutes 50 -MaxMinutes 70 -Force
Start-ScheduledTask -TaskName "FilmAutoRandom50to70"
```

## 13. Taşıma Sonrasi Tavsiye

Ilk 1-2 run'i manuel veya log acik sekilde takip et:

```powershell
Get-Content .\logs\scheduler_runner.log -Wait
```

Boylece:
- auth
- ffmpeg
- upload
- scheduler
problemlerini erken yakalarsin.

