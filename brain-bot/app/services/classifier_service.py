# app/services/classifier_service.py
"""
Servicio clasificador de intenciones del usuario.
Implementa IClassifierService.

Usa un LLM con temperatura 0 y salida estructurada (JSON Schema con `enum`)
para que la respuesta sea siempre una de las categorías configuradas del cliente.

Envía su propio mensaje `system`: así Ollama no inyecta el SYSTEM del Modelfile
(la personalidad de CrisIA), que hacía que el modelo saludara en lugar de clasificar.

Principio de Responsabilidad Única (SRP):
  Solo clasifica intenciones. No genera respuestas ni accede a la BD.
"""
import json

import httpx

from app.domain.classification import ClassificationRequest
from app.domain.interfaces import IClassifierService
from app.core.config import settings
from app.core.logging import get_logger

logger = get_logger(__name__)

# Marcador de la plantilla del cliente donde se inserta el mensaje del usuario
_MESSAGE_PLACEHOLDER = "{message}"

# Tokens suficientes para el JSON {"category": "<categoria>"}
_MAX_CLASSIFIER_TOKENS = 30

_CATEGORY_FIELD = "category"

_CLASSIFIER_SYSTEM_PROMPT = (
    "Eres un clasificador de intenciones. No conversas con el usuario ni respondes su pregunta. "
    "Devuelve únicamente el JSON solicitado con la categoría que mejor describe el mensaje."
)

_PREVIOUS_MESSAGE_HINT = (
    "Si el mensaje actual es corto o es una pregunta de seguimiento, usa como pista "
    'el mensaje anterior del usuario: "{previous}"'
)


class OllamaClassifierService:
    """
    Implementa IClassifierService usando Ollama con temperatura 0
    para obtener clasificaciones deterministas.
    """

    def __init__(self) -> None:
        """
        Inicializa el servicio clasificador con la configuración de Ollama.
        """
        self._base_url = settings.OLLAMA_BASE_URL
        self._timeout = settings.OLLAMA_CLASSIFIER_TIMEOUT

    async def classify(self, request: ClassificationRequest, model: str) -> str:
        """
        Clasifica el texto del usuario y retorna la categoría de departamento
        basándose en la configuración dinámica del cliente.
        """
        try:
            # La plantilla viene de la BD: si tiene llaves inválidas, format() falla aquí
            payload = self._build_payload(request, model)
            raw_answer = await self._request_classification(payload)
        except Exception as exc:
            logger.error("Error crítico en clasificador (modelo='%s'): %s", model, exc, exc_info=True)
            return request.fallback_category

        return self._select_category(raw_answer, request)

    def _build_payload(self, request: ClassificationRequest, model: str) -> dict:
        """Arma la petición a /api/chat con mensaje system propio y salida JSON restringida."""
        return {
            "model": model,
            "messages": [
                {"role": "system", "content": self._build_system_prompt(request.previous_user_text)},
                {"role": "user", "content": self._build_user_prompt(request)},
            ],
            "stream": False,
            "keep_alive": -1,
            "format": self._build_response_schema(request.valid_categories),
            "options": {
                "temperature": 0.0,
                # Mismo num_ctx que el generador para que Ollama no recargue el modelo
                "num_ctx": settings.OLLAMA_NUM_CTX,
                "num_predict": _MAX_CLASSIFIER_TOKENS,
            },
        }

    @staticmethod
    def _build_system_prompt(previous_user_text: str) -> str:
        """Agrega el mensaje anterior del usuario como pista cuando existe."""
        if not previous_user_text:
            return _CLASSIFIER_SYSTEM_PROMPT
        hint = _PREVIOUS_MESSAGE_HINT.format(previous=previous_user_text)
        return f"{_CLASSIFIER_SYSTEM_PROMPT}\n{hint}"

    @staticmethod
    def _build_user_prompt(request: ClassificationRequest) -> str:
        """Inserta el mensaje en la plantilla del cliente (o lo agrega al final)."""
        template = request.prompt_template
        return (
            template.format(message=request.text)
            if _MESSAGE_PLACEHOLDER in template
            else f"{template}\n\nMensaje: {request.text}"
        )

    @staticmethod
    def _build_response_schema(valid_categories: frozenset[str]) -> dict:
        """JSON Schema que obliga a Ollama a responder con una categoría válida."""
        return {
            "type": "object",
            "properties": {
                _CATEGORY_FIELD: {"type": "string", "enum": sorted(valid_categories)},
            },
            "required": [_CATEGORY_FIELD],
        }

    async def _request_classification(self, payload: dict) -> str:
        """Envía la petición a Ollama y retorna el texto crudo de la respuesta."""
        async with httpx.AsyncClient() as client:
            response = await client.post(
                f"{self._base_url}/api/chat", json=payload, timeout=self._timeout
            )
            response.raise_for_status()
            return response.json()["message"]["content"]

    @staticmethod
    def _select_category(raw_answer: str, request: ClassificationRequest) -> str:
        """Valida la categoría devuelta; si no es válida, usa la categoría de respaldo."""
        category = _read_category_field(raw_answer)
        if category in request.valid_categories:
            logger.info("Intención detectada: '%s'", category)
            return category

        logger.warning(
            "Clasificación ambigua. Respuesta cruda: '%s'. Usando fallback '%s'.",
            raw_answer,
            request.fallback_category,
        )
        return request.fallback_category


def _read_category_field(raw_answer: str) -> str:
    """Extrae el campo 'category' del JSON devuelto por el modelo ("" si no es JSON válido)."""
    try:
        parsed_answer = json.loads(raw_answer)
    except json.JSONDecodeError:
        logger.warning("El clasificador no devolvió JSON válido: '%s'", raw_answer)
        return ""

    if not isinstance(parsed_answer, dict):
        return ""
    return str(parsed_answer.get(_CATEGORY_FIELD, "")).strip()


# Verificación estática de que cumple el protocolo IClassifierService
_: IClassifierService = OllamaClassifierService()  # type: ignore[assignment]
