# How the Form Filler App Works — Complete Guide

## What Does This App Do?

In one sentence: **You upload a PDF form, give it some instructions (and optionally reference documents), and an AI agent fills in the form for you automatically.**

---

## The Three Layers

```
┌──────────────────────────────────────────────────────────────┐
│  🖥️  BROWSER (Next.js Frontend — localhost:3000)             │
│  ┌─────────────┐  ┌────────────┐  ┌───────────────────────┐ │
│  │ PDF Viewer   │  │ Chat Panel │  │ Context Files Upload  │ │
│  └─────────────┘  └────────────┘  └───────────────────────┘ │
└──────────────────────────┬───────────────────────────────────┘
                           │ HTTP + SSE
┌──────────────────────────▼───────────────────────────────────┐
│  ⚙️  SERVER (FastAPI Backend — localhost:8000)                │
│  ┌──────────┐  ┌────────────────┐  ┌──────────────────────┐ │
│  │ main.py  │  │ agent.py       │  │ pdf_processor.py     │ │
│  │ (Router) │  │ (Brain/Agent)  │  │ (PDF Read/Write)     │ │
│  └──────────┘  └────────────────┘  └──────────────────────┘ │
│  ┌──────────┐  ┌────────────────┐                            │
│  │parser.py │  │Session Manager │                            │
│  │(Doc Parse)│  │(SQLite + Files)│                            │
│  └──────────┘  └────────────────┘                            │
└──────────────────────────┬───────────────────────────────────┘
                           │ API Calls
┌──────────────────────────▼───────────────────────────────────┐
│  ☁️  CLOUD SERVICES                                          │
│  ┌─────────────────────┐  ┌────────────────────────────────┐ │
│  │ AWS Bedrock (Claude) │  │ LlamaCloud (LlamaParse)       │ │
│  │ AI reasoning + tools │  │ Document → text conversion    │ │
│  └─────────────────────┘  └────────────────────────────────┘ │
└──────────────────────────────────────────────────────────────┘
```

---

## Step-by-Step: What Happens When You Use the App

### Phase 1: You Open the App

```
You (Browser)              Frontend (Next.js)           Backend (FastAPI)
     │                          │                            │
     │── Open localhost:3000 ──▶│                            │
     │                          │── GET /config ────────────▶│
     │                          │◀── {llama_cloud_key: true} │
     │                          │                            │
     │  (Key is in .env,        │                            │
     │   skip the gate!)        │                            │
     │◀── Show main app ────────│                            │
```

**What's happening:** The frontend calls `GET /config` to check if the backend already has a LlamaCloud API key in its `.env`. Since yours does, it skips the key-entry screen and goes straight to the main app.

---

### Phase 2: You Upload a PDF

```
You          Frontend       Backend        PyMuPDF        Claude (Bedrock)
 │               │              │              │                │
 │─ Drop PDF ──▶│              │              │                │
 │               │─ POST /analyze ──▶│        │                │
 │               │              │─ Open PDF ──▶│                │
 │               │              │◀─ Raw fields: │                │
 │               │              │  "topmostSubform[0]           │
 │               │              │   .Page1[0].f1_1[0]"         │
 │               │              │                               │
 │               │              │─ "Give me friendly names" ──▶│
 │               │              │◀── "First Name", "DOB" ──────│
 │               │              │                               │
 │               │◀─ [{field_id, type, label, page}, ...] ─────│
 │◀─ Show PDF + │              │                               │
 │   field list──│              │                               │
```

**What's happening:**

1. **PyMuPDF** opens the PDF and finds all interactive form fields (text boxes, checkboxes, dropdowns). These are called **AcroForm widgets** — the fillable parts of a PDF.

2. Problem: the raw field names are ugly (`topmostSubform[0].Page1[0].f1_1[0]`). So the backend sends them to **Claude** to generate human-friendly labels like "First Name", "Date of Birth". This happens in `pdf_processor.py`.

3. The frontend shows the PDF on the left and detected fields on the right.

---

### Phase 3: You Upload Reference Documents (Optional)

```
You          Frontend       Backend         LlamaParse (Cloud)
 │               │              │                │
 │─ Upload ─────▶│              │                │
 │  resume.pdf   │─ POST /parse-files ──▶│      │
 │  passport.jpg │              │── resume.pdf ─▶│
 │               │              │◀─ "John Smith, │
 │               │              │   Software..." │
 │               │              │                │
 │               │              │── passport.jpg▶│
 │               │              │◀─ "Name: JOHN  │
 │               │              │   SMITH, DOB..." │
 │               │              │                │
 │               │◀─ SSE: progress + results ────│
 │◀─ "2 files  ──│              │                │
 │    parsed"    │              │                │
```

