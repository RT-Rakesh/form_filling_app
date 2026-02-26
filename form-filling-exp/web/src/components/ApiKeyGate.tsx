'use client';

import { useState, useEffect } from 'react';
import { validateApiKey, getConfig } from '@/lib/api';

const LLAMA_API_KEY_STORAGE_KEY = 'llama-cloud-api-key';

interface ApiKeyGateProps {
  children: React.ReactNode;
  onApiKeysValidated: (llamaApiKey: string, anthropicApiKey: string) => void;
}

export default function ApiKeyGate({ children, onApiKeysValidated }: ApiKeyGateProps) {
  const [llamaApiKey, setLlamaApiKey] = useState('');
  const [isValidating, setIsValidating] = useState(false);
  const [llamaError, setLlamaError] = useState<string | null>(null);
  const [isValidated, setIsValidated] = useState(false);
  const [isCheckingStored, setIsCheckingStored] = useState(true);

  // On mount: check if backend already has the key configured, or use a stored key
  useEffect(() => {
    const storedLlamaKey = localStorage.getItem(LLAMA_API_KEY_STORAGE_KEY);

    // First check if the backend has LLAMA_CLOUD_API_KEY set in its environment
    getConfig()
      .then((config) => {
        if (config.llama_cloud_key_configured) {
          // Backend has the key — no need to ask the user
          setIsValidated(true);
          onApiKeysValidated('', '');
          return;
        }
        // Backend doesn't have the key — try a stored key from localStorage
        if (storedLlamaKey) {
          setIsValidating(true);
          return validateApiKey(storedLlamaKey)
            .then(() => {
              setIsValidated(true);
              onApiKeysValidated(storedLlamaKey, '');
            })
            .catch(() => {
              localStorage.removeItem(LLAMA_API_KEY_STORAGE_KEY);
            })
            .finally(() => setIsValidating(false));
        }
      })
      .catch(() => {
        // Backend unreachable — fall through to manual entry
        if (storedLlamaKey) setLlamaApiKey(storedLlamaKey);
      })
      .finally(() => setIsCheckingStored(false));
  }, [onApiKeysValidated]);

  // Skip — proceed without a LlamaCloud key (context-file parsing will be unavailable)
  const handleSkip = () => {
    setIsValidated(true);
    onApiKeysValidated('', '');
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setLlamaError(null);

    if (!llamaApiKey.trim()) {
      setLlamaError('Please enter a LlamaCloud API key or click Skip');
      return;
    }

    setIsValidating(true);
    try {
      await validateApiKey(llamaApiKey.trim());
      localStorage.setItem(LLAMA_API_KEY_STORAGE_KEY, llamaApiKey.trim());
      setIsValidated(true);
      onApiKeysValidated(llamaApiKey.trim(), '');
    } catch (err) {
      setLlamaError(err instanceof Error ? err.message : 'Failed to validate LlamaCloud API key');
    } finally {
      setIsValidating(false);
    }
  };

  // Loading while checking stored keys
  if (isCheckingStored) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-background">
        <div className="flex items-center gap-3 text-foreground-muted">
          <div className="w-5 h-5 border-2 border-current border-t-transparent rounded-full animate-spin" />
          <span>Loading...</span>
        </div>
      </div>
    );
  }

  // Show main app once validated / skipped
  if (isValidated) {
    return <>{children}</>;
  }

  // API key entry (LlamaCloud only – optional)
  return (
    <div className="min-h-screen flex items-center justify-center bg-background p-4">
      <div className="w-full max-w-md">
        {/* Header */}
        <div className="text-center mb-8">
          <img
            src="/llamaindex-logo.png"
            alt="LlamaIndex"
            className="w-16 h-16 mx-auto mb-4 rounded-xl"
          />
          <h1 className="text-2xl font-bold text-foreground">Form Filler</h1>
          <p className="text-foreground-muted mt-2">AI-powered PDF form completion · AWS Bedrock</p>
        </div>

        {/* Form */}
        <div className="bg-background-secondary rounded-xl p-6 border border-border">
          <h2 className="text-lg font-semibold text-foreground mb-2">LlamaCloud API Key</h2>
          <p className="text-sm text-foreground-muted mb-6">
            A LlamaCloud key enables uploading reference documents (PDF, DOCX, images) that the
            agent can use to pre-fill the form. You can skip this and fill forms manually.
            <br /><br />
            <strong>Claude access uses your configured AWS credentials</strong> — no Anthropic API
            key is required.
          </p>

          <form onSubmit={handleSubmit} className="space-y-4">
            <div>
              <label htmlFor="llamaApiKey" className="block text-sm font-medium text-foreground-secondary mb-2">
                LlamaCloud API Key <span className="text-foreground-muted font-normal">(optional)</span>
              </label>
              <input
                id="llamaApiKey"
                type="password"
                value={llamaApiKey}
                onChange={(e) => setLlamaApiKey(e.target.value)}
                placeholder="llx-..."
                disabled={isValidating}
                className="w-full px-4 py-3 rounded-lg bg-background border border-border text-foreground placeholder:text-foreground-muted focus:outline-none focus:ring-2 focus:ring-accent/50 focus:border-accent disabled:opacity-50"
              />
              {llamaError && (
                <div className="mt-2 px-3 py-2 rounded-lg bg-error/10 border border-error/20 text-error text-sm">
                  {llamaError}
                </div>
              )}
            </div>

            <button
              type="submit"
              disabled={isValidating}
              className="w-full px-4 py-3 rounded-lg bg-accent text-white font-medium hover:bg-accent-hover disabled:opacity-50 disabled:cursor-not-allowed transition-colors flex items-center justify-center gap-2"
            >
              {isValidating ? (
                <>
                  <div className="w-4 h-4 border-2 border-white border-t-transparent rounded-full animate-spin" />
                  Validating...
                </>
              ) : (
                'Continue with LlamaCloud'
              )}
            </button>

            <button
              type="button"
              onClick={handleSkip}
              disabled={isValidating}
              className="w-full px-4 py-3 rounded-lg border border-border text-foreground-secondary font-medium hover:bg-background-secondary disabled:opacity-50 disabled:cursor-not-allowed transition-colors"
            >
              Skip — use without document parsing
            </button>
          </form>

          <div className="mt-6 pt-6 border-t border-border">
            <p className="text-xs text-foreground-muted text-center">
              Don&apos;t have a LlamaCloud account?{' '}
              <a
                href="https://cloud.llamaindex.ai/"
                target="_blank"
                rel="noopener noreferrer"
                className="text-accent hover:underline font-medium"
              >
                Sign up for LlamaCloud
              </a>
            </p>
          </div>
        </div>

        <p className="text-xs text-foreground-muted text-center mt-6">
          Built by{' '}
          <a href="https://llamaindex.ai" target="_blank" rel="noopener noreferrer" className="text-accent hover:underline">
            LlamaIndex
          </a>{' '}
          · Powered by AWS Bedrock and LlamaParse
        </p>
      </div>
    </div>
  );
}

// ── Helpers ──────────────────────────────────────────────────────────────────

export function getStoredLlamaApiKey(): string | null {
  if (typeof window === 'undefined') return null;
  return localStorage.getItem(LLAMA_API_KEY_STORAGE_KEY);
}

/** @deprecated No longer used with Bedrock */
export function getStoredAnthropicApiKey(): string | null {
  return null;
}

export function clearStoredApiKeys(): void {
  if (typeof window === 'undefined') return;
  localStorage.removeItem(LLAMA_API_KEY_STORAGE_KEY);
}

// Backwards-compatible aliases
export const getStoredApiKey = getStoredLlamaApiKey;
export const clearStoredApiKey = clearStoredApiKeys;
