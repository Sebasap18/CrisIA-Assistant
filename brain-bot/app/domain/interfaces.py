# app/domain/interfaces.py
"""
Interfaces (Protocolos) que definen los contratos de cada servicio.

Principio de Inversión de Dependencias (DIP):
  Los servicios de alto nivel (ChatService) dependen de estas abstracciones,
  NO de implementaciones concretas (redis.Redis, httpx.AsyncClient, etc.).

Principio de Segregación de Interfaces (ISP):
  Cada protocolo es pequeño y específico — ninguna clase está obligada a
  implementar métodos que no necesita.
"""
from typing import Protocol, runtime_checkable

from app.domain.classification import ClassificationRequest


@runtime_checkable
class IMemoryRepository(Protocol):
    """
    Contrato para cualquier mecanismo de almacenamiento del historial de chat.
    Implementaciones actuales: PostgresHistoryRepository, RedisMemoryRepository.
    """

    def load_history(self, client_id: str, session_id: str) -> list[dict]:
        """
        Retorna los últimos N turnos del historial de la sesión.
        Cada elemento es {"role": "user"|"assistant", "content": "..."}.
        """
        ...

    def save_history(
        self,
        client_id: str,
        session_id: str,
        user_text: str,
        assistant_text: str,
    ) -> None:
        """
        Persiste el par usuario/asistente de la interacción actual.
        """
        ...


@runtime_checkable
class ILLMService(Protocol):
    """
    Contrato para cualquier proveedor de LLM (Ollama, OpenAI, Anthropic, etc.).
    """

    async def generate(self, messages: list[dict], model: str) -> str:
        """
        Envía una lista de mensajes al modelo y retorna la respuesta en texto.
        `messages` sigue el formato OpenAI: [{"role": "...", "content": "..."}]
        """
        ...


@runtime_checkable
class IRAGService(Protocol):
    """
    Contrato para el sistema de Recuperación Aumentada de Generación (RAG).
    """

    def search(self, query: str, client_id: str, department: str) -> str:
        """
        Busca fragmentos relevantes en el vectorstore para el cliente y
        departamento dados. Retorna el contexto concatenado como texto.
        """
        ...


@runtime_checkable
class IClassifierService(Protocol):
    """
    Contrato para el agente clasificador de intenciones.
    """

    async def classify(self, request: ClassificationRequest, model: str) -> str:
        """
        Clasifica el texto del usuario en una categoría basándose en la configuración dinámica.
        Siempre retorna una de request.valid_categories o request.fallback_category.
        """
        ...


@runtime_checkable
class IQueryRewriter(Protocol):
    """
    Contrato para el servicio que convierte una pregunta de seguimiento
    ("¿y si sigue sin funcionar?") en una pregunta que se entiende sola.
    """

    async def rewrite(self, question: str, history: list[dict], model: str) -> str:
        """
        Retorna la pregunta reescrita usando el historial de la sesión.
        Si no hay historial o la reescritura falla, retorna la pregunta original.
        """
        ...


@runtime_checkable
class INotificationService(Protocol):
    """
    Contrato para el servicio de envío de notificaciones o alertas a agentes humanos.
    """

    async def send_email(self, to_email: str, subject: str, body: str) -> bool:
        """Envía una notificación por correo electrónico."""
        ...

    async def send_whatsapp(self, to_phone: str, message: str) -> bool:
        """Envía una notificación por WhatsApp."""
        ...
