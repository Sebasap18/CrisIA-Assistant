# app/services/grounded_prompt.py
"""
Construcción del mensaje de usuario que se envía al LLM y detección de la
marca NO_INFO.

Las instrucciones de "responder solo con el contexto" van en el mismo mensaje,
justo después de la pregunta: los modelos pequeños obedecen más la instrucción
más reciente que la del system prompt, y así la regla no depende del
system_prompt guardado en la BD.

Cuando el modelo no encuentra la respuesta debe escribir NO_INFO. El código
(no el modelo) reemplaza esa marca por el mensaje de escalamiento.
"""
import re

# Marca que el modelo debe devolver cuando el contexto no tiene la respuesta
NO_INFO_MARKER = "NO_INFO"

_CONTEXT_PREAMBLE_PATTERN = re.compile(
    r"^\s*(según|de acuerdo con|conforme a)\s+(el\s+)?(<contexto>|contexto)(\s+proporcionado)?\s*[,:]?\s*",
    re.IGNORECASE,
)
_CONTEXT_TAG_PATTERN = re.compile(r"</?contexto>", re.IGNORECASE)

_GROUNDED_PROMPT_TEMPLATE = """<contexto>
{context}
</contexto>

PREGUNTA DEL USUARIO:
{question}

INSTRUCCIONES OBLIGATORIAS:
1. Responde únicamente con información que aparezca escrita en <contexto>. No uses conocimiento propio ni completes datos que no estén ahí (precios, pasos, menús, contraseñas, IPs, correos).
2. Copia de forma literal los nombres de botones, menús, rutas, correos, cifras y modelos de equipos.
3. Si el historial de la conversación contradice <contexto>, prevalece <contexto>.
4. Si el mensaje es solo un saludo, un agradecimiento o una despedida, responde con cortesía en una sola oración.
5. Si <contexto> no contiene la respuesta, responde exactamente: NO_INFO
6. Responde directamente, sin decir "según el contexto" y sin mencionar la etiqueta <contexto>."""

# Sin contexto relevante solo se permite responder saludos, agradecimientos y despedidas.
# No se menciona la falta de información al inicio: con esa frase el modelo de 3B
# respondía "no tengo información" incluso a un "hola".
_NO_CONTEXT_PROMPT_TEMPLATE = """MENSAJE DEL USUARIO:
{question}

INSTRUCCIONES OBLIGATORIAS:
1. Si el mensaje es un saludo (por ejemplo "hola" o "buenos días"), saluda con cortesía y pregunta en qué puedes ayudar, en una sola oración.
2. Si el mensaje es un agradecimiento o una despedida, responde con cortesía en una sola oración.
3. En cualquier otro caso responde exactamente: NO_INFO"""


def build_user_prompt(context: str, question: str) -> str:
    """
    Arma el mensaje de usuario para el LLM.

    Args:
        context:  Fragmentos numerados devueltos por el RAG ("" si no hubo relevantes).
        question: Mensaje original del usuario.

    Returns:
        Mensaje con el contexto delimitado y las reglas de respuesta, o la
        variante sin contexto que solo permite saludos y NO_INFO.
    """
    if not context:
        return _NO_CONTEXT_PROMPT_TEMPLATE.format(question=question)
    return _GROUNDED_PROMPT_TEMPLATE.format(context=context, question=question)


def is_missing_info_answer(answer: str) -> bool:
    """Indica si el modelo declaró que el contexto no contiene la respuesta."""
    return NO_INFO_MARKER in answer.upper()


def remove_context_mentions(answer: str) -> str:
    """
    Quita del inicio de la respuesta frases como "Según <contexto>," o "Según el contexto
    proporcionado," y cualquier etiqueta <contexto> suelta: el usuario no ve esa estructura.
    """
    without_preamble = _CONTEXT_PREAMBLE_PATTERN.sub("", answer)
    cleaned = _CONTEXT_TAG_PATTERN.sub("", without_preamble).strip()
    return cleaned[:1].upper() + cleaned[1:]
