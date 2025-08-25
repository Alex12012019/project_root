import requests
from bs4 import BeautifulSoup
from urllib.parse import urlparse
import logging

logger = logging.getLogger(__name__)
logging.basicConfig(level=logging.INFO)

# ===== Заглушка для WishAgent =====
def wishagent_generate_fetch(url: str) -> str:
    if "zindi.africa" in url:
        return """

import subprocess
import sys

def ensure_playwright_installed() -> bool:
    try:
        import playwright  # noqa
        return True
    except ImportError:
        print("[AdaptiveFetcher] Playwright не найден. Пробую установить...")

        try:
            subprocess.check_call([sys.executable, "-m", "pip", "install", "playwright"])
            # после установки — докачать браузеры
            subprocess.check_call([sys.executable, "-m", "playwright", "install", "firefox"])
            return True
        except Exception as e:
            print(f"[AdaptiveFetcher] Не удалось автоматически установить playwright")
            return False

def alt_fetch(url: str) -> str | None:
    if not ensure_playwright_installed():
        return None

    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.firefox.launch(headless=True)
            page = browser.new_page()
            page.goto(url, wait_until="domcontentloaded", timeout=20000)
            page.wait_for_timeout(3000)  # чуть подождать рендер
            html = page.content()
            browser.close()
            return html
    except Exception as e:
        print(f"[AdaptiveFetcher] Ошибка в Playwright")
        return None
"""
    else:
        return """
def alt_fetch(url: str) -> str:
    import requests
    r = requests.get(url, timeout=15)
    r.raise_for_status()
    return r.text
"""

class AdaptiveFetcher:
    def __init__(self):
        self.cache = {}

    def _get_domain(self, url: str) -> str:
        return urlparse(url).netloc

    def _simple_fetch(self, url: str) -> str | None:
        try:
            r = requests.get(url, timeout=10)
            r.raise_for_status()
            return r.text
        except Exception as e:
            logger.warning(f"[SimpleFetch] Failed for {url}: {e}")
            return None

    def _looks_invalid(self, html: str) -> bool:
        """Эвристика: страница пустая или требует JS"""
        if not html or len(html) < 500:
            return True
        soup = BeautifulSoup(html, "html.parser")
        text = soup.get_text(" ", strip=True).lower()
        if "enable javascript" in text or "please enable javascript" in text:
            return True
        if not soup.find("p") and not soup.find("meta", attrs={"name": "description"}):
            return True
        return False

    def fetch(self, url: str) -> str | None:
        domain = self._get_domain(url)

        # пробуем закэшированный метод
        if domain in self.cache:
            try:
                return self.cache[domain](url)
            except Exception as e:
                logger.error(f"[CacheFetch] failed for {url}: {e}")

        # пробуем простой fetch
        html = self._simple_fetch(url)
        if html and not self._looks_invalid(html):
            logger.info(f"[AdaptiveFetcher] Simple fetch worked for {url}")
            return html

        # зовём WishAgent
        logger.info(f"[AdaptiveFetcher] Calling WishAgent for {domain}")
        code_str = wishagent_generate_fetch(url)
        local_vars = {}
        try:
            exec(code_str, globals(), local_vars)
            alt_fetch = local_vars["alt_fetch"]
            html = alt_fetch(url)
            if html and not self._looks_invalid(html):
                logger.info(f"[AdaptiveFetcher] Success via LLM recipe for {domain}")
                self.cache[domain] = alt_fetch
                return html
        except Exception as e:
            logger.error(f"[AdaptiveFetcher] Generated fetch failed: {e}")

        return None


# ===== Тест =====
if __name__ == "__main__":
    fetcher = AdaptiveFetcher()
    urls = [
        "https://www.kaggle.com/competitions/titanic",
        "https://zindi.africa/competitions/mpeg-g-microbiome-classification-challenge",
    ]
    for url in urls:
        html = fetcher.fetch(url)
        if html:
            soup = BeautifulSoup(html, "html.parser")
            print(f"\nURL: {url}")
            print("TITLE:", soup.title.string if soup.title else "No title")
        else:
            print(f"\n❌ Could not fetch {url}")
