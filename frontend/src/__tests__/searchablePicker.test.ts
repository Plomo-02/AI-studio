import { describe, expect, it } from 'vitest';
import {
  collectPickerCategories,
  filterPickerItems,
  type PickerItem,
} from '../pickerFilter';

const sampleItems: PickerItem[] = [
  {
    id: 'tokens',
    label: 'Token',
    description: 'Finestre esatte per dimensione in token con overlap configurabile.',
    category: 'base',
    categoryLabel: 'Base',
    badge: 'Locale',
    keywords: ['fixed', 'window'],
  },
  {
    id: 'recursive',
    label: 'Ricorsivo',
    description: 'Rispetta titoli, paragrafi e frasi prima di dividere a token.',
    category: 'structural',
    categoryLabel: 'Strutturali',
    badge: 'Locale',
  },
  {
    id: 'parent_child',
    label: 'Parent–child',
    description: 'Indicizza passaggi child piccoli e legge sezioni parent ampie.',
    category: 'contextual',
    categoryLabel: 'Contestuali',
    keywords: ['gerarchia', 'contesto'],
  },
  {
    id: 'semantic',
    label: 'Semantico',
    description: 'Calcola confini tramite distanza embedding tra gruppi di frasi.',
    category: 'semantic',
    categoryLabel: 'Semantiche',
    badge: 'Embedding',
  },
];

describe('searchablePicker', () => {
  it('collects unique ordered categories with item counts', () => {
    const categories = collectPickerCategories(sampleItems, [
      'structural',
      'contextual',
      'base',
      'semantic',
    ]);
    expect(categories).toEqual([
      { id: 'structural', label: 'Strutturali', count: 1 },
      { id: 'contextual', label: 'Contestuali', count: 1 },
      { id: 'base', label: 'Base', count: 1 },
      { id: 'semantic', label: 'Semantiche', count: 1 },
    ]);
  });

  it('filters by query across label, description, id, category label, and keywords', () => {
    expect(filterPickerItems(sampleItems, { query: '  contesto ', category: 'all' }).map(i => i.id)).toEqual([
      'parent_child',
    ]);
    expect(filterPickerItems(sampleItems, { query: 'RECURSIVE', category: 'all' }).map(i => i.id)).toEqual([
      'recursive',
    ]);
    expect(filterPickerItems(sampleItems, { query: 'embedding', category: 'all' }).map(i => i.id)).toEqual([
      'semantic',
    ]);
  });

  it('combines category chip filtering with text search', () => {
    expect(filterPickerItems(sampleItems, { query: '', category: 'base' }).map(i => i.id)).toEqual([
      'tokens',
    ]);
    expect(filterPickerItems(sampleItems, { query: 'frasi', category: 'structural' }).map(i => i.id)).toEqual([
      'recursive',
    ]);
    expect(filterPickerItems(sampleItems, { query: 'frasi', category: 'base' })).toEqual([]);
  });
});