**What's happening:**

- **LlamaParse** is a cloud service that converts complex files (PDFs, Word docs, images) into clean text. It handles OCR for images, table extraction for PDFs, etc.
- This parsed text becomes the **knowledge base** that Claude will use to fill the form. If your passport says "DOB: 01 JAN 1990", the agent will know to put that in the Date of Birth field.
- The API key is loaded from your `.env` file on the backend — you don't type it.

---

### Phase 4: You Type Instructions — THE MAIN EVENT

This is where the magic happens. Let's say you type: *"Fill in the details from this photo into the form and ask me the remaining"*

```
You (Browser)     Frontend    Backend (main.py)    Agent (agent.py)    AWS Bedrock (Claude)    PyMuPDF
     │                │            │                     │                     │                  │
     │─ "Fill in ────▶│            │                     │                     │                  │
     │   the details" │─ POST /fill-agent-stream ──▶│   │                     │                  │
     │                │            │─ run_agent_stream() ▶│                    │                  │
     │                │            │                     │                     │                  │
     │                │            │    Creates session, builds prompt with context docs          │
     │                │            │                     │                     │                  │
     │                │            │                     │── Message + 7 tools▶│                  │
     │                │            │                     │◀─ tool_use: load_pdf│                  │
     │                │            │                     │── load_pdf ────────────────────────────▶│
     │                │            │                     │◀─ "Loaded 45 fields" ─────────────────│
     │                │            │                     │                     │                  │
     │                │            │                     │── Tool result ─────▶│                  │
     │                │            │                     │◀─ tool_use:         │                  │
     │                │            │                     │   list_all_fields   │                  │
     │                │            │                     │── list_all_fields ─────────────────────▶│
     │                │            │                     │◀─ [{field_id, ...}] ──────────────────│
     │                │            │                     │                     │                  │
     │                │            │                     │── Tool result ─────▶│                  │
     │                │            │                     │◀─ set_field ×3      │                  │
     │                │            │                     │   (stages edits)    │                  │
     │                │            │                     │                     │                  │
     │                │            │                     │── Tool result ─────▶│                  │
     │                │            │                     │◀─ commit_edits      │                  │
     │                │            │                     │── Write to PDF ────────────────────────▶│
     │                │            │                     │◀─ "Applied 3" ────────────────────────│
     │                │            │                     │                     │                  │
     │                │            │                     │── Tool result ─────▶│                  │
     │                │            │                     │◀─ "I've filled      │                  │
     │                │            │                     │   Name, DOB, and    │                  │
     │                │            │                     │   Address. Need     │                  │
     │                │            │                     │   Phone and Email." │                  │
     │                │            │                     │                     │                  │
     │      Every step above streams to the browser in real time via SSE                         │
     │                │            │                     │                     │                  │
     │                │◀─ SSE: complete + PDF bytes ─────│                     │                  │
     │◀─ Show filled ─│            │                     │                     │                  │
     │   PDF + message│            │                     │                     │                  │
```

---

## Understanding the Agent Loop (The Brain)

This is the most important concept. Think of the agent as a **smart assistant with a toolbelt**.

```
┌─────────────────────────────────────────────────────────────────┐
│                        THE AGENT LOOP                           │
│                                                                 │
│  ┌──────────────────┐                                           │
│  │ User sends       │                                           │
│  │ instructions     │                                           │
│  └────────┬─────────┘                                           │
│           ▼                                                     │
│  ┌──────────────────┐                                           │
│  │ Build prompt     │  (instructions + context docs + history)  │
│  │ with context     │                                           │
│  └────────┬─────────┘                                           │
│           ▼                                                     │
│  ┌──────────────────┐     ┌──────────────────────────────────┐  │
│  │                  │────▶│ "I need to use a tool"           │  │
│  │ Claude THINKS    │     │ → Execute tool → Send result     │──┤
│  │ and DECIDES      │     │ → Back to Claude                 │  │
│  │                  │────▶│                                  │  │
│  └──────────────────┘     └──────────────────────────────────┘  │
│           │                                                     │
│           ▼                                                     │
│  ┌──────────────────┐                                           │
│  │ "I'm done"       │  → Return final response to user         │
│  └──────────────────┘                                           │
└─────────────────────────────────────────────────────────────────┘
```

### The 7 Tools Claude Can Use

| Tool | What it does | Example |
|------|-------------|---------|
| `load_pdf` | Opens the PDF and detects all form fields | "Loaded PDF with 45 fields" |
| `list_all_fields` | Lists every fillable field with labels | Returns array of all fields |
| `search_fields` | Searches for fields by keyword | search("name") → First Name, Last Name |
| `get_field_details` | Gets full info about one specific field | Type, options, current value |
| `set_field` | Stages a value change (not written yet) | set("First Name", "John Smith") |
| `get_pending_edits` | Reviews what's been staged | "3 changes ready to apply" |
| `commit_edits` | Writes ALL staged values into the actual PDF | Saves the filled PDF |

