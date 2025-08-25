import os
import time
import logging
import requests
from bs4 import BeautifulSoup
from selenium import webdriver
from selenium.webdriver.chrome.options import Options

from utils.agent_base import AgentBase
from run_prompt.run_prompt import run_prompt
import re


logger = logging.getLogger(__name__)


class PageReadAgent(AgentBase):
    """
    Агент для чтения веб-страниц и генерации резюме/goal.txt.
    Поддерживает два режима:
      - default: краткое резюме страницы
      - competition_summary: извлечение ТЗ для соревнований
      - auto: автоматически определяет режим по содержимому
    """


    def needs_js_fallback(self, text: str) -> bool:
        low = text.lower()
        return (
            len(low.split()) < 50
            or "enable javascript" in low
            or re.search(r"javascript.*(enable|turn on|run this app)", low)
        )

    def __init__(self, mode="auto", auto_detect_competition=True, provider=None):
        super().__init__()
        self.mode = mode
        self.auto_detect_competition = auto_detect_competition
        self.provider = provider

    # ----------------- Основной метод -----------------
    def run(self, context):
        """
        context = {
            "url": "https://...",
            "urls": ["https://...", "..."],  # можно несколько
            "session_id": "test1"
        }
        """
        session_id = context.get("session_id", "default_session")

        urls = []
        if "url" in context:
            urls = [context["url"]]
        elif "urls" in context:
            urls = context["urls"]

        results = []
        for url in urls:
            try:
                text = self.fetch_page_content_requests(url)
                if not text:
                    text = self.fetch_page_content_selenium(url)

                cleaned_text = self.extract_text(text)

                # Если страница требует JS — пробуем снова через Selenium
                if self.needs_js_fallback(cleaned_text):
                    logger.info("Похоже, страница требует JS — пробуем Selenium")
                    html = self.fetch_page_content_selenium(url)
                    cleaned_text = self.extract_text(html)

                # автоопределение режима
                if self.auto_detect_competition and self.detect_competition(url, cleaned_text):
                    mode = "competition_summary"
                else:
                    mode = self.mode if self.mode != "auto" else "default"

                # строим промпт
                if mode == "competition_summary":
                    prompt = self._build_competition_prompt(cleaned_text)
                else:
                    prompt = self._build_summary_prompt(cleaned_text)

                # LLM через run_prompt
                response = run_prompt(
                    messages=[{"role": "user", "content": prompt}],
                )

                # сохраняем в файлы
                folder = os.path.join("conversations", session_id)
                os.makedirs(folder, exist_ok=True)

                with open(os.path.join(folder, "page_raw.txt"), "w", encoding="utf-8") as f:
                    f.write(cleaned_text)

                if mode == "competition_summary":
                    with open(os.path.join(folder, "goal.txt"), "w", encoding="utf-8") as f:
                        f.write(response)
                else:
                    with open(os.path.join(folder, "summary.txt"), "w", encoding="utf-8") as f:
                        f.write(response)

                results.append(response)

            except Exception as e:
                logger.exception(f"Ошибка при обработке {url}")
                results.append(f"Ошибка при обработке {url}: {e}")

        return results if len(results) > 1 else results[0]

    # ----------------- Получение страницы -----------------
    def fetch_page_content_requests(self, url):
        try:
            headers = {"User-Agent": "Mozilla/5.0"}
            resp = requests.get(url, headers=headers, timeout=10)
            if resp.status_code == 200:
                return resp.text
            return None
        except Exception as e:
            logger.warning(f"requests не смог загрузить {url}: {e}")
            return None

    def fetch_page_content_selenium(self, url):
        try:
            options = Options()
            options.add_argument("--headless=new")
            options.add_argument("--disable-gpu")
            options.add_argument("--no-sandbox")
            options.add_argument("--disable-dev-shm-usage")

            driver = webdriver.Chrome(options=options)
            driver.get(url)
            time.sleep(3)  # ждём рендер

            html = driver.page_source
            driver.quit()
            return html
        except Exception as e:
            logger.error(f"Selenium не смог загрузить {url}: {e}")
            return None

    # ----------------- Обработка текста -----------------
    def extract_text(self, html):
        if not html:
            return ""
        soup = BeautifulSoup(html, "html.parser")
        for tag in soup(["script", "style", "header", "footer", "nav", "aside"]):
            tag.extract()
        text = soup.get_text(separator="\n")
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        return "\n".join(lines)

    def detect_competition(self, url, text):
        keywords = ["competition", "challenge", "task", "dataset", "participants", "leaderboard"]
        url_keywords = ["zindi", "kaggle"]
        return any(k in text.lower() for k in keywords) or any(k in url.lower() for k in url_keywords)

    # ----------------- Промпты -----------------
    def _build_summary_prompt(self, text):
        return (
            "Составь краткое структурированное резюме веб-страницы.\n\n"
            f"Текст:\n{text[:5000]}"
        )

    def _build_competition_prompt(self, text):
        return (
            "Проанализируй описание соревнования и выдели:\n"
            "1. Цель (goal)\n2. Данные (dataset)\n3. Метрику (metric)\n"
            "4. Ограничения (constraints)\n5. Ключевые требования к решению.\n\n"
            f"Текст:\n{text[:7000]}"
        )
