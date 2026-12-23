import { WandSparkles } from 'lucide-react';
import { getMemoryLabels, type RewriteResult as RewriteValue } from './memoryTypes';
import { useUIPreferences } from './uiPreferences';

export function RewriteResult({ value }: { value: RewriteValue | null | undefined }) {
  const { locale, tr } = useUIPreferences();
  const memoryLabels = getMemoryLabels(locale);
  if (!value) return null;
  return <div className={`rewrite-result ${value.status === 'needs_clarification' || value.error ? 'memory-warning' : ''}`}><div><WandSparkles size={16}/><strong>{value.status === 'needs_clarification' ? tr('Serve un chiarimento', 'Clarification needed') : 'Query Rewrite'}</strong><span className="tag">{value.status}</span></div><p><b>{tr('Domanda originale:', 'Original question:')}</b> {value.original}</p><p><b>{value.status === 'needs_clarification' ? tr('Chiarimento:', 'Clarification:') : tr('Query per ricerca e risposta:', 'Rewritten query:')}</b> {value.clarification && value.status === 'needs_clarification' ? value.clarification : value.query}</p><small>{value.reason ?? value.error}</small>{value.memory && <small>{memoryLabels[String(value.memory.config.strategy)]} · {value.memory.entries.length} {tr('elementi', 'entries')} · {value.memory.tokens_e5} token E5 · {value.memory.truncated ? tr('Contesto ridotto dal budget', 'Context truncated to budget') : tr('Entro il budget', 'Within budget')}</small>}<details><summary>{tr('Memoria selezionata e riferimenti usati', 'Selected memory & references')}</summary><pre>{JSON.stringify(locale === 'it' ? { memoria: value.memory, riferimenti: value.used_memory_ids, errore: value.error, consumi: value.diagnostics } : { memory: value.memory, references: value.used_memory_ids, error: value.error, usage: value.diagnostics }, null, 2)}</pre></details></div>;
}
