"""
Instagram RPA Uploader — Playwright Browser Automation

Instagram Graph API yerine tarayıcı otomasyonu kullanır.
- Cookies ile oturum kalıcılığı (bir kez giriş, sonrası otomatik)
- Instagram web (creator studio veya instagram.com) üzerinden Reels yükleme
- Caption + hashtag enjeksiyonu
- Retry mekanizması

Kullanım:
  1. İlk çalıştırmada: python main.py instagram-login
     (Tarayıcı açılır, manuel giriş yaparsınız, cookies kaydedilir)
  2. Sonraki çalıştırmalarda: otomatik cookie ile giriş yapılır.
"""

import asyncio
import json
import time
from pathlib import Path
from typing import Dict, List, Optional

from loguru import logger


COOKIE_FILE = Path("config/instagram_cookies.json")


class InstagramRPAUploader:
    """
    Playwright tabanlı Instagram Reels yükleyici.
    Instagram web arayüzünü kullanarak video yükler.
    """

    HOME_URL = "https://www.instagram.com/"
    CREATE_URL = "https://www.instagram.com/create/select/"
    LOGIN_URL = "https://www.instagram.com/accounts/login/"

    # Chrome 131 user-agent (2026 compatible)
    USER_AGENT = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    )

    def __init__(self, headless: bool = True):
        """
        Args:
            headless: True = görünmez tarayıcı (production)
                      False = görünür tarayıcı (debug/login)
        """
        self.headless = headless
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

        logger.info("Instagram RPA: Tarayıcı açılıyor (görünür mod)...")
        logger.info("Lütfen Instagram'a giriş yapın. Giriş tamamlandıktan sonra Enter'a basın.")

        async with async_playwright() as p:
            browser = await p.chromium.launch(
                headless=False,
                args=["--start-maximized"],
            )
            context = await browser.new_context(
                viewport={"width": 1280, "height": 800},
                user_agent=self.USER_AGENT,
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
                f"Instagram cookies kaydedildi: {self.cookie_file} ({len(cookies)} cookie)"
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
        Video yükle (Reels olarak).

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
                    "Instagram cookie bulunamadı. Önce giriş yapın:\n"
                    "  python main.py instagram-login"
                ),
            }

        for attempt in range(1, max_retries + 1):
            try:
                logger.info(f"Instagram RPA: Yükleme denemesi {attempt}/{max_retries}...")
                result = await self._do_upload(video_path, caption, tags)
                return result
            except Exception as e:
                logger.warning(f"Instagram RPA: Deneme {attempt} başarısız: {e}")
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
                user_agent=self.USER_AGENT,
                locale="en-US",
                timezone_id="America/New_York",
            )

            # Cookie yükle
            cookies = self._load_cookies()
            if cookies:
                await context.add_cookies(cookies)
                logger.debug(f"Instagram RPA: {len(cookies)} cookie yüklendi")

            page = await context.new_page()

            # Bot tespitini engelle
            await page.add_init_script("""
                Object.defineProperty(navigator, 'webdriver', {get: () => undefined});
                Object.defineProperty(navigator, 'plugins', {get: () => [1, 2, 3]});
                window.chrome = { runtime: {} };
            """)

            try:
                # 1. Instagram ana sayfasına git (cookie kontrolü için)
                logger.info("Instagram RPA: Ana sayfaya gidiliyor...")
                try:
                    await page.goto(self.HOME_URL, wait_until="domcontentloaded", timeout=60000)
                    await asyncio.sleep(5)  # Ekstra bekleme (sayfa tam yüklensin)
                except Exception as e:
                    logger.warning(f"Ana sayfa yüklenirken warning (devam ediliyor): {e}")

                # Mevcut durumu logla
                try:
                    title = await page.title()
                    logger.info(f"Instagram RPA: Sayfa başlığı: {title}")
                except:
                    pass

                # 2. Giriş kontrolü
                if "login" in page.url.lower() or "accounts" in page.url.lower():
                    logger.error("Instagram RPA: Oturum süresi dolmuş. Yeniden giriş gerekiyor.")
                    await browser.close()
                    return {
                        "status": "failed",
                        "error": "Oturum süresi dolmuş. 'python main.py instagram-login' çalıştırın.",
                    }

                # 3. Ana sayfadan Create/Oluştur akışını başlat
                # Not: /create/select URL'i bölgesel/arayüz farkı nedeniyle güvenilir değil.
                logger.info("Instagram RPA: Ana sayfadan Create/Oluştur akışı başlatılıyor...")
                create_selectors = [
                    "svg[aria-label='New post']",
                    "svg[aria-label='Yeni gönderi']",
                    "svg[aria-label='Create']",
                    "svg[aria-label='Oluştur']",
                    "[aria-label='New post']",
                    "[aria-label='Yeni gönderi']",
                    "[aria-label='Create']",
                    "[aria-label='Oluştur']",
                    "span:has-text('Create')",
                    "span:has-text('Oluştur')",
                    "a[href*='/create/']",
                    "div[role='button']:has-text('Create')",
                    "div[role='button']:has-text('Oluştur')",
                ]
                create_clicked = False
                for sel in create_selectors:
                    try:
                        btn = await page.wait_for_selector(sel, timeout=5000, state="visible")
                        if btn:
                            await btn.click()
                            logger.info(f"Instagram RPA: Create butonuna tıklandı ({sel})")
                            create_clicked = True
                            await asyncio.sleep(2)
                            break
                    except PWTimeout:
                        continue

                if not create_clicked:
                    raise RuntimeError("Create/Oluştur butonu bulunamadı.")

                # Dropdown'dan Reel/Reels/Post seçeneğini seç
                await asyncio.sleep(2)
                for post_text in ["Reel", "Reels", "Post", "Gönderi"]:
                    try:
                        el = await page.wait_for_selector(
                            f"[role='dialog'] span:has-text('{post_text}'), "
                            f"[role='menu'] span:has-text('{post_text}')",
                            timeout=4000,
                            state="visible",
                        )
                        if el:
                            await el.click()
                            logger.info(f"Instagram RPA: Menü seçeneği tıklandı ({post_text})")
                            await asyncio.sleep(2)
                            break
                    except Exception:
                        pass


                # 5. Dosya input'unu bul ve video yükle
                logger.info(f"Instagram RPA: Video dosyası seçiliyor: {video_path.name}")
                await self._select_video_file(page, str(video_path.absolute()))
                logger.success("Instagram RPA: Video dosyası seçildi, yükleniyor...")

                # 6. Video işlenmesini bekle (Crop ekranı gelene kadar)
                await self._wait_for_processing(page)


                # 7. "Next" / "İleri" butonlarına bas (birden fazla adım olabilir)
                await self._click_next_buttons(page)

                # 8. Caption yaz
                full_caption = self._build_caption(caption, tags)
                logger.info(f"Instagram RPA: Caption yazılıyor ({len(full_caption)} karakter)...")
                await self._fill_caption(page, full_caption)

                # 9. "Share" / "Paylaş" butonuna bas
                logger.info("Instagram RPA: Paylaş butonu aranıyor...")
                await self._click_share(page)

                # 10. Başarı kontrolü
                await asyncio.sleep(5)
                success_url = page.url
                
                # Check for "Your reel has been shared" or similar success messages
                success_selectors = [
                    "span:has-text('Your reel has been shared')",
                    "span:has-text('Reel paylaşıldı')",
                    "span:has-text('Shared')",
                    "span:has-text('Paylaşıldı')",
                ]
                
                is_success = False
                for sel in success_selectors:
                    if await page.query_selector(sel):
                        logger.info(f"Instagram RPA: Başarı mesajı bulundu: {sel}")
                        is_success = True
                        break
                
                if not is_success and "create/details" in success_url:
                     logger.warning("Instagram RPA: URL hala create/details, yükleme tamamlanmamış olabilir.")
                
                logger.success(f"Instagram RPA: Akış tamamlandı. URL: {success_url}")

                # Yeni cookies kaydet
                new_cookies = await context.cookies()
                self._save_cookies(new_cookies)

                await browser.close()
                return {"status": "success", "url": success_url}

            except Exception as e:
                logger.error(f"Instagram RPA: Beklenmedik hata (adım {success_url if 'success_url' in locals() else 'bilinmiyor'}): {e}")
                await browser.close()
                return {"status": "failed", "error": str(e)}

    async def _select_video_file(self, page, video_path: str):
        """Video dosyasını seç (Input'u bul ve set_input_files yap)."""
        logger.info(f"Instagram RPA: Dosya seçici aranıyor...")
        
        # 1. Mevcut input[type='file'] var mı?
        try:
            input_el = await page.query_selector("input[type='file']")
            if input_el:
                await input_el.set_input_files(video_path)
                return
        except:
            pass
            
        # 2. Buton var mı?
        select_buttons = [
            "button:has-text('Select from computer')",
            "button:has-text('Bilgisayardan seç')",
            "button:has-text('Cihazdan seç')",
            # "button:has(svg)" -> Çok genel olduğu için kaldırıldı
        ]
        
        for sel in select_buttons:
            try:
                btn = await page.query_selector(sel)
                if btn:
                    async with page.expect_file_chooser() as fc_info:
                        await btn.click()
                    file_chooser = await fc_info.value
                    await file_chooser.set_files(video_path)
                    return
            except:
                pass
                
        raise RuntimeError("Instagram RPA: Video upload inputu veya butonu bulunamadı.")
        
    async def _wait_for_processing(self, page, timeout: int = 180):
        """Video işlenmesini bekle."""
        logger.info("Instagram RPA: Video işleniyor (max 2 dakika)...")
        await asyncio.sleep(3)

        # "Next" butonu görünene kadar bekle
        # "Next" butonu veya "Crop" ekranı öğeleri görünene kadar bekle
        next_selectors = [
            "button:has-text('Next')",
            "button:has-text('İleri')",
            "div[role='button']:has-text('Next')",
            "div[role='button']:has-text('İleri')",
            "[aria-label='Crop']",
            "[aria-label='Kırp']", 
            "h1:has-text('Crop')",
            "h1:has-text('Kırp')",
        ]

        deadline = time.time() + timeout
        while time.time() < deadline:
            for sel in next_selectors:
                try:
                    el = await page.query_selector(sel)
                    if el and await el.is_visible():
                        logger.success(f"Instagram RPA: Video işleme tamamlandı (Eleman bulundu: {sel}).")
                        return
                except Exception:
                    pass
            
            # Hata mesajı kontrolü (Video could not be uploaded)
            try:
                error_el = await page.query_selector("span:has-text('Video can’t be posted')")
                if error_el and await error_el.is_visible():
                    raise RuntimeError("Instagram: 'Video can't be posted' hatası alındı.")
            except Exception:
                pass
                
            await asyncio.sleep(2)

        logger.warning("Instagram RPA: İşleme timeout'u aşıldı, devam ediliyor (belki zaten geçilmiştir)...")

    async def _click_next_buttons(self, page):
        """Next/İleri butonlarına birden fazla kez bas (Instagram çok adımlı)."""
        next_selectors = [
            "button:has-text('Next')",
            "button:has-text('İleri')",
            "div[role='button']:has-text('Next')",
            "div[role='button']:has-text('İleri')",
        ]

        # Instagram genellikle 2 kez "Next" ister (Crop → Filters → Caption)
        for step in range(3):
            clicked = False
            for sel in next_selectors:
                try:
                    btn = await page.wait_for_selector(sel, timeout=5000, state="visible")
                    if btn:
                        await btn.click()
                        logger.info(f"Instagram RPA: 'Next' butonuna tıklandı (adım {step + 1})")
                        clicked = True
                        await asyncio.sleep(2)
                        break
                except Exception:
                    pass

            if not clicked:
                break

            # Caption ekranına gelindiğinde dur
            caption_ready = await self._is_caption_ready(page)
            if caption_ready:
                logger.info("Instagram RPA: Caption ekranına ulaşıldı.")
                break

    async def _is_caption_ready(self, page) -> bool:
        """Caption alanının hazır olup olmadığını kontrol et."""
        selectors = [
            "textarea[aria-label*='caption']",
            "textarea[aria-label*='Caption']",
            "textarea[placeholder*='caption']",
            "div[aria-label*='caption']",
            "[contenteditable='true']",
        ]
        for sel in selectors:
            try:
                el = await page.query_selector(sel)
                if el and await el.is_visible():
                    return True
            except Exception:
                pass
        return False

    async def _fill_caption(self, page, caption: str):
        """Caption alanını bul ve doldur."""
        from playwright.async_api import TimeoutError as PWTimeout

        selectors = [
            "textarea[aria-label*='caption']",
            "textarea[aria-label*='Caption']",
            "textarea[placeholder*='caption']",
            "textarea[placeholder*='Write a caption']",
            "div[aria-label*='caption'][contenteditable='true']",
            "[contenteditable='true']",
        ]

        for sel in selectors:
            try:
                el = await page.wait_for_selector(sel, timeout=8000, state="visible")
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
                    logger.success("Instagram RPA: Caption yazıldı.")
                    return
            except PWTimeout:
                continue
            except Exception as e:
                logger.debug(f"Caption selector '{sel}' başarısız: {e}")
                continue

        logger.warning("Instagram RPA: Caption alanı bulunamadı, atlanıyor.")

    async def _click_share(self, page):
        """Share/Paylaş butonunu bul ve tıkla."""
        from playwright.async_api import TimeoutError as PWTimeout

        share_selectors = [
            "button:has-text('Share')",
            "button:has-text('Paylaş')",
            "button:has-text('Post')",
            "div[role='button']:has-text('Share')",
            "div[role='button']:has-text('Paylaş')",
            "div[role='button']:has-text('Post')",
            "button[type='button']:has-text('Share')",
            "button[type='submit']:has-text('Share')",
            # Yeni eklenenler (SVG veya aria-label tabanlı)
            "[aria-label='Share']",
            "[aria-label='Paylaş']",
        ]

        # Bazen "Share" butonu yerine "Next" butonuna benzer bir yapı olabilir
        # Son adımdaki butonu bulmaya çalışalım
        for sel in share_selectors:
            try:
                btn = await page.wait_for_selector(sel, timeout=5000, state="visible")
                if btn:
                    await btn.click()
                    logger.success("Instagram RPA: Paylaş butonuna tıklandı.")
                    
                    # Tıkladıktan sonra bazen "Sharing..." modalı çıkar, bekleyelim
                    await asyncio.sleep(5)
                    return
            except PWTimeout:
                continue
            except Exception:
                continue

        raise RuntimeError("Paylaş butonu bulunamadı. Instagram arayüzü değişmiş olabilir.")

    @staticmethod
    def _build_caption(caption: str, tags: List[str]) -> str:
        """Caption + hashtag birleştir."""
        hashtags = " ".join(
            f"#{tag.strip().lstrip('#').replace(' ', '')}"
            for tag in tags
            if tag.strip()
        )
        # Instagram caption limiti: 2200 karakter
        full = f"{caption}\n\n{hashtags}" if hashtags else caption
        return full[:2200]

    def _save_cookies(self, cookies: list) -> None:
        """Cookies'i JSON dosyasına kaydet."""
        try:
            with open(self.cookie_file, "w", encoding="utf-8") as f:
                json.dump(cookies, f, ensure_ascii=False, indent=2)
        except Exception as e:
            logger.warning(f"Instagram RPA: Cookie kaydetme hatası: {e}")

    def _load_cookies(self) -> list:
        """Kayıtlı cookies'i yükle."""
        if not self.cookie_file.exists():
            return []
        try:
            with open(self.cookie_file, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            logger.warning(f"Instagram RPA: Cookie yükleme hatası: {e}")
            return []
