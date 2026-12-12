import { useEffect, useMemo, useState } from 'react';
import { BookOpen, FileUp, LoaderCircle, Pencil, Plus, RefreshCw, Save, Trash2, X } from 'lucide-react';
import { api } from './api';
import { SearchablePicker, type PickerItem } from './SearchablePicker';
import { useUIPreferences } from './uiPreferences';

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
name: my-skill
description: Describe when the agent should load this skill.
---

# Instructions

1. Define clear operational steps for the agent.
`;

export function SkillsPanel({
  disabled,
  onRegistryChange,
}: {
  disabled: boolean;
  onRegistryChange?: () => void;
}) {
  const { tr } = useUIPreferences();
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
        if (active) setError(e instanceof Error ? e.message : tr('Errore caricamento Skill', 'Failed to load Skills'));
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
      setNotice(tr(`Skill «${saved.name}» salvata.`, `Skill «${saved.name}» saved.`));
      onRegistryChange?.();
    } catch (e) {
      setError(e instanceof Error ? e.message : tr('Salvataggio Skill non riuscito.', 'Failed to save Skill.'));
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
      setNotice(tr(`Skill «${saved.name}» importata da ${importFilename || 'SKILL.md'}.`, `Skill «${saved.name}» imported from ${importFilename || 'SKILL.md'}.`));
      onRegistryChange?.();
    } catch (e) {
      setError(e instanceof Error ? e.message : tr('Importazione SKILL.md non riuscita.', 'SKILL.md import failed.'));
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
      setNotice(tr(`Skill «${saved.name}» importata dal file ${file.name}.`, `Skill «${saved.name}» imported from file ${file.name}.`));
      onRegistryChange?.();
    } catch (e) {
      setError(e instanceof Error ? e.message : tr('Upload file SKILL.md non riuscito.', 'SKILL.md file upload failed.'));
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
      setNotice(tr(`Skill «${skill.name}» eliminata.`, `Skill «${skill.name}» deleted.`));
      onRegistryChange?.();
    } catch (e) {
      setError(e instanceof Error ? e.message : tr('Eliminazione Skill non riuscita.', 'Failed to delete Skill.'));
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
          categoryLabel: hasMetadata ? tr('Con metadati', 'With metadata') : 'Standard',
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
    [skills, tr],
  );

  return (
    <div className="integration-settings">
      <div className="setup-subpanel-header">
        <div>
          <h3>{tr('Libreria Skill (SKILL.md)', 'Skill Library (SKILL.md)')}</h3>
          <p className="muted-text">
            {tr(
              'Pacchetti riutilizzabili con frontmatter YAML (name, description) e istruzioni Markdown.',
              'Reusable bundles with YAML frontmatter (name, description) and Markdown instructions.',
            )}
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
              reload().catch(e => setError(e instanceof Error ? e.message : tr('Errore caricamento', 'Loading error')));
            }}
          >
            <RefreshCw size={14} />
            {tr('Aggiorna', 'Refresh')}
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
            {tr('Importa SKILL.md', 'Import SKILL.md')}
          </button>
          <button
            type="button"
            className="secondary-button"
            disabled={disabled || busy}
            onClick={() => openEditor()}
          >
            <Plus size={14} />
            {tr('Nuova Skill', 'New Skill')}
          </button>
        </div>
      </div>

      {loading ? (
        <small>{tr('Caricamento libreria Skill…', 'Loading Skill library…')}</small>
      ) : skills.length === 0 ? (
        <div className="endpoint-empty">
          <BookOpen size={18} />
          <span>{tr('Nessuna Skill salvata. Crea una nuova Skill o importa un file SKILL.md.', 'No saved Skills. Create a new Skill or import a SKILL.md file.')}</span>
        </div>
      ) : (
        <SearchablePicker
          compact
          items={pickerItems}
          selectedIds={selectedId ? [selectedId] : []}
          disabled={disabled || busy}
          ariaLabel={tr('Libreria Skill', 'Skill Library')}
          searchPlaceholder={tr('Cerca Skill per nome, descrizione o metadati…', 'Search Skills by name, description, or metadata…')}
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
              aria-label={tr(`Modifica skill ${selected.name}`, `Edit skill ${selected.name}`)}
              disabled={disabled || busy}
              onClick={() => openEditor(selected)}
            >
              <Pencil size={12} />
              {tr('Modifica', 'Edit')}
            </button>
            {confirmDeleteId !== selected.id && (
              <button
                type="button"
                aria-label={tr(`Elimina skill ${selected.name}`, `Delete skill ${selected.name}`)}
                disabled={disabled || busy}
                onClick={() => setConfirmDeleteId(selected.id)}
              >
                <Trash2 size={12} />
                {tr('Elimina', 'Delete')}
              </button>
            )}
          </div>
          {confirmDeleteId === selected.id && (
            <div className="integration-confirm" role="group" aria-label={tr(`Conferma eliminazione ${selected.name}`, `Confirm delete ${selected.name}`)}>
              <span>{tr(`Eliminare «${selected.name}»?`, `Delete «${selected.name}»?`)}</span>
              <button
                type="button"
                className="studio-remove"
                disabled={disabled || busy}
                onClick={() => remove(selected)}
              >
                <Trash2 size={14} />
                {tr('Conferma eliminazione', 'Confirm delete')}
              </button>
              <button
                type="button"
                className="text-button"
                disabled={disabled || busy}
                onClick={() => setConfirmDeleteId(null)}
              >
                {tr('Annulla', 'Cancel')}
              </button>
            </div>
          )}
          <details className="advanced-drawer">
            <summary>{tr('Anteprima istruzioni & sorgente SKILL.md', 'Preview instructions & SKILL.md source')}</summary>
            <pre className="skill-preview-code">
              {selected.raw_markdown ?? selected.instructions}
            </pre>
          </details>
        </div>
      )}

      {importOpen && (
        <div className="endpoint-tool-form">
          <div className="endpoint-tools-heading">
            <h3>{tr('Importa file o testo SKILL.md', 'Import SKILL.md file or text')}</h3>
            <button
              type="button"
              aria-label={tr('Chiudi importazione SKILL.md', 'Close SKILL.md import')}
              disabled={busy}
              onClick={() => setImportOpen(false)}
            >
              <X size={15} />
            </button>
          </div>
          <label className="secondary-button setup-upload-inline">
            <FileUp size={14} />
            <span>{tr('Carica file .md dal computer', 'Upload .md file from computer')}</span>
            <input
              type="file"
              aria-label={tr('Carica file SKILL.md', 'Upload SKILL.md file')}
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
            {tr('Nome file riferimento', 'Reference filename')}
            <input
              aria-label={tr('Nome file SKILL.md', 'SKILL.md filename')}
              disabled={disabled || busy}
              value={importFilename}
              onChange={e => setImportFilename(e.target.value)}
            />
          </label>
          <label>
            {tr('Oppure incolla il contenuto SKILL.md completo', 'Or paste full SKILL.md content')}
            <textarea
              className="endpoint-schema"
              aria-label={tr('Contenuto SKILL.md da importare', 'SKILL.md content to import')}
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
              {tr('Importa da testo', 'Import from text')}
            </button>
            <button
              type="button"
              className="text-button"
              disabled={busy}
              onClick={() => setImportOpen(false)}
            >
              {tr('Chiudi', 'Close')}
            </button>
          </div>
        </div>
      )}

      {formOpen && (
        <div className="endpoint-tool-form">
          <div className="endpoint-tools-heading">
            <h3>{editingId ? tr('Modifica Skill', 'Edit Skill') : tr('Nuova Skill', 'New Skill')}</h3>
            <button
              type="button"
              aria-label={tr('Annulla modifica Skill', 'Cancel Skill edit')}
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
            {tr('Nome della Skill', 'Skill name')}
            <input
              aria-label={tr('Nome della Skill', 'Skill name')}
              placeholder="sql-audit"
              maxLength={120}
              disabled={disabled || busy}
              value={name}
              onChange={e => setName(e.target.value)}
            />
          </label>
          <label>
            {tr('Descrizione (usata dall’agente per scegliere quando caricarla)', 'Description (used by the agent to decide when to load it)')}
            <textarea
              aria-label={tr('Descrizione della Skill', 'Skill description')}
              rows={2}
              maxLength={2000}
              disabled={disabled || busy}
              value={description}
              onChange={e => setDescription(e.target.value)}
            />
          </label>
          <label>
            {tr('Istruzioni Markdown', 'Markdown instructions')}
            <textarea
              className="endpoint-schema"
              aria-label={tr('Istruzioni Markdown della Skill', 'Skill Markdown instructions')}
              rows={9}
              disabled={disabled || busy}
              value={instructions}
              onChange={e => setInstructions(e.target.value)}
            />
          </label>
          <details className="advanced-drawer">
            <summary>{tr('Opzioni avanzate', 'Advanced options')}</summary>
            <label>
              {tr('Nome file esportazione', 'Export filename')}
              <input
                aria-label={tr('Nome file esportazione Skill', 'Skill export filename')}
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
              {tr('Salva Skill', 'Save Skill')}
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
              {tr('Annulla', 'Cancel')}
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
