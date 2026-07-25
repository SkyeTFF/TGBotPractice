# МОДУЛЬ ИНТЕГРАЦИИ С TELEGRAM

import os
import tempfile
from pathlib import Path
import httpx
from dotenv import load_dotenv
from telegram import Update
from telegram.ext import Application, CommandHandler, MessageHandler, filters, ContextTypes
from telegram.constants import ChatAction

from database.db_manager import save_user, save_message_history, get_chat_history
from yandex_assistant.assistant_manager import ask_assistant

load_dotenv()
TELEGRAM_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
YANDEX_API_KEY = os.getenv("YANDEX_API_KEY")
YANDEX_FOLDER_ID = os.getenv("YANDEX_FOLDER_ID")

async def transcribe_voice(voice_bytes) -> str:
    """
    Функция, которая конвертирует аудио OGG/Opus в текст через Yandex SpeechKit.
    """

    if not YANDEX_API_KEY or not YANDEX_FOLDER_ID:
        return "[Ошибка: На сервере не сконфигурирован Yandex SpeechKit]"

    url = "https://stt.api.cloud.yandex.net/speech/v1/stt:recognize"
    
    headers = {
        "Authorization": f"Api-Key {YANDEX_API_KEY.strip()}",
        "x-folder-id": YANDEX_FOLDER_ID,
        "Content-Type": "audio/ogg; codecs=opus",
    }

    async with httpx.AsyncClient(verify=False, trust_env=False, timeout=30.0) as client:
        try:
            response = await client.post(url, headers=headers, content=voice_bytes)
            
            if response.status_code == 200:
                result_json = response.json()
                return result_json.get("result", "").strip()
            elif response.status_code in (401, 403):
                return "[Ошибка авторизации: Проверьте роли ai.speechkit.user и API-ключ в .env]"
            else:
                print(f"[SpeechKit Error {response.status_code}]: {response.text}")
                return f"[Сервис SpeechKit вернул ошибку: Код {response.status_code}]"
        except Exception as e:
            print(f"[SpeechKit Unexpected Error]: {e}")
            return f"[Внутренняя ошибка обработки голоса: {e}]"

async def start_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """
    Функция-обработчик команды /start.
    """
    user = update.effective_user
    save_user(user.id, user.username)
    
    welcome_text = (
        f"Привет, {user.first_name}! 🚀\n"
        f"Я чат-бот поддержки разработчиков по **API Bitrix24** на базе Yandex Assistant.\n\n"
        f"Задавайте мне вопросы **текстом** или **голосом**.\n"
        f"Я извлеку информацию из документации и выдам точный, краткий ответ."
    )
    await update.message.reply_text(welcome_text, parse_mode="Markdown")


async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """
    Функция-оркестратор текстовых и голосовых запросов разработчиков.
    """
    user_id = update.effective_user.id
    user_query = ""
    
    temp_dir = Path(tempfile.gettempdir())
    native_voice_path = temp_dir / "voice_bridge.ogg" 

    try:
        if update.message.voice:
            await context.bot.send_chat_action(chat_id=update.effective_chat.id, action=ChatAction.RECORD_VOICE)
            
            voice_file = await context.bot.get_file(update.message.voice.file_id)
            
            await voice_file.download_to_drive(custom_path=str(native_voice_path))
            
            with open(native_voice_path, "rb") as f:
                voice_bytes = f.read()
            
            if native_voice_path.exists():
                os.remove(native_voice_path)
            
            user_query = await transcribe_voice(voice_bytes)
            
            if user_query.startswith("[") or "ошибка" in user_query.lower():
                await update.message.reply_text(user_query)
                return
                
            await update.message.reply_text(f"🗣 _Распознано:_ \"{user_query}\"", parse_mode="Markdown")
        
        elif update.message.text:
            user_query = update.message.text
        else:
            return

        if not user_query.strip():
            await update.message.reply_text("Не удалось разобрать текст.")
            return

        await context.bot.send_chat_action(chat_id=update.effective_chat.id, action=ChatAction.TYPING)
        save_message_history(user_id=user_id, role="user", text=user_query)
        history = get_chat_history(user_id=user_id, limit=10)
        assistant_response = await ask_assistant(user_query=user_query, chat_history=history)
        save_message_history(user_id=user_id, role="assistant", text=assistant_response)
        await update.message.reply_text(assistant_response)

    except Exception as e:
        print(f"[TELEGRAM ENGINE ERROR]: {e}")
        if native_voice_path.exists():
            os.remove(native_voice_path)
        await update.message.reply_text("Произошла ошибка при обработке запроса на сервере Windows.")

def run_bot() -> None:
    """
    Функция, которая запускает бесконечноый цикл Telegram-бота.
    """
    print("[TELEGRAM] Инициализация бота...")
    application = Application.builder().token(TELEGRAM_TOKEN).build()

    application.add_handler(CommandHandler("start", start_command))
    application.add_handler(MessageHandler(filters.TEXT | filters.VOICE, handle_message))

    print("[TELEGRAM] Бот запущен и слушает порты...")
    application.run_polling()
