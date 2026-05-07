"""
TikTok RPA Uploader — Playwright Browser Automation

API yerine tarayıcı otomasyonu kullanır.
- Persistent browser profile ile oturum kalıcılığı (bir kez giriş, sonrası otomatik)
- TikTok Studio web arayüzü üzerinden video yükleme
- Caption + hashtag enjeksiyonu
- Cookie backup/restore ile session dayanıklılığı
- Retry mekanizması

Kullanım:
  1. İlk çalıştırmada: python main.py tiktok-login
     (Tarayıcı açılır, manuel giriş yaparsınız, profil kaydedilir)
  2. Sonraki çalıştırmalarda: otomatik persistent session ile giriş yapılır.
"""

import asyncio
import json
import os
import time
from pathlib import Path
from typing import Dict, List, Optional

from loguru import logger

# Sistemdeki Chrome yolları (bot tespitini atlatmak için tercih edilir)
_CHROME_PATHS = [
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    os.path.expanduser(r"~\AppData\Local\Google\Chrome\Application\chrome.exe"),
    "/usr/bin/google-chrome",
    "/usr/bin/chromium-browser",
]


def _find_chrome():
    for p in _CHROME_PATHS:
        if Path(p).exists():
            return p
    return None

# playwright_stealth opsiyonel — kurulu değilse stealth atlanır
try:
    from playwright_stealth import Stealth as _Stealth
    _STEALTH_AVAILABLE = True
except ImportError:
    _Stealth = None
    _STEALTH_AVAILABLE = False
    logger.debug("playwright_stealth kurulu değil; stealth modu devre dışı (isteğe bağlı paket)")


COOKIE_FILE = Path("config/tiktok_cookies.json")

# URL'ler (TikTok sık sık değiştiriyor, öncelik sırasıyla denenecek)
UPLOAD_URLS = [
    "https://www.tiktok.com/tiktokstudio/upload",
    "https://www.tiktok.com/creator-center/upload",
    "https://www.tiktok.com/upload/",
]

# Session sona erdiğinde görülebilecek URL parçaları
LOGIN_URL_PATTERNS = [
    "/login",
    "/auth",
    "passport.tiktok.com",
    "accounts.tiktok.com",
    "sso.tiktok.com",
]


