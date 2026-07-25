# ГЛАВНЫЙ МОДУЛЬ

import sys
from database.db_manager import init_db
from parser.bitrix_parser import check_and_update_knowledge
from bot.telegram_interface import run_bot

def main():
    print("="*50)
    print("ЗАПУСК СИСТЕМЫ ПОДДЕРЖКИ РАЗРАБОТЧИКОВ БИТРИКС24")
    print("="*50)

    try:
        init_db() 
        check_and_update_knowledge()
        run_bot()

    except KeyboardInterrupt:
        print("\n[MAIN] Бот остановлен пользователем.")
        sys.exit(0)
    except Exception as e:
        print(f"\n[КРИТИЧЕСКАЯ ОШИБКА ПРИ СТАРТЕ]: {e}")
        sys.exit(1)

if __name__ == "__main__":
    main()
