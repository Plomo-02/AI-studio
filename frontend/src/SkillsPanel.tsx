import { useEffect, useMemo, useState } from 'react';
import { BookOpen, FileUp, LoaderCircle, Pencil, Plus, RefreshCw, Save, Trash2, X } from 'lucide-react';
import { api } from './api';
import { SearchablePicker, type PickerItem } from './SearchablePicker';

export type SkillItem = {
  id: string;
  name: string;
  description: string;
  instructions: string;
  metadata?: Record<string, unknown>;
  filename?: string;
  raw_markdown?: string;
};

const SAMPLE_SKILL_MD = `---
name: mia-skill
description: Descrivi quando l'agente deve attivare questa skill.
---

# Istruzioni

1. Definisci i passi operativi chiari per l'agente.
`;

export function SkillsPanel({
  disabled,
  onRegistryChange,
}: {
  disabled: boolean;
  onRegistryChange?: () => void;
}) {
  const [skills, setSkills] = useState<SkillItem[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');

  // Editor form state
  const [formOpen, setFormOpen] = useState(false);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [instructions, setInstructions] = useState('');
  const [filename, setFilename] = useState('SKILL.md');
  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null);

  // Import SKILL.md state
  const [importOpen, setImportOpen] = useState(false);
  const [importContent, setImportContent] = useState(SAMPLE_SKILL_MD);
  const [importFilename, setImportFilename] = useState('SKILL.md');

  const selected = useMemo(
    () => skills.find(item => item.id === selectedId) ?? null,
    [skills, selectedId],
  );

  async function reload(selectAfter?: string) {
    const rows = await api<SkillItem[]>('/api/skills');
    setSkills(rows);
    if (selectAfter) {
      setSelectedId(selectAfter);
    } else if (selectedId && !rows.some(r => r.id === selectedId)) {
      setSelectedId(rows[0]?.id ?? null);
    } else if (!selectedId && rows.length > 0) {
      setSelectedId(rows[0].id);
    }
    return rows;
  }

  useEffect(() => {
    let active = true;
    api<SkillItem[]>('/api/skills')
      .then(rows => {
        if (!active) return;
        setSkills(rows);
        if (rows.length > 0) setSelectedId(rows[0].id);
      })
      .catch(e => {
        if (active) setError(e instanceof Error ? e.message : 'Errore caricamento Skill');
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    setConfirmDeleteId(null);
  }, [selectedId]);

  function openEditor(skill?: SkillItem) {
    setError('');
    setNotice('');
    setImportOpen(false);
    setEditingId(skill?.id ?? null);
    setName(skill?.name ?? '');
    setDescription(skill?.description ?? '');
    setInstructions(skill?.instructions ?? '');
    setFilename(skill?.filename ?? 'SKILL.md');
    setFormOpen(true);
  }

  async function save() {
    setBusy(true);
    setError('');
    setNotice('');
    try {
      const existing = editingId ? skills.find(s => s.id === editingId) : undefined;
      const payload = {
        name: name.trim(),
        description: description.trim(),
        instructions: instructions.trim(),
        metadata: existing?.metadata ?? {},
        filename: filename.trim() || `${name.trim()}.SKILL.md`,
      };
      const saved = editingId
        ? await api.put<SkillItem>(`/api/skills/${editingId}`, payload)
        : await api.post<SkillItem>('/api/skills', payload);
      await reload(saved.id);
      setFormOpen(false);
      setEditingId(null);
      setNotice(`Skill «${saved.name}» salvata.`);
      onRegistryChange?.();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Salvataggio Skill non riuscito.');
    } finally {
      setBusy(false);
    }
  }

  async function importMarkdownText() {
    setBusy(true);
    setError('');
    setNotice('');
    try {
      const saved = await api.post<SkillItem>('/api/skills/import', {
        content: importContent,
        filename: importFilename.trim() || 'SKILL.md',
      });
      await reload(saved.id);
      setImportOpen(false);
      setNotice(`Skill «${saved.name}» importata da ${importFilename || 'SKILL.md'}.`);
      onRegistryChange?.();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Importazione SKILL.md non riuscita.');
    } finally {
      setBusy(false);
    }
  }

  async function importMarkdownFile(file: File) {
    setBusy(true);
    setError('');
    setNotice('');
    try {
      const formData = new FormData();
      formData.append('file', file);
      formData.append('filename', file.name);
      const saved = await api.post<SkillItem>('/api/skills/import', formData);
      await reload(saved.id);
      setImportOpen(false);
      setNotice(`Skill «${saved.name}» importata dal file ${file.name}.`);
      onRegistryChange?.();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Upload file SKILL.md non riuscito.');
    } finally {
      setBusy(false);
    }
  }

  async function remove(skill: SkillItem) {
    setBusy(true);
    setError('');
    setNotice('');
    try {
      await api.delete<{ deleted: boolean }>(`/api/skills/${skill.id}`);
      const remaining = skills.filter(item => item.id !== skill.id);
      setSkills(remaining);
      setConfirmDeleteId(null);
      if (selectedId === skill.id) {
        setSelectedId(remaining[0]?.id ?? null);
      }
      if (editingId === skill.id) {
        setFormOpen(false);
        setEditingId(null);
      }
      setNotice(`Skill «${skill.name}» eliminata.`);
      onRegistryChange?.();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Eliminazione Skill non riuscita.');
    } finally {
      setBusy(false);
    }
  }

  const pickerItems = useMemo<PickerItem[]>(
    () =>
      skills.map(skill => {
        const hasMetadata = Boolean(skill.metadata && Object.keys(skill.metadata).length > 0);
        return {
          id: skill.id,
          label: skill.name,
          description: skill.description,
          category: hasMetadata ? 'tagged' : 'standard',
          categoryLabel: hasMetadata ? 'Con metadati' : 'Standard',
          badge: 'SKILL.md',
          badgeTone: 'green',
          meta: skill.filename ?? 'SKILL.md',
          keywords: [
            skill.name,
            skill.description,
            skill.filename ?? '',
            ...Object.values(skill.metadata ?? {}).map(v => String(v)),
          ],
        };
      }),
    [skills],
  );

  return (
    <div className="integration-settings">
      <div className="setup-subpanel-header">
        <div>
          <h3>Libreria Skill (SKILL.md)</h3>
          <p className="muted-text">
            Pacchetti riutilizzabili con frontmatter YAML (<code>name</code>, <code>description</code>) e istruzioni Markdown.
          </p>
        </div>
        <div className="integration-actions">
          <button
            type="button"
            className="secondary-button"
            disabled={disabled || busy}
            onClick={() => {
              setError('');
              setNotice('');
              reload().catch(e => setError(e instanceof Error ? e.message : 'Errore caricamento'));
            }}
          >
            <RefreshCw size={14} />
            Aggiorna
          </button>
          <button
            type="button"
            className="secondary-button"
            disabled={disabled || busy}
            onClick={() => {
              setFormOpen(false);
              setError('');
              setNotice('');
              setImportOpen(!importOpen);
            }}
          >
            <FileUp size={14} />
            Importa SKILL.md
          </button>
          <button
            type="button"
            className="secondary-button"
            disabled={disabled || busy}
            onClick={() => openEditor()}
          >
            <Plus size={14} />
            Nuova Skill
          </button>
        </div>
      </div>

      {loading ? (
        <small>Caricamento libreria Skill…</small>
      ) : skills.length === 0 ? (
        <div className="endpoint-empty">
          <BookOpen size={18} />
          <span>Nessuna Skill salvata. Crea una nuova Skill o importa un file SKILL.md.</span>
        </div>
      ) : (
        <SearchablePicker
          compact
          items={pickerItems}
          selectedIds={selectedId ? [selectedId] : []}
          disabled={disabled || busy}
          ariaLabel="Libreria Skill"
          searchPlaceholder="Cerca Skill per nome, descrizione o metadati…"
          categoryOrder={['standard', 'tagged']}
          onSelect={id => setSelectedId(id)}
        />
      )}

      {selected && !formOpen && !importOpen && (
        <div className="endpoint-tool-card enabled">
          <div className="setup-subpanel-header">
            <div>
              <strong>{selected.name}</strong>
              <p>{selected.description}</p>
            </div>
            <span className="tag green">{selected.filename ?? 'SKILL.md'}</span>
          </div>
          <div className="endpoint-tool-actions">
            <button
              type="button"
              aria-label={`Modifica skill ${selected.name}`}
              disabled={disabled || busy}
              onClick={() => openEditor(selected)}
            >
              <Pencil size={12} />
              Modifica
            </button>
            {confirmDeleteId !== selected.id && (
              <button
                type="button"
                aria-label={`Elimina skill ${selected.name}`}
                disabled={disabled || busy}
                onClick={() => setConfirmDeleteId(selected.id)}
              >
                <Trash2 size={12} />
                Elimina
              </button>
            )}
          </div>
          {confirmDeleteId === selected.id && (
            <div className="integration-confirm" role="group" aria-label={`Conferma eliminazione ${selected.name}`}>
              <span>Eliminare «{selected.name}»?</span>
              <button
                type="button"
                className="studio-remove"
                disabled={disabled || busy}
                onClick={() => remove(selected)}
              >
                <Trash2 size={14} />
                Conferma eliminazione
              </button>
              <button
                type="button"
                className="text-button"
                disabled={disabled || busy}
                onClick={() => setConfirmDeleteId(null)}
              >
                Annulla
              </button>
            </div>
          )}
          <details className="advanced-drawer">
            <summary>Anteprima istruzioni &amp; sorgente SKILL.md</summary>
            <pre className="skill-preview-code">
              {selected.raw_markdown ?? selected.instructions}
            </pre>
          </details>
        </div>
      )}

      {importOpen && (
        <div className="endpoint-tool-form">
          <div className="endpoint-tools-heading">
            <h3>Importa file o testo SKILL.md</h3>
            <button
              type="button"
              aria-label="Chiudi importazione SKILL.md"
              disabled={busy}
              onClick={() => setImportOpen(false)}
            >
              <X size={15} />
            </button>
          </div>
          <label className="secondary-button setup-upload-inline">
            <FileUp size={14} />
            <span>Carica file .md dal computer</span>
            <input
              type="file"
              aria-label="Carica file SKILL.md"
              accept=".md,.markdown,text/markdown"
              disabled={disabled || busy}
              onChange={e => {
                const file = e.target.files?.[0];
                if (file) {
                  void importMarkdownFile(file);
                }
                e.target.value = '';
              }}
            />
          </label>
          <label>
            Nome file riferimento
            <input
              aria-label="Nome file SKILL.md"
              disabled={disabled || busy}
              value={importFilename}
              onChange={e => setImportFilename(e.target.value)}
            />
          </label>
          <label>
            Oppure incolla il contenuto SKILL.md completo
            <textarea
              className="endpoint-schema"
              aria-label="Contenuto SKILL.md da importare"
              rows={9}
              spellCheck={false}
              disabled={disabled || busy}
              value={importContent}
              onChange={e => setImportContent(e.target.value)}
            />
          </label>
          <div className="integration-actions">
            <button
              type="button"
              className="primary-button"
              disabled={disabled || busy || !importContent.trim()}
              onClick={importMarkdownText}
            >
              {busy ? <LoaderCircle size={14} className="spin" /> : <FileUp size={14} />}
              Importa da testo
            </button>
            <button
              type="button"
              className="text-button"
              disabled={busy}
              onClick={() => setImportOpen(false)}
            >
              Chiudi
            </button>
          </div>
        </div>
      )}

      {formOpen && (
        <div className="endpoint-tool-form">
          <div className="endpoint-tools-heading">
            <h3>{editingId ? 'Modifica Skill' : 'Nuova Skill'}</h3>
            <button
              type="button"
              aria-label="Annulla modifica Skill"
              disabled={busy}
              onClick={() => {
                setFormOpen(false);
                setEditingId(null);
              }}
            >
              <X size={15} />
            </button>
          </div>
          <label>
            Nome della Skill
            <input
              aria-label="Nome della Skill"
              placeholder="sql-audit"
              maxLength={120}
              disabled={disabled || busy}
              value={name}
              onChange={e => setName(e.target.value)}
            />
          </label>
          <label>
            Descrizione (usata dall’agente per scegliere quando caricarla)
            <textarea
              aria-label="Descrizione della Skill"
              rows={2}
              maxLength={2000}
              disabled={disabled || busy}
              value={description}
              onChange={e => setDescription(e.target.value)}
            />
          </label>
          <label>
            Istruzioni Markdown
            <textarea
              className="endpoint-schema"
              aria-label="Istruzioni Markdown della Skill"
              rows={9}
              disabled={disabled || busy}
              value={instructions}
              onChange={e => setInstructions(e.target.value)}
            />
          </label>
          <details className="advanced-drawer">
            <summary>Opzioni avanzate</summary>
            <label>
              Nome file esportazione
              <input
                aria-label="Nome file esportazione Skill"
                disabled={disabled || busy}
                value={filename}
                onChange={e => setFilename(e.target.value)}
              />
            </label>
          </details>
          <div className="integration-actions">
            <button
              type="button"
              className="primary-button"
              disabled={disabled || busy || !name.trim() || !description.trim() || !instructions.trim()}
              onClick={save}
            >
              {busy ? <LoaderCircle size={14} className="spin" /> : <Save size={14} />}
              Salva Skill
            </button>
            <button
              type="button"
              className="text-button"
              disabled={busy}
              onClick={() => {
                setFormOpen(false);
                setEditingId(null);
              }}
            >
              Annulla
            </button>
          </div>
        </div>
      )}

      {notice && (
        <p role="status" className="integration-notice">
          {notice}
        </p>
      )}
      {error && (
        <p role="alert" className="integration-error">
          {error}
        </p>
      )}
    </div>
  );
}
