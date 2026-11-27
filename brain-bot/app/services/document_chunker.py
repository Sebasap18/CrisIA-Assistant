# app/services/document_chunker.py
"""
Partición de los documentos de contexto en fragmentos pequeños para el RAG.

Los .txt de contexto tienen esta forma:

    Título de la sección:
    Entrada 1 (una línea, autocontenida).
    Entrada 2.

Cada entrada se convierte en un fragmento y lleva delante el título de su sección,
de modo que el fragmento se entiende solo y el embedding captura de qué trata.
Antes se partía por tamaño (2000 caracteres) y un mismo fragmento mezclaba varios
procedimientos, lo que diluía la búsqueda y le daba al modelo texto ajeno.

Los PDF se parten por página y tamaño. Las páginas sin texto extraíble (imágenes)
se avisan en el log: sin OCR no se pueden indexar.

Principio de Responsabilidad Única (SRP):
  Solo parte texto en fragmentos. No conoce ChromaDB, la BD ni Ollama.
"""
import re
from dataclasses import dataclass
from pathlib import Path

from langchain_community.document_loaders import PyPDFLoader
from langchain_core.documents import Document
from langchain_text_splitters import RecursiveCharacterTextSplitter

from app.core.logging import get_logger

logger = get_logger(__name__)

# Tamaño máximo de una entrada; las más largas se parten con solapamiento
MAX_CHUNK_CHARS = 900
CHUNK_OVERLAP_CHARS = 100

# Una página con menos texto que esto se considera una imagen sin texto extraíble
_MIN_PAGE_TEXT_CHARS = 80

_TITLE_SUFFIX = ":"
_PREAMBLE_SECTION = "Encabezado del documento"
_BLOCK_SEPARATOR = re.compile(r"\n\s*\n")

_SPLITTER = RecursiveCharacterTextSplitter(
    chunk_size=MAX_CHUNK_CHARS,
    chunk_overlap=CHUNK_OVERLAP_CHARS,
)


@dataclass(frozen=True)
class TextChunk:
    """Fragmento de texto listo para vectorizar, con la sección de la que proviene."""

    text: str
    section: str


def chunk_text_file(file_path: Path) -> list[TextChunk]:
    """Parte un archivo .txt de contexto en una entrada por fragmento."""
    return chunk_text(file_path.read_text(encoding="utf-8"))


def chunk_text(raw_text: str) -> list[TextChunk]:
    """Parte un texto con secciones ("Título:" + entradas) en fragmentos."""
    chunks: list[TextChunk] = []
    for block in _BLOCK_SEPARATOR.split(raw_text):
        chunks.extend(_chunk_block(block))
    return chunks


def chunk_pdf_file(file_path: Path) -> list[TextChunk]:
    """Parte un PDF por página y tamaño, avisando de las páginas sin texto."""
    chunks: list[TextChunk] = []
    for page in PyPDFLoader(str(file_path)).load():
        chunks.extend(_chunk_pdf_page(page, file_path.name))
    return chunks


def _chunk_block(block: str) -> list[TextChunk]:
    """Convierte un bloque (separado por líneas en blanco) en fragmentos."""
    lines = [line.strip() for line in block.splitlines() if line.strip()]
    if not lines:
        return []

    title, entries = _separate_title(lines)
    return [chunk for entry in entries for chunk in _chunk_entry(title, entry)]


def _separate_title(lines: list[str]) -> tuple[str, list[str]]:
    """Separa el título de la sección (primera línea terminada en ':') de sus entradas."""
    if not lines[0].endswith(_TITLE_SUFFIX):
        return "", lines
    return lines[0], lines[1:]


def _chunk_entry(title: str, entry: str) -> list[TextChunk]:
    """Parte una entrada si excede el tamaño máximo y antepone el título a cada parte."""
    section = title.rstrip(_TITLE_SUFFIX) or _PREAMBLE_SECTION
    return [
        TextChunk(text=_prepend_title(title, piece), section=section)
        for piece in _SPLITTER.split_text(entry)
    ]


def _prepend_title(title: str, piece: str) -> str:
    """Antepone el título de la sección cuando existe."""
    return f"{title}\n{piece}" if title else piece


def _chunk_pdf_page(page: Document, file_name: str) -> list[TextChunk]:
    """Parte el texto de una página de PDF; avisa si casi no tiene texto."""
    page_number = page.metadata.get("page", 0) + 1
    page_text = page.page_content.strip()
    if len(page_text) < _MIN_PAGE_TEXT_CHARS:
        logger.warning(
            "'%s' página %d: casi sin texto extraíble (¿es una imagen?). "
            "Requiere OCR para poder indexarla.",
            file_name,
            page_number,
        )
    return [
        TextChunk(text=piece, section=f"Página {page_number}")
        for piece in _SPLITTER.split_text(page_text)
    ]
