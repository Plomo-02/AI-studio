import { apiRequest } from './api';
import type { LateChunkingMode } from './providerCapabilities';

export const BUILT_IN_DEFAULT_PIPELINE_ID = '__default__';

export interface IngestionPipeline {
  id: string;
  name: string;
  description: string;
  parsing: Record<string, unknown>;
  chunking: Record<string, unknown>;
  collection_mode: 'replace' | 'append';
  prepare_embeddings: boolean;
  late_chunking_mode: LateChunkingMode;
  created_at: number;
  updated_at: number;
}

export interface IngestionPipelineUpsert {
  id?: string;
  name: string;
  description?: string;
  parsing: Record<string, unknown>;
  chunking: Record<string, unknown>;
  collection_mode: 'replace' | 'append';
  prepare_embeddings: boolean;
  late_chunking_mode: LateChunkingMode;
}

export interface PipelineSummary {
  ragStrategy: string;
  chunking: string;
  parsing: string;
  indexing: string;
}

export function listIngestionPipelines(signal?: AbortSignal): Promise<IngestionPipeline[]> {
  return apiRequest<IngestionPipeline[]>('/api/ingestion-pipelines', { signal });
}

export function saveIngestionPipeline(payload: IngestionPipelineUpsert): Promise<IngestionPipeline> {
  return apiRequest<IngestionPipeline>('/api/ingestion-pipelines', {
    method: 'POST',
    body: payload,
  });
}

export function deleteIngestionPipeline(id: string): Promise<{ deleted: boolean; id: string }> {
  return apiRequest<{ deleted: boolean; id: string }>(
    `/api/ingestion-pipelines/${encodeURIComponent(id)}`,
    { method: 'DELETE' },
  );
}

const STRATEGY_LABELS: Record<string, { it: string; en: string }> = {
  tokens: { it: 'Token', en: 'Tokens' },
  characters: { it: 'Caratteri', en: 'Characters' },
  sentences: { it: 'Frasi', en: 'Sentences' },
  paragraphs: { it: 'Paragrafi', en: 'Paragraphs' },
  recursive: { it: 'Ricorsivo', en: 'Recursive' },
  structure: { it: 'Structure-aware', en: 'Structure-aware' },
  code: { it: 'Code-aware', en: 'Code-aware' },
  semantic: { it: 'Semantico AI', en: 'Semantic AI' },
  parent_child: { it: 'Parent–child', en: 'Parent–child' },
  sentence_window: { it: 'Sentence window', en: 'Sentence window' },
};

const PARSE_MODE_LABELS: Record<string, { it: string; en: string }> = {
  text: { it: 'Solo testo', en: 'Text only' },
  layout: { it: 'Layout', en: 'Layout' },
  vision: { it: 'Vision AI', en: 'Vision AI' },
  openrouter_pdf: { it: 'PDF Cloud', en: 'Cloud PDF' },
};

export function summarizeIngestionPipeline(
  config: {
    parsing: Record<string, unknown>;
    chunking: Record<string, unknown>;
    collection_mode: string;
    prepare_embeddings: boolean;
    late_chunking_mode: string;
  },
  locale: 'en' | 'it',
): PipelineSummary {
  const isIt = locale === 'it';

  const ragStrategy = !config.prepare_embeddings
    ? isIt
      ? 'Ricerca lessicale (BM25 / senza embedding)'
      : 'Lexical search (BM25 / no embeddings)'
    : config.late_chunking_mode === 'http'
      ? isIt
        ? 'Ricerca Semantica · Late Chunking HTTP'
        : 'Semantic Search · HTTP Late Chunking'
      : config.late_chunking_mode === 'local'
        ? isIt
          ? 'Ricerca Semantica · Late Chunking Locale'
          : 'Semantic Search · Local Late Chunking'
        : isIt
          ? 'Ricerca Semantica classica (Embedding)'
          : 'Classic Semantic Search (Embeddings)';

  const strategyKey = String(config.chunking.strategy ?? 'tokens');
  const strategyLabel = STRATEGY_LABELS[strategyKey]?.[locale] ?? strategyKey;
  const maxTokens = Number(config.chunking.max_tokens ?? 384);
  const overlap = Number(config.chunking.overlap ?? 48);
  const contextualMode = String(config.chunking.contextual_mode ?? 'none');
  const contextSuffix =
    contextualMode === 'structural'
      ? isIt
        ? ' · Contesto strutturale'
        : ' · Structural context'
      : contextualMode === 'llm'
        ? isIt
          ? ' · Contesto LLM'
          : ' · LLM context'
        : '';

  const chunking =
    strategyKey === 'characters'
      ? `${strategyLabel} · ${Number(config.chunking.character_size ?? 1200)} ${isIt ? 'car.' : 'chars'}${contextSuffix}`
      : strategyKey === 'parent_child'
        ? `${strategyLabel} · ${maxTokens}/${Number(config.chunking.parent_tokens ?? 1536)} tok${contextSuffix}`
        : `${strategyLabel} · ${maxTokens} max · overlap ${overlap}${contextSuffix}`;

  const parseMode = String(config.parsing.mode ?? 'layout');
  const parseModeLabel = PARSE_MODE_LABELS[parseMode]?.[locale] ?? parseMode;
  const ocr = String(config.parsing.ocr ?? 'auto');
  const tables = String(config.parsing.table_detection ?? 'auto');
  const parsing = `${parseModeLabel} · OCR ${ocr} · ${isIt ? 'Tabelle' : 'Tables'} ${tables}`;

  const collectionLabel =
    config.collection_mode === 'append'
      ? isIt
        ? 'Aggiungi all’indice'
        : 'Append to index'
      : isIt
        ? 'Sostituisci indice'
        : 'Replace index';
  const indexing = `${collectionLabel} · ${
    config.prepare_embeddings
      ? isIt
        ? 'Embedding attivi'
        : 'Embeddings enabled'
      : isIt
        ? 'Solo testo'
        : 'Text only'
  }`;

  return { ragStrategy, chunking, parsing, indexing };
}
