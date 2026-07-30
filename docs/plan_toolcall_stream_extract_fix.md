# Plan — AR_2026-07-30_toolcall-stream-extract-fix — 2026-07-30

## Ticket (verbatim)

> Target: F:\proyectosprog\UniversalCode (rama `test`, py3.12). 2 bug-fixes CONFIRMADOS por smoke de integración LIVE contra APIs reales + tests de regresión.
>
> Se arregló el tool-use round-trip wire (commit 367041e, probado live con Claude: 200/200). Pero un smoke live con DeepSeek destapó 2 bugs PRE-EXISTENTES (en HEAD, NO introducidos por el fix) que impiden que el tool-calling funcione:
>
> **B1 — args vacíos dropean el tool call.** `universalcode/application/tool_extractor.py:20-25`: `json.loads("")` → JSONDecodeError → `continue` → tool call con args vacíos se dropea. Fix: si el string ensamblado está vacío/whitespace → `args = {}` (tool sin params = objeto vacío válido).
>
> **B2 — DeepSeek: ToolCallStart usa el tool-id real pero Delta/End usan el índice del stream.** `universalcode/adapters/llm/deepseek_adapter.py:110-130`. Start crea grupo 'call_00...', Delta busca grupo '0' inexistente → args nunca se ensamblan → tool call dropeado. Fix: mantener mapping `index → real_id`; emitir ToolCallStart/Delta/End SIEMPRE con el `real_id` (el `id` de OpenAI llega en el primer chunk; los siguientes solo traen `index` + `arguments`).
>
> Test de regresión: los 8 tests wire-real actuales SOLO cubren `_format_messages` (request). NUNCA ejercitan el path RESPONSE: SSE bytes → adapter.stream() → ToolCallStart/Delta → extract_tool_calls → ToolCall. El plan DEBE incluir test(s) que alimenten SSE crudo (MockTransport) imitando el streaming real de tool_calls de cada provider; DeepSeek (reproduce B2: id solo en 1er chunk); args-vacíos (B1: assert args={}); Claude si aplica (empty-args).
>
> Gate: mypy --strict limpio (universalcode), ruff limpio, pytest (165 actuales + nuevos, 0 regresión), + re-smoke DeepSeek LIVE (lo corre root).

## Type
bug-fix

## Affected systems
- `universalcode/application/tool_extractor.py` — ensamblaje de tool calls desde stream events (B1). Función pura provider-agnóstica.
- `universalcode/adapters/llm/deepseek_adapter.py` — parsing de tool_calls en el loop de streaming SSE OpenAI-format (B2). Solo DeepSeek.
- `tests/adapters/test_deepseek_adapter.py` — cobertura del path RESPONSE DeepSeek (nueva).
- `tests/application/test_tool_extractor.py` — cobertura empty-args provider-agnóstica (nueva).
- `tests/adapters/test_claude_adapter.py` — cobertura end-to-end empty-args Claude (nueva, opcional-recomendada).

Sin toque a: `claude_adapter.py` (código), persistencia, SQLite, dominio. `domain/chat.py` solo leído (contrato de eventos verificado, sin cambios).

## Sprints touched
none / ad-hoc (continuación directa del wire-fix 367041e; misma superficie tool-use).

## Hypothesis status
- **CONFIRMED** — ambos bugs confirmados empíricamente por smoke de integración LIVE contra APIs reales (probe-first cumplido; evidencia verbatim en ticket con trazas `ToolCallDelta(args_json_chunk='')` para B1 y `ToolCallStart(id='call_00_hYy3...')` vs `ToolCallDelta(id='0')` para B2). No requiere `hypotheses.md` — la evidencia live es el probe confirmatorio.

## Diff-first / working sibling (STEP-0, D4)
- **B2 tiene un hermano que YA funciona: `claude_adapter.py`.** Su loop de tool-parse (L114-150, leído) ya mantiene `index_to_id: dict[int, str]` (init L77) y resuelve el id real vía `index_to_id.get(idx)` en el `input_json_delta` (L135-140) y en `content_block_stop` (L145-149). El fix B2 = **portar ese patrón probado** al adapter DeepSeek, NO inventar uno nuevo. Divergencia source-of-truth confirmada (índice vs id real).

## Atomic steps

1. **Edit**: `universalcode/application/tool_extractor.py` — **target_lines**: `L20-L25` — B1. Reemplazar el bloque `try/json.loads/except:continue` por: ensamblar `joined = "".join(info["args_parts"]).strip()`; si `not joined` → `args = {}`; else `json.loads(joined)` conservando el `except JSONDecodeError: continue` para JSON verdaderamente malformado. Emitir `ToolCall(id, name, args)`. Empty/whitespace = objeto vacío válido, no drop.

