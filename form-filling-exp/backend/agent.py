"""
Agent-based form filling using AWS Bedrock via boto3.

Uses the Bedrock converse_stream API with a custom agentic tool-use loop.
Claude is accessed via AWS Bedrock - authentication uses the standard AWS
credential chain (AWS CLI profile, env vars, or IAM role).

Relevant env vars:
    AWS_REGION          - AWS region (default: us-east-1)
    BEDROCK_MODEL_ID    - Bedrock model ID
                          (default: us.anthropic.claude-3-5-sonnet-20241022-v2:0)
"""
from __future__ import annotations


import asyncio
import json
import os
import re
import sys
from pathlib import Path
from typing import Any

import boto3

# Bedrock agent mode is always available when boto3 is installed
AGENT_SDK_AVAILABLE = True
AGENT_SDK_ERROR = None
print("[Agent] Bedrock agent mode ready (boto3)")

# ---------------------------------------------------------------------------
# No-op stubs so the existing @tool-decorated function definitions work
# unchanged – the actual dispatch is handled via BEDROCK_TOOL_SPECS / TOOL_REGISTRY
# ---------------------------------------------------------------------------
def tool(name, description=None, input_schema=None):  # noqa: E302
    """No-op decorator placeholder – tools are registered via BEDROCK_TOOL_SPECS."""
    def decorator(fn):
        return fn
    return decorator


create_sdk_mcp_server = None  # Not used with Bedrock
ClaudeSDKClient = None
ClaudeAgentOptions = None
AssistantMessage = None
UserMessage = None
SystemMessage = None
ResultMessage = None
TextBlock = None
ToolUseBlock = None
ToolResultBlock = None

# Import PDF processing
try:
    import fitz  # PyMuPDF
except ImportError:
    fitz = None

from pdf_processor import detect_form_fields, DetectedField, FieldType


# ============================================================================
# Session State (shared between tools)
# ============================================================================

import threading
import uuid
from contextvars import ContextVar

class FormFillingSession:
    """Holds state for a form-filling session."""
    def __init__(self, session_id: str | None = None):
        self.session_id = session_id or str(uuid.uuid4())
        self.doc = None
        self.pdf_path: str | None = None
        self.output_path: str | None = None
        self.fields: list[DetectedField] = []
        self.pending_edits: dict[str, Any] = {}
        self.applied_edits: dict[str, Any] = {}
        # Track the current filled PDF bytes for multi-turn
        self.current_pdf_bytes: bytes | None = None
        # Track the original (unfilled) PDF bytes for toggling views
        self.original_pdf_bytes: bytes | None = None
        # Track if this is a continuation
        self.is_continuation: bool = False
        # Context files parsed with LlamaParse (list of ParsedFile-like dicts)
        self.context_files: list = []
        # Anthropic API key for this session (user-provided)
        self.anthropic_api_key: str | None = None

    def reset(self):
        """Reset session state for a new form filling operation."""
        if self.doc:
            self.doc.close()
        self.doc = None
        self.pdf_path = None
        self.output_path = None
        self.fields = []
        self.pending_edits = {}
        self.applied_edits = {}
        self.current_pdf_bytes = None
        self.original_pdf_bytes = None
        self.is_continuation = False
        # Don't clear context_files on reset - they persist across form operations

    def soft_reset(self):
        """Reset for a new turn but preserve the filled PDF state."""
        # Keep doc, fields, and current_pdf_bytes
        self.pending_edits = {}
        # Don't clear applied_edits - we want to track cumulative changes


import sqlite3
import time
from pathlib import Path as PathlibPath

# Database path - stored in backend directory
_DB_PATH = PathlibPath(__file__).parent / "sessions.db"
# Directory for storing session PDF files (cheaper than BLOB in SQLite)
_SESSIONS_DATA_DIR = PathlibPath(__file__).parent / "sessions_data"


