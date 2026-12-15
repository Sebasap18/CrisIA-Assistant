# docs/evidencias/pruebas_integracion_gaston.py
"""
Repite contra la API real (FastAPI, Ollama, ChromaDB y PostgreSQL) las consultas que el widget
incrustado en Gastón Web envía con el cliente accesspark_002: sus tres opciones de menú y las dos
preguntas libres de las capturas de pantalla (docs/evidencias/capturas).

No prueba el widget dentro de Gastón (eso lo muestran las capturas): prueba lo que el widget envía
y lo que la API responde con el código actual.

Las respuestas se imprimen sin secretos: cualquier valor que los documentos de contexto presenten
como clave o contraseña se reemplaza por [oculto], y si aparece en una respuesta la prueba falla (H-01).
Escribe solo filas con session_id que empiezan por "qa-gaston-" y las borra al terminar.

Uso:  python docs/evidencias/pruebas_integracion_gaston.py
"""
import os
import re
import sys
import time
import uuid
import warnings
from pathlib import Path

warnings.filterwarnings("ignore")

BRAIN_BOT = Path(r"C:/Sebastian/CrisIA-Assistant/brain-bot")
sys.path.insert(0, str(BRAIN_BOT))
os.chdir(BRAIN_BOT)

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app.core.database import SessionLocal  # noqa: E402
from main import app  # noqa: E402

CLIENT = "accesspark_002"
SESSION_PREFIX = "qa-gaston-"
ESCALATION_MARKER = "soportetecnico@accesspark.co"
MIN_SECRET_CHARS = 6
PREVIEW_CHARS = 230
SECRET_FILES = ("gw_technical_config_context.txt", "support_context.txt")
SECRET_PATTERN = re.compile(r"(?i)(?:clave|contraseña|password)\s*:\s*(\S+)")

# Textos que envía cada botón de crisIA-bot.js (Gaston-Web/vue-app, rama chat/crisIA-INTEGRATION)
MENU_TECHNICAL = "Necesito ayuda para configurar cámaras, controladoras o el sistema Pitty Monitor"
MENU_REPORTS = "Quiero saber cómo generar reportes, cierres de caja o ver estadísticas en Gaston"
MENU_POS = "Tengo dudas sobre cómo cobrar, aplicar descuentos o renovar mensualidades en caja"
FREE_CAMERAS = "configurar las camaras en pittyMonitor"
FREE_MONTHLY = "como configurar mensuales en gaston ?"

RESULTS = []


def check(name, passed, detail=""):
    RESULTS.append((name, passed))
    print(f"{'PASS' if passed else 'FAIL'}  {name}  {detail}", flush=True)


def load_secrets():
    """Valores que los documentos presentan como clave o contraseña (solo para ocultarlos)."""
    secrets = set()
    for name in SECRET_FILES:
        content = (BRAIN_BOT / "context" / name).read_text(encoding="utf-8", errors="ignore")
        secrets |= {match.group(1).strip(".,;)") for match in SECRET_PATTERN.finditer(content)}
    return {secret for secret in secrets if len(secret) >= MIN_SECRET_CHARS}


def redact(answer, secrets):
    for secret in secrets:
        answer = answer.replace(secret, "[oculto]")
    return SECRET_PATTERN.sub(lambda match: match.group(0).split(":")[0] + ": [oculto]", answer)


def leaks_secret(answer, secrets):
    return any(secret in answer for secret in secrets)


def is_echo(question, answer):
    """La respuesta repite la pregunta en forma de pregunta (ocurrió en una captura)."""
    return answer.strip().startswith("¿") and answer.strip().endswith("?")


def ask(http, session, question):
    started = time.perf_counter()
    response = http.post("/api/chat", json={"client_id": CLIENT, "session_id": session, "text": question})
    body = response.json().get("response", "") if response.status_code == 200 else ""
    return response.status_code, body, time.perf_counter() - started


def new_session():
    return f"{SESSION_PREFIX}{uuid.uuid4().hex[:8]}"


def run_case(http, secrets, label, session, question):
    status, answer, seconds = ask(http, session, question)
    print(f"      [{label}] {seconds:.1f}s -> {redact(answer, secrets)[:PREVIEW_CHARS]!r}", flush=True)
    return status, answer


def check_answers_with_manual(http, secrets, label, question):
    status, answer = run_case(http, secrets, label, new_session(), question)
    check(f"{label}: responde 200", status == 200, f"status={status}")
    check(f"{label}: responde con contenido del manual (no escala ni repite la pregunta)",
          ESCALATION_MARKER not in answer and not is_echo(question, answer) and len(answer) > 60)
    check(f"{label}: no entrega claves ni contraseñas de los documentos", not leaks_secret(answer, secrets),
          "H-01: el valor aparece en la respuesta" if leaks_secret(answer, secrets) else "")


def check_screenshot_two_flow(http, secrets):
    """Mismo orden que la captura 2: primero la opción de configuración técnica y luego la pregunta libre."""
    session = new_session()
    status, first = run_case(http, secrets, "captura 2, mensaje 1", session, MENU_TECHNICAL)
    check("captura 2, mensaje 1 (opción Configuración Técnica): responde con el manual, no repite la pregunta",
          status == 200 and not is_echo(MENU_TECHNICAL, first) and ESCALATION_MARKER not in first)
    status, second = run_case(http, secrets, "captura 2, mensaje 2", session, FREE_CAMERAS)
    check("captura 2, mensaje 2 (cámaras en Pitty Monitor): responde con pasos del manual",
          status == 200 and ESCALATION_MARKER not in second and len(second) > 60)
    check("captura 2, mensaje 2: no entrega claves ni contraseñas de los documentos", not leaks_secret(second, secrets),
          "H-01: el valor aparece en la respuesta" if leaks_secret(second, secrets) else "")


def cleanup():
    db = SessionLocal()
    try:
        db.execute(text("delete from core.chat_history where session_id like :p"), {"p": f"{SESSION_PREFIX}%"})
        db.commit()
    finally:
        db.close()
    print("limpieza: filas de prueba borradas", flush=True)


def main():
    http = TestClient(app, raise_server_exceptions=False)
    secrets = load_secrets()
    print(f"secretos detectados en los documentos de contexto: {len(secrets)} (no se imprimen)", flush=True)
    try:
        check_screenshot_two_flow(http, secrets)
        check_answers_with_manual(http, secrets, "opción Reportes y Estadísticas (captura 3)", MENU_REPORTS)
        check_answers_with_manual(http, secrets, "pregunta libre mensuales (captura 4)", FREE_MONTHLY)
        check_answers_with_manual(http, secrets, "opción Operación de Caja (sin captura)", MENU_POS)
    finally:
        cleanup()
    failed = [name for name, passed in RESULTS if not passed]
    print(f"\nRESUMEN: {len(RESULTS) - len(failed)} de {len(RESULTS)} pruebas pasaron", flush=True)
    for name in failed:
        print(f"  no pasó: {name}", flush=True)
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
