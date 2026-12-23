import { useEffect, useMemo, useState } from 'react';
import {
  Check,
  Cpu,
  Eye,
  EyeOff,
  KeyRound,
  Layers,
  MessageSquare,
  Plus,
  RefreshCw,
  RotateCcw,
  Save,
  Search,
  SlidersHorizontal,
  Sparkles,
  Trash2,
  Zap,
} from 'lucide-react';
import { api } from './api';
import { detectLocalOllama, detectLocalVllm } from './ollamaDetect';
import { SearchablePicker } from './SearchablePicker';
import { useUIPreferences } from './uiPreferences';
import {
  CAPABILITY_LABELS,
  DEFAULT_WORKSPACE_AI_SETTINGS,
  discoveredModelsToPickerItems,
  PROVIDER_KIND_LABELS,
  type AIProviderProfile,
  type DiscoveredModel,
  type ProviderCapabilities,
  type ProviderCapabilityKey,
  type ProviderKind,
  type RoleDefaults,
  type WorkspaceAISettings,
} from './providerCapabilities';

type RoleKey = 'generation' | 'embedding' | 'vision' | 'rerank';

const EMPTY_CAPABILITIES: ProviderCapabilities = {
  chat: true,
  embeddings: false,
  vision: false,
  rerank: false,
  late_chunking: false,
};

const EMPTY_ROLES: RoleDefaults = {
  generation_provider_id: null,
  generation_model: null,
  embedding_provider_id: null,
  embedding_model: null,
  vision_provider_id: null,
  vision_model: null,
  rerank_provider_id: null,
  rerank_model: null,
};

const DEFAULT_BASE_URL: Record<ProviderKind, string> = {
  openrouter: 'https://openrouter.ai/api/v1',
  ollama: 'http://127.0.0.1:11434/v1',
  openai_compatible: 'http://127.0.0.1:8000/v1',
};

const ROLE_META: { key: RoleKey; labelIt: string; labelEn: string; cap: ProviderCapabilityKey }[] = [
  { key: 'generation', labelIt: 'Generazione & Agenti', labelEn: 'Generation & Agents', cap: 'chat' },
  { key: 'embedding', labelIt: 'Embedding', labelEn: 'Embedding', cap: 'embeddings' },
  { key: 'vision', labelIt: 'Vision & Parsing', labelEn: 'Vision & Parsing', cap: 'vision' },
  { key: 'rerank', labelIt: 'Rerank', labelEn: 'Rerank', cap: 'rerank' },
];

function renderRoleIcon(key: RoleKey) {
  switch (key) {
    case 'generation':
      return <MessageSquare size={14} />;
    case 'embedding':
      return <Layers size={14} />;
    case 'vision':
      return <Sparkles size={14} />;
    case 'rerank':
      return <SlidersHorizontal size={14} />;
  }
}

