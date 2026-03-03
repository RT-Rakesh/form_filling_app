# agent.py — Deep Dive

`backend/agent.py` is the brain of the form-filling application. It is ~1,600 lines that implement:

- A **persistent multi-user session system** backed by SQLite
- **Seven tools** Claude can call to inspect and edit a PDF
- The **AWS Bedrock agentic loop** — the engine that drives Claude in a back-and-forth tool-use conversation until the form is fully filled
- **Form-definition injection** — giving Claude a semantic description of every field before it starts

---

## High-Level Flow

```
User uploads PDF
       │
       ▼
  FastAPI /fill-agent-stream (main.py)
       │
       ▼
  run_agent_stream()          ← entry point in agent.py
       │
       ├─ Session setup       ← get or create FormFillingSession
       ├─ Form match          ← match_form_by_filename() from form_definitions.py
       ├─ Build user prompt   ← includes PDF path + instructions
       ├─ Augment system prompt ← inject grouped field definitions if known form
       │
       ▼
  ┌─────────────────────────────────────────────────────┐
  │          BEDROCK AGENTIC LOOP  (max 20 turns)       │
  │                                                     │
  │  Claude ──► decides to call a tool                  │
  │                  │                                  │
  │                  ▼                                  │
  │  _execute_tool() ──► tool function                  │
  │         result fed back to Claude                   │
  │                  │                                  │
  │  Claude ──► calls more tools or gives final reply   │
  └─────────────────────────────────────────────────────┘
       │
       ▼
  yield SSE events to frontend (status / assistant / tool_use / complete / pdf_ready)
```

---

## 1. Imports and Compatibility Stubs

```python
from __future__ import annotations  # Python 3.9 type hint compat
import asyncio, json, os, boto3 ...
```

**Why the `@tool` no-op decorator?**  
The codebase was originally written for the Anthropic Claude agent SDK, which used a `@tool` decorator to register functions. After migrating to AWS Bedrock, the decorator is now a **no-op** — it does nothing at runtime. The actual tool registry is the `TOOL_REGISTRY` dict and the `BEDROCK_TOOL_SPECS` list, both defined manually. The `@tool` decoration is kept only so the function definitions don't need to be rewritten.

---

## 2. Session State — `FormFillingSession`

Every user gets one `FormFillingSession` object that lives in memory (and is persisted to SQLite). It holds everything needed across a multi-turn conversation.

| Attribute | Type | Purpose |
|-----------|------|---------|
| `session_id` | `str` | UUID — unique identifier for this user/session |
| `doc` | `fitz.Document` | Open PyMuPDF document handle |
| `pdf_path` | `str` | Path of the currently loaded PDF on disk |
| `output_path` | `str` | Where the filled PDF will be saved |
| `fields` | `list[DetectedField]` | All AcroForm widgets detected by `pdf_processor` |
| `pending_edits` | `dict` | Staged edits not yet written to the PDF |
| `applied_edits` | `dict` | Edits already committed to the PDF |
| `current_pdf_bytes` | `bytes` | The latest filled PDF bytes (for multi-turn) |
| `original_pdf_bytes` | `bytes` | The untouched original upload |
| `is_continuation` | `bool` | Whether this turn is a follow-up message |
| `context_files` | `list` | Parsed reference documents (e.g. a lease agreement) |
| `form_definition` | `dict` | Matched entry from `form_definitions.json` |
| `field_descriptions` | `dict` | Flat `{field_name: question}` map for known forms |

### Two reset modes

