import { describe, expect, it } from 'vitest';
import { documentFormatBadge, matchesDocumentFilter } from '../documentFormats';

describe('documentFormats', () => {
  it('maps supported extensions to format badges', () => {
    expect(documentFormatBadge('manual.pdf')).toBe('PDF');
    expect(documentFormatBadge('guide.md')).toBe('Markdown');
    expect(documentFormatBadge('spec.docx')).toBe('DOCX');
    expect(documentFormatBadge('metrics.xlsx')).toBe('XLSX');
    expect(documentFormatBadge('data.csv')).toBe('CSV');
    expect(documentFormatBadge('deck.pptx')).toBe('PPTX');
    expect(documentFormatBadge('page.html')).toBe('HTML');
    expect(documentFormatBadge('page.HTM')).toBe('HTML');
  });

  it('filters documents by category chip and text query', () => {
    const names = [
      'manual.pdf',
      'guide.md',
      'spec.docx',
      'metrics.xlsx',
      'data.csv',
      'deck.pptx',
      'docs.html',
      'old.htm',
    ];
    expect(names.filter(n => matchesDocumentFilter(n, 'all', ''))).toEqual(names);
    expect(names.filter(n => matchesDocumentFilter(n, 'office', ''))).toEqual([
      'spec.docx',
      'metrics.xlsx',
      'data.csv',
      'deck.pptx',
    ]);
    expect(names.filter(n => matchesDocumentFilter(n, 'html', ''))).toEqual(['docs.html', 'old.htm']);
    expect(names.filter(n => matchesDocumentFilter(n, 'office', 'xlsx'))).toEqual(['metrics.xlsx']);
  });
});
