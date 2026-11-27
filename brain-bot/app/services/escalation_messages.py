# app/services/escalation_messages.py
"""
Mensajes fijos que reemplazan una respuesta NO_INFO del modelo.

Se escriben en código (no los genera el LLM) para que, cuando no hay
información, el usuario reciba siempre un canal de contacto real y no
una respuesta inventada.

Cada cliente tiene su propio perfil: el asistente de la página web deriva a
ventas, soporte o talento humano según el departamento detectado, mientras que
el de Gaston Web siempre deriva a soporte técnico. Si más clientes necesitan
mensajes propios, conviene mover estos textos a la tabla core.client.
"""
from dataclasses import dataclass, field


@dataclass(frozen=True)
class EscalationProfile:
    """Mensajes de escalamiento de un cliente: uno por departamento y uno por defecto."""

    default_message: str
    messages_by_department: dict[str, str] = field(default_factory=dict)


_GASTON_SUPPORT_MESSAGE = (
    "No tengo el detalle para esta consulta. "
    "Por favor, escribe a soportetecnico@accesspark.co."
)

# Cliente desconocido: no se inventa ningún canal de contacto
_GENERIC_PROFILE = EscalationProfile(default_message="No tengo esa información en este momento.")

_PROFILES_BY_CLIENT: dict[str, EscalationProfile] = {
    # Página web de AccessPark
    "accesspark_001": EscalationProfile(
        default_message=(
            "No tengo esa información. Puedes escribir a comercial@accesspark.co (ventas), "
            "directortecnico@accesspark.co (soporte técnico) o talentohumano@accesspark.co (empleo)."
        ),
        messages_by_department={
            "sales": (
                "No tengo esa información en este momento. "
                "Para ayudarte mejor, escribe a comercial@accesspark.co."
            ),
            "support": (
                "No tengo el detalle para esa consulta. "
                "Por favor, escribe a directortecnico@accesspark.co."
            ),
            "human_talent": (
                "No tengo esa información. "
                "Puedes escribir a talentohumano@accesspark.co."
            ),
        },
    ),
    # Gaston Web: todos los departamentos escalan al mismo correo
    "accesspark_002": EscalationProfile(default_message=_GASTON_SUPPORT_MESSAGE),
}


def find_escalation_message(client_id: str, department: str) -> str:
    """Retorna el mensaje del departamento para el cliente, o el mensaje por defecto del cliente."""
    profile = _PROFILES_BY_CLIENT.get(client_id, _GENERIC_PROFILE)
    return profile.messages_by_department.get(department, profile.default_message)
