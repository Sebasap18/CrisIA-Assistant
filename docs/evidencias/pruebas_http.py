# docs/evidencias/pruebas_http.py
"""
Pruebas HTTP de POST /api/chat contra la aplicación real (FastAPI, PostgreSQL y Ollama reales).

Escribe solo filas con session_id o client_id que empiezan por "qa-" y las borra al terminar.
Redis no estaba activo en el equipo: el caso de Redis caído se registra tal como ocurre.

Uso (desde cualquier carpeta):
  python docs/evidencias/pruebas_http.py
"""
import os
import sys
import time
import uuid
import warnings
from pathlib import Path

warnings.filterwarnings("ignore")

BRAIN_BOT = Path(r"C:/Sebastian/CrisIA-Assistant/brain-bot")
sys.path.insert(0, str(BRAIN_BOT))
os.chdir(BRAIN_BOT)  # CHROMA_PATH es relativo a brain-bot/

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app.core.database import SessionLocal  # noqa: E402
from main import app  # noqa: E402

RESULTS = []
TEST_PREFIX = "qa-"
REAL_CLIENT_POSTGRES = "accesspark_002"
REAL_CLIENT_REDIS = "accesspark_001"


def check(name, passed, detail=""):
    RESULTS.append((name, passed))
    print(f"{'PASS' if passed else 'FAIL'}  {name}  {detail}", flush=True)


def run_sql(statement, params=None, fetch=False):
    db = SessionLocal()
    try:
        result = db.execute(text(statement), params or {})
        rows = result.fetchall() if fetch else None
        db.commit()
        return rows
    finally:
        db.close()


def count_rows(session_id):
    rows = run_sql("select count(*) from core.chat_history where session_id = :s", {"s": session_id}, fetch=True)
    return rows[0][0]


def stored_user_texts(session_id):
    rows = run_sql(
        "select content from core.chat_history where session_id = :s and role = 'user' order by instant",
        {"s": session_id},
        fetch=True,
    )
    return [row[0] for row in rows]


def insert_inactive_client(client_id):
    run_sql(
        "insert into core.client (client_id, company_name, system_prompt, model, status, history_type) "
        "values (:c, 'QA', 'Eres un asistente de prueba.', 'llama3.2', 'INACTIVE', 'POSTGRES')",
        {"c": client_id},
    )


def cleanup():
    run_sql("delete from core.chat_history where session_id like :p", {"p": f"{TEST_PREFIX}%"})
    run_sql("delete from core.client where client_id like :p", {"p": f"{TEST_PREFIX}%"})


def post_chat(http, client_id, session_id, text_value):
    started = time.perf_counter()
    response = http.post("/api/chat", json={"client_id": client_id, "session_id": session_id, "text": text_value})
    return response, time.perf_counter() - started


def run_tests(http):
    session = f"{TEST_PREFIX}{uuid.uuid4().hex[:10]}"

    response = http.get("/health")
    check("GET /health responde 200", response.status_code == 200, f"status={response.status_code}")

    response, _ = post_chat(http, "qa-no-existe", session, "hola")
    check("cliente inexistente responde 403", response.status_code == 403, f"status={response.status_code}")

    insert_inactive_client("qa-inactivo")
    response, _ = post_chat(http, "qa-inactivo", session, "hola")
    check("cliente inactivo responde 403", response.status_code == 403, f"status={response.status_code}")

    response = http.post("/api/chat", json={"client_id": REAL_CLIENT_POSTGRES, "session_id": session, "text": ""})
    check("texto vacío responde 422", response.status_code == 422, f"status={response.status_code}")

    response = http.post("/api/chat", json={"client_id": REAL_CLIENT_POSTGRES, "session_id": session})
    check("campo text ausente responde 422", response.status_code == 422, f"status={response.status_code}")

    response, seconds = post_chat(http, REAL_CLIENT_POSTGRES, session, "hola")
    check(
        "saludo responde 200 con texto fijo",
        response.status_code == 200 and "Hola" in response.json().get("response", ""),
        f"status={response.status_code} tiempo={seconds:.2f}s",
    )
    check("saludo guarda 2 filas en chat_history", count_rows(session) == 2, f"filas={count_rows(session)}")

    question = "¿Cómo abro turno en la caja web?"
    response, seconds = post_chat(http, REAL_CLIENT_POSTGRES, session, question)
    answer = response.json().get("response", "")
    check("pregunta con RAG responde 200", response.status_code == 200, f"status={response.status_code} tiempo={seconds:.1f}s")
    check("la respuesta usa el manual", "Dinero base caja" in answer, f"respuesta={answer[:100]!r}")
    check("la pregunta guardada es la original", question in stored_user_texts(session), f"textos={stored_user_texts(session)}")
    check("tras dos intercambios hay 4 filas", count_rows(session) == 4, f"filas={count_rows(session)}")

    response, seconds = post_chat(http, REAL_CLIENT_REDIS, session, "hola")
    check(
        "cliente con historial en Redis responde 200 aunque Redis esté caído",
        response.status_code == 200,
        f"status={response.status_code} tiempo={seconds:.2f}s (Redis no está activo: el error queda en el log)",
    )

    # Caso H-15 de la prueba en el widget: el cliente de ventas no tiene documentado el turno de caja
    response, seconds = post_chat(http, REAL_CLIENT_REDIS, session, "¿Cómo abro turno en la caja web?")
    answer = response.json().get("response", "")
    check(
        "H-15: tema que el cliente no documenta se deriva al correo y no se inventa",
        response.status_code == 200 and "@accesspark.co" in answer and "Dinero base caja" not in answer,
        f"status={response.status_code} tiempo={seconds:.1f}s respuesta={answer[:90]!r}",
    )


def main():
    http = TestClient(app, raise_server_exceptions=False)
    try:
        run_tests(http)
    finally:
        cleanup()
        print("limpieza: filas y clientes de prueba borrados", flush=True)
    failed = [name for name, passed in RESULTS if not passed]
    print(f"\nRESUMEN: {len(RESULTS) - len(failed)} de {len(RESULTS)} pruebas pasaron", flush=True)
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