class TikTokRPAUploader:
    """
    Playwright tabanlı TikTok video yükleyici.
    TikTok Studio web arayüzünü kullanarak video yükler.
    """

    LOGIN_URL = "https://www.tiktok.com/login"

    # Chrome 131 user-agent
    USER_AGENT = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    )

    def __init__(self, headless: bool = True):
        self.headless = headless
        self.user_data_dir = Path("config/tiktok_profile")
        self.cookie_file = COOKIE_FILE  # test_rpa_manual.py uyumluluğu için
        self.user_data_dir.parent.mkdir(parents=True, exist_ok=True)

    # ─────────────────────────────────────────────────────────────
    # PUBLIC API
    # ─────────────────────────────────────────────────────────────

    async def login_interactive(self) -> bool:
        """
        Tarayıcıyı görünür modda açar, kullanıcının manuel giriş yapmasını bekler.
        Oturum kalıcı (persistent) olarak klasöre kaydedilir.
        Ardından cookies JSON olarak da yedeklenir.
        """
        from playwright.async_api import async_playwright

        logger.info("TikTok RPA: Kalıcı tarayıcı açılıyor (görünür mod)...")

        chrome_exe = _find_chrome()
        if chrome_exe:
            logger.info(f"TikTok RPA: Gerçek Chrome kullanılıyor: {chrome_exe}")
        else:
            logger.warning("TikTok RPA: Chrome bulunamadı, Playwright Chromium kullanılıyor (QR sorun olabilir).")

        async with async_playwright() as p:
            launch_kwargs = dict(
                user_data_dir=str(self.user_data_dir),
                headless=False,
                args=["--start-maximized", "--no-first-run", "--no-default-browser-check"],
                viewport=None,
                locale="en-US",
                timezone_id="America/New_York",
            )
            if chrome_exe:
                launch_kwargs["executable_path"] = chrome_exe
            else:
                launch_kwargs["user_agent"] = self.USER_AGENT
                launch_kwargs["args"] += ["--disable-blink-features=AutomationControlled"]

            browser_context = await p.chromium.launch_persistent_context(**launch_kwargs)

            page = await browser_context.new_page()
            await self._apply_stealth(page)
            await page.goto(self.LOGIN_URL, wait_until="domcontentloaded")

            # Pencereyi öne getir
            await page.bring_to_front()

            logger.info("=" * 60)
            logger.info("TikTok giriş sayfası açıldı.")
            logger.info("Giriş yaptıktan sonra bu terminale gelin ve Enter'a basın.")
            logger.info("=" * 60)

            # Windows PowerShell + asyncio uyumluluğu için run_in_executor kullan
            loop = asyncio.get_event_loop()
            await loop.run_in_executor(
                None,
                lambda: input(">>> Giriş tamamlandı mı? Enter'a basın: ")
            )

            # Cookie yedekleme
            await self._backup_cookies(browser_context)

            logger.success(f"TikTok profili kaydedildi: {self.user_data_dir}")
            await browser_context.close()

        return True

    async def upload(
        self,
        video_path: Path,
        caption: str,
        tags: List[str],
        max_retries: int = 3,
    ) -> Dict[str, str]:
        """Video yükle."""
        if not video_path.exists():
            return {"status": "failed", "error": f"Video dosyası bulunamadı: {video_path}"}

        if not self.user_data_dir.exists():
            return {
                "status": "failed",
                "error": (
                    "TikTok profil klasörü bulunamadı. Önce giriş yapın:\n"
                    "  python main.py tiktok-login"
                ),
            }

        for attempt in range(1, max_retries + 1):
            try:
                logger.info(f"TikTok RPA: Yükleme denemesi {attempt}/{max_retries}...")
                result = await self._do_upload(video_path, caption, tags)
                return result
            except Exception as e:
                logger.warning(f"TikTok RPA: Deneme {attempt} başarısız: {e}")
                if attempt < max_retries:
                    await asyncio.sleep(5 * attempt)

        return {"status": "failed", "error": "Tüm denemeler başarısız oldu."}

    # ─────────────────────────────────────────────────────────────
    # INTERNAL
    # ─────────────────────────────────────────────────────────────

    async def _do_upload(
        self,
        video_path: Path,
        caption: str,
        tags: List[str],
    ) -> Dict[str, str]:
        """Tek bir yükleme denemesi (Persistent Context ile)."""
        from playwright.async_api import async_playwright, TimeoutError as PWTimeout

        async with async_playwright() as p:
            launch_args = [
                "--no-sandbox",
                "--disable-blink-features=AutomationControlled",
                "--disable-dev-shm-usage",
                "--disable-infobars",
            ]
            if self.headless:
                launch_args.append("--disable-gpu")

            browser_context = await p.chromium.launch_persistent_context(
                user_data_dir=str(self.user_data_dir),
                headless=self.headless,
                args=launch_args,
                viewport={"width": 1280, "height": 900},
                user_agent=self.USER_AGENT,
                locale="en-US",
                timezone_id="America/New_York",
            )

            pages = browser_context.pages
            page = pages[0] if pages else await browser_context.new_page()

            await self._apply_stealth(page)
            await page.add_init_script(
                "Object.defineProperty(navigator, 'webdriver', {get: () => undefined});"
            )

            try:
                # 1. Upload sayfasına git (birden fazla URL dene)
                upload_page_loaded = await self._navigate_to_upload(page)
                if not upload_page_loaded:
                    raise RuntimeError("Hiçbir TikTok upload URL'i yüklenemedi.")

                await asyncio.sleep(3)

                # 2. Session kontrolü — giriş yapılmış mı?
                if self._is_login_page(page.url):
                    # Cookie JSON varsa restore etmeyi dene
                    restored = await self._try_restore_cookies(browser_context, page)
                    if not restored:
                        logger.error(
                            "TikTok RPA: Oturum süresi dolmuş. "
                            "'python main.py tiktok-login' çalıştırın."
                        )
                        await browser_context.close()
                        return {
                            "status": "failed",
                            "error": "Oturum süresi dolmuş. 'python main.py tiktok-login' çalıştırın.",
                        }

                # 3. iframe veya ana frame'de upload alanını bul
                logger.info("TikTok RPA: Upload alanı bekleniyor...")
                frame = await self._resolve_frame(page)

                # 4. Dosya yükle
                logger.info(f"TikTok RPA: Video seçiliyor: {video_path.name}")
                file_input = await self._find_file_input(page, frame)
                await file_input.set_input_files(str(video_path.absolute()))
                logger.success("TikTok RPA: Video dosyası seçildi, yükleniyor...")

                # 5. Yükleme + işleme tamamlanana kadar bekle
                await self._wait_for_upload_complete(page, frame)

                # 6. Caption yaz
                full_caption = self._build_caption(caption, tags)
                logger.info(f"TikTok RPA: Caption yazılıyor ({len(full_caption)} karakter)...")
                await self._fill_caption(page, frame, full_caption)

                # 7. Post butonuna bas
                logger.info("TikTok RPA: Post butonu aranıyor...")
                await self._click_post(page, frame)

                # 8. Başarı
                await asyncio.sleep(3)
                success_url = page.url
                logger.success(f"TikTok RPA: Video yüklendi! URL: {success_url}")

                # Cookie'leri güncelle
                await self._backup_cookies(browser_context)

                await browser_context.close()
                return {"status": "success", "url": success_url}

            except PWTimeout as e:
                logger.error(f"TikTok RPA: Timeout hatası: {e}")
                await self._save_error_screenshot(page)
                await browser_context.close()
                raise
            except Exception as e:
                logger.error(f"TikTok RPA: Genel hata: {e}")
                await self._save_error_screenshot(page)
                await browser_context.close()
                raise

    async def _navigate_to_upload(self, page) -> bool:
        """Upload URL'lerini sırayla dener, ilk çalışanda durur."""
        from playwright.async_api import TimeoutError as PWTimeout

        for url in UPLOAD_URLS:
            try:
                logger.info(f"TikTok RPA: Upload sayfasına gidiliyor: {url}")
                await page.goto(url, wait_until="domcontentloaded", timeout=30000)
                await asyncio.sleep(2)
                # 403/404 gibi hata sayfası değilse başarılı say
                current = page.url
                if "tiktok.com" in current:
                    logger.info(f"TikTok RPA: Sayfa yüklendi → {current}")
                    return True
            except PWTimeout:
                logger.warning(f"TikTok RPA: {url} → timeout, sonraki URL deneniyor")
            except Exception as e:
                logger.warning(f"TikTok RPA: {url} → hata: {e}")

        return False

    def _is_login_page(self, url: str) -> bool:
        """URL'nin login/auth sayfasına işaret edip etmediğini kontrol et."""
        url_lower = url.lower()
        return any(pat in url_lower for pat in LOGIN_URL_PATTERNS)

    async def _resolve_frame(self, page):
        """
        Upload alanını içeren frame'i döndürür.
        Önce iframe arar, bulamazsa ana frame'i kullanır.
        """
        try:
            await page.wait_for_selector("iframe", timeout=10000)
            for f in page.frames:
                url_lower = f.url.lower()
                if any(k in url_lower for k in ["upload", "creator", "studio"]):
                    return f
        except Exception:
            pass

        return page.main_frame

    async def _find_file_input(self, page, frame):
        """Dosya input elementini bul."""
        from playwright.async_api import TimeoutError as PWTimeout

        selectors = [
            "input[type='file']",
            "input[accept*='video']",
            "input[accept*='mp4']",
            "input[accept='video/*,.mp4']",
            "input[accept='video/*']",
        ]

        for target in [frame, page]:
            for sel in selectors:
                try:
                    el = await target.wait_for_selector(sel, timeout=5000, state="attached")
                    if el:
                        return el
                except PWTimeout:
                    pass

        raise RuntimeError("Dosya input elementi bulunamadı. TikTok arayüzü değişmiş olabilir.")

    async def _wait_for_upload_complete(self, page, frame, timeout: int = 180):
        """Video yükleme ve işleme tamamlanana kadar bekle."""
        logger.info("TikTok RPA: Video işleniyor (max 3 dakika)...")

        # İlk yükleme başlayacağı için kısa bekle
        await asyncio.sleep(3)

        progress_selectors = [
            "[class*='upload-progress']",
            "[class*='uploading']",
            "[class*='loading']",
            "[class*='processing']",
            "[class*='process']",
        ]

        deadline = time.time() + timeout
        while time.time() < deadline:
            found_progress = False
            for sel in progress_selectors:
                for target in [frame, page]:
                    try:
                        el = await target.query_selector(sel)
                        if el and await el.is_visible():
                            found_progress = True
                            break
                    except Exception:
                        pass
                if found_progress:
                    break

            if not found_progress:
                if await self._is_caption_ready(frame) or await self._is_caption_ready(page):
                    logger.success("TikTok RPA: Video işleme tamamlandı.")
                    return

            await asyncio.sleep(2)

        logger.warning("TikTok RPA: Yükleme timeout'u aşıldı, devam ediliyor...")

    async def _is_caption_ready(self, target) -> bool:
        """Caption alanının görünür ve yazılabilir olup olmadığını kontrol et."""
        selectors = [
            # TikTok Studio
            "div[contenteditable='true']",
            "div[class*='DraftEditor']",
            "div[class*='caption']",
            # Genel
            "[data-text='true']",
            ".public-DraftEditor-content",
        ]
        for sel in selectors:
            try:
                el = await target.query_selector(sel)
                if el and await el.is_visible():
                    return True
            except Exception:
                pass
        return False

    async def _fill_caption(self, page, frame, caption: str):
        """Caption alanını bul ve doldur."""
        from playwright.async_api import TimeoutError as PWTimeout

        selectors = [
            "div[contenteditable='true']",
            "[data-text='true']",
            ".public-DraftEditor-content",
            "div[class*='DraftEditor-content']",
            "div[class*='caption-input']",
            "div[class*='editor']",
        ]

        for sel in selectors:
            for target in [frame, page]:
                try:
                    el = await target.wait_for_selector(sel, timeout=5000, state="visible")
                    if el:
                        await el.click()
                        await asyncio.sleep(0.3)
                        # Mevcut içeriği temizle
                        await el.press("Control+a")
                        await asyncio.sleep(0.2)
                        await el.press("Delete")
                        await asyncio.sleep(0.2)
                        await el.type(caption, delay=20)
                        logger.success("TikTok RPA: Caption yazıldı.")
                        return
                except PWTimeout:
                    continue
                except Exception as e:
                    logger.debug(f"Caption selector '{sel}' başarısız: {e}")
                    continue

        logger.warning("TikTok RPA: Caption alanı bulunamadı, atlanıyor.")

    async def _click_post(self, page, frame):
        """
        Post/Yayınla butonunu bul ve tıkla.

        Strateji:
        1. Sayfadaki TÜM button/div[role=button] elemanlarını tara
        2. 'exit / discard / cancel / draft / çıkış' içerenleri ATLA
        3. 'post / publish / yayınla' içereni doğrula, tıkla
        4. Tıklamadan önce screenshot kaydet (debug)
        """
        from playwright.async_api import TimeoutError as PWTimeout

        # Kesinlikle tıklanmaması gereken kelimeler (küçük harf)
        BLACKLIST = {
            "exit", "discard", "cancel", "draft", "delete",
            "remove", "close", "çıkış", "iptal", "taslak", "sil",
        }

        # Bu kelimeleri içeren buton = Post butonu (küçük harf)
        WHITELIST = {
            "post", "publish", "yayınla", "yayinla", "gönder", "gonder",
        }

        # debug screenshot
        await self._save_debug_screenshot(page, "before_post_click")

        # Önce data-e2e ile kesin seçici dene (en güvenilir)
        for target in [frame, page]:
            try:
                btn = await target.wait_for_selector(
                    "button[data-e2e='post-button']", timeout=3000, state="visible"
                )
                if btn:
                    text = (await btn.inner_text()).strip().lower()
                    logger.info(f"TikTok RPA: data-e2e post-button bulundu: '{text}'")
                    await btn.click()
                    logger.success(f"TikTok RPA: Post butonuna tıklandı (data-e2e): '{text}'")
                    await asyncio.sleep(5)
                    return
            except PWTimeout:
                pass

        # DOM taraması: tüm butonları al, whitelist/blacklist uygula
        for target in [frame, page]:
            try:
                buttons = await target.query_selector_all(
                    "button, div[role='button'], a[role='button']"
                )
                for btn in buttons:
                    try:
                        if not await btn.is_visible():
                            continue
                        text = (await btn.inner_text()).strip().lower()
                        if not text:
                            continue

                        # Blacklist kontrolü — bu butonu ATLA
                        if any(bad in text for bad in BLACKLIST):
                            logger.debug(f"TikTok RPA: Buton atlandı (blacklist): '{text}'")
                            continue

                        # Whitelist kontrolü — bu butonu TIKLA
                        if any(good in text for good in WHITELIST):
                            logger.info(f"TikTok RPA: Post butonu bulundu: '{text}'")
                            await btn.click()
                            logger.success(f"TikTok RPA: Post butonuna tıklandı: '{text}'")
                            await asyncio.sleep(5)
                            return
                    except Exception:
                        continue
            except Exception:
                continue

        # Son çare: sayfa snapshot'ı logla
        try:
            all_btns = await page.query_selector_all("button, div[role='button']")
            texts = []
            for b in all_btns:
                try:
                    t = (await b.inner_text()).strip()
                    if t:
                        texts.append(t)
                except Exception:
                    pass
            logger.error(f"TikTok RPA: Sayfadaki butonlar: {texts}")
        except Exception:
            pass

        raise RuntimeError(
            "Post butonu bulunamadı. "
            "outputs/tiktok_debug_before_post_click.png dosyasına bakın."
        )

    async def _save_debug_screenshot(self, page, name: str = "debug"):
        """Debug amaçlı screenshot kaydet."""
        try:
            path = Path(f"outputs/tiktok_{name}.png")
            path.parent.mkdir(exist_ok=True)
            await page.screenshot(path=str(path))
            logger.info(f"TikTok RPA: Debug screenshot → {path}")
        except Exception:
            pass

    async def _backup_cookies(self, browser_context):
        """Cookies'i JSON dosyasına yedekle (session restore için)."""
        try:
            cookies = await browser_context.cookies()
            tiktok_cookies = [c for c in cookies if "tiktok.com" in c.get("domain", "")]
            COOKIE_FILE.parent.mkdir(parents=True, exist_ok=True)
            with open(COOKIE_FILE, "w", encoding="utf-8") as f:
                json.dump(tiktok_cookies, f, indent=2)
            logger.debug(f"TikTok RPA: {len(tiktok_cookies)} cookie yedeklendi → {COOKIE_FILE}")
        except Exception as e:
            logger.debug(f"TikTok RPA: Cookie yedekleme başarısız (kritik değil): {e}")

    async def _try_restore_cookies(self, browser_context, page) -> bool:
        """
        Cookie JSON dosyasından session'ı restore etmeyi dene.
        Başarılıysa True, değilse False döner.
        """
        if not COOKIE_FILE.exists():
            return False

        try:
            with open(COOKIE_FILE, "r", encoding="utf-8") as f:
                cookies = json.load(f)

            if not cookies:
                return False

            await browser_context.add_cookies(cookies)
            logger.info("TikTok RPA: Cookie'ler restore edildi, sayfa yenileniyor...")

            # Upload sayfasına tekrar git
            loaded = await self._navigate_to_upload(page)
            if not loaded:
                return False

            await asyncio.sleep(3)

            # Hâlâ login sayfasındaysak restore başarısız
            if self._is_login_page(page.url):
                logger.warning(f"TikTok RPA: Cookie restore sonrası hâlâ login/auth sayfasında (URL: {page.url}).")
                logger.debug(f"TikTok RPA: Mevcut cookie sayısı: {len(await browser_context.cookies())}")
                return False

            logger.success("TikTok RPA: Cookie restore başarılı, oturum aktif.")
            return True

        except Exception as e:
            logger.warning(f"TikTok RPA: Cookie restore başarısız: {e}")
            return False

    async def _apply_stealth(self, page):
        """Stealth uygula (playwright_stealth kuruluysa)."""
        if _STEALTH_AVAILABLE and _Stealth is not None:
            try:
                await _Stealth().apply_stealth_async(page)
            except Exception as e:
                logger.debug(f"TikTok RPA: Stealth uygulama başarısız: {e}")

    async def _save_error_screenshot(self, page):
        """Hata durumunda ekran görüntüsü kaydet."""
        try:
            ss_path = Path("outputs/tiktok_rpa_error.png")
            ss_path.parent.mkdir(exist_ok=True)
            await page.screenshot(path=str(ss_path))
            logger.info(f"TikTok RPA: Hata ekran görüntüsü → {ss_path}")
        except Exception:
            pass

    @staticmethod
    def _build_caption(caption: str, tags: List[str]) -> str:
        """Caption + hashtag birleştir (TikTok limiti: 2200 karakter)."""
        hashtags = " ".join(
            f"#{tag.strip().lstrip('#').replace(' ', '')}"
            for tag in tags
            if tag.strip()
        )
        full = f"{caption}\n\n{hashtags}" if hashtags else caption
        return full[:2200]
