export type DocumentFormatFilter = 'all' | 'pdf' | 'md' | 'office' | 'html';

const OFFICE_EXTENSIONS = ['.docx', '.xlsx', '.csv', '.pptx'] as const;

/** Restituisce il badge leggibile del formato documento dal nome file. */
export function documentFormatBadge(name: string): string {
  const lower = name.toLowerCase();
  if (lower.endsWith('.pdf')) return 'PDF';
  if (lower.endsWith('.docx')) return 'DOCX';
  if (lower.endsWith('.xlsx')) return 'XLSX';
  if (lower.endsWith('.csv')) return 'CSV';
  if (lower.endsWith('.pptx')) return 'PPTX';
  if (lower.endsWith('.html') || lower.endsWith('.htm')) return 'HTML';
  return 'Markdown';
}

/** Verifica se il documento corrisponde al filtro formato e alla ricerca testuale. */
export function matchesDocumentFilter(
  name: string,
  filter: DocumentFormatFilter,
  search: string,
): boolean {
  const lower = name.toLowerCase();
  if (filter === 'pdf' && !lower.endsWith('.pdf')) return false;
  if (filter === 'md' && !lower.endsWith('.md')) return false;
  if (filter === 'office' && !OFFICE_EXTENSIONS.some(ext => lower.endsWith(ext))) return false;
  if (filter === 'html' && !lower.endsWith('.html') && !lower.endsWith('.htm')) return false;
  return !search.trim() || lower.includes(search.trim().toLowerCase());
}
