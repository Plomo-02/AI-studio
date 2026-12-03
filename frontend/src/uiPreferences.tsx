import { createContext, useContext, useEffect, useState, type ReactNode } from 'react';
import { Globe, Moon, Sun } from 'lucide-react';

export type ThemeMode = 'light' | 'dark';
export type Locale = 'it' | 'en';

const THEME_STORAGE_KEY = 'ragstudio.theme';
const LOCALE_STORAGE_KEY = 'ragstudio.locale';

export function readStoredTheme(): ThemeMode {
  try {
    const raw = window.localStorage.getItem(THEME_STORAGE_KEY);
    return raw === 'dark' ? 'dark' : 'light';
  } catch {
    return 'light';
  }
}

export function readStoredLocale(): Locale {
  try {
    const raw = window.localStorage.getItem(LOCALE_STORAGE_KEY);
    return raw === 'en' ? 'en' : 'it';
  } catch {
    return 'it';
  }
}

export function translateText(locale: Locale, itText: string, enText: string): string {
  return locale === 'en' ? enText : itText;
}

type UIPreferencesContextValue = {
  theme: ThemeMode;
  locale: Locale;
  setTheme: (next: ThemeMode) => void;
  toggleTheme: () => void;
  setLocale: (next: Locale) => void;
  toggleLocale: () => void;
  tr: (itText: string, enText: string) => string;
};

const UIPreferencesContext = createContext<UIPreferencesContextValue>({
  theme: 'light',
  locale: 'it',
  setTheme: () => {},
  toggleTheme: () => {},
  setLocale: () => {},
  toggleLocale: () => {},
  tr: (itText: string) => itText,
});

export function UIPreferencesProvider({ children }: { children: ReactNode }) {
  const [theme, setTheme] = useState<ThemeMode>(readStoredTheme);
  const [locale, setLocale] = useState<Locale>(readStoredLocale);

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    try {
      window.localStorage.setItem(THEME_STORAGE_KEY, theme);
    } catch {
      /* ignore storage errors */
    }
  }, [theme]);

  useEffect(() => {
    document.documentElement.lang = locale;
    try {
      window.localStorage.setItem(LOCALE_STORAGE_KEY, locale);
    } catch {
      /* ignore storage errors */
    }
  }, [locale]);

  const value: UIPreferencesContextValue = {
    theme,
    locale,
    setTheme,
    toggleTheme: () => setTheme(prev => (prev === 'dark' ? 'light' : 'dark')),
    setLocale,
    toggleLocale: () => setLocale(prev => (prev === 'en' ? 'it' : 'en')),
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
