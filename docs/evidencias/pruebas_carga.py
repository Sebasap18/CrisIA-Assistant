# docs/evidencias/pruebas_carga.py
"""
Latencia secuencial y concurrencia de POST /api/chat, con la aplicación real, Ollama y PostgreSQL reales.

- Fase 1: preguntas del dominio, una a una (latencia de referencia).
- Fase 2: las mismas preguntas enviadas a la vez (concurrencia).
Solo usa el cliente con historial en PostgreSQL. Las filas de prueba (session "qa-carga-...") se borran al final.

Uso:  python docs/evidencias/pruebas_carga.py
"""
import asyncio
import os
import statistics
import sys
import time
import uuid
import warnings
from pathlib import Path

warnings.filterwarnings("ignore")

BRAIN_BOT = Path(r"C:/Sebastian/CrisIA-Assistant/brain-bot")
sys.path.insert(0, str(BRAIN_BOT))
os.chdir(BRAIN_BOT)

import httpx  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app.core.database import SessionLocal  # noqa: E402
from main import app  # noqa: E402

CLIENT = "accesspark_002"
QUESTIONS = [
    "¿Cómo abro turno en la caja web?",
    "¿Cómo aplico un descuento a un vehículo?",
    "¿Cómo renuevo una mensualidad?",
    "¿Cómo creo un sub-lote?",
    "¿Cómo genero el reporte de cierre de caja?",
    "¿Cómo abro una barrera de forma remota?",
]


async def ask(http, question, session):
    started = time.perf_counter()
    response = await http.post("/api/chat", json={"client_id": CLIENT, "session_id": session, "text": question})
    return {
        "status": response.status_code,
        "seconds": time.perf_counter() - started,
        "answer": response.json().get("response", "") if response.status_code == 200 else response.text[:80],
    }


def percentile(values, fraction):
    ordered = sorted(values)
    index = min(len(ordered) - 1, round(fraction * (len(ordered) - 1)))
    return ordered[index]


async def run():
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test", timeout=300) as http:
        await ask(http, "hola", f"qa-carga-calentamiento-{uuid.uuid4().hex[:6]}")  # carga inicial del servicio
        sequential = []
        for index, question in enumerate(QUESTIONS):
            result = await ask(http, question, f"qa-carga-seq-{index}-{uuid.uuid4().hex[:4]}")
            sequential.append(result)
            print(f"secuencial {index + 1}: status={result['status']} tiempo={result['seconds']:.1f}s", flush=True)

        started = time.perf_counter()
        concurrent = await asyncio.gather(*[
            ask(http, question, f"qa-carga-par-{index}-{uuid.uuid4().hex[:4]}")
            for index, question in enumerate(QUESTIONS[:4])
        ])
        wall = time.perf_counter() - started
        for index, result in enumerate(concurrent):
            print(f"concurrente {index + 1}: status={result['status']} tiempo={result['seconds']:.1f}s", flush=True)
    return sequential, concurrent, wall


def report(sequential, concurrent, wall):
    seq_times = [r["seconds"] for r in sequential]
    con_times = [r["seconds"] for r in concurrent]
    print("\nRESUMEN", flush=True)
    print(f"  secuencial: mediana={statistics.median(seq_times):.1f}s p90={percentile(seq_times, 0.9):.1f}s "
          f"máximo={max(seq_times):.1f}s (n={len(seq_times)})", flush=True)
    print(f"  concurrente (4 a la vez): tiempo total={wall:.1f}s, "
          f"por petición mediana={statistics.median(con_times):.1f}s máximo={max(con_times):.1f}s", flush=True)
    print(f"  códigos HTTP: {sorted({r['status'] for r in sequential + concurrent})}", flush=True)
    errors = [r for r in sequential + concurrent if r["status"] != 200]
    print(f"  respuestas no 200: {len(errors)}", flush=True)


def cleanup():
    db = SessionLocal()
    try:
        db.execute(text("delete from core.chat_history where session_id like 'qa-carga-%'"))
        db.commit()
    finally:
        db.close()
    print("limpieza: filas de prueba borradas", flush=True)


if __name__ == "__main__":
    try:
        sequential, concurrent, wall = asyncio.run(run())
        report(sequential, concurrent, wall)
    finally:
        cleanup()