class SessionManager:
    """
    Thread-safe manager for multiple concurrent user sessions with SQLite persistence.

    Sessions are identified by a unique session_id (UUID string).
    State is persisted to SQLite so sessions survive server restarts.

    Note: PDF document handles (fitz.Document) are NOT persisted - they are
    re-opened from stored PDF bytes when needed.
    """
    def __init__(self, db_path: str | PathlibPath | None = None, data_dir: str | PathlibPath | None = None):
        self._sessions: dict[str, FormFillingSession] = {}
        self._lock = threading.Lock()
        self._db_path = str(db_path or _DB_PATH)
        self._data_dir = PathlibPath(data_dir or _SESSIONS_DATA_DIR)
        self._data_dir.mkdir(parents=True, exist_ok=True)
        self._init_db()
        self._load_sessions_from_db()

    def _init_db(self):
        """Initialize the SQLite database schema."""
        with sqlite3.connect(self._db_path) as conn:
            # Check if we need to migrate from old schema (with pdf_bytes BLOB)
            cursor = conn.execute("PRAGMA table_info(sessions)")
            columns = {row[1] for row in cursor.fetchall()}

            if not columns:
                # Fresh install - create new schema
                conn.execute("""
                    CREATE TABLE sessions (
                        session_id TEXT PRIMARY KEY,
                        pdf_path TEXT,
                        output_path TEXT,
                        applied_edits TEXT,
                        pdf_file_path TEXT,
                        original_pdf_file_path TEXT,
                        context_files TEXT,
                        created_at REAL,
                        updated_at REAL
                    )
                """)
            elif 'pdf_bytes' in columns and 'pdf_file_path' not in columns:
                # Migration: add pdf_file_path column, migrate data, drop pdf_bytes
                print("[SessionManager] Migrating database schema...")
                conn.execute("ALTER TABLE sessions ADD COLUMN pdf_file_path TEXT")

                # Migrate existing BLOB data to files
                cursor = conn.execute("SELECT session_id, pdf_bytes FROM sessions WHERE pdf_bytes IS NOT NULL")
                for row in cursor.fetchall():
                    session_id, pdf_bytes = row
                    if pdf_bytes:
                        file_path = self._data_dir / f"{session_id}.pdf"
                        file_path.write_bytes(pdf_bytes)
                        conn.execute(
                            "UPDATE sessions SET pdf_file_path = ?, pdf_bytes = NULL WHERE session_id = ?",
                            (str(file_path), session_id)
                        )
                print("[SessionManager] Migration complete")

            # Add original_pdf_file_path column if it doesn't exist
            if 'original_pdf_file_path' not in columns and columns:
                try:
                    conn.execute("ALTER TABLE sessions ADD COLUMN original_pdf_file_path TEXT")
                    print("[SessionManager] Added original_pdf_file_path column")
                except sqlite3.OperationalError:
                    pass  # Column already exists

            # Add context_files column if it doesn't exist
            if 'context_files' not in columns and columns:
                try:
                    conn.execute("ALTER TABLE sessions ADD COLUMN context_files TEXT")
                    print("[SessionManager] Added context_files column")
                except sqlite3.OperationalError:
                    pass  # Column already exists

            conn.commit()
        print(f"[SessionManager] Database initialized at: {self._db_path}")
        print(f"[SessionManager] PDF storage directory: {self._data_dir}")

    def _load_sessions_from_db(self):
        """Load existing sessions from the database on startup."""
        try:
            with sqlite3.connect(self._db_path) as conn:
                conn.row_factory = sqlite3.Row
                cursor = conn.execute("SELECT * FROM sessions")
                rows = cursor.fetchall()

                for row in rows:
                    session = FormFillingSession(row['session_id'])
                    session.pdf_path = row['pdf_path']
                    session.output_path = row['output_path']

                    # Load filled PDF bytes from file if available
                    pdf_file_path = row['pdf_file_path'] if 'pdf_file_path' in row.keys() else None
                    if pdf_file_path:
                        file_path = PathlibPath(pdf_file_path)
                        if file_path.exists():
                            session.current_pdf_bytes = file_path.read_bytes()

                    # Load original PDF bytes from file if available
                    original_pdf_file_path = row['original_pdf_file_path'] if 'original_pdf_file_path' in row.keys() else None
                    if original_pdf_file_path:
                        file_path = PathlibPath(original_pdf_file_path)
                        if file_path.exists():
                            session.original_pdf_bytes = file_path.read_bytes()

                    # Parse applied_edits JSON
                    if row['applied_edits']:
                        try:
                            session.applied_edits = json.loads(row['applied_edits'])
                        except json.JSONDecodeError:
                            session.applied_edits = {}

                    # Load context_files JSON if available
                    context_files_json = row['context_files'] if 'context_files' in row.keys() else None
                    if context_files_json:
                        try:
                            session.context_files = json.loads(context_files_json)
                        except json.JSONDecodeError:
                            session.context_files = []

                    self._sessions[session.session_id] = session

                print(f"[SessionManager] Loaded {len(rows)} sessions from database")
        except Exception as e:
            print(f"[SessionManager] Error loading sessions: {e}")

    def _save_session_to_db(self, session: FormFillingSession):
        """Save a session to the database (PDF bytes saved to file)."""
        try:
            # Save filled PDF bytes to file if present
            pdf_file_path = None
            if session.current_pdf_bytes:
                pdf_file_path = self._data_dir / f"{session.session_id}.pdf"
                pdf_file_path.write_bytes(session.current_pdf_bytes)
                pdf_file_path = str(pdf_file_path)

            # Save original PDF bytes to file if present
            original_pdf_file_path = None
            if session.original_pdf_bytes:
                original_pdf_file_path = self._data_dir / f"{session.session_id}_original.pdf"
                original_pdf_file_path.write_bytes(session.original_pdf_bytes)
                original_pdf_file_path = str(original_pdf_file_path)

            # Serialize context_files to JSON
            context_files_json = None
            if session.context_files:
                # Convert ParsedFile objects to dicts if needed
                context_files_data = []
                for cf in session.context_files:
                    if hasattr(cf, 'to_dict'):
                        context_files_data.append(cf.to_dict())
                    elif isinstance(cf, dict):
                        context_files_data.append(cf)
                    else:
                        context_files_data.append({
                            "filename": getattr(cf, 'filename', 'unknown'),
                            "content": getattr(cf, 'content', ''),
                            "was_parsed": getattr(cf, 'was_parsed', False)
                        })
                context_files_json = json.dumps(context_files_data)

            with sqlite3.connect(self._db_path) as conn:
                conn.execute("""
                    INSERT OR REPLACE INTO sessions
                    (session_id, pdf_path, output_path, applied_edits, pdf_file_path, original_pdf_file_path, context_files, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, COALESCE((SELECT created_at FROM sessions WHERE session_id = ?), ?), ?)
                """, (
                    session.session_id,
                    session.pdf_path,
                    session.output_path,
                    json.dumps(session.applied_edits) if session.applied_edits else None,
                    pdf_file_path,
                    original_pdf_file_path,
                    context_files_json,
                    session.session_id,  # For the COALESCE subquery
                    time.time(),  # created_at (only used if new)
                    time.time(),  # updated_at
                ))
                conn.commit()
        except Exception as e:
            print(f"[SessionManager] Error saving session {session.session_id}: {e}")

    def _delete_session_from_db(self, session_id: str):
        """Delete a session from the database and its PDF files."""
        try:
            # Delete filled PDF file if it exists
            pdf_file_path = self._data_dir / f"{session_id}.pdf"
            if pdf_file_path.exists():
                pdf_file_path.unlink()

            # Delete original PDF file if it exists
            original_pdf_file_path = self._data_dir / f"{session_id}_original.pdf"
            if original_pdf_file_path.exists():
                original_pdf_file_path.unlink()

            with sqlite3.connect(self._db_path) as conn:
                conn.execute("DELETE FROM sessions WHERE session_id = ?", (session_id,))
                conn.commit()
        except Exception as e:
            print(f"[SessionManager] Error deleting session {session_id}: {e}")

    def create_session(self, session_id: str | None = None) -> FormFillingSession:
        """Create a new session with optional specified ID."""
        session = FormFillingSession(session_id)
        with self._lock:
            self._sessions[session.session_id] = session
        self._save_session_to_db(session)
        print(f"[SessionManager] Created session: {session.session_id}")
        return session

    def get_session(self, session_id: str) -> FormFillingSession | None:
        """Get an existing session by ID."""
        with self._lock:
            return self._sessions.get(session_id)

    def get_or_create_session(self, session_id: str | None = None) -> FormFillingSession:
        """Get existing session or create a new one."""
        if session_id:
            with self._lock:
                if session_id in self._sessions:
                    print(f"[SessionManager] Retrieved existing session: {session_id}")
                    return self._sessions[session_id]
        return self.create_session(session_id)

    def save_session(self, session: FormFillingSession):
        """Explicitly save session state to database."""
        self._save_session_to_db(session)

    def delete_session(self, session_id: str) -> bool:
        """Delete a session and clean up resources."""
        with self._lock:
            if session_id in self._sessions:
                session = self._sessions[session_id]
                session.reset()  # Clean up doc, etc.
                del self._sessions[session_id]
                self._delete_session_from_db(session_id)
                print(f"[SessionManager] Deleted session: {session_id}")
                return True
        return False

    def cleanup_old_sessions(self, max_age_seconds: int = 3600):
        """
        Clean up sessions older than max_age_seconds.
        Call this periodically in production to prevent database bloat.
        """
        cutoff_time = time.time() - max_age_seconds
        try:
            with sqlite3.connect(self._db_path) as conn:
                # Get old session IDs
                cursor = conn.execute(
                    "SELECT session_id FROM sessions WHERE updated_at < ?",
                    (cutoff_time,)
                )
                old_sessions = [row[0] for row in cursor.fetchall()]

                # Delete PDF files (both filled and original)
                for sid in old_sessions:
                    pdf_file_path = self._data_dir / f"{sid}.pdf"
                    if pdf_file_path.exists():
                        pdf_file_path.unlink()
                    original_pdf_file_path = self._data_dir / f"{sid}_original.pdf"
                    if original_pdf_file_path.exists():
                        original_pdf_file_path.unlink()

                # Delete from database
                conn.execute(
                    "DELETE FROM sessions WHERE updated_at < ?",
                    (cutoff_time,)
                )
                conn.commit()

                # Remove from memory
                with self._lock:
                    for sid in old_sessions:
                        if sid in self._sessions:
                            self._sessions[sid].reset()
                            del self._sessions[sid]

                if old_sessions:
                    print(f"[SessionManager] Cleaned up {len(old_sessions)} old sessions")

        except Exception as e:
            print(f"[SessionManager] Error during cleanup: {e}")

    def get_session_pdf_bytes(self, session_id: str) -> bytes | None:
        """Get the filled PDF bytes for a session (for API retrieval)."""
        session = self.get_session(session_id)
        if session and session.current_pdf_bytes:
            return session.current_pdf_bytes
        return None

    def get_session_original_pdf_bytes(self, session_id: str) -> bytes | None:
        """Get the original (unfilled) PDF bytes for a session (for API retrieval)."""
        session = self.get_session(session_id)
        if session and session.original_pdf_bytes:
            return session.original_pdf_bytes
        return None

    def get_session_context_files(self, session_id: str) -> list | None:
        """Get the context files for a session (for API retrieval)."""
        session = self.get_session(session_id)
        if session and session.context_files:
            return session.context_files
        return None


