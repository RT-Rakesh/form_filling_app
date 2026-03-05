'use client';

import { useState, useCallback, useEffect } from 'react';
import { ChatMessage, FormField, PdfDisplayMode, StreamEvent, AgentLogEntry, GroupProgress, CatalogForm, FormFieldsStructure } from '@/types';
import { streamAgentFill, hexToBytes, getSessionPdf, getSessionOriginalPdf, streamParseFiles, getSessionContextFiles, fetchFormPdf, fetchFormFields } from '@/lib/api';
import { ContextFile, ParseProgress } from '@/components/ContextFilesUpload';
import {
  createSession,
  createMessage,
  getSessionIdFromUrl,
  setSessionIdInUrl,
  saveSessionToStorage,
  loadSessionFromStorage,
} from '@/lib/session';
import LeftPanel, { LeftPanelView } from '@/components/LeftPanel';
import ChatPanel from '@/components/ChatPanel';
import ApiKeyGate, { clearStoredApiKeys } from '@/components/ApiKeyGate';

// Helper to generate unique IDs
const generateId = () => Math.random().toString(36).substring(2, 11);

export default function Home() {
  // API keys (LlamaCloud is optional; Anthropic key not needed with Bedrock)
  const [llamaApiKey, setLlamaApiKey] = useState<string | null>(null);

  const [sessionId, setSessionId] = useState<string>('');
  const [file, setFile] = useState<File | null>(null);
  const [fields, setFields] = useState<FormField[]>([]);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [originalPdfBytes, setOriginalPdfBytes] = useState<Uint8Array | null>(null);
  const [filledPdfBytes, setFilledPdfBytes] = useState<Uint8Array | null>(null);
  const [pdfDisplayMode, setPdfDisplayMode] = useState<PdfDisplayMode>('original');
  const [isAnalyzing, setIsAnalyzing] = useState(false);
  const [isProcessing, setIsProcessing] = useState(false);
  const [statusMessage, setStatusMessage] = useState('');
  const [appliedEdits, setAppliedEdits] = useState<Record<string, unknown> | null>(null);
  const [agentSessionId, setAgentSessionId] = useState<string | null>(null);
  const [userSessionId, setUserSessionId] = useState<string | null>(null);
  const [contextFiles, setContextFiles] = useState<ContextFile[]>([]);
  const [isUploadingContext, setIsUploadingContext] = useState(false);
  const [parseProgress, setParseProgress] = useState<ParseProgress | null>(null);
  const [suggestedActions, setSuggestedActions] = useState<string[]>([]);
  const [groupProgress, setGroupProgress] = useState<GroupProgress | null>(null);
  const [agentStarted, setAgentStarted] = useState(false);

  // ── Form catalog state ──
  const [leftPanelView, setLeftPanelView] = useState<LeftPanelView>('catalog');
  const [selectedForm, setSelectedForm] = useState<CatalogForm | null>(null);
  const [selectedLang, setSelectedLang] = useState<string>('en');
  const [formFieldsStructure, setFormFieldsStructure] = useState<FormFieldsStructure | null>(null);

  // Initialize session from URL or create new one
  useEffect(() => {
    const urlSessionId = getSessionIdFromUrl();

    if (urlSessionId) {
      const stored = loadSessionFromStorage(urlSessionId);
      if (stored) {
        setSessionId(urlSessionId);
        setFields(stored.fields || []);
        setMessages(stored.messages || []);

        if (stored.userSessionId) {
          setUserSessionId(stored.userSessionId);
          Promise.all([
            getSessionPdf(stored.userSessionId),
            getSessionOriginalPdf(stored.userSessionId),
            getSessionContextFiles(stored.userSessionId),
          ]).then(([filledBytes, originalBytes, contextFilesData]) => {
            if (filledBytes) {
              setFilledPdfBytes(filledBytes);
              setPdfDisplayMode('filled');
            }
            if (originalBytes) {
              setOriginalPdfBytes(originalBytes);
            }
            if (contextFilesData) {
              setContextFiles(contextFilesData.map(f => ({
                filename: f.filename,
                content: f.content,
                was_parsed: f.was_parsed,
              })));
            }
            // If we have PDF bytes, we were in the filling state
            if (filledBytes || originalBytes) {
              setLeftPanelView('filling');
              setAgentStarted(true);
            }
          });
        }
      } else {
        const session = createSession();
        setSessionId(session.id);
        setSessionIdInUrl(session.id);
      }
    } else {
      const session = createSession();
      setSessionId(session.id);
      setSessionIdInUrl(session.id);
    }
  }, []);

  // Save session to storage when it changes
  useEffect(() => {
    if (sessionId) {
      saveSessionToStorage(
        {
          id: sessionId,
          originalPdf: file,
          filledPdfBytes,
          fields,
          messages,
          isProcessing,
        },
        userSessionId
      );
    }
  }, [sessionId, fields, messages, file, filledPdfBytes, isProcessing, userSessionId]);

  // ── Form catalog handlers ──

  const handleSelectForm = useCallback(async (form: CatalogForm, lang: string) => {
    setSelectedForm(form);
    setSelectedLang(lang);
    setLeftPanelView('summary');
    setIsAnalyzing(true);

    try {
      // Fetch blank PDF and field structure in parallel
      const [pdfBytes, fieldsData] = await Promise.all([
        fetchFormPdf(form.key, lang),
        fetchFormFields(form.key),
      ]);
      setOriginalPdfBytes(pdfBytes);
      setFormFieldsStructure(fieldsData);
    } catch (error) {
      console.error('Error loading form:', error);
      setMessages((prev) => [
        ...prev,
        createMessage('system', `Error loading form: ${error instanceof Error ? error.message : 'Unknown error'}`),
      ]);
    } finally {
      setIsAnalyzing(false);
    }
  }, []);

  const handleBackToCatalog = useCallback(() => {
    setSelectedForm(null);
    setSelectedLang('en');
    setLeftPanelView('catalog');
    setOriginalPdfBytes(null);
    setFilledPdfBytes(null);
    setFormFieldsStructure(null);
    setMessages([]);
    setAppliedEdits(null);
    setAgentSessionId(null);
    setUserSessionId(null);
    setContextFiles([]);
    setAgentStarted(false);
    setGroupProgress(null);
    setFields([]);
    setFile(null);
    setPdfDisplayMode('original');
    setSuggestedActions([]);
  }, []);

  const handleStartFilling = useCallback(() => {
    setLeftPanelView('filling');
    // Add system message
    if (selectedForm) {
      const title = selectedLang === 'fr' ? selectedForm.title.fr : selectedForm.title.en;
      setMessages([
        createMessage('system', `Ready to fill: ${title}. The system will guide you through ${selectedForm.sections.length} sections.`),
      ]);
      // Auto-start: send the first message to kick off the agent
      setSuggestedActions(['Help me fill this form']);
    }
  }, [selectedForm, selectedLang]);

  // Handle parsing context files
  const handleParseFiles = useCallback(
    async (files: File[], parseMode: 'cost_effective' | 'agentic_plus') => {
      setIsUploadingContext(true);
      setParseProgress(null);

      let currentUserSessionId = userSessionId;
      if (!currentUserSessionId) {
        currentUserSessionId = generateId() + '-' + Date.now();
        setUserSessionId(currentUserSessionId);
      }

      try {
        const results: ContextFile[] = [];

        for await (const event of streamParseFiles(files, parseMode, llamaApiKey!, currentUserSessionId)) {
          if (event.type === 'progress' && event.current !== undefined && event.total !== undefined && event.filename && event.status) {
            setParseProgress({
              current: event.current,
              total: event.total,
              filename: event.filename,
              status: event.status,
              error: event.error,
            });
          }

          if (event.type === 'error' && event.error) {
            setMessages((prev) => [
              ...prev,
              createMessage('system', `Error: ${event.error}`),
            ]);
            return;
          }

          if (event.type === 'complete' && event.results) {
            for (const result of event.results) {
              if (result.content && !result.error) {
                results.push({
                  filename: result.filename,
                  content: result.content,
                  was_parsed: result.parsed,
                });
              }
            }
          }
        }

        setContextFiles((prev) => [...prev, ...results]);
      } catch (error) {
        console.error('Parse files error:', error);
        setMessages((prev) => [
          ...prev,
          createMessage('system', `Error parsing files: ${error instanceof Error ? error.message : 'Unknown error'}`),
        ]);
      } finally {
        setIsUploadingContext(false);
        setParseProgress(null);
      }
    },
    [userSessionId, llamaApiKey]
  );

  // Handle sending a chat message
  const handleSendMessage = useCallback(
    async (content: string) => {
      if (!selectedForm && !file) {
        setMessages((prev) => [
          ...prev,
          createMessage('system', 'Please select a form first'),
        ]);
        return;
      }

      // Add user message
      const userMessage = createMessage('user', content);
      setMessages((prev) => [...prev, userMessage]);

      // Create assistant message placeholder with empty agent log
      const assistantMessage: ChatMessage = {
        ...createMessage('assistant', '', 'streaming'),
        agentLog: [],
      };
      setMessages((prev) => [...prev, assistantMessage]);

      setIsProcessing(true);
      setStatusMessage('Starting agent...');
      setSuggestedActions([]);

      const isContinuation = agentStarted;

      let finalContent = '';
      let lastAssistantText = '';
      let appliedCount = 0;
      let newAppliedEdits: Record<string, unknown> | null = null;
      let newAgentSessionId: string | null = null;
      let newUserSessionId: string | null = null;
      let newFilledPdfBytes: Uint8Array | null = null;

      try {
        for await (const event of streamAgentFill({
          file: file || undefined,
          instructions: content,
          filledPdfBytes: isContinuation ? filledPdfBytes : null,
          isContinuation,
          previousEdits: appliedEdits,
          resumeSessionId: agentSessionId,
          userSessionId: userSessionId,
          formKey: selectedForm?.key || null,
          lang: selectedLang,
        })) {
          const logEntry = createLogEntry(event);

          setMessages((prev) =>
            prev.map((m) => {
              if (m.id !== assistantMessage.id) return m;

              const updatedLog = logEntry
                ? [...(m.agentLog || []), logEntry]
                : m.agentLog;

              if (logEntry) {
                setStatusMessage(logEntry.content);
              }

              return {
                ...m,
                agentLog: updatedLog,
              };
            })
          );

          if (event.type === 'assistant' && event.text) {
            lastAssistantText = event.text;
          }

          if (event.type === 'complete') {
            appliedCount = event.applied_count || 0;
            if (event.applied_edits) {
              newAppliedEdits = event.applied_edits;
            }
            if (event.session_id) {
              newAgentSessionId = event.session_id;
            }
            if (event.user_session_id) {
              newUserSessionId = event.user_session_id;
            }
            if (event.group_progress) {
              setGroupProgress(event.group_progress);
            }
            setAgentStarted(true);
            const totalEdits = newAppliedEdits ? Object.keys(newAppliedEdits).length : appliedCount;
            if (lastAssistantText) {
              finalContent = lastAssistantText;
            } else if (isContinuation) {
              finalContent = `Updated ${appliedCount} fields. Total: ${totalEdits} fields filled.`;
            } else {
              finalContent = `Successfully filled ${appliedCount} form fields.`;
            }
          }

          if (event.type === 'pdf_ready' && event.pdf_bytes) {
            const bytes = hexToBytes(event.pdf_bytes);
            newFilledPdfBytes = bytes;
            setFilledPdfBytes(bytes);
            setPdfDisplayMode('filled');
          }

          if (event.type === 'error') {
            if (!lastAssistantText) {
              finalContent = event.error || 'An error occurred';
            }
          }

          if (event.type === 'group_progress') {
            setGroupProgress({
              current_group_index: event.current_group_index ?? 0,
              total_groups: event.total_groups ?? 0,
              completed_groups: event.completed_groups ?? [],
              skipped_groups: event.skipped_groups ?? [],
              all_complete: event.all_complete ?? false,
            });
          }
        }

        if (newAppliedEdits) {
          setAppliedEdits(newAppliedEdits);
        }

        if (newAgentSessionId) {
          setAgentSessionId(newAgentSessionId);
        }

        if (newUserSessionId) {
          setUserSessionId(newUserSessionId);
          saveSessionToStorage(
            {
              id: sessionId,
              originalPdf: file,
              filledPdfBytes: newFilledPdfBytes || filledPdfBytes,
              fields,
              messages,
              isProcessing: false,
            },
            newUserSessionId
          );
        }

        setMessages((prev) =>
          prev.map((m) =>
            m.id === assistantMessage.id
              ? {
                  ...m,
                  status: 'complete',
                  content: finalContent || `Filled ${appliedCount} fields.`,
                }
              : m
          )
        );
      } catch (error) {
        console.error('Agent error:', error);
        const errorMessage = error instanceof Error ? error.message : 'Unknown error';

        setMessages((prev) =>
          prev.map((m) =>
            m.id === assistantMessage.id
              ? {
                  ...m,
                  status: 'error',
                  content: `Error: ${errorMessage}`,
                  agentLog: [
                    ...(m.agentLog || []),
                    {
                      id: generateId(),
                      type: 'error' as const,
                      timestamp: new Date(),
                      content: errorMessage,
                    },
                  ],
                }
              : m
          )
        );
      } finally {
        setIsProcessing(false);
        setStatusMessage('');
      }
    },
    [file, filledPdfBytes, appliedEdits, agentSessionId, userSessionId, sessionId, fields, messages, selectedForm, selectedLang, agentStarted]
  );

  // Handler for suggested action button clicks
  const handleSuggestedAction = useCallback(
    (action: string) => {
      setSuggestedActions([]);
      handleSendMessage(action);
    },
    [handleSendMessage]
  );

  // Handler for when API keys are validated / skipped
  const handleApiKeysValidated = useCallback((llama: string, _anthropic: string) => {
    setLlamaApiKey(llama || null);
  }, []);

  // Chat input disabled until filling starts; context upload allowed in summary
  const chatInputDisabled = leftPanelView !== 'filling';

  return (
    <ApiKeyGate onApiKeysValidated={handleApiKeysValidated}>
    <div className="h-screen flex flex-col bg-background">
      {/* Header */}
      <header className="flex-shrink-0 px-6 py-3 border-b border-border flex items-center justify-between">
        <div className="flex items-center gap-3">
          <div className="w-8 h-8 rounded-lg bg-accent/10 flex items-center justify-center">
            <svg className="w-5 h-5 text-accent" fill="none" viewBox="0 0 24 24" stroke="currentColor">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M9 12h6m-6 4h6m2 5H7a2 2 0 01-2-2V5a2 2 0 012-2h5.586a1 1 0 01.707.293l5.414 5.414a1 1 0 01.293.707V19a2 2 0 01-2 2z" />
            </svg>
          </div>
          <div>
            <h1 className="text-sm font-semibold">Form Filler</h1>
            <p className="text-xs text-foreground-muted">AI-powered PDF form completion</p>
          </div>
        </div>

        <div className="flex items-center gap-4">
          {sessionId && (
            <div className="text-xs text-foreground-muted">
              Session: {sessionId.slice(0, 8)}...
            </div>
          )}
          <a
            href="/docs"
            target="_blank"
            className="text-xs text-foreground-muted hover:text-accent transition-colors"
          >
            API Docs
          </a>
          <button
            onClick={() => {
              clearStoredApiKeys();
              setLlamaApiKey(null);
              window.location.reload();
            }}
            className="text-xs text-foreground-muted hover:text-error transition-colors"
            title="Sign out and clear API keys"
          >
            Sign Out
          </button>
        </div>
      </header>

      {/* Main content */}
      <main className="flex-1 flex overflow-hidden">
        {/* Left panel */}
        <div className="w-1/2 border-r border-border flex flex-col overflow-hidden">
          <LeftPanel
            view={leftPanelView}
            onSelectForm={handleSelectForm}
            selectedForm={selectedForm}
            selectedLang={selectedLang}
            onStartFilling={handleStartFilling}
            onBackToCatalog={handleBackToCatalog}
            file={file}
            originalPdfBytes={originalPdfBytes}
            filledPdfBytes={filledPdfBytes}
            pdfDisplayMode={pdfDisplayMode}
            onPdfDisplayModeChange={setPdfDisplayMode}
            formFieldsStructure={formFieldsStructure}
            appliedEdits={appliedEdits}
            isAnalyzing={isAnalyzing}
            isProcessing={isProcessing}
          />
        </div>

        {/* Right panel - Chat interface */}
        <div className="w-1/2 flex flex-col overflow-hidden">
          <ChatPanel
            messages={messages}
            onSendMessage={handleSendMessage}
            isProcessing={isProcessing}
            disabled={chatInputDisabled}
            statusMessage={statusMessage}
            contextFiles={contextFiles}
            onContextFilesChange={setContextFiles}
            onParseFiles={handleParseFiles}
            isUploadingContext={isUploadingContext}
            parseProgress={parseProgress}
            suggestedActions={suggestedActions}
            onSuggestedAction={handleSuggestedAction}
            groupProgress={groupProgress}
            selectedForm={selectedForm}
            selectedLang={selectedLang}
            onStartFilling={handleStartFilling}
            onBackToCatalog={handleBackToCatalog}
          />
        </div>
      </main>
    </div>
    </ApiKeyGate>
  );
}

