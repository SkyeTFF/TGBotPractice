# МОДУЛЬ ИНТЕГРАЦИИ С БАЗОЙ ЗНАНИЙ

import os
import hashlib
import time
from urllib.parse import urljoin
from pathlib import Path
from dotenv import load_dotenv
from bs4 import BeautifulSoup

from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC

from yandex_assistant.assistant_manager import upload_knowledge_base_file, get_short_path_name

load_dotenv()

current_dir = Path(__file__).resolve().parent
root_dir = current_dir

for parent in current_dir.parents:
    if (parent / ".env").exists():
        root_dir = parent
        break

DOWNLOADS_DIR = root_dir / "parser" / "downloads"
DOWNLOADS_DIR.mkdir(parents=True, exist_ok=True)

safe_downloads_str = get_short_path_name(str(DOWNLOADS_DIR))
HASH_FILE = Path(safe_downloads_str) / "docs_hash.txt"

print(f"[PARSER] Путь для сохранения слепков зафиксирован: {DOWNLOADS_DIR}")

def init_webdriver() -> webdriver.Chrome:
    """
    Функция, которая инициализирует и настраивает фоновый веб-драйвер Chrome.
    """
    chrome_options = Options()
    chrome_options.add_argument("--headless=new")  # Стабильный фоновый режим в Windows
    chrome_options.add_argument("--disable-gpu")
    chrome_options.add_argument("--window-size=1920,1080")
    chrome_options.add_argument("user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36")

    try:
        driver = webdriver.Chrome(options=chrome_options)
        return driver
    except Exception as e:
        print(f"[PARSER CRITICAL] Ошибка запуска нативного Chrome в Windows: {e}")
        raise e


def get_content_hash(text: str) -> str:
    """
    Функция, которая генерирует MD5 хэш текста для отслеживания изменений.
    """
    return hashlib.md5(text.encode("utf-8")).hexdigest()


def parse_bitrix_docs() -> str:
    """
    Функция, которая сканирует apidocs.bitrix24.ru, находит ссылки в меню навигации
    и последовательно собирает текстовое содержимое со всех страниц документации.
    """
    driver = init_webdriver()
    base_url = "https://apidocs.bitrix24.ru/"
    all_extracted_text = []
    
    try:
        print(f"[PARSER] Подключение к главной странице {base_url} для сбора карты сайта...")
        driver.get(base_url)

        WebDriverWait(driver, 15).until(
            EC.presence_of_element_located((By.TAG_NAME, "main"))
        )

        soup = BeautifulSoup(driver.page_source, "html.parser")
        target_links = set()
        nav_elements = soup.find_all(["nav", "aside"])
        if not nav_elements:
            nav_elements = [soup]

        for nav in nav_elements:
            for link in nav.find_all("a", href=True):
                href = link["href"]
                if href.startswith("/") or base_url in href:
                    if "#" in href and href.split("#")[0] == "":
                        continue
                    
                    full_url = urljoin(base_url, href).split("#")[0] # Отсекаем хэш-якоря
                    target_links.add(full_url)

        links_to_crawl = sorted(list(target_links))
        if base_url not in links_to_crawl:
            links_to_crawl.insert(0, base_url)

        print(f"[PARSER] Найдено {len(links_to_crawl)} страниц для обхода. Начинаем сбор данных...")

        for index, url in enumerate(links_to_crawl, start=1):
            try:
                print(f"[PARSER] [{index}/{len(links_to_crawl)}] Парсинг страницы: {url}")
                driver.get(url)
                time.sleep(1.5)
                
                WebDriverWait(driver, 10).until(
                    EC.presence_of_element_located((By.TAG_NAME, "main"))
                )

                page_soup = BeautifulSoup(driver.page_source, "html.parser")
                main_content = page_soup.find("main") or page_soup.find(id="content")
                
                if main_content:
                    for el in main_content(["script", "style", "nav", "aside", "footer", "header"]):
                        el.decompose()
                    
                    page_text = main_content.get_text(separator="\n", strip=True)
                    
                    formatted_page = f"SOURCE URL: {url}\nCONTENT:\n{page_text}"
                    all_extracted_text.append(formatted_page)
                    
            except Exception as page_error:
                print(f"[PARSER WARNING] Не удалось обработать страницу {url}: {page_error}")
                continue

    except Exception as e:
        print(f"[PARSER ERROR] Критическая ошибка при работе многостраничного парсера: {e}")
    finally:
        driver.quit()

    return "\n\n==================== NEW DOCUMENT PAGE ====================\n\n".join(all_extracted_text)


def check_and_update_knowledge() -> None:
    """
    Функция-оркестратор контроля уникальности и отправки данных в Yandex Cloud.
    """
    print("[PARSER] Запуск многостраничного парсинга документации Битрикс24...")
    
    fresh_text = parse_bitrix_docs()
    
    if not fresh_text.strip() or len(fresh_text) < 200:
        print("[PARSER] Собрано слишком мало данных. Отмена обновления.")
        return

    new_hash = get_content_hash(fresh_text)
    old_hash = ""

    if HASH_FILE.exists():
        with open(HASH_FILE, "r", encoding="utf-8") as f:
            old_hash = f.read().strip()

    if new_hash == old_hash:
        print("[PARSER] Документация не изменялась. Локальная база FAISS актуальна.")
        return

    print("[PARSER] Обнаружены новые данные API! Перезапись файлов...")

    output_path = DOWNLOADS_DIR / "bitrix_api_knowledge.txt"
    with open(output_path, "w", encoding="utf-8") as f:
        f.write(fresh_text)

    upload_success = upload_knowledge_base_file(str(output_path))
    
    if upload_success:
        with open(HASH_FILE, "w", encoding="utf-8") as f:
            f.write(new_hash)
        print("[PARSER] Локальная база знаний успешно переиндексирована силами CPU (FAISS).")
    else:
        print("[PARSER ERROR] Файл сохранен локально, но произошел сбой при создании векторов в yandex_assistant.")
