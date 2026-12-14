/**
 * Offline outbox (section 9.3). Writes made offline (a new request, an appointment cancellation) are stored in
 * IndexedDB, encrypted with a non-extractable AES-GCM key, and replayed in order with their idempotency keys when
 * the connection returns. Entries older than 7 days are dropped; everything is wiped on sign-out.
 */

const DB = "concierge-offline";
const STORE = "outbox";
const KEYS = "keys";
const MAX_AGE = 7 * 86400_000;

export type OutboxItem = {
  id: string;
  kind: "ticket" | "appointment_cancel";
  label: string;
  path: string;
  method: string;
  body: unknown;
  idempotencyKey: string;
  createdAt: number;
};

type Stored = { id: string; createdAt: number; iv: Uint8Array; data: ArrayBuffer };

function open(): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    const req = indexedDB.open(DB, 1);
    req.onupgradeneeded = () => {
      req.result.createObjectStore(STORE, { keyPath: "id" });
      req.result.createObjectStore(KEYS);
    };
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => reject(req.error);
  });
}

function tx<T>(db: IDBDatabase, store: string, mode: IDBTransactionMode, fn: (s: IDBObjectStore) => IDBRequest<T>): Promise<T> {
  return new Promise((resolve, reject) => {
    const r = fn(db.transaction(store, mode).objectStore(store));
    r.onsuccess = () => resolve(r.result);
    r.onerror = () => reject(r.error);
  });
}

async function key(db: IDBDatabase): Promise<CryptoKey> {
  const existing = await tx<CryptoKey | undefined>(db, KEYS, "readonly", (s) => s.get("outbox"));
  if (existing) return existing;
  const k = await crypto.subtle.generateKey({ name: "AES-GCM", length: 256 }, false, ["encrypt", "decrypt"]);
  await tx(db, KEYS, "readwrite", (s) => s.put(k, "outbox"));
  return k;
}

export async function enqueue(item: Omit<OutboxItem, "id" | "createdAt">): Promise<OutboxItem> {
  const full: OutboxItem = { ...item, id: crypto.randomUUID(), createdAt: Date.now() };
  const db = await open();
  const k = await key(db);
  const iv = crypto.getRandomValues(new Uint8Array(12));
  const data = await crypto.subtle.encrypt({ name: "AES-GCM", iv }, k, new TextEncoder().encode(JSON.stringify(full)));
  await tx(db, STORE, "readwrite", (s) => s.put({ id: full.id, createdAt: full.createdAt, iv, data } satisfies Stored));
  notify();
  return full;
}

export async function list(): Promise<OutboxItem[]> {
  if (typeof indexedDB === "undefined") return [];
  const db = await open();
  const rows = await tx<Stored[]>(db, STORE, "readonly", (s) => s.getAll());
  const k = await key(db);
  const out: OutboxItem[] = [];
  for (const r of rows.sort((a, b) => a.createdAt - b.createdAt)) {
    if (Date.now() - r.createdAt > MAX_AGE) {
      await tx(db, STORE, "readwrite", (s) => s.delete(r.id));
      continue;
    }
    try {
      const plain = await crypto.subtle.decrypt({ name: "AES-GCM", iv: r.iv as BufferSource }, k, r.data);
      out.push(JSON.parse(new TextDecoder().decode(plain)));
    } catch {
      await tx(db, STORE, "readwrite", (s) => s.delete(r.id));
    }
  }
  return out;
}

export async function remove(id: string) {
  const db = await open();
  await tx(db, STORE, "readwrite", (s) => s.delete(id));
  notify();
}

export async function wipeOffline() {
  try {
    indexedDB.deleteDatabase(DB);
    if ("caches" in window) {
      for (const name of await caches.keys()) if (name === "personal" || name === "reference") await caches.delete(name);
    }
  } catch {
    /* nothing stored */
  }
  notify();
}

const subs = new Set<() => void>();
function notify() {
  subs.forEach((f) => f());
}
export function onOutboxChange(f: () => void) {
  subs.add(f);
  return () => {
    subs.delete(f);
  };
}

/**
 * Replay queued writes in order. `send` performs the request and resolves when the server accepted it; a 409 or 412
 * conflict leaves the item for the "needs attention" list, any other client error drops it with the reason.
 */
export async function replay(
  send: (item: OutboxItem) => Promise<void>,
): Promise<{ sent: number; conflicts: { item: OutboxItem; message: string }[] }> {
  let sent = 0;
  const conflicts: { item: OutboxItem; message: string }[] = [];
  for (const item of await list()) {
    try {
      await send(item);
      await remove(item.id);
      sent += 1;
    } catch (e) {
      const status = (e as { status?: number }).status ?? 0;
      if (status === 0) break; // still offline: keep order, try later
      conflicts.push({ item, message: (e as Error).message });
      if (status !== 409 && status !== 412) await remove(item.id);
    }
  }
  return { sent, conflicts };
}
