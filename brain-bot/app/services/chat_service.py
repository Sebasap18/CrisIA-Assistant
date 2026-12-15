# app/services/chat_service.py
"""
Orquestador central del flujo de chat.

Principio de Responsabilidad Única (SRP):
  Este servicio solo coordina la secuencia del flujo de chat.
  No accede directamente a la BD, Redis, Ollama ni ChromaDB.

Principio de Inversión de Dependencias (DIP):
  Depende de interfaces (ILLMService, IRAGService, IClassifierService,
  IQueryRewriter, IMemoryRepository), nunca de implementaciones concretas.
  Las dependencias se inyectan agrupadas en ChatDependencies.
"""
from dataclasses import dataclass

from app.domain.classification import ClassificationRequest, GENERAL_DEPARTMENT
from app.domain.interfaces import (
    IClassifierService,
    ILLMService,
    IMemoryRepository,
    IQueryRewriter,
    IRAGService,
)
from app.domain.models import Client
from app.domain.schemas import ChatRequest, ChatResponse
from app.services.escalation_messages import find_escalation_message
from app.services.grounded_prompt import (
    build_user_prompt,
    is_missing_info_answer,
    remove_context_mentions,
)
from app.services.social_replies import find_social_reply
from app.core.logging import get_logger

logger = get_logger(__name__)

# Valores por defecto para mantener retrocompatibilidad si la BD aún no está actualizada
_DEFAULT_CATEGORIES = frozenset({"sales", "support", "human_talent", GENERAL_DEPARTMENT})

_USER_ROLE = "user"

_INTERNAL_ERROR_MESSAGE = (
    "Lo siento, ha ocurrido un error interno al procesar tu solicitud. "
    "Por favor, intenta de nuevo más tarde."
)


@dataclass(frozen=True)
class ChatDependencies:
    """Servicios que necesita ChatService, agrupados para inyectarlos juntos."""

    llm: ILLMService
    rag: IRAGService
    classifier: IClassifierService
    rewriter: IQueryRewriter
    memory: IMemoryRepository


