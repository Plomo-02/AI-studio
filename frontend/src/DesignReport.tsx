import { useEffect, useState } from 'react';
import { api } from './api';
import type { Graph } from './graphTypes';
import { ArrowDownToLine } from 'lucide-react';
import { type Locale, useUIPreferences } from './uiPreferences';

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
function getCriteriaLabels(locale: Locale): Record<string, string> {
  return locale === 'it'
    ? {
        goal_fit: 'Copertura degli obiettivi',
        end_to_end: 'Percorso completo dei dati',
        evidence_policy: 'Fonti, calcolo e astensione',
        complexity: 'Complessità giustificata',
        testability: 'Piano di verifica',
        assumptions: 'Ipotesi esplicite',
      }
    : {
        goal_fit: 'Goal fit',
        end_to_end: 'End-to-end data path',
        evidence_policy: 'Sources, computation & abstention',
        complexity: 'Justified complexity',
        testability: 'Verification plan',
        assumptions: 'Explicit assumptions',
      };
}

function getStageLabels(locale: Locale): Record<string, string> {
  return locale === 'it'
    ? {
        ingestion: 'Documenti e parsing',
        indexing: 'Chunking e indici',
        query: 'Preparazione domanda',
        retrieval: 'Recupero evidenze',
        context: 'Composizione contesto',
        generation: 'Risposta',
        tools: 'Strumenti',
        memory: 'Memoria',
        evaluation: 'Valutazione',
      }
    : {
        ingestion: 'Documents & parsing',
        indexing: 'Chunking & indexes',
        query: 'Query prep',
        retrieval: 'Evidence retrieval',
        context: 'Context composition',
        generation: 'Generation',
        tools: 'Tools',
        memory: 'Memory',
        evaluation: 'Evaluation',
      };
}

export type DesignCompilation = {
  candidate: { name: string; graph: Graph; resources: { key: string; kind: string }[] };
  preservation: { status: string };
  validation: { structural: boolean; resources_ready: boolean; can_run: boolean };
  plan: { warnings: string[] };
  quality_measured: boolean;
};

