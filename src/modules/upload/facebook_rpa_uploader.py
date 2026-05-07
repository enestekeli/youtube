"""
Facebook Page RPA Uploader — Playwright Browser Automation

Facebook Graph API yerine tarayıcı otomasyonu kullanır.
- Kişisel hesapla giriş yapılır, ardından Sayfa'ya (Page) geçilir
- Facebook Sayfa'sına Reels/Video olarak yükleme yapılır
- Cookies ile oturum kalıcılığı (bir kez giriş, sonrası otomatik)
- Caption + hashtag enjeksiyonu
- Retry mekanizması

ÖNEMLI: Facebook Sayfa ID'sini .env dosyasına ekleyin:
  FACEBOOK_PAGE_ID=your_page_id_or_username
  (örn: FACEBOOK_PAGE_ID=mymoviepage veya FACEBOOK_PAGE_ID=123456789)

Kullanım:
  1. İlk çalıştırmada: python main.py facebook-login
     (Tarayıcı açılır, kişisel hesabınızla giriş yaparsınız, cookies kaydedilir)
  2. Sonraki çalıştırmalarda: otomatik cookie ile giriş yapılır.
"""

import asyncio
import json
import time
from pathlib import Path
from typing import Dict, List, Optional

from loguru import logger
from config.settings import settings


COOKIE_FILE = Path("config/facebook_cookies.json")

# Chrome 131 user-agent (2026 compatible)
_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)


