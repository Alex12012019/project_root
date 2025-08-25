import requests
from bs4 import BeautifulSoup
from playwright.sync_api import sync_playwright
from utils.agent_base import AgentBase
import logging
import time
import re
from urllib.parse import urlparse
from typing import Optional

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


class UniversalPageFetcher(AgentBase):
    def __init__(self, timeout: int = 45, max_retries: int = 3, headless: bool = True):
        super().__init__()
        self.timeout = timeout
        self.max_retries = max_retries
        self.headless = headless
        self.playwright = None
        self.browser = None

    def _validate_url(self, url: str) -> bool:
        try:
            result = urlparse(url)
            return all([result.scheme, result.netloc])
        except Exception:
            return False

    def _clean_text(self, text: str) -> str:
        lines = re.split(r"\n+", text.strip())
        lines = [line.strip() for line in lines if len(line.strip()) > 1]
        # Убираем типичный "мусор"
        noise = [
            "close", "menu", "home", "login", "sign in", "cookies", "privacy",
            "share", "tweet", "facebook", "linkedin", "twitter", "instagram"
        ]
        lines = [line for line in lines if line.lower() not in noise]
        return "\n".join(lines)

    def _fetch_with_requests(self, url: str) -> str:
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.5",
            "Accept-Encoding": "gzip, deflate",
            "Connection": "keep-alive",
        }
        for attempt in range(self.max_retries):
            try:
                resp = requests.get(url, headers=headers, timeout=self.timeout, allow_redirects=True)
                if resp.status_code == 404:
                    logger.warning(f"[requests] 404: {url}")
                    return ""
                resp.raise_for_status()
                soup = BeautifulSoup(resp.text, "html.parser")
                # Удаляем script и style
                for tag in soup(["script", "style", "nav", "footer", "aside"]):
                    tag.decompose()
                text = soup.get_text(separator="\n", strip=True)
                text = self._clean_text(text)
                if len(text) > 200:  # достаточно контента
                    return text
            except Exception as e:
                logger.warning(f"[requests] Attempt {attempt + 1} failed: {e}")
                time.sleep(1)
        return ""

    def _ensure_browser(self):
        if self.playwright is None:
            self.playwright = sync_playwright().start()
        if not self.browser or not self.browser.is_connected():
            self.browser = self.playwright.chromium.launch(
                headless=self.headless,
                args=[
                    "--disable-blink-features=AutomationControlled",
                    "--no-sandbox",
                    "--disable-setuid-sandbox",
                    "--disable-infobars",
                    "--disable-dev-shm-usage",
                    "--disable-web-security",
                ]
            )
        return self.browser

    def _fetch_with_playwright(self, url: str) -> str:
        for attempt in range(self.max_retries):
            try:
                browser = self._ensure_browser()
                context = browser.new_context(
                    viewport={"width": 1920, "height": 1080},
                    user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
                )
                # Обход bot detection
                context.add_init_script("""
                    Object.defineProperty(navigator, 'webdriver', { get: () => false });
                    window.chrome = { runtime: {} };
                    Object.defineProperty(navigator, 'plugins', { get: () => [1, 2, 3] });
                """)

                page = context.new_page()
                page.set_default_timeout(self.timeout * 1000)

                # Переход
                page.goto(url, wait_until="domcontentloaded")

                # Ждём любые признаки активности
                time.sleep(3)

                # Прокрутка — имитация пользователя
                page.evaluate("window.scrollTo(0, document.body.scrollHeight / 3)")
                time.sleep(2)
                page.evaluate("window.scrollTo(0, document.body.scrollHeight / 2)")
                time.sleep(2)
                page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
                time.sleep(2)

                # Повторная попытка извлечь
                content = page.content()
                soup = BeautifulSoup(content, "html.parser")

                # Удаляем ненужные теги
                for tag in soup(["script", "style", "nav", "footer", "aside", "header"]):
                    tag.decompose()

                text = soup.get_text(separator="\n", strip=True)
                text = self._clean_text(text)

                # Критерий: хотя бы 100 символов осмысленного текста
                if len(text) > 100:
                    return text

            except Exception as e:
                logger.warning(f"[Playwright] Attempt {attempt + 1} failed: {e}")
                time.sleep(2)
        return ""

    def run(self, context: dict):
        url = context.get("url")
        if not url:
            return {"status": "error", "message": "URL not provided", "content": ""}

        if not self._validate_url(url):
            return {"status": "error", "message": "Invalid URL", "content": ""}

        logger.info(f"Fetching: {url}")

        # Этап 1: requests
        text = self._fetch_with_requests(url)

        # Этап 2: fallback на Playwright при слабом контенте
        if not text or len(text) < 150 or "enable javascript" in text.lower():
            logger.info(f"Falling back to Playwright for {url}")
            text = self._fetch_with_playwright(url)

        # Этап 3: финальная проверка
        if not text or len(text) < 50:
            return {"status": "error", "message": "Failed to fetch content", "content": ""}

        return {"status": "ok", "url": url, "content": text}

    def close(self):
        """Закрытие ресурсов"""
        if self.browser and self.browser.is_connected():
            self.browser.close()
        if self.playwright:
            self.playwright.stop()