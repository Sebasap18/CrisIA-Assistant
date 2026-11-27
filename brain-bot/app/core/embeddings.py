# app/core/embeddings.py
"""
Fábrica de embeddings de Ollama.

Algunos modelos de embeddings exigen un prefijo distinto para las consultas y
para los documentos (nomic-embed-text: "search_query: " y "search_document: ").
Sin él la búsqueda pierde calidad. La ingesta y el RAG deben usar SIEMPRE esta
fábrica para que ambos lados vectoricen igual. Si cambia el modelo de embeddings
hay que reindexar los documentos.
"""
from dataclasses import dataclass

from langchain_ollama import OllamaEmbeddings

from app.core.config import settings


@dataclass(frozen=True)
class EmbeddingPrefixes:
    """Prefijos que el modelo espera antes de cada texto."""

    query: str
    document: str


_NO_PREFIXES = EmbeddingPrefixes(query="", document="")

# Modelos que requieren prefijos, indexados por nombre sin la etiqueta (":latest")
_PREFIXES_BY_MODEL: dict[str, EmbeddingPrefixes] = {
    "nomic-embed-text": EmbeddingPrefixes(query="search_query: ", document="search_document: "),
}


class PrefixedOllamaEmbeddings(OllamaEmbeddings):
    """
    OllamaEmbeddings que antepone el prefijo de consulta o de documento.

    En la clase base embed_query delega en embed_documents, por eso aquí las
    consultas llaman a super().embed_documents: así el prefijo de documento
    nunca se aplica a una consulta.
    """

    query_prefix: str = ""
    document_prefix: str = ""

    def embed_query(self, text: str) -> list[float]:
        """Vectoriza una consulta del usuario."""
        return super().embed_documents([f"{self.query_prefix}{text}"])[0]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        """Vectoriza fragmentos de documentos."""
        return super().embed_documents([f"{self.document_prefix}{text}" for text in texts])

    async def aembed_query(self, text: str) -> list[float]:
        """Versión asíncrona de embed_query."""
        vectors = await super().aembed_documents([f"{self.query_prefix}{text}"])
        return vectors[0]

    async def aembed_documents(self, texts: list[str]) -> list[list[float]]:
        """Versión asíncrona de embed_documents."""
        return await super().aembed_documents([f"{self.document_prefix}{text}" for text in texts])


def create_embeddings() -> PrefixedOllamaEmbeddings:
    """Crea los embeddings del modelo configurado, con sus prefijos y la URL de Ollama."""
    model_name = settings.OLLAMA_EMBED_MODEL
    prefixes = _PREFIXES_BY_MODEL.get(model_name.split(":")[0], _NO_PREFIXES)
    return PrefixedOllamaEmbeddings(
        model=model_name,
        base_url=settings.OLLAMA_BASE_URL,
        query_prefix=prefixes.query,
        document_prefix=prefixes.document,
    )
