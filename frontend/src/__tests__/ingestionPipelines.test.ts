import { describe, expect, it } from 'vitest';
import { summarizeIngestionPipeline } from '../ingestionPipelines';

describe('summarizeIngestionPipeline', () => {
  it('formats default semantic RAG summary in Italian and English', () => {
    const config = {
      parsing: { mode: 'layout', ocr: 'auto', table_detection: 'auto' },
      chunking: { strategy: 'tokens', max_tokens: 384, overlap: 48, contextual_mode: 'none' },
      collection_mode: 'replace',
      prepare_embeddings: true,
      late_chunking_mode: 'off',
    };

    const itSummary = summarizeIngestionPipeline(config, 'it');
    expect(itSummary.ragStrategy).toContain('Ricerca Semantica classica');
    expect(itSummary.chunking).toBe('Token · 384 max · overlap 48');
    expect(itSummary.parsing).toBe('Layout · OCR auto · Tabelle auto');
    expect(itSummary.indexing).toBe('Sostituisci indice · Embedding attivi');

    const enSummary = summarizeIngestionPipeline(config, 'en');
    expect(enSummary.ragStrategy).toContain('Classic Semantic Search');
    expect(enSummary.chunking).toBe('Tokens · 384 max · overlap 48');
    expect(enSummary.parsing).toBe('Layout · OCR auto · Tables auto');
    expect(enSummary.indexing).toBe('Replace index · Embeddings enabled');
  });

  it('formats custom strategies, contextual modes, and lexical/late chunking options', () => {
    const parentChild = summarizeIngestionPipeline(
      {
        parsing: { mode: 'vision', ocr: 'all', table_detection: 'lines' },
        chunking: {
          strategy: 'parent_child',
          max_tokens: 256,
          parent_tokens: 1024,
          contextual_mode: 'structural',
        },
        collection_mode: 'append',
        prepare_embeddings: true,
        late_chunking_mode: 'http',
      },
      'it',
    );
    expect(parentChild.ragStrategy).toContain('Late Chunking HTTP');
    expect(parentChild.chunking).toBe('Parent–child · 256/1024 tok · Contesto strutturale');
    expect(parentChild.parsing).toBe('Vision AI · OCR all · Tabelle lines');
    expect(parentChild.indexing).toBe('Aggiungi all’indice · Embedding attivi');

    const lexical = summarizeIngestionPipeline(
      {
        parsing: { mode: 'text', ocr: 'off', table_detection: 'none' },
        chunking: { strategy: 'characters', character_size: 800, contextual_mode: 'none' },
        collection_mode: 'replace',
        prepare_embeddings: false,
        late_chunking_mode: 'off',
      },
      'en',
    );
    expect(lexical.ragStrategy).toContain('Lexical search');
    expect(lexical.chunking).toBe('Characters · 800 chars');
    expect(lexical.indexing).toBe('Replace index · Text only');
  });
});
