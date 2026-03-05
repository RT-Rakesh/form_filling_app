'use client';

import { FormField, PdfDisplayMode, CatalogForm, FormFieldsStructure } from '@/types';
import FormCatalog from './FormCatalog';
import FormFieldsSidebar from './FormFieldsSidebar';
import PdfViewer from './PdfViewer';

export type LeftPanelView = 'catalog' | 'summary' | 'filling';

interface LeftPanelProps {
  view: LeftPanelView;
  // Catalog
  onSelectForm: (form: CatalogForm, lang: string) => void;
  // Summary
  selectedForm: CatalogForm | null;
  selectedLang: string;
  onStartFilling: () => void;
  onBackToCatalog: () => void;
  // PDF viewer
  file?: File | null;
  originalPdfBytes: Uint8Array | null;
  filledPdfBytes: Uint8Array | null;
  pdfDisplayMode: PdfDisplayMode;
  onPdfDisplayModeChange: (mode: PdfDisplayMode) => void;
  // Fields sidebar
  formFieldsStructure: FormFieldsStructure | null;
  appliedEdits: Record<string, unknown> | null;
  // State
  isAnalyzing?: boolean;
  isProcessing: boolean;
}

export default function LeftPanel({
  view,
  onSelectForm,
  selectedForm,
  selectedLang,
  onStartFilling,
  onBackToCatalog,
  file,
  originalPdfBytes,
  filledPdfBytes,
  pdfDisplayMode,
  onPdfDisplayModeChange,
  formFieldsStructure,
  appliedEdits,
  isAnalyzing,
  isProcessing,
}: LeftPanelProps) {
  const handleReset = () => {
    if (!isProcessing) {
      onBackToCatalog();
    }
  };

  return (
    <div className="flex flex-col h-full">
      {/* Header */}
      <div className="px-4 py-3 border-b border-border flex items-center justify-between">
        <div>
          <h2 className="text-sm font-semibold">Form</h2>
          <p className="text-xs text-foreground-muted">
            {view === 'catalog' && 'Select a form to get started'}
            {view === 'summary' && (selectedForm ? (selectedLang === 'fr' ? selectedForm.title.fr : selectedForm.title.en) : 'Form summary')}
            {view === 'filling' && (selectedForm ? (selectedLang === 'fr' ? selectedForm.title.fr : selectedForm.title.en) : 'Filling form')}
          </p>
        </div>
        {view === 'filling' && (
          <button
            onClick={handleReset}
            disabled={isProcessing}
            className="flex items-center gap-1.5 px-2.5 py-1 text-xs rounded-md bg-background-tertiary text-foreground-muted hover:text-foreground-secondary hover:bg-border transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
          >
            <svg className="w-3.5 h-3.5" fill="none" viewBox="0 0 24 24" stroke="currentColor">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M4 4v5h.582m15.356 2A8.001 8.001 0 004.582 9m0 0H9m11 11v-5h-.581m0 0a8.003 8.003 0 01-15.357-2m15.357 2H15" />
            </svg>
            New Form
          </button>
        )}
      </div>

      {/* Content */}
      <div className="flex-1 flex flex-col overflow-hidden">
        {/* ── Catalog view ── */}
        {view === 'catalog' && (
          <FormCatalog onSelectForm={onSelectForm} disabled={isProcessing} />
        )}

        {/* ── Summary view ── */}
        {view === 'summary' && selectedForm && (
          <div className="flex-1 flex flex-col overflow-hidden p-4 gap-4">
            {isAnalyzing && (
              <div className="flex-1 flex items-center justify-center">
                <div className="flex items-center gap-3 text-foreground-muted">
                  <div className="w-5 h-5 border-2 border-current border-t-transparent rounded-full animate-spin" />
                  <span className="text-sm">Loading...</span>
                </div>
              </div>
            )}

            {originalPdfBytes && !isAnalyzing && (
              <PdfViewer
                originalFile={null}
                originalPdfBytes={originalPdfBytes}
                filledPdfBytes={null}
                mode="original"
                onModeChange={() => {}}
              />
            )}

            {formFieldsStructure && !isAnalyzing && (
              <details className="flex-shrink-0 border-t border-border pt-3">
                <summary className="cursor-pointer text-sm font-medium text-foreground-secondary hover:text-foreground transition-colors py-1 flex items-center gap-2 select-none">
                  <svg className="w-4 h-4 transition-transform [details[open]>&]:rotate-90" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                    <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M9 5l7 7-7 7" />
                  </svg>
                  Form Fields
                </summary>
                <div className="mt-2 max-h-[250px] overflow-y-auto">
                  <FormFieldsSidebar
                    structure={formFieldsStructure}
                    appliedEdits={null}
                    lang={selectedLang}
                  />
                </div>
              </details>
            )}
          </div>
        )}

        {/* ── Filling view ── */}
        {view === 'filling' && (
          <div className="flex-1 flex flex-col overflow-hidden p-4 gap-4">
            {/* Loading state */}
            {isAnalyzing && (
              <div className="flex-1 flex items-center justify-center">
                <div className="flex items-center gap-3 text-foreground-muted">
                  <div className="w-5 h-5 border-2 border-current border-t-transparent rounded-full animate-spin" />
                  <span className="text-sm">Loading...</span>
                </div>
              </div>
            )}

            {/* PDF Viewer */}
            {(originalPdfBytes || filledPdfBytes) && !isAnalyzing && (
              <PdfViewer
                originalFile={file || null}
                originalPdfBytes={originalPdfBytes}
                filledPdfBytes={filledPdfBytes}
                mode={pdfDisplayMode}
                onModeChange={onPdfDisplayModeChange}
              />
            )}

            {/* Fields sidebar from JSON definition */}
            {formFieldsStructure && !isAnalyzing && (
              <details className="flex-shrink-0 border-t border-border pt-3" open>
                <summary className="cursor-pointer text-sm font-medium text-foreground-secondary hover:text-foreground transition-colors py-1 flex items-center gap-2 select-none">
                  <svg className="w-4 h-4 transition-transform [details[open]>&]:rotate-90" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                    <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M9 5l7 7-7 7" />
                  </svg>
                  Form Fields
                </summary>
                <div className="mt-2 max-h-[250px] overflow-y-auto">
                  <FormFieldsSidebar
                    structure={formFieldsStructure}
                    appliedEdits={appliedEdits}
                    lang={selectedLang}
                  />
                </div>
              </details>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