2. **Edit**: `universalcode/adapters/llm/deepseek_adapter.py` — **target_lines**: `L75-L75` + `L109-L131` — **refactor block** (≈23 líneas contiguas L109-131 + 1 inserción L75). B2. (a) L75: junto a `open_tool_ids: set[str] = set()` añadir `index_to_id: dict[int, str] = {}` (espejo de Claude L77). (b) L109-131: en el loop `for tc in delta.get("tool_calls", [])`: usar `idx = tc["index"]`; si `"id" in tc` → registrar `index_to_id[idx] = tc["id"]` + `ToolCallStart(id=tc["id"], name=...)` una sola vez (guard `open_tool_ids`); resolver `real_id = index_to_id.get(idx)` con fallback graceful a `str(idx)` si el id nunca llegó (más el path name-antes-de-id existente); emitir `ToolCallDelta(id=real_id, ...)` con el **real_id**, NO el índice. `ToolCallEnd` (L128-130) ya itera `open_tool_ids` (ids reales) → queda consistente automáticamente.
   - **Nota atomicidad**: la inserción L75 (`index_to_id`) y su uso L109-131 son un único cambio lógico indivisible; separarlos en dos turnos deja un estado intermedio roto (var sin usar / var indefinida). Por eso van en el mismo step pese a ser dos ranges. Reviewer valida ambos ranges juntos.

3. **Edit**: `tests/adapters/test_deepseek_adapter.py` — **target_lines**: `L375+ (append EOF)` — Test(s) de regresión path RESPONSE DeepSeek vía `MockTransport` (patrón de los tests wire existentes L212+):
   - `test_streaming_tool_call_assembles_with_real_id` (B2): SSE con `tool_calls` donde el 1er chunk trae `index:0 + id:"call_00_x" + function.name + arguments` fragmento, y chunks siguientes traen SOLO `index:0 + function.arguments` fragmentos; cierre con `finish_reason`. Consumir `adapter.stream(...)` → `events`; assert `extract_tool_calls(events)` == 1 `ToolCall` con `id == "call_00_x"` (id REAL, no `"0"`) y `args` ensamblados correctos.
   - `test_streaming_tool_call_empty_args` (B1 vía DeepSeek): SSE con tool_call sin argumentos reales (`arguments` siempre `""`); assert `extract_tool_calls` produce 1 `ToolCall` con `args == {}` (no drop).
   - Importar `extract_tool_calls` desde `universalcode.application.tool_extractor` y `ToolCall`/`ToolCallStart`/`ToolCallDelta` según haga falta (algunos ya importados en el archivo).

4. **Edit**: `tests/application/test_tool_extractor.py` — **target_lines**: `L48+ (append EOF)` — Test unitario directo B1 provider-agnóstico: eventos `[ToolCallStart(id,name), ToolCallDelta(id, args_json_chunk=""), ToolCallEnd(id), Done()]` → assert 1 `ToolCall` con `args == {}`. Añadir variante whitespace (`args_json_chunk="   "`) → `args == {}`. Complementa los 3 tests existentes (que asumen JSON no vacío).

5. **Edit** (opcional-recomendado): `tests/adapters/test_claude_adapter.py` — **target_lines**: `Lend+ (append EOF)` — Test end-to-end empty-args Claude vía SSE (patrón `test_two_turn_roundtrip` L282+): `content_block_start` tool_use + `content_block_delta`/`input_json_delta` con `partial_json:""` (o sin delta) + `content_block_stop`; assert `extract_tool_calls(events)` produce 1 `ToolCall` con `args == {}`. Claude NO tiene el id-mismatch (ya usa `index_to_id`), pero sí el empty-args path → cierra cobertura del provider restante.

## Risk assessment

| # | Step | Risk | Razón |
|---|---|---|---|
| 1 | B1 tool_extractor.py L20-25 | **low** | 6 líneas, función pura, sin estado, sin cross-module, sin persistencia; cambio de guard `except:continue` → branch empty→`{}`. Cubierto por tests existentes + nuevos. |
| 2 | B2 deepseek_adapter.py L75+L109-131 | **medium** | Refactor de ~23 líneas en el hot-path del loop de streaming; introduce estado (`index_to_id`) y toca el pairing Start/Delta/End. Riesgo mitigado por portar patrón ya probado de `claude_adapter.py`, pero sigue siendo lógica stateful en streaming → medium. |
| 3 | test_deepseek_adapter.py append | **low** | Solo añade tests; sin tocar producción. Riesgo = fixture SSE mal formada (falso verde/rojo) → validar contra traza live. |
| 4 | test_tool_extractor.py append | **low** | Test unitario aditivo puro. |
| 5 | test_claude_adapter.py append | **low** | Test aditivo opcional; sin tocar producción. |

**Global risk**: **medium** (lo marca B2; B1 y todos los tests son low).

**Estimación esfuerzo**: ~2h código+tests (bucket refactor/infra, +20% padding; sin TEST-GATE manual de editor — el gate es CI + re-smoke LIVE que corre root). NO aplica el padding 50% UEFN (target Python git-permitido, no Verse/editor).