# Global session manager (replaces the singleton _session)
_session_manager = SessionManager()

# Context variable to track current session in async context
# This allows tools to access the session without passing it explicitly
_current_session: ContextVar[FormFillingSession | None] = ContextVar('current_session', default=None)


def get_current_session() -> FormFillingSession | None:
    """Get the current session from context (used by tools)."""
    return _current_session.get()


def set_current_session(session: FormFillingSession | None):
    """Set the current session in context."""
    _current_session.set(session)




# ============================================================================
# Tool Definitions (using @tool decorator)
# ============================================================================

if AGENT_SDK_AVAILABLE:

    @tool("load_pdf", "Load a PDF file for form filling", {"pdf_path": str})
    async def tool_load_pdf(args: dict[str, Any]) -> dict[str, Any]:
        """Load a PDF and detect its form fields."""
        session = get_current_session()
        if not session:
            return {"content": [{"type": "text", "text": '{"error": "No active session"}'}]}

        pdf_path = args["pdf_path"]
        print(f"[load_pdf] Loading: {pdf_path} (session: {session.session_id})")
        try:
            session.doc = fitz.open(pdf_path)
            session.pdf_path = pdf_path

            with open(pdf_path, 'rb') as f:
                pdf_bytes = f.read()
            session.fields = detect_form_fields(pdf_bytes)
            session.pending_edits = {}
            # Don't clear applied_edits if this is a continuation
            if not session.is_continuation:
                session.applied_edits = {}

            result = {
                "success": True,
                "message": f"Loaded PDF with {len(session.fields)} form fields",
                "field_count": len(session.fields)
            }
            print(f"[load_pdf] Success: {len(session.fields)} fields found")
        except Exception as e:
            result = {"success": False, "error": str(e)}
            print(f"[load_pdf] Error: {e}")

        return {"content": [{"type": "text", "text": json.dumps(result, indent=2)}]}

    @tool("list_all_fields", "List all form fields in the loaded PDF", {})
    async def tool_list_all_fields(args: dict[str, Any]) -> dict[str, Any]:
        """List all detected form fields."""
        session = get_current_session()
        if not session or not session.doc:
            return {"content": [{"type": "text", "text": '{"error": "No PDF loaded. Call load_pdf first."}'}]}

        fields = []
        for f in session.fields:
            field_info = {
                "field_id": f.field_id,
                "type": f.field_type.value,
                "page": f.page,
                "label": f.friendly_label or f.label_context[:100],
                "has_options": f.options is not None,
            }
            # Include current value if the field has been filled
            if f.field_id in session.applied_edits:
                field_info["current_value"] = session.applied_edits[f.field_id]
            elif f.current_value:
                field_info["current_value"] = f.current_value
            fields.append(field_info)

        return {"content": [{"type": "text", "text": json.dumps(fields, indent=2)}]}

    @tool("search_fields", "Search for fields matching a query", {"query": str})
    async def tool_search_fields(args: dict[str, Any]) -> dict[str, Any]:
        """Search fields by label context."""
        session = get_current_session()
        if not session or not session.doc:
            return {"content": [{"type": "text", "text": '{"error": "No PDF loaded."}'}]}

        query = args["query"].lower()
        results = []

        for f in session.fields:
            # Search in both friendly_label and label_context
            friendly_lower = (f.friendly_label or "").lower()
            context_lower = f.label_context.lower()
            if query in friendly_lower or query in context_lower or any(word in friendly_lower or word in context_lower for word in query.split()):
                field_info = {
                    "field_id": f.field_id,
                    "type": f.field_type.value,
                    "page": f.page,
                    "label": f.friendly_label or f.label_context[:150],
                    "options": f.options,
                }
                # Include current value if set
                if f.field_id in session.applied_edits:
                    field_info["current_value"] = session.applied_edits[f.field_id]
                results.append(field_info)

        return {"content": [{"type": "text", "text": json.dumps(results[:10], indent=2)}]}

    @tool("get_field_details", "Get detailed info about a specific field", {"field_id": str})
    async def tool_get_field_details(args: dict[str, Any]) -> dict[str, Any]:
        """Get full details about a field."""
        session = get_current_session()
        if not session or not session.doc:
            return {"content": [{"type": "text", "text": '{"error": "No PDF loaded."}'}]}

        field_id = args["field_id"]
        field = next((f for f in session.fields if f.field_id == field_id), None)

        if not field:
            return {"content": [{"type": "text", "text": f'{{"error": "Field not found: {field_id}"}}'}]}

        result = {
            "field_id": field.field_id,
            "type": field.field_type.value,
            "page": field.page,
            "label": field.friendly_label or field.label_context,
            "options": field.options,
            "pending_value": session.pending_edits.get(field_id),
            "current_value": session.applied_edits.get(field_id) or field.current_value,
        }
        return {"content": [{"type": "text", "text": json.dumps(result, indent=2)}]}

    @tool("set_field", "Stage a value for a field (call commit_edits to apply)", {"field_id": str, "value": str})
    async def tool_set_field(args: dict[str, Any]) -> dict[str, Any]:
        """Stage a field edit."""
        session = get_current_session()
        print(f"[set_field] Called with: {args}")
        if not session or not session.doc:
            return {"content": [{"type": "text", "text": '{"error": "No PDF loaded."}'}]}

        field_id = args["field_id"]
        value = args["value"]

        field = next((f for f in session.fields if f.field_id == field_id), None)
        if not field:
            print(f"[set_field] Field not found: {field_id}")
            return {"content": [{"type": "text", "text": f'{{"error": "Field not found: {field_id}"}}'}]}

        # Handle boolean for checkboxes
        if field.field_type == FieldType.CHECKBOX:
            if isinstance(value, str):
                value = value.lower() in ('true', 'yes', '1', 'checked')

        session.pending_edits[field_id] = value
        print(f"[set_field] Staged: {field_id} = {value} (total pending: {len(session.pending_edits)})")

        result = {
            "success": True,
            "field_id": field_id,
            "value": value,
            "pending_count": len(session.pending_edits)
        }
        return {"content": [{"type": "text", "text": json.dumps(result, indent=2)}]}

    @tool("get_pending_edits", "Review all staged edits before committing", {})
    async def tool_get_pending_edits(args: dict[str, Any]) -> dict[str, Any]:
        """Get all pending edits."""
        session = get_current_session()
        if not session:
            return {"content": [{"type": "text", "text": '{"error": "No active session"}'}]}

        edits = []
        for field_id, value in session.pending_edits.items():
            field = next((f for f in session.fields if f.field_id == field_id), None)
            edits.append({
                "field_id": field_id,
                "value": value,
                "label": (field.friendly_label or field.label_context[:80]) if field else "unknown",
                "type": field.field_type.value if field else "unknown",
            })

        result = {"pending_edits": edits, "count": len(edits)}
        return {"content": [{"type": "text", "text": json.dumps(result, indent=2)}]}

    @tool(
        "commit_edits",
        "Apply all staged edits and save the PDF. Output path is optional - uses default if not provided.",
        {
            "type": "object",
            "properties": {
                "output_path": {"type": "string", "description": "Path to save the filled PDF (optional)"}
            },
            "required": []
        }
    )
    async def tool_commit_edits(args: dict[str, Any]) -> dict[str, Any]:
        """Apply edits and save."""
        session = get_current_session()
        print(f"[commit_edits] Called with args: {args}")
        if not session:
            return {"content": [{"type": "text", "text": '{"error": "No active session"}'}]}

        print(f"[commit_edits] Session output_path: {session.output_path}")
        print(f"[commit_edits] Pending edits: {len(session.pending_edits)}")

        if not session.doc:
            return {"content": [{"type": "text", "text": '{"error": "No PDF loaded."}'}]}

        output_path = args.get("output_path") or session.output_path
        if not output_path:
            output_path = session.pdf_path.replace('.pdf', '_filled.pdf')

        print(f"[commit_edits] Saving to: {output_path}")

        applied = []
        errors = []

        for field_id, value in session.pending_edits.items():
            field = next((f for f in session.fields if f.field_id == field_id), None)
            if not field:
                errors.append(f"Field not found: {field_id}")
                continue

            try:
                page = session.doc[field.page]
                for widget in page.widgets():
                    widget_field_id = f"page{field.page}_{widget.field_name}"
                    if widget_field_id == field_id:
                        if field.field_type == FieldType.CHECKBOX:
                            widget.field_value = bool(value)
                        else:
                            str_value = str(value)
                            if str_value:
                                widget.field_value = str_value
                            else:
                                # PyMuPDF bug: empty strings don't persist after save
                                # Use a single space as workaround for "clearing" fields
                                print(f"[commit_edits] Clearing field {field_id} (was: {widget.field_value})")
                                widget.field_value = " "
                        widget.update()
                        applied.append({"field_id": field_id, "value": value})
                        session.applied_edits[field_id] = value
                        print(f"[commit_edits] Applied: {field_id} = {value}")
                        break
            except Exception as e:
                errors.append(f"Failed to apply {field_id}: {str(e)}")
                print(f"[commit_edits] Error: {e}")

        # Save
        try:
            session.doc.save(output_path)
            print(f"[commit_edits] Saved successfully to: {output_path}")

            # Store the filled PDF bytes for multi-turn
            with open(output_path, 'rb') as f:
                session.current_pdf_bytes = f.read()

            # Verify file was created
            import os
            if os.path.exists(output_path):
                file_size = os.path.getsize(output_path)
                print(f"[commit_edits] File verified: {file_size} bytes")
            else:
                print(f"[commit_edits] WARNING: File not found after save!")
                errors.append("File not created after save")
        except Exception as e:
            print(f"[commit_edits] Save error: {e}")
            errors.append(f"Save failed: {str(e)}")

        session.pending_edits.clear()

        result = {
            "success": len(errors) == 0,
            "applied": applied,
            "applied_count": len(applied),
            "total_fields_filled": len(session.applied_edits),
            "errors": errors,
            "output_path": output_path
        }
        print(f"[commit_edits] Result: {result}")
        return {"content": [{"type": "text", "text": json.dumps(result, indent=2)}]}

    # Create the list of tools
    FORM_TOOLS = [
        tool_load_pdf,
        tool_list_all_fields,
        tool_search_fields,
        tool_get_field_details,
        tool_set_field,
        tool_get_pending_edits,
        tool_commit_edits,
    ]

    # Registry mapping tool name -> async function (for Bedrock dispatch)
    TOOL_REGISTRY: dict[str, Any] = {
        "load_pdf": tool_load_pdf,
        "list_all_fields": tool_list_all_fields,
        "search_fields": tool_search_fields,
        "get_field_details": tool_get_field_details,
        "set_field": tool_set_field,
        "get_pending_edits": tool_get_pending_edits,
        "commit_edits": tool_commit_edits,
    }
