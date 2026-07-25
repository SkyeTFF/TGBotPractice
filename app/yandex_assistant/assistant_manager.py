# МОДУЛЬ ИНТЕГРАЦИИ С АССИСТЕНОТМ

import os
from dotenv import load_dotenv
import ctypes
import json
import asyncio
import ssl
import urllib.request
import urllib.error
from pathlib import Path

from langchain_text_splitters import RecursiveCharacterTextSplitter
from sentence_transformers import SentenceTransformer
import faiss
import numpy as np
import pickle

def get_short_path_name(long_path_str: str) -> str:
    """
    Преобразует длинный путь Windows с кириллицей и пробелами в короткий формат 8.3 (DOS).
    """
    buf = ctypes.create_unicode_buffer(1024)
    if os.name == 'nt':
        ctypes.windll.kernel32.GetShortPathNameW(long_path_str, buf, 1024)
        return buf.value
    return long_path_str

load_dotenv()
YANDEX_API_KEY = os.getenv("YANDEX_API_KEY")
YANDEX_FOLDER_ID = os.getenv("YANDEX_FOLDER_ID")

current_dir = Path(__file__).resolve().parent
root_dir = current_dir

for parent in current_dir.parents:
    if (parent / ".env").exists():
        root_dir = parent
        break

DOWNLOADS_DIR = root_dir / "parser" / "downloads"
DOWNLOADS_DIR.mkdir(parents=True, exist_ok=True)

safe_downloads_str = get_short_path_name(str(DOWNLOADS_DIR))

FAISS_INDEX_PATH = os.path.join(safe_downloads_str, "faiss_index.index")
CHUNKS_PATH = os.path.join(safe_downloads_str, "chunks.pkl")

print(f"[LOCAL RAG] Путь к базе FAISS успешно зафиксирован: {FAISS_INDEX_PATH}")
print(" [LOCAL RAG] Загрузка локальной модели эмбеддингов...")
embedding_model = SentenceTransformer("sentence-transformers/all-MiniLM-L6-v2")

def upload_knowledge_base_file(file_path: str) -> bool:
    """
    Функция, которая нарезает локальный файл на чанки, превращает в векторы 
    через CPU и сохраняет локальную базу FAISS на диск в WSL.
    """
    native_file_path = Path(file_path)
    if not native_file_path.exists():
        print(f"[LOCAL RAG] Файл не найден: {native_file_path}")
        return False

    try:
        print("[LOCAL RAG] Разбиение документации на смысловые абзацы...")
        with open(native_file_path, "r", encoding="utf-8") as f:
            raw_text = f.read()

        text_splitter = RecursiveCharacterTextSplitter(chunk_size=1000, chunk_overlap=200)
        chunks = text_splitter.split_text(raw_text)

        print(f"[LOCAL RAG] Создано {len(chunks)} чанков. Генерация векторов...")
        embeddings = embedding_model.encode(chunks, show_progress_bar=False)
        
        dimension = embeddings.shape[1]
        index = faiss.IndexFlatL2(dimension)
        index.add(np.array(embeddings).astype("float32"))

        faiss.write_index(index, FAISS_INDEX_PATH)
        with open(CHUNKS_PATH, "wb") as f:
            pickle.dump(chunks, f)

        print("[LOCAL RAG] Локальная база знаний успешно обновлена на Windows!")
        return True
    except Exception as e:
        print(f"[LOCAL RAG ERROR] Ошибка создания локальной базы: {e}")
        return False

def get_local_context(user_query: str, k: int = 3) -> str:
    """
    Функция-поиск контекста в локальной базе FAISS.
    """
    if not os.path.exists(FAISS_INDEX_PATH) or not os.path.exists(CHUNKS_PATH):
        return ""
    try:
        index = faiss.read_index(FAISS_INDEX_PATH)
        with open(CHUNKS_PATH, "rb") as f:
            chunks = pickle.load(f)
        query_vector = embedding_model.encode([user_query]).astype("float32")
        _, indices = index.search(query_vector, k)
        return "\n---\n".join([chunks[idx] for idx in indices[0] if idx != -1])
    except Exception as e:
        print(f"[RAG ERROR] {e}"); return ""

class NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """
    Кастомный обработчик, который запрещает автоматический редирект с POST на GET.
    """
    def redirect_request(self, req, fp, code, msg, hdrs, newurl):
        return None

def _sync_post_to_yandex_gpt(url: str, payload_bytes: bytes, headers: dict) -> str:
    """
    Выполняет жесткий сокетный POST-запрос к YandexGPT на уровне ядра ОС.
    """
    context = ssl._create_unverified_context()
    https_handler = urllib.request.HTTPSHandler(context=context)
    
    proxy_handler = urllib.request.ProxyHandler({})
    
    no_redirect_handler = NoRedirectHandler()
    
    opener = urllib.request.build_opener(proxy_handler, https_handler, no_redirect_handler)
    
    req = urllib.request.Request(url, data=payload_bytes, headers=headers, method="POST")
    
    with opener.open(req, timeout=45) as response:
        resp_data = response.read().decode("utf-8")
        resp_json = json.loads(resp_data)
        return resp_json["result"]["alternatives"][0]["message"]["text"].strip()

async def ask_assistant(user_query: str, chat_history: list = None) -> str:
    """
    Функция-запрос к YandexGPT с локальным RAG-контекстом.
    """
    if not YANDEX_API_KEY or not YANDEX_FOLDER_ID:
        return "[Ошибка конфигурации ИИ: проверьте переменные окружения в .env]"

    context_documents = get_local_context(user_query, k=3)

    system_text = (
        "Ты — технический ассистент для разработчиков по API Bitrix24. "
        "Отвечай кратко, понятно и только на основе предоставленного ниже текста документации.\n\n"
        f"ДОКУМЕНТАЦИЯ ДЛЯ ОТВЕТА:\n{context_documents}"
    )

    messages = [{"role": "system", "text": system_text}]

    if chat_history and isinstance(chat_history, list):
        for msg in chat_history:
            if isinstance(msg, dict):
                messages.append({"role": msg.get("role", "user"), "text": msg.get("text", "")})
            elif hasattr(msg, "role") and hasattr(msg, "text"):
                messages.append({"role": getattr(msg, "role", "user"), "text": getattr(msg, "text", "")})

    messages.append({"role": "user", "text": user_query})

    payload = {
        "modelUri": f"gpt://{YANDEX_FOLDER_ID.strip()}/yandexgpt/latest",
        "completionOptions": {"stream": False, "temperature": 0.2, "maxTokens": 2000},
        "messages": messages
    }

    url = "https://ai.api.cloud.yandex.net/foundationModels/v1/completion"
    
    clean_api_key = YANDEX_API_KEY.replace('\r', '').replace('\n', '').strip()
    clean_folder_id = YANDEX_FOLDER_ID.replace('\r', '').replace('\n', '').strip()

    headers = {
        "Authorization": f"Api-Key {clean_api_key}",
        "x-folder-id": clean_folder_id,
        "Content-Type": "application/json"
    }

    try:
        payload_bytes = json.dumps(payload, ensure_ascii=False).encode("utf-8")     
        return await asyncio.to_thread(_sync_post_to_yandex_gpt, url, payload_bytes, headers)
        
    except urllib.error.HTTPError as e:
        err_body = e.read().decode("utf-8", errors="ignore")
        print(f"\n[YANDEX GPT DETAILED ERROR]: Код {e.code}")
        print(f"Ответ сервера: {err_body}\n")
        return f"Ошибка Yandex API (Код: {e.code}). Подробности в консоли."
    except Exception as e:
        print(f"[YANDEX GPT CRITICAL ERROR]: {e}")
        return "Внутренняя ошибка сети Windows при генерации ответа YandexGPT."
