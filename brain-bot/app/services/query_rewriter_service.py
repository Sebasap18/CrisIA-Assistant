# app/services/query_rewriter_service.py
"""
Reescritor de preguntas de seguimiento.
Implementa IQueryRewriter.

Una pregunta como "¿y si sigue sin funcionar?" no sirve para buscar en los documentos
ni para clasificar la intención: depende de lo que se habló antes. Este servicio la
convierte en una pregunta que se entiende sola, usando los últimos mensajes de la sesión.

Si no hay historial, o el modelo falla o devuelve algo inusual, se usa la pregunta
original. Solo se llama al modelo cuando hay historial, así que el primer mensaje de
una sesión no paga la latencia extra.

Envía su propio mensaje `system` para que Ollama no inyecte el SYSTEM del Modelfile
(la personalidad de CrisIA) y el modelo no responda la pregunta en lugar de reescribirla.

Principio de Responsabilidad Única (SRP):
  Solo reescribe preguntas. No clasifica, no busca y no genera la respuesta final.
"""
import json

import httpx

from app.core.config import settings
from app.core.logging import get_logger
from app.domain.interfaces import IQueryRewriter
from app.services.lexical_overlap import extract_word_stems

logger = get_logger(__name__)

_REWRITTEN_FIELD = "standalone_question"

# Solo se mira el final de la conversación: lo anterior rara vez cambia el sentido
_MAX_HISTORY_MESSAGES = 4
_MAX_HISTORY_MESSAGE_CHARS = 300

# Una reescritura mucho más larga que una pregunta indica que el modelo se desvió
_MAX_REWRITTEN_CHARS = 300
_MAX_PREDICTED_TOKENS = 100

# Solo se reescribe una pregunta con 1 o 2 palabras de contenido: con 0 es un saludo
# o agradecimiento y con 3 o más ya se entiende sola
_MIN_STEMS_TO_REWRITE = 1
_MAX_STEMS_TO_REWRITE = 2

# Fracción mínima de las palabras del usuario que debe conservar la reescritura
_MIN_STEM_RETENTION = 0.5

_ROLE_LABELS = {"user": "Usuario", "assistant": "Asistente"}

_REWRITER_SYSTEM_PROMPT = """Reescribes la ÚLTIMA pregunta de un usuario para que se entienda sin leer la conversación.
Reglas:
1. Reemplaza referencias vagas ("eso", "ese equipo", "lo", "y si sigue igual") por el TEMA concreto de la conversación: el equipo, la falla o el proceso.
2. Conserva el sentido y las palabras de la pregunta (si pregunta por cerrar, sigue siendo cerrar). No agregues datos nuevos y NO respondas la pregunta.
3. Usa solo el tema. NO copies los pasos ni las instrucciones que el asistente ya dio. Máximo 20 palabras.
4. Si la pregunta ya se entiende sola, devuélvela sin cambios.
Responde únicamente con el JSON pedido.

Ejemplo 1:
Usuario: ¿Qué hago si la impresora no imprime?
Asistente: Verifica que tenga papel y que la tapa esté cerrada.
Pregunta actual: ¿y si sigue sin funcionar?
JSON: {"standalone_question": "¿Qué hago si la impresora sigue sin imprimir?"}

Ejemplo 2:
Usuario: ¿Cómo creo un usuario en el sistema?
Asistente: Ve a Configuración y selecciona Nuevo usuario.
Pregunta actual: ¿y cómo lo elimino?
JSON: {"standalone_question": "¿Cómo elimino un usuario del sistema?"}"""


