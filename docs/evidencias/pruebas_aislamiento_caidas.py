# docs/evidencias/pruebas_aislamiento_caidas.py
"""
Pruebas de aislamiento entre clientes, de repositorios de memoria y de fallos.

- Aislamiento de historial (PostgreSQL real) y de documentos (ChromaDB real).
- Repositorio de Redis con un doble en memoria (no es Redis real: Redis no está activo).
- Caídas simuladas en la aplicación real: generador, Ollama completo, ChromaDB, base de datos y error interno.
- Sin contexto relevante (o con la búsqueda caída) se deriva al área sin llamar al generador (H-15 y H-16).
  Las caídas se simulan con parches; no se detiene ningún servicio del equipo.

Escribe solo filas con session_id que empiezan por "qa-" y las borra al terminar.
Las líneas marcadas OBS son comportamientos observados que no son un criterio pasa/falla.

Uso:  python docs/evidencias/pruebas_aislamiento_caidas.py
"""
import json
import os
import sys
import time
import uuid
import warnings
from pathlib import Path
from unittest.mock import patch

warnings.filterwarnings("ignore")

BRAIN_BOT = Path(r"C:/Sebastian/CrisIA-Assistant/brain-bot")
sys.path.insert(0, str(BRAIN_BOT))
os.chdir(BRAIN_BOT)

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402
from sqlalchemy.exc import OperationalError  # noqa: E402

from app.core.config import settings  # noqa: E402
from app.core.database import SessionLocal  # noqa: E402
from app.repositories.client_repository import ClientRepository  # noqa: E402
from app.repositories.history_repository import PostgresHistoryRepository  # noqa: E402
from app.repositories.memory_repository import RedisMemoryRepository  # noqa: E402
from app.services.llm_service import OllamaLLMService  # noqa: E402
from app.services.rag_service import ChromaRAGService  # noqa: E402
from main import app  # noqa: E402

RESULTS = []
PREFIX = "qa-"
POSTGRES_CLIENT = "accesspark_002"
REDIS_CLIENT = "accesspark_001"
DOWN_OLLAMA_URL = "http://127.0.0.1:9"  # puerto sin servicio: la conexión se rechaza


def check(name, passed, detail=""):
    RESULTS.append((name, passed))
    print(f"{'PASS' if passed else 'FAIL'}  {name}  {detail}", flush=True)


def observe(name, value):
    print(f"OBS   {name}: {value}", flush=True)


def run_sql(statement, params=None, fetch=False):
    db = SessionLocal()
    try:
        rows = db.execute(text(statement), params or {})
        result = rows.fetchall() if fetch else None
        db.commit()
        return result
    finally:
        db.close()


def rows_for_session(session_id):
    return run_sql(
        "select role, content from core.chat_history where session_id = :s order by instant",
        {"s": session_id},
        fetch=True,
    )


def cleanup():
    run_sql("delete from core.chat_history where session_id like :p", {"p": f"{PREFIX}%"})


# ---------- aislamiento ----------
def test_postgres_history_isolation():
    # chat_history tiene llave foránea hacia core.client: se usan los dos clientes existentes
    session = f"{PREFIX}{uuid.uuid4().hex[:10]}"
    owner, other = POSTGRES_CLIENT, REDIS_CLIENT
    db = SessionLocal()
    try:
        PostgresHistoryRepository(db=db).save_history(owner, session, "pregunta A", "respuesta A")
        loaded_other = PostgresHistoryRepository(db=db).load_history(other, session)
        loaded_owner = PostgresHistoryRepository(db=db).load_history(owner, session)
    finally:
        db.close()
    check(
        "historial aislado por cliente en PostgreSQL",
        loaded_other == [] and len(loaded_owner) == 2,
        f"otro cliente={len(loaded_other)} mensajes, dueño={len(loaded_owner)} mensajes",
    )


def test_document_isolation():
    rag = ChromaRAGService()
    other_client = rag.search("¿Cómo abro turno en la caja web?", "accesspark_001", "general")
    check(
        "cliente accesspark_001 no recibe fragmentos de accesspark_002",
        "Dinero base caja" not in other_client,
        f"contexto recibido={len(other_client)} caracteres",
    )
    check(
        "H-15: tema de otro cliente no recibe ningún contexto (verificación de vocabulario por fragmento)",
        other_client == "",
        f"contexto recibido={len(other_client)} caracteres",
    )
    owner = rag.search("¿Cómo abro turno en la caja web?", POSTGRES_CLIENT, "pos_operations")
    check("accesspark_002 sí recibe sus propios fragmentos (control)", "Dinero base caja" in owner)


