import { useEffect, useState } from 'react';
import { integrationApi as api } from './MCPConnections';
import type { Graph } from './graphTypes';
import { ArrowDownToLine } from 'lucide-react';

export type PipelineDesign = {
  schema_version: 1;
  artifact_type: 'pipeline_design';
  title: string;
  summary: string;
  components: { id: string; name: string; stage: string; responsibility: string; approach: string; rationale: string; inputs: string[]; outputs: string[]; depends_on: string[] }[];
  requirements_coverage: { requirement: string; component_ids: string[]; verification: string }[];
  policies: { factual_claims: string; calculations: string; abstention: string; untrusted_content: string };
  alternatives: { name: string; approach: string; tradeoff: string; decision_test: string }[];
  evaluation: { baseline: string; dev_cases: string[]; metrics: string[]; acceptance_criteria: string[] };
  assumptions: string[];
  open_questions: string[];
  implementation_notes: string[];
  flowgraph_recipe?: { template: string; retrieval_spec: string; context_spec: string; generation_spec: string } | null;
};
export type DesignReview = { verdict: 'coherent' | 'revise' | 'insufficient_information'; summary: string; checks: { criterion: string; status: 'pass' | 'issue' | 'unknown'; explanation: string }[]; issues: string[] };
const criteria: Record<string, string> = { goal_fit: 'Copertura degli obiettivi', end_to_end: 'Percorso completo dei dati', evidence_policy: 'Fonti, calcolo e astensione', complexity: 'Complessità giustificata', testability: 'Piano di verifica', assumptions: 'Ipotesi esplicite' };
const stages: Record<string, string> = { ingestion: 'Documenti e parsing', indexing: 'Chunking e indici', query: 'Preparazione domanda', retrieval: 'Recupero evidenze', context: 'Composizione contesto', generation: 'Risposta', tools: 'Strumenti', memory: 'Memoria', evaluation: 'Valutazione' };

export type DesignCompilation = {
  candidate: { name: string; graph: Graph; resources: { key: string; kind: string }[] };
  preservation: { status: string };
  validation: { structural: boolean; resources_ready: boolean; can_run: boolean };
  plan: { warnings: string[] };
  quality_measured: boolean;
};