class OllamaQueryRewriter:
    """
    Implementa IQueryRewriter usando Ollama con temperatura 0 y salida JSON.
    """

    def __init__(self) -> None:
        """Inicializa el reescritor con la configuración de Ollama."""
        self._base_url = settings.OLLAMA_BASE_URL
        self._timeout = settings.OLLAMA_CLASSIFIER_TIMEOUT

    async def rewrite(self, question: str, history: list[dict], model: str) -> str:
        """
        Retorna la pregunta reescrita para que se entienda sola.
        Sin historial, o ante cualquier fallo, retorna la pregunta original.
        """
        if not history or not self._is_underspecified(question):
            return question

        try:
            raw_answer = await self._request_rewrite(self._build_payload(question, history, model))
        except Exception as exc:
            logger.warning("No se pudo reescribir la pregunta (modelo='%s'): %s", model, exc)
            return question

        return self._select_question(raw_answer, question)

    @staticmethod
    def _is_underspecified(question: str) -> bool:
        """
        Solo se reescriben preguntas con muy pocas palabras de contenido ("¿y si sigue
        sin funcionar?"). Las que ya traen su tema se dejan intactas: el modelo de 3B
        las deformaba ("descuento a un vehículo" -> "solicitar ayuda con descuentos").
        """
        stem_count = len(extract_word_stems(question))
        return _MIN_STEMS_TO_REWRITE <= stem_count <= _MAX_STEMS_TO_REWRITE

    def _build_payload(self, question: str, history: list[dict], model: str) -> dict:
        """Arma la petición a /api/chat con mensaje system propio y salida JSON restringida."""
        user_prompt = (
            f"Conversación:\n{self._format_history(history)}\n\n"
            f"Pregunta actual: {question}"
        )
        return {
            "model": model,
            "messages": [
                {"role": "system", "content": _REWRITER_SYSTEM_PROMPT},
                {"role": "user", "content": user_prompt},
            ],
            "stream": False,
            "keep_alive": -1,
            "format": {
                "type": "object",
                "properties": {_REWRITTEN_FIELD: {"type": "string"}},
                "required": [_REWRITTEN_FIELD],
            },
            "options": {
                "temperature": 0.0,
                # Mismo num_ctx que el generador para que Ollama no recargue el modelo
                "num_ctx": settings.OLLAMA_NUM_CTX,
                "num_predict": _MAX_PREDICTED_TOKENS,
            },
        }

    @staticmethod
    def _format_history(history: list[dict]) -> str:
        """Últimos mensajes como texto "Usuario: ... / Asistente: ...", recortados."""
        lines = [
            f"{_ROLE_LABELS.get(message['role'], message['role'])}: "
            f"{message['content'][:_MAX_HISTORY_MESSAGE_CHARS]}"
            for message in history[-_MAX_HISTORY_MESSAGES:]
        ]
        return "\n".join(lines)

    async def _request_rewrite(self, payload: dict) -> str:
        """Envía la petición a Ollama y retorna el texto crudo de la respuesta."""
        async with httpx.AsyncClient() as client:
            response = await client.post(
                f"{self._base_url}/api/chat", json=payload, timeout=self._timeout
            )
            response.raise_for_status()
            return response.json()["message"]["content"]

    @staticmethod
    def _select_question(raw_answer: str, original_question: str) -> str:
        """Usa la reescritura si es razonable; si no, conserva la pregunta original."""
        rewritten = _read_rewritten_field(raw_answer)
        if not _is_acceptable_rewrite(original_question, rewritten):
            logger.warning("Reescritura descartada ('%s'); se usa la pregunta original", raw_answer)
            return original_question

        logger.info("Pregunta reescrita: '%s' -> '%s'", original_question, rewritten)
        return rewritten


def _is_acceptable_rewrite(original_question: str, rewritten: str) -> bool:
    """
    Una reescritura fiel agrega contexto pero conserva las palabras del usuario. Si el
    modelo cambió el sentido ("lo cierro" -> "abrió turno") se pierden y se descarta.
    """
    if not rewritten or len(rewritten) > _MAX_REWRITTEN_CHARS:
        return False

    original_stems = extract_word_stems(original_question)
    kept_stems = original_stems & extract_word_stems(rewritten)
    return len(kept_stems) >= len(original_stems) * _MIN_STEM_RETENTION


def _read_rewritten_field(raw_answer: str) -> str:
    """Extrae el campo 'standalone_question' del JSON del modelo ("" si no es válido)."""
    try:
        parsed_answer = json.loads(raw_answer)
    except json.JSONDecodeError:
        return ""

    if not isinstance(parsed_answer, dict):
        return ""
    return str(parsed_answer.get(_REWRITTEN_FIELD, "")).strip()


# Verificación estática de que cumple el protocolo IQueryRewriter
_: IQueryRewriter = OllamaQueryRewriter()  # type: ignore[assignment]
