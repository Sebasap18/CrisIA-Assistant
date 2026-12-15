# app/services/lexical_overlap.py
"""
Verificación léxica entre la pregunta del usuario y los fragmentos recuperados.

Los embeddings por sí solos dan similitudes parecidas para una pregunta del dominio
y para una ajena ("hola", "capital de Francia"), sobre todo con modelos entrenados
principalmente en inglés. Como segunda señal independiente del modelo, se exige que cada
fragmento comparta con la pregunta al menos dos palabras de contenido (o todas las de la
pregunta, si tiene menos de dos). Una sola coincidencia casual, como un término genérico
("web"), no basta para dar por relacionado un fragmento.

Las palabras se comparan por sus primeras letras (raíz aproximada), así "atascaron"
coincide con "atascos" y "descartar" con "descarto".
"""
import re
import unicodedata

_MIN_WORD_CHARS = 3
_STEM_CHARS = 5
_MIN_SHARED_STEMS = 2
_WORD_PATTERN = re.compile(r"[a-z0-9]+")

# Palabras sin contenido (sin tildes). Incluye saludos y cortesías, que no son tema de consulta.
_STOPWORDS = frozenset({
    # artículos, preposiciones y conectores
    "que", "los", "las", "del", "una", "uno", "unos", "unas", "por", "con", "para", "sin",
    "sus", "mis", "tus", "nos", "les", "muy", "mas", "tan", "hay", "pero", "como", "cual",
    "cuales", "cuando", "donde", "quien", "quienes", "porque", "sobre", "entre", "desde",
    "hasta", "ante", "tras", "segun", "cada", "todo", "toda", "todos", "todas", "otro",
    "otra", "otros", "otras", "algo", "mucho", "poco", "aqui", "alli", "tambien", "solo",
    # verbos auxiliares y de petición frecuentes
    "ser", "son", "fue", "era", "esta", "este", "esto", "ese", "esa", "eso", "estoy",
    "estan", "estas", "tiene", "tienen", "tengo", "puedo", "puede", "pueden", "hacer", "hago",
    "hace", "haces", "hacen", "debo", "debe", "deben", "quiero", "quisiera", "necesito",
    "saber", "dime", "dame", "cuenta", "cuentame", "dar", "dan", "ver",
    # cantidades y tiempo genérico
    "cuanto", "cuanta", "cuantos", "cuantas", "hoy", "ayer", "ahora",
    # saludos, cortesías y relleno conversacional
    "hola", "gracias", "buenas", "buenos", "buen", "tardes", "noches", "dia", "dias", "favor",
    "ayuda", "ayudar", "chat", "bot", "vale", "listo", "saludos", "hey", "chao", "chau", "adios",
    "bye", "luego", "mucha", "muchas", "amable", "excelente", "genial", "perfecto", "nada", "tal",
})


def is_related_to_query(query: str, text: str) -> bool:
    """
    Indica si el texto comparte con la pregunta al menos dos raíces de palabras de contenido
    (o todas las de la pregunta, si tiene menos de dos). Una pregunta sin palabras de
    contenido ("hola") no se relaciona con ningún texto.
    """
    query_stems = extract_word_stems(query)
    required_stems = min(_MIN_SHARED_STEMS, len(query_stems))
    if required_stems == 0:
        return False
    return len(query_stems & extract_word_stems(text)) >= required_stems


def tokenize_words(text: str) -> list[str]:
    """Palabras del texto en minúsculas y sin tildes."""
    return _WORD_PATTERN.findall(_strip_accents(text.lower()))


def extract_word_stems(text: str) -> set[str]:
    """Raíces (primeras letras) de las palabras de contenido del texto, sin tildes ni mayúsculas."""
    return {
        word[:_STEM_CHARS]
        for word in tokenize_words(text)
        if len(word) >= _MIN_WORD_CHARS and word not in _STOPWORDS
    }


def _strip_accents(text: str) -> str:
    """Quita las tildes (á -> a) para comparar sin importar cómo escribió el usuario."""
    decomposed = unicodedata.normalize("NFD", text)
    return "".join(char for char in decomposed if unicodedata.category(char) != "Mn")