# ---------- repositorio de Redis con doble ----------
class FakeRedis:
    """Doble en memoria de los métodos que usa RedisMemoryRepository."""

    def __init__(self):
        self.data = {}
        self.ttl = {}

    def get(self, key):
        return self.data.get(key)

    def set(self, key, value, ex=None):
        self.data[key] = value
        self.ttl[key] = ex


class DownRedis:
    """Simula un Redis caído: cada operación lanza ConnectionError."""

    def get(self, key):
        raise ConnectionError("Redis no disponible (simulado)")

    def set(self, key, value, ex=None):
        raise ConnectionError("Redis no disponible (simulado)")


def test_redis_repository_with_double():
    fake = FakeRedis()
    repo = RedisMemoryRepository(redis_client=fake)
    session = f"{PREFIX}redis-doble"
    for turn in range(4):
        repo.save_history("qa-cliente", session, f"usuario {turn}", f"asistente {turn}")
    key = f"chat:qa-cliente:{session}"
    stored = json.loads(fake.data.get(key, "[]"))
    check("clave de Redis con formato chat:{cliente}:{sesión}", key in fake.data)
    check("TTL de 3 600 s al guardar", fake.ttl.get(key) == 3600, f"ttl={fake.ttl.get(key)}")
    check(
        "historial recortado a HISTORY_MAX_TURNS",
        len(stored) == settings.HISTORY_MAX_TURNS,
        f"mensajes guardados={len(stored)} (límite {settings.HISTORY_MAX_TURNS})",
    )
    check("se conservan los mensajes más recientes", stored and stored[-1]["content"] == "asistente 3")
    check("el historial no se comparte entre clientes", repo.load_history("qa-otro", session) == [])


def test_redis_repository_when_down():
    repo = RedisMemoryRepository(redis_client=DownRedis())
    try:
        loaded = repo.load_history("qa-cliente", f"{PREFIX}caido")
        repo.save_history("qa-cliente", f"{PREFIX}caido", "hola", "hola")
        no_exception = True
    except Exception:
        loaded, no_exception = None, False
    check(
        "Redis caído: el repositorio no lanza excepción",
        no_exception and loaded == [],
        "load y save capturan el error y lo registran en el log",
    )


# ---------- caídas en la aplicación real ----------
def post_question(http, client_id, session_id, question):
    started = time.perf_counter()
    response = http.post("/api/chat", json={"client_id": client_id, "session_id": session_id, "text": question})
    return response, time.perf_counter() - started


def test_generator_down(http):
    """Solo el generador apunta a un puerto sin servicio; la búsqueda y el clasificador usan el Ollama real."""
    session = f"{PREFIX}generador-{uuid.uuid4().hex[:8]}"
    original_init = OllamaLLMService.__init__

    def init_with_down_url(self):
        original_init(self)
        self._base_url = DOWN_OLLAMA_URL

    with patch.object(OllamaLLMService, "__init__", init_with_down_url):
        response, seconds = post_question(http, POSTGRES_CLIENT, session, "¿Cómo abro turno en la caja web?")
    body = response.json().get("response", "") if response.status_code == 200 else ""
    check(
        "generador caído: responde 200 con mensaje de servicio no disponible",
        response.status_code == 200 and "desconectados" in body,
        f"status={response.status_code} tiempo={seconds:.1f}s",
    )
    saved = rows_for_session(session)
    observe("generador caído: el mensaje de error se guarda en el historial (H-17)", any(role == "assistant" and "desconectados" in content for role, content in saved))


def test_ollama_down(http):
    """Todo Ollama caído: la búsqueda no puede vectorizar la pregunta, así que se deriva al área."""
    session = f"{PREFIX}ollama-{uuid.uuid4().hex[:8]}"
    original = settings.OLLAMA_BASE_URL
    settings.OLLAMA_BASE_URL = DOWN_OLLAMA_URL
    try:
        response, seconds = post_question(http, POSTGRES_CLIENT, session, "¿Cómo abro turno en la caja web?")
    finally:
        settings.OLLAMA_BASE_URL = original
    body = response.json().get("response", "") if response.status_code == 200 else ""
    check(
        "Ollama caído: responde 200 y deriva al área",
        response.status_code == 200 and "soportetecnico@accesspark.co" in body,
        f"status={response.status_code} tiempo={seconds:.1f}s",
    )


