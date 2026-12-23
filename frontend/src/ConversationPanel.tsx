import { useEffect, useState } from 'react';
import { History, MessageSquare, Plus, Save, Settings2, Trash2 } from 'lucide-react';
import { MemoryFields } from './MemoryFields';
import { api } from './api';
import type { KnowledgeConfig } from './knowledgeTypes';
import { getMemoryLabels, type Conversation } from './memoryTypes';
import { useUIPreferences } from './uiPreferences';
import { userStorage } from './userStorage';
import './memory.css';

export function ConversationPanel({
  indexId,
  session,
  onSelect,
  onDeleted,
  locked,
  model,
  embedded = false,
}: {
  indexId: string;
  session: Conversation | null;
  onSelect: (session: Conversation | null) => void;
  onDeleted?: (deletedId: string) => void;
  locked: boolean;
  model: string;
  embedded?: boolean;
}) {
  const { locale, tr } = useUIPreferences();
  const memoryLabels = getMemoryLabels(locale);
  const [sessions, setSessions] = useState<Conversation[]>([]);
  const [config, setConfig] = useState<KnowledgeConfig>({});
  const [title, setTitle] = useState('');
  const [busy, setBusy] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [showSettings, setShowSettings] = useState(embedded);
  const [messages, setMessages] = useState<NonNullable<Conversation['messages']>>([]);
  const key = `ragstudio.conversation.${indexId}`;

  useEffect(() => {
    if (embedded) return;
    let cancelled = false;
    if (session?.index_id !== indexId) onSelect(null);
    setShowSettings(false);
    setMessages([]);
    api<Conversation[]>(`/api/conversations?index_id=${indexId}`)
      .then(async rows => {
        if (cancelled) return;
        setSessions(rows);
        const last = userStorage.getItem(key);
        if (rows.some(r => r.id === last)) {
          const selected = await api<Conversation>(`/api/conversations/${last}`);
          if (!cancelled) onSelect(selected);
        }
      })
      .catch(e => {
        if (!cancelled) setError(e.message);
      });
    return () => {
      cancelled = true;
    };
  }, [indexId, embedded]);

  useEffect(() => {
    setConfig(session?.config ?? {});
    setTitle(session?.title ?? '');
    setMessages(session?.messages ?? []);
    setConfirmDelete(false);
    setNotice('');
    if (session && !embedded) {
      userStorage.setItem(key, session.id);
      setSessions(rows => [session, ...rows.filter(r => r.id !== session.id)]);
    }
  }, [session?.id, session?.revision, embedded]);

  async function select(id: string) {
    setBusy(true);
    setError('');
    try {
      if (!id) {
        onSelect(null);
        userStorage.removeItem(key);
        setMessages([]);
      } else {
        onSelect(await api<Conversation>(`/api/conversations/${id}`));
      }
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function create() {
    setBusy(true);
    setError('');
    try {
      onSelect(
        await api<Conversation>('/api/conversations', {
          index_id: indexId,
          title: `${tr('Conversazione', 'Conversation')} ${sessions.length + 1}`,
        }),
      );
      setShowSettings(true);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function save() {
    if (!session) return;
    setBusy(true);
    setError('');
    setNotice('');
    try {
      onSelect(
        await api<Conversation>(`/api/conversations/${session.id}/settings`, {
          title,
          config,
          revision: session.revision,
        }),
      );
      setNotice(tr('Memoria salvata.', 'Memory saved.'));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function removeSession() {
    if (!session) return;
    const deletedId = session.id;
    setBusy(true);
    setError('');
    setNotice('');
    try {
      await api.delete<{ deleted: boolean }>(`/api/conversations/${deletedId}`);
      userStorage.removeItem(key);
      setSessions(rows => rows.filter(r => r.id !== deletedId));
      setMessages([]);
      setConfirmDelete(false);
      onDeleted?.(deletedId);
      onSelect(null);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function history() {
    if (session) {
      const full = await api<Conversation>(`/api/conversations/${session.id}`);
      setMessages(full.messages ?? []);
    }
  }

  const content = (
    <>
      {error && (
        <p role="alert" className="memory-error">
          {error}
        </p>
      )}
      {notice && (
        <p role="status" className="memory-notice">
          {notice}
        </p>
      )}
      {(embedded || showSettings) && session && (
        <div className={`conversation-settings ${embedded ? 'embedded' : ''}`}>
          <label>
            {tr('Nome conversazione', 'Conversation title')}
            <input
              aria-label={tr('Nome conversazione', 'Conversation title')}
              maxLength={80}
              disabled={locked || busy}
              value={title}
              onChange={e => setTitle(e.target.value)}
            />
          </label>
          <MemoryFields
            value={config}
            onChange={(k, v) => setConfig(c => ({ ...c, [k]: v }))}
            disabled={locked || busy}
            model={model}
          />
          <div className="conversation-actions">
            <button
              type="button"
              className="secondary-button"
              disabled={locked || busy || !title.trim()}
              onClick={save}
            >
              <Save size={14} />
              {tr('Salva memoria', 'Save memory')}
            </button>
            <a href={`/api/conversations/${session.id}/export`} className="text-button">
              {tr('Esporta chat', 'Export chat')}
            </a>
            {!confirmDelete ? (
              <button
                type="button"
                className="studio-remove"
                aria-label={tr(`Elimina conversazione ${session.title}`, `Delete conversation ${session.title}`)}
                disabled={locked || busy}
                onClick={() => setConfirmDelete(true)}
              >
                <Trash2 size={14} />
                {tr('Elimina chat', 'Delete chat')}
              </button>
            ) : (
              <span
                className="integration-confirm"
                role="group"
                aria-label={tr(`Conferma eliminazione ${session.title}`, `Confirm delete ${session.title}`)}
              >
                <span>{tr(`Eliminare «${session.title}»?`, `Delete «${session.title}»?`)}</span>
                <button
                  type="button"
                  className="studio-remove"
                  disabled={locked || busy}
                  onClick={removeSession}
                >
                  <Trash2 size={14} />
                  {tr('Conferma eliminazione', 'Confirm delete')}
                </button>
                <button
                  type="button"
                  className="text-button"
                  disabled={locked || busy}
                  onClick={() => setConfirmDelete(false)}
                >
                  {tr('Annulla', 'Cancel')}
                </button>
              </span>
            )}
            <small>
              {tr(
                'Impostazioni della chat; un eventuale override nel nodo Rewrite o in un agente ha precedenza. Le chat sono isolate per indice.',
                'Chat settings; node-level overrides in Rewrite or an agent take precedence. Chats are isolated per index.',
              )}
            </small>
          </div>
        </div>
      )}
      {session && (
        <details
          className="conversation-history"
          onToggle={e => {
            if (e.currentTarget.open) history().catch(err => setError(err.message));
          }}
        >
          <summary>
            <History size={13} />
            {tr(`Cronologia della chat · ${session.turns} turni salvati`, `Chat history · ${session.turns} saved turns`)}
          </summary>
          {messages.slice(-10).map(t => (
            <article key={t.id}>
              <strong>{tr('Tu', 'You')} · {tr('turno', 'turn')} {t.sequence}</strong>
              <p>{t.question}</p>
              {t.resolved && t.resolved !== t.question && (
                <small>{tr('Query risolta:', 'Resolved query:')} {t.resolved}</small>
              )}
              {(t.answer || t.clarification) && (
                <>
                  <strong>{t.clarification ? tr('Chiarimento richiesto', 'Clarification requested') : tr('Assistente', 'Assistant')}</strong>
                  <p>{t.answer || t.clarification}</p>
                </>
              )}
            </article>
          ))}
          {!messages.length && (
            <p>{tr('La chat è pronta. Il primo turno verrà salvato dopo l’esecuzione.', 'Chat is ready. The first turn will be saved after running a query.')}</p>
          )}
        </details>
      )}
    </>
  );

  if (embedded) {
    return <div className="conversation-panel embedded">{content}</div>;
  }

  return (
    <section className="panel conversation-panel">
      <div className="conversation-toolbar">
        <MessageSquare size={17} />
        <label>
          {tr('CONVERSAZIONE', 'CONVERSATION')}
          <select
            aria-label={tr('Conversazione attiva', 'Active conversation')}
            disabled={locked || busy}
            value={session?.id ?? ''}
            onChange={e => select(e.target.value)}
          >
            <option value="">{tr('Nessuna · domanda indipendente', 'None · stateless query')}</option>
            {sessions.map(s => (
              <option key={s.id} value={s.id}>
                {s.title} · {s.turns} {tr('turni', 'turns')}
              </option>
            ))}
          </select>
        </label>
        <button
          type="button"
          className="secondary-button"
          disabled={locked || busy}
          onClick={create}
        >
          <Plus size={14} />
          {tr('Nuova chat', 'New chat')}
        </button>
        <button
          type="button"
          className="secondary-button"
          disabled={locked || busy}
          onClick={() => (session ? setShowSettings(!showSettings) : create())}
        >
          <Settings2 size={14} />
          {tr('Memoria', 'Memory')}
        </button>
        {session && (
          <span className="tag">
            {memoryLabels[String(session.config.strategy ?? 'window')]} · rev. {session.revision}
          </span>
        )}
      </div>
      {content}
    </section>
  );
}
