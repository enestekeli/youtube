"""
Facebook Token Uzun Omurluye Cevirici
======================================

Kisa omurlu Graph Explorer token'ini (~1 saat) uzun omurlu
Page Access Token'a (~60 gun) cevirir ve .env'i gunceller.

Kullanim:
    python scripts/fb_exchange_token.py APP_ID APP_SECRET
"""

import sys
import re
import httpx
from pathlib import Path

ENV_FILE = Path(__file__).parent.parent / ".env"


def update_env(key: str, value: str):
    """ENV dosyasinda belirli bir key'in degerini gunceller."""
    content = ENV_FILE.read_text(encoding="utf-8")
    pattern = rf"^({re.escape(key)}=).*$"
    if re.search(pattern, content, re.MULTILINE):
        content = re.sub(pattern, rf"\g<1>{value}", content, flags=re.MULTILINE)
    else:
        content += f"\n{key}={value}\n"
    ENV_FILE.write_text(content, encoding="utf-8")
    print(f"  [OK] .env guncellendi: {key}=...{value[-20:]}")


def read_env_value(content: str, key: str) -> str:
    m = re.search(rf"^{re.escape(key)}=(.+)$", content, re.MULTILINE)
    return m.group(1).strip() if m else ""


def main():
    content = ENV_FILE.read_text(encoding="utf-8")

    # App ID ve Secret: once .env'den oku, yoksa argumandn al
    app_id = read_env_value(content, "FACEBOOK_APP_ID")
    app_secret = read_env_value(content, "FACEBOOK_APP_SECRET")

    if not app_id or not app_secret:
        if len(sys.argv) >= 3:
            app_id = sys.argv[1].strip()
            app_secret = sys.argv[2].strip()
        else:
            print("[HATA] FACEBOOK_APP_ID ve FACEBOOK_APP_SECRET .env'de bos.")
            print("   .env dosyasina gir veya arguman olarak ver:")
            print("   python scripts/fb_exchange_token.py APP_ID APP_SECRET")
            sys.exit(1)

    print(f"App ID: {app_id}")
    m = re.search(r"^FACEBOOK_PAGE_ACCESS_TOKEN=(.+)$", content, re.MULTILINE)
    if not m:
        print("[HATA] .env'de FACEBOOK_PAGE_ACCESS_TOKEN bulunamadi.")
        sys.exit(1)
    short_token = m.group(1).strip()
    print(f"Mevcut token: ...{short_token[-20:]}")

    base = "https://graph.facebook.com/v21.0"

    # -- 1. Adim: Kisa -> Uzun omurlu User Token --
    print("\nAdim 1: Kisa omurlu -> Uzun omurlu user token...")
    resp = httpx.get(f"{base}/oauth/access_token", params={
        "grant_type": "fb_exchange_token",
        "client_id": app_id,
        "client_secret": app_secret,
        "fb_exchange_token": short_token,
    })
    if resp.status_code != 200:
        print(f"[HATA] {resp.text}")
        sys.exit(1)
    data = resp.json()
    long_user_token = data.get("access_token")
    expires_in = data.get("expires_in", 0)
    print(f"  [OK] Uzun omurlu user token alindi (yaklasik {int(expires_in)//86400} gun)")

    # Uzun omurlu user token'i hemen kaydet (Step 2 basarisiz olsa bile elimizde olsun)
    print("\nAdim 1b: Uzun omurlu token .env'e kaydediliyor (gecici)...")
    update_env("FACEBOOK_PAGE_ACCESS_TOKEN", long_user_token)
    print("  [OK] 59 gunluk user token kaydedildi. Simdi sayfa tokeni aliniyor...")

    # .env'deki PAGE_ID
    page_id_m = re.search(r"^FACEBOOK_PAGE_ID=(.+)$", content, re.MULTILINE)
    target_page_id = page_id_m.group(1).strip() if page_id_m else None

    # -- 2. Adim: Page Access Token al --
    print("\nAdim 2: Sayfa Access Token aliniyor...")

    page_token = None
    page_name = None

    # Yontem A: /me/accounts (pages_show_list izni gerektirir)
    resp2 = httpx.get(f"{base}/me/accounts", params={
        "access_token": long_user_token,
        "fields": "id,name,access_token",
    })
    if resp2.status_code == 200:
        accounts = resp2.json().get("data", [])
        for acc in accounts:
            print(f"  Sayfa: {acc.get('name')} (ID: {acc.get('id')})")
            if target_page_id and acc.get("id") == target_page_id:
                page_token = acc.get("access_token")
                page_name = acc.get("name")
        if not page_token and accounts:
            page_token = accounts[0].get("access_token")
            page_name = accounts[0].get("name")
            print(f"  [UYARI] PAGE_ID eslesmedi, ilk sayfa kullaniliyor: {page_name}")

    # Yontem B: Direkt PAGE_ID ile token al (pages_show_list izni olmasa da calısır)
    if not page_token and target_page_id:
        print(f"  /me/accounts calismadi, direkt /{target_page_id} deneniyor...")
        resp2b = httpx.get(f"{base}/{target_page_id}", params={
            "access_token": long_user_token,
            "fields": "id,name,access_token",
        })
        if resp2b.status_code == 200:
            d = resp2b.json()
            page_token = d.get("access_token")
            page_name = d.get("name")
        else:
            print(f"  [HATA] {resp2b.text}")

    if not page_token:
        print("[UYARI] Page Access Token alinamadi - USER token kullanilacak.")
        print("  .env'de simdilik 59 gunluk USER token kayitli.")
        print("  Sayfa tokeni almak icin Graph Explorer'da su izinleri ekle:")
        print("  pages_show_list, pages_read_engagement, pages_manage_posts, publish_video")
        print("\nInstagram icin de USER token kullanilacak (page token gerekmez).")
        # Instagram icin user token ile devam et
        if target_page_id:
            resp_ig = httpx.get(f"{base}/{target_page_id}", params={
                "fields": "instagram_business_account",
                "access_token": long_user_token,
            })
            if resp_ig.status_code == 200:
                ig_data = resp_ig.json().get("instagram_business_account", {})
                ig_id = ig_data.get("id", "")
                if ig_id:
                    update_env("INSTAGRAM_ACCOUNT_ID", ig_id)
                    update_env("INSTAGRAM_ACCESS_TOKEN", long_user_token)
                    print(f"  [OK] Instagram Account ID: {ig_id}")
                else:
                    print("  [UYARI] Instagram Business hesabi bulunamadi.")
        print("\n[KISMI TAMAMLANDI] USER token kaydedildi ama PAGE token alinamadi.")
        return

    print(f"  [OK] Page Access Token alindi: {page_name}")

    # -- 3. Adim: Token bilgisi kontrol et --
    print("\nAdim 3: Token bilgisi kontrol ediliyor...")
    resp3 = httpx.get(f"{base}/debug_token", params={
        "input_token": page_token,
        "access_token": f"{app_id}|{app_secret}",
    })
    token_info = resp3.json().get("data", {}) if resp3.status_code == 200 else {}
    expires_at = token_info.get("expires_at", 0)
    is_valid = token_info.get("is_valid", False)
    token_type = token_info.get("type", "?")

    import time
    if expires_at:
        days_left = (expires_at - time.time()) / 86400
        print(f"  [OK] Token gecerli: {is_valid}, tur: {token_type}, kalan: ~{days_left:.0f} gun")
    else:
        print(f"  [OK] Token gecerli: {is_valid}, tur: {token_type} (kalici/suresi yok)")

    # -- 4. Adim: .env guncelle --
    print("\nAdim 4: .env guncelleniyor...")
    update_env("FACEBOOK_PAGE_ACCESS_TOKEN", page_token)

    # Instagram Account ID cek
    print("\nInstagram Business Account ID aliniyor...")
    ig_m = re.search(r"^INSTAGRAM_ACCOUNT_ID=(.*)$", content, re.MULTILINE)
    existing_ig_id = ig_m.group(1).strip() if ig_m else ""

    if not existing_ig_id and target_page_id:
        resp4 = httpx.get(f"{base}/{target_page_id}", params={
            "fields": "instagram_business_account",
            "access_token": page_token,
        })
        if resp4.status_code == 200:
            ig_data = resp4.json().get("instagram_business_account", {})
            ig_id = ig_data.get("id", "")
            if ig_id:
                update_env("INSTAGRAM_ACCOUNT_ID", ig_id)
                update_env("INSTAGRAM_ACCESS_TOKEN", page_token)
                print(f"  [OK] Instagram Account ID: {ig_id}")
            else:
                print("  [UYARI] Bu sayfaya bagli Instagram Business hesabi bulunamadi.")
        else:
            print(f"  [UYARI] Instagram ID alinamadi: {resp4.text[:100]}")
    elif existing_ig_id:
        update_env("INSTAGRAM_ACCESS_TOKEN", page_token)
        print(f"  Instagram Account ID zaten mevcut: {existing_ig_id}")

    print("\n[TAMAMLANDI] .env dosyasi guncellendi.")
    print("Facebook ve Instagram upload icin hazir.")


if __name__ == "__main__":
    main()
