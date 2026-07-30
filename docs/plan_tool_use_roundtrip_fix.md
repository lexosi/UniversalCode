# Plan — tool-use multi-turn round-trip fix — 2026-07-30

## Ticket (verbatim)

> El agent-loop multi-turn de tool-use NO funciona end-to-end contra NINGUNA API real (Claude ni DeepSeek). Lo destapó el fix de Session 1 (cablear el LLM real). Los 164 tests usan StubLLMPort → el wire real de tool round-trip JAMÁS se ejercita.
> - Claude `_format_messages` (~L165-171): reinyecta el resultado de tool como `{"role":"tool","content":<str>}` (Anthropic solo acepta user/assistant → 400). El bloque `tool_use` del assistant NUNCA se re-inyecta.
> - DeepSeek `_format_messages` (~L147): manda `role:"tool"` SIN `tool_call_id`, y el assistant previo sin array `tool_calls` → 400.
> - El loop (`tui/app.py` ~L398-434) reinyecta tool results como `Message(role=Role.TOOL, content=<str>)` — pierde los ids.
> - El domain `Message` (`domain/chat.py`) es role+content string (+metadata) — NO representa bloques tool_use ni tool_use_id.

## Type
bug-fix (corrección de wire-format; hipótesis CONFIRMED por inspección de código + 3 auditores + skill `claude-api` autoritativo)

## Affected systems
- `domain/chat.py`: `Message` no representa la estructura tool_use/tool_result. Núcleo del modelo.
- `adapters/llm/claude_adapter.py`: `_format_messages` emite wire inválido para Anthropic (tool_use omitido + role:tool ilegal).
- `adapters/llm/deepseek_adapter.py`: `_format_messages` emite wire inválido para OpenAI-compat (falta `tool_calls` + `tool_call_id`).
- `tui/app.py`: el loop pierde los ids al reconstruir la conversación in-memory.
- `tests/adapters/*`: falta el test wire-real (round-trip 2 turnos) — solo hay stub-based.
- NO afectados: `adapters/storage/sqlite_adapter.py`, `migrations/`, schema SQLite (ver decisión blast-radius abajo).

## Sprints touched
- none / ad-hoc (fix de corrección post-Session 1)

## Hypothesis status
- CONFIRMED: bug de wire-format verificado por lectura directa del código:
  - `claude_adapter.py:170` — `result.append({"role": msg.role.value, "content": msg.content})` — emite `role:"tool"` con string plano (ilegal en Anthropic) y NUNCA re-inyecta el bloque `tool_use` del assistant (el assistant guardado es solo `content` texto).
  - `deepseek_adapter.py:147` — `d: dict = {"role": msg.role.value, "content": msg.content}` — el mensaje tool NO lleva `tool_call_id`; el assistant previo NO lleva array `tool_calls`.
  - `app.py:414-434` — el assistant Message se construye solo con `content=assistant_text` (sin tool_calls); el tool result se guarda como `Message(role=Role.TOOL, content=str, metadata={"tool_call_id": tc.id})` — el id vive en metadata, que los adapters NO leen.

---

## DECISIÓN BLAST-RADIUS: ¿schema SQLite SÍ o NO?

**Decisión: NO se toca el schema SQLite ni `sqlite_adapter` ni `migrations`. La estructura tool_use/tool_call vive SOLO en la conversación IN-MEMORY del loop.**

### Evidencia de código (citada)

1. **El loop arranca la conversación FRESCA, sin rehidratar de disco** — `app.py:395`:
   ```python
   conversation: list[Message] = [user_msg]
   ```
   El `while turn < max_turns` (L398) itera sobre ESTA lista in-memory; nunca antepone historial persistido.

2. **El historial reload es DISPLAY-ONLY** — `app.py:167-184` (`on_mount`):
   ```python
   context = await self._load_context.execute()
   ...
   for msg in context.messages:
       self._render_message(msg)   # solo pinta en el chat log
   ```
   `context.messages` (de `load_project_context.py:55` → `storage.get_messages`) alimenta EXCLUSIVAMENTE `_render_message` (L176-184). Nunca entra en `conversation` ni en `llm.stream`.

