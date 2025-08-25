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
API_ENDPOINT = os.getenv("ZINDI_API_ENDPOINT", "https://api.zindi.africa/v1/competitions")  # Гипотетический API
MAX_PAGES = int(os.getenv("MAX_PAGES", "5"))
REQUEST_TIMEOUT = int(os.getenv("REQUEST_TIMEOUT", "10"))
INITIAL_DELAY = float(os.getenv("INITIAL_DELAY", "1"))
MAX_DELAY = float(os.getenv("MAX_DELAY", "10"))
RETRY_ATTEMPTS = int(os.getenv("RETRY_ATTEMPTS", "3"))

HEADERS = {
    "User-Agent": os.getenv(
        "USER_AGENT",
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/114.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
    "Referer": BASE_URL,
    "Origin": BASE_URL
}


def is_blocked(html_content: str) -> bool:
    """
    Проверка на признаки блокировки: капча, доступ запрещён, слишком короткий ответ.
    """
    blocked_indicators = [
        "captcha", "recaptcha", "access denied", "you are temporarily blocked",
        "robot check", "suspicious activity", "not a robot", "cloudflare"
    ]
    content_lower = html_content.lower()
    if len(html_content.strip()) < 500:
        logger.warning("HTML слишком короткий — возможно, блокировка.")
        return True
    for indicator in blocked_indicators:
        if indicator in content_lower:
            logger.warning(f"Обнаружен признак блокировки: {indicator}")
            return True
    return False


def fetch_page(url: str, headers: Dict[str, str], use_api: bool = False) -> Optional[str]:
    """
    Получение страницы: сначала пробуем API (если доступен), иначе — HTML.
    С экспоненциальной задержкой и обработкой ошибок.
    """
    for attempt in range(1, RETRY_ATTEMPTS + 1):
        try:
            if use_api:
                # Попытка получить данные через API
                params = {"page": 1, "limit": 50}  # Пример параметров
                response = requests.get(url, headers=headers, timeout=REQUEST_TIMEOUT, params=params)
            else:
                response = requests.get(url, headers=headers, timeout=REQUEST_TIMEOUT)

            if response.status_code == 429:
                delay = min(INITIAL_DELAY * (2 ** (attempt - 1)), MAX_DELAY)
                logger.warning(f"Получен статус 429 Too Many Requests. Пауза на {delay} сек.")
                time.sleep(delay)
                continue
            elif response.status_code == 403 or response.status_code == 401:
                logger.error(f"Доступ запрещён (HTTP {response.status_code}). Возможно, требуется авторизация.")
                return None
            elif response.status_code != 200:
                logger.error(f"HTTP {response.status_code} при загрузке {url}")
                return None

            response.encoding = 'utf-8'
            content = response.text

            if is_blocked(content):
                logger.error("Запрос заблокирован. Остановка парсинга.")
                return None

            logger.info(f"Успешно загружена страница: {url}")
            return content

        except requests.RequestException as e:
            logger.error(f"Ошибка при загрузке {url} (попытка {attempt}): {e}")
            if attempt == RETRY_ATTEMPTS:
                return None
            delay = min(INITIAL_DELAY * (2 ** (attempt - 1)), MAX_DELAY)
            time.sleep(delay)

    return None


def parse_competitions_from_html(html: str) -> List[Dict[str, str]]:
    """
    Парсинг HTML-страницы с возможными fallback-селекторами.
    """
    soup = BeautifulSoup(html, 'html.parser')
    competitions = []

    # Попробуем несколько возможных селекторов
    card_selectors = [
        'div.competition-card',
        'div.card[data-competition-id]',
        'div[data-role="competition-item"]',
        'article',  # Общие теги
        'div.column',  # Распространённый класс на Zindi
    ]

    cards = None
    for selector in card_selectors:
        if '.' in selector:
            class_name = selector.split('.')[-1]
            cards = soup.find_all(class_=class_name)
        elif '[' in selector:
            cards = soup.find_all(attrs={k: v for k, v in [pair.split('=') for pair in re.findall(r'(\w+)="([^"]+)"', selector)]})
        else:
            cards = soup.find_all(selector)
        if cards:
            logger.info(f"Использован селектор: {selector}")
            break

    if not cards:
        logger.warning("Не найдено ни одной карточки соревнования по известным селекторам.")
        return []

    for card in cards:
        try:
            title_tag = (
                card.find('h3') or
                card.find('a', class_='title') or
                card.find('a', {'href': re.compile(r'/competitions/')})
            )
            title = title_tag.get_text(strip=True) if title_tag else "Неизвестно"

            prize_tag = (
                card.find('div', class_='prize') or
                card.find('span', class_='prize') or
                card.find(string=re.compile(r"\\$|ZAR|prize", re.I))
            )
            prize = prize_tag.parent.get_text(strip=True) if hasattr(prize_tag, 'parent') else (
                prize_tag.strip() if isinstance(prize_tag, str) else "Не указан"
            )

            # Поиск дат
            date_tags = card.find_all(['div', 'span'], class_=re.compile(r'date|time', re.I))
            dates = [tag.get_text(strip=True) for tag in date_tags if tag.get_text(strip=True)]
            start_date = dates[0] if len(dates) >= 1 else "Не указан"
            end_date = dates[1] if len(dates) >= 2 else "Не указан"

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
    Попытка получить данные через API (если доступно).
    """
    competitions = []
    for page in range(1, MAX_PAGES + 1):
        url = f"{API_ENDPOINT}?page={page}&limit=50"
        logger.info(f"Запрос к API: {url}")
        content = fetch_page(url, HEADERS, use_api=True)
        if not content:
            logger.warning(f"API не ответил на странице {page}")
            continue

        try:
            data = json.loads(content)
            items = data.get('competitions', data.get('data', []))
            for item in items:
                competitions.append({
                    'название соревнования': item.get('title', 'Неизвестно'),
                    'призовой фонд': str(item.get('prize_amount', 'Не указан')),
                    'старт': item.get('start_date', 'Не указан'),
                    'финиш': item.get('end_date', 'Не указан')
                })
            logger.info(f"Получено {len(items)} соревнований через API (страница {page})")
        except json.JSONDecodeError:
            logger.warning("Ответ API не является валидным JSON")
            return []

    return competitions


def save_data(data: List[Dict[str, str]], filename: str):
    """
    Сохранение данных в CSV с обработкой ошибок.
    """
    try:
        df = pd.DataFrame(data)
        filepath = os.path.join(output_dir, filename)
        df.to_csv(filepath, index=False, encoding='utf-8-sig')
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
    Сначала пытаемся использовать API, если не получается — парсим HTML.
    """
    all_competitions = []

    # Попытка 1: API
    logger.info("Попытка получить данные через API...")
    api_competitions = fetch_competitions_via_api()
    if api_competitions:
        all_competitions = api_competitions
    else:
        # Попытка 2: HTML
        logger.info("API не сработало. Переход к парсингу HTML...")
        for page_num in range(1, MAX_PAGES + 1):
            url = f"{BASE_URL}{COMPETITIONS_ENDPOINT}?page={page_num}"
            logger.info(f"Парсинг страницы {page_num}: {url}")
            html = fetch_page(url, HEADERS, use_api=False)
            if not html:
                logger.warning(f"Пропуск страницы {page_num} из-за ошибки загрузки.")
                continue

            competitions = parse_competitions_from_html(html)
            logger.info(f"Найдено {len(competitions)} соревнований на странице {page_num}.")
            all_competitions.extend(competitions)

            # Экспоненциальная задержка
            delay = min(INITIAL_DELAY * (2 ** (page_num % 3)), MAX_DELAY)
            logger.debug(f"Задержка перед следующим запросом: {delay} сек.")
            time.sleep(delay)

    # Сохранение результатов
    if all_competitions:
        save_data(all_competitions, "zindi_africa.csv")
    else:
        logger.warning("Ни одного соревнования не найдено.")

    # Сохранение статистики
    stats = {
        'total_competitions': len(all_competitions),
        'pages_crawled': MAX_PAGES,
        'status': 'success' if all_competitions else 'no_data'
    }
    save_stats(stats, "crawl_stats.txt")


if __name__ == "__main__":
    crawl_zindi()