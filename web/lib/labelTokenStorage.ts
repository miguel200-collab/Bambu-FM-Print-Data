// labelTokenStorage.ts — per-upload label tokens live only in this browser (localStorage).

import { normalizeExt, sanitize } from "@/lib/blob";
import type { MyPrint } from "@/lib/labeling";
import { normalizeNameForMatch } from "@/lib/labelTokenMatch";

const STORAGE_KEY = "makerlabLabelTokens";

type Store = Record<string, string>;

function storage(): Storage | null {
  if (typeof globalThis.localStorage !== "undefined") return globalThis.localStorage;
  return null;
}

function readStore(): Store {
  const ls = storage();
  if (!ls) return {};
  try {
    const raw = ls.getItem(STORAGE_KEY);
    if (!raw) return {};
    const parsed = JSON.parse(raw) as unknown;
    return parsed && typeof parsed === "object" ? (parsed as Store) : {};
  } catch {
    return {};
  }
}

function writeStore(store: Store): void {
  const ls = storage();
  if (!ls) return;
  try {
    ls.setItem(STORAGE_KEY, JSON.stringify(store));
  } catch {
    /* private mode */
  }
}

/** Keys used to find a token after the print ends (must match upload-time keys). */
export function uploadMatchKeys(netid: string, filename: string): string[] {
  const student = sanitize(netid);
  const file = sanitize(normalizeExt(filename));
  const renamed = `${student}_${file}`;
  return [renamed, normalizeNameForMatch(renamed), normalizeNameForMatch(file)];
}

export function saveUploadLabelToken(netid: string, filename: string, token: string): void {
  if (!token) return;
  const store = readStore();
  for (const key of uploadMatchKeys(netid, filename)) {
    store[key] = token;
  }
  writeStore(store);
}

export function labelTokenForPrint(print: MyPrint): string | null {
  const store = readStore();
  const candidates = [
    normalizeNameForMatch(print.subtask_name ?? ""),
    normalizeNameForMatch(print.filename ?? ""),
    print.filename ?? "",
    print.subtask_name ?? "",
  ].filter(Boolean);
  for (const key of candidates) {
    const hit = store[key];
    if (hit) return hit;
  }
  return null;
}

/** All label tokens stored in this browser (deduplicated). */
export function allUploadLabelTokens(): string[] {
  const store = readStore();
  return [...new Set(Object.values(store).filter((v): v is string => Boolean(v)))];
}

export function __resetLabelTokenStoreForTests(): void {
  writeStore({});
}