# app/scripts/ingest.py
"""
Script CLI para ingestar documentos de contexto en ChromaDB.

Principio de Responsabilidad Única (SRP):
  Solo se encarga de la ingesta de documentos. No es parte del servidor.

La ingesta es idempotente por cliente: cada fragmento tiene un id fijo
("cliente:archivo:posición"), por lo que volver a ejecutarla actualiza los
fragmentos existentes y elimina los que ya no existen, sin duplicar.

Uso:
  python -m app.scripts.ingest
  python -m app.scripts.ingest --client-ids accesspark_001 gaston_admin_001
  INGEST_CLIENT_IDS=cliente_1,cliente_2 python -m app.scripts.ingest
"""
import argparse
import sys
from collections.abc import Callable
from pathlib import Path

# Raíz del proyecto: app/scripts/ -> app/ -> brain-bot/
_PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent

# Asegurar que el directorio raíz del proyecto está en el path
# para que las importaciones de 'app.*' funcionen correctamente
sys.path.insert(0, str(_PROJECT_ROOT))

from langchain_core.documents import Document
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import SessionLocal
from app.core.logging import get_logger
from app.core.vectorstore import create_vectorstore
from app.domain.classification import GENERAL_DEPARTMENT
from app.domain.models import ContextDocument
from app.services.document_chunker import TextChunk, chunk_pdf_file, chunk_text_file

logger = get_logger(__name__)

# Cómo partir cada tipo de archivo soportado, indexado por extensión
_CHUNKERS_BY_EXTENSION: dict[str, Callable[[Path], list[TextChunk]]] = {
    ".txt": chunk_text_file,
    ".pdf": chunk_pdf_file,
}


def _parse_args() -> argparse.Namespace:
    """Parsea los argumentos de línea de comandos para soportar múltiples clientes."""
    # Convertimos la variable de entorno (string separado por comas) en una lista real
    default_ids = [c_id.strip() for c_id in settings.INGEST_CLIENT_IDS.split(",") if c_id.strip()]

    parser = argparse.ArgumentParser(
        description="Ingestar documentos de contexto para uno o varios clientes en ChromaDB."
    )
    parser.add_argument(
        "--client-ids",
        type=str,
        nargs="+",  # Permite pasar varios argumentos separados por espacio en la terminal
        default=default_ids,
        help=(
            f"IDs de los clientes a procesar separados por espacio. "
            f"Por defecto: {default_ids} (extraído de INGEST_CLIENT_IDS en .env)"
        ),
    )
    return parser.parse_args()


def ingest_for_client(client_id: str) -> None:
    """
    Ejecuta el proceso completo de ingesta para UN cliente.
    """
    logger.info("=" * 60)
    logger.info("Iniciando ingesta para cliente: '%s'", client_id)
    logger.info("=" * 60)

    db: Session = SessionLocal()
    try:
        _ingest_registered_documents(db, client_id)
    except Exception as exc:
        logger.error("Error crítico durante la ingesta del cliente '%s': %s", client_id, exc, exc_info=True)
    finally:
        db.close()


def _ingest_registered_documents(db: Session, client_id: str) -> None:
    """Lee los documentos registrados del cliente, los parte e indexa."""
    registered_docs = (
        db.query(ContextDocument)
        .filter(ContextDocument.client_id == client_id)
        .all()
    )
    if not registered_docs:
        logger.error("No se encontraron documentos en la BD para client_id='%s'. Saltando...", client_id)
        return

    logger.info("Encontrados %d documentos en la BD.", len(registered_docs))
    chunks = _build_chunks(client_id, registered_docs)
    if not chunks:
        logger.error("No se pudo procesar ningún texto válido. Abortando ingesta para este cliente.")
        return

    _replace_client_chunks(client_id, chunks)
    logger.info("✅ Ingesta completada exitosamente para cliente '%s'.\n", client_id)


def _build_chunks(client_id: str, registered_docs: list[ContextDocument]) -> list[Document]:
    """Parte todos los documentos registrados del cliente en fragmentos con metadatos."""
    chunks: list[Document] = []
    for registered_doc in registered_docs:
        chunks.extend(_chunks_for_document(client_id, registered_doc))
    return chunks


def _chunks_for_document(client_id: str, registered_doc: ContextDocument) -> list[Document]:
    """Parte un documento registrado; retorna [] si el archivo falta o no es soportado."""
    file_path = _resolve_file_path(registered_doc.file_path)
    chunker = _CHUNKERS_BY_EXTENSION.get(file_path.suffix.lower())
    if not file_path.exists():
        logger.warning("Archivo físico no encontrado en disco: '%s'. Saltando.", file_path)
        return []
    if chunker is None:
        logger.warning(
            "Formato no soportado: '%s'. Extensiones válidas: %s",
            file_path.suffix,
            sorted(_CHUNKERS_BY_EXTENSION),
        )
        return []

    logger.info("Procesando: '%s'", registered_doc.file_name)
    documents = _to_documents(client_id, registered_doc, chunker(file_path))
    logger.info("  → %d fragmentos generados.", len(documents))
    return documents


def _resolve_file_path(file_path: str) -> Path:
    """Resuelve rutas relativas desde la raíz del proyecto."""
    path = Path(file_path)
    return path if path.is_absolute() else _PROJECT_ROOT / path


def _to_documents(
    client_id: str, registered_doc: ContextDocument, text_chunks: list[TextChunk]
) -> list[Document]:
    """
    Crea los Document con id fijo y metadatos: client_id, etiquetas del documento
    (ej. {"deals": "sales"}; 'general' si no trae 'deals'), archivo de origen y sección.
    """
    labels = {"deals": GENERAL_DEPARTMENT, **(registered_doc.meta_data or {})}
    return [
        Document(
            id=f"{client_id}:{registered_doc.file_name}:{position:04d}",
            page_content=chunk.text,
            metadata={
                "client_id": client_id,
                **labels,
                "source": registered_doc.file_name,
                "section": chunk.section,
            },
        )
        for position, chunk in enumerate(text_chunks)
    ]


def _replace_client_chunks(client_id: str, chunks: list[Document]) -> None:
    """
    Indexa los fragmentos del cliente y elimina los que quedaron obsoletos.
    Primero se escribe lo nuevo (upsert por id) y después se borra lo viejo,
    así un fallo de Ollama a mitad de camino no deja al cliente sin documentos.
    """
    logger.info("Indexando %d fragmentos en ChromaDB...", len(chunks))
    vectorstore = create_vectorstore()
    previous_ids = set(vectorstore.get(where={"client_id": client_id})["ids"])

    vectorstore.add_documents(chunks, ids=[chunk.id for chunk in chunks])

    stale_ids = sorted(previous_ids - {chunk.id for chunk in chunks})
    if stale_ids:
        vectorstore.delete(ids=stale_ids)
        logger.info("Eliminados %d fragmentos obsoletos.", len(stale_ids))


def main() -> None:
    """Punto de entrada: ingesta a cada cliente indicado, uno por uno."""
    args = _parse_args()
    if not args.client_ids:
        logger.error("No se proporcionó ningún client_id para procesar.")
        sys.exit(1)

    logger.info("Se procesarán los siguientes clientes: %s", args.client_ids)
    for client_id in args.client_ids:
        ingest_for_client(client_id=client_id)

    logger.info("🎉 Proceso de ingesta global finalizado.")


if __name__ == "__main__":
    main()
