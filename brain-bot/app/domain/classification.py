# app/domain/classification.py
"""
Objeto de entrada del clasificador de intenciones.

Agrupa los datos que necesita IClassifierService.classify para no pasar
más de tres parámetros por método. Es un objeto interno: no se serializa
hacia la API ni hacia la base de datos.
"""
from dataclasses import dataclass

# Etiqueta de los documentos que aplican a cualquier departamento (metadato "deals")
GENERAL_DEPARTMENT = "general"


@dataclass(frozen=True)
class ClassificationRequest:
    """
    Datos necesarios para clasificar un mensaje según la configuración del cliente.

    Attributes:
        text:               Mensaje actual del usuario.
        previous_user_text: Mensaje anterior del usuario en la sesión ("" si no hay).
                            Ayuda a clasificar preguntas de seguimiento cortas.
        prompt_template:    Plantilla del cliente; puede contener el marcador {message}.
        valid_categories:   Categorías permitidas para el cliente.
        fallback_category:  Categoría a usar si la clasificación falla.
    """

    text: str
    previous_user_text: str
    prompt_template: str
    valid_categories: frozenset[str]
    fallback_category: str