else:
    FORM_TOOLS = []
    TOOL_REGISTRY = {}


# ============================================================================
# Bedrock Configuration & Tool Specs
# ============================================================================

BEDROCK_MODEL_ID = os.environ.get(
    "BEDROCK_MODEL_ID", "us.anthropic.claude-3-5-sonnet-20241022-v2:0"
)
AWS_REGION = os.environ.get("AWS_REGION", "us-east-1")


def get_bedrock_client():
    """Create a Bedrock runtime client using the current AWS credential chain."""
    return boto3.client("bedrock-runtime", region_name=AWS_REGION)


# Tool specs for the Bedrock converse API (toolConfig.tools)
BEDROCK_TOOL_SPECS = [
    {
        "toolSpec": {
            "name": "load_pdf",
            "description": "Load a PDF file for form filling and detect its form fields.",
            "inputSchema": {
                "json": {
                    "type": "object",
                    "properties": {
                        "pdf_path": {
                            "type": "string",
                            "description": "Absolute path to the PDF file",
                        }
                    },
                    "required": ["pdf_path"],
                }
            },
        }
    },
    {
        "toolSpec": {
            "name": "list_all_fields",
            "description": "List all form fields detected in the loaded PDF, including their current values.",
            "inputSchema": {
                "json": {
                    "type": "object",
                    "properties": {},
                }
            },
        }
    },
    {
        "toolSpec": {
            "name": "search_fields",
            "description": "Search for form fields whose label or context matches a query string.",
            "inputSchema": {
                "json": {
                    "type": "object",
                    "properties": {
                        "query": {
                            "type": "string",
                            "description": "Search term to match against field labels",
                        }
                    },
                    "required": ["query"],
                }
            },
        }
    },
    {
        "toolSpec": {
            "name": "get_field_details",
            "description": "Get detailed information about a specific form field.",
            "inputSchema": {
                "json": {
                    "type": "object",
                    "properties": {
                        "field_id": {
                            "type": "string",
                            "description": "The field_id to look up",
                        }
                    },
                    "required": ["field_id"],
                }
            },
        }
    },
    {
        "toolSpec": {
            "name": "set_field",
            "description": "Stage a value for a form field (call commit_edits to persist).",
            "inputSchema": {
                "json": {
                    "type": "object",
                    "properties": {
                        "field_id": {
                            "type": "string",
                            "description": "The field_id to set",
                        },
                        "value": {
                            "type": "string",
                            "description": "Value to set. Use 'true'/'false' for checkboxes.",
                        },
                    },
                    "required": ["field_id", "value"],
                }
            },
        }
    },
    {
        "toolSpec": {
            "name": "get_pending_edits",
            "description": "Review all staged (uncommitted) edits before applying them.",
            "inputSchema": {
                "json": {
                    "type": "object",
                    "properties": {},
                }
            },
        }
    },
    {
        "toolSpec": {
            "name": "commit_edits",
            "description": "Apply all staged edits and save the filled PDF to disk.",
            "inputSchema": {
                "json": {
                    "type": "object",
                    "properties": {
                        "output_path": {
                            "type": "string",
                            "description": "Path where the filled PDF should be saved (optional)",
                        }
                    },
                }
            },
        }
    },
]


