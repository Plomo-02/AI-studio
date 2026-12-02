import { useEffect, useState } from 'react';
import { ArrowDownToLine, ArrowRight, ClipboardCheck, Copy, LoaderCircle, Pencil, Trash2 } from 'lucide-react';
import { DatasetEditor } from './DatasetEditor';
import { api } from './api';
import { datasetKey, selectDataset } from './datasetSelection';
import { userStorage } from './userStorage';
import type { Status } from './types';
import './golden-dataset.css';

type Summary = { id: string; name: string; questions_count: number; dev_count: number; test_count: number; annotated_count: number; reference_count: number };
type Item = { id: string; question: string; expected_answer: string; answerable: boolean; split: string; category: string; evidence_sets: { document_id: string; start: number; end: number }[][] };
type Dataset = { id: string; name: string; questions: Item[] };
type Inspection = { dataset: Dataset; summary: Summary; same_corpus: boolean; evidence_valid: boolean; compatibility_error: string | null; missing_answers: number; missing_evidence: number; evidence_previews: Record<string, { name: string; text: string; start: number; end: number; truncated: boolean }[][]> };

export function GoldenDatasetPanel({ index, locked, onExperiments, onSetup }: { index: Status['index']; locked: boolean; onExperiments: () => void; onSetup: () => void }) {
  const [rows, setRows] = useState<Summary[]>([]), [selected, setSelected] = useState(''), [inspection, setInspection] = useState<Inspection | null>(null);
  const [loading, setLoading] = useState(false), [error, setError] = useState(''), [notice, setNotice] = useState('');
  const [busyAction, setBusyAction] = useState(false);
  const [renaming, setRenaming] = useState(false), [renameName, setRenameName] = useState('');
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [datasetQuery, setDatasetQuery] = useState('');
  const [importDraft, setImportDraft] = useState<{ name: string; content: string; revision: number } | null>(null);
  const refresh = async (preferred?: string) => { const values = await api<Summary[]>('/api/datasets'); setRows(values); setSelected(previous => preferred !== undefined ? preferred : (values.some(v => v.id === previous) ? previous : values.find(v => v.id === userStorage.getItem(datasetKey(index?.id ?? '')))?.id ?? values[0]?.id ?? '')); };
  useEffect(() => { refresh().catch(e => setError(e.message)); }, [index?.id]);
  useEffect(() => {
    setInspection(null); setRenaming(false); setConfirmDelete(false); if (!selected) return;
    let cancelled = false; setLoading(true); setError('');
    api<Inspection>(`/api/datasets/${selected}/inspect${index ? `?index_id=${index.id}` : ''}`).then(value => { if (!cancelled) setInspection(value); }).catch(e => { if (!cancelled) setError(e.message); }).finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, [selected, index?.id]);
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
      setNotice(`Dataset rinominato in «${updated.name}».`);
    } catch (e) { setError((e as Error).message); } finally { setBusyAction(false); }
  }
  async function deleteDataset() {
    if (!selected || locked || busyAction) return;
    const deletedId = selected;
    setBusyAction(true); setError(''); setNotice('');
    try {
      await api.delete<{ deleted: boolean }>(`/api/datasets/${deletedId}`);
      if (index && userStorage.getItem(datasetKey(index.id)) === deletedId) userStorage.removeItem(datasetKey(index.id));
      const nextRows = rows.filter(r => r.id !== deletedId);
      setRows(nextRows);
      setSelected(nextRows[0]?.id ?? '');
      setConfirmDelete(false);
      setRenaming(false);
      setNotice('Golden dataset eliminato.');
    } catch (e) { setError((e as Error).message); } finally { setBusyAction(false); }
  }
  const filteredRows = rows.filter(row => {
    const q = datasetQuery.trim().toLocaleLowerCase('it');
    return !q || `${row.name} ${row.id}`.toLocaleLowerCase('it').includes(q);
  });
  return <section className="panel experiment-panel golden-dataset-panel" aria-label="Gestione golden dataset"><header className="experiment-heading"><div><span className="eyebrow">DATASET DI RIFERIMENTO</span><h2>Il tuo golden dataset</h2><p>Carica le domande con le risposte attese e i passaggi che le sostengono. Usa dev per confrontare le impostazioni e test per verificare la proposta su domande separate.</p></div><ClipboardCheck size={28}/></header>
    {!index && <div className="experiment-note"><p>Carica il corpus per aggiungere domande e collegare le fonti ai documenti.</p><button className="primary-button" onClick={onSetup}>Prepara il corpus</button></div>}
    {index && <div className="golden-corpus"><strong>Corpus attuale</strong><span>{index.documents} documenti · {index.chunks} chunk · {index.id.slice(0, 8)}</span><small>Il corpus contiene i documenti. Il golden dataset contiene le domande e le risposte di riferimento usate per valutarli.</small></div>}
    <div className="compact-filter-bar"><input type="search" aria-label="Cerca golden dataset" placeholder="Cerca dataset per nome…" value={datasetQuery} onChange={e => setDatasetQuery(e.target.value)}/></div>
    <label>Golden dataset salvati<select aria-label="Golden dataset salvati" disabled={loading} value={selected} onChange={e => setSelected(e.target.value)}><option value="">{filteredRows.length ? 'Scegli un dataset' : 'Nessun dataset corrispondente'}</option>{filteredRows.map(row => <option key={row.id} value={row.id}>{row.name} · {row.questions_count} domande · {row.id.slice(0, 6)}</option>)}</select></label>
    {loading && <p role="status"><LoaderCircle size={15} className="spin"/>Caricamento domande e fonti…</p>}{error && <p className="integration-error" role="alert">{error}</p>}{notice && <p className="integration-notice" role="status">{notice}</p>}
    {inspection && <div className="golden-inspection"><div className="golden-summary"><div><strong>{inspection.summary.questions_count}</strong><span>Domande</span></div><div><strong>{inspection.summary.dev_count} / {inspection.summary.test_count}</strong><span>Dev / test</span></div><div><strong>{inspection.summary.reference_count}</strong><span>Risposte attese</span></div><div><strong>{inspection.summary.annotated_count}</strong><span>Domande con fonti</span></div></div>
      <div className="golden-readiness"><span className={`tag ${inspection.same_corpus && inspection.evidence_valid ? 'green' : 'orange'}`}>{inspection.same_corpus ? 'Stesso corpus' : 'Corpus modificato · verifica le annotazioni'}</span>{inspection.compatibility_error && <p role="alert">{inspection.compatibility_error}</p>}{inspection.missing_answers > 0 && <p>{inspection.missing_answers} domande rispondibili senza risposta attesa: completa questi riferimenti per valutare la correttezza.</p>}{inspection.missing_evidence > 0 && <p>{inspection.missing_evidence} domande rispondibili senza fonti annotate: completa questi passaggi per misurare il retrieval.</p>}{inspection.summary.test_count === 0 && <p>Aggiungi domande test separate per verificare il risultato degli esperimenti.</p>}<small>Il controllo delle fonti verifica i riferimenti al documento. La correttezza delle risposte di riferimento richiede la tua revisione.</small></div>
      <div className="integration-actions"><button className="primary-button" disabled={locked || busyAction || !index || !inspection.evidence_valid} onClick={() => { if (!index) return; selectDataset(index.id, selected); onExperiments(); }}>Usa negli esperimenti<ArrowRight size={14}/></button><button className="secondary-button" disabled={locked || busyAction} onClick={() => setImportDraft({ name: inspection.dataset.name+' · revisione', content: JSON.stringify({ questions: inspection.dataset.questions }, null, 2), revision: Date.now() })}><Copy size={14}/>Crea nuova versione</button><button className="secondary-button" disabled={busyAction} onClick={download}><ArrowDownToLine size={14}/>Esporta golden dataset</button><button type="button" className="secondary-button" disabled={locked || busyAction} onClick={() => { setRenameName(inspection.dataset.name); setRenaming(true); setConfirmDelete(false); }}><Pencil size={14}/>Rinomina</button>{!confirmDelete && <button type="button" className="studio-remove" aria-label={`Elimina dataset ${inspection.dataset.name}`} disabled={locked || busyAction} onClick={() => { setConfirmDelete(true); setRenaming(false); }}><Trash2 size={14}/>Elimina</button>}</div>
      {renaming && <div className="golden-inline-action" role="group" aria-label="Rinomina golden dataset"><input aria-label="Nuovo nome golden dataset" maxLength={100} disabled={locked || busyAction} value={renameName} onChange={e => setRenameName(e.target.value)}/><button type="button" className="secondary-button" disabled={locked || busyAction || !renameName.trim()} onClick={renameDataset}>Salva nome</button><button type="button" className="text-button" disabled={busyAction} onClick={() => setRenaming(false)}>Annulla</button></div>}
      {confirmDelete && <div className="integration-confirm" role="group" aria-label={`Conferma eliminazione ${inspection.dataset.name}`}><span>Eliminare «{inspection.dataset.name}»?</span><button type="button" className="studio-remove" disabled={locked || busyAction} onClick={deleteDataset}><Trash2 size={14}/>Conferma eliminazione</button><button type="button" className="text-button" disabled={busyAction} onClick={() => setConfirmDelete(false)}>Annulla</button></div>}
      <details className="golden-questions"><summary>Domande, risposte attese e fonti · {inspection.summary.questions_count}</summary>{inspection.dataset.questions.map(question => <article className="golden-question" key={question.id}><header><span className={`tag ${question.split === 'test' ? 'purple' : ''}`}>{question.split.toUpperCase()}</span><small>{question.id} · {question.answerable ? 'Rispondibile' : 'Non rispondibile'}</small></header><h3>{question.question}</h3><strong>Risposta attesa</strong><p>{question.expected_answer || (question.answerable ? 'Da completare' : 'Astenersi: risposta assente dai documenti.')}</p>{inspection.evidence_previews[question.id]?.map((group, i) => <div className="golden-evidence" key={i}><small>Gruppo di evidenze {i + 1}</small>{group.map((source, j) => <blockquote key={j}><strong>{source.name}</strong><p>{source.text}{source.truncated ? '…' : ''}</p><small>Caratteri {source.start}–{source.end}</small></blockquote>)}</div>)}</article>)}</details>
    </div>}
    {index && <DatasetEditor indexId={index.id} documentNames={index.names} disabled={locked} importDraft={importDraft} onSaved={async id => { setImportDraft(null); await refresh(id); }}/>}<p className="golden-footnote">Ogni salvataggio crea una versione identificata dal contenuto. I dataset restano nel tuo account e sono disponibili anche nel pannello Sperimenta parametri.</p>
  </section>;
}
