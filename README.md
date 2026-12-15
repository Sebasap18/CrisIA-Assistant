# CrisIA · Asistente conversacional con RAG

CrisIA es una base para crear asistentes que responden **con tus propios documentos**, usando modelos de lenguaje que corren en tu infraestructura. Incluye memoria de conversación, varios clientes en un mismo despliegue y un widget web que se incrusta en cualquier página.

Su principio central: si la respuesta no está en los documentos, el asistente no la inventa. Lo dice y deriva el caso a una persona o a un área.

---

## Bondades

- **Respuestas fundamentadas (RAG).** El sistema busca los fragmentos de tus documentos más relevantes para cada pregunta y solo le entrega al modelo esos fragmentos, dentro de un bloque delimitado y con la instrucción de no usar conocimiento externo.
- **Escalamiento cuando falta información.** Cuando no hay contexto relevante, o el modelo indica que el contexto no contiene la respuesta, el usuario recibe un mensaje fijo con el canal de contacto que configures. No es una garantía: si el contexto recuperado es irrelevante, el modelo puede responder de memoria (ver [Estado actual y limitaciones](#estado-actual-y-limitaciones)).
- **Modelos locales.** La generación, la clasificación y los embeddings corren con [Ollama](https://ollama.com). Las conversaciones no salen de tu infraestructura mientras no conectes servicios externos.
- **Multicliente.** Un solo despliegue atiende varios clientes, áreas o productos. Cada uno tiene sus documentos, su prompt de sistema, su modelo, sus categorías de clasificación y su memoria, aislados por `client_id`.
- **Memoria configurable por cliente.** El historial se guarda en Redis (efímero, expira a la hora) o en PostgreSQL (persistente), según lo que necesite cada cliente.
- **Preguntas de seguimiento.** Una pregunta como «¿y si sigue sin funcionar?» se reescribe con el tema de la conversación antes de buscar en los documentos.
- **Cortesía sin costo.** Saludos, agradecimientos y despedidas se responden con texto fijo, sin llamar al modelo.
- **Clasificación de intención.** Un clasificador con salida restringida a tus categorías (por ejemplo, ventas, soporte o general). Sirve para enrutar cada consulta.
- **Ingesta repetible.** Reindexar no duplica fragmentos: cada uno tiene un identificador estable, y los fragmentos obsoletos se eliminan.
- **Evaluación medible.** Un juego de preguntas con frases esperadas y un script que sale con código 0 o 1. Sirve para detectar regresiones al cambiar el modelo, el umbral o los documentos.
- **Widget embebible.** Un web component (Lit + TypeScript) que se usa con una etiqueta HTML y atributos.

---

## Aplicabilidad

CrisIA sirve en cualquier contexto donde existan documentos de texto y preguntas repetitivas:

| Contexto | Ejemplo de uso |
|---|---|
| Soporte técnico y mesa de ayuda | Procedimientos de diagnóstico y fallas frecuentes de equipos o software |
| Atención al cliente | Condiciones, tarifas, políticas y preguntas frecuentes |
| Talento humano | Beneficios, procesos internos, vacantes y canales de contacto |
| Documentación de producto o de API | Consultas sobre funciones, parámetros y ejemplos |
| Operación de software | Guías paso a paso con los nombres exactos de menús y botones |
| Conocimiento normativo o legal | Consultas sobre textos oficiales, con revisión humana del contenido |

**Encaja bien cuando** la respuesta está escrita en los documentos, cuando hay que guiar un procedimiento o cuando lo correcto es derivar a una persona.

**Todavía no es adecuado para** ejecutar acciones en sistemas externos, consultar datos en vivo (inventarios, estado de equipos, saldos), responder desde PDF escaneados sin OCR, ni sustituir un juicio que no está en los documentos.

---

## Arquitectura

### Vista general

```
Widget <accesspark-bot> ──POST /api/chat──▶ API FastAPI ──▶ ChatService (orquestador)
                                                                 │
  1  Respuesta fija ◀── saludos, agradecimientos, despedidas (sin modelo)
  2  Historial      ◀──▶ Redis o PostgreSQL, según el cliente
  3  Reescritura    ◀──▶ Ollama (solo preguntas de seguimiento)
  4  Clasificación  ◀──▶ Ollama (salida restringida a las categorías del cliente)
  5  Recuperación   ◀──▶ ChromaDB + embeddings de Ollama (umbral y vocabulario por fragmento)
                         └─ sin contexto o búsqueda caída: mensaje de derivación (sin modelo)
  6  Generación     ◀──▶ Ollama  ──▶ si responde NO_INFO: mensaje de derivación
  7  Guardar        ──▶ Redis o PostgreSQL
```

### Flujo de un mensaje

1. Si el texto es un saludo, un agradecimiento o una despedida, se responde con texto fijo y termina.
2. Se cargan los últimos mensajes de la sesión.
3. Si es una pregunta corta de seguimiento, se reescribe usando el historial. La reescritura se descarta si pierde las palabras del usuario.
4. Se clasifica la pregunta en una de las categorías del cliente. Si el clasificador falla, se usa la categoría de respaldo.
5. Se buscan los fragmentos más similares entre los documentos del cliente. Solo se conservan los que superan el umbral de similitud y, uno por uno, comparten al menos dos raíces de palabras con la pregunta.
6. Si no queda ningún fragmento (o la búsqueda falló), se responde con el mensaje de derivación sin llamar al modelo y se salta al paso 9.
7. Se arma el mensaje: el prompt de sistema del cliente, el historial y la pregunta con el contexto dentro de `<contexto>`, seguida de las reglas de respuesta.
8. El modelo responde con temperatura 0. Si responde `NO_INFO`, el código lo sustituye por el mensaje de derivación.
9. Se guarda la pregunta original del usuario y la respuesta final.

### Componentes

| Capa | Tecnología | Dónde está |
|---|---|---|
| API | FastAPI | `brain-bot/main.py`, `brain-bot/app/routers/chat_router.py` |
| Orquestador | `ChatService`, con dependencias inyectadas por interfaces | `brain-bot/app/services/chat_service.py`, `brain-bot/app/domain/interfaces.py` |
| Recuperación | ChromaDB y embeddings de Ollama | `brain-bot/app/services/rag_service.py`, `brain-bot/app/core/vectorstore.py`, `brain-bot/app/core/embeddings.py` |
| Generación y clasificación | Ollama | `brain-bot/app/services/llm_service.py`, `brain-bot/app/services/classifier_service.py`, `brain-bot/app/services/query_rewriter_service.py` |
| Control de respuesta | Prompt con contexto delimitado, `NO_INFO` y derivación | `brain-bot/app/services/grounded_prompt.py`, `brain-bot/app/services/escalation_messages.py` |
| Memoria | Redis o PostgreSQL | `brain-bot/app/services/memory_service.py`, `brain-bot/app/repositories/memory_repository.py`, `brain-bot/app/repositories/history_repository.py` |
| Configuración por cliente | PostgreSQL, esquema `core` | `brain-bot/app/domain/models.py` |
| Ingesta | Lectura de `.txt` y `.pdf`, fragmentación e indexación | `brain-bot/app/scripts/ingest.py`, `brain-bot/app/services/document_chunker.py` |
| Widget | Web component con Lit | `widget/src/chat/crisIA-bot.ts` |

### Principios de diseño

- **Interfaces.** Cada servicio implementa un protocolo (`app/domain/interfaces.py`). Cambiar de proveedor de modelos o de vectores significa escribir una clase nueva que cumpla el protocolo, sin tocar el orquestador.
- **Configuración por entorno.** Todas las variables se leen con `pydantic-settings` desde `.env` (ver [Configuración](#configuración)).
- **Contención de alucinaciones.** El modelo recibe solo el contexto recuperado y una regla de respuesta. Esto reduce las respuestas inventadas, pero no las elimina: la verificación del contexto tiene fallos conocidos (ver limitaciones).

---

## Requisitos

- Python 3.13
- Node.js (para compilar el widget)
- [Ollama](https://ollama.com) con un modelo de chat y `nomic-embed-text`
- PostgreSQL
- Redis, solo si algún cliente usa memoria en Redis

---

## Puesta en marcha

### 1. Modelos en Ollama

```bash
ollama pull llama3.2
ollama pull nomic-embed-text
```

Opcional: crea un modelo propio con un `Modelfile` (sistema, parámetros). El repositorio incluye dos `Modelfile` de un despliegue concreto; úsalos como referencia.

```bash
ollama create mi-asistente -f Modelfile
```

### 2. Backend

```bash
cd brain-bot
cp .env.example .env        # en Windows: copy .env.example .env
# Edita .env: DATABASE_URL es obligatoria
pip install -r requirements.txt
uvicorn main:app --reload   # API en http://127.0.0.1:8000 (documentación en /docs)
```

En Windows, si ves caracteres mal codificados en la consola, define `PYTHONIOENCODING=utf-8` antes de ejecutar (en PowerShell: `$env:PYTHONIOENCODING = "utf-8"`).

### 3. Widget

```bash
cd widget
npm install
npm run dev        # servidor de desarrollo con Vite
npm run build      # tsc && vite build
```

Incrusta el asistente en una página:

```html
<script type="module" src="/src/chat/crisIA-bot.ts"></script>
<accesspark-bot client-id="cliente_demo" theme-color="#08254E" bot-name="Asistente"></accesspark-bot>
```

Atributos disponibles: `client-id`, `theme-color`, `font-family`, `icon-src` y `bot-name`. La etiqueta `accesspark-bot` se define en `widget/src/chat/crisIA-bot.ts`; si quieres otro nombre, cámbialo ahí. Las tres opciones del menú inicial (ventas, talento humano y soporte) están escritas en ese mismo archivo, no se configuran por cliente.

**Incrustarlo en otra aplicación (ejemplo: Vue 2 con Vue CLI).** El widget se probó como una copia en JavaScript dentro de un front de Vue 2.6. Lo que hizo falta:

- Instalar `lit` y `raw-loader`.
- En `vue.config.js`, transpilar Lit con `transpileDependencies: ['lit', 'lit-html', 'lit-element', '@lit/reactive-element']` y agregar una regla de `file-loader` para los `.ico`.
- Importar el archivo una vez (por ejemplo desde el diseño principal) y poner `<accesspark-bot client-id="...">` en la plantilla. Los estilos se cargan con `!!raw-loader!`.
- Con Node 17 o superior y webpack 4, compilar con `NODE_OPTIONS=--openssl-legacy-provider`.
- Revisar que el `.gitignore` de la aplicación no ignore la carpeta del logo: una regla como `/**/static/` deja el logo fuera del repositorio y la compilación falla en una copia limpia.

Cada copia del widget lleva su propia URL y sus propias opciones de menú, así que un cambio en una no llega a la otra.

---

## Configuración

Las variables se leen de `brain-bot/.env`. Estos son los valores por defecto del código.

| Variable | Por defecto | Descripción |
|---|---|---|
| `DATABASE_URL` | — (obligatoria) | Conexión a PostgreSQL |
| `REDIS_HOST`, `REDIS_PORT`, `REDIS_DB` | `localhost`, `6379`, `0` | Redis, para clientes con memoria en Redis |
| `OLLAMA_BASE_URL` | `http://localhost:11434` | Servidor de Ollama |
| `OLLAMA_TIMEOUT` | `60.0` | Tiempo máximo de la generación, en segundos |
| `OLLAMA_CLASSIFIER_TIMEOUT` | `10.0` | Tiempo máximo del clasificador y del reescritor, en segundos |
| `OLLAMA_EMBED_MODEL` | `nomic-embed-text` | Modelo de embeddings |
| `OLLAMA_TEMPERATURE` | `0.0` | Temperatura de generación |
| `OLLAMA_NUM_CTX` | `8192` | Ventana de contexto |
| `OLLAMA_REPEAT_PENALTY` | `1.0` | Penalización por repetición (1.0 significa ninguna) |
| `CHROMA_PATH` | `./chroma_db` | Carpeta de la base vectorial |
| `RAG_COLLECTION_NAME` | `crisia_docs` | Colección de ChromaDB; cámbiala al cambiar de modelo de embeddings |
| `RAG_TOP_K` | `5` | Fragmentos candidatos por consulta |
| `RAG_MIN_SIMILARITY` | `0.55` | Similitud coseno mínima para aceptar un fragmento; recalibra con tu dominio |
| `RAG_DEPARTMENT_BONUS` | `0.0` | Preferencia por los fragmentos del departamento detectado; `0` la desactiva |
| `HISTORY_MAX_TURNS` | `6` | Mensajes de historial que se recuperan por sesión |
| `INGEST_CLIENT_IDS` | dos identificadores de ejemplo | Clientes que procesa la ingesta por defecto, separados por coma |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASS` | `smtp.gmail.com`, `587`, vacíos | Reservadas para notificaciones; el servicio aún no está conectado |

Si cambias de modelo de embeddings, revisa también los prefijos en `brain-bot/app/core/embeddings.py`. Hoy solo están definidos para `nomic-embed-text`.

---

## Cargar clientes y documentos

El repositorio **no incluye scripts para crear las tablas**. Las tablas del esquema `core` (`client`, `context_document` y `chat_history`) se definen en `brain-bot/app/domain/models.py`. Créalas con tu herramienta de migraciones, o con SQLAlchemy desde la raíz de `brain-bot`:

```python
from app.core.database import Base, engine
from sqlalchemy import text
from app.domain import models  # registra las tablas

with engine.begin() as connection:
    connection.execute(text("CREATE SCHEMA IF NOT EXISTS core"))
Base.metadata.create_all(engine)
```

Luego registra un cliente y sus documentos:

```sql
INSERT INTO core.client
  (client_id, company_name, system_prompt, model, status, history_type,
   classifier_categories, classifier_fallback)
VALUES
  ('cliente_demo', 'Empresa Demo', 'Eres el asistente de Empresa Demo. Responde de forma breve y amable.',
   'llama3.2', 'ACTIVE', 'POSTGRES', '["ventas", "soporte", "general"]', 'general');

INSERT INTO core.context_document (client_id, file_name, file_path, meta_data)
VALUES ('cliente_demo', 'manual_soporte.txt', 'context/manual_soporte.txt', '{"deals": "soporte"}');
```

- `history_type` acepta `POSTGRES` o `REDIS`.
- `file_path` es relativa a `brain-bot/`.
- `meta_data.deals` asigna el departamento del documento. Usa `general` para documentos que aplican a todos.

Indexa los documentos:

```bash
python -m app.scripts.ingest --client-ids cliente_demo
```

### Formato de los documentos de texto

Los `.txt` se fragmentan por entrada. Un bloque es un conjunto de líneas separado por una línea en blanco. La primera línea de cada bloque, si termina en `:`, es el título de la sección y se antepone a cada fragmento:

```text
Política de devoluciones:
Los productos pueden devolverse dentro de 30 días con factura.
El reembolso se hace por el mismo medio de pago.

Horarios de atención:
Lunes a viernes, de 8 a 18 h.
```

Los PDF se leen por página. Las páginas sin texto extraíble (imágenes) se avisan en el log y no se indexan, porque el proyecto no incluye OCR.

---

## Evaluar la recuperación

```bash
python -m app.scripts.evaluate_retrieval
```

El script ejecuta los casos de `brain-bot/app/scripts/retrieval_eval_cases.py`. Cada caso del dominio trae una frase literal que debe aparecer en el contexto recuperado. Los casos ajenos no deben recibir contexto. El script sale con código 0 si cumple los mínimos y con 1 si no, así que sirve en integración continua.

Para tu dominio, reemplaza los casos por preguntas reales de tus usuarios y frases literales de tus documentos. Los mínimos (`MIN_HITS` y `MAX_FALSE_POSITIVES`) están como constantes en `brain-bot/app/scripts/evaluate_retrieval.py`.

---

## Estructura del repositorio

```
CrisIA-Assistant/
├── brain-bot/                 Backend: API, servicios, ingesta y evaluación
│   ├── main.py                Punto de entrada de FastAPI
│   ├── app/core/              Configuración, base de datos, embeddings y vectorstore
│   ├── app/domain/            Interfaces, modelos ORM y esquemas de la API
│   ├── app/services/          Orquestador, RAG, clasificador, reescritor, memoria y prompts
│   ├── app/repositories/      Acceso al historial en Redis y PostgreSQL
│   ├── app/routers/           Endpoints HTTP
│   ├── app/scripts/           Ingesta y evaluación de la recuperación
│   ├── context/               Documentos de contexto de ejemplo
│   └── Modelfile_*            Ejemplos de modelos personalizados de Ollama
└── widget/                    Web component del asistente (Lit + TypeScript + Vite)
```

---

## Estado actual y limitaciones

- **La API no tiene autenticación** y acepta peticiones de cualquier origen (CORS abierto). No la expongas a internet sin protegerla.
- **Las credenciales no deben ir en los documentos de contexto.** El asistente las puede entregar tal cual si las encuentra.
- **No hay una suite de pruebas.** La evaluación de la recuperación tiene su script. Las pruebas de la API, del aislamiento y de las caídas están como scripts en `docs/evidencias/`, sin un ejecutor común.
- **La verificación de vocabulario prioriza no entregar contexto ajeno sobre cubrir todas las preguntas.** Cada fragmento debe compartir dos raíces de palabras con la pregunta. En el juego de evaluación, 35 de 41 preguntas del dominio reciben su fragmento y ninguna de las 19 ajenas recibe contexto; las 6 restantes se derivan al área aunque la respuesta exista, porque comparten poco vocabulario con su fragmento. Escribir los documentos con las palabras que usan los usuarios mejora ese punto.
- **Una coincidencia de vocabulario no garantiza que el fragmento responda.** Dos palabras compartidas con un fragmento que no responde la pregunta todavía pueden llegar al modelo, que podría inventar. La regla `NO_INFO` es la última barrera y un modelo pequeño no la cumple siempre.
- **Sin contexto relevante, o con la búsqueda caída, la respuesta es el mensaje de derivación** y no se llama al modelo. Si Ollama está caído por completo, el usuario recibe ese mismo mensaje y no un aviso de servicio no disponible.
- **Con Redis caído, cada consulta tarda decenas de segundos** y el historial se pierde sin aviso visible para el usuario.
- **Los errores de base de datos o de ChromaDB al atender una petición devuelven HTTP 500** sin mensaje para el usuario.
- **No hay creación automática de tablas ni migraciones.** Ver [Cargar clientes y documentos](#cargar-clientes-y-documentos).
- **Los mensajes de derivación por departamento viven en código** (`brain-bot/app/services/escalation_messages.py`). Un cliente nuevo recibe un mensaje genérico hasta que se configure su perfil.
- **El widget apunta a una URL fija** (`http://127.0.0.1:8000/api/chat`). Cámbiala en `widget/src/chat/crisIA-bot.ts` para otros entornos, y en cada copia que hagas del widget: solo funciona donde corre el servicio.
- **No hay OCR.** Los PDF escaneados no se indexan.
- **Un solo proceso.** No hay escalado horizontal, colas ni caché de respuestas.
- **No hay integración con sistemas externos ni ejecución de acciones.** El asistente responde a partir de documentos.
- **El servicio de notificaciones está definido** (`brain-bot/app/services/notification_service.py`), pero no se usa en el flujo.
- **Clasificador y reescritor usan el mismo modelo que la generación.** Un modelo pequeño puede equivocarse en la clasificación. Los modelos más grandes responden mejor, pero tardan más: en pruebas locales, un modelo de 8B fue unas tres veces más lento que uno de 3B.

## Antes de producción

- Añadir autenticación a la API y restringir los orígenes permitidos.
- Mover las credenciales a un gestor de secretos y revisar que no estén en los documentos ni en el historial de git.
- Definir una política de retención y depuración del historial, y un aviso de tratamiento de datos en el widget.
- Hacer HTTPS obligatorio y parametrizar la URL de la API.
- Probar la integración con PostgreSQL y Redis, y la caída de Ollama o de ChromaDB.
- Precargar los modelos al arrancar para evitar la primera consulta lenta.
- Mejorar la cobertura de la verificación de vocabulario (hoy se derivan 6 de 41 preguntas del juego de evaluación) y medir con un juego de prueba independiente.
- Probar con Redis activo: en las pruebas de esta versión no estaba disponible.

---

## Licencia

Pendiente de definir.
