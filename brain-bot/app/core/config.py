# app/core/config.py
"""
Configuración centralizada del proyecto usando pydantic-settings.
Todas las variables sensibles se leen desde el archivo .env,
nunca se hardcodean en el código fuente.
"""
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

# Raíz del proyecto: dos niveles arriba de este archivo (app/core/ -> app/ -> brain-bot/)
_PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
_ENV_FILE = _PROJECT_ROOT / ".env"


class Settings(BaseSettings):
    """
    Define y valida todas las variables de configuración del proyecto.
    Pydantic-settings las lee automáticamente desde el archivo .env
    o desde las variables de entorno del sistema operativo.
    """

    # --- Base de Datos PostgreSQL ---
    DATABASE_URL: str

    # --- Redis (caché de historial de chat) ---
    REDIS_HOST: str = "localhost"
    REDIS_PORT: int = 6379
    REDIS_DB: int = 0

    # --- Ollama (servidor LLM local) ---
    OLLAMA_BASE_URL: str = "http://localhost:11434"
    OLLAMA_TIMEOUT: float = 60.0
    OLLAMA_CLASSIFIER_TIMEOUT: float = 10.0
    OLLAMA_EMBED_MODEL: str = "nomic-embed-text"

    # --- Parámetros de generación enviados en cada petición a Ollama ---
    # Se envían explícitamente para no depender de los PARAMETER del Modelfile.
    # num_ctx debe ser igual en el clasificador y en el generador: si cambia entre
    # peticiones, Ollama recarga el modelo en memoria.
    OLLAMA_TEMPERATURE: float = 0.0
    OLLAMA_NUM_CTX: int = 8192
    # 1.0 = sin penalización. Valores mayores hacen que el modelo parafrasee
    # nombres de botones, rutas o cifras del contexto en lugar de copiarlos.
    OLLAMA_REPEAT_PENALTY: float = 1.0

    # --- ChromaDB (vectorstore RAG) ---
    CHROMA_PATH: str = "./chroma_db"
    # Colección del índice v2 (fragmentos por entrada, similitud coseno). La colección
    # anterior ("langchain") queda intacta en el mismo ChromaDB como respaldo.
    RAG_COLLECTION_NAME: str = "crisia_docs"
    RAG_TOP_K: int = 5
    # Similitud coseno mínima (0 a 1) para aceptar un fragmento como contexto.
    # Recalibrar con un juego de preguntas cada vez que cambie el modelo de
    # embeddings o la forma de fragmentar los documentos.
    RAG_MIN_SIMILARITY: float = 0.55
    # Puntos de similitud que se suman a los fragmentos del departamento detectado
    # (o generales) al ordenar. Es una preferencia, no un filtro. Con los documentos
    # actuales no mejoró la recuperación (41/41 con y sin bono) y empeoró cuando el
    # clasificador se equivocaba (39/41), por eso queda en 0 (desactivado).
    RAG_DEPARTMENT_BONUS: float = 0.0

    # --- Historial de chat (cantidad de turnos a recuperar) ---
    HISTORY_MAX_TURNS: int = 6

    # --- Ingestión de documentos ---
    INGEST_CLIENT_IDS: str = "accesspark_001,accesspark_002"

    # --- Notificaciones ---
    SMTP_HOST: str = "smtp.gmail.com"
    SMTP_PORT: int = 587
    SMTP_USER: str | None = None
    SMTP_PASS: str | None = None

    model_config = SettingsConfigDict(
        env_file=str(_ENV_FILE),
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
    )


# Instancia singleton — importar desde cualquier módulo con:
#   from app.core.config import settings
settings = Settings()
