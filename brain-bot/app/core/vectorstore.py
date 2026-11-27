# app/core/vectorstore.py
"""
Fábrica del vectorstore de ChromaDB compartido por la ingesta y el RAG.

Ambos lados deben abrir la misma colección con los mismos embeddings; por eso
se crea en un único lugar. La colección usa distancia coseno, de modo que
similitud = 1 - distancia, sin depender de que los vectores estén normalizados.
"""
from langchain_community.vectorstores import Chroma

from app.core.config import settings
from app.core.embeddings import create_embeddings

# Clave con la que ChromaDB elige la métrica de distancia al crear la colección
_DISTANCE_SPACE_KEY = "hnsw:space"
_COSINE_SPACE = "cosine"


def create_vectorstore() -> Chroma:
    """Abre (o crea) la colección configurada en RAG_COLLECTION_NAME."""
    return Chroma(
        collection_name=settings.RAG_COLLECTION_NAME,
        persist_directory=settings.CHROMA_PATH,
        embedding_function=create_embeddings(),
        collection_metadata={_DISTANCE_SPACE_KEY: _COSINE_SPACE},
    )
