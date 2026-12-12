import { useMemo, useState } from 'react';
import { Check, Search, X } from 'lucide-react';
import {
  collectPickerCategories,
  filterPickerItems,
  type PickerItem,
} from './pickerFilter';
import { useUIPreferences } from './uiPreferences';

export type { PickerCategory, PickerItem } from './pickerFilter';

export interface SearchablePickerProps {
  items: readonly PickerItem[];
  selectedIds: readonly string[];
  onSelect: (id: string) => void;
  multi?: boolean;
  disabled?: boolean;
  ariaLabel: string;
  searchLabel?: string;
  searchPlaceholder?: string;
  allLabel?: string;
  emptyText?: string;
  categoryOrder?: readonly string[];
  showCategories?: boolean;
  compact?: boolean;
  className?: string;
}

export function SearchablePicker({
  items,
  selectedIds,
  onSelect,
  multi = false,
  disabled = false,
  ariaLabel,
  searchLabel,
  searchPlaceholder,
  allLabel,
  emptyText,
  categoryOrder = [],
  showCategories = true,
  compact = false,
  className = '',
}: SearchablePickerProps) {
  const { tr } = useUIPreferences();
  const [query, setQuery] = useState('');
  const [category, setCategory] = useState('all');

  const effectivePlaceholder = searchPlaceholder ?? tr('Cerca…', 'Search…');
  const effectiveAllLabel = allLabel ?? tr('Tutte', 'All');
  const effectiveEmptyText = emptyText ?? tr('Nessun risultato corrisponde ai filtri.', 'No matching results.');

  const categories = useMemo(
    () => collectPickerCategories(items, categoryOrder),
    [items, categoryOrder],
  );
  const filtered = useMemo(
    () => filterPickerItems(items, { query, category }),
    [items, query, category],
  );

  const selectedSet = useMemo(() => new Set(selectedIds), [selectedIds]);
  const effectiveSearchLabel = searchLabel ?? tr(`Cerca in ${ariaLabel}`, `Search in ${ariaLabel}`);

  return (
    <div className={`searchable-picker ${compact ? 'compact' : ''} ${className}`.trim()}>
      <div className="searchable-picker-bar">
        <label className="searchable-picker-search">
          <Search size={14} aria-hidden="true" />
          <input
            type="search"
            aria-label={effectiveSearchLabel}
            placeholder={effectivePlaceholder}
            value={query}
            onChange={e => setQuery(e.target.value)}
          />
          {query && (
            <button
              type="button"
              className="searchable-picker-clear"
              aria-label={tr(`Svuota ricerca ${ariaLabel}`, `Clear ${ariaLabel} search`)}
              onClick={() => setQuery('')}
            >
              <X size={13} />
            </button>
          )}
        </label>
        <span className="searchable-picker-count" aria-live="polite">
          {filtered.length}/{items.length}
        </span>
      </div>

      {showCategories && categories.length > 1 && (
        <div className="searchable-picker-chips" role="group" aria-label={tr(`Categorie ${ariaLabel}`, `${ariaLabel} categories`)}>
          <button
            type="button"
            className={`picker-chip ${category === 'all' ? 'active' : ''}`}
            aria-pressed={category === 'all'}
            onClick={() => setCategory('all')}
          >
            {effectiveAllLabel} ({items.length})
          </button>
          {categories.map(cat => (
            <button
              type="button"
              key={cat.id}
              className={`picker-chip ${category === cat.id ? 'active' : ''}`}
              aria-pressed={category === cat.id}
              onClick={() => setCategory(cat.id)}
            >
              {cat.label} ({cat.count})
            </button>
          ))}
        </div>
      )}

      {filtered.length === 0 ? (
        <p className="searchable-picker-empty">{effectiveEmptyText}</p>
      ) : (
        <div
          role={multi ? 'group' : 'radiogroup'}
          aria-label={ariaLabel}
          className="searchable-picker-grid"
        >
          {filtered.map(item => {
            const isSelected = selectedSet.has(item.id);
            const toneClass = item.badgeTone && item.badgeTone !== 'default' ? item.badgeTone : '';
            return (
              <button
                type="button"
                key={item.id}
                role={multi ? 'checkbox' : 'radio'}
                aria-checked={isSelected}
                disabled={disabled || item.disabled}
                className={`picker-card ${isSelected ? 'selected' : ''}`}
                onClick={() => onSelect(item.id)}
              >
                <div className="picker-card-top">
                  <strong>{item.label}</strong>
                  <div className="picker-card-tags">
                    {item.badge && <span className={`tag ${toneClass}`}>{item.badge}</span>}
                    <span className="picker-indicator" aria-hidden="true">
                      {isSelected && <Check size={12} />}
                    </span>
                  </div>
                </div>
                {item.description && <p>{item.description}</p>}
                {item.meta && <small>{item.meta}</small>}
              </button>
            );
          })}
        </div>
      )}
    </div>
  );
}
