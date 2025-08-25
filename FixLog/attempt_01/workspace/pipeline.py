import os
import requests
from bs4 import BeautifulSoup
import pandas as pd
import time
import logging
from typing import List, Dict

# Настройка логирования
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler('./additional/zindi_crawler.log', encoding='utf-8'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

# Создание директорий
os.makedirs('./output', exist_ok=True)
os.makedirs('./additional', exist_ok=True)

def fetch_page(url: str, headers: Dict[str, str]) -> str:
    """Получение HTML-страницы по URL."""
    try:
        response = requests.get(url, headers=headers, timeout=10)
        response.raise_for_status()
        response.encoding = 'utf-8'  # Явно задаём кодировку
        logger.info(f"Успешно загружена страница: {url}")
        return response.text
    except requests.RequestException as e:
        logger.error(f"Ошибка при загрузке {url}: {e}")
        return ""

def parse_competitions(html: str) -> List[Dict[str, str]]:
    """Парсинг информации о соревнованиях с HTML."""
    soup = BeautifulSoup(html, 'lxml')
    competitions = []

    # Находим все карточки соревнований
    for card in soup.find_all('div', class_='contest-card'):  # Уточнённый селектор
        try:
            title_tag = card.find('h3') or card.find('a', class_='title')
            title = title_tag.get_text(strip=True) if title_tag else "Неизвестно"

            prize_tag = card.find('div', class_='prize') or card.find('span', class_='prize')
            prize = prize_tag.get_text(strip=True) if prize_tag else "Не указан"

            dates = card.find_all('div', class_='date') or card.find_all('span', class_='date')
            start_date = "Не указан"
            end_date = "Не указан"
            if len(dates) >= 1:
                start_date = dates[0].get_text(strip=True)
            if len(dates) >= 2:
                end_date = dates[1].get_text(strip=True)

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

def crawl_zindi(base_url: str = "https://zindi.africa", max_pages: int = 5):
    """Основная функция для обхода сайта Zindi и сбора данных."""
    all_competitions = []
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/114.0.0.0 Safari/537.36"
    }

    for page_num in range(1, max_pages + 1):
        url = f"{base_url}/competitions?page={page_num}"
        logger.info(f"Парсинг страницы {page_num}: {url}")
        html = fetch_page(url, headers)

        if not html:
            logger.warning(f"Пропуск страницы {page_num} из-за ошибки загрузки.")
            continue

        competitions = parse_competitions(html)
        logger.info(f"Найдено {len(competitions)} соревнований на странице {page_num}.")
        all_competitions.extend(competitions)

        time.sleep(1)  # Снижаем нагрузку на сервер

    # Сохранение в CSV
    if all_competitions:
        df = pd.DataFrame(all_competitions)
        df.to_csv('./output/zindi_africa.csv', index=False, encoding='utf-8-sig')
        logger.info(f"Сохранено {len(df)} записей в './output/zindi_africa.csv'")
    else:
        logger.warning("Ни одного соревнования не найдено.")

    # Сохранение статистики
    stats = {
        'total_competitions': len(all_competitions),
        'pages_crawled': max_pages
    }
    with open('./additional/crawl_stats.txt', 'w', encoding='utf-8') as f:
        for k, v in stats.items():
            f.write(f"{k}: {v}\n")
    logger.info("Статистика сохранена в './additional/crawl_stats.txt'")

if __name__ == "__main__":
    crawl_zindi(base_url="https://zindi.africa", max_pages=5)