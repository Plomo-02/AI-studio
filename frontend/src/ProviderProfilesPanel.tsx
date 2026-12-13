import { useEffect, useMemo, useState } from 'react';
import { Check, Cpu, Plus, RefreshCw, Save, Trash2, Zap } from 'lucide-react';
import { api } from './api';
import { detectLocalOllama } from './ollamaDetect';
import { SearchablePicker } from './SearchablePicker';
import { useUIPreferences } from './uiPreferences';
import {
  CAPABILITY_LABELS,
  DEFAULT_WORKSPACE_AI_SETTINGS,
  discoveredModelsToPickerItems,
  PROVIDER_KIND_LABELS,
  providerToPickerItems,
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
  const [selectedId, setSelectedId] = useState<string>('openrouter');
  const [isCreating, setIsCreating] = useState(false);

  const [name, setName] = useState('');
  const [kind, setKind] = useState<ProviderKind>('ollama');
  const [baseUrl, setBaseUrl] = useState(DEFAULT_BASE_URL.ollama);
  const [apiKey, setApiKey] = useState('');
  const [clearApiKey, setClearApiKey] = useState(false);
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

  async function loadAll(preserveSelection = true) {
    const [loadedProfiles, loadedRoles, loadedAiSettings] = await Promise.all([
      api.get<AIProviderProfile[]>('/api/providers'),
      api.get<RoleDefaults>('/api/providers/roles'),
      api.get<WorkspaceAISettings>('/api/providers/settings').catch(() => DEFAULT_WORKSPACE_AI_SETTINGS),
    ]);
    setProfiles(loadedProfiles);
    setRoles(loadedRoles);
    setAiSettings(loadedAiSettings);
    setAiSettingsDirty(false);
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

  async function handleSaveRoles() {
    await runAction(tr('Salvataggio ruoli', 'Saving roles'), async () => {
      const saved = await api.put<RoleDefaults>('/api/providers/roles', roles);
      setRoles(saved);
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

  const profilePickerItems = useMemo(() => providerToPickerItems(profiles), [profiles]);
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
    setMessage(
      tr(
        `Modello «${modelId}» assegnato al ruolo ${roleLabel}. Premi «Salva ruoli predefiniti» per confermare.`,
        `Model "${modelId}" assigned to ${roleLabel}. Click "Save default roles" to apply.`,
      ),
    );
  }

  return (
    <section className="panel setup-card" aria-label={tr('Registro Profili AI', 'AI Provider Registry')}>
      <div className="setup-heading">
        <div>
          <span className="eyebrow">{tr('00 / PROFILI AI MULTI-DIALETTO', '00 / MULTI-DIALECT AI PROFILES')}</span>
          <h2>{tr('Provider locali, OpenAI-compatible e OpenRouter.', 'Local providers, OpenAI-compatible & OpenRouter.')}</h2>
          <p>
            {tr(
              'Registra Ollama, vLLM, LM Studio o gateway compatibili con segreti cifrati per workspace, scopri i modelli disponibili e assegna un profilo diverso per ogni ruolo.',
              'Register Ollama, vLLM, LM Studio or compatible gateways with workspace-encrypted secrets, discover available models, and assign a profile per role.',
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
                await loadAll(true);
                setSelectedId(res.profile.id);
                setIsCreating(false);
                await onChanged?.();
                setMessage(
                  tr(
                    `Ollama locale collegato su 127.0.0.1:11434 (${res.models_count} modelli rilevati) e assegnato ai ruoli predefiniti.`,
                    `Local Ollama connected at 127.0.0.1:11434 (${res.models_count} models detected) and assigned to default roles.`,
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
              runAction(tr('Aggiornamento profili', 'Refresh profiles'), async () => {
                await loadAll(true);
              })
            }
          >
            <RefreshCw size={14} />
            {tr('Aggiorna', 'Refresh')}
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

      <div className="setup-subpanel" style={{ marginBottom: '18px' }}>
        <h3 style={{ marginBottom: '10px' }}>{tr('Profili salvati', 'Saved profiles')} ({profiles.length})</h3>
        <SearchablePicker
          compact
          items={profilePickerItems}
          selectedIds={isCreating ? [] : selectedProfile ? [selectedProfile.id] : []}
          disabled={effectiveDisabled}
          ariaLabel="Profili AI salvati"
          searchPlaceholder={tr('Cerca profilo (es. Ollama, vLLM, OpenRouter)…', 'Search profile (e.g. Ollama, vLLM, OpenRouter)…')}
          categoryOrder={['openrouter', 'ollama', 'openai_compatible']}
          onSelect={id => {
            const found = profiles.find(p => p.id === id);
            if (!found) return;
            setIsCreating(false);
            setSelectedId(found.id);
            populateForm(found);
            setError('');
            setMessage('');
          }}
        />
      </div>

      <form onSubmit={handleSaveProfile} className="setup-subpanel" style={{ marginBottom: '20px' }}>
        <div className="setup-subpanel-header" style={{ marginBottom: '12px' }}>
          <h3>
            <Cpu size={14} style={{ marginRight: '6px', verticalAlign: 'text-bottom' }} />
            {isCreating
              ? tr('Nuovo profilo AI', 'New AI profile')
              : `${tr('Configura', 'Configure')}: ${selectedProfile?.name ?? tr('Profilo', 'Profile')}`}
          </h3>
          {!isCreating && selectedProfile && !selectedProfile.builtin && (
            confirmDeleteId === selectedProfile.id ? (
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
        </div>

        <fieldset disabled={effectiveDisabled}>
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
            <summary>{tr('Opzioni avanzate (API key, header custom, path, capacità)', 'Advanced options (API key, custom headers, paths, capabilities)')}</summary>
            <div className="setup-grid">
              <label>
                {tr('Chiave API (opzionale)', 'API Key (optional)')}
                <input
                  aria-label={tr('API Key profilo AI', 'AI profile API key')}
                  type="password"
                  autoComplete="new-password"
                  value={apiKey}
                  placeholder={
                    selectedProfile?.has_api_key && !isCreating
                      ? tr('Salvata cifrata · inserisci solo per sostituire', 'Stored encrypted · enter only to replace')
                      : tr('Opzionale per Ollama / server locali', 'Optional for Ollama / local servers')
                  }
                  onChange={e => setApiKey(e.target.value)}
                />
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
              </label>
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
          <details className="advanced-drawer" open style={{ marginTop: '14px' }}>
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

      <div className="setup-subpanel">
        <div className="setup-subpanel-header" style={{ marginBottom: '12px' }}>
          <h3>{tr('Assegnazione predefinita per ruolo', 'Default assignment per role')}</h3>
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
        <div className="setup-grid">
          {ROLE_META.map(({ key, labelIt, labelEn, cap }) => {
            const label = locale === 'it' ? labelIt : labelEn;
            const pidKey = `${key}_provider_id` as keyof RoleDefaults;
            const modelKey = `${key}_model` as keyof RoleDefaults;
            const activePid = roles[pidKey] ?? '';
            const chosenProfile = profiles.find(p => p.id === (activePid || 'openrouter'));
            const capWarning = chosenProfile && !chosenProfile.capabilities?.[cap];
            const listId = `role-models-${key}`;
            return (
              <div key={key} className="decision-connection-item" style={{ flexDirection: 'column', alignItems: 'stretch' }}>
                <strong>{label}</strong>
                <label>
                  {tr('Profilo predefinito', 'Default profile')}
                  <select
                    aria-label={tr(`Profilo predefinito ${label}`, `Default profile ${label}`)}
                    disabled={effectiveDisabled}
                    value={activePid}
                    onChange={e =>
                      setRoles(prev => ({ ...prev, [pidKey]: e.target.value || null }))
                    }
                  >
                    <option value="">OpenRouter ({tr('predefinito', 'default')})</option>
                    {profiles.map(p => (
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
                    onChange={e =>
                      setRoles(prev => ({ ...prev, [modelKey]: e.target.value || null }))
                    }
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
                aria-label="Dimensioni embedding avanzate"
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
