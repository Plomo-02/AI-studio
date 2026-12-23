import { useEffect, useState } from 'react';
import { ArrowDownToLine, ArrowRight, ClipboardCheck, Copy, LoaderCircle, Pencil, Trash2 } from 'lucide-react';
import { DatasetEditor } from './DatasetEditor';
import { api } from './api';
import { datasetKey, selectDataset } from './datasetSelection';
import { userStorage } from './userStorage';
import type { Status } from './types';
import { useUIPreferences } from './uiPreferences';
import './golden-dataset.css';

type Summary = { id: string; name: string; questions_count: number; dev_count: number; test_count: number; annotated_count: number; reference_count: number };
type Item = { id: string; question: string; expected_answer: string; answerable: boolean; split: string; category: string; evidence_sets: { document_id: string; start: number; end: number }[][] };
type Dataset = { id: string; name: string; questions: Item[] };
type Inspection = { dataset: Dataset; summary: Summary; same_corpus: boolean; evidence_valid: boolean; compatibility_error: string | null; missing_answers: number; missing_evidence: number; evidence_previews: Record<string, { name: string; text: string; start: number; end: number; truncated: boolean }[][]> };

export function GoldenDatasetPanel({ index, locked, onExperiments, onSetup, onActivated }: { index: Status['index']; locked: boolean; onExperiments: () => void; onSetup: () => void; onActivated?: () => Promise<void> }) {
  const { locale, tr } = useUIPreferences();
  const [rows, setRows] = useState<Summary[]>([]), [selected, setSelected] = useState(''), [inspection, setInspection] = useState<Inspection | null>(null);
  const [loading, setLoading] = useState(false), [error, setError] = useState(''), [notice, setNotice] = useState('');
  const [busyAction, setBusyAction] = useState(false);
  const [renaming, setRenaming] = useState(false), [renameName, setRenameName] = useState('');
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [datasetQuery, setDatasetQuery] = useState('');
  const [importDraft, setImportDraft] = useState<{ name: string; content: string; revision: number } | null>(null);
  const [indexVersions, setIndexVersions] = useState<
    { id: string; name?: string; documents: number; chunks: number; config: { strategy: string; max_tokens: number } }[]
  >([]);
  const [targetIndexId, setTargetIndexId] = useState<string>(() => index?.id ?? '');
  const [targetIndexDetails, setTargetIndexDetails] = useState<{
    id: string;
    name?: string;
    documents: number;
    chunks: number;
    names: string[];
  } | null>(null);

  useEffect(() => {
    setTargetIndexId(index?.id ?? '');
  }, [index?.id]);

  useEffect(() => {
    api<{
      active_id: string | null;
      versions: { id: string; name?: string; documents: number; chunks: number; config: { strategy: string; max_tokens: number } }[];
    }>('/api/indexes')
      .then(res => {
        const list = res.versions ?? [];
        setIndexVersions(list);
        if (!index?.id && list.length > 0) {
          setTargetIndexId(prev => prev || res.active_id || list[0].id);
        }
      })
      .catch(() => {});
  }, [index?.id]);

  useEffect(() => {
    if (!targetIndexId) {
      setTargetIndexDetails(null);
      return;
    }
    if (index && targetIndexId === index.id) {
      setTargetIndexDetails(index);
      return;
    }
    let cancelled = false;
    api<{ id: string; name?: string; documents: number; chunks: number; names: string[] }>(`/api/indexes/${targetIndexId}`)
      .then(value => {
        if (!cancelled) setTargetIndexDetails(value);
      })
      .catch(() => {
        if (!cancelled) setTargetIndexDetails(null);
      });
    return () => {
      cancelled = true;
    };
  }, [targetIndexId, index]);

  const activeTarget = targetIndexDetails && targetIndexDetails.id === targetIndexId ? targetIndexDetails : (index?.id === targetIndexId ? index : null);
  const refresh = async (preferred?: string) => { const values = await api<Summary[]>('/api/datasets'); setRows(values); setSelected(previous => preferred !== undefined ? preferred : (values.some(v => v.id === previous) ? previous : values.find(v => v.id === userStorage.getItem(datasetKey(activeTarget?.id ?? '')))?.id ?? values[0]?.id ?? '')); };
  useEffect(() => { refresh().catch(e => setError(e.message)); }, [activeTarget?.id]);
  useEffect(() => {
    setInspection(null); setRenaming(false); setConfirmDelete(false); if (!selected) return;
    let cancelled = false; setLoading(true); setError('');
    api<Inspection>(`/api/datasets/${selected}/inspect${activeTarget ? `?index_id=${activeTarget.id}` : ''}`).then(value => { if (!cancelled) setInspection(value); }).catch(e => { if (!cancelled) setError(e.message); }).finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, [selected, activeTarget?.id]);
  function download() { if (!inspection) return; const url = URL.createObjectURL(new Blob([JSON.stringify(inspection.dataset, null, 2)], { type: 'application/json' })); const a = document.createElement('a'); a.href = url; a.download = `golden-dataset-${inspection.dataset.id.slice(0, 8)}.json`; a.click(); URL.revokeObjectURL(url); }
  async function renameDataset() {
    const clean = renameName.trim();
    if (!selected || !clean || locked || busyAction) return;
    setBusyAction(true); setError(''); setNotice('');
    try {
      const updated = await api<Dataset>(`/api/datasets/${selected}`, { name: clean }, { method: 'PATCH' });
      setRows(prev => prev.map(r => r.id === selected ? { ...r, name: updated.name } : r));
      setInspection(prev => prev ? { ...prev, dataset: { ...prev.dataset, name: updated.name }, summary: { ...prev.summary, name: updated.name } } : prev);
      setRenaming(false);
      setNotice(tr(`Dataset rinominato in «${updated.name}».`, `Dataset renamed to "${updated.name}".`));
    } catch (e) { setError((e as Error).message); } finally { setBusyAction(false); }
  }
  async function deleteDataset() {
    if (!selected || locked || busyAction) return;
    const deletedId = selected;
    setBusyAction(true); setError(''); setNotice('');
    try {
      await api.delete<{ deleted: boolean }>(`/api/datasets/${deletedId}`);
      if (activeTarget && userStorage.getItem(datasetKey(activeTarget.id)) === deletedId) userStorage.removeItem(datasetKey(activeTarget.id));
      const nextRows = rows.filter(r => r.id !== deletedId);
      setRows(nextRows);
      setSelected(nextRows[0]?.id ?? '');
      setConfirmDelete(false);
      setRenaming(false);
      setNotice(tr('Golden dataset eliminato.', 'Golden dataset deleted.'));
    } catch (e) { setError((e as Error).message); } finally { setBusyAction(false); }
  }
  const filteredRows = rows.filter(row => {
    const q = datasetQuery.trim().toLocaleLowerCase(locale);
    return !q || `${row.name} ${row.id}`.toLocaleLowerCase(locale).includes(q);
  });
  return <section className="panel experiment-panel golden-dataset-panel" aria-label={tr('Gestione golden dataset', 'Golden dataset management')}><header className="experiment-heading"><div><span className="eyebrow">{tr('DATASET DI RIFERIMENTO', 'REFERENCE DATASET')}</span><h2>{tr('Il tuo golden dataset', 'Your golden dataset')}</h2><p>{tr('Carica le domande con le risposte attese e i passaggi che le sostengono. Usa dev per confrontare le impostazioni e test per verificare la proposta su domande separate.', 'Upload questions with reference answers and supporting passages. Use dev to tune settings and held-out test to verify.')}</p></div><ClipboardCheck size={28}/></header>
    {!activeTarget && <div className="experiment-note"><p>{tr('Carica il corpus per aggiungere domande e collegare le fonti ai documenti.', 'Upload your corpus to add questions and link evidence to documents.')}</p><button className="primary-button" onClick={onSetup}>{tr('Prepara il corpus', 'Prepare corpus')}</button></div>}
    {activeTarget && (
      <div className="golden-corpus">
        <strong>
          {activeTarget.name ? `${tr('Corpus selezionato', 'Selected corpus')}: ${activeTarget.name}` : tr('Corpus attuale', 'Current corpus')}
        </strong>
        <span>{activeTarget.documents} {tr('documenti', 'documents')} · {activeTarget.chunks} chunk · {activeTarget.id.slice(0, 8)}</span>
        {indexVersions.length > 0 && (
          <label>
            {tr('Corpus / Indice di riferimento', 'Reference corpus / index')}
            <select
              aria-label={tr('Corpus di riferimento per il golden dataset', 'Reference corpus for golden dataset')}
              disabled={loading || busyAction}
              value={activeTarget.id}
              onChange={e => setTargetIndexId(e.target.value)}
            >
              {indexVersions.map(v => (
                <option key={v.id} value={v.id}>
                  {v.name ? `${v.name} · ` : ''}{v.documents} {tr('doc', 'docs')} · {v.chunks} chunk · {v.id.slice(0, 8)}
                </option>
              ))}
            </select>
          </label>
        )}
        <small>{tr('Il corpus contiene i documenti. Il golden dataset contiene le domande e le risposte di riferimento usate per valutarli.', 'Corpus holds documents. Golden dataset holds reference questions and ground truth answers.')}</small>
      </div>
    )}
    <div className="compact-filter-bar"><input type="search" aria-label={tr('Cerca golden dataset', 'Search golden datasets')} placeholder={tr('Cerca dataset per nome…', 'Search datasets by name…')} value={datasetQuery} onChange={e => setDatasetQuery(e.target.value)}/></div>
    <label>{tr('Golden dataset salvati', 'Saved golden datasets')}<select aria-label={tr('Golden dataset salvati', 'Saved golden datasets')} disabled={loading} value={selected} onChange={e => setSelected(e.target.value)}><option value="">{filteredRows.length ? tr('Scegli un dataset', 'Choose a dataset') : tr('Nessun dataset corrispondente', 'No matching dataset')}</option>{filteredRows.map(row => <option key={row.id} value={row.id}>{row.name} · {row.questions_count} {tr('domande', 'questions')} · {row.id.slice(0, 6)}</option>)}</select></label>
    {loading && <p role="status"><LoaderCircle size={15} className="spin"/>{tr('Caricamento domande e fonti…', 'Loading questions & evidence…')}</p>}{error && <p className="integration-error" role="alert">{error}</p>}{notice && <p className="integration-notice" role="status">{notice}</p>}
    {inspection && <div className="golden-inspection"><div className="golden-summary"><div><strong>{inspection.summary.questions_count}</strong><span>{tr('Domande', 'Questions')}</span></div><div><strong>{inspection.summary.dev_count} / {inspection.summary.test_count}</strong><span>Dev / test</span></div><div><strong>{inspection.summary.reference_count}</strong><span>{tr('Risposte attese', 'Reference answers')}</span></div><div><strong>{inspection.summary.annotated_count}</strong><span>{tr('Domande con fonti', 'Annotated questions')}</span></div></div>
      <div className="golden-readiness"><span className={`tag ${inspection.same_corpus && inspection.evidence_valid ? 'green' : 'orange'}`}>{inspection.same_corpus ? tr('Stesso corpus', 'Same corpus') : tr('Corpus modificato · verifica le annotazioni', 'Corpus changed · check annotations')}</span>{inspection.compatibility_error && <p role="alert">{inspection.compatibility_error}</p>}{inspection.missing_answers > 0 && <p>{inspection.missing_answers} {tr('domande rispondibili senza risposta attesa: completa questi riferimenti per valutare la correttezza.', 'answerable questions missing reference answers.')}</p>}{inspection.missing_evidence > 0 && <p>{inspection.missing_evidence} {tr('domande rispondibili senza fonti annotate: completa questi passaggi per misurare il retrieval.', 'answerable questions missing annotated evidence.')}</p>}{inspection.summary.test_count === 0 && <p>{tr('Aggiungi domande test separate per verificare il risultato degli esperimenti.', 'Add held-out test questions to validate experiment winners.')}</p>}<small>{tr('Il controllo delle fonti verifica i riferimenti al documento. La correttezza delle risposte di riferimento richiede la tua revisione.', 'Span validation checks document offsets. Reference answer correctness requires human review.')}</small></div>
      <div className="integration-actions"><button className="primary-button" disabled={locked || busyAction || !activeTarget || !inspection.evidence_valid} onClick={async () => { if (!activeTarget) return; if (activeTarget.id !== index?.id) { setBusyAction(true); try { await api.post(`/api/indexes/${activeTarget.id}/activate`, {}); await onActivated?.(); } catch (e) { setError((e as Error).message); setBusyAction(false); return; } finally { setBusyAction(false); } } selectDataset(activeTarget.id, selected); onExperiments(); }}>{tr('Usa negli esperimenti', 'Use in experiments')}<ArrowRight size={14}/></button><button className="secondary-button" disabled={locked || busyAction} onClick={() => setImportDraft({ name: inspection.dataset.name + tr(' · revisione', ' · revision'), content: JSON.stringify({ questions: inspection.dataset.questions }, null, 2), revision: Date.now() })}><Copy size={14}/>{tr('Crea nuova versione', 'Create new version')}</button><button className="secondary-button" disabled={busyAction} onClick={download}><ArrowDownToLine size={14}/>{tr('Esporta golden dataset', 'Export golden dataset')}</button><button type="button" className="secondary-button" disabled={locked || busyAction} onClick={() => { setRenameName(inspection.dataset.name); setRenaming(true); setConfirmDelete(false); }}><Pencil size={14}/>{tr('Rinomina', 'Rename')}</button>{!confirmDelete && <button type="button" className="studio-remove" aria-label={tr(`Elimina dataset ${inspection.dataset.name}`, `Delete dataset ${inspection.dataset.name}`)} disabled={locked || busyAction} onClick={() => { setConfirmDelete(true); setRenaming(false); }}><Trash2 size={14}/>{tr('Elimina', 'Delete')}</button>}</div>
      {renaming && <div className="golden-inline-action" role="group" aria-label={tr('Rinomina golden dataset', 'Rename golden dataset')}><input aria-label={tr('Nuovo nome golden dataset', 'New golden dataset name')} maxLength={100} disabled={locked || busyAction} value={renameName} onChange={e => setRenameName(e.target.value)}/><button type="button" className="secondary-button" disabled={locked || busyAction || !renameName.trim()} onClick={renameDataset}>{tr('Salva nome', 'Save name')}</button><button type="button" className="text-button" disabled={busyAction} onClick={() => setRenaming(false)}>{tr('Annulla', 'Cancel')}</button></div>}
      {confirmDelete && <div className="integration-confirm" role="group" aria-label={tr(`Conferma eliminazione ${inspection.dataset.name}`, `Confirm deleting ${inspection.dataset.name}`)}><span>{tr('Eliminare', 'Delete')} «{inspection.dataset.name}»?</span><button type="button" className="studio-remove" disabled={locked || busyAction} onClick={deleteDataset}><Trash2 size={14}/>{tr('Conferma eliminazione', 'Confirm delete')}</button><button type="button" className="text-button" disabled={busyAction} onClick={() => setConfirmDelete(false)}>{tr('Annulla', 'Cancel')}</button></div>}
      <details className="golden-questions"><summary>{tr('Domande, risposte attese e fonti', 'Questions, expected answers & evidence')} · {inspection.summary.questions_count}</summary>{inspection.dataset.questions.map(question => <article className="golden-question" key={question.id}><header><span className={`tag ${question.split === 'test' ? 'purple' : ''}`}>{question.split.toUpperCase()}</span><small>{question.id} · {question.answerable ? tr('Rispondibile', 'Answerable') : tr('Non rispondibile', 'Unanswerable')}</small></header><h3>{question.question}</h3><strong>{tr('Risposta attesa', 'Expected answer')}</strong><p>{question.expected_answer || (question.answerable ? tr('Da completare', 'Pending') : tr('Astenersi: risposta assente dai documenti.', 'Abstain: not in documents.'))}</p>{inspection.evidence_previews[question.id]?.map((group, i) => <div className="golden-evidence" key={i}><small>{tr('Gruppo di evidenze', 'Evidence group')} {i + 1}</small>{group.map((source, j) => <blockquote key={j}><strong>{source.name}</strong><p>{source.text}{source.truncated ? '…' : ''}</p><small>{tr('Caratteri', 'Chars')} {source.start}–{source.end}</small></blockquote>)}</div>)}</article>)}</details>
    </div>}
    {activeTarget && <DatasetEditor indexId={activeTarget.id} documentNames={activeTarget.names} disabled={locked} importDraft={importDraft} onSaved={async id => { setImportDraft(null); await refresh(id); }}/>}<p className="golden-footnote">{tr('Ogni salvataggio crea una versione identificata dal contenuto. I dataset restano nel workspace e sono disponibili anche nel pannello Sperimenta parametri.', 'Every save creates a content-addressed version. Datasets remain in your workspace and are available in Experiments.')}</p>
  </section>;
}