// Create a log entry from a stream event
function createLogEntry(event: StreamEvent): AgentLogEntry | null {
  const id = generateId();
  const timestamp = new Date();

  switch (event.type) {
    case 'init':
      return {
        id,
        type: 'status',
        timestamp,
        content: event.message || 'Initializing agent...',
      };

    case 'status':
      return {
        id,
        type: 'status',
        timestamp,
        content: event.message || 'Processing...',
      };

    case 'assistant':
      if (event.text) {
        const preview = event.text.slice(0, 120) + (event.text.length > 120 ? '…' : '');
        return {
          id,
          type: 'thinking',
          timestamp,
          content: preview,
          details: event.text.length > 120 ? event.text : undefined,
        };
      }
      return null;

    case 'tool_use':
      if (event.friendly && event.friendly.length > 0) {
        // Clean up markdown formatting
        const cleanedActions = event.friendly.map((f) => f.replace(/\*\*/g, ''));

        if (event.friendly.length > 1) {
          return {
            id,
            type: 'tool_call',
            timestamp,
            content: `Filling ${event.friendly.length} fields`,
            details: cleanedActions.join('\n'),
          };
        } else {
          const full = cleanedActions[0];
          return {
            id,
            type: 'tool_call',
            timestamp,
            content: full.slice(0, 120) + (full.length > 120 ? '…' : ''),
            details: full.length > 120 ? full : undefined,
          };
        }
      }
      return null;

    case 'user':
      // Tool results - event.friendly is string[] from StreamEvent
      if (event.friendly && event.friendly.length > 0) {
        return {
          id,
          type: 'tool_result',
          timestamp,
          content: event.friendly.join(', '),
        };
      }
      return null;

    case 'complete':
      return {
        id,
        type: 'complete',
        timestamp,
        content: `Completed - filled ${event.applied_count || 0} fields`,
      };

    case 'error':
      return {
        id,
        type: 'error',
        timestamp,
        content: event.error || 'An error occurred',
      };

    case 'pdf_ready':
      return {
        id,
        type: 'complete',
        timestamp,
        content: 'Form filled successfully',
      };

    case 'group_progress': {
      const idx = event.current_group_index ?? 0;
      const total = event.total_groups ?? 0;
      const title = event.current_group_title;
      if (event.all_complete) {
        return {
          id,
          type: 'status',
          timestamp,
          content: `All ${total} sections complete`,
        };
      }
      return {
        id,
        type: 'status',
        timestamp,
        content: title ? `Section ${idx + 1}/${total}: ${title}` : `Section ${idx + 1}/${total}`,
      };
    }

    default:
      return null;
  }
}
