import "@testing-library/jest-dom/vitest";

// Node 26+ shadows jsdom's localStorage with an uninitialized global when
// --localstorage-file is omitted. Provide a spec-faithful in-memory Storage fallback.
if (
  typeof window !== "undefined" &&
  (typeof window.localStorage === "undefined" ||
    typeof window.localStorage.getItem !== "function")
) {
  const store = new Map<string, string>();
  const proto: Storage = {
    get length() {
      return store.size;
    },
    clear() {
      store.clear();
    },
    getItem(key: string) {
      return store.has(key) ? store.get(key)! : null;
    },
    key(index: number) {
      return Array.from(store.keys())[index] ?? null;
    },
    removeItem(key: string) {
      store.delete(key);
    },
    setItem(key: string, value: string) {
      store.set(key, String(value));
    },
  };
  const mockStorage = new Proxy(Object.create(proto) as Storage, {
    ownKeys() {
      return Array.from(store.keys());
    },
    getOwnPropertyDescriptor(_target, prop) {
      if (typeof prop === "string" && store.has(prop)) {
        return {
          enumerable: true,
          configurable: true,
          value: store.get(prop),
        };
      }
      return undefined;
    },
    get(target, prop) {
      if (prop in proto) {
        const val = proto[prop as keyof Storage];
        return typeof val === "function" ? val.bind(target) : val;
      }
      if (typeof prop === "string" && store.has(prop)) {
        return store.get(prop);
      }
      return undefined;
    },
  });
  Object.defineProperty(window, "localStorage", {
    value: mockStorage,
    configurable: true,
    writable: true,
  });
  Object.defineProperty(globalThis, "localStorage", {
    value: mockStorage,
    configurable: true,
    writable: true,
  });
}