3. **Conclusión**: los `Message` persistidos JAMÁS re-entran al `llm.stream`. Por tanto los adapters `_format_messages` solo reciben Messages construidos DENTRO del turno vivo (`conversation`). La persistencia puede seguir guardando `content` (display) + `metadata` sin la estructura tool tipada → **schema intacto, 0 migración, 0 riesgo de persistencia.**

### Consecuencia sobre el modelo de dominio
- `Message` gana campos tipados nuevos con default → `sqlite_adapter.add_message` (L118-138) los IGNORA (solo serializa `content` + `metadata`) y `get_messages` (L140-161) los reconstruye a default. Coherente con display-only. Sin cambios en storage.

### UNKNOWN acotado (no bloquea este fix)
- Si una feature FUTURA hace que el historial persistido re-entre al loop (multi-turn cross-restart real), ENTONCES sí habría que persistir la estructura tool (metadata_json ya podría alojarla sin migración de columnas). Fuera de scope. Flag para roadmap.

---

## Diseño del modelo de dominio (opción de menor churn, type-safe)

**Elegida: Opción B — campos opcionales tipados, `content` sigue siendo `str`.**

Extender `Message` (frozen dataclass) con:
- `tool_calls: tuple[ToolCall, ...] = ()` — bloques tool_use del assistant (reusa `ToolCall(id, name, args)` YA existente en `domain/tool.py`; args = dict con el input).
- `tool_call_id: str | None = None` — liga el Message de resultado (role=TOOL) a su tool_use por id.

### Por qué B y no A (`content: str | list[ContentBlock]`)
- Opción A obliga a que TODO consumidor de `.content` maneje `str | list` → rompe `_render_message` (app.py:176-184), `add_message` (sqlite:124-137, hace `message.content` como TEXT), `send_message.py:48-54`, y decenas de `Message(id, role, content=<str>)` en los 164 tests. mypy --strict marcaría cada operación string sobre `.content`. **Churn ALTO.**
- Opción B: `content` intacto en todos los sitios; los campos nuevos con default `()` / `None` → todas las construcciones `Message(id=..., role=..., content=...)` existentes siguen compilando sin tocar. **Churn MÍNIMO, mypy --strict limpio.**
- `ToolCall` ya vive en `domain/tool.py` (mismo layer domain) → import intra-domain, sin violar capas.
- Nota mypy: `Message` ya es no-hashable (tiene `metadata: dict`); `tuple[ToolCall,...]` con `args: dict` no cambia eso. Ningún sitio hashea Message (verificar en step 1, grep rápido).

---

## Atomic steps

1. **Edit**: `universalcode/domain/chat.py` — **target_lines**: `L3-L20` — importar `ToolCall` (from `universalcode.domain.tool`) y añadir a `Message` los campos `tool_calls: tuple[ToolCall, ...] = ()` y `tool_call_id: str | None = None` tras `metadata`. Verificar (grep) que ningún sitio hashea `Message`. Base type-safe de todo el fix.

2. **Edit**: `universalcode/adapters/llm/claude_adapter.py` — **target_lines**: `L165-L171` — reescribir `_format_messages` (refactor block, ~25 líneas): (a) ASSISTANT → `{"role":"assistant","content":[...]}` con bloque `{"type":"text","text":content}` (omitir si vacío) + un `{"type":"tool_use","id":tc.id,"name":tc.name,"input":tc.args}` por cada `msg.tool_calls`; (b) TOOL → **coalescer** en un mensaje `{"role":"user","content":[{"type":"tool_result","tool_use_id":msg.tool_call_id,"content":msg.content}]}`, fusionando TOOL consecutivos en UN solo user msg (Anthropic: todos los tool_result en un user — WIRE doc L26); (c) USER texto plano se mantiene `{"role":"user","content":str}`. SYSTEM sigue skip (L168-169).

