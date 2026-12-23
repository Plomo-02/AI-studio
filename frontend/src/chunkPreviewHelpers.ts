export type ContextualTextParts = {
  addedContext: string | null;
  originalText: string;
  hasContextualEnrichment: boolean;
};

/** Separate added contextual prefix from the immutable citable chunk text. */
export function splitContextualText(chunk: {
  text: string;
  retrieval_text?: string | null;
}): ContextualTextParts {
  const originalText = chunk.text;
  const retrieval = chunk.retrieval_text;
  if (!retrieval || !retrieval.trim() || retrieval === originalText) {
    return {
      addedContext: null,
      originalText,
      hasContextualEnrichment: false,
    };
  }
  if (retrieval.endsWith(originalText)) {
    const prefix = retrieval.slice(0, retrieval.length - originalText.length).trim();
    if (prefix) {
      return {
        addedContext: prefix,
        originalText,
        hasContextualEnrichment: true,
      };
    }
    return {
      addedContext: null,
      originalText,
      hasContextualEnrichment: false,
    };
  }
  return {
    addedContext: retrieval.trim(),
    originalText,
    hasContextualEnrichment: true,
  };
}

/** Count how many chunks in a preview carry contextual enrichment. */
export function summarizeContextualPreview(
  chunks: ReadonlyArray<{ text: string; retrieval_text?: string | null }>,
): { enrichedCount: number; totalCount: number } {
  let enrichedCount = 0;
  for (const chunk of chunks) {
    if (splitContextualText(chunk).hasContextualEnrichment) {
      enrichedCount += 1;
    }
  }
  return { enrichedCount, totalCount: chunks.length };
}

/** Human-readable Italian label for `ChunkConfig.contextual_mode`. */
export function formatContextualModeLabel(mode?: string | null, locale: 'it' | 'en' = 'en'): string {
  switch (mode) {
    case 'structural':
      return locale === 'it' ? 'Strutturale (costo zero)' : 'Structural (zero cost)';
    case 'llm':
      return locale === 'it' ? 'LLM (contestuale)' : 'LLM (contextual)';
    default:
      return locale === 'it' ? 'Nessuno' : 'None';
  }
}
