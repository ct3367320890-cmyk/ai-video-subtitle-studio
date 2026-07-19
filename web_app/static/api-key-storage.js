(function (root) {
  const API_KEY_STORAGE_KEY = 'subtitlePipeline.deepseekApiKey';

  function loadSavedApiKey(storage) {
    try {
      return storage.getItem(API_KEY_STORAGE_KEY) || '';
    } catch (error) {
      return '';
    }
  }

  function saveApiKey(storage, apiKey) {
    const value = String(apiKey || '').trim();
    if (!value) {
      return;
    }

    try {
      storage.setItem(API_KEY_STORAGE_KEY, value);
    } catch (error) {
      // Private browsing or strict browser settings can block localStorage.
    }
  }

  const api = {
    API_KEY_STORAGE_KEY,
    loadSavedApiKey,
    saveApiKey,
  };

  if (typeof module !== 'undefined' && module.exports) {
    module.exports = api;
  }

  root.apiKeyStorage = api;
})(typeof window !== 'undefined' ? window : globalThis);