export function DesignReport({ design, review, jobId, designHash, compilation: initialCompilation, active, onUse }: { design: PipelineDesign; review?: DesignReview; jobId: string; designHash?: string; compilation?: DesignCompilation; active?: boolean; onUse: (graph: Graph, name: string) => void }) {
  const [compilation, setCompilation] = useState(initialCompilation);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  useEffect(() => { setCompilation(initialCompilation); setError(''); }, [jobId, initialCompilation]);
  async function compile() {
    setBusy(true); setError('');
    try { setCompilation(await api<DesignCompilation>(`/api/advisor/jobs/${jobId}/compile`, {})); }
    catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }
  const componentName = (id: string) => design.components.find(component => component.id === id)?.name ?? id;
  return <section className="advisor-candidates" aria-label="Progetto teorico della pipeline">
    <header><span className="eyebrow">1 · PROGETTO TEORICO</span><h3>{design.title}</h3><p>{design.summary}</p></header>
    <p className="advisor-note">Questo schema descrive la pipeline desiderata. La coerenza teorica, la conversione in Flowgraph e la qualità misurata sono verifiche distinte.</p>
    <a className="secondary-button" href={`/api/advisor/jobs/${jobId}/design`} download><ArrowDownToLine size={15}/>Scarica JSON teorico</a>
    <div className="advisor-design-components">{design.components.map(component => <article className="advisor-candidate" key={component.id}>
      <header><h4>{component.name}</h4><span className="tag">{stages[component.stage] ?? component.stage}</span></header>
      <p>{component.responsibility}</p><p><strong>Scelta: </strong>{component.approach}</p><p><strong>Motivo: </strong>{component.rationale}</p>
      <p>Riceve: {component.inputs.join(' · ')}<br/>Produce: {component.outputs.join(' · ')}</p>
      {!!component.depends_on.length && <p>Dipende da: {component.depends_on.map(componentName).join(' · ')}</p>}
    </article>)}</div>
    <details open><summary>Requisiti e verifica prevista</summary>{design.requirements_coverage.map((item, i) => <div key={i}><p><strong>{item.requirement}</strong> · {item.component_ids.map(componentName).join(', ')}</p><p>{item.verification}</p></div>)}</details>
    <details><summary>Fonti, calcolo, astensione e contenuti non affidabili</summary><p>{design.policies.factual_claims}</p><p>{design.policies.calculations}</p><p>{design.policies.abstention}</p><p>{design.policies.untrusted_content}</p></details>
    <details><summary>Alternative e confronti da fare</summary>{design.alternatives.map((alternative, i) => <article key={i}><h4>{alternative.name}</h4><p>{alternative.approach}</p><p>{alternative.tradeoff}</p><p>Prova decisiva: {alternative.decision_test}</p></article>)}<p><strong>Baseline: </strong>{design.evaluation.baseline}</p><p>Metriche: {design.evaluation.metrics.join(' · ')}</p><ul>{design.evaluation.dev_cases.map((item, i) => <li key={i}>{item}</li>)}</ul><ul>{design.evaluation.acceptance_criteria.map((item, i) => <li key={i}>{item}</li>)}</ul></details>
    <details><summary>Ipotesi, domande aperte e fattibilità da verificare</summary><ul>{[...design.assumptions, ...design.open_questions, ...design.implementation_notes].map((item, i) => <li key={i}>{item}</li>)}</ul></details>
    {review && <section aria-label="Revisione teorica"><span className="eyebrow">2 · REVISIONE TEORICA</span><h3>{({ coherent: 'Progetto coerente secondo il revisore', revise: 'Progetto da rivedere', insufficient_information: 'Informazioni insufficienti' })[review.verdict]}</h3><p>{review.summary}</p><ul>{review.checks.map(check => <li key={check.criterion}><strong>{criteria[check.criterion]}</strong> · {({ pass: 'Coerente', issue: 'Problema', unknown: 'Da chiarire' })[check.status]}<p>{check.explanation}</p></li>)}</ul>{review.issues.map((issue, i) => <p className="integration-error" key={i}>{issue}</p>)}<p className="advisor-hint">Giudizio del modello sulla coerenza del progetto. Non dimostra prestazioni, fattibilità o superiorità sulla baseline.</p></section>}
    <section aria-label="Compilazione deterministica"><span className="eyebrow">3 · CONVERSIONE IN FLOWGRAPH</span>
      <p className="advisor-note">La compilazione copia le configurazioni degli specialisti nei template supportati e verifica ogni campo. Non costruisce risorse, non esegue query e non misura la qualità.</p>
      {design.flowgraph_recipe ? <p>Template: {design.flowgraph_recipe.template} · Specifiche: {design.flowgraph_recipe.retrieval_spec}, {design.flowgraph_recipe.context_spec}, {design.flowgraph_recipe.generation_spec}</p> : <p>Questo progetto non include una ricetta compilabile. Agenti generici, memoria, tool e trasformazioni avanzate richiedono ancora un mapping dedicato.</p>}
      <button className="secondary-button" disabled={!design.flowgraph_recipe || review?.verdict !== 'coherent' || active || busy} onClick={compile}>{busy ? 'Verifica in corso…' : 'Compila e verifica senza eseguire'}</button>
      {error && <p className="integration-error" role="alert">{error}</p>}
      {compilation && <div><p>Struttura: {compilation.validation.structural ? 'valida' : 'da correggere'} · Conservazione parametri: {compilation.preservation.status === 'passed' ? 'verificata' : 'da verificare'} · Risorse: {compilation.validation.resources_ready ? 'pronte' : 'mancanti'} · Esecuzione secondo il piano: {compilation.validation.can_run ? 'disponibile' : 'bloccata'}</p>
        {compilation.plan.warnings.map((warning, i) => <p key={i}>{warning}</p>)}
        <p>Qualità sperimentale non misurata.</p>
        <a className="secondary-button" href={`/api/advisor/jobs/${jobId}/compilation`} download>Scarica Flowgraph, risorse e verifica</a>
        <button className="primary-button" disabled={!compilation.validation.can_run || active} onClick={() => onUse(compilation.candidate.graph, compilation.candidate.name)}>Apri nel canvas</button>
      </div>}
    </section>
    <details><summary>Schema JSON del progetto</summary><pre>{JSON.stringify(design, null, 2)}</pre><small>Versione {design.schema_version}{designHash ? ` · impronta ${designHash.slice(0, 12)}` : ''}</small></details>
  </section>;
}
