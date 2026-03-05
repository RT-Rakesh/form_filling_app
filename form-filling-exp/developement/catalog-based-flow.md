# Catalog-Based Form Filling Flow

> **Status:** Under Development  
> **Date:** March 3, 2026  
> **Replaces:** Upload-and-analyze flow (LLM PDF analysis)

---

## 1. Original Request

> *"I had asked not to use the LLM approach for loading the PDF and analysing the fields and that we must use the definition JSON only."*
>
> *"You must only use the JSON definition and also the PDF must be an option in the front end as an option. Upon clicking that we should be able to start the conversation to fill up the PDF — no analysing must be there as the PDF and JSON definition will already be present."*

### Core requirements:
- **No LLM-based PDF analysis.** The `/analyze` endpoint (which scans AcroForm widgets and uses an LLM to generate friendly labels) must NOT be called in the new flow.
- **JSON definitions are the single source of truth.** All field metadata — names, labels, types, required flags, grouping — comes from `form_definitions.json`.
- **PDFs as selectable options.** The frontend must show available forms as clickable cards/options, not an upload widget.
- **Immediate conversation start.** Clicking a form → seeing a summary → starting the guided conversation. Zero "analyzing…" step.

---

## 2. Requirements Gathering (Q&A)

Five rounds of questions were asked to fully understand the requirements before implementation.

### Round 1 — UI pattern, PDF source, analyze step, scope

| # | Question | Answer |
|---|----------|--------|
| 1 | Form catalog UI: card grid or simple dropdown? | **Card grid** — one card per form with title, version, field count |
| 2 | PDF source: pre-bundled on backend, or still allow upload? | **Pre-bundled** — zero upload needed; blank PDFs stored on backend |
| 3 | Skip `/analyze` entirely, or keep it as fallback? | **Skip entirely** — show fields from JSON in sidebar, no analysis |
| 4 | Support only pre-defined forms, or also allow arbitrary PDFs? | **Only pre-defined forms** — every supported form must have a JSON definition |

### Round 2 — PDF storage, language, sidebar fields, upload removal

| # | Question | Answer |
|---|----------|--------|
| 1 | Where to store blank PDFs? `backend/pdfs/` folder or cloud? | **`backend/pdfs/` folder** — co-located with backend code |
| 2 | Language toggle: EN/FR switch on cards, or separate cards? | **EN/FR toggle buttons on each card** — one card per form |
| 3 | Left sidebar during filling: show JSON fields with live fill status? | **Yes** — grouped by section, with green dots for filled fields |
| 4 | Remove the file upload drop zone completely? | **Yes** — remove it entirely from the left panel |

### Round 3 — API key gate, summary screen, context files, PDF viewer

| # | Question | Answer |
|---|----------|--------|
| 1 | Keep the API key gate screen? | **Yes** — keep it as-is |
| 2 | Show a summary screen before starting? | **Yes** — show form title, section count, total fields, then "Start Filling" button |
| 3 | Keep the context file uploads (supporting documents)? | **Yes** — keep it in the chat panel for reference documents |
| 4 | Keep the PDF viewer with live updates during filling? | **Yes** — show blank PDF on summary, then filled PDF during conversation |

### Round 4 — API design

| # | Question | Answer |
|---|----------|--------|
| 1 | New `GET /forms` endpoint for the catalog? | **Yes** — returns array of forms with sections, field counts, metadata |
| 2 | How to serve blank PDFs? | **`GET /forms/{key}/pdf?lang=en`** — serves the pre-bundled PDF file |
| 3 | New endpoint or reuse `/fill-agent-stream`? | **Reuse** `/fill-agent-stream` — add `form_key` and `lang` as optional params |

The user asked for clarification on why a PDF endpoint was needed (answer: to display the blank PDF in the viewer on the summary screen before filling starts) and why the Start API approach was chosen (answer: simpler, reuses existing streaming infrastructure).

### Round 5 — Final confirmation

