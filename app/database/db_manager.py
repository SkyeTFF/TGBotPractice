# МОДУЛЬ ИНТЕГРАЦИИ С БАЗОЙ ДАННЫХ POSTGRESQL

import os
from datetime import datetime
from typing import List, Optional
from dotenv import load_dotenv
from sqlalchemy import create_engine, ForeignKey, BigInteger, String, Text, DateTime, select
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship, sessionmaker

def load_env_config() -> None:
    """
    Функция, которая загружает переменные окружения из файла .env.
    Обязательно вызывается перед началом работы с конфигурацией.
    """
    base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    env_path = os.path.join(base_dir, ".env")
    
    if os.path.exists(env_path):
        load_dotenv(dotenv_path=env_path, encoding="utf-8")
    else:
        load_dotenv()

load_env_config()
DATABASE_URL = os.getenv("DB_URL")
if not DATABASE_URL:
    raise ValueError("[DATABASE] Критическая ошибка: Переменная DB_URL не задана в файле .env!")

engine = create_engine(DATABASE_URL, echo=False, pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

class Base(DeclarativeBase):
    """
    Базовый декларативный класс для всех моделей SQLAlchemy 2.0.
    """
    pass


class User(Base):
    """
    Модель для хранения зарегистрированных разработчиков.
    """
    __tablename__ = "users"

    user_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    username: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    history: Mapped[List["ChatHistory"]] = relationship(
        "ChatHistory", back_populates="user", cascade="all, delete-orphan"
    )

    def __repr__(self) -> str:
        return f"<User(id={self.user_id}, username={self.username})>"


class ChatHistory(Base):
    """Модель для хранения контекста и истории сообщений диалога."""
    __tablename__ = "chat_history"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("users.user_id", ondelete="CASCADE"), nullable=False)
    role: Mapped[str] = mapped_column(String(20), nullable=False) 
    text: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    user: Mapped["User"] = relationship("User", back_populates="history")

    def __repr__(self) -> str:
        return f"<ChatHistory(user_id={self.user_id}, role={self.role}, text_len={len(self.text)})>"

def init_db() -> None:
    """
    Функция, которая создает все таблицы в базе данных PostgreSQL, если они еще не существуют.
    Вызывается один раз при старте приложения в main.py.
    """
    try:
        Base.metadata.create_all(bind=engine)
        print("[DATABASE] Таблицы успешно инициализированы в PostgreSQL.")
    except Exception as e:
        print(f"[DATABASE] Ошибка при создании таблиц: {e}")
        raise e


def save_user(user_id: int, username: Optional[str]) -> None:
    """
    Функция, которая проверяет наличие пользователя в БД.
    Если его нет — создает новую запись.
    """
    with SessionLocal() as session:
        try:
            db_user = session.get(User, user_id)
            
            if not db_user:
                new_user = User(user_id=user_id, username=username)
                session.add(new_user)
                session.commit()
                print(f"[DATABASE] Новый пользователь {user_id} добавлен.")
            else:
                if db_user.username != username:
                    db_user.username = username
                    session.commit()
        except Exception as e:
            session.rollback()
            print(f"[DATABASE] Ошибка при сохранении пользователя {user_id}: {e}")


def save_message_history(user_id: int, role: str, text: str) -> None:
    """
    Функция, которая записывает реплику (пользователя или ассистента) в таблицу истории.
    Перед записью проверяет, зарегистрирован ли пользователь.
    """
    save_user(user_id, None)

    with SessionLocal() as session:
        try:
            new_log = ChatHistory(user_id=user_id, role=role, text=text)
            session.add(new_log)
            session.commit()
        except Exception as e:
            session.rollback()
            print(f"[DATABASE] Ошибка при сохранении истории для {user_id}: {e}")


def get_chat_history(user_id: int, limit: int = 10) -> list:
    """
    Функция, которая возвращает последние N сообщений диалога конкретного пользователя.
    Результат преобразуется в список словарей для удобной передачи в LLM API.
    """
    with SessionLocal() as session:
        try:
            stmt = (
                select(ChatHistory)
                .where(ChatHistory.user_id == user_id)
                .order_by(ChatHistory.id.desc())
                .limit(limit)
            )
            result = session.scalars(stmt).all()
            ordered_result = reversed(result)

            return [{"role": log.role, "text": log.text} for log in ordered_result]
        except Exception as e:
            print(f"[DATABASE] Ошибка при получении истории для {user_id}: {e}")
            return []