3. **Edit**: `universalcode/adapters/llm/deepseek_adapter.py` — **target_lines**: `L140-L153` — reescribir `_format_messages` (refactor block): (a) ASSISTANT con `msg.tool_calls` → añadir `"tool_calls":[{"id":tc.id,"type":"function","function":{"name":tc.name,"arguments":json.dumps(tc.args)}}]` y `content` = texto o `None` si vacío; preservar el bloque `reasoning_content` existente (L148-151); (b) TOOL → `{"role":"tool","tool_call_id":msg.tool_call_id,"content":msg.content}`; (c) USER/system sin cambios. `import json` ya presente (L3).

4. **Edit**: `universalcode/tui/app.py` — **target_lines**: `L410-L434` — en el loop: (a) mover `tool_calls = extract_tool_calls(events)` ANTES de construir el assistant Message; (b) construir el assistant Message con `tool_calls=tuple(tool_calls)` y crearlo si `assistant_text OR tool_calls` (no solo si hay texto — Claude exige el assistant tool_use msg aunque no haya texto); (c) el tool result Message: `Message(id=..., role=Role.TOOL, content=result_content, tool_call_id=tc.id)` (campo tipado; el `metadata` queda opcional/redundante). Propaga los ids por la conversación in-memory.

5. **Edit**: `tests/adapters/test_claude_adapter.py` — **target_lines**: NEW (append función de test) — test wire-real round-trip 2 turnos con `httpx.MockTransport` capturando `request.content`: turno 1 devuelve SSE con `tool_use` → construir manualmente el assistant Message(tool_calls=...) + tool Message(tool_call_id=...); turno 2 asserta el JSON EXACTO: `messages[assistant].content[]` contiene `tool_use{id,name,input}` y `messages[user].content[]` contiene `tool_result{tool_use_id EMPAREJADO, content}`; assert que NO existe ningún `{"role":"tool"}`. Este es el test que faltaba.

6. **Edit**: `tests/adapters/test_deepseek_adapter.py` — **target_lines**: NEW (append función de test) — test wire-real round-trip 2 turnos capturando `request.content`: assertar que el assistant lleva `tool_calls[0].id` + `function.name`/`arguments` (string JSON) y que el mensaje siguiente es `{"role":"tool","tool_call_id":<emparejado>,"content":...}`. Modelado sobre `test_reasoning_content_roundtrip_in_next_turn` (mismo patrón de captura).

**Cap 3 / target_lines**: cumplido. Steps 2-3-4 son refactor block (~14-25 líneas, justificado: reescritura de una función de traducción wire completa). Steps 5-6 = NEW (append test).

## Risk assessment

| # | Step | Risk | Razón |
|---|---|---|---|
| 1 | domain/chat.py add fields | LOW | additivo con defaults; `content:str` intacto; 0 regresión en construcciones existentes; mypy strict limpio |
| 2 | claude `_format_messages` | MED | reescritura wire + coalescing de tool_result múltiples (parallel tool use); ningún test viejo asserta el output actual (verificado phase-4) → 0 regresión de tests existentes, pero es lógica nueva |
| 3 | deepseek `_format_messages` | MED | reescritura wire; preservar rama `reasoning_content` intacta (4 tests la cubren); `content:None` cuando solo tool_calls |
| 4 | app.py loop propagación | MED | cambia condición de creación del assistant (text OR tool_calls) + campo tipado; sin harness de test de loop directo (ver UNKNOWN) |
| 5 | test claude wire-real | LOW | test nuevo, aislado; es el gate de verificación |
| 6 | test deepseek wire-real | LOW | test nuevo, aislado; gate de verificación |

**Global risk**: **MED** (0 persistencia, 0 step HIGH, cambio de dominio additivo; pero es el path core nunca ejercitado → no LOW).

## Gate points

