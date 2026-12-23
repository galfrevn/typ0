class Cache {
  constructor(loader) {
    this.loader = loader;
    this.store = new Map();
    this.calls = 0;
  }

  async get(key) {
    if (this.store.has(key)) return this.store.get(key);
    this.calls += 1;
    const value = await this.loader(key);
    this.store.set(key, value);
    return value;
  }
}

module.exports = { Cache };
