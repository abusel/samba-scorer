import type { ApiErrorBody } from "./types";

export const USE_MOCKS = import.meta.env.VITE_USE_MOCKS !== "false";
const BASE = "/api/v1";
const TOKEN_KEY = "samba.token";

export class ApiError extends Error {
  constructor(
    public status: number,
    public code: string,
    message: string,
    public details?: unknown,
  ) {
    super(message);
  }
}

export const tokenStore = {
  get: (): string | null => {
    try {
      return localStorage.getItem(TOKEN_KEY);
    } catch {
      return null;
    }
  },
  set: (token: string | null) => {
    try {
      if (token) localStorage.setItem(TOKEN_KEY, token);
      else localStorage.removeItem(TOKEN_KEY);
    } catch {
      /* private mode: session-only auth */
    }
  },
};

/** fetch wrapper for the real backend: bearer auth + the `{error:{...}}` envelope. */
export async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  const token = tokenStore.get();
  if (token) headers.set("Authorization", `Bearer ${token}`);
  if (init.body && !(init.body instanceof FormData)) headers.set("Content-Type", "application/json");

  const res = await fetch(BASE + path, { ...init, headers });
  if (!res.ok) {
    const body = (await res.json().catch(() => null)) as ApiErrorBody | null;
    throw new ApiError(
      res.status,
      body?.error.code ?? "network_error",
      body?.error.message ?? `Request failed (${res.status})`,
      body?.error.details,
    );
  }
  return res.status === 204 ? (undefined as T) : ((await res.json()) as T);
}