- **GATE-0 (antes de step 1) — load-bearing**: confirmar con Lexosi la decisión blast-radius = **NO schema SQLite** (estructura tool solo in-memory). Es el supuesto que sostiene todo el plan. Si Lexosi quiere persistir la estructura tool (para multi-turn cross-restart), el plan se re-scopea (añade migración + serialización metadata_json).
- **Steps 1-4 (LOW+MED) batched** con STOP-GATE per-step Lexosi (Cap N4: `OK` verbatim entre cada implementer turn; no entre sub-steps mecánicos).
- **GATE-1 (tras step 4, con steps 5-6)**: correr `mypy --strict universalcode` + `ruff check` + `pytest` (164 previos + 2 nuevos). Los tests wire-real 5-6 son el criterio de PASS. Verde = fix verificado a nivel wire.
- No hay TEST-GATE UEFN/manual humano (proyecto Python; el gate es la suite + mypy + ruff, todo automatizable). Opcional: smoke manual contra API real (1 turno tool) si Lexosi tiene keys cargadas — no bloqueante.

## Cierre del AR (C-lite — obligatorio)

- **Step final SIEMPRE**: tras `final_report.md` (FACTUAL, escrito por root), root invoca **DOS auditores independientes** (relé tonto: solo `transcript_path` + `ar_dir`, sin framing):
  - `outcome-auditor` → `outcome_audit_report.md` (verdict RESULTADO: ¿el loop tool-use funciona wire-real? OK/FAILED/PARTIAL con evidencia del transcript + suite verde).
  - `process-auditor` → `process_audit_report.md` (disciplina de rol root).
- Ambos reports DEBEN existir aunque el AR sea considerado ligero.

## Anti-loop rules aplicables

- ⚪ NO APLICA — Max 3 attempts per hypothesis. (hipótesis ya CONFIRMED por 3 auditores + inspección de código + skill; no hay ciclo de debugging abierto)
- ✅ APLICA — Probe antes de fix. El "probe" = lectura directa del código real (chat.py, ambos adapters, app.py, sqlite_adapter) confirmó bug y resolvió blast-radius con líneas citadas ANTES de planear.
- ⚪ NO APLICA — Lexosi observation > agent hypothesis. (no hay contradicción de Lexosi; observación y código concuerdan)
- ✅ APLICA — Source-of-truth divergence check. El WIRE_FORMAT_TOOL_USE_VERBATIM.md (skill Anthropic autoritativo) es la fuente de verdad del formato; el fix se ancla a él, NO a memoria del formato API.
- ⚪ NO APLICA — Visual predictions contrastadas. (sin UI visual; verificación = assert JSON body exacto en test)

## UNKNOWNs / a verificar en implementación

1. **Coalescing Claude parallel tool-use**: el loop crea un `Message(role=TOOL)` por cada tc; Anthropic exige TODOS los tool_result en UN user msg (WIRE doc L26). Step 2 debe fusionar TOOL consecutivos → verificar contra skill si dos user msgs consecutivos también se aceptarían (menos robusto). Recomendado: coalescer.
2. **`send_message.py`** (`application/send_message.py:48-54`) construye assistant Message solo con texto y NO se usa en el loop vivo de `app.py` (`_process_user_turn` llama `self._llm.stream` directo, no `self._use_case`). Confirmar que es path muerto/legacy respecto al tool loop; si algún otro caller lo usa para tool round-trip, necesitaría el mismo tratamiento. Fuera de scope salvo hallazgo.
3. **Test de loop app.py**: no existe harness Textual-pilot para `_process_user_turn` (grep en tests/tui = solo widgets/hotkeys). Los tests wire-real 5-6 (nivel adapter) son el gate suficiente. Un test de integración del loop (fake LLM emite tool events → asserta Messages construidos) es OPCIONAL/MED y requeriría pilot — proponer como TD si Lexosi lo quiere.
4. **DeepSeek `content:null`**: cuando el assistant solo tiene tool_calls, OpenAI-compat espera `content:null` (o `""`). Confirmar que DeepSeek acepta el valor elegido en step 3.
5. **Ubicación de este plan**: escrito en `docs/plan_tool_use_roundtrip_fix.md` siguiendo la convención flat-descriptive del `docs/` del repo (`elevated_shells.md`, `security_model.md`, `manual_qa_phase_*.md`). No había `docs/plans/`. Si Lexosi prefiere otra ruta, mover.

## Blockers detected
- Ninguno. GATE-0 (confirmar blast-radius NO-schema) es el único punto que requiere OK de Lexosi antes de step 1.
