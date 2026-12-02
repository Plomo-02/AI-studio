export interface PickerItem {
  id: string;
  label: string;
  description?: string;
  category: string;
  categoryLabel?: string;
  badge?: string;
  badgeTone?: 'default' | 'green' | 'purple' | 'orange';
  meta?: string;
  keywords?: string[];
  disabled?: boolean;
}

export interface PickerCategory {
  id: string;
  label: string;
  count: number;
}

export interface PickerFilter {
  query: string;
  category: string;
}

/** Collect unique item categories ordered by optional preference list. */
export function collectPickerCategories(
  items: readonly PickerItem[],
  preferredOrder: readonly string[] = [],
): PickerCategory[] {
  const byId = new Map<string, PickerCategory>();
  for (const item of items) {
    const existing = byId.get(item.category);
    if (existing) {
      existing.count += 1;
      continue;
    }
    byId.set(item.category, {
      id: item.category,
      label: item.categoryLabel ?? item.category,
      count: 1,
    });
  }

  const ordered: PickerCategory[] = [];
  for (const key of preferredOrder) {
    const entry = byId.get(key);
    if (entry) {
      ordered.push(entry);
      byId.delete(key);
    }
  }
  for (const entry of byId.values()) {
    ordered.push(entry);
  }
  return ordered;
}

/** Filter picker items by active category chip and case-insensitive search query. */
export function filterPickerItems<T extends PickerItem>(
  items: readonly T[],
  filter: PickerFilter,
): T[] {
  const category = filter.category || 'all';
  const term = filter.query.trim().toLocaleLowerCase('it');
  return items.filter(item => {
    if (category !== 'all' && item.category !== category) {
      return false;
    }
    if (!term) return true;
    const haystack = [
      item.id,
      item.label,
      item.description ?? '',
      item.categoryLabel ?? item.category,
      item.badge ?? '',
      item.meta ?? '',
      ...(item.keywords ?? []),
    ]
      .join(' ')
      .toLocaleLowerCase('it');
    return haystack.includes(term);
  });
}
