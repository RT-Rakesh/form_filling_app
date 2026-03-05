'use client';

import { FormFieldsStructure } from '@/types';

interface FormFieldsSidebarProps {
  structure: FormFieldsStructure;
  appliedEdits: Record<string, unknown> | null;
  lang?: string;
}

export default function FormFieldsSidebar({ structure, appliedEdits, lang = 'en' }: FormFieldsSidebarProps) {
  const sections = structure.sections;
  const sectionKeys = Object.keys(sections);

  if (sectionKeys.length === 0) {
    return <p className="text-xs text-foreground-muted">No fields defined</p>;
  }

  // Compute filled count
  const edits = appliedEdits || {};

  return (
    <div className="space-y-3">
      {sectionKeys.map((secKey) => {
        const sec = sections[secKey];

        // Gather all field names in this section (across options if select_one)
        const allFieldNames: string[] = [];
        if (sec.fields) {
          allFieldNames.push(...Object.keys(sec.fields));
        }
        if (sec.options) {
          for (const opt of Object.values(sec.options)) {
            allFieldNames.push(...Object.keys(opt.fields));
          }
        }

        const filledCount = allFieldNames.filter(
          (fn) => `page0_${fn}` in edits || fn in edits
        ).length;
        const totalCount = allFieldNames.length;

        return (
          <div key={secKey}>
            {/* Section header */}
            <div className="flex items-center justify-between mb-1.5">
              <span className="text-xs font-semibold text-foreground-secondary">
                {sec.label}
              </span>
              <span className={`text-xs px-1.5 py-0 rounded ${
                filledCount === totalCount && totalCount > 0
                  ? 'bg-green-500/10 text-green-400'
                  : 'bg-background-tertiary text-foreground-muted'
              }`}>
                {filledCount}/{totalCount}
              </span>
            </div>

            {/* Fields */}
            {sec.fields && !sec.select_one && (
              <div className="space-y-1">
                {Object.entries(sec.fields).map(([fn, fd]) => {
                  const filled = (`page0_${fn}` in edits) || (fn in edits);
                  const label = (lang === 'fr' ? fd.label?.fr : fd.label?.en) || fn;
                  return (
                    <FieldRow
                      key={fn}
                      name={fn}
                      label={label}
                      type={fd.type}
                      required={fd.required}
                      filled={filled}
                    />
                  );
                })}
              </div>
            )}

            {/* Options (select_one) */}
            {sec.options && sec.select_one && (
              <div className="space-y-2">
                {Object.entries(sec.options).map(([optKey, opt]) => {
                  const optLabel = (lang === 'fr' ? opt.label?.fr : opt.label?.en) || optKey.replace(/_/g, ' ');
                  return (
                    <div key={optKey} className="pl-2 border-l border-border/50">
                      <p className="text-xs text-foreground-muted mb-1">{optLabel}</p>
                      <div className="space-y-1">
                        {Object.entries(opt.fields).map(([fn, fd]) => {
                          const filled = (`page0_${fn}` in edits) || (fn in edits);
                          const label = (lang === 'fr' ? fd.label?.fr : fd.label?.en) || fn;
                          return (
                            <FieldRow
                              key={fn}
                              name={fn}
                              label={label}
                              type={fd.type}
                              required={fd.required}
                              auto={fd.auto}
                              filled={filled}
                            />
                          );
                        })}
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
}

function FieldRow({
  name,
  label,
  type,
  required,
  auto,
  filled,
}: {
  name: string;
  label: string;
  type: string;
  required: boolean;
  auto?: boolean;
  filled: boolean;
}) {
  return (
    <div className="flex items-center gap-2 py-0.5">
      {/* Fill status indicator */}
      <div className={`w-2 h-2 rounded-full flex-shrink-0 ${
        filled ? 'bg-green-400' : auto ? 'bg-yellow-400/50' : 'bg-foreground-muted/30'
      }`} />
      <span className="text-xs text-foreground-secondary truncate flex-1" title={name}>
        {label}
      </span>
      <span className="text-xs text-foreground-muted flex-shrink-0">
        {type}
      </span>
      {!required && !auto && (
        <span className="text-xs text-foreground-muted/50 flex-shrink-0">opt</span>
      )}
      {auto && (
        <span className="text-xs text-yellow-400/70 flex-shrink-0">auto</span>
      )}
    </div>
  );
}