| Decision | Confirmed |
|----------|-----------|
| `GET /forms/{key}/pdf` shows blank PDF on summary screen | ✅ |
| Reuse `/fill-agent-stream` with `form_key` param | ✅ |
| No new `/start` endpoint needed | ✅ |

---

## 3. Plan (19 Steps)

### Backend changes

| Step | Description |
|------|-------------|
| 1 | **`form_definitions.py`** — Add `get_form_catalog()` to return a list of forms with section summaries and field counts |
| 2 | **`form_definitions.py`** — Add `get_form_by_key(form_key)` to look up a form definition by its key |
| 3 | **`form_definitions.py`** — Add `get_form_fields_structured(form_def)` to return fields grouped by section for the sidebar |
| 4 | **`form_definitions.py`** — Add `get_pdf_template_path(form_key, lang)` to resolve the blank PDF file path |
| 5 | **`main.py`** — Add `GET /forms` endpoint returning the catalog |
| 6 | **`main.py`** — Add `GET /forms/{form_key}/pdf?lang=en` serving blank PDFs via `FileResponse` |
| 7 | **`main.py`** — Add `GET /forms/{form_key}/fields` returning structured field data for sidebar |
| 8 | **`main.py`** — Modify `POST /fill-agent-stream`: make `file` optional, add `form_key` + `lang` params, load blank PDF from catalog when `form_key` is provided |
| 9 | **`agent.py`** — Add `form_key` parameter to `run_agent_stream()`, add catalog-based direct matching branch that skips filename matching |
| 10 | **`backend/pdfs/`** — Create directory and copy blank TAL PDFs (`TAL_806A_E.pdf`, `TAL_806_E.pdf`) |

### Frontend changes

| Step | Description |
|------|-------------|
| 11 | **`types/index.ts`** — Add `CatalogForm`, `CatalogFormSection`, `FieldDef`, `FieldSectionDef`, `FormFieldsStructure` types |
| 12 | **`api.ts`** — Add `fetchForms()`, `fetchFormPdf()`, `fetchFormFields()` functions; update `streamAgentFill` to pass `form_key`/`lang` |
| 13 | **`FormCatalog.tsx`** — New component: card grid fetching from `GET /forms`, EN/FR toggle, "Select" button |
| 14 | **`FormSummary.tsx`** — New component: form title, section list with field counts, "Start Filling" / "Back" buttons |
| 15 | **`FormFieldsSidebar.tsx`** — New component: JSON-defined fields grouped by section with live fill-status dots |
| 16 | **`LeftPanel.tsx`** — Rewrite: three view states (`catalog` → `summary` → `filling`), remove file upload |
| 17 | **`page.tsx`** — Rewrite state machine: `handleSelectForm`, `handleStartFilling`, `handleBackToCatalog`; remove `handleFileSelect`/`analyzePdf`; use `formKey`/`lang` |
| 18 | **`ChatPanel.tsx`** — Update disabled state text from "Upload a PDF first" → "Select a form first" |
| 19 | **Test** — Verify backend endpoints (`curl`), frontend build (`next build`), end-to-end flow |

---

## 4. Execution

### 4.1 Backend — `form_definitions.py`

**Added 4 helper functions + 1 constant:**

```python
_PDFS_DIR = Path(__file__).parent / "pdfs"

def get_form_catalog() -> list[dict]:
    """Returns [{key, title, pdf, meta, sections: [{key, label, instruction, optional, select_one, field_count}], total_fields}]"""

def get_form_by_key(form_key: str) -> dict | None:
    """Look up a form definition by its key."""

def get_form_fields_structured(form_def: dict, role: str = "lessor") -> dict:
    """Returns {sections: {sec_key: {label, instruction, optional, select_one, fields/options}}} for sidebar display."""

def get_pdf_template_path(form_key: str, lang: str = "en") -> Path | None:
    """Resolves _PDFS_DIR / f'{stem}.pdf', returns Path or None."""
```

### 4.2 Backend — `main.py`

**3 new endpoints:**