export function DesignReport({ design, review, jobId, designHash, compilation: initialCompilation, active, onUse }: { design: PipelineDesign; review?: DesignReview; jobId: string; designHash?: string; compilation?: DesignCompilation; active?: boolean; onUse: (graph: Graph, name: string) => void }) {
  const { locale, tr } = useUIPreferences();
  const criteria = getCriteriaLabels(locale);
  const stages = getStageLabels(locale);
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
  return <section className="advisor-candidates" aria-label={tr('Progetto teorico della pipeline', 'Conceptual pipeline design')}>
    <header><span className="eyebrow">{tr('1 · PROGETTO TEORICO', '1 · CONCEPTUAL DESIGN')}</span><h3>{design.title}</h3><p>{design.summary}</p></header>
    <p className="advisor-note">{tr('Questo schema descrive la pipeline desiderata. La coerenza teorica, la conversione in Flowgraph e la qualità misurata sono verifiche distinte.', 'This schema describes the intended pipeline. Conceptual coherence, Flowgraph compilation, and measured quality are separate checks.')}</p>
    <a className="secondary-button" href={`/api/advisor/jobs/${jobId}/design`} download><ArrowDownToLine size={15}/>{tr('Scarica JSON teorico', 'Download design JSON')}</a>
    <div className="advisor-design-components">{design.components.map(component => <article className="advisor-candidate" key={component.id}>
      <header><h4>{component.name}</h4><span className="tag">{stages[component.stage] ?? component.stage}</span></header>
      <p>{component.responsibility}</p><p><strong>{tr('Scelta: ', 'Approach: ')}</strong>{component.approach}</p><p><strong>{tr('Motivo: ', 'Rationale: ')}</strong>{component.rationale}</p>
      <p>{tr('Riceve: ', 'Inputs: ')}{component.inputs.join(' · ')}<br/>{tr('Produce: ', 'Outputs: ')}{component.outputs.join(' · ')}</p>
      {!!component.depends_on.length && <p>{tr('Dipende da: ', 'Depends on: ')}{component.depends_on.map(componentName).join(' · ')}</p>}
    </article>)}</div>
    <details open><summary>{tr('Requisiti e verifica prevista', 'Requirements & planned verification')}</summary>{design.requirements_coverage.map((item, i) => <div key={i}><p><strong>{item.requirement}</strong> · {item.component_ids.map(componentName).join(', ')}</p><p>{item.verification}</p></div>)}</details>
    <details><summary>{tr('Fonti, calcolo, astensione e contenuti non affidabili', 'Sources, computation, abstention & untrusted content')}</summary><p>{design.policies.factual_claims}</p><p>{design.policies.calculations}</p><p>{design.policies.abstention}</p><p>{design.policies.untrusted_content}</p></details>
    <details><summary>{tr('Alternative e confronti da fare', 'Alternatives & comparisons to run')}</summary>{design.alternatives.map((alternative, i) => <article key={i}><h4>{alternative.name}</h4><p>{alternative.approach}</p><p>{alternative.tradeoff}</p><p>{tr('Prova decisiva: ', 'Decision test: ')}{alternative.decision_test}</p></article>)}<p><strong>Baseline: </strong>{design.evaluation.baseline}</p><p>{tr('Metriche: ', 'Metrics: ')}{design.evaluation.metrics.join(' · ')}</p><ul>{design.evaluation.dev_cases.map((item, i) => <li key={i}>{item}</li>)}</ul><ul>{design.evaluation.acceptance_criteria.map((item, i) => <li key={i}>{item}</li>)}</ul></details>
    <details><summary>{tr('Ipotesi, domande aperte e fattibilità da verificare', 'Assumptions, open questions & feasibility')}</summary><ul>{[...design.assumptions, ...design.open_questions, ...design.implementation_notes].map((item, i) => <li key={i}>{item}</li>)}</ul></details>
    {review && <section aria-label={tr('Revisione teorica', 'Conceptual review')}><span className="eyebrow">{tr('2 · REVISIONE TEORICA', '2 · CONCEPTUAL REVIEW')}</span><h3>{({ coherent: tr('Progetto coerente secondo il revisore', 'Design coherent per reviewer'), revise: tr('Progetto da rivedere', 'Design needs revision'), insufficient_information: tr('Informazioni insufficienti', 'Insufficient information') })[review.verdict]}</h3><p>{review.summary}</p><ul>{review.checks.map(check => <li key={check.criterion}><strong>{criteria[check.criterion]}</strong> · {({ pass: tr('Coerente', 'Pass'), issue: tr('Problema', 'Issue'), unknown: tr('Da chiarire', 'Unclear') })[check.status]}<p>{check.explanation}</p></li>)}</ul>{review.issues.map((issue, i) => <p className="integration-error" key={i}>{issue}</p>)}<p className="advisor-hint">{tr('Giudizio del modello sulla coerenza del progetto. Non dimostra prestazioni, fattibilità o superiorità sulla baseline.', 'Model assessment of design coherence. Does not prove runtime performance, feasibility, or superiority over baseline.')}</p></section>}
    <section aria-label={tr('Compilazione deterministica', 'Deterministic compilation')}><span className="eyebrow">{tr('3 · CONVERSIONE IN FLOWGRAPH', '3 · FLOWGRAPH COMPILATION')}</span>
      <p className="advisor-note">{tr('La compilazione copia le configurazioni degli specialisti nei template supportati e verifica ogni campo. Non costruisce risorse, non esegue query e non misura la qualità.', 'Compilation copies specialist configurations into supported templates and validates every field. It does not build resources, run queries, or measure quality.')}</p>
      {design.flowgraph_recipe ? <p>Template: {design.flowgraph_recipe.template} · {tr('Specifiche: ', 'Specs: ')}{design.flowgraph_recipe.retrieval_spec}, {design.flowgraph_recipe.context_spec}, {design.flowgraph_recipe.generation_spec}</p> : <p>{tr('Questo progetto non include una ricetta compilabile. Agenti generici, memoria, tool e trasformazioni avanzate richiedono ancora un mapping dedicato.', 'This design has no compilable recipe yet. Generic agents, memory, tools, and advanced transforms require dedicated mapping.')}</p>}
      <button className="secondary-button" disabled={!design.flowgraph_recipe || review?.verdict !== 'coherent' || active || busy} onClick={compile}>{busy ? tr('Verifica in corso…', 'Verifying…') : tr('Compila e verifica senza eseguire', 'Compile and validate without running')}</button>
      {error && <p className="integration-error" role="alert">{error}</p>}
      {compilation && <div><p>{tr('Struttura: ', 'Structure: ')}{compilation.validation.structural ? tr('valida', 'valid') : tr('da correggere', 'needs fixes')} · {tr('Conservazione parametri: ', 'Parameter preservation: ')}{compilation.preservation.status === 'passed' ? tr('verificata', 'verified') : tr('da verificare', 'needs verification')} · {tr('Risorse: ', 'Resources: ')}{compilation.validation.resources_ready ? tr('pronte', 'ready') : tr('mancanti', 'missing')} · {tr('Esecuzione secondo il piano: ', 'Execution per plan: ')}{compilation.validation.can_run ? tr('disponibile', 'ready') : tr('bloccata', 'blocked')}</p>
        {compilation.plan.warnings.map((warning, i) => <p key={i}>{warning}</p>)}
        <p>{tr('Qualità sperimentale non misurata.', 'Experimental quality not measured.')}</p>
        <a className="secondary-button" href={`/api/advisor/jobs/${jobId}/compilation`} download>{tr('Scarica Flowgraph, risorse e verifica', 'Download Flowgraph, resources & verification')}</a>
        <button className="primary-button" disabled={!compilation.validation.can_run || active} onClick={() => onUse(compilation.candidate.graph, compilation.candidate.name)}>{tr('Apri nel canvas', 'Open on canvas')}</button>
      </div>}
    </section>
    <details><summary>{tr('Schema JSON del progetto', 'Design JSON schema')}</summary><pre>{JSON.stringify(design, null, 2)}</pre><small>{tr('Versione', 'Version')} {design.schema_version}{designHash ? ` · ${tr('impronta', 'hash')} ${designHash.slice(0, 12)}` : ''}</small></details>
  </section>;
}
