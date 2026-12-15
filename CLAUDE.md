# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Qué es

CrisIA: chatbot corporativo de AccessPark con RAG sobre documentos propios, que corre con Ollama local. Dos partes:

- `brain-bot/`: API FastAPI multicliente (Python 3.13) con Ollama (LLM y embeddings), ChromaDB (vectores), PostgreSQL (clientes, documentos, historial) y Redis (historial opcional por cliente).
- `widget/`: web component `<accesspark-bot>` (Lit + TypeScript + Vite) que consume la API.

El objetivo de diseño es que el bot responda **solo** con lo que dicen los documentos de `brain-bot/context/` y escale a un correo cuando no lo sabe. Casi toda la lógica existe para contener las alucinaciones de modelos pequeños (llama3.2 de 3B).

## Comandos

Desde `brain-bot/` (salvo el widget). En la consola de Windows usar `PYTHONIOENCODING=utf-8` para ver bien las tildes.

```
pip install -r requirements.txt
uvicorn main:app --reload                       # API en :8000 (/docs, /health); el widget espera el puerto 8000
python -m app.scripts.ingest                    # (re)indexa los clientes de INGEST_CLIENT_IDS
python -m app.scripts.ingest --client-ids accesspark_001
python -m app.scripts.evaluate_retrieval        # prueba de regresión de la recuperación
python -m compileall -q app main.py             # chequeo rápido de sintaxis
ollama create <nombre> -f Modelfile_accesspark_web_page
```

Hay que crear `.env` a partir de `.env.example` (necesita PostgreSQL; Redis solo para clientes con `history_type = REDIS`). Widget, desde `widget/`: `npm install`, `npm run dev`, `npm run build` (`tsc && vite build`).

No hay pruebas unitarias ni linter. La única prueba es `evaluate_retrieval`: de solo lectura, necesita Ollama encendido, usa un juego fijo en `app/scripts/retrieval_eval_cases.py` y sale con código 1 si baja de 33/41 aciertos o deja pasar más de 1 de las 19 preguntas ajenas (hoy: 35/41 y 0/19; las 6 preguntas del dominio que fallan comparten poco vocabulario con su fragmento y se escalan). Si se edita una frase de `context/`, hay que actualizar el caso que la espera.

## Flujo de un mensaje

`ChatService._answer_message` (`app/services/chat_service.py`) encadena servicios inyectados por interfaces (`app/domain/interfaces.py`, agrupados en `ChatDependencies`):

1. Saludo, gracias o despedida: respuesta fija (`social_replies.py`), sin llamar al LLM.
2. Historial de la sesión, en Redis o PostgreSQL según `client.history_type` (`memory_service.get_memory_repository`).
3. `query_rewriter_service.py` reescribe preguntas de seguimiento ("¿y si sigue sin funcionar?"). Solo actúa con historial y si la pregunta tiene 1 o 2 palabras de contenido, y descarta la reescritura si pierde las palabras del usuario.
4. `classifier_service.py` clasifica la intención con las categorías y el prompt de la fila `core.client`. Hoy solo decide qué mensaje de escalamiento usar: el bono por departamento del RAG está en 0.
5. `rag_service.py` busca en todos los documentos del cliente, descarta por similitud (`RAG_MIN_SIMILARITY`) y, fragmento por fragmento, exige dos raíces de palabras en común con la pregunta (`lexical_overlap.py`; o todas las de la pregunta si tiene menos de dos). Sin contexto relevante, o con la búsqueda caída, devuelve vacío.
6. Si el contexto está vacío, `ChatService` responde con el mensaje fijo de `escalation_messages.py` **sin llamar al LLM** (así la derivación no depende de que el modelo escriba `NO_INFO`). Si hay contexto, `grounded_prompt.py` arma el prompt: contexto en `<contexto>` y reglas después de la pregunta; si el contexto no responde, el modelo debe contestar `NO_INFO` y el código lo cambia por ese mismo mensaje.
7. En memoria se guarda lo que escribió el usuario, no la pregunta reescrita.