async def _execute_tool(name: str, args: dict) -> str:
    """
    Execute a registered tool by name and return its result as a JSON string.

    The tool functions return MCP-style dicts:
        {"content": [{"type": "text", "text": "<json>"}]}
    This helper unwraps that format so the text can be fed back to Bedrock.
    """
    fn = TOOL_REGISTRY.get(name)
    if fn is None:
        return json.dumps({"error": f"Unknown tool: {name}"})

    try:
        result = await fn(args)
    except Exception as exc:
        print(f"[Tool:{name}] Error: {exc}")
        return json.dumps({"error": str(exc)})

    # Unwrap MCP-style response
    if isinstance(result, dict) and "content" in result:
        content_list = result["content"]
        if content_list and content_list[0].get("type") == "text":
            return content_list[0]["text"]
        return json.dumps(result)

    if isinstance(result, str):
        return result

    return json.dumps(result)


# ============================================================================
# Agent Configuration
# ============================================================================

SYSTEM_PROMPT = """You are a form-filling agent. Your job is to fill out PDF forms based on user instructions.

## Available Tools:
- load_pdf: Load a PDF file
- list_all_fields: See all form fields (includes current values if already filled)
- search_fields: Find fields matching a query
- get_field_details: Get details about a specific field
- set_field: Stage a value for a field
- get_pending_edits: Review staged edits
- commit_edits: Apply all edits and save

## Workflow:
1. Call load_pdf with the PDF path
2. Call list_all_fields to see all fields (and their current values if this is a continuation)
3. For each value to fill or update:
   a. Search for the matching field if needed
   b. Call set_field to stage the edit
4. Call get_pending_edits to review
5. Call commit_edits with the output path to save

## IMPORTANT - Parallel Tool Use:
For maximum efficiency, when you need to set multiple fields, call set_field for ALL of them simultaneously in parallel rather than one at a time. This dramatically speeds up form filling.

Example: If filling name, email, and phone, make 3 parallel set_field calls at once, not 3 sequential calls.

## Multi-Turn Editing:
When continuing from a previous session:
- The PDF path provided is the ALREADY FILLED form from the previous turn
- Fields will show their current_value from previous edits
- Only modify the specific fields the user mentions
- Don't re-fill fields that were already correctly filled unless asked

## Rules:
- For dropdowns, use exact option values
- For checkboxes, use "true" or "false"
- Always review with get_pending_edits before committing
- ALWAYS use parallel tool calls when setting multiple fields
- When continuing, preserve existing values unless explicitly asked to change them
"""

CONTINUATION_SYSTEM_PROMPT = """You are a form-filling agent continuing a multi-turn conversation.

## Context:
- The user has ALREADY filled out this form in a previous turn
- The PDF you're loading contains the PREVIOUSLY FILLED values
- You should ONLY modify the fields the user specifically asks about
- All other fields should remain unchanged

## Available Tools:
- load_pdf: Load the already-filled PDF
- list_all_fields: See all fields WITH their current values
- search_fields: Find fields matching a query
- get_field_details: Get details about a specific field (shows current value)
- set_field: Stage a new value for a field
- get_pending_edits: Review staged edits
- commit_edits: Apply changes and save

## Workflow for Continuation:
1. Load the PDF (it already has previous values)
2. List fields to see what's currently filled
3. ONLY set_field for the specific fields the user wants to change
4. Review and commit

## CRITICAL:
- Do NOT re-set fields that the user didn't ask to change
- The form already has values - you're making INCREMENTAL updates
- Only modify what the user explicitly requests
"""


def _create_agent_options(session, output_path=None, is_continuation=False, resume_session_id=None):
    """Kept for API compatibility – not used with Bedrock."""
    return None