def test_chroma_search_down(http):
    session = f"{PREFIX}chroma-busqueda-{uuid.uuid4().hex[:6]}"
    with patch.object(ChromaRAGService, "_find_relevant_fragments", side_effect=RuntimeError("ChromaDB caído (simulado)")):
        response, seconds = post_question(http, POSTGRES_CLIENT, session, "¿Cómo abro turno en la caja web?")
    body = response.json().get("response", "")
    check(
        "búsqueda en ChromaDB caída: responde 200 y deriva al área",
        response.status_code == 200 and "soportetecnico@accesspark.co" in body,
        f"status={response.status_code} tiempo={seconds:.1f}s",
    )


def test_no_context_escalates_without_llm(http):
    session = f"{PREFIX}sin-contexto-{uuid.uuid4().hex[:6]}"
    with patch.object(OllamaLLMService, "generate", side_effect=AssertionError("no debe llamar al LLM")) as generate:
        response, seconds = post_question(http, POSTGRES_CLIENT, session, "¿Tienen vacantes de trabajo?")
    body = response.json().get("response", "")
    check(
        "H-16: pregunta sin contexto deriva al área sin llamar al generador",
        response.status_code == 200 and "soportetecnico@accesspark.co" in body and generate.await_count == 0,
        f"status={response.status_code} tiempo={seconds:.1f}s llamadas al generador={generate.await_count}",
    )
    check("H-16: la derivación se guarda en el historial (2 filas)", len(rows_for_session(session)) == 2)


def test_chroma_init_down(http):
    session = f"{PREFIX}chroma-init-{uuid.uuid4().hex[:6]}"
    with patch("app.services.rag_service.create_vectorstore", side_effect=RuntimeError("ChromaDB caído (simulado)")):
        response, _ = post_question(http, POSTGRES_CLIENT, session, "¿Cómo abro turno en la caja web?")
    observe("ChromaDB no inicializa: código HTTP", f"{response.status_code} (cuerpo: {response.text[:60]!r})")
    observe("ChromaDB no inicializa: se guarda algo en el historial", len(rows_for_session(session)))


def test_database_down_on_client_lookup(http):
    session = f"{PREFIX}db-{uuid.uuid4().hex[:6]}"
    error = OperationalError("SELECT 1", {}, Exception("base de datos caída (simulado)"))
    with patch.object(ClientRepository, "get_active_client", side_effect=error):
        response, _ = post_question(http, POSTGRES_CLIENT, session, "hola")
    observe("base de datos caída al validar el cliente: código HTTP", f"{response.status_code} (cuerpo: {response.text[:60]!r})")


def test_internal_error_in_flow(http):
    session = f"{PREFIX}interno-{uuid.uuid4().hex[:6]}"
    with patch("app.services.chat_service.ChatService._load_history", side_effect=RuntimeError("fallo simulado")):
        response, _ = post_question(http, POSTGRES_CLIENT, session, "¿Cómo abro turno en la caja web?")
    body = response.json().get("response", "")
    check(
        "error interno en el flujo: responde 200 con mensaje genérico",
        response.status_code == 200 and "error interno" in body,
        f"status={response.status_code}",
    )
    check("error interno en el flujo: no guarda la interacción", rows_for_session(session) == [])


def run_safely(name, function, *args):
    """Ejecuta una prueba; un error inesperado queda registrado como FAIL y no detiene las demás."""
    try:
        function(*args)
    except Exception as exc:  # noqa: BLE001 - se registra, no se oculta
        check(name, False, f"excepción: {type(exc).__name__}: {str(exc)[:160]}")


def main():
    http = TestClient(app, raise_server_exceptions=False)
    try:
        run_safely("aislamiento de historial", test_postgres_history_isolation)
        run_safely("aislamiento de documentos", test_document_isolation)
        run_safely("repositorio Redis con doble", test_redis_repository_with_double)
        run_safely("repositorio Redis caído", test_redis_repository_when_down)
        run_safely("generador caído", test_generator_down, http)
        run_safely("Ollama caído", test_ollama_down, http)
        run_safely("búsqueda ChromaDB caída", test_chroma_search_down, http)
        run_safely("sin contexto no llama al generador", test_no_context_escalates_without_llm, http)
        run_safely("ChromaDB sin inicializar", test_chroma_init_down, http)
        run_safely("base de datos caída", test_database_down_on_client_lookup, http)
        run_safely("error interno en el flujo", test_internal_error_in_flow, http)
    finally:
        cleanup()
        print("limpieza: filas de prueba borradas", flush=True)
    failed = [name for name, passed in RESULTS if not passed]
    print(f"\nRESUMEN: {len(RESULTS) - len(failed)} de {len(RESULTS)} pruebas pasaron", flush=True)
    for name in failed:
        print(f"  no pasó: {name}", flush=True)
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
