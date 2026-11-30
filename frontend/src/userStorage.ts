let accountId: string | null = null;
const scoped = (key: string) => accountId ? `${key}.account.${accountId}` : key;

export function setStorageAccount(id: string | null, claimLegacy = false) {
  accountId = id;
  if (id && claimLegacy) for (const key of Object.keys(localStorage)) {
    if (key.startsWith('ragstudio.') && !key.includes('.account.') && localStorage.getItem(scoped(key)) == null) {
      const value = localStorage.getItem(key);
      if (value != null) localStorage.setItem(scoped(key), value);
    }
  }
}

export const userStorage = {
  getItem: (key: string) => localStorage.getItem(scoped(key)),
  setItem: (key: string, value: string) => localStorage.setItem(scoped(key), value),
  removeItem: (key: string) => localStorage.removeItem(scoped(key)),
};
