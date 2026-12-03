import { useEffect, useRef, useState } from 'react';
import { ChevronDown, MessageSquare, Plus, Settings2, X } from 'lucide-react';
import { api } from './api';
import { ConversationPanel } from './ConversationPanel';
import { memoryLabels, type Conversation } from './memoryTypes';
import { useUIPreferences } from './uiPreferences';
import { userStorage } from './userStorage';

export function ConversationTopbar({
  indexId,
  session,
  onSelect,
  locked,
  model,
}: {
  indexId: string | null;
  session: Conversation | null;
  onSelect: (session: Conversation | null) => void;
  locked: boolean;
  model: string;
}) {
  const { tr } = useUIPreferences();
  const [sessions, setSessions] = useState<Conversation[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [popoverOpen, setPopoverOpen] = useState(false);
  const containerRef = useRef<HTMLDivElement>(null);

  const key = indexId ? `ragstudio.conversation.${indexId}` : '';

  useEffect(() => {
    if (!indexId) {
      setSessions([]);
      setPopoverOpen(false);
      if (session) onSelect(null);
      return;
    }
    let cancelled = false;
    if (session?.index_id !== indexId) onSelect(null);
    setPopoverOpen(false);
    setError('');
    api<Conversation[]>(`/api/conversations?index_id=${indexId}`)
      .then(async rows => {
        if (cancelled) return;
        setSessions(rows);
        const last = userStorage.getItem(key);
        if (last && rows.some(r => r.id === last)) {
          const selected = await api<Conversation>(`/api/conversations/${last}`);
          if (!cancelled) onSelect(selected);
        }
      })
      .catch(e => {
        if (!cancelled) setError(e instanceof Error ? e.message : 'Errore conversazioni');
      });
    return () => {
      cancelled = true;
    };
  }, [indexId]);

  useEffect(() => {
    if (!indexId || !session) return;
    userStorage.setItem(key, session.id);
    setSessions(rows => [session, ...rows.filter(r => r.id !== session.id)]);
  }, [session?.id, session?.revision, indexId]);

  useEffect(() => {
    if (!popoverOpen) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setPopoverOpen(false);
    };
    const onPointerDown = (event: MouseEvent) => {
      if (containerRef.current && !containerRef.current.contains(event.target as Node)) {
        setPopoverOpen(false);
      }
    };
    document.addEventListener('keydown', onKeyDown);
    document.addEventListener('mousedown', onPointerDown);
    return () => {
      document.removeEventListener('keydown', onKeyDown);
      document.removeEventListener('mousedown', onPointerDown);
    };
  }, [popoverOpen]);

  if (!indexId) {
    return (
      <div className="topbar-conversation topbar-conversation-empty" title={tr('Disponibile dopo la creazione del primo indice', 'Available after creating your first index')}>
        <MessageSquare size={14} />
        <span>{tr('Memoria disponibile dopo l’indice', 'Memory available once indexed')}</span>
      </div>
    );
  }

  async function select(id: string) {
    setBusy(true);
    setError('');
    try {
      if (!id) {
        onSelect(null);
        userStorage.removeItem(key);
        setPopoverOpen(false);
      } else {
        onSelect(await api<Conversation>(`/api/conversations/${id}`));
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Errore selezione chat');
    } finally {
      setBusy(false);
    }
  }

  async function create() {
    if (!indexId) return;
    setBusy(true);
    setError('');
    try {
      const created = await api<Conversation>('/api/conversations', {
        index_id: indexId,
        title: `Conversazione ${sessions.length + 1}`,
      });
      onSelect(created);
      setPopoverOpen(true);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Errore creazione chat');
    } finally {
      setBusy(false);
    }
  }

  const strategyLabel = session
    ? memoryLabels[String(session.config.strategy ?? 'window')] ?? tr('Memoria', 'Memory')
    : tr('Memoria', 'Memory');

  return (
    <div className="topbar-conversation" ref={containerRef}>
      <div className="topbar-conversation-bar">
        <MessageSquare size={14} className="topbar-conv-icon" />
        <select
          aria-label="Conversazione attiva"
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
        <button
          type="button"
          className="topbar-conv-btn"
          disabled={locked || busy}
          onClick={create}
          title={tr('Nuova chat', 'New chat')}
          aria-label="Nuova chat"
        >
          <Plus size={14} />
          <span>{tr('Nuova', 'New')}</span>
        </button>
        <button
          type="button"
          className={`topbar-conv-btn ${popoverOpen ? 'active' : ''}`}
          disabled={locked || busy}
          aria-expanded={popoverOpen}
          aria-label="Memoria"
          onClick={() => (session ? setPopoverOpen(!popoverOpen) : create())}
        >
          <Settings2 size={14} />
          <span>{strategyLabel}</span>
          {session && <small>rev. {session.revision}</small>}
          <ChevronDown size={13} />
        </button>
      </div>
      {error && (
        <span className="topbar-conv-error" role="alert">
          {error}
        </span>
      )}
      {popoverOpen && session && (
        <div
          className="topbar-popover panel"
          role="dialog"
          aria-label="Memoria e cronologia della conversazione"
        >
          <div className="topbar-popover-header">
            <div>
              <strong>{session.title}</strong>
              <small>
                {strategyLabel} · rev. {session.revision} · {session.turns} turni
              </small>
            </div>
            <button
              type="button"
              className="studio-icon-button"
              aria-label="Chiudi pannello memoria"
              onClick={() => setPopoverOpen(false)}
            >
              <X size={16} />
            </button>
          </div>
          <ConversationPanel
            indexId={indexId}
            session={session}
            onSelect={onSelect}
            onDeleted={deletedId => {
              setSessions(rows => rows.filter(r => r.id !== deletedId));
              userStorage.removeItem(key);
              setPopoverOpen(false);
            }}
            locked={locked}
            model={model}
            embedded
          />
        </div>
      )}
    </div>
  );
}
