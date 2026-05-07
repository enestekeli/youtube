import json
import os
from pathlib import Path
from loguru import logger

def check_tiktok_cookies():
    cookie_path = Path("config/tiktok_cookies.json")
    if not cookie_path.exists():
        logger.error("TikTok: config/tiktok_cookies.json NOT FOUND.")
        return False
    
    try:
        with open(cookie_path, "r", encoding="utf-8") as f:
            cookies = json.load(f)
        
        if not isinstance(cookies, list):
            logger.error("TikTok: Cookies file is NOT a list. Format might be wrong.")
            return False
            
        if not cookies:
            logger.error("TikTok: Cookies file is EMPTY.")
            return False
            
        # Check for essential cookies
        names = {c.get("name") for c in cookies}
        essential = {"sessionid", "sessionid_ss"}
        found_essential = essential.intersection(names)
        
        if not found_essential:
            logger.warning(f"TikTok: Essential cookies {essential} NOT found. Login likely won't work.")
        else:
            logger.success(f"TikTok: Found essential cookies: {found_essential}")
            
        logger.info(f"TikTok: Total {len(cookies)} cookies loaded.")
        return True
    except Exception as e:
        logger.error(f"TikTok: Error reading cookies: {e}")
        return False

def check_instagram_cookies():
    # Instagram RPA uses different format? Let's check settings.py or main.py
    # Usually it's instagram_cookies.json
    cookie_path = Path("config/instagram_cookies.json")
    if not cookie_path.exists():
        logger.error("Instagram: config/instagram_cookies.json NOT FOUND.")
        return False
    
    try:
        with open(cookie_path, "r", encoding="utf-8") as f:
            cookies = json.load(f)
        logger.success(f"Instagram: Found {len(cookies)} cookies.")
        return True
    except Exception as e:
        logger.error(f"Instagram: Error reading cookies: {e}")
        return False

if __name__ == "__main__":
    logger.info("--- SYSTEM READINESS CHECK: COOKIES ---")
    tiktok_ok = check_tiktok_cookies()
    insta_ok = check_instagram_cookies()
    
    if tiktok_ok and insta_ok:
        logger.success("--- ALL COOKIE FILES ARE VALID ---")
    else:
        logger.warning("--- SOME COOKIE FILES ARE MISSING OR INVALID ---")
        logger.info("Run 'python main.py tiktok-login' or 'python main.py instagram-login' to fix.")