**Key concept: The loop.**

1. You give Claude a task + a list of 7 tools it can use
2. Claude **decides** which tool to call (or whether it's done)
3. The backend **executes** that tool and sends the result back
4. Claude sees the result and **decides the next step**
5. This repeats up to 20 turns (safety limit)

**Claude is NOT pre-programmed** to call tools in a specific order. It *reasons* about what to do, like a human would. It might:
- Load the PDF → list fields → search for "name" → set some fields → commit
- Or load → list → realize it needs more info → ask you a question

---

## The Two-Phase Edit System (Stage → Commit)

Think of it like a **shopping cart**:

```
┌──────────────────────────────────┐         ┌──────────────────────────────┐
│  🛒 STAGING (set_field)          │         │  ✅ COMMIT (commit_edits)    │
│                                  │         │                              │
│  set_field("First Name", "John") │         │  Write ALL staged values     │
│  set_field("DOB", "01/01/1990")  │───────▶│  into the actual PDF         │
│  set_field("City", "New York")   │         │  Save PDF to disk            │
│                                  │  commit │  Return bytes to browser     │
│  (nothing written to PDF yet)    │         │                              │
└──────────────────────────────────┘         └──────────────────────────────┘
```

`set_field` is like adding items to a cart. `commit_edits` is like checking out. Nothing is written to the PDF until commit. This means Claude can queue up many changes and apply them all at once.

---

## Multi-Turn Conversations: How Follow-Ups Work

```
                    TURN 1                              TURN 2
┌─────────────────────────────────┐   ┌─────────────────────────────────┐
│ You: "Fill with my passport"    │   │ You: "Phone is 555-0123"       │
│                                 │   │                                 │
│ Agent:                          │   │ Agent:                          │
│  1. load_pdf                    │   │  1. load FILLED pdf (from DB)   │
│  2. list_all_fields             │   │  2. search "phone"              │
│  3. set_field × 5               │   │  3. set_field("Phone", "555..") │
│  4. commit_edits                │   │  4. commit_edits                │
│                                 │   │                                 │
│ Save to SQLite:                 │   │ Update in SQLite:               │
│  - filled PDF bytes             │   │  - new PDF bytes                │
│  - 5 applied edits              │   │  - 7 applied edits              │
│                                 │   │                                 │
│ "Filled 5 fields. Phone and    │   │ "Updated 2 more fields.         │
│  email are blank."              │   │  7 total now."                  │
└─────────────────────────────────┘   └─────────────────────────────────┘
```

The session system (`SessionManager` in agent.py) uses:
- **SQLite** database to store metadata (field IDs, edit history, paths)
- **File system** (`sessions_data/` folder) to store actual PDF bytes (both original and filled versions)
- Sessions survive **server restarts** and **page reloads**

---

## Real-Time Streaming: How You See Progress Live

```
Backend (agent.py)                          Frontend (browser)
      │                                          │
      │── {type: "status",                       │
      │    message: "Connecting..."}  ──────────▶│ Show: "Connecting..."
      │                                          │
      │── {type: "status",                       │
      │    message: "Thinking (step 1)"}  ─────▶│ Show: "Thinking..."
      │                                          │
      │── {type: "tool_use",                     │
      │    name: "load_pdf",                     │
      │    friendly: "Loading PDF..."}  ────────▶│ Add step: "Loading PDF..."
      │                                          │
      │── {type: "tool_use",                     │
      │    name: "set_field",                    │
      │    friendly: "Queued: 'John'"}  ────────▶│ Add step: "Queued: 'John'"
      │                                          │
      │── {type: "tool_use",                     │
      │    name: "commit_edits",                 │
      │    friendly: "Applied 3 changes"} ──────▶│ Add step: "Applied 3"
      │                                          │
      │── {type: "assistant",                    │
      │    text: "I've filled..."}  ────────────▶│ Show Claude's message
      │                                          │
      │── {type: "pdf_ready",                    │
      │    pdf_bytes: "0x2550..."}  ────────────▶│ Render filled PDF
      │                                          │
      │── {type: "complete",                     │
      │    applied_count: 3}  ──────────────────▶│ Mark done ✅
```

**SSE (Server-Sent Events)** is a one-way streaming protocol. The backend keeps the HTTP connection open and pushes events as they happen. This is why you see each step appear in the chat as the agent works — it's not waiting for everything to finish.

---

## Key Technologies — Cheat Sheet

| Component | Technology | What it does |
|-----------|-----------|--------------|
| **Frontend** | Next.js 16 + React 19 | The web page you see |
| **Backend** | FastAPI (Python) | Receives requests, runs the agent |
| **PDF Reading** | PyMuPDF (`fitz`) | Reads/writes PDF form fields |
| **AI Brain** | AWS Bedrock → Claude 3.5 Sonnet | Decides what to fill and how |
| **Tool Protocol** | Bedrock `converse_stream` | Lets Claude call tools (read/write PDF) |
| **Doc Parsing** | LlamaParse (LlamaCloud) | Converts uploaded docs to text |
| **Persistence** | SQLite + filesystem | Saves sessions across restarts |
| **Streaming** | SSE (Server-Sent Events) | Live progress updates to browser |
| **Auth** | AWS CLI credentials | No API key needed in the UI |

---

## File-by-File Breakdown

| File | Role | Key Responsibility |
|------|------|-------------------|
| `backend/main.py` | API Router | Receives HTTP requests, validates input, calls agent, streams SSE responses |
| `backend/agent.py` | The Brain | Runs the Bedrock agentic loop, manages sessions, defines 7 tools |
| `backend/pdf_processor.py` | PDF Reader/Writer | Uses PyMuPDF to detect fields, generate friendly labels, write values |
| `backend/llm.py` | Legacy LLM | Single-shot form fill (older approach, kept for backwards compatibility) |
| `backend/parser.py` | Doc Parser | Uses LlamaParse to convert uploaded docs to text |
| `web/src/app/page.tsx` | Main Page | Orchestrates the entire frontend: file upload, chat, PDF viewing |
| `web/src/components/ApiKeyGate.tsx` | Auth Gate | Checks if API key is configured, auto-skips if `.env` has it |
| `web/src/components/ChatPanel.tsx` | Chat UI | Renders messages, agent steps, input box |
| `web/src/components/PdfViewer.tsx` | PDF Display | Renders original and filled PDFs side by side |
| `web/src/lib/api.ts` | API Client | All `fetch()` calls to the backend |
| `web/src/lib/session.ts` | Session Helper | URL-based session IDs, localStorage persistence |
| `.env` | Config | AWS region, Bedrock model ID, LlamaCloud API key |

---

## Concrete Example: Filling a Tax Form

```
You: Upload w9.pdf + passport.jpg
     Type: "fill this form using my passport"

Agent's internal steps:
  1. load_pdf("w9.pdf")              → "Found 23 fields"
  2. list_all_fields()               → [Name, SSN, Address, City, ...]
  3. (Claude reads passport text)    → "Name: JOHN SMITH, DOB: 1990-01-01"
  4. set_field("Name", "John Smith")
  5. set_field("Address", "123 Main St")
  6. set_field("City", "New York")
  7. commit_edits()                  → Writes 3 fields, saves PDF
  8. Claude says: "I filled Name, Address, and City from your passport.
     I still need your SSN and Business Name — could you provide those?"

You: "SSN is 123-45-6789, business name is Smith LLC"

Agent's internal steps:
  9. load_pdf("w9_filled.pdf")       → Loads already-filled version
  10. search_fields("SSN")           → Found 1 field
  11. set_field("SSN", "123-45-6789")
  12. search_fields("business")      → Found 1 field
  13. set_field("Business Name", "Smith LLC")
  14. commit_edits()                 → Writes 2 more fields
  15. Claude says: "Done! 5 fields filled total."
```

---

## How AWS Bedrock Works Here

```
Your Machine                          AWS Cloud
┌──────────────┐                     ┌──────────────────────┐
│              │   converse_stream   │                      │
│  agent.py    │ ──────────────────▶ │  AWS Bedrock         │
│  (boto3)     │                     │  ┌────────────────┐  │
│              │ ◀────────────────── │  │ Claude 3.5     │  │
│              │   streamed response │  │ Sonnet v2      │  │
└──────────────┘                     │  └────────────────┘  │
       │                             └──────────────────────┘
       │
  Uses your AWS CLI
  credentials (~/.aws/credentials)
  No API key needed!
```

- **boto3** is the AWS SDK for Python
- **`converse_stream`** is the Bedrock API that lets you have a conversation with Claude, including tool use
- Authentication uses your existing AWS CLI setup (the same `aws configure` you already did)
- The model ID `us.anthropic.claude-3-5-sonnet-20241022-v2:0` means: cross-region (`us.`) Claude 3.5 Sonnet v2

---

## One-Liner Summary

**Upload PDF + reference docs → Claude reads everything → uses tools to fill fields one by one → saves the PDF → streams progress back to you in real time → you can keep chatting to fix or add more.**
