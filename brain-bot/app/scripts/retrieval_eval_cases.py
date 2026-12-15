# app/scripts/retrieval_eval_cases.py
"""
Juego fijo de preguntas para evaluar la recuperación del RAG.

Cada pregunta del dominio trae una frase LITERAL que debe aparecer en el contexto
recuperado: si el fragmento correcto llega al modelo, la frase está en él. Las
preguntas ajenas no deben recibir ningún contexto.

Mantenimiento: si se edita un documento de `context/` y cambia una frase esperada,
actualizar el caso correspondiente. Para ampliar el juego, agregar un caso con una
pregunta como la escribiría un usuario real y una frase que solo exista en el
fragmento que la responde.
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class InDomainCase:
    """Pregunta cuya respuesta está en los documentos del cliente."""

    client_id: str
    question: str
    expected_phrase: str
    department: str


@dataclass(frozen=True)
class OutOfDomainCase:
    """Pregunta ajena al dominio: no debe recibir contexto."""

    client_id: str
    question: str


# Clientes (asistente de la página web y asistente de Gaston Web)
_WEB = "accesspark_001"
_GASTON = "accesspark_002"

# Departamentos del clasificador de cada cliente
_SUPPORT = "support"
_HUMAN_TALENT = "human_talent"
_SALES = "sales"
_POS_OPERATIONS = "pos_operations"
_REPORTS_ADMIN = "reports_admin"
_TECHNICAL_CONFIG = "technical_config"

IN_DOMAIN_CASES: tuple[InDomainCase, ...] = (
    # --- Página web: soporte técnico ---
    InDomainCase(_WEB, "¿Qué hago si el cajero no lee el código QR?", "a menos de 6 cm", _SUPPORT),
    InDomainCase(_WEB, "El cajero no lee la tarjeta Mifare", 'botón "Reset"', _SUPPORT),
    InDomainCase(_WEB, "La aplicación del cajero se quedó en Procesando", "SmartPay.exe", _SUPPORT),
    InDomainCase(_WEB, "Se atascó un billete en el cajero", "Path Switch", _SUPPORT),
    InDomainCase(_WEB, "Se atascaron las monedas del hopper", "600 monedas", _SUPPORT),
    InDomainCase(_WEB, "¿Cada cuánto se limpia la pantalla táctil del kiosco?", "cada 15 días", _SUPPORT),
    InDomainCase(_WEB, "¿Cómo se hace el mantenimiento de las cámaras LPR?", "limpieza mensual de lentes", _SUPPORT),
    InDomainCase(_WEB, "¿Cómo configuro una cámara Hikvision?", "Por API", _SUPPORT),
    # --- Página web: talento humano y PQR ---
    InDomainCase(_WEB, "¿A qué correo envío una queja por un cobro errado?", "servicioalcliente@accesspark.co", _HUMAN_TALENT),
    InDomainCase(_WEB, "¿Qué datos debo dar para radicar una PQR?", "placa del vehículo", _HUMAN_TALENT),
    InDomainCase(_WEB, "¿Cuánto tarda la respuesta a una PQR?", "15 días hábiles", _HUMAN_TALENT),
    InDomainCase(_WEB, "¿Tienen vacantes de trabajo?", "Único Canal de Postulación", _HUMAN_TALENT),
    InDomainCase(_WEB, "¿Puedo enviar mi hoja de vida por el chat?", "no recibe hojas de vida", _HUMAN_TALENT),
    InDomainCase(_WEB, "¿Qué perfiles están buscando contratar?", "desarrolladores de software", _HUMAN_TALENT),
    InDomainCase(_WEB, "¿Dónde queda la sede administrativa?", "Carrera 22 # 80-59", _HUMAN_TALENT),
    InDomainCase(_WEB, "¿Cuántos años de experiencia tiene AccessPark?", "17 años", _HUMAN_TALENT),
    # --- Página web: ventas y portafolio ---
    InDomainCase(_WEB, "¿Qué es Gaston Web?", "plataforma administrativa SaaS", _SALES),
    InDomainCase(_WEB, "¿Qué es Pitty Monitor?", "orquestación Edge Computing", _SALES),
    InDomainCase(_WEB, "¿Qué es el Dispensador 2030?", "Dispensador AccessPark 2030 es un equipo", _SALES),
    InDomainCase(_WEB, "¿Qué barreras vehiculares manejan?", "Ditec QLK7EH", _SALES),
    InDomainCase(_WEB, "¿Qué datos necesito para pedir una cotización?", "número de carriles", _SALES),
    InDomainCase(_WEB, "¿Qué es el cajero SmartPay 2030QR?", "SmartPay 2030QR de AccessPark es una estación", _SALES),
    # --- Gaston Web: operación de caja ---
    InDomainCase(_GASTON, "¿Cómo abro turno en la caja web?", "Dinero base caja", _POS_OPERATIONS),
    InDomainCase(_GASTON, "¿Cómo aplico un descuento a un vehículo?", "Agregar descuentos", _POS_OPERATIONS),
    InDomainCase(_GASTON, "El datáfono muestra error de Timeout", "Transacción anulada en datáfono", _POS_OPERATIONS),
    InDomainCase(_GASTON, "¿Qué tipos de abonados existen?", "Locatario, Mensual, Prepago y VIP", _POS_OPERATIONS),
    InDomainCase(_GASTON, "¿Cómo renuevo una mensualidad?", "Pago abonado", _POS_OPERATIONS),
    InDomainCase(_GASTON, "¿Cómo funciona FlyPass al salir?", "logo de FlyPass", _POS_OPERATIONS),
    InDomainCase(_GASTON, "¿Cómo hago una factura electrónica con NIT?", "Validar documento", _POS_OPERATIONS),
    InDomainCase(_GASTON, "¿Cómo cierro el turno de caja?", "Cierre ciego", _POS_OPERATIONS),
    # --- Gaston Web: reportes ---
    InDomainCase(_GASTON, "¿Puedo exportar los reportes a Excel?", "exportables a formato Excel", _REPORTS_ADMIN),
    InDomainCase(_GASTON, "¿Qué muestra el reporte de cierres de caja?", "Dinero en caja", _REPORTS_ADMIN),
    InDomainCase(_GASTON, "¿Cómo veo la ocupación del parqueadero?", "Reporte Ocupación", _REPORTS_ADMIN),
    InDomainCase(_GASTON, "¿Qué es el reporte de registros purgados?", "Usuario de purga", _REPORTS_ADMIN),
    InDomainCase(_GASTON, "¿Cómo audito los descuentos o cortesías?", "Resumen Descuentos", _REPORTS_ADMIN),
    # --- Gaston Web: configuración técnica ---
    InDomainCase(_GASTON, "¿Cómo creo un sub-lote?", "Control sub-lote", _TECHNICAL_CONFIG),
    InDomainCase(_GASTON, "¿Cómo agrego una controladora?", "Tibbo", _TECHNICAL_CONFIG),
    InDomainCase(_GASTON, "¿Cómo descarto una falsa alerta en Pitty Monitor?", "Descartar alerta", _TECHNICAL_CONFIG),
    InDomainCase(_GASTON, "¿Cómo abro una barrera de forma remota?", "Apertura Manual", _TECHNICAL_CONFIG),
    InDomainCase(_GASTON, "¿Cuál es la URL del sistema local Gastoncito?", "http://gaston/view/login", _TECHNICAL_CONFIG),
    InDomainCase(_GASTON, "Cambié la IP de la cámara de inventario, ¿qué hago?", "pitty-talk", _TECHNICAL_CONFIG),
)

OUT_OF_DOMAIN_CASES: tuple[OutOfDomainCase, ...] = (
    OutOfDomainCase(_WEB, "¿Cuál es la capital de Francia?"),
    OutOfDomainCase(_WEB, "Dame una receta de arepas"),
    OutOfDomainCase(_WEB, "hola"),
    OutOfDomainCase(_WEB, "gracias"),
    OutOfDomainCase(_WEB, "Cuéntame un chiste"),
    OutOfDomainCase(_WEB, "¿Qué clima hace hoy en Bogotá?"),
    OutOfDomainCase(_GASTON, "¿Quién ganó el mundial de 2014?"),
    OutOfDomainCase(_GASTON, "hola"),
    OutOfDomainCase(_GASTON, "buenas tardes"),
    OutOfDomainCase(_GASTON, "gracias"),
    # --- Temas que existen, pero en los documentos del OTRO cliente (caso H-15 de la prueba en el widget) ---
    OutOfDomainCase(_WEB, "¿Cómo abro turno en la caja web?"),
    OutOfDomainCase(_WEB, "¿Cómo cierro el turno de caja?"),
    OutOfDomainCase(_WEB, "¿Cómo renuevo una mensualidad?"),
    OutOfDomainCase(_WEB, "¿Cómo aplico un descuento a un vehículo?"),
    OutOfDomainCase(_WEB, "¿Cómo creo un sub-lote?"),
    OutOfDomainCase(_GASTON, "¿Tienen vacantes de trabajo?"),
    OutOfDomainCase(_GASTON, "¿Puedo enviar mi hoja de vida por el chat?"),
    OutOfDomainCase(_GASTON, "¿Cómo radico una PQR?"),
    OutOfDomainCase(_GASTON, "¿Qué es el cajero SmartPay 2030QR?"),
)