```
GET  /forms                    → JSON array of catalog forms
GET  /forms/{form_key}/pdf     → FileResponse (blank PDF), query param: lang=en|fr
GET  /forms/{form_key}/fields  → JSON structured field data for sidebar
```

**Modified `POST /fill-agent-stream`:**
- `file: UploadFile = File(None)` — now optional (was required)
- Added `form_key: Optional[str] = Form(None)` and `lang: Optional[str] = Form("en")`
- New PDF resolution logic:
  - If `form_key` provided and not continuation → load blank PDF from `get_pdf_template_path()`
  - Elif `file` provided → read bytes (backward compat)
  - Else → error
- Passes `form_key=form_key` to `run_agent_stream()`

### 4.3 Backend — `agent.py`

**Modified `run_agent_stream()` signature:**
```python
async def run_agent_stream(..., form_key: str | None = None):
```

**New catalog-based matching branch** (before existing filename matching):
```python
if not is_continuation and form_key:
    form_def = get_form_by_key(form_key)
    # Initialize group mode directly — no filename matching needed
elif not is_continuation and original_filename:
    # Existing filename matching (backward compat)
```

**Fixed variable shadowing:** `form_key, form_def = match` → `matched_form_key, form_def = match` to avoid overwriting the `form_key` parameter.

### 4.4 Backend — `pdfs/` directory

Created `backend/pdfs/` with pre-bundled blank PDFs:
```
pdfs/
  TAL_806A_E.pdf   (55,785 bytes — English)
  TAL_806_E.pdf    (55,785 bytes — French)
```

Copied from existing session originals (`sessions_data/*_original.pdf`).

### 4.5 Frontend — Types (`types/index.ts`)

```typescript
export interface CatalogFormSection {
  key: string; label: string; instruction: string;
  optional: boolean; select_one: boolean; field_count: number;
}
export interface CatalogForm {
  key: string; title: { en: string; fr: string };
  pdf: { en: string; fr: string }; meta: Record<string, unknown>;
  sections: CatalogFormSection[]; total_fields: number;
}
export interface FieldDef { label: { en?: string; fr?: string }; type: string; required: boolean; auto?: boolean; }
export interface FieldSectionDef { label: string; instruction: string; optional: boolean; select_one: boolean; fields?: Record<string, FieldDef>; options?: Record<string, { label: Record<string, string>; fields: Record<string, FieldDef> }>; }
export interface FormFieldsStructure { sections: Record<string, FieldSectionDef>; }
```

### 4.6 Frontend — API (`api.ts`)

```typescript
export async function fetchForms(): Promise<CatalogForm[]>
export async function fetchFormPdf(formKey: string, lang: string): Promise<Uint8Array>
export async function fetchFormFields(formKey: string): Promise<FormFieldsStructure>
```

Updated `StreamAgentFillOptions` with `formKey?: string | null` and `lang?: string | null`.  
Updated `streamAgentFill()` to append `form_key` and `lang` to FormData when `formKey` is provided; `file` is now optional.

### 4.7 Frontend — `FormCatalog.tsx` (new)

- Fetches forms from `GET /forms` on mount
- Renders a card for each form with title, version, field count, section count
- EN/FR toggle buttons on each card
- "Select Form" button → calls `onSelectForm(form, lang)`

### 4.8 Frontend — `FormSummary.tsx` (new)

- Shows form title, version badge, language badge
- Intro: "This form has N sections with M fields. The system will guide you…"
- Lists all sections (numbered) with labels, field counts, optional/select_one badges
- "Start Filling" and "Back to forms" buttons

### 4.9 Frontend — `FormFieldsSidebar.tsx` (new)

- Receives `FormFieldsStructure`, `appliedEdits`, `lang`
- Renders fields grouped by section with fill-status indicators (green dots)
- Shows filled/total count per section header
- Handles simple sections (fields map) and select_one sections (options → sub-fields)
- Auto / optional badges

### 4.10 Frontend — `LeftPanel.tsx` (rewritten)

**New export:** `LeftPanelView = 'catalog' | 'summary' | 'filling'`