## Gate points

- **Antes de step 2 (B2)**: ninguno bloqueante — B1 (low) y B2 (medium) se pueden batchear (regla LOW+MED batched; no hay HIGH). Root espera `OK` verbatim de Lexosi entre turns de implementer per Cap N4, pero sin gate humano intermedio de dominio.
- **Gate de validación consolidado (tras steps 1-5, antes de declarar fix activo)** — NO negociable:
  1. `mypy --strict` sobre `universalcode` → 0 errores.
  2. `ruff check` → limpio.
  3. `pytest` → 165 actuales + nuevos, **0 regresión** (verde total).
  4. **Re-smoke DeepSeek LIVE** contra API real (lo corre **root**, no el implementer/planner): confirmar que un tool call real de DeepSeek (a) NO se dropea por id-mismatch y (b) un tool sin params llega con `args={}`. Este es el oráculo empírico que originalmente destapó los bugs — el fix NO se declara activo sin re-smoke PASS.
- **Post-gate**: si re-smoke LIVE o pytest FALLA → root invoca `planner` para re-plan (regla post-FAIL), NO parchea directo.

## Cierre del AR (C-lite — obligatorio)

- **Step final SIEMPRE**: tras `final_report.md` (FACTUAL, escrito por root), root invoca **DOS auditores independientes** (relé tonto: pasa SOLO `transcript_path` + `ar_dir`, sin framing):
  - `outcome-auditor` → `outcome_audit_report.md` (verdict RESULTADO: ¿los 2 bugs quedaron fijados y verificados por re-smoke LIVE + pytest 0-regresión? OK / FAILED / PARTIAL con evidencia del transcript/disco).
  - `process-auditor` → `process_audit_report.md` (verdict DISCIPLINA de rol root).
- Ambos report files DEBEN existir aunque sea auditoría ligera. `knowledge-curator` toma el verdict del `outcome_audit_report.md`, no del `final_report.md`.

## Anti-loop rules aplicables

- ⚪ **NO APLICA** — Max 3 attempts per hypothesis. Ambos bugs ya CONFIRMED por smoke live; un único fix determinista por bug, no hay iteración de hipótesis.
- ✅ **APLICA** — Probe antes de fix. El smoke de integración LIVE es el probe confirmatorio (trazas verbatim de ambos bugs capturadas antes de tocar código).
- ⚪ **NO APLICA** — Lexosi observation > agent hypothesis. Sin contradicción; Lexosi aportó la evidencia y el diagnóstico.
- ✅ **APLICA** — Source-of-truth divergence check. B2 ES una divergencia source-of-truth (índice del stream vs id real); el hermano `claude_adapter.py` YA funciona → diff-first + portar su patrón `index_to_id` ANTES de inventar. B1 = divergencia empty-string vs JSON válido.
- ⚪ **NO APLICA** — Visual predictions contrastadas. Sin UI/visual; verificación por assertions sobre estructuras de datos + re-smoke LIVE.

## UNKNOWNs

1. **Forma exacta del chunk empty-args en DeepSeek**: ¿el 1er chunk trae `function.arguments:""` o el modelo emite `"{}"` para tool sin params? El fix B1 cubre AMBOS (empty→`{}`; `"{}"`→`json.loads` OK). El re-smoke LIVE debe confirmar cuál emite DeepSeek realmente para calibrar la fixture SSE del test 3 fielmente a la traza real.
2. **¿DeepSeek envía `id` alguna vez en un chunk posterior al 1º?** El patrón OpenAI dice que solo en el 1º. El fix asume eso (registra `index_to_id[idx]` al primer `"id" in tc`). Si un provider re-enviara `id` en chunks siguientes, el guard `open_tool_ids` evita doble-Start. Bajo riesgo; verificar en traza live.
3. **Múltiples tool calls paralelos en un turno DeepSeek** (index 0 y 1 simultáneos): el mapping `index_to_id` lo soporta por diseño, pero ninguna traza live provista lo ejercita. Recomendado: añadir (o dejar como TD) un test SSE con 2 tool_calls concurrentes para blindar el multi-index. NO bloqueante para el fix de los 2 bugs reportados.
4. **`finish_reason` y cierre de tool calls sin params**: confirmar que el path B1 (args vacíos) también recibe `ToolCallEnd` correcto vía `open_tool_ids` tras el fix B2 (el End itera ids reales). Cubierto por el test 3 empty-args, pero depende de la fixture reflejar el `finish_reason` real.
5. **Ubicación de tests decidida (NO asumida)**: convención del repo = tests co-ubicados por capa (`tests/adapters/test_<adapter>.py`, `tests/application/test_<module>.py`), archivos YA existentes. NO se crea `tests/application/test_tool_extractor.py` nuevo (ya existe con 3 tests). NO se crea archivo nuevo alguno. Confirmado por Glob de `tests/**`.
