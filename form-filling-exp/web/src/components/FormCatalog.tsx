'use client';

import { useState, useEffect } from 'react';
import { CatalogForm } from '@/types';
import { fetchForms } from '@/lib/api';

interface FormCatalogProps {
  onSelectForm: (form: CatalogForm, lang: string) => void;
  disabled?: boolean;
}

export default function FormCatalog({ onSelectForm, disabled }: FormCatalogProps) {
  const [forms, setForms] = useState<CatalogForm[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    fetchForms()
      .then(setForms)
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false));
  }, []);

  if (loading) {
    return (
      <div className="flex items-center justify-center h-full">
        <div className="flex items-center gap-3 text-foreground-muted">
          <div className="w-5 h-5 border-2 border-current border-t-transparent rounded-full animate-spin" />
          <span className="text-sm">Loading forms...</span>
        </div>
      </div>
    );
  }

  if (error) {
    return (
      <div className="flex items-center justify-center h-full text-center px-4">
        <div>
          <p className="text-sm text-error mb-2">Failed to load forms</p>
          <p className="text-xs text-foreground-muted">{error}</p>
        </div>
      </div>
    );
  }

  if (forms.length === 0) {
    return (
      <div className="flex items-center justify-center h-full text-center px-4">
        <p className="text-sm text-foreground-muted">No forms available</p>
      </div>
    );
  }

  return (
    <div className="flex flex-col items-center justify-center h-full px-6">
      <div className="w-full max-w-md space-y-4">
        <div className="text-center mb-6">
          <div className="w-12 h-12 rounded-full bg-accent/10 flex items-center justify-center mb-4 mx-auto">
            <svg className="w-6 h-6 text-accent" fill="none" viewBox="0 0 24 24" stroke="currentColor">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M9 12h6m-6 4h6m2 5H7a2 2 0 01-2-2V5a2 2 0 012-2h5.586a1 1 0 01.707.293l5.414 5.414a1 1 0 01.293.707V19a2 2 0 01-2 2z" />
            </svg>
          </div>
          <h3 className="text-sm font-semibold text-foreground-secondary">Select a Form</h3>
          <p className="text-xs text-foreground-muted mt-1">Choose a form to start filling</p>
        </div>

        {forms.map((form) => (
          <FormCard
            key={form.key}
            form={form}
            onSelect={onSelectForm}
            disabled={disabled}
          />
        ))}

        {/* Dummy placeholder forms */}
        <DummyFormCard title="Application for lease fixation" />
        <DummyFormCard title="Notice of non-renewal of lease" />
      </div>
    </div>
  );
}

function FormCard({
  form,
  onSelect,
  disabled,
}: {
  form: CatalogForm;
  onSelect: (form: CatalogForm, lang: string) => void;
  disabled?: boolean;
}) {
  const [lang, setLang] = useState<'en' | 'fr'>('en');

  const title = lang === 'fr' ? form.title.fr : form.title.en;

  return (
    <div className="rounded-xl border border-border bg-background-secondary p-4 hover:border-accent/50 transition-colors">
      <div className="flex items-center justify-between mb-3">
        <h4 className="text-sm font-medium text-foreground-secondary leading-tight flex-1 min-w-0">
          {title}
        </h4>
        {/* Language toggle */}
        <div className="flex items-center gap-1 ml-3 flex-shrink-0">
          <button
            onClick={() => setLang('en')}
            className={`px-2 py-0.5 text-xs rounded-md transition-colors ${
              lang === 'en'
                ? 'bg-accent text-white'
                : 'bg-background-tertiary text-foreground-muted hover:text-foreground-secondary'
            }`}
          >
            EN
          </button>
          <button
            onClick={() => setLang('fr')}
            className={`px-2 py-0.5 text-xs rounded-md transition-colors ${
              lang === 'fr'
                ? 'bg-accent text-white'
                : 'bg-background-tertiary text-foreground-muted hover:text-foreground-secondary'
            }`}
          >
            FR
          </button>
        </div>
      </div>

      <button
        onClick={() => onSelect(form, lang)}
        disabled={disabled}
        className="w-full px-4 py-2 text-sm font-medium rounded-lg bg-accent text-white hover:bg-accent-hover transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
      >
        Select Form
      </button>
    </div>
  );
}

// Dummy placeholder card for a form not yet available
function DummyFormCard({ title }: { title: string }) {
  return (
    <div className="rounded-xl border border-border bg-background-secondary p-4 opacity-60">
      <div className="flex items-center justify-between mb-3">
        <h4 className="text-sm font-medium text-foreground-secondary leading-tight flex-1 min-w-0">
          {title}
        </h4>
        <div className="flex items-center gap-1 ml-3 flex-shrink-0">
          <span className="px-2 py-0.5 text-xs rounded-md bg-background-tertiary text-foreground-muted">EN</span>
          <span className="px-2 py-0.5 text-xs rounded-md bg-background-tertiary text-foreground-muted">FR</span>
        </div>
      </div>

      <button
        disabled
        className="w-full px-4 py-2 text-sm font-medium rounded-lg bg-background-tertiary text-foreground-muted cursor-not-allowed"
      >
        Coming Soon
      </button>
    </div>
  );
}
