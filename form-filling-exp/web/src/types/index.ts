// Form field types
export interface FormField {
  field_id: string;
  field_type: 'text' | 'checkbox' | 'dropdown' | 'radio';
  page: number;
  label_context: string;
  friendly_label?: string | null;
  current_value?: string | null;
  options?: string[] | null;
}

// ── Form Catalog Types ─────────────────────────────────────────────────────

export interface CatalogFormSection {
  key: string;
  label: string;
  instruction: string;
  optional: boolean;
  select_one: boolean;
  field_count: number;
}

export interface CatalogForm {
  key: string;
  title: { en: string; fr: string };
  pdf: { en: string; fr: string };
  meta: { version: string; effective_year: number; source_url: string };
  sections: CatalogFormSection[];
  total_fields: number;
}

// Field structure returned by GET /forms/{key}/fields
export interface FieldDef {
  label: { en?: string; fr?: string };
  type: string;
  required: boolean;
  auto?: boolean;
}

export interface FieldSectionDef {
  label: string;
  instruction: string;
  optional: boolean;
  select_one: boolean;
  fields?: Record<string, FieldDef>;
  options?: Record<string, { label: { en?: string; fr?: string }; fields: Record<string, FieldDef> }>;
}

export interface FormFieldsStructure {
  sections: Record<string, FieldSectionDef>;
}

export interface AnalyzeResponse {
  success: boolean;
  message: string;
  fields: FormField[];
  field_count: number;
}

// Agent activity log entry
export interface AgentLogEntry {
  id: string;
  type: 'thinking' | 'tool_call' | 'tool_result' | 'status' | 'complete' | 'error';
  timestamp: Date;
  content: string;
  details?: string;
  toolName?: string;
  toolInput?: Record<string, unknown>;
}

// Chat message types
export interface ChatMessage {
  id: string;
  role: 'user' | 'assistant' | 'system';
  content: string;
  timestamp: Date;
  status?: 'pending' | 'streaming' | 'complete' | 'error';
  toolCalls?: ToolCall[];
  agentLog?: AgentLogEntry[];
}

export interface ToolCall {
  name: string;
  input: Record<string, unknown>;
  friendly?: string;
}

// Streaming event types from agent
export interface StreamEvent {
  type: 'init' | 'status' | 'tool_use' | 'user' | 'assistant' | 'complete' | 'pdf_ready' | 'error' | 'group_progress';
  message?: string;
  error?: string;
  text?: string;
  friendly?: string[];
  tool_calls?: ToolCall[];
  applied_count?: number;
  applied_edits?: Record<string, unknown>;  // All edits applied so far (for multi-turn tracking)
  session_id?: string;  // Agent session ID for resuming conversations
  user_session_id?: string;  // User's form-filling session ID (for concurrent user support)
  pdf_bytes?: string;
  // Group-by-group progress
  group_mode?: boolean;
  group_progress?: GroupProgress | null;
  // group_progress event fields
  current_group_index?: number;
  total_groups?: number;
  current_group_key?: string | null;
  current_group_title?: string | null;
  has_condition?: boolean;
  all_complete?: boolean;
  completed_groups?: string[];
  skipped_groups?: string[];
}

// Group-by-group progress tracking
export interface GroupProgress {
  current_group_index: number;
  total_groups: number;
  completed_groups: string[];
  skipped_groups: string[];
  all_complete: boolean;
}

// Session state
export interface Session {
  id: string;
  originalPdf: File | null;
  filledPdfBytes: Uint8Array | null;
  fields: FormField[];
  messages: ChatMessage[];
  isProcessing: boolean;
}

// PDF display mode
export type PdfDisplayMode = 'original' | 'filled';
