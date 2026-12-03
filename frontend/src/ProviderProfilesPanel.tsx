import { useEffect, useMemo, useState } from 'react';
import { Check, Cpu, Plus, RefreshCw, Save, Trash2, Zap } from 'lucide-react';
import { api } from './api';
import { SearchablePicker } from './SearchablePicker';
import {
  CAPABILITY_LABELS,
  discoveredModelsToPickerItems,
  PROVIDER_KIND_LABELS,
  providerToPickerItems,
  type AIProviderProfile,
  type DiscoveredModel,
  type ProviderCapabilities,
  type ProviderCapabilityKey,
  type ProviderKind,
  type RoleDefaults,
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

const ROLE_META: { key: RoleKey; label: string; cap: ProviderCapabilityKey }[] = [
  { key: 'generation', label: 'Generazione & Agenti', cap: 'chat' },
  { key: 'embedding', label: 'Embedding', cap: 'embeddings' },
  { key: 'vision', label: 'Vision & Parsing', cap: 'vision' },
  { key: 'rerank', label: 'Rerank', cap: 'rerank' },
];

export function ProviderProfilesPanel({
  disabled = false,
  onChanged,
}: {
  disabled?: boolean;
  onChanged?: () => void | Promise<void>;
}) {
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
    const [loadedProfiles, loadedRoles] = await Promise.all([
      api.get<AIProviderProfile[]>('/api/providers'),
      api.get<RoleDefaults>('/api/providers/roles'),
    ]);
    setProfiles(loadedProfiles);
    setRoles(loadedRoles);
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
      setError(e instanceof Error ? e.message : 'Errore caricamento profili AI'),
    );
  }, []);

  function parseHeadersInput(): Record<string, string> {
    const trimmed = headersJson.trim();
    if (!trimmed) return {};
    let parsed: unknown;
    try {
      parsed = JSON.parse(trimmed);
    } catch {
      throw new Error('Gli header personalizzati devono essere un oggetto JSON valido.');
    }
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
      throw new Error('Gli header personalizzati devono essere un oggetto JSON chiave-valore.');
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
      throw new Error('Seleziona un profilo AI');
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
      setError(e instanceof Error ? e.message : 'Operazione sui profili AI non riuscita.');
    } finally {
      setBusy('');
    }
  }

  async function handleSaveProfile(e: React.FormEvent) {
    e.preventDefault();
    await runAction('Salvataggio profilo', async () => {
      const saved = await saveCurrentProfile();
      setMessage(`Profilo «${saved.name}» salvato.`);
    });
  }

  async function handleTestConnection() {
    await runAction('Discovery modelli', async () => {
      const target = isCreating ? await saveCurrentProfile() : selectedProfile;
      if (!target) throw new Error('Seleziona o crea un profilo AI prima di testarlo.');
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
        `Connessione riuscita (${res.source}): ${res.models.length} modelli caricati e capacità aggiornate.`,
      );
      await onChanged?.();
    });
  }

  async function handleDeleteProfile(profile: AIProviderProfile) {
    await runAction('Eliminazione profilo', async () => {
      await api.delete(`/api/providers/${profile.id}`);
      setConfirmDeleteId(null);
      setIsCreating(false);
      await loadAll(false);
      setMessage(`Profilo «${profile.name}» eliminato.`);
      await onChanged?.();
    });
  }

  async function handleSaveRoles() {
    await runAction('Salvataggio ruoli', async () => {
      const saved = await api.put<RoleDefaults>('/api/providers/roles', roles);
      setRoles(saved);
      setMessage('Ruoli predefiniti del workspace salvati.');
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
    setRoles(prev => ({
      ...prev,
      [`${modelAssignRole}_provider_id`]: providerId,
      [`${modelAssignRole}_model`]: modelId,
    }));
    setMessage(
      `Modello «${modelId}» assegnato al ruolo ${ROLE_META.find(r => r.key === modelAssignRole)?.label}. Premi «Salva ruoli predefiniti» per confermare.`,
    );
  }

  return (
    <section className="panel setup-card" aria-label="Registro Profili AI">
      <div className="setup-heading">
        <div>
          <span className="eyebrow">00 / PROFILI AI MULTI-DIALETTO</span>
          <h2>Provider locali, OpenAI-compatible e OpenRouter.</h2>
          <p>
            Registra Ollama, vLLM, LM Studio o gateway compatibili con segreti cifrati per workspace,
            scopri i modelli disponibili e assegna un profilo diverso per ogni ruolo.
          </p>
        </div>
        <div className="integration-actions">
          <button
            type="button"
            className="primary-button"
            disabled={effectiveDisabled}
            onClick={() =>
              runAction('Rilevamento Ollama locale', async () => {
                const res = await api<{
                  detected: boolean;
                  models_count: number;
                  profile: AIProviderProfile;
                  roles: RoleDefaults;
                }>('/api/providers/detect-ollama', {});
                await loadAll(true);
                setSelectedId(res.profile.id);
                setIsCreating(false);
                await onChanged?.();
                setMessage(
                  `Ollama locale collegato (${res.models_count} modelli rilevati) e assegnato ai ruoli predefiniti.`,
                );
              })
            }
          >
            <Zap size={14} />
            Rileva Ollama locale (1-click)
          </button>
          <button
            type="button"
            className="secondary-button"
            disabled={effectiveDisabled}
            onClick={() =>
              runAction('Aggiornamento profili', async () => {
                await loadAll(true);
              })
            }
          >
            <RefreshCw size={14} />
            Aggiorna
          </button>
          <button
            type="button"
            className="secondary-button"
            disabled={effectiveDisabled}
            onClick={startCreate}
          >
            <Plus size={14} />
            Nuovo profilo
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
        <h3 style={{ marginBottom: '10px' }}>Profili salvati ({profiles.length})</h3>
        <SearchablePicker
          compact
          items={profilePickerItems}
          selectedIds={isCreating ? [] : selectedProfile ? [selectedProfile.id] : []}
          disabled={effectiveDisabled}
          ariaLabel="Profili AI salvati"
          searchPlaceholder="Cerca profilo (es. Ollama, vLLM, OpenRouter)…"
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
              ? 'Nuovo profilo AI'
              : `Configura: ${selectedProfile?.name ?? 'Profilo'}`}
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
                  Conferma eliminazione
                </button>
                <button
                  type="button"
                  className="text-button"
                  disabled={effectiveDisabled}
                  onClick={() => setConfirmDeleteId(null)}
                >
                  Annulla
                </button>
              </div>
            ) : (
              <button
                type="button"
                className="studio-remove"
                aria-label={`Elimina profilo ${selectedProfile.name}`}
                disabled={effectiveDisabled}
                onClick={() => setConfirmDeleteId(selectedProfile.id)}
              >
                <Trash2 size={14} />
                Elimina profilo
              </button>
            )
          )}
        </div>

        <fieldset disabled={effectiveDisabled}>
          <div className="setup-grid">
            <label>
              Nome profilo
              <input
                aria-label="Nome profilo AI"
                required
                value={name}
                placeholder="Es. Ollama Locale"
                onChange={e => setName(e.target.value)}
              />
            </label>
            <label>
              Tipo / Dialetto HTTP
              <select
                aria-label="Tipo profilo AI"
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
                aria-label="Base URL profilo AI"
                required
                disabled={effectiveDisabled || Boolean(selectedProfile?.builtin && !isCreating)}
                value={baseUrl}
                placeholder={DEFAULT_BASE_URL[kind]}
                onChange={e => setBaseUrl(e.target.value)}
              />
              <small>
                localhost / 127.0.0.1 / ::1 ammessi di default; LAN privata solo con opt-in piattaforma.
              </small>
            </label>
          </div>

          <div className="setup-actions">
            <button type="submit" className="primary-button" disabled={effectiveDisabled}>
              <Save size={15} />
              {isCreating ? 'Crea profilo' : 'Salva profilo'}
            </button>
            <button
              type="button"
              className="secondary-button"
              disabled={effectiveDisabled}
              onClick={handleTestConnection}
            >
              <Zap size={15} />
              Testa connessione &amp; carica modelli
            </button>
          </div>

          <details className="advanced-drawer">
            <summary>Opzioni avanzate (API key, header custom, path, capacità)</summary>
            <div className="setup-grid">
              <label>
                Chiave API (opzionale)
                <input
                  aria-label="API Key profilo AI"
                  type="password"
                  autoComplete="new-password"
                  value={apiKey}
                  placeholder={
                    selectedProfile?.has_api_key && !isCreating
                      ? 'Salvata cifrata · inserisci solo per sostituire'
                      : 'Opzionale per Ollama / server locali'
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
                    Rimuovi chiave salvata
                  </label>
                )}
              </label>
              <label>
                Timeout (secondi)
                <input
                  aria-label="Timeout profilo AI"
                  type="number"
                  min={1}
                  max={300}
                  value={timeoutSeconds}
                  onChange={e => setTimeoutSeconds(Number(e.target.value))}
                />
              </label>
              <label>
                Temperatura predefinita
                <input
                  aria-label="Temperatura predefinita profilo AI"
                  type="number"
                  min={0}
                  max={2}
                  step={0.05}
                  value={defaultTemperature}
                  onChange={e => setDefaultTemperature(Number(e.target.value))}
                />
              </label>
              <label>
                Token massimi predefiniti
                <input
                  aria-label="Max token profilo AI"
                  type="number"
                  min={1}
                  max={32768}
                  value={defaultMaxTokens}
                  onChange={e => setDefaultMaxTokens(Number(e.target.value))}
                />
              </label>
              <label>
                Path chat
                <input
                  aria-label="Path chat profilo AI"
                  value={chatPath}
                  onChange={e => setChatPath(e.target.value)}
                />
              </label>
              <label>
                Path embeddings
                <input
                  aria-label="Path embeddings profilo AI"
                  value={embeddingsPath}
                  onChange={e => setEmbeddingsPath(e.target.value)}
                />
              </label>
              <label>
                Path rerank
                <input
                  aria-label="Path rerank profilo AI"
                  value={rerankPath}
                  onChange={e => setRerankPath(e.target.value)}
                />
              </label>
            </div>

            <label style={{ marginBottom: '12px' }}>
              Header HTTP custom (JSON cifrato per workspace)
              <textarea
                aria-label="Header custom profilo AI"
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
                    aria-label={`Capacità ${CAPABILITY_LABELS[capKey]}`}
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
            <summary>Modelli scoperti sul profilo ({modelsCache.length})</summary>
            <div className="compact-filter-bar" style={{ marginBottom: '10px' }}>
              <label>
                Assegna modello cliccato al ruolo
                <select
                  aria-label="Ruolo assegnazione modello scoperto"
                  value={modelAssignRole}
                  onChange={e => setModelAssignRole(e.target.value as RoleKey)}
                >
                  {ROLE_META.map(r => (
                    <option key={r.key} value={r.key}>
                      {r.label}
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
              ariaLabel="Modelli scoperti"
              searchPlaceholder="Filtra modelli scoperti (es. llama, llava, embed, rerank)…"
              categoryOrder={['chat', 'vision', 'embeddings', 'rerank', 'late_chunking']}
              onSelect={assignDiscoveredModel}
            />
          </details>
        )}
      </form>

      <div className="setup-subpanel">
        <div className="setup-subpanel-header" style={{ marginBottom: '12px' }}>
          <h3>Assegnazione predefinita per ruolo</h3>
          <button
            type="button"
            className="primary-button"
            disabled={effectiveDisabled}
            onClick={handleSaveRoles}
          >
            <Save size={14} />
            Salva ruoli predefiniti
          </button>
        </div>
        <div className="setup-grid">
          {ROLE_META.map(({ key, label, cap }) => {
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
                  Profilo predefinito
                  <select
                    aria-label={`Profilo predefinito ${label}`}
                    disabled={effectiveDisabled}
                    value={activePid}
                    onChange={e =>
                      setRoles(prev => ({ ...prev, [pidKey]: e.target.value || null }))
                    }
                  >
                    <option value="">OpenRouter (predefinito)</option>
                    {profiles.map(p => (
                      <option key={p.id} value={p.id}>
                        {p.name} ({PROVIDER_KIND_LABELS[p.kind]})
                      </option>
                    ))}
                  </select>
                </label>
                <label>
                  Modello predefinito
                  <input
                    aria-label={`Modello predefinito ${label}`}
                    disabled={effectiveDisabled}
                    list={listId}
                    value={roles[modelKey] ?? ''}
                    placeholder="Default profilo / ambiente"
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
                  <small style={{ color: '#a06137' }}>
                    Attenzione: il profilo «{chosenProfile.name}» non dichiara la capacità {CAPABILITY_LABELS[cap]}.
                  </small>
                )}
              </div>
            );
          })}
        </div>
      </div>
    </section>
  );
}