def _serialize_message(message) -> dict:
    """Convert an agent message to a JSON-serializable dict with user-friendly info."""
    msg_dict = {"type": "unknown"}

    # Check message type
    if AssistantMessage and isinstance(message, AssistantMessage):
        msg_dict["type"] = "assistant"
        texts = []
        tool_calls = []

        for block in message.content:
            if TextBlock and isinstance(block, TextBlock):
                texts.append(block.text)
            elif ToolUseBlock and isinstance(block, ToolUseBlock):
                tool_name = getattr(block, "name", "unknown")
                tool_input = getattr(block, "input", {})

                # Create user-friendly description based on tool
                friendly_desc = _get_friendly_tool_description(tool_name, tool_input)

                tool_calls.append({
                    "name": tool_name,
                    "input": tool_input if isinstance(tool_input, dict) else str(tool_input)[:200],
                    "friendly": friendly_desc
                })

        if texts:
            msg_dict["text"] = " ".join(texts)
        if tool_calls:
            msg_dict["tool_calls"] = tool_calls
            msg_dict["type"] = "tool_use"
            # Add combined friendly message for multiple parallel calls
            friendly_msgs = [tc["friendly"] for tc in tool_calls if tc.get("friendly")]
            if friendly_msgs:
                msg_dict["friendly"] = friendly_msgs

    elif UserMessage and isinstance(message, UserMessage):
        msg_dict["type"] = "user"
        # Try to parse tool results for user-friendly display
        if hasattr(message, "content"):
            content = message.content
            msg_dict["content"] = str(content)[:500]
            # Check if this is a tool result with useful info
            friendly = _parse_tool_result_friendly(content)
            if friendly:
                msg_dict["friendly"] = friendly

    elif SystemMessage and isinstance(message, SystemMessage):
        msg_dict["type"] = "system"
        if hasattr(message, "content"):
            msg_dict["content"] = str(message.content)[:500]
    elif hasattr(message, "type"):
        msg_dict["type"] = str(message.type)

    # Extract common attributes
    for attr in ["text", "name", "result"]:
        if attr not in msg_dict and hasattr(message, attr):
            val = getattr(message, attr)
            if isinstance(val, str):
                msg_dict[attr] = val[:500]
            elif val is not None:
                msg_dict[attr] = str(val)[:500]

    return msg_dict


def _get_friendly_tool_description(tool_name: str, tool_input: dict) -> str:
    """Convert a tool call into a user-friendly description."""
    if not isinstance(tool_input, dict):
        return None

    if tool_name == "mcp__forms__load_pdf" or tool_name == "load_pdf":
        return "Loading PDF document..."

    elif tool_name == "mcp__forms__list_all_fields" or tool_name == "list_all_fields":
        return "Scanning form fields..."

    elif tool_name == "mcp__forms__search_fields" or tool_name == "search_fields":
        query = tool_input.get("query", "")
        return f"Searching for '{query}' fields..."

    elif tool_name == "mcp__forms__get_field_details" or tool_name == "get_field_details":
        field_id = tool_input.get("field_id", "")
        return f"Checking field details..."

    elif tool_name == "mcp__forms__set_field" or tool_name == "set_field":
        field_id = tool_input.get("field_id", "")
        value = tool_input.get("value", "")

        # Try to get a friendly field name from session
        field_label = _get_field_label(field_id)

        # Make value preview shorter for display
        value_preview = str(value)[:25] + "..." if len(str(value)) > 25 else str(value)

        if field_label:
            return f"**{field_label}**: '{value_preview}'"
        else:
            return f"Setting field to '{value_preview}'"

    elif tool_name == "mcp__forms__get_pending_edits" or tool_name == "get_pending_edits":
        return "Reviewing changes..."

    elif tool_name == "mcp__forms__commit_edits" or tool_name == "commit_edits":
        return "Saving filled form..."

    return None


def _get_field_label(field_id: str) -> str:
    """Get a user-friendly label for a field from the session."""
    session = get_current_session()
    if not session or not session.fields:
        return None

    field = next((f for f in session.fields if f.field_id == field_id), None)
    if not field:
        return None

    # Use the LLM-generated friendly label first (cleanest option)
    if field.friendly_label:
        return field.friendly_label

    # Fallback: format the native field name
    if field.native_field_name:
        return _format_field_name(field.native_field_name)

    # Last resort: extract from field_id (format: page0_fieldname)
    if "_" in field_id:
        raw_name = field_id.split("_", 1)[1]
        return _format_field_name(raw_name)

    return None


def _format_field_name(name: str) -> str:
    """Convert a raw field name into a user-friendly label."""
    if not name:
        return None

    # Common patterns in PDF form field names
    # e.g., "topmostSubform[0].Page1[0].LastName[0]" -> "Last Name"
    # e.g., "Text1" -> "Text 1"
    # e.g., "claimant_last_name" -> "Claimant Last Name"

    # Extract the last meaningful part if it's a path
    if "." in name:
        name = name.split(".")[-1]

    # Remove array indices like [0]
    name = re.sub(r'\[\d+\]', '', name)

    # Remove common prefixes
    prefixes_to_remove = ['txt', 'fld', 'field', 'text', 'chk', 'checkbox', 'radio', 'rb', 'cb']
    name_lower = name.lower()
    for prefix in prefixes_to_remove:
        if name_lower.startswith(prefix) and len(name) > len(prefix):
            # Check if next char is uppercase or digit (indicating it's a prefix)
            rest = name[len(prefix):]
            if rest[0].isupper() or rest[0].isdigit() or rest[0] == '_':
                name = rest
                break

    # Convert camelCase or PascalCase to spaces
    name = re.sub(r'([a-z])([A-Z])', r'\1 \2', name)

    # Convert underscores to spaces
    name = name.replace('_', ' ')

    # Clean up multiple spaces and strip
    name = ' '.join(name.split())

    # Title case
    name = name.title()

    # Limit length
    if len(name) > 30:
        name = name[:30].rsplit(' ', 1)[0]

    return name if name else None


def _parse_tool_result_friendly(content) -> str:
    """Try to extract user-friendly info from tool results."""
    try:
        # Content might be a list of blocks
        if isinstance(content, list):
            for item in content:
                if hasattr(item, "content"):
                    text = item.content
                    if isinstance(text, str):
                        data = json.loads(text)
                        return _format_tool_result(data)
        elif isinstance(content, str):
            data = json.loads(content)
            return _format_tool_result(data)
    except:
        pass
    return None


