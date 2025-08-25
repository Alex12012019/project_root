from playwright.sync_api import sync_playwright
from bs4 import BeautifulSoup

def parse_page(html_content):
    """
    Парсит HTML и извлекает нужные данные.
    """
    soup = BeautifulSoup(html_content, 'html.parser')
    data = {}

    title_tag = soup.find('title')
    data['title'] = title_tag.get_text(strip=True) if title_tag else None

    meta_author = soup.find('meta', attrs={'name': 'author'})
    meta_keywords = soup.find('meta', attrs={'name': 'keywords'})
    meta_description = soup.find('meta', attrs={'name': 'description'})
    meta_copyright = soup.find('meta', attrs={'name': 'copyright'})

    data['author'] = meta_author['content'] if meta_author else None
    data['keywords'] = meta_keywords['content'] if meta_keywords else None
    data['description'] = meta_description['content'] if meta_description else None
    data['copyright'] = meta_copyright['content'] if meta_copyright else None

    # CSS
    css_links = [link['href'].strip() for link in soup.find_all('link', rel='stylesheet') if link.get('href')]
    data['css_files'] = css_links

    # JS
    js_files = [script['src'].strip() for script in soup.find_all('script', src=True)]
    data['js_files'] = js_files

    # Иконки
    icons = [link['href'].strip() for link in soup.find_all('link', rel=lambda x: x and 'icon' in x.lower()) if link.get('href')]
    data['icons'] = icons

    return data


def wait_and_get_page_content_playwright(url, wait_selector="#app", timeout=30000):
    with sync_playwright() as p:
        # Запускаем браузер (chromium, firefox, webkit)
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()

        try:
            page.goto(url)
            page.wait_for_selector(wait_selector, timeout=timeout)
            html = page.content()  # Получаем HTML после рендеринга
            browser.close()
            return html
        except Exception as e:
            print(f"Ошибка: {e}")
            browser.close()
            return None

# Использование
html = wait_and_get_page_content_playwright("https://zindi.africa", "#app")
if html:
    result = parse_page(html)
    print("Заголовок:", result['title'])