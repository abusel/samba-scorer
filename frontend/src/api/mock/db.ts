/** Tiny localStorage-backed store so mock data survives a refresh. */
import type { Game, User } from "../types";

interface Db {
  users: Record<string, User>; // by email
  games: Game[];
}

const KEY = "samba.mockdb.v1";
let cache: Db | null = null;

export function db(): Db {
  if (cache) return cache;
  try {
    const raw = localStorage.getItem(KEY);
    cache = raw ? (JSON.parse(raw) as Db) : { users: {}, games: [] };
  } catch {
    cache = { users: {}, games: [] };
  }
  return cache;
}

export function save() {
  try {
    localStorage.setItem(KEY, JSON.stringify(db()));
  } catch {
    /* ignore: in-memory only */
  }
}

export const uid = () => crypto.randomUUID();
export const delay = (ms = 350) => new Promise((r) => setTimeout(r, ms));

/** Deterministic PRNG so the same photo gives the same mock reading. */
export function rng(seed: number) {
  let s = seed >>> 0 || 1;
  return () => {
    s = (s * 1664525 + 1013904223) >>> 0;
    return s / 2 ** 32;
  };
}
