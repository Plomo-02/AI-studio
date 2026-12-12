import type { KnowledgeConfig } from './knowledgeTypes';
import type { Locale } from './uiPreferences';
export type Conversation = { id: string; index_id: string; title: string; revision: number; turns: number; config: KnowledgeConfig; messages?: { id: string; sequence: number; question: string; answer: string | null; clarification: string | null; resolved: string | null; status: string }[] };
export type RewriteResult = { status: string; original: string; query: string; reason?: string; error?: string; clarification?: string | null; used_memory_ids?: string[]; memory?: MemorySnapshot; diagnostics?: KnowledgeConfig };
export type MemorySnapshot = { config: KnowledgeConfig; conversation_id: string | null; entries: { id: string; sequence: number; text: string }[]; tokens_e5: number; bytes: number; candidate_turns: number; omitted_turns: number; truncated: boolean; summary?: KnowledgeConfig | null };

export const memoryLabelsIt: Record<string, string> = { none: 'Disattivata', buffer: 'Buffer cronologico', window: 'Finestra di turni', token_window: 'Finestra a token', summary: 'Riassunto progressivo', summary_window: 'Riassunto + ultimi turni', retrieval: 'Recupero dei ricordi', hybrid: 'Ultimi turni + recupero' };
export const memoryLabelsEn: Record<string, string> = { none: 'Disabled', buffer: 'Chronological buffer', window: 'Turn window', token_window: 'Token window', summary: 'Progressive summary', summary_window: 'Summary + recent turns', retrieval: 'Memory retrieval', hybrid: 'Recent turns + retrieval' };
export function getMemoryLabels(locale: Locale = 'en'): Record<string, string> {
  return locale === 'it' ? memoryLabelsIt : memoryLabelsEn;
}
export const memoryLabels: Record<string, string> = memoryLabelsEn;
