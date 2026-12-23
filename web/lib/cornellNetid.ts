// cornellNetid.ts — campus ID shape used at Cornell (mirrors station/label_notifier.py).

export const CORNELL_NETID_RE = /^[a-z]{2,4}[0-9]{1,5}$/;
export const STUDENT_NETID_RE = CORNELL_NETID_RE;

export function isStudentNetId(raw: unknown): boolean {
  if (typeof raw !== "string") return false;
  return STUDENT_NETID_RE.test(raw.trim().toLowerCase());
}

/** @deprecated use isStudentNetId */
export const isCornellNetId = isStudentNetId;