def _format_tool_result(data: dict) -> str:
    """Format tool result data into user-friendly text."""
    if not isinstance(data, dict):
        return None

    # PDF loaded
    if "field_count" in data and "success" in data:
        count = data.get("field_count", 0)
        return f"Found {count} form fields"

    # Field set
    if "field_id" in data and "value" in data and "pending_count" in data:
        value = str(data.get("value", ""))[:30]
        pending = data.get("pending_count", 0)
        return f"Queued: '{value}' ({pending} changes pending)"

    # Edits committed
    if "applied_count" in data:
        count = data.get("applied_count", 0)
        total = data.get("total_fields_filled", count)
        if total > count:
            return f"Applied {count} changes ({total} total fields filled)"
        return f"Applied {count} field changes"

    # Pending edits review
    if "pending_edits" in data:
        edits = data.get("pending_edits", [])
        if edits:
            return f"Ready to apply {len(edits)} changes"

    return None


# ============================================================================
# Main Agent Functions  (Bedrock boto3 implementation)
# ============================================================================

_MAX_AGENT_TURNS = 20  # Safety limit on agentic loop iterations


async def run_agent_stream(
    pdf_path: str,
    instructions: str,
    output_path: str | None = None,
    is_continuation: bool = False,
    previous_edits: dict[str, Any] | None = None,
    resume_session_id: str | None = None,   # kept for API compat, not used with Bedrock
    user_session_id: str | None = None,
    original_pdf_bytes: bytes | None = None,
    context_files: list | None = None,
    anthropic_api_key: str | None = None,   # kept for API compat, not used with Bedrock
):
    """
    Run the form-filling agent via AWS Bedrock and yield streaming events.

    Authentication uses the standard AWS credential chain (AWS CLI profile,
    AWS_ACCESS_KEY_ID / AWS_SECRET_ACCESS_KEY env vars, or IAM role).

    Args:
        pdf_path: Path to the PDF file (use the filled PDF for continuations)
        instructions: User's natural-language instructions for this turn
        output_path: Where to save the filled PDF
        is_continuation: True for follow-up messages in a multi-turn conversation
        previous_edits: {field_id: value} dict from previous turns (session context)
        resume_session_id: Unused with Bedrock (kept for signature compatibility)
        user_session_id: Unique ID for this user's form-filling session
        original_pdf_bytes: Original (unfilled) PDF bytes – stored on first turn only
        context_files: Parsed reference documents {filename, content, was_parsed}
        anthropic_api_key: Unused with Bedrock (kept for signature compatibility)

    Yields:
        dict: Streaming events consumed by the FastAPI SSE endpoint
    """
    print(
        f"[Agent Stream] Starting with pdf_path={pdf_path}, "
        f"is_continuation={is_continuation}, user_session_id={user_session_id}"
    )

    pdf_path = str(Path(pdf_path).resolve())
    if output_path:
        output_path = str(Path(output_path).resolve())

    # ── Session setup ──────────────────────────────────────────────────────
    session = _session_manager.get_or_create_session(user_session_id)
    set_current_session(session)
    session.output_path = output_path
    session.is_continuation = is_continuation

    if is_continuation:
        session.soft_reset()
        if previous_edits:
            session.applied_edits = dict(previous_edits)
    else:
        session.reset()
        if original_pdf_bytes:
            session.original_pdf_bytes = original_pdf_bytes

    if context_files:
        session.context_files = context_files

    # ── Build context section (first turn only) ────────────────────────────
    context_section = ""
    if not is_continuation:
        all_context_files = session.context_files or []
        if all_context_files:
            context_parts = []
            for cf in all_context_files:
                filename = cf.get("filename", "unknown") if isinstance(cf, dict) else getattr(cf, "filename", "unknown")
                content = cf.get("content", "") if isinstance(cf, dict) else getattr(cf, "content", "")
                context_parts.append(f"### {filename}\n{content}")
            context_section = (
                "\n## Reference Documents\n"
                "The user has provided the following documents as context for filling out the "
                "form. Use information from these documents to fill the form fields accurately.\n\n"
                + "\n".join(context_parts)
                + "\n\n---\n"
            )

    # ── Build initial user prompt ─────────────────────────────────────────
    if is_continuation:
        edits_summary = ""
        if previous_edits:
            edits_list = [f"  - {k}: {v}" for k, v in list(previous_edits.items())[:10]]
            if len(previous_edits) > 10:
                edits_list.append(f"  ... and {len(previous_edits) - 10} more fields")
            edits_summary = "\n".join(edits_list)
        prompt = (
            f"This is a CONTINUATION of a form-filling session.\n\n"
            f"PDF Path (already filled): {pdf_path}\n"
            f"Output Path: {output_path or pdf_path}\n\n"
            f"Previous fields that were filled:\n"
            f"{edits_summary if edits_summary else '(see current values in list_all_fields)'}\n\n"
            f"User's NEW request: {instructions}\n\n"
            f"IMPORTANT: The PDF already contains values from the previous turn.\n"
            f"Load it, check what's already filled, then ONLY change the specific fields "
            f"the user is asking about. Do NOT re-fill fields unless explicitly asked."
        )
    else:
        prompt = (
            f"Please fill out this PDF form:\n"
            f"{context_section}\n"
            f"PDF Path: {pdf_path}\n"
            f"Output Path: {output_path or pdf_path.replace('.pdf', '_filled.pdf')}\n\n"
            f"Instructions: {instructions}\n\n"
            f"Start by loading the PDF, then list the fields, fill them according to the "
            f"instructions, and commit the edits."
        )

    print(f"[Prompt Size] {len(prompt)} chars (~{len(prompt)//4} tokens)")

    # ── Bedrock agentic loop ──────────────────────────────────────────────
    yield {"type": "status", "message": "Connecting to AWS Bedrock..."}

    system_prompt = CONTINUATION_SYSTEM_PROMPT if is_continuation else SYSTEM_PROMPT
    messages: list[dict] = [{"role": "user", "content": [{"text": prompt}]}]
    bedrock = get_bedrock_client()

    result_text = ""
    total_input_tokens = 0
    total_output_tokens = 0
    message_count = 0

    try:
        for turn in range(_MAX_AGENT_TURNS):
            yield {"type": "status", "message": f"Thinking… (step {turn + 1})"}

            # ── Call Bedrock converse_stream in a thread ─────────────────
            def _call_bedrock(msgs=messages):
                return bedrock.converse_stream(
                    modelId=BEDROCK_MODEL_ID,
                    system=[{"text": system_prompt}],
                    messages=msgs,
                    toolConfig={
                        "tools": BEDROCK_TOOL_SPECS,
                        "toolChoice": {"auto": {}},
                    },
                    inferenceConfig={"maxTokens": 4096},
                )

            response = await asyncio.to_thread(_call_bedrock)

            # ── Collect raw stream events in a thread ────────────────────
            raw_events: list[dict] = []

            def _collect(stream=response.get("stream")):
                for ev in stream:
                    raw_events.append(ev)

            await asyncio.to_thread(_collect)

            # ── Parse events ─────────────────────────────────────────────
            current_text = ""
            tool_uses: list[dict] = []   # [{toolUseId, name, input_str, input}]
            active_block_type: str | None = None
            stop_reason: str | None = None
            usage: dict = {}

            for ev in raw_events:
                if "contentBlockStart" in ev:
                    start = ev["contentBlockStart"]["start"]
                    if "toolUse" in start:
                        active_block_type = "toolUse"
                        tool_uses.append({
                            "toolUseId": start["toolUse"]["toolUseId"],
                            "name": start["toolUse"]["name"],
                            "input_str": "",
                            "input": {},
                        })
                    else:
                        active_block_type = "text"

                elif "contentBlockDelta" in ev:
                    delta = ev["contentBlockDelta"]["delta"]
                    if "text" in delta:
                        current_text += delta["text"]
                    elif "toolUse" in delta and tool_uses:
                        tool_uses[-1]["input_str"] += delta["toolUse"].get("input", "")

                elif "contentBlockStop" in ev:
                    if active_block_type == "toolUse" and tool_uses:
                        raw_input = tool_uses[-1]["input_str"]
                        if raw_input:
                            try:
                                tool_uses[-1]["input"] = json.loads(raw_input)
                            except json.JSONDecodeError:
                                tool_uses[-1]["input"] = {}
                    active_block_type = None

                elif "messageStop" in ev:
                    stop_reason = ev["messageStop"]["stopReason"]

                elif "metadata" in ev:
                    usage = ev["metadata"].get("usage", {})

            # ── Update token counters ────────────────────────────────────
            turn_in = usage.get("inputTokens", 0)
            turn_out = usage.get("outputTokens", 0)
            total_input_tokens += turn_in
            total_output_tokens += turn_out
            message_count += 1
            print(
                f"[Token Usage] turn {turn + 1}: input={turn_in}, output={turn_out} "
                f"(stop_reason={stop_reason})"
            )

            # ── Append assistant message to conversation history ──────────
            assistant_content: list[dict] = []
            if current_text:
                assistant_content.append({"text": current_text})
                result_text = current_text
            for tu in tool_uses:
                assistant_content.append({
                    "toolUse": {
                        "toolUseId": tu["toolUseId"],
                        "name": tu["name"],
                        "input": tu.get("input", {}),
                    }
                })
            messages.append({"role": "assistant", "content": assistant_content})

            # ── Yield events to the SSE caller ────────────────────────────
            if current_text:
                preview = current_text[:200].replace("\n", " ")
                print(f"[Agent] Assistant text: {preview}…")
                yield {"type": "assistant", "text": current_text}

            if tool_uses:
                tool_calls_data = []
                friendly: list[str] = []
                for tu in tool_uses:
                    desc = _get_friendly_tool_description(tu["name"], tu.get("input", {}))
                    tool_calls_data.append({
                        "name": tu["name"],
                        "input": tu.get("input", {}),
                        "friendly": desc,
                    })
                    if desc:
                        friendly.append(desc)
                    print(f"[Agent] Tool call: {tu['name']}({tu.get('input', {})})")
                yield {"type": "tool_use", "tool_calls": tool_calls_data, "friendly": friendly}

            # ── Stop if done ──────────────────────────────────────────────
            if stop_reason != "tool_use":
                break

            # ── Execute tools and append results ──────────────────────────
            tool_results_content: list[dict] = []
            for tu in tool_uses:
                result_str = await _execute_tool(tu["name"], tu.get("input", {}))
                print(f"[Agent] Tool result ({tu['name']}): {result_str[:200]}")
                tool_results_content.append({
                    "toolResult": {
                        "toolUseId": tu["toolUseId"],
                        "content": [{"text": result_str}],
                    }
                })
            messages.append({"role": "user", "content": tool_results_content})

        else:
            print(f"[Agent Stream] Reached max turns ({_MAX_AGENT_TURNS})")

    except Exception as exc:
        print(f"[Agent Stream] Error: {exc}")
        import traceback
        traceback.print_exc()
        yield {"type": "error", "error": f"Agent error: {str(exc)}"}
        return

    # ── Persist session ───────────────────────────────────────────────────
    _session_manager.save_session(session)

    turn_type = "CONTINUATION" if is_continuation else "NEW SESSION"
    print(
        f"[Token Usage Summary] {turn_type} complete: "
        f"total_input={total_input_tokens}, total_output={total_output_tokens}"
    )

    yield {
        "type": "complete",
        "success": True,
        "result": result_text,
        "message_count": message_count,
        "applied_count": len(session.applied_edits),
        "applied_edits": dict(session.applied_edits),
        "session_id": None,          # No SDK session ID with Bedrock
        "user_session_id": session.session_id,
        "token_usage": {
            "turn_input_tokens": total_input_tokens,
            "turn_output_tokens": total_output_tokens,
            "total_input_tokens": total_input_tokens,
            "total_output_tokens": total_output_tokens,
        },
    }


