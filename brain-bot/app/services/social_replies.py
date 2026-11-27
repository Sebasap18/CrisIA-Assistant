# app/services/social_replies.py
"""
Respuestas fijas para saludos, agradecimientos y despedidas.

Un mensaje así no consulta los documentos. Dejárselo al modelo de 3B era poco
fiable (respondía "No tengo esa información" a un "gracias" o saludaba con
"Buenos días" a cualquier hora) y además gastaba tres llamadas a Ollama.

Un mensaje es social solo si NO tiene palabras de contenido (ver lexical_overlap):
"gracias, ¿tienen vacantes?" sigue el flujo normal de consulta.
"""
from app.services.lexical_overlap import extract_word_stems, tokenize_words

_THANKS_MARKERS = frozenset({"gracias", "agradezco", "agradecido", "agradecida"})
_FAREWELL_MARKERS = frozenset({"chao", "chau", "adios", "bye", "hasta", "luego"})
_GREETING_MARKERS = frozenset({"hola", "buenas", "buenos", "buen", "saludos", "hey"})

# El orden decide: "muchas gracias, buenas tardes" se responde como agradecimiento
_SOCIAL_REPLIES: tuple[tuple[frozenset[str], str], ...] = (
    (_THANKS_MARKERS, "¡Con gusto! ¿Hay algo más en lo que pueda ayudarte?"),
    (_FAREWELL_MARKERS, "¡Hasta pronto! Que tengas un excelente día."),
    (_GREETING_MARKERS, "¡Hola! ¿En qué puedo ayudarte?"),
)


def find_social_reply(text: str) -> str:
    """Retorna la respuesta fija si el mensaje es solo un saludo, agradecimiento o despedida; si no, ""."""
    if extract_word_stems(text):
        return ""

    words = set(tokenize_words(text))
    return next((reply for markers, reply in _SOCIAL_REPLIES if words & markers), "")
