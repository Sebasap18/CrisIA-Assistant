# app/services/rag_service.py
"""
Servicio de Recuperación Aumentada de Generación (RAG) usando ChromaDB.
Implementa IRAGService.

Busca en TODOS los documentos del cliente y descarta los fragmentos cuya similitud
sea menor que RAG_MIN_SIMILARITY: es preferible no entregar contexto (y escalar)
que entregar uno ajeno a la pregunta.

El departamento detectado por el clasificador NO filtra la búsqueda: solo suma
RAG_DEPARTMENT_BONUS al ordenar. Así, si el clasificador se equivoca, el fragmento
realmente relevante sigue apareciendo aunque pertenezca a otro departamento.

Principio de Responsabilidad Única (SRP):
  Solo busca contexto en el vectorstore. No llama al LLM ni gestiona sesiones.
"""
from dataclasses import dataclass

from langchain_core.documents import Document

from app.core.config import settings
from app.core.logging import get_logger
from app.core.vectorstore import create_vectorstore
from app.domain.classification import GENERAL_DEPARTMENT
from app.domain.interfaces import IRAGService
from app.services.lexical_overlap import is_related_to_query

logger = get_logger(__name__)

# Separador entre fragmentos numerados dentro del bloque de contexto
_FRAGMENT_SEPARATOR = "\n\n"

# Se piden más candidatos que top_k para que el bono por departamento pueda reordenar
_CANDIDATES_PER_RESULT = 3

# Metadato con el departamento al que pertenece cada fragmento
_DEPARTMENT_METADATA_KEY = "deals"


@dataclass(frozen=True)
class _ScoredFragment:
    """Fragmento con su similitud real y el puntaje usado para ordenar."""

    document: Document
    similarity: float
    ranking_score: float


class ChromaRAGService:
    """
    Implementa IRAGService usando ChromaDB como vectorstore
    y OllamaEmbeddings para generar los vectores de búsqueda.
    """

    def __init__(self) -> None:
        """
        Inicializa el servicio RAG con la configuración de ChromaDB y Ollama.
        """
        self._top_k = settings.RAG_TOP_K
        self._min_similarity = settings.RAG_MIN_SIMILARITY
        self._department_bonus = settings.RAG_DEPARTMENT_BONUS
        # Vectorstore y embeddings se crean una sola vez para mejorar rendimiento
        self._vectorstore = create_vectorstore()

    def search(self, query: str, client_id: str, department: str) -> str:
        """
        Busca fragmentos relevantes en ChromaDB entre los documentos del cliente.

        Args:
            query:      Pregunta del usuario (idealmente ya reescrita para entenderse sola).
            client_id:  ID del cliente para filtrar documentos.
            department: Categoría detectada ('sales', 'support', etc.); solo da preferencia.

        Returns:
            Fragmentos relevantes numerados ([1], [2], ...) y concatenados.
            Retorna cadena vacía si ninguno supera el umbral o hay un error.
        """
        try:
            fragments = self._find_relevant_fragments(query, client_id, department)
            return self._format_context(fragments)
        except Exception as exc:
            logger.exception("Error crítico leyendo ChromaDB: %s", exc)
            return ""

    def _find_relevant_fragments(
        self, query: str, client_id: str, department: str
    ) -> list[Document]:
        """Busca candidatos, descarta los poco similares y ordena con el bono de departamento."""
        candidates = self._vectorstore.similarity_search_with_score(
            query=query,
            k=self._top_k * _CANDIDATES_PER_RESULT,
            filter={"client_id": client_id},
        )
        scored = [self._score_fragment(doc, distance, department) for doc, distance in candidates]
        relevant = [fragment for fragment in scored if fragment.similarity >= self._min_similarity]
        ranked = sorted(relevant, key=lambda fragment: fragment.ranking_score, reverse=True)
        logger.debug(
            "RAG: client='%s', dept='%s', similitudes=%s, umbral=%.2f",
            client_id,
            department,
            [round(fragment.similarity, 3) for fragment in scored],
            self._min_similarity,
        )
        top_documents = [fragment.document for fragment in ranked[: self._top_k]]
        return self._keep_related_fragments(query, top_documents)

    @staticmethod
    def _keep_related_fragments(query: str, documents: list[Document]) -> list[Document]:
        """
        Segunda señal además de los embeddings, aplicada a cada fragmento: se conservan los
        que comparten vocabulario con la pregunta. Si no la comparten, el parecido fue casual.
        """
        related = [document for document in documents if is_related_to_query(query, document.page_content)]
        discarded = len(documents) - len(related)
        if discarded:
            logger.info("RAG: %d fragmentos sin vocabulario en común con la pregunta; se descartan", discarded)
        return related

    def _score_fragment(
        self, document: Document, distance: float, department: str
    ) -> _ScoredFragment:
        """Convierte la distancia coseno en similitud y aplica el bono de departamento."""
        similarity = 1.0 - distance
        bonus = self._department_bonus if self._belongs_to(document, department) else 0.0
        return _ScoredFragment(
            document=document,
            similarity=similarity,
            ranking_score=similarity + bonus,
        )

    @staticmethod
    def _belongs_to(document: Document, department: str) -> bool:
        """Indica si el fragmento es del departamento detectado o es de uso general."""
        if department == GENERAL_DEPARTMENT:
            return False
        document_department = document.metadata.get(_DEPARTMENT_METADATA_KEY)
        return document_department in (department, GENERAL_DEPARTMENT)

    @staticmethod
    def _format_context(fragments: list[Document]) -> str:
        """Numera los fragmentos para que el modelo pueda distinguirlos."""
        if not fragments:
            logger.warning("RAG: ningún fragmento superó el umbral de similitud")
            return ""

        logger.debug("RAG: %d fragmentos relevantes", len(fragments))
        return _FRAGMENT_SEPARATOR.join(
            f"[{position}] {fragment.page_content}"
            for position, fragment in enumerate(fragments, start=1)
        )


# Verificación estática de que cumple el protocolo IRAGService
_: IRAGService = ChromaRAGService()  # type: ignore[assignment]
