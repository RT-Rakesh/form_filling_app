'use client';

import { CatalogForm } from '@/types';

interface FormSummaryProps {
  form: CatalogForm;
  lang: string;
  onStart: () => void;
  onBack: () => void;
  disabled?: boolean;
}

export default function FormSummary({ form, lang, onStart, onBack, disabled }: FormSummaryProps) {
  const title = lang === 'fr' ? form.title.fr : form.title.en;
  const sectionCount = form.sections.length;

  return (
    <div className="flex flex-col h-full">
      {/* Back button */}
      <div className="px-4 pt-3">
        <button
          onClick={onBack}
          disabled={disabled}
          className="flex items-center gap-1.5 text-xs text-foreground-muted hover:text-foreground-secondary transition-colors disabled:opacity-50"
        >
          <svg className="w-3.5 h-3.5" fill="none" viewBox="0 0 24 24" stroke="currentColor">
            <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M15 19l-7-7 7-7" />
          </svg>
          Back to forms
        </button>
      </div>

      {/* Content */}
      <div className="flex-1 flex flex-col items-center justify-center px-6">
        <div className="w-full max-w-md">
          {/* Header */}
          <div className="text-center mb-6">
            <div className="w-14 h-14 rounded-full bg-accent/10 flex items-center justify-center mb-4 mx-auto">
              <svg className="w-7 h-7 text-accent" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M9 12h6m-6 4h6m2 5H7a2 2 0 01-2-2V5a2 2 0 012-2h5.586a1 1 0 01.707.293l5.414 5.414a1 1 0 01.293.707V19a2 2 0 01-2 2z" />
              </svg>
            </div>
            <h2 className="text-base font-semibold text-foreground-secondary">{title}</h2>
            <p className="text-xs text-foreground-muted mt-1">
              {lang === 'fr' ? 'FR' : 'EN'} &middot; Version {form.meta?.version || 'N/A'}
            </p>
          </div>

          {/* Intro message */}
          <div className="rounded-lg bg-background-tertiary border border-border p-4 mb-4">
            <p className="text-sm text-foreground-secondary leading-relaxed">
              This form has <strong>{sectionCount} sections</strong> with a total of{' '}
              <strong>{form.total_fields} fields</strong>. The system will guide you through
              each section step by step, explaining what information is needed and asking for
              your input.
            </p>
          </div>

          {/* Sections list */}
          <div className="space-y-2 mb-6">
            <h3 className="text-xs font-semibold text-foreground-muted uppercase tracking-wider">
              Sections
            </h3>
            {form.sections.map((sec, idx) => (
              <div
                key={sec.key}
                className="flex items-start gap-3 p-3 rounded-lg bg-background-secondary border border-border/50"
              >
                <span className="flex-shrink-0 w-6 h-6 rounded-full bg-accent/10 text-accent text-xs font-semibold flex items-center justify-center">
                  {idx + 1}
                </span>
                <div className="min-w-0">
                  <div className="flex items-center gap-2">
                    <span className="text-sm font-medium text-foreground-secondary">
                      {sec.label}
                    </span>
                    {sec.optional && (
                      <span className="text-xs px-1.5 py-0 rounded bg-background-tertiary text-foreground-muted">
                        optional
                      </span>
                    )}
                    {sec.select_one && (
                      <span className="text-xs px-1.5 py-0 rounded bg-accent/10 text-accent">
                        choose one
                      </span>
                    )}
                  </div>
                  <p className="text-xs text-foreground-muted mt-0.5">
                    {sec.field_count} {sec.field_count === 1 ? 'field' : 'fields'}
                    {sec.instruction ? ` — ${sec.instruction.slice(0, 80)}${sec.instruction.length > 80 ? '...' : ''}` : ''}
                  </p>
                </div>
              </div>
            ))}
          </div>

          {/* Start button */}
          <button
            onClick={onStart}
            disabled={disabled}
            className="w-full px-4 py-3 text-sm font-semibold rounded-xl bg-accent text-white hover:bg-accent-hover transition-colors disabled:opacity-50 disabled:cursor-not-allowed flex items-center justify-center gap-2"
          >
            <svg className="w-4 h-4" fill="none" viewBox="0 0 24 24" stroke="currentColor">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M14.752 11.168l-3.197-2.132A1 1 0 0010 9.87v4.263a1 1 0 001.555.832l3.197-2.132a1 1 0 000-1.664z" />
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M21 12a9 9 0 11-18 0 9 9 0 0118 0z" />
            </svg>
            Start Filling
          </button>
        </div>
      </div>
    </div>
  );
}
