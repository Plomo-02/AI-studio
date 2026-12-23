import { describe, expect, it } from 'vitest';
import {
  formatContextualModeLabel,
  splitContextualText,
  summarizeContextualPreview,
} from '../chunkPreviewHelpers';

describe('chunkPreviewHelpers', () => {
  it('returns no added context when retrieval_text is absent or equal to text', () => {
    expect(splitContextualText({ text: 'Original span.', retrieval_text: null })).toEqual({
      addedContext: null,
      originalText: 'Original span.',
      hasContextualEnrichment: false,
    });
    expect(splitContextualText({ text: 'Original span.', retrieval_text: 'Original span.' })).toEqual({
      addedContext: null,
      originalText: 'Original span.',
      hasContextualEnrichment: false,
    });
  });

  it('separates added contextual prefix from original citable text', () => {
    const chunk = {
      text: 'Raise HTTPException with status_code.',
      retrieval_text: '[Documento: errors.md | Sezione: Errors]\n\nRaise HTTPException with status_code.',
    };
    expect(splitContextualText(chunk)).toEqual({
      addedContext: '[Documento: errors.md | Sezione: Errors]',
      originalText: 'Raise HTTPException with status_code.',
      hasContextualEnrichment: true,
    });
  });

  it('falls back cleanly if retrieval_text differs without trailing original text', () => {
    const chunk = {
      text: 'Original.',
      retrieval_text: 'Custom rewritten retrieval representation',
    };
    expect(splitContextualText(chunk)).toEqual({
      addedContext: 'Custom rewritten retrieval representation',
      originalText: 'Original.',
      hasContextualEnrichment: true,
    });
  });

  it('summarizes enriched chunks count and formats mode labels', () => {
    const summary = summarizeContextualPreview([
      { text: 'A', retrieval_text: null },
      { text: 'B', retrieval_text: 'Ctx\n\nB' },
      { text: 'C', retrieval_text: 'Ctx 2\n\nC' },
    ]);
    expect(summary).toEqual({ enrichedCount: 2, totalCount: 3 });

    expect(formatContextualModeLabel('none')).toBe('None');
    expect(formatContextualModeLabel('structural')).toBe('Structural (zero cost)');
    expect(formatContextualModeLabel('llm')).toBe('LLM (contextual)');
    expect(formatContextualModeLabel('none', 'it')).toBe('Nessuno');
    expect(formatContextualModeLabel('structural', 'it')).toBe('Strutturale (costo zero)');
    expect(formatContextualModeLabel('llm', 'it')).toBe('LLM (contestuale)');
  });
});
