import { useEffect, useMemo, useRef, useState } from 'react';
import { Check, ChevronDown, LoaderCircle, Settings2, Sparkles, Zap } from 'lucide-react';
import { api } from './api';
import { detectLocalOllama, detectLocalVllm } from './ollamaDetect';
import {
  PROVIDER_KIND_LABELS,
  type AIProviderProfile,
  type RoleDefaults,
} from './providerCapabilities';
import { invalidateProviderCache } from './ProviderOverrideField';
import type { Status } from './types';
import { useUIPreferences } from './uiPreferences';

/** Compact topbar popover for switching the default LLM provider/model from any section. */
export function QuickModelSwitcher({
  status,
  disabled = false,
  onChanged,
  onOpenSettings,
  onError,
}: {
  status: Status | null;
  disabled?: boolean;
  onChanged: () => Promise<void>;
  onOpenSettings: () => void;
  onError: (err: unknown) => void;
}) {
  const { locale, tr } = useUIPreferences();
  const [open, setOpen] = useState(false);
  const [profiles, setProfiles] = useState<AIProviderProfile[]>([]);
  const [roles, setRoles] = useState<RoleDefaults | null>(null);
  const [selectedPid, setSelectedPid] = useState<string>('openrouter');
  const [filter, setFilter] = useState('');
  const [customModel, setCustomModel] = useState('');
  const [busy, setBusy] = useState<string>('');
  const [notice, setNotice] = useState<string>('');
  const wrapRef = useRef<HTMLDivElement>(null);

  async function load() {
    const [loadedProfiles, loadedRoles] = await Promise.all([
      api.get<AIProviderProfile[]>('/api/providers'),
      api.get<RoleDefaults>('/api/providers/roles'),
    ]);
    setProfiles(loadedProfiles);
    setRoles(loadedRoles);
    setSelectedPid(loadedRoles.generation_provider_id || 'openrouter');
    setCustomModel(loadedRoles.generation_model || status?.model || '');
  }

  useEffect(() => {
    if (!open) return;
    setNotice('');
    load().catch(err => onError(err));
  }, [open]);

  useEffect(() => {
    if (!open) return;
    const onPointerDown = (e: MouseEvent) => {
      if (wrapRef.current && !wrapRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    };
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.stopPropagation();
        setOpen(false);
      }
    };
    document.addEventListener('mousedown', onPointerDown);
    document.addEventListener('keydown', onKeyDown, true);
    return () => {
      document.removeEventListener('mousedown', onPointerDown);
      document.removeEventListener('keydown', onKeyDown, true);
    };
  }, [open]);

  const activeProfile = useMemo(
    () => profiles.find(p => p.id === selectedPid) ?? profiles[0],
    [profiles, selectedPid],
  );

  const chatModels = useMemo(() => {
    const all = (activeProfile?.models_cache ?? []).filter(m => m.capabilities?.chat !== false);
    const q = filter.trim().toLowerCase();
    if (!q) return all;
    return all.filter(m => m.id.toLowerCase().includes(q) || (m.name || '').toLowerCase().includes(q));
  }, [activeProfile, filter]);

  async function applyModel(providerId: string, modelId: string) {
    const cleanModel = modelId.trim();
    if (!cleanModel || !roles) return;
    setBusy('save');
    setNotice('');
    try {
      const nextRoles: RoleDefaults = {
        ...roles,
        generation_provider_id: providerId === 'openrouter' ? null : providerId,
        generation_model: cleanModel,
      };
      await api.put<RoleDefaults>('/api/providers/roles', nextRoles);
      setRoles(nextRoles);
      invalidateProviderCache();
      await onChanged();
      setNotice(tr(`Modello attivo: ${cleanModel}`, `Active model: ${cleanModel}`));
      setOpen(false);
    } catch (err) {
      onError(err);
    } finally {
      setBusy('');
    }
  }

  async function runDetect(kind: 'ollama' | 'vllm') {
    setBusy(kind);
    setNotice('');
    try {
      const res = kind === 'ollama' ? await detectLocalOllama(locale) : await detectLocalVllm(locale);
      invalidateProviderCache();
      await onChanged();
      await load();
      const missingEmb = res.missing_embedding_model
        ? tr(
            ' (nessun modello embedding rilevato nel server)',
            ' (no embedding model detected on server)',
          )
        : '';
      setNotice(
        kind === 'ollama'
          ? tr(
              `Ollama collegato (${res.models_count} modelli)${missingEmb}.`,
              `Ollama connected (${res.models_count} models)${missingEmb}.`,
            )
          : tr(
              `vLLM collegato (${res.models_count} modelli)${missingEmb}.`,
              `vLLM connected (${res.models_count} models)${missingEmb}.`,
            ),
      );
    } catch (err) {
      onError(err);
    } finally {
      setBusy('');
    }
  }

  const labelText = status?.llm_configured
    ? status.model
    : tr('Configura Provider AI', 'Configure AI Provider');

  return (
    <div className="quick-model-switcher" ref={wrapRef}>
      <button
        type="button"
        className={`quick-model-trigger ${status?.llm_configured ? 'ready' : 'unconfigured'}`}
        aria-haspopup="dialog"
        aria-expanded={open}
        aria-label={tr('Cambia modello LLM attivo', 'Switch active LLM model')}
        disabled={disabled}
        onClick={() => setOpen(v => !v)}
        title={
          status?.gateway
            ? `${status.gateway} · ${status.model}`
            : tr('Seleziona rapidamente provider e modello LLM', 'Quickly switch LLM provider and model')
        }
      >
        <span className={`status-dot ${status?.llm_configured ? '' : 'muted'}`} />
        <Sparkles size={13} />
        <span className="quick-model-label">{labelText}</span>
        <ChevronDown size={13} />
      </button>

      {open && (
        <div
          className="quick-model-popover panel"
          role="dialog"
          aria-label={tr('Selettore rapido modello LLM', 'Quick LLM model selector')}
        >
          <div className="quick-model-row">
            <label>
              {tr('Provider', 'Provider')}
              <select
                aria-label={tr('Provider LLM attivo', 'Active LLM provider')}
                value={selectedPid}
                disabled={Boolean(busy)}
                onChange={e => {
                  const nextId = e.target.value;
                  setSelectedPid(nextId);
                  const nextProfile = profiles.find(p => p.id === nextId);
                  const firstChat = nextProfile?.models_cache.find(m => m.capabilities?.chat !== false);
                  if (firstChat) setCustomModel(firstChat.id);
                }}
              >
                {profiles.map(p => (
                  <option key={p.id} value={p.id}>
                    {p.name} ({PROVIDER_KIND_LABELS[p.kind]})
                  </option>
                ))}
              </select>
            </label>
          </div>

          <div className="quick-model-row">
            <label>
              {tr('Modello personalizzato o cerca', 'Custom model or filter')}
              <div className="quick-model-input-group">
                <input
                  type="text"
                  aria-label={tr('Nome modello LLM', 'LLM model name')}
                  placeholder={tr('es. qwen2.5:14b, openai/gpt-4.1-mini', 'e.g. qwen2.5:14b, openai/gpt-4.1-mini')}
                  value={customModel}
                  disabled={Boolean(busy)}
                  onChange={e => {
                    setCustomModel(e.target.value);
                    setFilter(e.target.value);
                  }}
                  onKeyDown={e => {
                    if (e.key === 'Enter' && customModel.trim()) {
                      e.preventDefault();
                      void applyModel(selectedPid, customModel);
                    }
                  }}
                />
                <button
                  type="button"
                  className="primary-button"
                  disabled={Boolean(busy) || !customModel.trim() || !roles}
                  onClick={() => void applyModel(selectedPid, customModel)}
                >
                  {busy === 'save' ? <LoaderCircle size={13} className="spin" /> : tr('Usa', 'Apply')}
                </button>
              </div>
            </label>
          </div>

          {chatModels.length > 0 && (
            <ul className="quick-model-list" role="listbox" aria-label={tr('Modelli disponibili', 'Available models')}>
              {chatModels.slice(0, 30).map(m => {
                const isCurrent =
                  m.id === status?.model &&
                  (roles?.generation_provider_id || 'openrouter') === selectedPid;
                return (
                  <li key={m.id}>
                    <button
                      type="button"
                      className={`quick-model-option ${isCurrent ? 'active' : ''}`}
                      disabled={Boolean(busy)}
                      onClick={() => void applyModel(selectedPid, m.id)}
                    >
                      <span className="quick-model-option-id">{m.id}</span>
                      {isCurrent && <Check size={13} />}
                    </button>
                  </li>
                );
              })}
            </ul>
          )}

          {notice && <p className="setup-success quick-model-notice" role="status">{notice}</p>}

          <div className="quick-model-footer">
            <button
              type="button"
              className="secondary-button"
              disabled={Boolean(busy)}
              onClick={() => void runDetect('ollama')}
            >
              <Zap size={12} />
              {busy === 'ollama' ? tr('Rilevamento…', 'Detecting…') : 'Ollama'}
            </button>
            <button
              type="button"
              className="secondary-button"
              disabled={Boolean(busy)}
              onClick={() => void runDetect('vllm')}
            >
              <Zap size={12} />
              {busy === 'vllm' ? tr('Rilevamento…', 'Detecting…') : 'vLLM'}
            </button>
            <button
              type="button"
              className="text-button"
              onClick={() => {
                setOpen(false);
                onOpenSettings();
              }}
            >
              <Settings2 size={12} />
              {tr('Impostazioni', 'Settings')}
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
