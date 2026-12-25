// Accessing the storage object itself can throw in a restricted app window.
// The editor keeps current values in React state even if persistence fails.
export function readPreference(key: string) {
  try {
    return window.localStorage.getItem(key);
  } catch {
    return null;
  }
}

export function savePreference(key: string, value: string) {
  try {
    window.localStorage.setItem(key, value);
  } catch {
    // Saving a preference is optional, including when the storage quota is full.
  }
}