- **`reset()`** — full wipe for a brand-new form. Closes the PDF document, clears all edits, fields, paths. Context files are **not** cleared (they persist for the life of the user's session).
- **`soft_reset()`** — used at the start of each follow-up message. Only clears `pending_edits`. The filled PDF state, `applied_edits`, and field list are all preserved so Claude can see what was already filled.

---

## 3. Session Persistence — `SessionManager`

```
sessions.db                ← SQLite database
sessions_data/
  <session_id>.pdf         ← filled PDF file
  <session_id>_original.pdf ← original upload
```

The `SessionManager` class keeps sessions alive across server restarts. PDFs are **not stored as BLOBs in the database** (too expensive) — they are saved as files in `sessions_data/` and only the file path is recorded in SQLite.

### Key methods

| Method | What it does |
|--------|-------------|
| `get_or_create_session(id)` | Returns existing session or creates a new one |
| `save_session(session)` | Writes session to SQLite + saves PDFs to disk |
| `delete_session(id)` | Removes from memory, SQLite, and deletes PDF files |
| `cleanup_old_sessions(max_age)` | Housekeeping — removes sessions older than N seconds |
| `get_session_pdf_bytes(id)` | Used by `GET /session/{id}/pdf` endpoint |
| `get_session_original_pdf_bytes(id)` | Used by `GET /session/{id}/original-pdf` |
| `get_session_context_files(id)` | Used by `GET /session/{id}/context-files` |

### How sessions are scoped per user

The frontend generates a `user_session_id` (a random string) the first time a user starts filling a form, and passes it with every request. The backend maps this ID to a `FormFillingSession`. Multiple browser tabs or concurrent users each get their own session — there is no global shared state.

Sessions are accessed inside tool functions via a **`ContextVar`** (`_current_session`). This is a Python async-safe thread-local equivalent that lets tools call `get_current_session()` without needing the session passed as an argument.

---

## 4. The Seven Tools

These are the functions Claude can invoke during the agentic loop. They all follow the same contract: receive a `dict` of arguments, operate on the current session, return a result dict.

### `load_pdf(pdf_path: str)`

Opens the PDF using PyMuPDF (`fitz.open`), then calls `detect_form_fields()` from `pdf_processor.py` which:

1. Scans every page for AcroForm widgets
2. Extracts field names, types, current values, and nearby text within 100px radius
3. Calls a one-shot Claude request to generate friendly 2-6 word labels for each field (e.g. "Full Name" instead of `topmostSubform[0].Page1[0].LastName[0]`)

The detected fields are stored in `session.fields` as `DetectedField` objects.

### `list_all_fields()`

Returns every detected field as a JSON array. Each item includes:

```json
{
  "field_id": "page0_Nom du locataire",
  "type": "text",
  "page": 0,
  "label": "Tenant Name",
  "description": "What is the full name of the lessee?",
  "has_options": false,
  "current_value": "Jean Dupont"
}
```

The `description` key is only present when the uploaded PDF was **matched against a known form** in `form_definitions.json`. For unknown PDFs, only `label` (the LLM-generated friendly label) is shown.

### `search_fields(query: str)`

Searches `friendly_label` and `label_context` (nearby PDF text) for the query. Useful when there are many fields and Claude wants to find a specific one by semantic meaning rather than scanning the full list. Returns up to 10 matches.

### `get_field_details(field_id: str)`

Returns the complete information for one specific field, including:
- All available options (for dropdowns and radio buttons)
- The currently pending value (staged but not yet committed)
- The currently applied value (already written to the PDF)

### `set_field(field_id: str, value: str)`

Stages a value for a field — the change is **not yet written to the PDF**. It goes into `session.pending_edits`. Claude calls this in parallel for all fields it wants to fill (the system prompt explicitly tells it to batch these calls for speed).

For checkboxes, the string value `"true"` / `"false"` / `"yes"` / `"1"` is automatically converted to a boolean before staging.

### `get_pending_edits()`

Returns the current staged changes so Claude can review them before committing. This is a sanity check step before permanently modifying the PDF.

### `commit_edits(output_path: str?)`

The write step. Iterates every pending edit, finds the corresponding PyMuPDF widget on the right page, sets `widget.field_value`, calls `widget.update()`, then saves the entire document with `doc.save(output_path)`.

Key behaviour:
- Empty string values are stored as a single space `" "` (workaround for a PyMuPDF bug where empty strings don't persist after save)
- The committed edits are merged into `session.applied_edits` (cumulative across turns)
- The saved file bytes are read back into `session.current_pdf_bytes` for multi-turn continuations

---

## 5. Bedrock Configuration

```python
BEDROCK_MODEL_ID = os.environ.get(
    "BEDROCK_MODEL_ID",
    "us.anthropic.claude-3-5-sonnet-20241022-v2:0"
)
AWS_REGION = os.environ.get("AWS_REGION", "us-east-1")
```

Authentication uses the **standard AWS credential chain** — no API key is needed in code. It works with:
- `aws configure` (local development)
- `AWS_ACCESS_KEY_ID` / `AWS_SECRET_ACCESS_KEY` environment variables
- IAM role (EC2, Lambda, ECS)

`BEDROCK_TOOL_SPECS` is a list of JSON schemas (the Bedrock `toolSpec` format) that tells Claude exactly what tools are available, what arguments they accept, and what they do. This is separate from the Python tool functions — Claude only sees the specs, not the code.

---

## 6. The `_execute_tool` Dispatcher

```python
async def _execute_tool(name: str, args: dict) -> str:
    fn = TOOL_REGISTRY.get(name)
    result = await fn(args)
    # unwrap MCP-style {"content": [{"type": "text", "text": "..."}]}
    return result["content"][0]["text"]
```

This is the bridge between Claude's tool call decisions and the actual Python functions. When Claude says "call `set_field` with `{field_id: 'page0_Name', value: 'Jean'}`", the loop calls `_execute_tool("set_field", {...})`, which looks up the function in `TOOL_REGISTRY` and runs it. The result string (JSON) is fed back to Claude as a tool result in the next message.

---

## 7. System Prompts

There are two system prompts — one for fresh sessions, one for follow-up messages.

### `SYSTEM_PROMPT` (new session)

Instructs Claude to:
1. `load_pdf` → `list_all_fields` → `set_field` (in parallel) → `get_pending_edits` → `commit_edits`
2. Use **parallel tool calls** when filling multiple fields — calling all `set_field`s simultaneously instead of one at a time (dramatically faster)
3. Use exact option values for dropdowns
4. Use `"true"` / `"false"` for checkboxes

### `CONTINUATION_SYSTEM_PROMPT` (follow-up messages)

Instructs Claude that the PDF already has values from a previous turn. It should only touch the specific fields the user is asking to change, and leave all other fields alone.

### Form Definition Augmentation

When a known form is matched (e.g. `TAL_806A_E.pdf`), `format_definitions_for_prompt()` generates a structured text block that is **appended to the system prompt**:

```
## Known Form Field Definitions
…

### Group: Rent Increase (Fixed Amount)
Instruction: Specify the rent increase as a new fixed dollar amount.
⚠ Condition: Use ONLY if specifying the new rent as a fixed dollar amount.
  Do NOT also fill the percentage-increase groups.

Fields:
  - "Montant-1" → What is the current rent amount?
  - "sera augmenté à" → What will the new rent amount be?
```

This gives Claude full semantic understanding of every field before it even calls `load_pdf`. Claude uses the condition flags to decide which groups to fill (e.g. if the user says "increase by 5%", it fills the percentage group and skips the dollar-amount group).

---

## 8. The Main Agentic Loop — `run_agent_stream()`

This is the core function, called by the FastAPI endpoint. It is an **async generator** — it `yield`s SSE events to the frontend in real time as Claude thinks and acts.

```python
async def run_agent_stream(pdf_path, instructions, output_path, ...):
    # 1. Setup
    session = _session_manager.get_or_create_session(user_session_id)
    set_current_session(session)          # makes session available to tool fns
    session.reset() or session.soft_reset()

    # 2. Form definition matching
    match = match_form_by_filename(original_filename)
    if match: inject definitions into system_prompt

    # 3. Build prompt
    prompt = f"PDF Path: {pdf_path}\nInstructions: {instructions}\n..."

    # 4. Agentic loop (max 20 turns)
    messages = [{"role": "user", "content": prompt}]
    for turn in range(MAX_TURNS):
        response = bedrock.converse_stream(...)   # call Claude
        collect all stream chunks into raw_events
        parse: current_text, tool_uses, stop_reason

        yield {"type": "assistant", "text": current_text}   # Claude's words
        yield {"type": "tool_use", "friendly": [...]}       # friendly descriptions

        if stop_reason != "tool_use":
            break   # Claude is done

        # Execute every tool Claude requested
        for tool_call in tool_uses:
            result = await _execute_tool(tool_call.name, tool_call.input)
            append tool result to messages

    # 5. Persist and finalize
    _session_manager.save_session(session)
    yield {"type": "complete", "applied_count": len(session.applied_edits), ...}
```

### Stream event types yielded

| Event type | When | Key fields |
|------------|------|-----------|
| `status` | At start of each step | `message` |
| `assistant` | Each time Claude produces text | `text` |
| `tool_use` | When Claude calls tools | `friendly` (user-readable list) |
| `complete` | After the loop ends | `applied_count`, `applied_edits`, `user_session_id` |
| `error` | On exception | `error` |

The `pdf_ready` event (with the hex-encoded filled PDF) is emitted **by `main.py`** after the generator finishes, not by this file.

### Bedrock streaming detail

Bedrock's `converse_stream` returns an event stream, not a single response. The code collects all raw events from this stream in a background thread (`asyncio.to_thread(_collect)`), then parses them sequentially:

- `contentBlockStart` with `toolUse` → note that a tool call is starting
- `contentBlockDelta` with `text` → accumulate Claude's text response
- `contentBlockDelta` with `toolUse` → accumulate JSON input for the tool
- `contentBlockStop` → parse the accumulated tool input JSON
- `messageStop` → get `stop_reason` (`"tool_use"` or `"end_turn"`)

All collected, then the parsed result is yielded to the frontend.

---

## 9. Form Definitions Integration

`form_definitions.py` and `form_definitions.json` are a companion system (new addition). How they hook into `agent.py`:

1. **Filename match**: `match_form_by_filename(original_filename)` checks if any known form's PDF stem (e.g. `TAL_806A_E`) appears in the uploaded filename.

2. **Field descriptions on session**: If matched, `session.field_descriptions` is populated with a flat `{native_field_name: question}` map.

3. **Prompt augmentation**: The grouped definitions (with instructions and conditions) are appended to the system prompt.

4. **`list_all_fields` enrichment**: When returning field info, if `session.field_descriptions` has an entry for the field's native name, a `"description"` key is added. Claude sees both a `label` (LLM-generated) and a `description` (human-curated question).

For unknown PDFs, none of this activates — the agent falls back to pure dynamic LLM inference from nearby text.

---

## Key Design Decisions

| Decision | Reason |
|----------|--------|
| **Two-phase field staging** (`set_field` then `commit_edits`) | Lets Claude review all changes before writing. Prevents partial saves on error. |
| **Parallel tool calls** | Claude fills all fields in one turn instead of N sequential turns. Single-field-per-turn would be 10× slower for a 20-field form. |
| **ContextVar for session** | Async-safe way to share session state with tool functions without passing it as a parameter through every call. |
| **PDF files on disk, not SQLite BLOBs** | Database stays small and fast. PDFs can be large (1–5 MB each). |
| **soft_reset for continuations** | Preserves the filled PDF state so Claude can see what was already done in previous turns via `current_value` in `list_all_fields`. |
| **Friendly labels via LLM** | Raw AcroForm field names (`topmostSubform[0]…LastName[0]`) are unreadable. A quick LLM call during `load_pdf` converts them to readable labels — important for PDFs with no static definition. |
| **Form definitions file** | For known TAL forms, provides field descriptions, grouping, and conditional guidance so Claude doesn't have to infer meaning from raw nearby text. Extensible by adding new keys to `form_definitions.json`. |