export function ProviderProfilesPanel({
  disabled = false,
  onChanged,
}: {
  disabled?: boolean;
  onChanged?: () => void | Promise<void>;
}) {
  const { locale, tr } = useUIPreferences();
  const [profiles, setProfiles] = useState<AIProviderProfile[]>([]);
  const [roles, setRoles] = useState<RoleDefaults>(EMPTY_ROLES);
  const [rolesDirty, setRolesDirty] = useState(false);
  const [selectedId, setSelectedId] = useState<string>('openrouter');
  const [isCreating, setIsCreating] = useState(false);

  const [name, setName] = useState('');
  const [kind, setKind] = useState<ProviderKind>('ollama');
  const [baseUrl, setBaseUrl] = useState(DEFAULT_BASE_URL.ollama);
  const [apiKey, setApiKey] = useState('');
  const [showApiKey, setShowApiKey] = useState(false);
  const [clearApiKey, setClearApiKey] = useState(false);
  const [profileFilter, setProfileFilter] = useState('');
  const [headersJson, setHeadersJson] = useState('{}');
  const [timeoutSeconds, setTimeoutSeconds] = useState(60);
  const [chatPath, setChatPath] = useState('/chat/completions');
  const [embeddingsPath, setEmbeddingsPath] = useState('/embeddings');
  const [rerankPath, setRerankPath] = useState('/rerank');
  const [defaultTemperature, setDefaultTemperature] = useState(0);
  const [defaultMaxTokens, setDefaultMaxTokens] = useState(768);
  const [capabilities, setCapabilities] = useState<ProviderCapabilities>(EMPTY_CAPABILITIES);
  const [modelsCache, setModelsCache] = useState<DiscoveredModel[]>([]);
  const [modelAssignRole, setModelAssignRole] = useState<RoleKey>('generation');
  const [aiSettings, setAiSettings] = useState<WorkspaceAISettings>(DEFAULT_WORKSPACE_AI_SETTINGS);
  const [aiSettingsDirty, setAiSettingsDirty] = useState(false);

  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');
  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null);

  const effectiveDisabled = disabled || Boolean(busy);
  const selectedProfile = useMemo(
    () => (isCreating ? null : profiles.find(p => p.id === selectedId) ?? profiles[0] ?? null),
    [isCreating, profiles, selectedId],
  );

  function populateForm(profile: AIProviderProfile) {
    setName(profile.name);
    setKind(profile.kind);
    setBaseUrl(profile.base_url);
    setApiKey('');
    setShowApiKey(false);
    setClearApiKey(false);
    setHeadersJson(JSON.stringify(profile.custom_headers ?? {}, null, 2));
    setTimeoutSeconds(profile.timeout_seconds ?? 60);
    setChatPath(profile.chat_path ?? '/chat/completions');
    setEmbeddingsPath(profile.embeddings_path ?? '/embeddings');
    setRerankPath(profile.rerank_path ?? '/rerank');
    setDefaultTemperature(profile.default_temperature ?? 0);
    setDefaultMaxTokens(profile.default_max_tokens ?? 768);
    setCapabilities(profile.capabilities ?? EMPTY_CAPABILITIES);
    setModelsCache(profile.models_cache ?? []);
    setConfirmDeleteId(null);
  }

  function startCreate() {
    setIsCreating(true);
    setName('');
    setKind('ollama');
    setBaseUrl(DEFAULT_BASE_URL.ollama);
    setApiKey('');
    setShowApiKey(false);
    setClearApiKey(false);
    setHeadersJson('{}');
    setTimeoutSeconds(60);
    setChatPath('/chat/completions');
    setEmbeddingsPath('/embeddings');
    setRerankPath('/rerank');
    setDefaultTemperature(0);
    setDefaultMaxTokens(768);
    setCapabilities({ ...EMPTY_CAPABILITIES });
    setModelsCache([]);
    setConfirmDeleteId(null);
    setError('');
    setMessage('');
  }

  async function loadAll(preserveSelection = true, preferredId?: string) {
    const [loadedProfiles, loadedRoles, loadedAiSettings] = await Promise.all([
      api.get<AIProviderProfile[]>('/api/providers'),
      api.get<RoleDefaults>('/api/providers/roles'),
      api.get<WorkspaceAISettings>('/api/providers/settings').catch(() => DEFAULT_WORKSPACE_AI_SETTINGS),
    ]);
    setProfiles(loadedProfiles);
    setRoles(loadedRoles);
    setRolesDirty(false);
    setAiSettings(loadedAiSettings);
    setAiSettingsDirty(false);
    if (preferredId) {
      const explicit = loadedProfiles.find(p => p.id === preferredId);
      if (explicit) {
        setIsCreating(false);
        setSelectedId(explicit.id);
        populateForm(explicit);
        return;
      }
    }
    if (!preserveSelection && loadedProfiles.length > 0) {
      setIsCreating(false);
      setSelectedId(loadedProfiles[0].id);
      populateForm(loadedProfiles[0]);
      return;
    }
    const target = loadedProfiles.find(p => p.id === selectedId) ?? loadedProfiles[0];
    if (target && !isCreating) {
      setSelectedId(target.id);
      populateForm(target);
    }
  }

  useEffect(() => {
    loadAll(false).catch(e =>
      setError(e instanceof Error ? e.message : tr('Errore caricamento profili AI', 'Failed to load AI profiles')),
    );
  }, []);

  function parseHeadersInput(): Record<string, string> {
    const trimmed = headersJson.trim();
    if (!trimmed) return {};
    let parsed: unknown;
    try {
      parsed = JSON.parse(trimmed);
    } catch {
      throw new Error(tr('Gli header personalizzati devono essere un oggetto JSON valido.', 'Custom headers must be a valid JSON object.'));
    }
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
      throw new Error(tr('Gli header personalizzati devono essere un oggetto JSON chiave-valore.', 'Custom headers must be a JSON key-value object.'));
    }
    const out: Record<string, string> = {};
    for (const [k, v] of Object.entries(parsed as Record<string, unknown>)) {
      out[k] = typeof v === 'string' ? v : String(v ?? '');
    }
    return out;
  }

  async function saveCurrentProfile(): Promise<AIProviderProfile> {
    const customHeaders = parseHeadersInput();
    if (isCreating) {
      const created = await api.post<AIProviderProfile>('/api/providers', {
        name: name.trim(),
        kind,
        base_url: baseUrl.trim(),
        api_key: apiKey.trim(),
        custom_headers: customHeaders,
        timeout_seconds: timeoutSeconds,
        chat_path: chatPath.trim() || '/chat/completions',
        embeddings_path: embeddingsPath.trim() || '/embeddings',
        rerank_path: rerankPath.trim() || '/rerank',
        default_temperature: defaultTemperature,
        default_max_tokens: defaultMaxTokens,
        capabilities,
      });
      setIsCreating(false);
      setSelectedId(created.id);
      await loadAll(true);
      populateForm(created);
      await onChanged?.();
      return created;
    }

    if (!selectedProfile) {
      throw new Error(tr('Seleziona un profilo AI', 'Select an AI profile'));
    }
    const payload: Record<string, unknown> = {
      name: name.trim(),
      custom_headers: customHeaders,
      clear_custom_headers: Object.keys(customHeaders).length === 0,
      timeout_seconds: timeoutSeconds,
      chat_path: chatPath.trim() || '/chat/completions',
      embeddings_path: embeddingsPath.trim() || '/embeddings',
      rerank_path: rerankPath.trim() || '/rerank',
      default_temperature: defaultTemperature,
      default_max_tokens: defaultMaxTokens,
      capabilities,
    };
    if (!selectedProfile.builtin) {
      payload.kind = kind;
      payload.base_url = baseUrl.trim();
    }
    if (clearApiKey) {
      payload.clear_api_key = true;
    } else if (apiKey.trim()) {
      payload.api_key = apiKey.trim();
    }
    const updated = await api.patch<AIProviderProfile>(`/api/providers/${selectedProfile.id}`, payload);
    await loadAll(true);
    populateForm(updated);
    await onChanged?.();
    return updated;
  }

  async function runAction(label: string, fn: () => Promise<void>) {
    setBusy(label);
    setError('');
    setMessage('');
    try {
      await fn();
    } catch (e) {
      setError(e instanceof Error ? e.message : tr('Operazione sui profili AI non riuscita.', 'AI profile operation failed.'));
    } finally {
      setBusy('');
    }
  }

  async function handleSaveProfile(e: React.FormEvent) {
    e.preventDefault();
    await runAction(tr('Salvataggio profilo', 'Saving profile'), async () => {
      const saved = await saveCurrentProfile();
      setMessage(tr(`Profilo «${saved.name}» salvato.`, `Profile «${saved.name}» saved.`));
    });
  }

  async function handleTestConnection() {
    await runAction(tr('Discovery modelli', 'Model discovery'), async () => {
      const target = isCreating ? await saveCurrentProfile() : selectedProfile;
      if (!target) throw new Error(tr('Seleziona o crea un profilo AI prima di testarlo.', 'Select or create an AI profile before testing it.'));
      const res = await api.post<{
        ok: boolean;
        source: string;
        models: DiscoveredModel[];
        capabilities: ProviderCapabilities;
        profile: AIProviderProfile;
      }>(`/api/providers/${target.id}/test`, {});
      await loadAll(true);
      populateForm(res.profile);
      setMessage(
        tr(
          `Connessione riuscita (${res.source}): ${res.models.length} modelli caricati e capacità aggiornate.`,
          `Connection succeeded (${res.source}): loaded ${res.models.length} models and updated capabilities.`,
        ),
      );
      await onChanged?.();
    });
  }

  async function handleDeleteProfile(profile: AIProviderProfile) {
    await runAction(tr('Eliminazione profilo', 'Deleting profile'), async () => {
      await api.delete(`/api/providers/${profile.id}`);
      setConfirmDeleteId(null);
      setIsCreating(false);
      await loadAll(false);
      setMessage(tr(`Profilo «${profile.name}» eliminato.`, `Profile «${profile.name}» deleted.`));
      await onChanged?.();
    });
  }

  async function handleResetBuiltin(profile: AIProviderProfile) {
    await runAction(tr('Ripristino profilo OpenRouter', 'Resetting OpenRouter profile'), async () => {
      const updated = await api.patch<AIProviderProfile>(`/api/providers/${profile.id}`, {
        name: 'OpenRouter',
        clear_api_key: true,
        clear_custom_headers: true,
      });
      setConfirmDeleteId(null);
      await loadAll(true);
      populateForm(updated);
      setMessage(
        tr(
          'Profilo OpenRouter ripristinato ai valori predefiniti.',
          'OpenRouter profile reset to defaults.',
        ),
      );
      await onChanged?.();
    });
  }

  async function handleSaveRoles() {
    await runAction(tr('Salvataggio ruoli', 'Saving roles'), async () => {
      const saved = await api.put<RoleDefaults>('/api/providers/roles', roles);
      setRoles(saved);
      setRolesDirty(false);
      if (aiSettingsDirty) {
        const savedSettings = await api.put<WorkspaceAISettings>('/api/providers/settings', aiSettings);
        setAiSettings(savedSettings);
        setAiSettingsDirty(false);
      }
      setMessage(tr('Ruoli predefiniti del workspace salvati.', 'Default workspace roles saved.'));
      await onChanged?.();
    });
  }

  async function handleSaveAiSettings() {
    await runAction(tr('Salvataggio opzioni avanzate', 'Saving advanced options'), async () => {
      const savedSettings = await api.put<WorkspaceAISettings>('/api/providers/settings', aiSettings);
      setAiSettings(savedSettings);
      setAiSettingsDirty(false);
      setMessage(tr('Opzioni avanzate generazione & embedding salvate.', 'Advanced generation & embedding options saved.'));
      await onChanged?.();
    });
  }

  const filteredProfiles = useMemo(() => {
    const query = profileFilter.trim().toLowerCase();
    if (!query) return profiles;
    return profiles.filter(
      p => p.name.toLowerCase().includes(query) || p.kind.toLowerCase().includes(query) || p.base_url.toLowerCase().includes(query),
    );
  }, [profileFilter, profiles]);

  function getProfileStatus(profile: AIProviderProfile): { tone: 'ok' | 'warn' | 'neutral'; label: string } {
    if (profile.kind === 'openrouter') {
      return profile.has_api_key
        ? { tone: 'ok', label: tr('Chiave salvata', 'Key saved') }
        : { tone: 'warn', label: tr('Chiave richiesta', 'Key required') };
    }
    if (profile.kind === 'ollama') {
      return {
        tone: (profile.models_cache?.length ?? 0) > 0 ? 'ok' : 'neutral',
        label: tr('Locale', 'Local'),
      };
    }
    return profile.has_api_key
      ? { tone: 'ok', label: tr('Chiave salvata', 'Key saved') }
      : { tone: 'neutral', label: tr('Endpoint custom', 'Custom endpoint') };
  }

  const discoveredPickerItems = useMemo(
    () => discoveredModelsToPickerItems(modelsCache),
    [modelsCache],
  );

  function assignDiscoveredModel(modelId: string) {
    const providerId = selectedProfile?.id ?? null;
    const roleMeta = ROLE_META.find(r => r.key === modelAssignRole);
    const roleLabel = roleMeta ? (locale === 'it' ? roleMeta.labelIt : roleMeta.labelEn) : modelAssignRole;
    setRoles(prev => ({
      ...prev,
      [`${modelAssignRole}_provider_id`]: providerId,
      [`${modelAssignRole}_model`]: modelId,
    }));
    setRolesDirty(true);
    setMessage(
      tr(
        `Modello «${modelId}» assegnato al ruolo ${roleLabel}. Premi «Salva ruoli predefiniti» per confermare.`,
        `Model "${modelId}" assigned to ${roleLabel}. Click "Save default roles" to apply.`,
      ),
    );
  }

  const needsOpenRouterKey = !isCreating && kind === 'openrouter' && !selectedProfile?.has_api_key;
  const activeDetailStatus = selectedProfile && !isCreating ? getProfileStatus(selectedProfile) : null;

  return (
    <section className="panel setup-card" aria-label={tr('Registro Profili AI', 'AI Provider Registry')}>
      <div className="setup-heading">
        <div>
          <h2>{tr('Provider AI & Modelli', 'AI Providers & Models')}</h2>
          <p>
            {tr(
              'Collega OpenRouter, Ollama o endpoint OpenAI-compatible e scegli i modelli predefiniti per il workspace.',
              'Connect OpenRouter, Ollama, or OpenAI-compatible endpoints and choose default workspace models.',
            )}
          </p>
        </div>
        <div className="integration-actions">
          <button
            type="button"
            className="primary-button"
            disabled={effectiveDisabled}
            onClick={() =>
              runAction(tr('Rilevamento Ollama locale', 'Detect local Ollama'), async () => {
                const res = await detectLocalOllama(locale);
                await loadAll(true, res.profile.id);
                await onChanged?.();
                const missingEmb = res.missing_embedding_model
                  ? tr(
                      ' Nessun modello embedding rilevato: esegui `ollama pull nomic-embed-text` per gli embedding locali.',
                      ' No embedding model found: run `ollama pull nomic-embed-text` for local embeddings.',
                    )
                  : '';
                setMessage(
                  tr(
                    `Ollama locale collegato su 127.0.0.1:11434 (${res.models_count} modelli rilevati).${missingEmb}`,
                    `Local Ollama connected at 127.0.0.1:11434 (${res.models_count} models detected).${missingEmb}`,
                  ),
                );
              })
            }
          >
            <Zap size={14} />
            {tr('Rileva Ollama locale (1-click)', 'Detect local Ollama (1-click)')}
          </button>
          <button
            type="button"
            className="secondary-button"
            disabled={effectiveDisabled}
            onClick={() =>
              runAction(tr('Rilevamento vLLM locale', 'Detect local vLLM'), async () => {
                const res = await detectLocalVllm(locale);
                await loadAll(true, res.profile.id);
                await onChanged?.();
                const missingEmb = res.missing_embedding_model
                  ? tr(
                      ' Nessun modello embedding rilevato sul server vLLM.',
                      ' No embedding model detected on the vLLM server.',
                    )
                  : '';
                setMessage(
                  tr(
                    `vLLM locale collegato su ${res.base_url ?? 'locale'} (${res.models_count} modelli rilevati).${missingEmb}`,
                    `Local vLLM connected at ${res.base_url ?? 'local'} (${res.models_count} models detected).${missingEmb}`,
                  ),
                );
              })
            }
          >
            <Zap size={14} />
            {tr('Rileva vLLM locale (1-click)', 'Detect local vLLM (1-click)')}
          </button>
          <button
            type="button"
            className="secondary-button"
            disabled={effectiveDisabled}
            onClick={startCreate}
          >
            <Plus size={14} />
            {tr('Nuovo profilo', 'New profile')}
          </button>
          <button
            type="button"
            className="secondary-button"
            disabled={effectiveDisabled}
            onClick={() =>
              runAction(tr('Aggiornamento profili', 'Refresh profiles'), async () => {
                await loadAll(true);
              })
            }
          >
            <RefreshCw size={14} />
            {tr('Aggiorna', 'Refresh')}
          </button>
        </div>
      </div>

      {error && (
        <p role="alert" className="setup-error">
          {error}
        </p>
      )}
      {message && (
        <p role="status" className="setup-success">
          <Check size={15} />
          {message}
        </p>
      )}

      <div className="provider-workbench">
        <aside className="provider-list-pane" aria-label={tr('Provider configurati', 'Configured providers')}>
          <div className="provider-list-header">
            <h3>{tr('Provider configurati', 'Configured providers')}</h3>
            <span className="provider-list-count">{profiles.length}</span>
          </div>
          {profiles.length > 4 && (
            <div className="provider-list-search">
              <Search size={13} />
              <input
                aria-label={tr('Cerca profilo', 'Search profile')}
                value={profileFilter}
                placeholder={tr('Filtra per nome o URL…', 'Filter by name or URL…')}
                onChange={e => setProfileFilter(e.target.value)}
              />
            </div>
          )}
          <div className="provider-list-items">
            {filteredProfiles.map(profile => {
              const status = getProfileStatus(profile);
              const isSelected = !isCreating && selectedProfile?.id === profile.id;
              const modelCount = profile.models_cache?.length ?? 0;
              return (
                <div
                  key={profile.id}
                  className={`provider-list-row ${isSelected ? 'active' : ''}`}
                >
                  <button
                    type="button"
                    className="provider-list-card"
                    disabled={effectiveDisabled}
                    onClick={() => {
                      setIsCreating(false);
                      setSelectedId(profile.id);
                      populateForm(profile);
                      setError('');
                      setMessage('');
                    }}
                  >
                    <div className="provider-list-card-top">
                      <strong>{profile.name}</strong>
                      <span className={`provider-status-pill ${status.tone}`}>{status.label}</span>
                    </div>
                    <div className="provider-list-card-meta">
                      <span>
                        {PROVIDER_KIND_LABELS[profile.kind]}
                        {profile.builtin ? ` · ${tr('Predefinito', 'Built-in')}` : ''}
                      </span>
                      {modelCount > 0 && (
                        <span>
                          {modelCount} {tr('modelli', 'models')}
                        </span>
                      )}
                    </div>
                  </button>
                  {!profile.builtin && (
                    <button
                      type="button"
                      className="provider-list-delete"
                      aria-label={tr(`Elimina ${profile.name}`, `Delete ${profile.name}`)}
                      title={tr(`Elimina profilo ${profile.name}`, `Delete profile ${profile.name}`)}
                      disabled={effectiveDisabled}
                      onClick={() => {
                        setIsCreating(false);
                        setSelectedId(profile.id);
                        populateForm(profile);
                        setConfirmDeleteId(profile.id);
                        setError('');
                        setMessage('');
                      }}
                    >
                      <Trash2 size={14} />
                    </button>
                  )}
                </div>
              );
            })}
          </div>
        </aside>

        <form onSubmit={handleSaveProfile} className="provider-detail-pane">
          <div className="setup-subpanel-header">
            <div className="provider-detail-title">
              <h3>
                <Cpu size={15} />
                {isCreating
                  ? tr('Nuovo profilo AI', 'New AI profile')
                  : `${tr('Configura', 'Configure')}: ${selectedProfile?.name ?? tr('Profilo', 'Profile')}`}
              </h3>
              {activeDetailStatus && (
                <span className={`provider-status-pill ${activeDetailStatus.tone}`}>
                  {activeDetailStatus.label}
                </span>
              )}
            </div>
            {!isCreating && selectedProfile && !selectedProfile.builtin && (
              confirmDeleteId === selectedProfile.id ? (
                <div className="provider-delete-confirm">
                  <span>{tr(`Eliminare «${selectedProfile.name}»?`, `Delete "${selectedProfile.name}"?`)}</span>
                  <div className="integration-actions">
                    <button
                      type="button"
                      className="studio-remove"
                      disabled={effectiveDisabled}
                      onClick={() => handleDeleteProfile(selectedProfile)}
                    >
                      <Trash2 size={14} />
                      {tr('Conferma eliminazione', 'Confirm delete')}
                    </button>
                    <button
                      type="button"
                      className="text-button"
                      disabled={effectiveDisabled}
                      onClick={() => setConfirmDeleteId(null)}
                    >
                      {tr('Annulla', 'Cancel')}
                    </button>
                  </div>
                </div>
              ) : (
                <button
                  type="button"
                  className="studio-remove"
                  aria-label={tr(`Elimina profilo ${selectedProfile.name}`, `Delete profile ${selectedProfile.name}`)}
                  disabled={effectiveDisabled}
                  onClick={() => setConfirmDeleteId(selectedProfile.id)}
                >
                  <Trash2 size={14} />
                  {tr('Elimina profilo', 'Delete profile')}
                </button>
              )
            )}
            {!isCreating && selectedProfile && selectedProfile.builtin && (
              <div className="integration-actions">
                {(selectedProfile.has_api_key || selectedProfile.name !== 'OpenRouter') && (
                  <button
                    type="button"
                    className="secondary-button"
                    disabled={effectiveDisabled}
                    onClick={() => handleResetBuiltin(selectedProfile)}
                  >
                    <RotateCcw size={14} />
                    {tr('Azzera chiave e resetta', 'Clear key & reset')}
                  </button>
                )}
                <button
                  type="button"
                  className="studio-remove"
                  aria-label={tr(`Elimina profilo ${selectedProfile.name}`, `Delete profile ${selectedProfile.name}`)}
                  title={tr(
                    'Il profilo OpenRouter predefinito non può essere eliminato; usa Azzera per rimuovere la chiave salvata.',
                    'Built-in OpenRouter cannot be deleted; use Reset to clear saved key.',
                  )}
                  disabled
                >
                  <Trash2 size={14} />
                  {tr('Elimina profilo', 'Delete profile')}
                </button>
              </div>
            )}
          </div>

          <fieldset disabled={effectiveDisabled}>
            <div className={`provider-key-card ${needsOpenRouterKey ? 'needs-key' : ''}`}>
              <div className="provider-key-header">
                <span className="provider-key-title">
                  <KeyRound size={14} />
                  {kind === 'openrouter'
                    ? tr('Chiave API OpenRouter', 'OpenRouter API Key')
                    : tr('Chiave API', 'API Key')}
                </span>
                {selectedProfile?.has_api_key && !isCreating ? (
                  <span className="provider-status-pill ok">{tr('Salvata cifrata', 'Stored encrypted')}</span>
                ) : kind === 'openrouter' ? (
                  <span className="provider-status-pill warn">{tr('Richiesta', 'Required')}</span>
                ) : (
                  <span className="provider-status-pill neutral">{tr('Opzionale', 'Optional')}</span>
                )}
              </div>
              <div className="provider-key-input-wrap">
                <input
                  aria-label={tr('API Key profilo AI', 'AI profile API key')}
                  type={showApiKey ? 'text' : 'password'}
                  autoComplete="new-password"
                  value={apiKey}
                  placeholder={
                    selectedProfile?.has_api_key && !isCreating
                      ? tr('Salvata cifrata · incolla qui solo per sostituirla', 'Stored encrypted · paste here only to replace')
                      : kind === 'openrouter'
                        ? 'sk-or-v1-...'
                        : tr('Opzionale per Ollama / server locali', 'Optional for Ollama / local servers')
                  }
                  onChange={e => setApiKey(e.target.value)}
                />
                <button
                  type="button"
                  className="provider-key-toggle"
                  aria-label={showApiKey ? tr('Nascondi chiave API', 'Hide API key') : tr('Mostra chiave API', 'Show API key')}
                  title={showApiKey ? tr('Nascondi chiave API', 'Hide API key') : tr('Mostra chiave API', 'Show API key')}
                  onClick={() => setShowApiKey(prev => !prev)}
                >
                  {showApiKey ? <EyeOff size={15} /> : <Eye size={15} />}
                </button>
              </div>
              <div className="provider-key-footer">
                <small>
                  {kind === 'openrouter'
                    ? tr(
                        'Incolla la chiave da openrouter.ai/keys e premi «Salva profilo» per abilitare i modelli cloud.',
                        'Paste your key from openrouter.ai/keys and click "Save profile" to enable cloud models.',
                      )
                    : tr(
                        'Non necessaria per Ollama o LM Studio in locale; usala solo se il gateway richiede Bearer auth.',
                        'Not needed for local Ollama or LM Studio; only required if your gateway uses Bearer auth.',
                      )}
                </small>
                {selectedProfile?.has_api_key && !isCreating && (
                  <label className="setup-check">
                    <input
                      type="checkbox"
                      checked={clearApiKey}
                      onChange={e => setClearApiKey(e.target.checked)}
                    />
                    {tr('Rimuovi chiave salvata', 'Remove saved key')}
                  </label>
                )}
              </div>
            </div>

            <div className="setup-grid">
              <label>
                {tr('Nome profilo', 'Profile name')}
                <input
                  aria-label={tr('Nome profilo AI', 'AI profile name')}
                  required
                  value={name}
                  placeholder={tr('Es. Ollama Locale', 'e.g. Local Ollama')}
                  onChange={e => setName(e.target.value)}
                />
              </label>
              <label>
                {tr('Tipo / Dialetto HTTP', 'Type / HTTP Dialect')}
                <select
                  aria-label={tr('Tipo profilo AI', 'AI profile type')}
                  disabled={effectiveDisabled || Boolean(selectedProfile?.builtin && !isCreating)}
                  value={kind}
                  onChange={e => {
                    const nextKind = e.target.value as ProviderKind;
                    setKind(nextKind);
                    if (isCreating) {
                      setBaseUrl(DEFAULT_BASE_URL[nextKind]);
                    }
                  }}
                >
                  {(Object.keys(PROVIDER_KIND_LABELS) as ProviderKind[]).map(k => (
                    <option key={k} value={k}>
                      {PROVIDER_KIND_LABELS[k]}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                Base URL
                <input
                  aria-label={tr('Base URL profilo AI', 'AI profile base URL')}
                  required
                  disabled={effectiveDisabled || Boolean(selectedProfile?.builtin && !isCreating)}
                  value={baseUrl}
                  placeholder={DEFAULT_BASE_URL[kind]}
                  onChange={e => setBaseUrl(e.target.value)}
                />
                <small>
                  {tr(
                    'localhost / 127.0.0.1 / ::1 ammessi di default; LAN privata solo con opt-in piattaforma.',
                    'localhost / 127.0.0.1 / ::1 allowed by default; private LAN requires platform opt-in.',
                  )}
                </small>
              </label>
            </div>

            <div className="setup-actions">
              <button type="submit" className="primary-button" disabled={effectiveDisabled}>
                <Save size={15} />
                {isCreating ? tr('Crea profilo', 'Create profile') : tr('Salva profilo', 'Save profile')}
              </button>
              <button
                type="button"
                className="secondary-button"
                disabled={effectiveDisabled}
                onClick={handleTestConnection}
              >
                <Zap size={15} />
                {tr('Testa connessione & carica modelli', 'Test connection & discover models')}
              </button>
            </div>

            <details className="advanced-drawer">
              <summary>{tr('Opzioni avanzate (timeout, path, header custom, capacità)', 'Advanced options (timeout, paths, custom headers, capabilities)')}</summary>
              <div className="setup-grid">
                <label>
                  {tr('Timeout (secondi)', 'Timeout (seconds)')}
                  <input
                    aria-label={tr('Timeout profilo AI', 'AI profile timeout')}
                    type="number"
                    min={1}
                    max={300}
                    value={timeoutSeconds}
                    onChange={e => setTimeoutSeconds(Number(e.target.value))}
                  />
                </label>
                <label>
                  {tr('Temperatura predefinita', 'Default temperature')}
                  <input
                    aria-label={tr('Temperatura predefinita profilo AI', 'AI profile default temperature')}
                    type="number"
                    min={0}
                    max={2}
                    step={0.05}
                    value={defaultTemperature}
                    onChange={e => setDefaultTemperature(Number(e.target.value))}
                  />
                </label>
                <label>
                  {tr('Token massimi predefiniti', 'Default max tokens')}
                  <input
                    aria-label={tr('Max token profilo AI', 'AI profile max tokens')}
                    type="number"
                    min={1}
                    max={32768}
                    value={defaultMaxTokens}
                    onChange={e => setDefaultMaxTokens(Number(e.target.value))}
                  />
                </label>
                <label>
                  {tr('Path chat', 'Chat path')}
                  <input
                    aria-label={tr('Path chat profilo AI', 'AI profile chat path')}
                    value={chatPath}
                    onChange={e => setChatPath(e.target.value)}
                  />
                </label>
                <label>
                  {tr('Path embeddings', 'Embeddings path')}
                  <input
                    aria-label={tr('Path embeddings profilo AI', 'AI profile embeddings path')}
                    value={embeddingsPath}
                    onChange={e => setEmbeddingsPath(e.target.value)}
                  />
                </label>
                <label>
                  {tr('Path rerank', 'Rerank path')}
                  <input
                    aria-label={tr('Path rerank profilo AI', 'AI profile rerank path')}
                    value={rerankPath}
                    onChange={e => setRerankPath(e.target.value)}
                  />
                </label>
              </div>

              <label style={{ marginBottom: '12px' }}>
                {tr('Header HTTP custom (JSON cifrato per workspace)', 'Custom HTTP headers (workspace-encrypted JSON)')}
                <textarea
                  aria-label={tr('Header custom profilo AI', 'AI profile custom headers')}
                  rows={3}
                  value={headersJson}
                  onChange={e => setHeadersJson(e.target.value)}
                />
              </label>

              <div className="setup-grid">
                {(Object.keys(CAPABILITY_LABELS) as ProviderCapabilityKey[]).map(capKey => (
                  <label className="setup-check" key={capKey}>
                    <input
                      type="checkbox"
                      aria-label={tr(`Capacità ${CAPABILITY_LABELS[capKey]}`, `Capability ${CAPABILITY_LABELS[capKey]}`)}
                      checked={Boolean(capabilities[capKey])}
                      onChange={e =>
                        setCapabilities(prev => ({ ...prev, [capKey]: e.target.checked }))
                      }
                    />
                    {CAPABILITY_LABELS[capKey]}
                  </label>
                ))}
              </div>
            </details>
          </fieldset>

          {modelsCache.length > 0 && (
            <details className="advanced-drawer" open>
              <summary>{tr('Modelli scoperti sul profilo', 'Discovered profile models')} ({modelsCache.length})</summary>
              <div className="compact-filter-bar" style={{ marginBottom: '10px' }}>
                <label>
                  {tr('Assegna modello cliccato al ruolo', 'Assign clicked model to role')}
                  <select
                    aria-label={tr('Ruolo assegnazione modello scoperto', 'Target role for discovered model')}
                    value={modelAssignRole}
                    onChange={e => setModelAssignRole(e.target.value as RoleKey)}
                  >
                    {ROLE_META.map(r => (
                      <option key={r.key} value={r.key}>
                        {locale === 'it' ? r.labelIt : r.labelEn}
                      </option>
                    ))}
                  </select>
                </label>
              </div>
              <SearchablePicker
                compact
                items={discoveredPickerItems}
                selectedIds={
                  roles[`${modelAssignRole}_model`] ? [String(roles[`${modelAssignRole}_model`])] : []
                }
                disabled={effectiveDisabled}
                ariaLabel={tr('Modelli scoperti', 'Discovered models')}
                searchPlaceholder={tr('Filtra modelli scoperti (es. llama, llava, embed, rerank)…', 'Filter discovered models (e.g. llama, llava, embed, rerank)…')}
                categoryOrder={['chat', 'vision', 'embeddings', 'rerank', 'late_chunking']}
                onSelect={assignDiscoveredModel}
              />
            </details>
          )}
        </form>
      </div>

      <div className="setup-subpanel">
        <div className="setup-subpanel-header" style={{ marginBottom: '12px' }}>
          <h3>
            {tr('Assegnazione predefinita per ruolo', 'Default assignment per role')}{' '}
            {rolesDirty && (
              <span className="tag orange">{tr('Modifiche non salvate', 'Unsaved changes')}</span>
            )}
          </h3>
          <button
            type="button"
            className="primary-button"
            disabled={effectiveDisabled}
            onClick={handleSaveRoles}
          >
            <Save size={14} />
            {tr('Salva ruoli predefiniti', 'Save default roles')}
          </button>
        </div>
        <div className="provider-roles-grid">
          {ROLE_META.map(({ key, labelIt, labelEn, cap }) => {
            const label = locale === 'it' ? labelIt : labelEn;
            const pidKey = `${key}_provider_id` as keyof RoleDefaults;
            const modelKey = `${key}_model` as keyof RoleDefaults;
            const activePid = roles[pidKey] ?? '';
            const chosenProfile = profiles.find(p => p.id === (activePid || 'openrouter'));
            const capWarning = chosenProfile && !chosenProfile.capabilities?.[cap];
            const listId = `role-models-${key}`;
            return (
              <div key={key} className="provider-role-card">
                <div className="provider-role-title">
                  {renderRoleIcon(key)}
                  <span>{label}</span>
                </div>
                <label>
                  {tr('Profilo predefinito', 'Default profile')}
                  <select
                    aria-label={tr(`Profilo predefinito ${label}`, `Default profile ${label}`)}
                    disabled={effectiveDisabled}
                    value={activePid}
                    onChange={e => {
                      const nextPid = e.target.value || null;
                      setRoles(prev => ({
                        ...prev,
                        [pidKey]: nextPid,
                        ...(nextPid !== prev[pidKey] ? { [modelKey]: null } : {}),
                      }));
                      setRolesDirty(true);
                    }}
                  >
                    <option value="">OpenRouter ({tr('predefinito', 'default')})</option>
                    {profiles
                      .filter(p => p.id !== 'openrouter')
                      .map(p => (
                        <option key={p.id} value={p.id}>
                          {p.name} ({PROVIDER_KIND_LABELS[p.kind]})
                        </option>
                      ))}
                  </select>
                </label>
                <label>
                  {tr('Modello predefinito', 'Default model')}
                  <input
                    aria-label={tr(`Modello predefinito ${label}`, `Default model ${label}`)}
                    disabled={effectiveDisabled}
                    list={listId}
                    value={roles[modelKey] ?? ''}
                    placeholder={tr('Default profilo / ambiente', 'Profile / env default')}
                    onChange={e => {
                      setRoles(prev => ({ ...prev, [modelKey]: e.target.value || null }));
                      setRolesDirty(true);
                    }}
                  />
                  <datalist id={listId}>
                    {(chosenProfile?.models_cache ?? []).map(m => (
                      <option key={m.id} value={m.id} />
                    ))}
                  </datalist>
                </label>
                {capWarning && (
                  <small style={{ color: 'var(--warning-ink)' }}>
                    {tr(
                      `Attenzione: il profilo «${chosenProfile.name}» non dichiara la capacità ${CAPABILITY_LABELS[cap]}.`,
                      `Warning: profile «${chosenProfile.name}» does not advertise capability ${CAPABILITY_LABELS[cap]}.`,
                    )}
                  </small>
                )}
              </div>
            );
          })}
        </div>

        <details className="advanced-drawer" style={{ marginTop: '14px' }}>
          <summary>
            {tr('Opzioni avanzate generazione & embedding', 'Advanced generation & embedding options')}
          </summary>
          <div className="setup-grid">
            <label>
              {tr('Reasoning OpenRouter', 'OpenRouter reasoning')}
              <select
                aria-label="Reasoning OpenRouter"
                disabled={effectiveDisabled}
                value={aiSettings.reasoning}
                onChange={e => {
                  setAiSettings(prev => ({
                    ...prev,
                    reasoning: e.target.value as WorkspaceAISettings['reasoning'],
                  }));
                  setAiSettingsDirty(true);
                }}
              >
                <option value="false">{tr('Disattivo (false)', 'Disabled (false)')}</option>
                <option value="default">{tr('Predefinito modello (default)', 'Model default')}</option>
                <option value="true">{tr('Attivo (true)', 'Enabled (true)')}</option>
              </select>
            </label>
            <label>
              {tr('Token output max (opzionale)', 'Max output tokens (optional)')}
              <input
                aria-label="Token output max avanzati"
                type="number"
                min={128}
                max={32768}
                disabled={effectiveDisabled}
                value={aiSettings.max_output_tokens ?? ''}
                placeholder={tr('Default profilo', 'Profile default')}
                onChange={e => {
                  const raw = e.target.value.trim();
                  setAiSettings(prev => ({
                    ...prev,
                    max_output_tokens: raw ? Number(raw) : null,
                  }));
                  setAiSettingsDirty(true);
                }}
              />
            </label>
            <label>
              {tr('Budget token totali run', 'Total run token budget')}
              <input
                aria-label="Budget token totali run"
                type="number"
                min={2000}
                max={500000}
                disabled={effectiveDisabled}
                value={aiSettings.max_total_tokens}
                onChange={e => {
                  setAiSettings(prev => ({
                    ...prev,
                    max_total_tokens: Number(e.target.value) || 40000,
                  }));
                  setAiSettingsDirty(true);
                }}
              />
            </label>
            <label>
              {tr('Allowlist provider OpenRouter', 'OpenRouter provider allowlist')}
              <input
                aria-label={tr('Allowlist provider OpenRouter', 'OpenRouter provider allowlist')}
                disabled={effectiveDisabled}
                value={aiSettings.openrouter_providers}
                placeholder={tr('es. deepinfra,together (vuoto = auto)', 'e.g. deepinfra,together (empty = auto)')}
                onChange={e => {
                  setAiSettings(prev => ({ ...prev, openrouter_providers: e.target.value }));
                  setAiSettingsDirty(true);
                }}
              />
            </label>
            <label>
              {tr('Dimensioni embedding (opzionale)', 'Embedding dimensions (optional)')}
              <input
                aria-label={tr('Dimensioni embedding avanzate', 'Advanced embedding dimensions')}
                type="number"
                min={1}
                max={65536}
                disabled={effectiveDisabled}
                value={aiSettings.embedding_dimensions ?? ''}
                placeholder={tr('Auto / rilevato', 'Auto / detected')}
                onChange={e => {
                  const raw = e.target.value.trim();
                  setAiSettings(prev => ({
                    ...prev,
                    embedding_dimensions: raw ? Number(raw) : null,
                  }));
                  setAiSettingsDirty(true);
                }}
              />
            </label>
            <label>
              {tr('Modalità multimodale embedding', 'Embedding multimodal mode')}
              <select
                aria-label={tr('Modalità multimodale embedding', 'Embedding multimodal mode')}
                disabled={effectiveDisabled}
                value={aiSettings.embedding_multimodal_mode}
                onChange={e => {
                  setAiSettings(prev => ({
                    ...prev,
                    embedding_multimodal_mode: e.target.value as WorkspaceAISettings['embedding_multimodal_mode'],
                  }));
                  setAiSettingsDirty(true);
                }}
              >
                <option value="text">{tr('Solo testo (text)', 'Text only (text)')}</option>
                <option value="image">{tr('Solo immagini (image)', 'Image only (image)')}</option>
                <option value="joint">{tr('Testo + immagini (joint)', 'Text + image (joint)')}</option>
              </select>
            </label>
            <label>
              {tr('Template query embedding', 'Embedding query template')}
              <input
                aria-label="Template query embedding"
                disabled={effectiveDisabled}
                value={aiSettings.embedding_query_template ?? ''}
                placeholder={tr('Vuoto = default modello (usa {})', 'Empty = model default (use {})')}
                onChange={e => {
                  const val = e.target.value;
                  setAiSettings(prev => ({
                    ...prev,
                    embedding_query_template: val ? val : null,
                  }));
                  setAiSettingsDirty(true);
                }}
              />
            </label>
            <label>
              {tr('Chiamate max embedding per indice', 'Max embedding calls per index')}
              <input
                aria-label={tr('Chiamate max embedding per indice', 'Max embedding calls per index')}
                type="number"
                min={1}
                max={10000}
                disabled={effectiveDisabled}
                value={aiSettings.embedding_max_calls ?? ''}
                placeholder="500"
                onChange={e => {
                  const raw = e.target.value.trim();
                  setAiSettings(prev => ({
                    ...prev,
                    embedding_max_calls: raw ? Number(raw) : null,
                  }));
                  setAiSettingsDirty(true);
                }}
              />
            </label>
            <label>
              {tr('Budget token max embedding per indice', 'Max embedding token budget per index')}
              <input
                aria-label={tr('Budget token max embedding per indice', 'Max embedding token budget per index')}
                type="number"
                min={1000}
                max={50000000}
                step={10000}
                disabled={effectiveDisabled}
                value={aiSettings.embedding_max_tokens ?? ''}
                placeholder="5000000"
                onChange={e => {
                  const raw = e.target.value.trim();
                  setAiSettings(prev => ({
                    ...prev,
                    embedding_max_tokens: raw ? Number(raw) : null,
                  }));
                  setAiSettingsDirty(true);
                }}
              />
            </label>
            <label className="setup-check">
              <input
                type="checkbox"
                aria-label={tr('Invia dimensions nelle richieste embedding', 'Send dimensions in embedding requests')}
                disabled={effectiveDisabled}
                checked={aiSettings.embedding_send_dimensions}
                onChange={e => {
                  setAiSettings(prev => ({ ...prev, embedding_send_dimensions: e.target.checked }));
                  setAiSettingsDirty(true);
                }}
              />
              {tr('Invia parametro dimensions (MRL)', 'Send dimensions parameter (MRL)')}
            </label>
          </div>
          <div className="setup-actions" style={{ marginTop: '8px', marginBottom: 0 }}>
            <button
              type="button"
              className="secondary-button"
              disabled={effectiveDisabled}
              onClick={handleSaveAiSettings}
            >
              <Save size={14} />
              {tr('Salva opzioni avanzate', 'Save advanced options')}
            </button>
          </div>
        </details>
      </div>
    </section>
  );
}
