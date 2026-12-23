// cornellNetid.ts — Cornell NetID shape (mirrors station/label_notifier.py).

export const CORNELL_NETID_RE = /^[a-z]{2,4}[0-9]{1,5}$/;

export function isCornellNetId(raw: unknown): boolean {
  if (typeof raw !== "string") return false;
  return CORNELL_NETID_RE.test(raw.trim().toLowerCase());
}