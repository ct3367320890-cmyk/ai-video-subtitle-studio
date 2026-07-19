const assert = require('node:assert/strict');
const test = require('node:test');

const {
  API_KEY_STORAGE_KEY,
  loadSavedApiKey,
  saveApiKey,
} = require('../web_app/static/api-key-storage.js');

function createStorage(initial = {}) {
  const values = new Map(Object.entries(initial));
  return {
    getItem(key) {
      return values.has(key) ? values.get(key) : null;
    },
    setItem(key, value) {
      values.set(key, String(value));
    },
  };
}

test('saves and loads the API key from browser storage', () => {
  const storage = createStorage();

  saveApiKey(storage, 'sk-test');

  assert.equal(storage.getItem(API_KEY_STORAGE_KEY), 'sk-test');
  assert.equal(loadSavedApiKey(storage), 'sk-test');
});

test('does not overwrite a saved API key with blank input', () => {
  const storage = createStorage({ [API_KEY_STORAGE_KEY]: 'sk-existing' });

  saveApiKey(storage, '   ');

  assert.equal(loadSavedApiKey(storage), 'sk-existing');
});

test('ignores storage failures so the form can still submit', () => {
  const storage = {
    getItem() {
      throw new Error('blocked');
    },
    setItem() {
      throw new Error('blocked');
    },
  };

  assert.equal(loadSavedApiKey(storage), '');
  assert.doesNotThrow(() => saveApiKey(storage, 'sk-test'));
});