class FacebookRPAUploader:
    """
    Playwright tabanlı Facebook Sayfa video yükleyici.
    Kişisel hesapla giriş yapıp Sayfa bağlamına geçerek video yükler.
    """

    LOGIN_URL = "https://www.facebook.com/login"
    HOME_URL = "https://www.facebook.com/"

    def __init__(self, headless: bool = True, page_id: Optional[str] = None):
        """
        Args:
            headless: True = görünmez tarayıcı (production)
                      False = görünür tarayıcı (debug/login)
            page_id: Facebook Sayfa ID veya kullanıcı adı.
                     Verilmezse settings.facebook_page_id kullanılır.
        """
        self.headless = headless
        self.page_id = page_id or getattr(settings, "facebook_page_id", "")
        self.cookie_file = COOKIE_FILE
        self.cookie_file.parent.mkdir(parents=True, exist_ok=True)

    # ─────────────────────────────────────────────────────────────
    # PUBLIC API
    # ─────────────────────────────────────────────────────────────

    async def login_interactive(self) -> bool:
        """
        Tarayıcıyı görünür modda açar, kullanıcının manuel giriş yapmasını bekler.
        Giriş başarılı olunca cookies kaydedilir.
        """
        from playwright.async_api import async_playwright

        logger.info("Facebook RPA: Tarayıcı açılıyor (görünür mod)...")
        logger.info("Lütfen Facebook'a KİŞİSEL hesabınızla giriş yapın.")
        logger.info("Giriş tamamlandıktan sonra terminale dönüp Enter'a basın.")

        async with async_playwright() as p:
            browser = await p.chromium.launch(
                headless=False,
                args=["--start-maximized"],
            )
            context = await browser.new_context(
                viewport={"width": 1280, "height": 800},
                user_agent=_USER_AGENT,
                locale="en-US",
                timezone_id="America/New_York",
            )
            page = await context.new_page()
            await page.goto(self.LOGIN_URL, wait_until="domcontentloaded")

            logger.info("Giriş yapın ve bu terminale dönüp Enter'a basın...")
            input(">>> Giriş tamamlandı mı? [Enter]")

            cookies = await context.cookies()
            self._save_cookies(cookies)
            logger.success(
                f"Facebook cookies kaydedildi: {self.cookie_file} ({len(cookies)} cookie)"
            )
            await browser.close()
        return True

    async def upload(
        self,
        video_path: Path,
        caption: str,
        tags: List[str],
        max_retries: int = 3,
    ) -> Dict[str, str]:
        """
        Facebook Sayfasına video yükle (Reels olarak).

        Args:
            video_path: Yüklenecek video dosyası
            caption: Video açıklaması
            tags: Hashtag listesi (# olmadan)
            max_retries: Hata durumunda kaç kez tekrar dene

        Returns:
            {"status": "success", "url": "..."} veya {"status": "failed", "error": "..."}
        """
        if not video_path.exists():
            return {"status": "failed", "error": f"Video dosyası bulunamadı: {video_path}"}

        if not self.cookie_file.exists():
            return {
                "status": "failed",
                "error": (
                    "Facebook cookie bulunamadı. Önce giriş yapın:\n"
                    "  python main.py facebook-login"
                ),
            }

        if not self.page_id:
            return {
                "status": "failed",
                "error": (
                    "Facebook Sayfa ID'si tanımlanmamış.\n"
                    ".env dosyasına ekleyin: FACEBOOK_PAGE_ID=sayfanizin_id_veya_kullanici_adi"
                ),
            }

        for attempt in range(1, max_retries + 1):
            try:
                logger.info(f"Facebook RPA: Yükleme denemesi {attempt}/{max_retries}...")
                result = await self._do_upload(video_path, caption, tags)
                return result
            except Exception as e:
                logger.warning(f"Facebook RPA: Deneme {attempt} başarısız: {e}")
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
        """Tek bir yükleme denemesi."""
        from playwright.async_api import async_playwright, TimeoutError as PWTimeout

        async with async_playwright() as p:
            launch_args = [
                "--no-sandbox",
                "--disable-blink-features=AutomationControlled",
                "--disable-dev-shm-usage",
            ]
            if self.headless:
                launch_args.append("--disable-gpu")

            browser = await p.chromium.launch(
                headless=self.headless,
                args=launch_args,
            )

            context = await browser.new_context(
                viewport={"width": 1280, "height": 900},
                user_agent=_USER_AGENT,
                locale="en-US",
                timezone_id="America/New_York",
            )

            # Cookie yükle
            cookies = self._load_cookies()
            if cookies:
                await context.add_cookies(cookies)
                logger.debug(f"Facebook RPA: {len(cookies)} cookie yüklendi")

            page = await context.new_page()

            # Bot tespitini engelle
            await page.add_init_script("""
                Object.defineProperty(navigator, 'webdriver', {get: () => undefined});
                Object.defineProperty(navigator, 'plugins', {get: () => [1, 2, 3]});
                window.chrome = { runtime: {} };
            """)

            try:
                # 1. Facebook ana sayfasına git ve giriş kontrolü yap
                logger.info("Facebook RPA: Facebook'a gidiliyor...")
                await page.goto("https://www.facebook.com/", wait_until="domcontentloaded", timeout=60000)
                await asyncio.sleep(3)

                # 2. Giriş kontrolü
                if "login" in page.url.lower():
                    logger.error("Facebook RPA: Oturum süresi dolmuş. Yeniden giriş gerekiyor.")
                    await browser.close()
                    return {
                        "status": "failed",
                        "error": "Oturum süresi dolmuş. 'python main.py facebook-login' çalıştırın.",
                    }

                # 3. Sayfa'ya git ve video/reel yükleme butonunu bul
                logger.info("Facebook RPA: Sayfa ana sayfasından yükleme alanı aranıyor...")
                await self._navigate_to_page_upload(page)

                # 4. Dosya input'unu bul ve video yükle
                logger.info(f"Facebook RPA: Video dosyası seçiliyor: {video_path.name}")
                await self._select_video_file(page, str(video_path.absolute()))
                logger.success("Facebook RPA: Video dosyası seçildi, yükleniyor...")

                # 5. Video işlenmesini bekle
                await self._wait_for_processing(page)

                full_caption = self._build_caption(caption, tags)

                # 6. İlk ekranda başlık alanını doldur (Reels başlığı)
                logger.info(f"Facebook RPA: İlk ekran — başlık alanı dolduruluyor...")
                await self._fill_caption(page, full_caption)
                await asyncio.sleep(1)

                # 7. Yayınla butonuna bas (İleri adımlarını otomatik geçer)
                # İleri tıklandıktan sonra açılan description ekranını da doldurur
                logger.info("Facebook RPA: İleri/Paylaş butonları aranıyor...")
                await self._click_publish(page, full_caption)

                # 8. Başarı kontrolü + video URL/ID çıkar
                video_url, video_id = await self._extract_video_url(page)
                logger.success(f"Facebook RPA: Video yüklendi! URL: {video_url}")

                # Yeni cookies kaydet
                new_cookies = await context.cookies()
                self._save_cookies(new_cookies)

                await browser.close()
                return {"status": "success", "url": video_url, "video_id": video_id}

            except PWTimeout as e:
                logger.error(f"Facebook RPA: Timeout hatası: {e}")
                try:
                    ss_path = Path("outputs/facebook_rpa_error.png")
                    await page.screenshot(path=str(ss_path))
                    logger.info(f"Facebook RPA: Hata ekran görüntüsü: {ss_path}")
                except Exception:
                    pass
                await browser.close()
                raise
            except Exception as e:
                logger.error(f"Facebook RPA: Genel hata: {e}")
                try:
                    ss_path = Path("outputs/facebook_rpa_error.png")
                    await page.screenshot(path=str(ss_path))
                    logger.info(f"Facebook RPA: Hata ekran görüntüsü: {ss_path}")
                except Exception:
                    pass
                await browser.close()
                raise

    async def _clear_popups(self, page):
        """Kapanabilir popup'ları (NUX, eğitimler vb.) kapatmaya çalışır."""
        popups = [
            "div[aria-label='Kapat']",
            "div[aria-label='Close']",
            "div[aria-label='Not now']",
            "div[aria-label='Şimdi değil']",
            "div[role='button']:has-text('Kapat')",
            "div[role='button']:has-text('Close')",
            "div[aria-label='Kapat' i]",
            "i.x1i10hfl.x1qhbt97" # Genelde çarpı butonları
        ]
        for sel in popups:
            try:
                btn = await page.query_selector(sel)
                if btn and await btn.is_visible():
                    await btn.click()
                    logger.debug(f"Facebook RPA: Popup kapatıldı: {sel}")
                    await asyncio.sleep(1)
            except Exception:
                continue

    async def _handle_profile_switch(self, page) -> bool:
        """
        Profil geçiş popup'unu tespit edip geçer.

        Strateji (Güncellenmiş — 2026-02):
          Facebook sayfa ziyaret edildiğinde iki tür geçiş butonu çıkabiliyor:
          1. Modal dialog: "Profili değiştir" başlığı, içinde "Geçiş Yap" butonu
          2. Sayfa içi bildirim: alt-sol'da "Geçiş Yap" veya
             ana content'te "Şimdi Geçiş Yap" butonu

          Doğru sıra: Önce modal dialog varsa onu kullan,
          yoksa "Şimdi Geçiş Yap" butonunu dene.
          Geçiş sonrası sayfayı reload ederek temiz sayfa al.

        Returns:
            True — geçiş yapıldı, False — buton yoktu (zaten doğru profilde)
        """
        clicked = False

        # ── Yöntem 1: Modal dialog içindeki "Geçiş Yap" ──
        try:
            dialog = await page.wait_for_selector(
                "div[role='dialog']", timeout=5000, state="visible"
            )
            if dialog:
                logger.info("Facebook RPA: Modal dialog tespit edildi.")
                # Dialog içindeki "Geçiş Yap" butonunu bul
                dialog_btn = await dialog.query_selector(
                    "div[aria-label='Geçiş Yap'][role='button']"
                )
                if not dialog_btn:
                    dialog_btn = await dialog.query_selector(
                        "div[aria-label='Switch now'][role='button']"
                    )
                if dialog_btn:
                    logger.info("Facebook RPA: Dialog içindeki 'Geçiş Yap' butonu bulundu.")
                    # Playwright click (force) — modal üstünde olduğu için sorunsuz tıklanır
                    await dialog_btn.click(force=True)
                    logger.info("Facebook RPA: Dialog 'Geçiş Yap' butonuna tıklandı.")
                    clicked = True
                    await asyncio.sleep(3)
        except Exception as e:
            logger.debug(f"Facebook RPA: Modal dialog aranırken: {e}")

        # ── Yöntem 2: "Şimdi Geçiş Yap" butonu (sayfa içi) ──
        if not clicked:
            for sel in [
                "div[aria-label='Şimdi Geçiş Yap'][role='button']",
                "div[role='button']:has-text('Şimdi Geçiş Yap')",
                "div[aria-label='Switch Now'][role='button']",
                "div[role='button']:has-text('Switch Now')",
            ]:
                try:
                    btn = await page.wait_for_selector(sel, timeout=3000, state="visible")
                    if btn:
                        logger.info(f"Facebook RPA: '{sel}' butonu bulundu.")
                        await btn.click(force=True)
                        logger.info(f"Facebook RPA: '{sel}' butonuna tıklandı.")
                        clicked = True
                        await asyncio.sleep(3)
                        break
                except Exception:
                    continue

        # ── Yöntem 3: Genel "Geçiş Yap" butonlarından ilk görünürü ──
        if not clicked:
            for sel in [
                "div[aria-label='Geçiş Yap'][role='button']",
                "div[aria-label='Switch now'][role='button']",
            ]:
                try:
                    all_btns = await page.query_selector_all(sel)
                    for btn in all_btns:
                        if await btn.is_visible():
                            logger.info(f"Facebook RPA: Görünür '{sel}' butonu bulundu, tıklanıyor...")
                            await btn.click(force=True)
                            clicked = True
                            await asyncio.sleep(3)
                            break
                    if clicked:
                        break
                except Exception:
                    continue

        if not clicked:
            logger.debug("Facebook RPA: Geçiş butonu bulunamadı — zaten doğru profilde olabilir.")
            return False

        # ── Geçiş sonrası: Sayfayı yenile ve admin modunu doğrula ──
        logger.info("Facebook RPA: Profil geçişi sonrası sayfa yenileniyor...")
        await asyncio.sleep(2)

        # Modal hâlâ açıksa kapat
        try:
            close_btn = await page.query_selector("div[role='dialog'] div[aria-label='Kapat']")
            if close_btn and await close_btn.is_visible():
                await close_btn.click(force=True)
                await asyncio.sleep(1)
        except Exception:
            pass

        # Sayfayı reload et — profil geçişi URL'de değişiklik yapmaz,
        # ama reload sonrası admin toolları (post oluştur vb.) yüklenir
        try:
            await page.reload(wait_until="domcontentloaded", timeout=30000)
            await asyncio.sleep(4)
        except Exception:
            pass

        logger.success("Facebook RPA: Profil geçişi tamamlandı ve sayfa yenilendi.")
        return True

    async def _ensure_video_mode(self, page) -> bool:
        """
        Genel gönderi dialog'u açılmışsa içerik tipini Video/Reel olarak seç.

        Facebook bazen "Create post" dialogu açar ve varsayılan olarak Fotoğraf seçili gelir.
        Bu metod, dialog içindeki "Video" veya "Reel" seçeneğini tıklar.

        Returns:
            True — video modu seçildi veya zaten video modundayız
        """
        # Zaten dosya input'u varsa video modundayız
        if await page.query_selector("input[type='file'][accept*='video'], input[accept*='mp4']"):
            return True

        video_type_selectors = [
            # Video/Reel tab seçiciler (dialog içinde)
            "div[role='tab']:has-text('Reels')",
            "div[role='tab']:has-text('Video')",
            "div[role='tab']:has-text('Reel')",
            "span[role='tab']:has-text('Reels')",
            "span[role='tab']:has-text('Video')",
            "div[aria-label='Reels']",
            "div[aria-label='Video']",
            "div[aria-label='Reel']",
            # Menü item olarak
            "div[role='menuitem']:has-text('Reels')",
            "div[role='menuitem']:has-text('Video')",
            "li:has-text('Reels')",
            "li:has-text('Reel')",
        ]

        for sel in video_type_selectors:
            try:
                btn = await page.wait_for_selector(sel, timeout=2000, state="visible")
                if btn:
                    logger.info(f"Facebook RPA: Video/Reel tipi seçiliyor: {sel}")
                    try:
                        await page.evaluate("el => el.click()", btn)
                    except Exception:
                        await btn.click(force=True)
                    await asyncio.sleep(3)
                    return True
            except Exception:
                continue

        return False

    async def _has_video_file_input(self, page) -> bool:
        """
        Sayfada video kabul eden bir file input olup olmadığını kontrol eder.
        Fotoğraf-only inputları (image/*) ATLAR.
        """
        inputs = await page.query_selector_all("input[type='file']")
        for inp in inputs:
            accept = await inp.get_attribute("accept") or ""
            accept_lower = accept.lower()
            # Video kabul eden input'ları kabul et
            if "video" in accept_lower or "mp4" in accept_lower:
                logger.debug(f"Facebook RPA: Video file input bulundu (accept='{accept}')")
                return True
            # Accept boşsa veya wildcard ise (her şeyi kabul ediyor) — kabul et
            if not accept or "*/*" in accept:
                logger.debug(f"Facebook RPA: Genel file input bulundu (accept='{accept}')")
                return True
            # image-only inputları atla
            if "image" in accept_lower and "video" not in accept_lower:
                logger.debug(f"Facebook RPA: Image-only input atlandı (accept='{accept}')")
                continue
        return False

    async def _navigate_to_page_upload(self, page):
        """Sayfa ana sayfasından video (Reel) yükleme alanına git."""

        await self._clear_popups(page)

        page_url = f"https://www.facebook.com/{self.page_id}"
        logger.info(f"Facebook RPA: Sayfa açılıyor: {page_url}")
        await page.goto(page_url, wait_until="domcontentloaded", timeout=60000)
        await asyncio.sleep(4)

        # Profil geçişini işle (popup varsa geç)
        await self._handle_profile_switch(page)
        await asyncio.sleep(2)

        # Popup'ları tekrar temizle (profil geçişi sonrası yeni popup'lar gelebilir)
        await self._clear_popups(page)
        await asyncio.sleep(1)

        # ── Yöntem 1 (Öncelikli): Doğrudan Reels Create URL'sine git ──
        # Bu URL, doğrudan Reels yükleme sayfasını açar.
        # Sayfa feed'indeki butonları aramaktan çok daha güvenilir.
        reels_url = "https://www.facebook.com/reels/create"
        logger.info(f"Facebook RPA: Direkt Reels URL'sine gidiliyor: {reels_url}")
        await page.goto(reels_url, wait_until="domcontentloaded", timeout=60000)
        await asyncio.sleep(5)

        # Reels oluşturma sayfasında profil geçiş popup'u tekrar çıkabilir
        await self._handle_profile_switch(page)
        await asyncio.sleep(2)
        await self._clear_popups(page)
        await asyncio.sleep(1)

        # Video file input'u kontrol et
        if await self._has_video_file_input(page):
            logger.success("Facebook RPA: Video file input bulundu (Reels URL yöntemi).")
            return

        # "Video ekle" / "Add video" butonu varsa tıkla (Reels sayfasındaki)
        for sel in [
            "div[role='button']:has-text('Video ekle')",
            "div[role='button']:has-text('Add video')",
            "div:has-text('Video ekle')",
            "div:has-text('Add video')",
            "span:has-text('Video ekle')",
            "span:has-text('Add video')",
        ]:
            try:
                btn = await page.wait_for_selector(sel, timeout=2000, state="visible")
                if btn:
                    logger.info(f"Facebook RPA: Reels sayfasında '{sel}' bulundu, tıklanıyor...")
                    await btn.click(force=True)
                    await asyncio.sleep(3)
                    if await self._has_video_file_input(page):
                        logger.success("Facebook RPA: Video file input bulundu (Reels URL + buton).")
                        return
                    break
            except Exception:
                continue

        # ── Yöntem 2: Feed'deki "Reels videosu" butonunu tıkla ──
        logger.info("Facebook RPA: Sayfaya geri dönülüyor, feed butonları aranacak...")
        await page.goto(page_url, wait_until="domcontentloaded", timeout=60000)
        await asyncio.sleep(4)
        await self._clear_popups(page)

        reel_direct_selectors = [
            "span:has-text('Reels videosu')",
            "div[role='button']:has-text('Reels videosu')",
            "span:has-text('Reels video')",
            "div[aria-label='Create reel']",
            "div[aria-label='Reel oluştur']",
        ]

        for sel in reel_direct_selectors:
            try:
                btn = await page.wait_for_selector(sel, timeout=3000, state="visible")
                if not btn:
                    continue
                logger.info(f"Facebook RPA: Reel butonu bulundu: {sel}")
                await btn.scroll_into_view_if_needed()
                await btn.click(force=True)
                logger.info(f"Facebook RPA: Reel butonuna tıklandı ({sel})")
                await asyncio.sleep(5)

                if await self._has_video_file_input(page):
                    logger.success("Facebook RPA: Video file input bulundu (feed butonu yöntemi).")
                    return
                else:
                    logger.warning(f"Facebook RPA: {sel} tıklandı ama video file input gelmedi.")
            except Exception:
                continue

        # ── Yöntem 3: Meta Business Suite Reels ──
        meta_url = f"https://business.facebook.com/{self.page_id}/content_management?content_type=reels"
        logger.info(f"Facebook RPA: Meta Business Suite denenecek: {meta_url}")
        await page.goto(meta_url, wait_until="domcontentloaded", timeout=60000)
        await asyncio.sleep(5)

        for sel in [
            "div[role='button']:has-text('Create reel')",
            "div[role='button']:has-text('Reel oluştur')",
            "a:has-text('Create reel')",
            "a:has-text('Reel oluştur')",
            "button:has-text('Create')",
            "button:has-text('Oluştur')",
        ]:
            try:
                btn = await page.wait_for_selector(sel, timeout=3000, state="visible")
                if btn:
                    await btn.click(force=True)
                    logger.info(f"Facebook RPA: Meta Business Suite'de butona tıklandı: {sel}")
                    await asyncio.sleep(5)
                    break
            except Exception:
                continue

        if await self._has_video_file_input(page):
            logger.success("Facebook RPA: Video file input bulundu (Meta Business Suite).")
            return

        # ── Yöntem 4 (Son çare): Fotoğraf/video butonu ──
        logger.info("Facebook RPA: Son çare — sayfaya geri dönüp Fotoğraf/video butonu aranıyor...")
        await page.goto(page_url, wait_until="domcontentloaded", timeout=60000)
        await asyncio.sleep(4)
        await self._clear_popups(page)

        create_selectors = [
            "div[role='button']:has-text('Fotoğraf/video')",
            "span:has-text('Fotoğraf/video')",
            "div[role='button']:has-text('Photo/video')",
            "div[aria-label='Create post']",
            "div[role='button']:has-text('Gönderi oluştur')",
            "div[role='button']:has-text('Create post')",
        ]

        for sel in create_selectors:
            try:
                btn = await page.wait_for_selector(sel, timeout=3000, state="visible")
                if not btn:
                    continue
                logger.info(f"Facebook RPA: Yükleme butonu bulundu: {sel}")
                await btn.scroll_into_view_if_needed()
                await btn.click(force=True)
                logger.info(f"Facebook RPA: Yükleme butonuna tıklandı ({sel})")
                await asyncio.sleep(4)

                # Genel gönderi dialogu açıldıysa video moduna geç
                await self._ensure_video_mode(page)
                await asyncio.sleep(2)

                if await self._has_video_file_input(page):
                    logger.success("Facebook RPA: Video file input bulundu (yöntem 4).")
                    return
                else:
                    logger.warning(f"Facebook RPA: {sel} tıklandı ama video file input gelmedi.")
            except Exception:
                continue

        await page.screenshot(path="outputs/fb_navigate_failed.png")
        raise Exception("Facebook RPA: Sayfa üzerinde yükleme butonu (Reels/Video) bulunamadı veya açılamadı.")

    async def _select_video_file(self, page, video_path_str: str):
        """Video dosyasını yükle (Input veya Buton+FileChooser aracılığıyla)."""
        from playwright.async_api import TimeoutError as PWTimeout

        # Yükleme ekranındaki reklam/eğitim popup'larını temizle
        await self._clear_popups(page)
        await asyncio.sleep(2)

        # 1. Yöntem: Video kabul eden input varsa direkt yükle
        # ÖNCELİK SIRASI: video-specific > generic > image-only (atla)
        video_selectors = [
            "input[accept*='video']",
            "input[accept*='mp4']",
            "input[accept='video/*']",
        ]
        for sel in video_selectors:
            try:
                el = await page.wait_for_selector(sel, timeout=3000, state="attached")
                if el:
                    logger.info(f"Facebook RPA: Video file input bulundu ({sel}), yükleniyor...")
                    await el.set_input_files(video_path_str)
                    await asyncio.sleep(3)
                    return
            except Exception:
                pass

        # 2. Yöntem: Genel input[type='file'] — ama image-only olanları atla
        all_inputs = await page.query_selector_all("input[type='file']")
        for inp in all_inputs:
            accept = await inp.get_attribute("accept") or ""
            accept_lower = accept.lower()
            # image-only inputları atla
            if accept_lower and "image" in accept_lower and "video" not in accept_lower:
                logger.debug(f"Facebook RPA: Image-only input atlandı (accept='{accept}')")
                continue
            # Video kabul eden veya genel (accept boş/wildcard) input
            logger.info(f"Facebook RPA: Uygun file input bulundu (accept='{accept}'), yükleniyor...")
            await inp.set_input_files(video_path_str)
            await asyncio.sleep(3)
            return

        # 3. Yöntem: "Video ekle" butonuna tıkla ve FileChooser bekle
        select_buttons = [
            "div[aria-label='Video ekle']",
            "div[aria-label='Add video']",
            "div[aria-label='Video/Fotoğraf Ekle']",
            "div[role='button']:has-text('Video ekle')",
            "div[role='button']:has-text('Add video')",
            "div[role='button']:has-text('Video/Fotoğraf Ekle')",
            # Drag-and-drop alanı tıklama
            "div:has-text('Video ekle'):has-text('sürükle')",
            "div:has-text('Add video'):has-text('drag')",
        ]

        for sel in select_buttons:
            try:
                btn = await page.wait_for_selector(sel, timeout=3000, state="visible")
                if btn:
                    logger.info(f"Facebook RPA: '{sel}' üzerinden dosya seçici açılıyor...")
                    try:
                        async with page.expect_file_chooser(timeout=8000) as fc_info:
                            await btn.click(force=True)
                        file_chooser = await fc_info.value
                        await file_chooser.set_files(video_path_str)
                        logger.info("Facebook RPA: FileChooser ile dosya başarıyla seçildi.")
                        await asyncio.sleep(3)
                        return
                    except Exception as e:
                        logger.warning(f"Facebook RPA: FileChooser hatası ({sel}): {e}")
            except Exception:
                pass

        await page.screenshot(path="outputs/fb_file_selection_failed.png")
        raise RuntimeError("Dosya yükleme alanı (input veya buton) bulunamadı.")

    async def _wait_for_processing(self, page, timeout: int = 180):
        """Video işlenmesini bekle."""
        logger.info("Facebook RPA: Video işleniyor (max 3 dakika)...")
        await asyncio.sleep(4)

        # İlerleme çubuğunun kaybolmasını veya "Next/İleri" butonunun çıkmasını bekle
        ready_selectors = [
            "div[aria-label='Next']",
            "div[aria-label='İleri']",
            "div[role='button']:has-text('Next')",
            "div[role='button']:has-text('İleri')",
            "div[role='button']:has-text('Publish')",
            "div[role='button']:has-text('Yayınla')",
            "div[role='button']:has-text('Share')",
            "div[role='button']:has-text('Paylaş')",
            # Caption textarea'sı görünürse işlem tamamdır
            "textarea",
            "div[contenteditable='true']",
        ]

        deadline = time.time() + timeout
        while time.time() < deadline:
            for sel in ready_selectors:
                try:
                    el = await page.query_selector(sel)
                    if el and await el.is_visible():
                        logger.success("Facebook RPA: Video işleme tamamlandı.")
                        return
                except Exception:
                    pass
            await asyncio.sleep(2)

        logger.warning("Facebook RPA: İşleme timeout'u aşıldı, devam ediliyor...")

    async def _fill_caption(self, page, caption: str):
        """Caption/açıklama alanını bul ve doldur."""
        from playwright.async_api import TimeoutError as PWTimeout

        selectors = [
            # Reels başlığı (ilk düzenleme ekranı — input veya textarea)
            "input[placeholder*='başlık']",
            "input[placeholder*='Başlık']",
            "input[placeholder*='title']",
            "input[placeholder*='Title']",
            "textarea[placeholder*='başlık']",
            "textarea[placeholder*='Başlık']",
            "textarea[placeholder*='title']",
            "textarea[placeholder*='Title']",
            # Açıklama / Description alanları (ikinci ekran)
            "textarea[placeholder*='description']",
            "textarea[placeholder*='açıklama']",
            "textarea[placeholder*='Describe']",
            "div[aria-label*='description'][contenteditable='true']",
            "div[aria-label*='açıklama'][contenteditable='true']",
            "div[aria-label*='başlık'][contenteditable='true']",
            "div[aria-label*='title'][contenteditable='true']",
            # Genel fallback'ler
            "div[contenteditable='true']",
            "textarea",
            "input[type='text']",
        ]

        for sel in selectors:
            try:
                el = await page.wait_for_selector(sel, timeout=3000, state="visible")
                if el:
                    await el.click()
                    await asyncio.sleep(0.5)
                    await el.press("Control+a")
                    await asyncio.sleep(0.2)
                    # Önce fill() dene (hızlı), başarısızsa type() kullan (insan gibi)
                    try:
                        await el.fill(caption)
                    except Exception:
                        await el.type(caption, delay=20)
                    logger.success(f"Facebook RPA: Caption yazıldı ({sel}).")
                    return
            except PWTimeout:
                continue
            except Exception as e:
                logger.debug(f"Caption selector '{sel}' başarısız: {e}")
                continue

        logger.warning("Facebook RPA: Caption alanı bulunamadı, atlanıyor.")

    async def _click_publish(self, page, caption: str = ""):
        """
        Yayınla/Publish butonunu bul ve tıkla.

        Facebook Reels yükleme akışı genellikle 2 adımlıdır:
          1. "Reels videosunu düzenle" ekranı → başlık yaz → İleri
          2. "Paylaşım detayları" ekranı → açıklama yaz → Paylaş

        Bu metod her "İleri" tıklamasından sonra açılan sayfada
        description alanını tekrar doldurur.
        """
        # Final aşamasındaki "Paylaş/Yayınla" butonları (strict — infoya denk gelmesin)
        publish_selectors = [
            "div[role='button'][aria-label='Paylaş']",
            "div[role='button'][aria-label='Share']",
            "div[role='button'][aria-label='Publish']",
            "div[role='button'][aria-label='Yayınla']",
            "div[role='button'] span:has-text('Paylaş')",
            "div[role='button'] span:has-text('Share')",
            "div[role='button'] span:has-text('Yayınla')",
            "div[role='button']:has-text('Paylaş')",
            "div[role='button']:has-text('Share')",
            "div[role='button']:has-text('Yayınla')",
            "button:has-text('Paylaş')",
            "button:has-text('Share')",
            "button:has-text('Publish')",
            "button:has-text('Post')",
            "div[aria-label='Paylaş']",
            "div[aria-label='Share']",
            "div[aria-label='Yayınla']",
        ]

        # "İleri/Next" buton selectors — exact match tercihli, fuzzy son çare
        next_selectors = [
            # Exact match
            "div[aria-label='İleri'][role='button']",
            "div[aria-label='Next'][role='button']",
            "button[aria-label='İleri']",
            "button[aria-label='Next']",
            # Text match (role'lu)
            "div[role='button']:has-text('İleri')",
            "div[role='button']:has-text('Next')",
            "button:has-text('İleri')",
            "button:has-text('Next')",
            # Aria-label partial
            "div[aria-label*='İleri']",
            "div[aria-label*='Next']",
            # Span içinde (Facebook bazen span'a sarıyor)
            "div[role='button'] > span:has-text('İleri')",
            "div[role='button'] > span:has-text('Next')",
        ]

        def _is_next_btn_text(text: str) -> bool:
            """True ise bu bir İleri/Next butonu, değilse yanlış pozitif."""
            t = text.strip().lower()
            return t in ("i̇leri", "ileri", "next", "devam", "continue")

        # ── 1. Adım: İleri butonlarını geç (max 5 ekran) ──
        for step in range(1, 6):
            await asyncio.sleep(3)
            await self._clear_popups(page)

            # Diagnostic screenshot
            await page.screenshot(path=f"outputs/publish_step_{step}_start.png")

            # Paylaş butonu zaten görünür mü?
            found_publish = False
            for pub_sel in publish_selectors:
                try:
                    pub_btn = await page.query_selector(pub_sel)
                    if pub_btn and await pub_btn.is_visible():
                        logger.info(f"Facebook RPA: Final buton ({pub_sel}) görünür → İleri adımı bitti.")
                        found_publish = True
                        break
                except Exception:
                    continue

            if found_publish:
                break

            # İkinci ekranda description/açıklama alanı olabilir → doldur
            if caption and step > 1:
                logger.info("Facebook RPA: İleri sonrası description alanı aranıyor...")
                await self._fill_caption(page, caption)
                await asyncio.sleep(1)

            # İleri butonunu bul ve tıkla
            clicked_next = False
            for sel in next_selectors:
                try:
                    btns = await page.query_selector_all(sel)
                    for b in btns:
                        if not await b.is_visible():
                            continue
                        # Metin kontrolü — yanlış eleman tıklamayalım
                        try:
                            btn_text = await b.inner_text()
                        except Exception:
                            btn_text = ""
                        if not _is_next_btn_text(btn_text) and "aria-label" not in sel:
                            continue
                        logger.info(f"Facebook RPA: '{sel}' İleri butonuna tıklandı (Adım {step})")
                        try:
                            await page.evaluate("el => el.click()", b)
                        except Exception:
                            await b.click(force=True)
                        clicked_next = True
                        await asyncio.sleep(4)
                        break
                    if clicked_next:
                        break
                except Exception:
                    continue

            if not clicked_next:
                logger.debug(f"Facebook RPA: Adım {step}'de İleri butonu bulunamadı, Paylaş aşamasına geçiliyor.")
                break

        # ── 2. Adım: Final Paylaş/Share butonuna bas ──
        logger.info("Facebook RPA: Final paylaşma butonu aranıyor...")
        for sel in publish_selectors:
            try:
                btn = await page.wait_for_selector(sel, timeout=10000, state="visible")
                if btn:
                    logger.info(f"Facebook RPA: Paylaşma butonu bulundu: {sel}")
                    try:
                        await page.evaluate("el => el.click()", btn)
                    except Exception:
                        await btn.click(force=True)
                    logger.success("Facebook RPA: PAYLAŞ butonuna tıklandı!")
                    await asyncio.sleep(5)
                    return
            except Exception:
                continue

        # Debug: sayfadaki tüm butonları logla
        try:
            btns = await page.query_selector_all("div[role='button'], button")
            for i, b in enumerate(btns[:30]):
                lbl = await b.get_attribute("aria-label")
                txt = (await b.inner_text()).strip()
                if lbl or txt:
                    logger.debug(f"DEBUG_BTN {i}: Label='{lbl}', Text='{txt[:60]}'")
        except Exception:
            pass

        await page.screenshot(path="outputs/fb_publish_failed.png")
        raise RuntimeError("Facebook RPA: Yayınla/Paylaş butonu bulunamadı. Arayüz farklı olabilir.")

    async def _extract_video_url(self, page) -> tuple:
        """
        Yükleme sonrası sayfadan gerçek video URL ve ID'sini çıkar.

        Returns:
            (video_url, video_id) — bulunamazsa videos list URL ve boş ID döner.
        """
        import re

        fallback_url = f"https://www.facebook.com/{self.page_id}/videos/"
        await asyncio.sleep(2)  # Facebook'un yönlendirmesi için bekle

        # 1. Mevcut URL'den ID çıkarmayı dene
        current_url = page.url
        match = re.search(r"/videos?/(\d{10,})", current_url)
        if match:
            video_id = match.group(1)
            video_url = f"https://www.facebook.com/{self.page_id}/videos/{video_id}/"
            logger.debug(f"Facebook RPA: Video ID URL'den çıkartıldı: {video_id}")
            return video_url, video_id

        # 2. Sayfadaki video linklerini tara
        try:
            links = await page.query_selector_all("a[href*='/videos/'], a[href*='/video/']")
            for link in links:
                href = await link.get_attribute("href")
                if href:
                    id_match = re.search(r"/videos?/(\d{10,})", href)
                    if id_match:
                        video_id = id_match.group(1)
                        video_url = f"https://www.facebook.com/{self.page_id}/videos/{video_id}/"
                        logger.debug(f"Facebook RPA: Video ID sayfa linkinden çıkartıldı: {video_id}")
                        return video_url, video_id
        except Exception as e:
            logger.debug(f"Facebook RPA: Link tarama hatası: {e}")

        # 3. Fallback — videos listesi
        logger.warning("Facebook RPA: Video ID çıkartılamadı, videos liste URL kullanılıyor.")
        return fallback_url, ""

    @staticmethod
    def _build_caption(caption: str, tags: List[str]) -> str:
        """Caption + hashtag birleştir."""
        hashtags = " ".join(
            f"#{tag.strip().lstrip('#').replace(' ', '')}"
            for tag in tags
            if tag.strip()
        )
        full = f"{caption}\n\n{hashtags}" if hashtags else caption
        return full[:63000]  # Facebook limit

    def _save_cookies(self, cookies: list) -> None:
        try:
            with open(self.cookie_file, "w", encoding="utf-8") as f:
                json.dump(cookies, f, ensure_ascii=False, indent=2)
        except Exception as e:
            logger.warning(f"Facebook RPA: Cookie kaydetme hatası: {e}")

    def _load_cookies(self) -> list:
        if not self.cookie_file.exists():
            return []
        try:
            # Cookie dosyası 30 günden eskiyse uyar
            age_days = (time.time() - self.cookie_file.stat().st_mtime) / 86400
            if age_days > 30:
                logger.warning(
                    f"Facebook RPA: Cookie dosyası {age_days:.0f} gün eski. "
                    "Oturum süresi dolmuş olabilir — 'python main.py facebook-login' çalıştırın."
                )
            with open(self.cookie_file, "r", encoding="utf-8") as f:
                cookies = json.load(f)
            # Süresi dolmuş cookie'leri filtrele
            now = time.time()
            valid = [c for c in cookies if c.get("expires", now + 1) > now or c.get("expires", -1) == -1]
            if len(valid) < len(cookies):
                logger.debug(f"Facebook RPA: {len(cookies) - len(valid)} süresi dolmuş cookie filtrelendi.")
            return valid
        except Exception as e:
            logger.warning(f"Facebook RPA: Cookie yükleme hatası: {e}")
            return []
