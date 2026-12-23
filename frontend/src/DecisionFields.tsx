import { useEffect, useState } from 'react';
import { Plus, Trash2 } from 'lucide-react';
import { api } from './api';
import {
  checkRerankProviderCapability,
  resolveEffectiveProvider,
  type AIProviderProfile,
  type RerankMode,
  type RoleDefaults,
} from './providerCapabilities';
import { ProviderOverrideField } from './ProviderOverrideField';
import { StringListInput } from './StringListInput';
import { useUIPreferences } from './uiPreferences';

type Props = { kind: string; value: Record<string, unknown>; onChange: (key: string, value: unknown) => void; disabled: boolean; model: string; onRegistryChange?: () => void };
type Connection = { id: string; name: string; provider: string };
export function RouterFields({ kind, value, onChange, disabled, model, onRegistryChange }: Props) {
  const { locale, tr } = useUIPreferences();
  const [connections, setConnections] = useState<Connection[]>([]), [error, setError] = useState(''), [busy, setBusy] = useState(false), [showForm, setShowForm] = useState(false);
  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null);
  const [name, setName] = useState(''), [url, setUrl] = useState(''), [token, setToken] = useState('');
  const provider = String(value.mode ?? 'llm'), isDecision = ['jev', 'laya'].includes(provider);
  const providerConnections = connections.filter(c => c.provider === provider);
  const selected = providerConnections.find(c => c.id === value.connection_id);
  useEffect(() => { setName(''); setUrl(''); setToken(''); setShowForm(false); setConfirmDeleteId(null); }, [provider]);
  useEffect(() => { setConfirmDeleteId(null); }, [value.connection_id]);
  useEffect(() => { api<Connection[]>('/api/decisions/connections').then(setConnections).catch(e => setError(e.message)); }, []);
  const field = (key: string, label: string, placeholder = '') => <label>{label}<input aria-label={label} disabled={disabled} placeholder={placeholder} value={String(value[key] ?? '')} onChange={e => onChange(key, e.target.value || null)}/></label>;
  const number = (key: string, label: string, fallback: number) => <label>{label}<input type="number" min="0" max="1" step="0.05" aria-label={label} disabled={disabled} value={Number(value[key] ?? fallback)} onChange={e => onChange(key, Number(e.target.value))}/></label>;
  async function create() { setBusy(true); setError(''); setConfirmDeleteId(null); try { const result = await api<Connection>('/api/decisions/connections', { name: name || provider, provider, url: url || (provider === 'jev' ? 'https://api.typesafe.ai/v1/systemone' : 'http://127.0.0.1:8001/v1/systemone'), token }); setConnections(await api<Connection[]>('/api/decisions/connections')); onChange('connection_id', result.id); setToken(''); setShowForm(false); onRegistryChange?.(); } catch (e) { setError((e as Error).message); } finally { setBusy(false); } }
  async function removeSelected() {
    if (!selected) return;
    const removed = selected;
    setBusy(true);
    setError('');
    try {
      await api.delete<{ deleted: boolean }>(`/api/decisions/connections/${removed.id}`);
      setConnections(previous => previous.filter(c => c.id !== removed.id));
      setConfirmDeleteId(null);
      onChange('connection_id', null);
      onRegistryChange?.();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return <><label>{tr('Istruzione della decisione', 'Decision prompt')}<textarea aria-label={tr('Istruzione della decisione', 'Decision prompt')} rows={5} disabled={disabled} maxLength={12000} value={String(value.prompt ?? '')} onChange={e => onChange('prompt', e.target.value)}/></label><label>{tr('Come decidere', 'Decision method')}<select aria-label={tr('Come decidere', 'Decision method')} disabled={disabled} value={provider} onChange={e => { onChange('mode', e.target.value); onChange('connection_id', null); onChange('decision_model', e.target.value === 'laya' ? 'multilingual' : 'jev-latest'); }}>{kind !== 'decision' && <><option value="llm">{tr('Modello generativo · Provider AI', 'Generative model · AI Provider')}</option><option value="keywords">{tr('Parole chiave · locale', 'Keywords · local')}</option></>}<option value="jev">Jev · TypeSafe System One</option><option value="laya">{tr('Laya · server locale', 'Laya · local server')}</option></select></label>
    {isDecision ? <>
      <label>{tr('Connessione decision model', 'Decision model connection')}
        <select aria-label={tr('Connessione decision model', 'Decision model connection')} disabled={disabled || busy} value={String(value.connection_id ?? '')} onChange={e => onChange('connection_id', e.target.value || null)}>
          <option value="">{tr('Configura una connessione…', 'Configure a connection…')}</option>
          {!!value.connection_id && !selected && <option value={String(value.connection_id)}>{tr('Connessione assente in questo workspace', 'Connection missing in this workspace')}</option>}
          {providerConnections.map(c => <option key={c.id} value={c.id}>{c.name}</option>)}
        </select>
      </label>
      {field('decision_model', tr('Modello decisionale', 'Decision model'), provider === 'jev' ? 'jev-latest' : 'multilingual')}
      <div className="integration-actions">
        <button type="button" className="secondary-button" disabled={disabled || busy} onClick={() => { setConfirmDeleteId(null); setShowForm(!showForm); }}><Plus size={14}/>{tr('Collega', 'Connect')} {provider === 'jev' ? 'Jev' : 'Laya'}</button>
        {selected && confirmDeleteId !== selected.id && <button type="button" className="studio-remove" aria-label={tr(`Elimina connessione ${selected.name}`, `Delete connection ${selected.name}`)} disabled={disabled || busy} onClick={() => setConfirmDeleteId(selected.id)}><Trash2 size={14}/>{tr('Elimina connessione', 'Delete connection')}</button>}
      </div>
      {selected && confirmDeleteId === selected.id && (
        <div className="integration-confirm" role="group" aria-label={tr(`Conferma eliminazione ${selected.name}`, `Confirm delete ${selected.name}`)}>
          <span>{tr(`Eliminare «${selected.name}»?`, `Delete «${selected.name}»?`)}</span>
          <button type="button" className="studio-remove" disabled={disabled || busy} onClick={removeSelected}><Trash2 size={14}/>{tr('Conferma eliminazione', 'Confirm delete')}</button>
          <button type="button" className="text-button" disabled={disabled || busy} onClick={() => setConfirmDeleteId(null)}>{tr('Annulla', 'Cancel')}</button>
        </div>
      )}
      {showForm && <div className="mcp-connection-form"><label>{tr('Nome connessione decisionale', 'Decision connection name')}<input aria-label={tr('Nome connessione decisionale', 'Decision connection name')} disabled={disabled || busy} value={name} onChange={e => setName(e.target.value)}/></label><label>{tr('Endpoint decision model', 'Decision model endpoint')}<input aria-label={tr('Endpoint decision model', 'Decision model endpoint')} disabled={disabled || busy} placeholder={provider === 'jev' ? 'https://api.typesafe.ai/v1/systemone' : 'http://127.0.0.1:8001/v1/systemone'} value={url} onChange={e => setUrl(e.target.value)}/></label><label>{tr('Chiave API decision model', 'Decision model API key')}<input aria-label={tr('Chiave API decision model', 'Decision model API key')} type="password" autoComplete="new-password" disabled={disabled || busy} value={token} onChange={e => setToken(e.target.value)}/></label><button type="button" className="primary-button" disabled={disabled || busy} onClick={create}>{tr('Salva connessione decisionale', 'Save decision connection')}</button><small>{provider === 'laya' ? tr('Collega un server laya-serve con API /v1/systemone. La configurazione non scarica i pesi del modello.', 'Connect a laya-serve server with /v1/systemone API. This does not download model weights.') : tr('Usa la tua chiave TypeSafe. È conservata cifrata e non viene inclusa nel grafo.', 'Use your TypeSafe API key. Stored encrypted and omitted from exported graphs.')}</small></div>}{number('confidence_threshold', tr('Confidenza minima', 'Minimum confidence'), .6)}<label>{tr('Se la confidenza è bassa', 'If confidence is low')}<select aria-label={tr('Percorso di riserva', 'Fallback branch')} disabled={disabled} value={String(value.fallback ?? 'b')} onChange={e => onChange('fallback', e.target.value)}><option value="a">{tr('Percorso A', 'Route A')}{kind === 'complexity_router' ? tr(' · facile', ' · easy') : ''}</option><option value="b">{tr('Percorso B', 'Route B')}{kind === 'complexity_router' ? tr(' · difficile', ' · hard') : ''}</option></select></label></> : provider === 'llm' ? <><ProviderOverrideField providerId={value.provider_id as string | null | undefined} modelValue={value.model as string | null | undefined} onProviderChange={v => onChange('provider_id', v)} onModelChange={v => onChange('model', v)} disabled={disabled} capability="chat" label={tr('Profilo AI del router', 'Router AI profile')}/>{field('model', tr('Modello che decide', 'Decision model'), model)}</> : <label>{tr('Parole che attivano A', 'Keywords triggering A')}<StringListInput label={tr('Parole chiave router', 'Router keywords')} disabled={disabled} value={(value.keywords ?? []) as string[]} onChange={values => onChange('keywords', values)}/></label>}
    {field('route_a', kind === 'complexity_router' ? tr('Criterio facile · A', 'Easy criterion · A') : tr('Percorso A', 'Route A'))}{field('route_b', kind === 'complexity_router' ? tr('Criterio difficile · B', 'Hard criterion · B') : tr('Percorso B', 'Route B'))}
    {kind === 'decision' && <><label>{tr('Tipo di decisione', 'Decision type')}<select aria-label={tr('Tipo di decisione', 'Decision type')} disabled={disabled} value={String(value.question_type ?? 'choice')} onChange={e => onChange('question_type', e.target.value)}><option value="choice">{tr('Choice · scegli A o B', 'Choice · choose A or B')}</option><option value="noul">{tr('Noul · probabilità di A', 'Noul · probability of A')}</option><option value="score">{tr('Score · da B (0) ad A (1)', 'Score · B (0) to A (1)')}</option></select></label>{value.question_type !== 'choice' && number('threshold', tr('Soglia per scegliere A', 'Threshold for choosing A'), .5)}<small>{tr('L’uscita decisione contiene risposta tipizzata, confidenza e percorso realmente scelto. Non produce testo generativo.', 'The decision output carries a typed outcome, confidence, and selected path. No generative text.')}</small></>}
    {kind === 'complexity_router' && <>{field('easy_model', tr('Modello per richieste facili', 'Easy request model'), 'vendor/model')}{field('hard_model', tr('Modello per richieste difficili', 'Hard request model'), 'vendor/model')}<small>{tr('Collega domanda e modello alle porte corrispondenti di un agente o di Risposta. Oppure collega le uscite facile/difficile a due rami separati: viene eseguito solo quello scelto.', 'Connect query and model to an agent or Answer node, or wire easy/hard routes to separate branches (only the chosen branch executes).')}</small></>}
    {kind === 'router' && <small>{tr('Collega A e B a due rami e riunisci le risposte con Seleziona risposta. Solo il ramo attivo viene eseguito.', 'Connect A and B to two branches and merge answers with Select answer. Only the active branch runs.')}</small>}{error && <p role="alert">{error}</p>}
  </>;
}

type RerankFieldsProps = {
  value: Record<string, unknown>;
  onChange: (key: string, value: unknown) => void;
  disabled: boolean;
  model: string;
  localMlAvailable?: boolean;
};

export function RerankFields({ value, onChange, disabled, model, localMlAvailable = false }: RerankFieldsProps) {
  const { locale, tr } = useUIPreferences();
  const [profiles, setProfiles] = useState<AIProviderProfile[]>([]);
  const [roles, setRoles] = useState<RoleDefaults | null>(null);

  useEffect(() => {
    let alive = true;
    Promise.all([
      api.get<AIProviderProfile[]>('/api/providers').catch(() => []),
      api.get<RoleDefaults>('/api/providers/roles').catch(() => null),
    ]).then(([loadedProfiles, loadedRoles]) => {
      if (!alive) return;
      setProfiles(loadedProfiles);
      setRoles(loadedRoles);
    });
    return () => {
      alive = false;
    };
  }, []);

  const mode = (String(value.mode ?? 'api_rerank') as RerankMode);
  const providerId = (value.provider_id as string | null | undefined) ?? null;
  const activeProfile = resolveEffectiveProvider(providerId, roles?.rerank_provider_id, profiles);
  const capabilityCheck = checkRerankProviderCapability(mode, activeProfile, localMlAvailable, locale);
  const scoreThreshold = value.score_threshold;
  const blendAlpha = typeof value.blend_alpha === 'number' ? value.blend_alpha : 1;

  return (
    <>
      <label>
        {tr('Modalità reranking', 'Reranking mode')}
        <select
          aria-label={tr('Modalità reranking', 'Reranking mode')}
          disabled={disabled}
          value={mode}
          onChange={e => {
            const nextMode = e.target.value as RerankMode;
            onChange('mode', nextMode);
            if (nextMode === 'llm_rerank' && value.model === 'qwen/qwen3-reranker-8b') {
              onChange('model', null);
            } else if (nextMode === 'api_rerank' && !value.model) {
              onChange('model', 'qwen/qwen3-reranker-8b');
            }
          }}
        >
          <option value="api_rerank">{tr('Endpoint /rerank (HTTP)', 'Endpoint /rerank (HTTP)')}</option>
          <option value="llm_rerank">{tr('LLM-as-a-Reranker (locale o cloud)', 'LLM-as-a-Reranker (local or cloud)')}</option>
          <option value="cross_encoder_local">{tr('Cross-encoder locale (.[local-ml])', 'Local cross-encoder (.[local-ml])')}</option>
        </select>
      </label>

      {mode !== 'cross_encoder_local' && (
        <ProviderOverrideField
          providerId={providerId}
          modelValue={value.model as string | null | undefined}
          onProviderChange={v => onChange('provider_id', v)}
          onModelChange={v => onChange('model', v)}
          disabled={disabled}
          capability={mode === 'llm_rerank' ? 'chat' : 'rerank'}
          label={tr('Profilo AI reranking', 'Reranking AI profile')}
          providers={profiles.length > 0 ? profiles : undefined}
        />
      )}

      <label>
        {mode === 'llm_rerank' ? tr('Modello LLM reranker', 'LLM reranker model') : tr('Modello reranker', 'Reranker model')}
        <input
          aria-label={mode === 'llm_rerank' ? tr('Modello LLM reranker', 'LLM reranker model') : tr('Modello reranker', 'Reranker model')}
          disabled={disabled}
          placeholder={mode === 'llm_rerank' ? model : 'qwen/qwen3-reranker-8b'}
          value={String(value.model ?? '')}
          onChange={e => onChange('model', e.target.value || null)}
        />
      </label>

      <label>
        {tr('Top-k reranking', 'Rerank top-k')}
        <input
          type="number"
          aria-label={tr('Top-k reranking', 'Rerank top-k')}
          disabled={disabled}
          min={1}
          max={20}
          step={1}
          value={Number(value.top_k ?? 5)}
          onChange={e => onChange('top_k', Number(e.target.value))}
        />
      </label>

      {!capabilityCheck.compatible && capabilityCheck.warning && (
        <p className="studio-warning" role="alert">
          {capabilityCheck.warning}
        </p>
      )}

      <details className="advanced-drawer">
        <summary>{tr('Opzioni avanzate', 'Advanced options')}</summary>
        <div className="advanced-drawer-body">
          <label>
            {tr('Soglia minima score (0–1)', 'Minimum score threshold (0–1)')}
            <input
              type="number"
              aria-label={tr('Soglia minima score (0–1)', 'Minimum score threshold (0–1)')}
              disabled={disabled}
              min={0}
              max={1}
              step={0.05}
              placeholder={tr('Nessuna', 'None')}
              value={scoreThreshold === null || scoreThreshold === undefined ? '' : String(scoreThreshold)}
              onChange={e => onChange('score_threshold', e.target.value === '' ? null : Number(e.target.value))}
            />
          </label>

          <label>
            {tr('Istruzione / criterio personalizzato', 'Custom instruction / criterion')}
            <textarea
              aria-label={tr('Istruzione / criterio personalizzato', 'Custom instruction / criterion')}
              rows={3}
              disabled={disabled}
              maxLength={1500}
              placeholder={tr(
                'Es. Dai priorità ai passaggi con formule, definizioni o fonti normative.',
                'e.g. Prioritize passages with formulas, definitions, or regulatory references.',
              )}
              value={String(value.instruction ?? '')}
              onChange={e => onChange('instruction', e.target.value.trim() ? e.target.value : null)}
            />
          </label>

          <label>
            {tr('Campo valutato', 'Evaluated field')}
            <select
              aria-label={tr('Campo valutato', 'Evaluated field')}
              disabled={disabled}
              value={String(value.text_field ?? 'canonical')}
              onChange={e => onChange('text_field', e.target.value)}
            >
              <option value="canonical">{tr('Testo canonico (citabile)', 'Canonical text (citable)')}</option>
              <option value="retrieval">{tr('Testo contestualizzato (retrieval)', 'Contextualized text (retrieval)')}</option>
            </select>
          </label>

          <label>
            {tr('Blend α (1 = solo rerank, 0 = score retrieval)', 'Blend α (1 = rerank only, 0 = retrieval score)')}
            <input
              type="number"
              aria-label="Blend α"
              disabled={disabled}
              min={0}
              max={1}
              step={0.05}
              value={blendAlpha}
              onChange={e => onChange('blend_alpha', Number(e.target.value))}
            />
          </label>

          <label>
            {tr('Budget documenti rerank', 'Rerank document budget')}
            <input
              type="number"
              aria-label={tr('Budget documenti rerank', 'Rerank document budget')}
              disabled={disabled}
              min={1}
              max={100}
              step={1}
              value={Number(value.max_documents ?? 50)}
              onChange={e => onChange('max_documents', Number(e.target.value))}
            />
          </label>

          <label>
            {tr('Budget input rerank (byte)', 'Rerank input budget (bytes)')}
            <input
              type="number"
              aria-label={tr('Budget input rerank (byte)', 'Rerank input budget (bytes)')}
              disabled={disabled}
              min={1000}
              max={200000}
              step={1000}
              value={Number(value.max_input_bytes ?? 60000)}
              onChange={e => onChange('max_input_bytes', Number(e.target.value))}
            />
          </label>
        </div>
      </details>

      <small>
        {mode === 'llm_rerank'
          ? tr(
              'Riordina i candidati tramite JSON validato su qualsiasi profilo chat (incluso Ollama locale a $0.00).',
              'Reranks candidates via validated JSON on any chat profile (including local Ollama at $0.00).',
            )
          : mode === 'cross_encoder_local'
            ? tr(
                'Cross-encoder locale opzionale (richiede extra .[local-ml]).',
                'Optional local cross-encoder (requires .[local-ml] extra).',
              )
            : tr(
                'Chiama l’endpoint /rerank del profilo AI selezionato; i profili locali registrano costo $0.00 (locale).',
                'Calls /rerank on the selected AI profile; local profiles record $0.00 cost.',
              )}
      </small>
    </>
  );
}
