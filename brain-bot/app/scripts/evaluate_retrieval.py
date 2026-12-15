# app/scripts/evaluate_retrieval.py
"""
Prueba de regresión de la recuperación del RAG.

Ejecuta el juego fijo de preguntas de `retrieval_eval_cases.py` contra el índice
actual y mide:
  - Aciertos: preguntas del dominio cuyo contexto recuperado contiene la frase esperada.
  - Falsos positivos: preguntas ajenas al dominio que aun así reciben contexto.

Es de solo lectura: no escribe en ChromaDB, Redis ni PostgreSQL, y no llama al LLM.
Usa el servicio real (ChromaRAGService) con RAG_MIN_SIMILARITY, RAG_TOP_K y
RAG_COLLECTION_NAME de la configuración, por eso sirve para comprobar el efecto de
cambiar el chunking, los embeddings, el umbral o la verificación de vocabulario.
Requiere Ollama en ejecución (vectoriza cada pregunta).

Código de salida: 0 si se cumplen los mínimos; 1 si no.

Uso (desde brain-bot/):
  python -m app.scripts.evaluate_retrieval
  RAG_MIN_SIMILARITY=0.60 python -m app.scripts.evaluate_retrieval   # probar otro umbral
"""
import logging
import sys
from dataclasses import dataclass
from pathlib import Path

# Raíz del proyecto: app/scripts/ -> app/ -> brain-bot/
_PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent

# Asegurar que el directorio raíz del proyecto está en el path
# para que las importaciones de 'app.*' funcionen correctamente
sys.path.insert(0, str(_PROJECT_ROOT))

from langchain_community.vectorstores import Chroma

from app.core.config import settings
from app.core.logging import get_logger
from app.core.vectorstore import create_vectorstore
from app.domain.classification import GENERAL_DEPARTMENT
from app.domain.interfaces import IRAGService
from app.scripts.retrieval_eval_cases import (
    IN_DOMAIN_CASES,
    OUT_OF_DOMAIN_CASES,
    InDomainCase,
    OutOfDomainCase,
)
from app.services.rag_service import ChromaRAGService

logger = get_logger(__name__)

# Mínimos para aprobar: con el índice actual se obtienen 35/41 aciertos y 0/19 falsos positivos.
# La verificación de vocabulario por fragmento (dos raíces en común) prioriza no entregar
# contexto ajeno sobre cubrir todas las preguntas: 6 preguntas del dominio con poco vocabulario
# en común con su fragmento pasaron a escalarse. Subir MIN_HITS solo si se mejora ese punto.
MIN_HITS = 33
MAX_FALSE_POSITIVES = 1

# Cuántos fragmentos mostrar para explicar un fallo, y cuánto texto de cada uno
_DIAGNOSTIC_FRAGMENTS = 3
_PREVIEW_CHARS = 70

# El servicio avisa en cada pregunta sin contexto; en la evaluación eso es lo esperado
_RAG_LOGGER_NAME = "app.services.rag_service"


@dataclass(frozen=True)
class EvaluationReport:
    """Resultado de una evaluación: conteos y descripción de cada fallo."""

    hits: int
    false_positives: int
    failures: tuple[str, ...]

    def is_passing(self) -> bool:
        """Indica si se cumplen los mínimos de aciertos y el máximo de falsos positivos."""
        return self.hits >= MIN_HITS and self.false_positives <= MAX_FALSE_POSITIVES


def evaluate(service: IRAGService, vectorstore: Chroma) -> EvaluationReport:
    """Corre todas las preguntas y reúne los aciertos, los falsos positivos y sus detalles."""
    missed_cases = [case for case in IN_DOMAIN_CASES if not _is_hit(service, case)]
    leaked_cases = [case for case in OUT_OF_DOMAIN_CASES if _has_leaked_context(service, case)]
    failures = [_describe_miss(vectorstore, case) for case in missed_cases]
    failures += [_describe_leak(vectorstore, case) for case in leaked_cases]
    return EvaluationReport(
        hits=len(IN_DOMAIN_CASES) - len(missed_cases),
        false_positives=len(leaked_cases),
        failures=tuple(failures),
    )


def _is_hit(service: IRAGService, case: InDomainCase) -> bool:
    """El contexto recuperado contiene la frase que responde la pregunta."""
    context = service.search(
        query=case.question,
        client_id=case.client_id,
        department=case.department,
    )
    return case.expected_phrase in context


def _has_leaked_context(service: IRAGService, case: OutOfDomainCase) -> bool:
    """Una pregunta ajena recibió contexto (no debería)."""
    context = service.search(
        query=case.question,
        client_id=case.client_id,
        department=GENERAL_DEPARTMENT,
    )
    return bool(context)


def _describe_miss(vectorstore: Chroma, case: InDomainCase) -> str:
    """Explica un acierto fallido con lo que sí se recuperó."""
    return (
        f"✗ [{case.client_id}] {case.question} | esperaba «{case.expected_phrase}» | "
        f"{_describe_top_fragments(vectorstore, case.client_id, case.question)}"
    )


def _describe_leak(vectorstore: Chroma, case: OutOfDomainCase) -> str:
    """Explica un falso positivo con los fragmentos que se le entregaron."""
    return (
        f"✗ [{case.client_id}] {case.question} (ajena) recibió contexto | "
        f"{_describe_top_fragments(vectorstore, case.client_id, case.question)}"
    )


def _describe_top_fragments(vectorstore: Chroma, client_id: str, question: str) -> str:
    """Similitud coseno (1 - distancia) y el inicio de los mejores fragmentos, sin umbral."""
    results = vectorstore.similarity_search_with_score(
        question,
        k=_DIAGNOSTIC_FRAGMENTS,
        filter={"client_id": client_id},
    )
    return " ; ".join(
        f"{1.0 - distance:.3f} {document.page_content[:_PREVIEW_CHARS]!r}"
        for document, distance in results
    )


def _log_report(report: EvaluationReport) -> None:
    """Escribe el resumen, los fallos y el veredicto."""
    logger.info(
        "Configuración: colección='%s', umbral=%.2f, top_k=%d",
        settings.RAG_COLLECTION_NAME,
        settings.RAG_MIN_SIMILARITY,
        settings.RAG_TOP_K,
    )
    logger.info("Aciertos: %d/%d (mínimo %d)", report.hits, len(IN_DOMAIN_CASES), MIN_HITS)
    logger.info(
        "Preguntas ajenas con contexto: %d/%d (máximo %d)",
        report.false_positives,
        len(OUT_OF_DOMAIN_CASES),
        MAX_FALSE_POSITIVES,
    )
    for failure in report.failures:
        logger.warning(failure)
    logger.info("RESULTADO: %s", "APROBADO" if report.is_passing() else "REPROBADO")


def main() -> None:
    """Punto de entrada: evalúa el índice actual y sale con 0 si aprueba o 1 si no."""
    logging.getLogger(_RAG_LOGGER_NAME).setLevel(logging.ERROR)
    report = evaluate(ChromaRAGService(), create_vectorstore())
    _log_report(report)
    sys.exit(0 if report.is_passing() else 1)


if __name__ == "__main__":
    main()
