"use client";

const STORAGE_PREFIX = "vivid:idempotency:";

function canonicalJson(value: unknown): string {
  if (value === null || typeof value !== "object") return JSON.stringify(value);
  if (Array.isArray(value)) return `[${value.map(canonicalJson).join(",")}]`;
  const record = value as Record<string, unknown>;
  return `{${Object.keys(record).sort().map((key) => `${JSON.stringify(key)}:${canonicalJson(record[key])}`).join(",")}}`;
}

async function fingerprint(value: unknown): Promise<string> {
  const bytes = new TextEncoder().encode(canonicalJson(value));
  const digest = await crypto.subtle.digest("SHA-256", bytes);
  return Array.from(new Uint8Array(digest), (byte) => byte.toString(16).padStart(2, "0")).join("");
}

/** Reuse a key for the same action payload until its caller confirms success. */
export async function beginIdempotentAction(scope: string, request: unknown): Promise<string> {
  const storageKey = `${STORAGE_PREFIX}${scope}`;
  const requestFingerprint = await fingerprint(request);
  const stored = sessionStorage.getItem(storageKey);
  if (stored) {
    try {
      const previous = JSON.parse(stored) as { fingerprint?: string; key?: string };
      if (previous.fingerprint === requestFingerprint && previous.key) return previous.key;
    } catch {
      // Replace malformed local state with a fresh action identity.
    }
  }
  const key = crypto.randomUUID();
  sessionStorage.setItem(storageKey, JSON.stringify({ fingerprint: requestFingerprint, key }));
  return key;
}

export function completeIdempotentAction(scope: string, key: string): void {
  const storageKey = `${STORAGE_PREFIX}${scope}`;
  const stored = sessionStorage.getItem(storageKey);
  if (!stored) return;
  try {
    const previous = JSON.parse(stored) as { key?: string };
    if (previous.key === key) sessionStorage.removeItem(storageKey);
  } catch {
    sessionStorage.removeItem(storageKey);
  }
}
