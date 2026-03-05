'use client';

import { useState, useRef, useEffect } from 'react';
import { ChatMessage as ChatMessageType, CatalogForm } from '@/types';
import { GroupProgress } from '@/types';
import ChatMessage from './ChatMessage';
import ContextFilesUpload, { ContextFile, ParseProgress } from './ContextFilesUpload';

interface ChatPanelProps {
  messages: ChatMessageType[];
  onSendMessage: (message: string) => void;
  isProcessing: boolean;
  disabled?: boolean;
  statusMessage?: string;
  contextFiles?: ContextFile[];
  onContextFilesChange?: (files: ContextFile[]) => void;
  onParseFiles?: (files: File[], parseMode: 'cost_effective' | 'agentic_plus') => Promise<void>;
  isUploadingContext?: boolean;
  parseProgress?: ParseProgress | null;
  suggestedActions?: string[];
  onSuggestedAction?: (action: string) => void;
  groupProgress?: GroupProgress | null;
  selectedForm?: CatalogForm | null;
  selectedLang?: string;
  onStartFilling?: () => void;
  onBackToCatalog?: () => void;
}

export default function ChatPanel({
  messages,
  onSendMessage,
  isProcessing,
  disabled,
  statusMessage,
  contextFiles = [],
  onContextFilesChange,
  onParseFiles,
  isUploadingContext = false,
  parseProgress = null,
  suggestedActions = [],
  onSuggestedAction,
  groupProgress = null,
  selectedForm = null,
  selectedLang = 'en',
  onStartFilling,
  onBackToCatalog,
}: ChatPanelProps) {
  const [input, setInput] = useState('');
  const messagesEndRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);

  // Auto-scroll to bottom when new messages arrive
  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages]);

  // Focus input on mount
  useEffect(() => {
    if (!disabled) {
      inputRef.current?.focus();
    }
  }, [disabled]);

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (input.trim() && !isProcessing && !disabled) {
      onSendMessage(input.trim());
      setInput('');
    }
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      handleSubmit(e);
    }
  };

  return (
    <div className="flex flex-col h-full">
      {/* Header */}
      <div className="px-4 py-3 border-b border-border">
        <h2 className="text-sm font-semibold">Chat</h2>
        <p className="text-xs text-foreground-muted">
          Describe what to fill in natural language
        </p>

        {/* Group progress bar */}
        {groupProgress && groupProgress.total_groups > 0 && (
          <div className="mt-2">
            <div className="flex items-center justify-between text-xs text-foreground-muted mb-1">
              <span>
                {groupProgress.all_complete
                  ? 'All sections complete'
                  : `Section ${groupProgress.current_group_index + 1} of ${groupProgress.total_groups}`
                }
              </span>
              <span>
                {groupProgress.completed_groups.length} done
                {groupProgress.skipped_groups.length > 0 && `, ${groupProgress.skipped_groups.length} skipped`}
              </span>
            </div>
            <div className="w-full h-1.5 bg-background-tertiary rounded-full overflow-hidden">
              <div
                className="h-full bg-accent rounded-full transition-all duration-300"
                style={{
                  width: `${((groupProgress.completed_groups.length + groupProgress.skipped_groups.length) / groupProgress.total_groups) * 100}%`,
                }}
              />
            </div>
          </div>
        )}
      </div>

      {/* Messages */}
      <div className="flex-1 overflow-y-auto p-4 space-y-4">
        {messages.length === 0 && selectedForm ? (
          /* ── Form summary + sections shown after selecting a form ── */
          <div className="flex flex-col h-full overflow-y-auto">
            {/* Back button */}
            <div className="mb-3">
              <button
                onClick={onBackToCatalog}
                className="flex items-center gap-1.5 text-xs text-foreground-muted hover:text-foreground-secondary transition-colors"
              >
                <svg className="w-3.5 h-3.5" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M15 19l-7-7 7-7" />
                </svg>
                Back to forms
              </button>
            </div>

            {/* Form title */}
            <div className="text-center mb-4">
              <div className="w-12 h-12 rounded-full bg-accent/10 flex items-center justify-center mb-3 mx-auto">
                <svg className="w-6 h-6 text-accent" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M9 12h6m-6 4h6m2 5H7a2 2 0 01-2-2V5a2 2 0 012-2h5.586a1 1 0 01.707.293l5.414 5.414a1 1 0 01.293.707V19a2 2 0 01-2 2z" />
                </svg>
              </div>
              <h3 className="text-sm font-semibold text-foreground-secondary">
                {selectedLang === 'fr' ? selectedForm.title.fr : selectedForm.title.en}
              </h3>
              <p className="text-xs text-foreground-muted mt-0.5">
                {selectedLang === 'fr' ? 'FR' : 'EN'} &middot; Version {String(selectedForm.meta?.version || 'N/A')}
              </p>
            </div>

            {/* Intro */}
            <div className="rounded-lg bg-background-tertiary border border-border p-3 mb-4">
              <p className="text-xs text-foreground-secondary leading-relaxed">
                This form has <strong>{selectedForm.sections.length} sections</strong> with a total of{' '}
                <strong>{selectedForm.total_fields} fields</strong>. The system will guide you through
                each section step by step, explaining what information is needed.
              </p>
            </div>

            {/* Sections list */}
            <div className="space-y-1.5 mb-4">
              <h4 className="text-xs font-semibold text-foreground-muted uppercase tracking-wider mb-1">Sections</h4>
              {selectedForm.sections.map((sec, idx) => (
                <div
                  key={sec.key}
                  className="flex items-start gap-2.5 p-2.5 rounded-lg bg-background-secondary border border-border/50"
                >
                  <span className="flex-shrink-0 w-5 h-5 rounded-full bg-accent/10 text-accent text-xs font-semibold flex items-center justify-center">
                    {idx + 1}
                  </span>
                  <div className="min-w-0">
                    <div className="flex items-center gap-1.5">
                      <span className="text-xs font-medium text-foreground-secondary">{sec.label}</span>
                      {sec.optional && (
                        <span className="text-[10px] px-1 py-0 rounded bg-background-tertiary text-foreground-muted">optional</span>
                      )}
                      {sec.select_one && (
                        <span className="text-[10px] px-1 py-0 rounded bg-accent/10 text-accent">choose one</span>
                      )}
                    </div>
                    <p className="text-[11px] text-foreground-muted mt-0.5">
                      {sec.field_count} {sec.field_count === 1 ? 'field' : 'fields'}
                      {sec.instruction ? ` \u2014 ${sec.instruction.slice(0, 80)}${sec.instruction.length > 80 ? '...' : ''}` : ''}
                    </p>
                  </div>
                </div>
              ))}
            </div>

            {/* Context upload hint */}
            <div className="rounded-lg bg-accent/5 border border-accent/20 p-3 mb-4">
              <div className="flex gap-2">
                <svg className="w-4 h-4 text-accent flex-shrink-0 mt-0.5" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M13 16h-1v-4h-1m1-4h.01M21 12a9 9 0 11-18 0 9 9 0 0118 0z" />
                </svg>
                <p className="text-xs text-foreground-secondary leading-relaxed">
                  If you have any documents that could help fill this form &mdash; such as a <strong>lease agreement</strong>,{' '}
                  <strong>previous rent increase notice</strong>, or any other relevant paperwork &mdash; please upload them
                  using the <strong>Context Files</strong> section below. The system will use them to auto-fill as much
                  information as possible.
                </p>
              </div>
            </div>

            {/* Start filling button */}
            <button
              onClick={onStartFilling}
              disabled={isProcessing}
              className="w-full px-4 py-3 text-sm font-semibold rounded-xl bg-accent text-white hover:bg-accent-hover transition-colors disabled:opacity-50 disabled:cursor-not-allowed flex items-center justify-center gap-2"
            >
              <svg className="w-4 h-4" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M14.752 11.168l-3.197-2.132A1 1 0 0010 9.87v4.263a1 1 0 001.555.832l3.197-2.132a1 1 0 000-1.664z" />
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M21 12a9 9 0 11-18 0 9 9 0 0118 0z" />
              </svg>
              Start Filling
            </button>
          </div>
        ) : messages.length === 0 ? (
          <div className="flex flex-col items-center justify-center h-full text-center px-4">
            <div className="w-12 h-12 rounded-full bg-accent/10 flex items-center justify-center mb-4">
              <svg className="w-6 h-6 text-accent" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M8 12h.01M12 12h.01M16 12h.01M21 12c0 4.418-4.03 8-9 8a9.863 9.863 0 01-4.255-.949L3 20l1.395-3.72C3.512 15.042 3 13.574 3 12c0-4.418 4.03-8 9-8s9 3.582 9 8z" />
              </svg>
            </div>
            <h3 className="text-sm font-medium text-foreground-secondary mb-1">
              Start a conversation
            </h3>
            <p className="text-xs text-foreground-muted max-w-[200px]">
              Select a form from the left to get started
            </p>
          </div>
        ) : (
          <>
            {messages.map((msg) => (
              <ChatMessage key={msg.id} message={msg} />
            ))}
            <div ref={messagesEndRef} />
          </>
        )}

        {/* Status indicator — removed: agent log steps in the chat bubble already show live progress */}
      </div>

      {/* Context Files Upload */}
      {onContextFilesChange && onParseFiles && (
        <div className="px-4 py-3 border-t border-border">
          <ContextFilesUpload
            files={contextFiles}
            onFilesChange={onContextFilesChange}
            onParseFiles={onParseFiles}
            isUploading={isUploadingContext}
            parseProgress={parseProgress}
            disabled={(!selectedForm && disabled) || isProcessing}
          />
        </div>
      )}

      {/* Suggested Actions */}
      {suggestedActions.length > 0 && !isProcessing && (
        <div className="px-4 py-2 border-t border-border flex flex-wrap gap-2">
          {suggestedActions.map((action, idx) => (
            <button
              key={idx}
              onClick={() => onSuggestedAction?.(action)}
              disabled={disabled || isProcessing}
              className="px-4 py-2 text-xs font-medium rounded-full bg-accent/10 text-accent border border-accent/30 hover:bg-accent/20 hover:border-accent/50 transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
            >
              {action}
            </button>
          ))}
        </div>
      )}

      {/* Input */}
      <form onSubmit={handleSubmit} className="p-4 border-t border-border">
        <div className="relative">
          <textarea
            ref={inputRef}
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={handleKeyDown}
            placeholder={disabled ? 'Select a form first...' : 'Type your instructions...'}
            disabled={disabled || isProcessing}
            rows={3}
            className="w-full px-4 py-3 pr-12 rounded-xl bg-background-tertiary border border-border text-sm text-foreground placeholder:text-foreground-muted resize-none focus:outline-none focus:ring-2 focus:ring-accent/50 focus:border-accent disabled:opacity-50 disabled:cursor-not-allowed"
          />
          <button
            type="submit"
            disabled={!input.trim() || isProcessing || disabled}
            className="absolute right-3 bottom-3 p-2 rounded-lg bg-accent text-white hover:bg-accent-hover disabled:opacity-50 disabled:cursor-not-allowed transition-colors"
          >
            {isProcessing ? (
              <div className="w-4 h-4 border-2 border-white border-t-transparent rounded-full animate-spin" />
            ) : (
              <svg className="w-4 h-4" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M12 19l9 2-9-18-9 18 9-2zm0 0v-8" />
              </svg>
            )}
          </button>
        </div>
        <p className="mt-2 text-xs text-foreground-muted">
          Press Enter to send, Shift+Enter for new line
        </p>
      </form>
    </div>
  );
}
