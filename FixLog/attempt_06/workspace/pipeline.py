import os
import requests
from bs4 import BeautifulSoup
import pandas as pd
import time
import logging
import json
from typing import List, Dict, Optional
from urllib.parse import urljoin, urlparse
import re
from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeoutError
import hashlib

# Настройка логирования
log_file = os.getenv("LOG_FILE", "./additional/zindi_crawler.log")
output_dir = "./output"
additional_dir = "./additional"

os.makedirs(output_dir, exist_ok=True)
os.makedirs(additional_dir, exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler(log_file, encoding='utf-8'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

# === Конфигурация через переменные окружения ===
BASE_URL = os.getenv("ZINDI_BASE_URL", "https://zindi.africa")
COMPETITIONS_ENDPOINT = os.getenv("ZINDI_COMPETITIONS_ENDPOINT", "/competitions")
API_ENDPOINT = os.getenv("ZINDI_API_ENDPOINT", "https://api.zindi.africa/v1/competitions")
MAX_PAGES = int(os.getenv("MAX_PAGES", "5"))
MAX_API_PAGES = int(os.getenv("MAX_API_PAGES", "50"))  # Приоритет Medium: ограничение для API
REQUEST_TIMEOUT = int(os.getenv("REQUEST_TIMEOUT", "10"))
INITIAL_DELAY = float(os.getenv("INITIAL_DELAY", "1"))
MAX_DELAY = float(os.getenv("MAX_DELAY", "10"))
RETRY_ATTEMPTS = int(os.getenv("RETRY_ATTEMPTS", "3"))
API_PAGE_SIZE = int(os.getenv("API_PAGE_SIZE", "50"))
USE_PLAYWRIGHT = os.getenv("USE_PLAYWRIGHT", "true").lower() == "true"
ROBOTS_TXT_CHECK = os.getenv("ROBOTS_TXT_CHECK", "false").lower() == "true"

# Валидация BASE_URL
parsed_base = urlparse(BASE_URL)
if not parsed_base.scheme or not parsed_base.netloc:
    logger.error(f"Некорректный ZINDI_BASE_URL: {BASE_URL}")
    raise ValueError("ZINDI_BASE_URL должен быть валидным URL")

HEADERS = {
    "User-Agent": os.getenv(
        "USER_AGENT",
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/114.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
    "Referer": BASE_URL,
    "Origin": BASE_URL
}

# Создание сессии для повторного использования соединений
session = requests.Session()
session.headers.update(HEADERS)

def check_robots_txt() -> float:
    """
    Проверка robots.txt на наличие Crawl-Delay и разрешение доступа.
    Возвращает рекомендуемую задержку.
    Приоритет Medium: устранение использования global.
    """
    robots_url = urljoin(BASE_URL, "/robots.txt")
    try:
        response = session.get(robots_url, timeout=REQUEST_TIMEOUT)
        if response.status_code == 200:
            content = response.text.lower()
            if "disallow: /competitions" in content or "disallow: /*" in content:
                logger.warning("robots.txt запрещает доступ к /competitions")
            crawl_delay_match = re.search(r"crawl-delay:\s*(\d+)", content, re.IGNORECASE)
            if crawl_delay_match:
                delay = int(crawl_delay_match.group(1))
                logger.info(f"Найден Crawl-Delay: {delay} сек. Используется как минимальная задержка.")
                return max(INITIAL_DELAY, delay)
    except Exception as e:
        logger.debug(f"Не удалось загрузить robots.txt: {e}")
    return INITIAL_DELAY

def is_blocked(html_content: str, is_json: bool = False) -> bool:
    """
    Улучшенная проверка на блокировку: Cloudflare, CAPTCHA, Turnstile, пустые страницы.
    Приоритет High: не применять к JSON.
    """
    if is_json:
        return False  # Никакие HTML-блокировки не проверяются для API

    if not html_content or len(html_content.strip()) < 300:
        logger.warning("HTML слишком короткий — возможно, блокировка или ошибка.")
        return True

    content_lower = html_content.lower()
    blocked_indicators = [
        "captcha", "recaptcha", "you are temporarily blocked",
        "robot check", "suspicious activity", "not a robot", "cloudflare",
        "cf-wrapper", "turnstile", "access denied", "checkpoint_url"
    ]

    soup = BeautifulSoup(html_content, 'lxml')
    title = soup.find('title')
    if title:
        title_text = title.get_text().lower()
        if any(ind in title_text for ind in ["access denied", "captcha", "security check"]):
            logger.warning(f"Обнаружен блокирующий заголовок: {title.get_text()}")
            return True

    if soup.find('div', id=re.compile(r'cf-|turnstile', re.I)):
        logger.warning("Обнаружен Cloudflare/Turnstile защита.")
        return True
    if soup.find('div', class_=re.compile(r'g-recaptcha|captcha', re.I)):
        logger.warning("Обнаружен reCAPTCHA.")
        return True

    for indicator in blocked_indicators:
        if indicator in content_lower:
            logger.warning(f"Обнаружен признак блокировки: {indicator}")
            return True
    return False

def fetch_page(url: str, use_api: bool = False) -> Optional[str]:
    """
    Получение страницы с поддержкой headless-браузера при необходимости.
    Приоритет High: не использовать Playwright для API.
    """
    delay = INITIAL_DELAY
    if ROBOTS_TXT_CHECK and "competitions" in url:
        delay = check_robots_txt()

    for attempt in range(1, RETRY_ATTEMPTS + 1):
        try:
            response = session.get(url, timeout=REQUEST_TIMEOUT)
            content_type = response.headers.get("Content-Type", "").lower()
            is_json_response = "json" in content_type

            if response.status_code == 429:
                retry_after = response.headers.get("Retry-After")
                delay = min(float(retry_after), MAX_DELAY) if retry_after and retry_after.isdigit() else \
                        min(delay * (2 ** (attempt - 1)), MAX_DELAY)
                logger.warning(f"429 Too Many Requests. Пауза на {delay} сек.")
                time.sleep(delay + (0.1 * (attempt % 3)))
                continue

            elif response.status_code in (403, 401):
                logger.warning(f"Доступ запрещён (HTTP {response.status_code}).")
                if USE_PLAYWRIGHT and not use_api:  # Приоритет High: только для HTML
                    return fetch_with_playwright(url)
                return None

            elif response.status_code != 200:
                logger.error(f"HTTP {response.status_code} при загрузке {url}")
                return None

            if use_api and not is_json_response:
                logger.warning(f"Ожидаемый JSON, получено: {content_type}")
                return None

            response.encoding = 'utf-8'
            content = response.text

            # Приоритет High: не проверять блокировку для API
            if not use_api and is_blocked(content, is_json=False):
                logger.warning("Страница заблокирована. Переключение на Playwright.")
                if USE_PLAYWRIGHT:
                    return fetch_with_playwright(url)
                return None

            soup = BeautifulSoup(content, 'lxml')
            if not use_api and not soup.find(string=re.compile("competition", re.I)):
                logger.warning("Страница загружена, но не содержит упоминаний соревнований.")
                if attempt == RETRY_ATTEMPTS:
                    logger.error("Все попытки исчерпаны. Возможно, требуется рендеринг JS.")
                    if USE_PLAYWRIGHT:
                        return fetch_with_playwright(url)
                time.sleep(min(delay * (2 ** attempt), MAX_DELAY))
                continue

            logger.info(f"Успешно загружена страница: {url}")
            logger.debug(f"Hash ответа: {hashlib.md5(content.encode()).hexdigest()}")
            return content

        except requests.RequestException as e:
            logger.error(f"Ошибка при загрузке {url} (попытка {attempt}): {e}")
            if attempt == RETRY_ATTEMPTS:
                if USE_PLAYWRIGHT and not use_api:  # Только для HTML
                    return fetch_with_playwright(url)
                return None
            time.sleep(min(delay * (2 ** (attempt - 1)), MAX_DELAY) + (0.1 * (attempt % 3)))

    return None

def fetch_with_playwright(url: str) -> Optional[str]:
    """
    Загрузка страницы с использованием headless-браузера для обхода JS-рендеринга.
    Только для HTML-страниц.
    """
    logger.info(f"Загрузка через Playwright: {url}")
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            context = browser.new_context(
                user_agent=HEADERS["User-Agent"],
                viewport={'width': 1920, 'height': 1080}
            )
            context.set_extra_http_headers(HEADERS)
            page = context.new_page()
            page.goto(url, timeout=REQUEST_TIMEOUT * 1000)

            try:
                page.wait_for_selector("div[data-testid='competition-card'], [data-competition-id']", timeout=5000)
            except PlaywrightTimeoutError:
                logger.warning("Таймаут ожидания селекторов, продолжаем с текущим контентом.")

            content = page.content()
            browser.close()

            if is_blocked(content, is_json=False):
                logger.error("Даже Playwright получил заблокированный ответ.")
                return None

            logger.info(f"Успешно загружена страница через Playwright: {url}")
            return content
    except PlaywrightTimeoutError:
        logger.error("Playwright: таймаут при загрузке страницы.")
    except Exception as e:
        logger.error(f"Ошибка Playwright: {e}")
    return None

def parse_competitions_from_html(html: str) -> List[Dict[str, str]]:
    """
    Парсинг HTML с обновлёнными селекторами и улучшенной логикой.
    """
    soup = BeautifulSoup(html, 'lxml')
    competitions = []

    # Уточнённые селекторы
    card_selectors = [
        'div[data-testid="competition-card"]',
        'article[data-role="competition-item"]',
        'div[data-competition-id]',
        'div.competition-list-item',
        'div.card-body'
    ]

    cards = None
    for selector in card_selectors:
        cards = soup.select(selector)
        if cards:
            logger.info(f"Использован CSS-селектор: {selector}")
            break

    if not cards:
        logger.warning("Не найдено ни одной карточки соревнования.")
        return []

    for card in cards:
        try:
            title_tag = (
                card.find('h3') or
                card.find('a', class_=re.compile(r'title|name', re.I)) or
                card.find('a', href=re.compile(r'/competitions/[\w-]+$'))
            )
            title = title_tag.get_text(strip=True) if title_tag else "Неизвестно"

            prize_tag = None
            prize_text = None
            for tag in ['div', 'span']:
                prize_tag = card.find(tag, string=re.compile(r'prize|award', re.I))
                if prize_tag and prize_tag.parent:
                    prize_text = prize_tag.parent.get_text(strip=True)
                    break
            if not prize_text:
                prize_tag = card.find(['div', 'span'], string=re.compile(r'\$|ZAR', re.I))
                prize_text = prize_tag.get_text(strip=True) if prize_tag else "Не указан"
            prize = re.sub(r'\s+', ' ', prize_text).strip()

            end_date_tag = card.find(['div', 'span'], string=re.compile(r'ends? on|deadline', re.I))
            end_date = end_date_tag.get_text(strip=True) if end_date_tag else "Не указан"
            start_date = "Не указан"

            competitions.append({
                'название соревнования': title,
                'призовой фонд': prize,
                'старт': start_date,
                'финиш': end_date
            })
        except Exception as e:
            logger.warning(f"Ошибка при парсинге карточки: {e}")
            continue

    return competitions

def fetch_competitions_via_api() -> List[Dict[str, str]]:
    """
    Получение данных через API с валидацией, пагинацией и ограничением по MAX_API_PAGES.
    Приоритет Medium: ограничение числа страниц.
    """
    if not API_ENDPOINT:
        logger.info("API_ENDPOINT не задан — пропуск API-режима.")
        return []

    competitions = []
    page = 1
    total_expected = None

    while page <= MAX_API_PAGES:  # Приоритет Medium: ограничение
        url = f"{API_ENDPOINT}?page={page}&limit={API_PAGE_SIZE}"
        logger.info(f"Запрос к API: {url}")
        content = fetch_page(url, use_api=True)
        if not content:
            logger.warning(f"API не ответил на странице {page}")
            break

        try:
            data = json.loads(content)
            if not isinstance(data, dict):
                logger.warning("Ответ API: ожидается объект, получено нечто иное.")
                break

            items = data.get('competitions') or data.get('data', [])
            if not isinstance(items, list):
                logger.warning(f"Поле 'competitions' или 'data' не является списком: {type(items)}")
                break

            if total_expected is None:
                total_expected = data.get('total')
                if total_expected:
                    logger.debug(f"Всего соревнований: {total_expected}")

            new_items = 0
            for item in items:
                if not isinstance(item, dict):
                    continue
                competitions.append({
                    'название соревнования': str(item.get('title', 'Неизвестно') or 'Неизвестно'),
                    'призовой фонд': str(item.get('prize_amount', 'Не указан') or 'Не указан'),
                    'старт': str(item.get('start_date', 'Не указан') or 'Не указан'),
                    'финиш': str(item.get('end_date', 'Не указан') or 'Не указан')
                })
                new_items += 1

            logger.info(f"Получено {new_items} соревнований через API (страница {page})")

            if not items or data.get('is_last_page', False) or (total_expected and len(competitions) >= total_expected):
                break

            page += 1

        except json.JSONDecodeError:
            logger.warning("Ответ API не является валидным JSON")
            break
        except Exception as e:
            logger.error(f"Ошибка при обработке ответа API: {e}")
            break

    return competitions

def save_data(data: List[Dict[str, str]], filename: str):
    """
    Сохранение данных в CSV с проверкой прав записи и успешности операции.
    """
    try:
        df = pd.DataFrame(data)
        if df.empty:
            logger.warning("Нет данных для сохранения — CSV не будет создан.")
            return

        filepath = os.path.join(output_dir, filename)

        if not os.access(output_dir, os.W_OK):
            logger.error(f"Нет прав на запись в директорию: {output_dir}")
            return

        df.to_csv(filepath, index=False, encoding='utf-8-sig')

        if not os.path.exists(filepath) or os.stat(filepath).st_size == 0:
            logger.error(f"Файл сохранён, но он отсутствует или пуст: {filepath}")
            return

        logger.info(f"Сохранено {len(df)} записей в '{filepath}'")
    except Exception as e:
        logger.error(f"Ошибка при записи в CSV: {e}")

def save_stats(stats: Dict[str, int], filename: str):
    """
    Сохранение статистики с обработкой ошибок.
    """
    try:
        filepath = os.path.join(additional_dir, filename)
        with open(filepath, 'w', encoding='utf-8') as f:
            for k, v in stats.items():
                f.write(f"{k}: {v}\n")
        logger.info(f"Статистика сохранена в '{filepath}'")
    except Exception as e:
        logger.error(f"Ошибка при записи статистики: {e}")

def crawl_zindi():
    """
    Основная функция для сбора данных о соревнованиях.
    Сначала пытаемся использовать API, если не получается — парсим HTML с fallback на Playwright.
    """
    start_time = time.time()
    logger.info("Запуск сбора данных о соревнованиях на Zindi Africa")

    all_competitions = []

    # Попытка 1: API
    logger.info("Попытка получить данные через API...")
    api_competitions = fetch_competitions_via_api()
    if api_competitions:
        all_competitions = api_competitions
        logger.info(f"Успешно получено {len(api_competitions)} соревнований через API.")
    else:
        # Попытка 2: HTML с Playwright fallback
        logger.info("API не сработало. Переход к парсингу HTML...")
        for page_num in range(1, MAX_PAGES + 1):
            url = f"{BASE_URL}{COMPETITIONS_ENDPOINT}?page={page_num}"
            logger.info(f"Парсинг страницы {page_num}: {url}")
            html = fetch_page(url, use_api=False)
            if not html:
                logger.warning(f"Пропуск страницы {page_num} из-за ошибки загрузки.")
                continue

            competitions = parse_competitions_from_html(html)
            logger.info(f"Найдено {len(competitions)} соревнований на странице {page_num}.")
            all_competitions.extend(competitions)

            delay = min(INITIAL_DELAY * (2 ** (page_num % 3)), MAX_DELAY)
            logger.debug(f"Задержка перед следующим запросом: {delay} сек.")
            time.sleep(delay)

    # Удаление дубликатов
    if all_competitions:
        df_before = len(all_competitions)
        df = pd.DataFrame(all_competitions).drop_duplicates(subset=['название соревнования'])
        all_competitions = df.to_dict('records')
        duplicates_removed = df_before - len(all_competitions)
        logger.info(f"Удалено дубликатов: {duplicates_removed}")

    # Сохранение результатов
    if all_competitions:
        save_data(all_competitions, "zindi_africa.csv")
    else:
        logger.warning("Ни одного соревнования не найдено.")

    # Сохранение статистики
    stats = {
        'total_competitions': len(all_competitions),
        'pages_crawled': MAX_PAGES if not api_competitions else 0,
        'status': 'success' if all_competitions else 'no_data',
        'execution_time_sec': round(time.time() - start_time, 2),
        'api_pages_fetched': len(api_competitions) // 50 + 1 if api_competitions else 0  # Пример метрики
    }
    save_stats(stats, "crawl_stats.txt")

    # Алерт при нулевых результатах
    if len(all_competitions) == 0:
        logger.critical("ВНИМАНИЕ: Никакие соревнования не были найдены. Возможно, изменилась структура сайта или требуется обновление селекторов.")

# Health-check endpoint для контейнеров
def health_check():
    logger.info("Health check: OK")
    return True

if __name__ == "__main__":
    health_check()
    crawl_zindi()