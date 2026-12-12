import { useEffect, useMemo, useState } from 'react';
import { api } from './api';
import { SearchablePicker } from './SearchablePicker';
import {
  discoveredModelsToPickerItems,
  PROVIDER_KIND_LABELS,
  providerToPickerItems,
  type AIProviderProfile,
  type ProviderCapabilityKey,
} from './providerCapabilities';
import { useUIPreferences } from './uiPreferences';

let cachedProfiles: AIProviderProfile[] | null = null;
let inflightLoad: Promise<AIProviderProfile[]> | null = null;

function fetchProvidersOnce(): Promise<AIProviderProfile[]> {
  if (cachedProfiles) return Promise.resolve(cachedProfiles);
  if (!inflightLoad) {
    inflightLoad = api
      .get<AIProviderProfile[]>('/api/providers')
      .then(list => {
        cachedProfiles = list;
        return list;
      })
      .finally(() => {
        inflightLoad = null;
      });
  }
  return inflightLoad;
}

export function invalidateProviderCache(): void {
  cachedProfiles = null;
}

export function ProviderOverrideField({
  providerId,
  modelValue,
  onProviderChange,
  onModelChange,
  disabled,
  capability = 'chat',
  label,
  providers: suppliedProviders,
}: {
  providerId: string | null | undefined;
  modelValue?: string | null | undefined;
  onProviderChange: (next: string | null) => void;
  onModelChange?: (next: string | null) => void;
  disabled: boolean;
  capability?: ProviderCapabilityKey;
  label?: string;
  providers?: AIProviderProfile[];
}) {
  const { tr } = useUIPreferences();
  const effectiveLabel = label ?? tr('Profilo AI (override nodo)', 'AI Profile (node override)');
  const [loaded, setLoaded] = useState<AIProviderProfile[]>(suppliedProviders ?? cachedProfiles ?? []);

  useEffect(() => {
    if (suppliedProviders) {
      setLoaded(suppliedProviders);
      return;
    }
    let alive = true;
    fetchProvidersOnce()
      .then(items => {
        if (alive) setLoaded(items);
      })
      .catch(() => {
        // Fallback gracefully to role defaults when provider endpoint is unavailable
      });
    return () => {
      alive = false;
    };
  }, [suppliedProviders]);

  const activeProfile = useMemo(
    () => loaded.find(p => p.id === (providerId || 'openrouter')),
    [loaded, providerId],
  );
  const pickerProfiles = useMemo(
    () => providerToPickerItems(loaded, capability),
    [loaded, capability],
  );
  const pickerModels = useMemo(
    () => discoveredModelsToPickerItems(activeProfile?.models_cache ?? [], capability),
    [activeProfile, capability],
  );

  return (
    <div className="provider-override-field">
      <label>
        {effectiveLabel}
        <select
          aria-label={effectiveLabel}
          disabled={disabled}
          value={providerId ?? ''}
          onChange={e => onProviderChange(e.target.value || null)}
        >
          <option value="">{tr('Usa predefinito del ruolo', 'Use role default')}</option>
          {loaded.map(p => (
            <option key={p.id} value={p.id}>
              {p.name} · {PROVIDER_KIND_LABELS[p.kind]}
            </option>
          ))}
        </select>
      </label>
      {loaded.length > 1 && (
        <details className="advanced-drawer" style={{ marginTop: '6px' }}>
          <summary>{tr('Cerca profilo o modello locale', 'Search profile or local model')}</summary>
          <SearchablePicker
            compact
            items={pickerProfiles}
            selectedIds={providerId ? [providerId] : []}
            disabled={disabled}
            ariaLabel={tr(`Cerca ${effectiveLabel}`, `Search ${effectiveLabel}`)}
            searchPlaceholder={tr('Cerca profilo AI…', 'Search AI profile…')}
            onSelect={id => onProviderChange(id === providerId ? null : id)}
          />
          {onModelChange && pickerModels.length > 0 && (
            <div style={{ marginTop: '8px' }}>
              <SearchablePicker
                compact
                items={pickerModels}
                selectedIds={modelValue ? [modelValue] : []}
                disabled={disabled}
                ariaLabel={tr('Modelli del profilo selezionato', 'Models from selected profile')}
                searchPlaceholder={tr('Cerca modello scoperto…', 'Search discovered model…')}
                onSelect={id => onModelChange(id)}
              />
            </div>
          )}
        </details>
      )}
    </div>
  );
}