async def run_agent(
    pdf_path: str,
    instructions: str,
    output_path: str | None = None,
    is_continuation: bool = False,
    previous_edits: dict[str, Any] | None = None,
    user_session_id: str | None = None,
    anthropic_api_key: str | None = None,  # kept for API compat
) -> dict:
    """
    Convenience wrapper: run the agent and return the final summary dict.

    Delegates to run_agent_stream and collects the 'complete' event.
    """
    result: dict = {}
    async for event in run_agent_stream(
        pdf_path=pdf_path,
        instructions=instructions,
        output_path=output_path,
        is_continuation=is_continuation,
        previous_edits=previous_edits,
        user_session_id=user_session_id,
        anthropic_api_key=anthropic_api_key,
    ):
        if event.get("type") == "complete":
            result = event
        elif event.get("type") == "error":
            raise RuntimeError(event.get("error", "Agent error"))
    return result


# ============================================================================
# Testing
# ============================================================================

if __name__ == "__main__":
    print("Bedrock Form-Filling Agent")
    print("=" * 50)

    if len(sys.argv) < 3:
        print("Usage: python agent.py <pdf_path> <instructions>")
        print('\nExample: python agent.py form.pdf "name: John Doe, email: john@example.com"')
        sys.exit(1)

    pdf_path_arg = sys.argv[1]
    instructions_arg = sys.argv[2]

    print(f"PDF: {pdf_path_arg}")
    print(f"Instructions: {instructions_arg}")
    print(f"Model: {BEDROCK_MODEL_ID}")
    print("=" * 50)

    result_dict = asyncio.run(run_agent(pdf_path_arg, instructions_arg))

    print("\n" + "=" * 50)
    print("Result:")
    print(result_dict.get("result", "No result"))
    print(f"Fields applied: {result_dict.get('applied_count', 0)}")