class ChatService:
    """
    Orquesta el flujo completo de una interacción de chat:
      0. Saludos, agradecimientos y despedidas se responden con un texto fijo y termina.
      1. Cargar historial de la sesión.
      2. Reescribir la pregunta para que se entienda sola (si hay historial).
      3. Clasificar la intención del usuario.
      4. Recuperar contexto RAG relevante (solo fragmentos sobre el umbral y con vocabulario
         en común con la pregunta).
      5. Si no hay contexto (o la búsqueda falló), responder con el mensaje de escalamiento
         del departamento y terminar, sin llamar al LLM.
      6. Construir el paquete de mensajes con las reglas de respuesta estricta.
      7. Generar la respuesta con el LLM.
      8. Reemplazar NO_INFO por el mensaje de escalamiento del departamento.
      9. Persistir la nueva interacción en la memoria.
    """

    def __init__(self, dependencies: ChatDependencies) -> None:
        """
        Inicializa el orquestador de chat con sus dependencias.

        Args:
            dependencies: Servicios de LLM, RAG, clasificación, reescritura y memoria.
        """
        self._llm = dependencies.llm
        self._rag = dependencies.rag
        self._classifier = dependencies.classifier
        self._rewriter = dependencies.rewriter
        self._memory = dependencies.memory

    async def handle_message(
        self,
        request: ChatRequest,
        client: Client,
    ) -> ChatResponse:
        """
        Procesa un mensaje entrante y retorna la respuesta del asistente.

        Args:
            request: Payload del request (client_id, session_id, text).
            client:  Registro del cliente en BD con su configuración.

        Returns:
            ChatResponse con el texto generado por el LLM o el mensaje de escalamiento.
        """
        try:
            logger.info("Iniciando procesamiento de mensaje para client_id='%s', session_id='%s'",
                        request.client_id, request.session_id)
            return await self._answer_message(request, client)
        except Exception as exc:
            logger.exception("Error inesperado procesando mensaje para client_id='%s': %s",
                             request.client_id, exc)
            # Retornar una respuesta de error amigable en lugar de dejar que FastAPI lance un 500 sin control
            return ChatResponse(response=_INTERNAL_ERROR_MESSAGE)

    async def _answer_message(self, request: ChatRequest, client: Client) -> ChatResponse:
        """Ejecuta el flujo completo descrito en la documentación de la clase."""
        social_reply = find_social_reply(request.text)
        if social_reply:
            return self._reply_without_search(request, social_reply)

        history = self._load_history(request)

        # La pregunta que se entiende sola se usa para clasificar, buscar y responder;
        # en la memoria se guarda lo que el usuario escribió realmente.
        question = await self._rewriter.rewrite(request.text, history, client.model)
        department = await self._classify_intent(question, client, history)
        rag_context = self._search_context(question, request.client_id, department)
        if not rag_context:
            return self._escalate_without_context(request, department)

        user_prompt = build_user_prompt(context=rag_context, question=question)
        raw_answer = await self._generate_answer(client, history, user_prompt)
        answer = self._finalize_answer(raw_answer, request.client_id, department)

        self._save_interaction(request, answer)
        return ChatResponse(response=answer)

    def _load_history(self, request: ChatRequest) -> list[dict]:
        """Carga los últimos mensajes de la sesión."""
        history = self._memory.load_history(
            client_id=request.client_id,
            session_id=request.session_id,
        )
        logger.debug("Historial cargado: %d mensajes previos", len(history))
        return history

    def _search_context(self, question: str, client_id: str, department: str) -> str:
        """Busca en los documentos del cliente los fragmentos relevantes para la pregunta."""
        rag_context = self._rag.search(query=question, client_id=client_id, department=department)
        logger.debug("Contexto RAG recuperado (%d chars)", len(rag_context))
        return rag_context

    def _finalize_answer(self, raw_answer: str, client_id: str, department: str) -> str:
        """Aplica el escalamiento si no había información y limpia las menciones al contexto."""
        answer = remove_context_mentions(
            self._replace_missing_info(raw_answer, client_id, department)
        )
        logger.info("Respuesta lista para client='%s' (%d chars)", client_id, len(answer))
        return answer

    def _reply_without_search(self, request: ChatRequest, reply: str) -> ChatResponse:
        """Responde saludos, agradecimientos y despedidas sin clasificar, buscar ni llamar al LLM."""
        logger.info("Mensaje social para client='%s'; se responde sin consultar el LLM", request.client_id)
        self._save_interaction(request, reply)
        return ChatResponse(response=reply)

    def _escalate_without_context(self, request: ChatRequest, department: str) -> ChatResponse:
        """
        Sin fragmentos relevantes (o con la búsqueda caída) no se llama al LLM: se responde con el
        mensaje fijo de escalamiento. Así la derivación no depende de que el modelo escriba NO_INFO.
        """
        logger.info(
            "Sin contexto para client='%s' (departamento='%s'); se escala sin consultar el LLM",
            request.client_id,
            department,
        )
        answer = find_escalation_message(request.client_id, department)
        self._save_interaction(request, answer)
        return ChatResponse(response=answer)

    def _save_interaction(self, request: ChatRequest, answer: str) -> None:
        """Guarda en la memoria lo que el usuario escribió y lo que se le respondió."""
        self._memory.save_history(
            client_id=request.client_id,
            session_id=request.session_id,
            user_text=request.text,
            assistant_text=answer,
        )

    async def _classify_intent(self, question: str, client: Client, history: list[dict]) -> str:
        """Clasifica la pregunta según la configuración del clasificador del cliente."""
        classification_request = _build_classification_request(question, client, history)
        department = await self._classifier.classify(
            request=classification_request,
            model=client.model,
        )
        logger.info("Intención '%s' detectada para client='%s'", department, client.client_id)
        return department

    async def _generate_answer(self, client: Client, history: list[dict], user_prompt: str) -> str:
        """System prompt del cliente, historial y, al final, la pregunta con su contexto."""
        messages = [
            {"role": "system", "content": client.system_prompt},
            *history,
            {"role": _USER_ROLE, "content": user_prompt},
        ]
        logger.debug("Paquete de mensajes construido con %d elementos totales", len(messages))
        return await self._llm.generate(messages=messages, model=client.model)

    @staticmethod
    def _replace_missing_info(raw_answer: str, client_id: str, department: str) -> str:
        """Si el modelo respondió NO_INFO, devuelve el mensaje fijo de escalamiento del cliente."""
        if not is_missing_info_answer(raw_answer):
            return raw_answer

        logger.info(
            "Sin respuesta en el contexto (departamento='%s'); se responde con escalamiento",
            department,
        )
        return find_escalation_message(client_id, department)


def _build_classification_request(
    question: str, client: Client, history: list[dict]
) -> ClassificationRequest:
    """Reúne la configuración del clasificador del cliente y el mensaje anterior."""
    valid_categories = _read_valid_categories(client.classifier_categories)
    return ClassificationRequest(
        text=question,
        previous_user_text=_find_previous_user_text(history),
        prompt_template=client.classifier_prompt or _build_default_classifier_prompt(valid_categories),
        valid_categories=valid_categories,
        fallback_category=client.classifier_fallback or GENERAL_DEPARTMENT,
    )


def _read_valid_categories(raw_categories: object) -> frozenset[str]:
    """SQLAlchemy JSONB retorna una lista; cualquier otro valor usa las categorías por defecto."""
    return frozenset(raw_categories) if isinstance(raw_categories, list) else _DEFAULT_CATEGORIES


def _find_previous_user_text(history: list[dict]) -> str:
    """Último mensaje del usuario en el historial ("" si la sesión es nueva)."""
    user_texts = [message["content"] for message in history if message.get("role") == _USER_ROLE]
    return user_texts[-1] if user_texts else ""


def _build_default_classifier_prompt(valid_categories: frozenset[str]) -> str:
    """Plantilla usada cuando el cliente no tiene classifier_prompt en la BD."""
    return (
        "Actúa como un enrutador inteligente para AccessPark.\n"
        f"Analiza el siguiente mensaje y clasifícalo ESTRICTAMENTE en UNA de estas categorías: "
        f"{', '.join(sorted(valid_categories))}.\n"
        "Responde ÚNICAMENTE con la palabra exacta de la categoría.\n"
        "Mensaje del usuario: \"{message}\""
    )