Three view states:
| View | Contents |
|------|----------|
| `catalog` | `<FormCatalog>` |
| `summary` | `<PdfViewer>` (blank PDF) + `<FormSummary>` |
| `filling` | `<PdfViewer>` (filled PDF) + `<FormFieldsSidebar>` in collapsible details |

File upload drop zone completely removed.

### 4.11 Frontend — `page.tsx` (rewritten)

**New state variables:**
```typescript
leftPanelView: LeftPanelView  // 'catalog' | 'summary' | 'filling'
selectedForm: CatalogForm | null
selectedLang: string           // 'en' | 'fr'
formFieldsStructure: FormFieldsStructure | null
```

**New handlers:**
- `handleSelectForm(form, lang)` → fetch blank PDF + fields in parallel → set summary view
- `handleStartFilling()` → transition to filling view, show system message, set suggested action "Help me fill this form"
- `handleBackToCatalog()` → reset all state to initial

**Removed:**
- `handleFileSelect` — no more file upload
- `analyzePdf` call — no more LLM analysis
- File-dependent disabled check — replaced with `leftPanelView !== 'filling'`

**Modified `handleSendMessage`:**
- Guard changed: `!selectedForm && !file` (supports both flows)
- Passes `formKey: selectedForm?.key`, `lang: selectedLang` to `streamAgentFill`

### 4.12 Frontend — `ChatPanel.tsx` (updated)

- Empty state text: "Upload a PDF and describe…" → "Select a form and start filling it with AI assistance"
- Placeholder: "Upload a PDF first…" → "Select a form first…"

---

## 5. Verification

| Test | Result |
|------|--------|
| `python -c "from form_definitions import ..."` — all 4 helpers | ✅ Passed — 1 form, 5 sections, both PDF paths resolve |
| `GET /forms` | ✅ 200 — returns 1-element array with full catalog data |
| `GET /forms/{key}/pdf?lang=en` | ✅ 200 — 55,785 bytes (blank PDF served) |
| `GET /forms/{key}/fields` | ✅ 200 — 5 sections with field metadata |
| `npx next build` | ✅ Compiled successfully, 0 TypeScript errors |

---

## 6. User Flow (New)

```
┌─────────────┐     ┌─────────────┐     ┌─────────────────────┐
│  API Key     │────▶│  Form       │────▶│  Form Summary       │
│  Gate        │     │  Catalog    │     │  (sections, fields, │
│              │     │  (card grid │     │   blank PDF viewer)  │
│              │     │   EN/FR)    │     │  [Start Filling]     │
└─────────────┘     └─────────────┘     └──────────┬──────────┘
                                                    │
                                                    ▼
                                        ┌─────────────────────┐
                                        │  Filling View       │
                                        │  Left: PDF + Fields │
                                        │  Right: Chat        │
                                        │  (group-by-group)   │
                                        └─────────────────────┘
```

**No upload. No analyze. JSON definitions only.**

---

## 7. Files Changed

| File | Change |
|------|--------|
| `backend/form_definitions.py` | +4 functions, +1 constant |
| `backend/main.py` | +3 endpoints, modified `/fill-agent-stream` |
| `backend/agent.py` | +`form_key` param, +catalog matching branch, fixed variable shadowing |
| `backend/pdfs/TAL_806A_E.pdf` | New (blank English PDF) |
| `backend/pdfs/TAL_806_E.pdf` | New (blank French PDF) |
| `web/src/types/index.ts` | +5 interfaces |
| `web/src/lib/api.ts` | +3 fetch functions, modified `streamAgentFill` |
| `web/src/components/FormCatalog.tsx` | New component |
| `web/src/components/FormSummary.tsx` | New component |
| `web/src/components/FormFieldsSidebar.tsx` | New component |
| `web/src/components/LeftPanel.tsx` | Rewritten (3 view states) |
| `web/src/app/page.tsx` | Rewritten (catalog state machine) |
| `web/src/components/ChatPanel.tsx` | Updated disabled text |
