import { createContext, useContext, useEffect, useLayoutEffect, useState, type ReactNode } from 'react';
import { Globe, Moon, Sun } from 'lucide-react';

export type ThemeMode = 'light' | 'dark';
export type Locale = 'it' | 'en';

const THEME_STORAGE_KEY = 'ragstudio.theme';
const LOCALE_STORAGE_KEY = 'ragstudio.locale';

export function readStorage(key: string): string | null {
  try {
    if (typeof window === 'undefined') return null;
    return window.localStorage.getItem(key);
  } catch {
    return null;
  }
}

export function writeStorage(key: string, value: string): void {
  try {
    if (typeof window === 'undefined') return;
    window.localStorage.setItem(key, value);
  } catch {
    /* ignore storage errors */
  }
}

export function readStoredTheme(): ThemeMode {
  return readStorage(THEME_STORAGE_KEY) === 'dark' ? 'dark' : 'light';
}

export function readStoredLocale(): Locale {
  return readStorage(LOCALE_STORAGE_KEY) === 'it' ? 'it' : 'en';
}

export function translateText(locale: Locale, itText: string, enText: string): string {
  return locale === 'en' ? enText : itText;
}

type UIPreferencesContextValue = {
  theme: ThemeMode;
  locale: Locale;
  setThemeMode: (mode: ThemeMode) => void;
  setLocaleMode: (next: Locale) => void;
  toggleTheme: () => void;
  toggleLocale: () => void;
  tr: (itText: string, enText: string) => string;
};

const UIPreferencesContext = createContext<UIPreferencesContextValue>({
  theme: 'light',
  locale: 'en',
  setThemeMode: () => {},
  setLocaleMode: () => {},
  toggleTheme: () => {},
  toggleLocale: () => {},
  tr: (_itText: string, enText: string) => enText,
});

function persistUIPreference(patch: Partial<{ theme: ThemeMode; locale: Locale }>) {
  if (typeof fetch !== 'function') return;
  fetch('/api/ui-preferences', {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(patch),
  }).catch(() => {});
}

export function UIPreferencesProvider({ children }: { children: ReactNode }) {
  const [theme, setTheme] = useState<ThemeMode>(readStoredTheme);
  const [locale, setLocale] = useState<Locale>(() => {
    const initial = readStoredLocale();
    if (typeof document !== 'undefined') document.documentElement.lang = initial;
    return initial;
  });

  if (typeof document !== 'undefined' && document.documentElement.lang !== locale) {
    document.documentElement.lang = locale;
  }

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    writeStorage(THEME_STORAGE_KEY, theme);
  }, [theme]);

  useLayoutEffect(() => {
    document.documentElement.lang = locale;
    writeStorage(LOCALE_STORAGE_KEY, locale);
  }, [locale]);

  const setLocaleMode = (next: Locale) => {
    if (typeof document !== 'undefined') document.documentElement.lang = next;
    writeStorage(LOCALE_STORAGE_KEY, next);
    setLocale(next);
  };

  const value: UIPreferencesContextValue = {
    theme,
    locale,
    setThemeMode: setTheme,
    setLocaleMode,
    toggleTheme: () => {
      setTheme(prev => {
        const next: ThemeMode = prev === 'dark' ? 'light' : 'dark';
        persistUIPreference({ theme: next });
        return next;
      });
    },
    toggleLocale: () => {
      setLocale(prev => {
        const next: Locale = prev === 'en' ? 'it' : 'en';
        if (typeof document !== 'undefined') document.documentElement.lang = next;
        writeStorage(LOCALE_STORAGE_KEY, next);
        persistUIPreference({ locale: next });
        return next;
      });
    },
    tr: (itText: string, enText: string) => translateText(locale, itText, enText),
  };

  return <UIPreferencesContext.Provider value={value}>{children}</UIPreferencesContext.Provider>;
}

export function useUIPreferences(): UIPreferencesContextValue {
  return useContext(UIPreferencesContext);
}

export function UIPreferencesBar() {
  const { theme, locale, toggleTheme, toggleLocale, tr } = useUIPreferences();
  return (
    <div className="ui-prefs-bar" role="group" aria-label={tr('Preferenze interfaccia', 'Interface preferences')}>
      <button
        type="button"
        className="ui-pref-btn"
        aria-label={tr('Cambia lingua (IT/EN)', 'Switch language (IT/EN)')}
        title={tr('Passa a English', 'Switch to Italiano')}
        onClick={toggleLocale}
      >
        <Globe size={13} />
        <span>{locale.toUpperCase()}</span>
      </button>
      <button
        type="button"
        className="ui-pref-btn"
        aria-label={
          theme === 'dark'
            ? tr('Attiva tema chiaro', 'Switch to light theme')
            : tr('Attiva tema scuro', 'Switch to dark theme')
        }
        title={
          theme === 'dark'
            ? tr('Passa al tema chiaro', 'Switch to light mode')
            : tr('Passa al tema scuro', 'Switch to dark mode')
        }
        onClick={toggleTheme}
      >
        {theme === 'dark' ? <Sun size={13} /> : <Moon size={13} />}
      </button>
    </div>
  );
}