## Cosas que no se ven leyendo un solo archivo

- **Multicliente en la BD** (esquema `core`: `client`, `context_document`, `chat_history`). Cada cliente trae su `system_prompt`, `model`, `history_type` y configuración del clasificador. El `SYSTEM` de los Modelfiles no se usa porque siempre se envía el `system_prompt` de la BD; del Modelfile solo importan el modelo base y los parámetros que el código no fija (`top_p`, `top_k`, `stop`).
- **Qué se indexa:** únicamente los archivos registrados en `core.context_document`, con `meta_data` `{"deals": "<departamento>"}`. Los PDF de `context/` no están registrados (dos son casi solo imagen y necesitan OCR).
- **Departamentos y escalamiento están en código** (`escalation_messages.py`, por `client_id`): un cliente nuevo necesita su perfil allí.
- **Llamadas a Ollama** (httpx a `/api/chat`) con `options` explícitas y `keep_alive: -1`. El clasificador y el reescritor mandan su propio mensaje `system` para que Ollama no inyecte el del Modelfile, y todos usan el mismo `num_ctx` para que no recargue el modelo. `OLLAMA_CLASSIFIER_TIMEOUT` (10 s) se excede en la primera carga y entonces se usa la categoría de respaldo.
- **Índice vectorial:** colección `crisia_docs` (coseno, similitud = 1 − distancia). Ingesta y RAG deben usar siempre `app/core/vectorstore.py` y `app/core/embeddings.py` (prefijos propios de `nomic-embed-text`). La ingesta es idempotente por ids `cliente:archivo:posición`.
- **Formato de `context/*.txt`:** `document_chunker.py` parte por entradas: "Título:" y una entrada por línea, con el título antepuesto a cada fragmento. Mantener ese formato al editar.
- **Cambiar embeddings, chunking o documentos** exige otro `RAG_COLLECTION_NAME`, reindexar, correr `evaluate_retrieval` y recalibrar `RAG_MIN_SIMILARITY` (hoy 0.55). La colección anterior `langchain` sigue en el mismo `chroma_db` como respaldo.
- **Los módulos de servicios terminan con `_: IProtocolo = Servicio()`**, que instancia el servicio al importar: importar `rag_service` abre ChromaDB.
- **Widget:** `src/chat/crisIA-bot.ts` envía `{client_id, session_id, text}` a `http://127.0.0.1:8000/api/chat` (URL fija en el código) y guarda el `session_id` en `sessionStorage`. El atributo `client-id` del elemento elige el cliente. CORS está abierto a `*` en `main.py`.
- Los nombres `client_id`, `deals`, `history_type` y las columnas de `core.*` son contratos con la BD y el widget: no se renombran.

## Cuidados con el repo

- `db_credencials.txt` y `brain-bot/context/apikey.txt` contienen credenciales: no leerlos ni imprimirlos. Están en `.gitignore` (se sacaron del índice el 2026-11-26), pero siguen en el historial de git, así que las credenciales deben rotarse.
- Todo lo de `context/` puede acabar en una respuesta pública del widget: no escribir credenciales ahí. `support_context.txt` y `gw_technical_config_context.txt` tuvieron una clave de cámaras en texto plano; verificar que ya no esté.
- El `.gitignore` de la raíz cubre credenciales, `node_modules/` y `__pycache__/`, pero no afecta a lo que ya estaba rastreado: `widget/node_modules` se sacó del índice (cambio sin commitear), pero siguen rastreados `brain-bot/chroma_db/chroma.sqlite3` (aunque `chroma_db/` está en `brain-bot/.gitignore`) y tres `__pycache__`. No usar `git add -A` ni `git commit -a`; agregar por ruta.
- En esta máquina git responde "dubious ownership". Para leer usar `git -c safe.directory=C:/Sebastian/CrisIA-Assistant ...` sin tocar la configuración global.
- El código Python sigue las reglas de estilo del CLAUDE.md global del usuario (sin `else`, máximo 3 parámetros, métodos cortos, identificadores en inglés, comentarios en español); mantenerlas.
