"use client";

import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { CancelReasonPicker } from "@/components/CancelReasonPicker";
import {
  parseCancelReasonNote,
  type CancelReason,
  type Outcome,
} from "@/lib/labeling";

interface AuditJob {
  job_id: string;
  filename: string | null;
  printer_name: string | null;
  start_time: string | null;
  end_time: string | null;
  photos: unknown[];
}

function formatTime(iso: string | null): string {
  if (!iso) return "unknown time";
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleString();
}

export function AuditLabelQueue() {
  const [secret, setSecret] = useState("");
  const [jobs, setJobs] = useState<AuditJob[] | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [saving, setSaving] = useState<string | null>(null);
  const [picking, setPicking] = useState<string | null>(null);
  const [picked, setPicked] = useState<CancelReason | null>(null);
  const [note, setNote] = useState("");
  const [rowMsg, setRowMsg] = useState<Record<string, { kind: "ok" | "err"; msg: string }>>({});

  async function loadQueue(e?: React.FormEvent) {
    e?.preventDefault();
    if (!secret.trim()) {
      setError("Enter the audit key.");
      return;
    }
    setLoading(true);
    setError("");
    try {
      const res = await fetch("/api/audit-queue", {
        headers: { "x-audit-key": secret.trim() },
        cache: "no-store",
      });
      const data = (await res.json()) as { jobs?: AuditJob[]; error?: string };
      if (!res.ok) {
        setJobs(null);
        setError(data.error ?? "Could not load the audit queue.");
        return;
      }
      setJobs(data.jobs ?? []);
    } catch {
      setJobs(null);
      setError("Could not reach the server. Check your connection and try again.");
    } finally {
      setLoading(false);
    }
  }

  async function save(job: AuditJob, outcome: Outcome, reason?: CancelReason, reasonText?: string) {
    if (outcome === "failed" && !reason) {
      setPicking(job.job_id);
      setPicked(null);
      setNote("");
      return;
    }
    const cleanedNote = reason === "other" ? parseCancelReasonNote(reasonText ?? "") : null;
    if (outcome === "failed" && reason === "other" && !cleanedNote) {
      setRowMsg((m) => ({ ...m, [job.job_id]: { kind: "err", msg: "Add a short note for other." } }));
      return;
    }
    setSaving(job.job_id);
    try {
      const res = await fetch("/api/audit-label", {
        method: "POST",
        headers: {
          "content-type": "application/json",
          "x-audit-key": secret.trim(),
        },
        body: JSON.stringify({
          job_id: job.job_id,
          outcome,
          ...(outcome === "failed"
            ? { cancel_reason: reason, cancel_reason_text: cleanedNote }
            : {}),
        }),
      });
      const data = (await res.json()) as { error?: string };
      if (!res.ok) {
        setRowMsg((m) => ({
          ...m,
          [job.job_id]: { kind: "err", msg: data.error ?? "Could not save the audit label." },
        }));
        return;
      }
      setJobs((cur) => (cur ?? []).filter((row) => row.job_id !== job.job_id));
      setPicking(null);
    } catch {
      setRowMsg((m) => ({
        ...m,
        [job.job_id]: { kind: "err", msg: "Could not reach the server. Try again." },
      }));
    } finally {
      setSaving(null);
    }
  }

  return (
    <div>
      <form className="form" onSubmit={loadQueue}>
        <div className="field">
          <label htmlFor="audit-key">Audit key</label>
          <Input
            id="audit-key"
            type="password"
            value={secret}
            onChange={(e) => setSecret(e.target.value)}
            autoComplete="off"
          />
          <span className="hint">This page is for the second labeler.</span>
        </div>
        <Button type="submit" disabled={loading}>
          {loading ? "Loading…" : "Show audit queue"}
        </Button>
        {error && <div className="form-msg err">{error}</div>}
      </form>

      {jobs !== null && jobs.length === 0 && (
        <div className="center-note" style={{ marginTop: "1.5rem" }}>
          No prints are waiting for a second label.
        </div>
      )}

      {jobs !== null && jobs.length > 0 && (
        <ul className="print-list">
          {jobs.map((job) => {
            const msg = rowMsg[job.job_id];
            return (
              <li key={job.job_id} className="print-row">
                <div className="print-meta">
                  <div className="print-name mono">{job.filename ?? "print"}</div>
                  <div className="print-sub">
                    {job.printer_name ?? "printer"} · started {formatTime(job.start_time)} · ended{" "}
                    {formatTime(job.end_time)}
                  </div>
                  {job.photos.length > 0 && (
                    <div className="print-sub">Photos are attached to this print.</div>
                  )}
                </div>
                <div className="print-actions">
                  <Button
                    variant="ok"
                    size="sm"
                    disabled={saving === job.job_id}
                    onClick={() => save(job, "succeeded")}
                  >
                    Print succeeded
                  </Button>
                  <Button
                    variant="ghost"
                    size="sm"
                    disabled={saving === job.job_id}
                    onClick={() => save(job, "failed")}
                  >
                    Print failed
                  </Button>
                </div>
                {picking === job.job_id && (
                  <CancelReasonPicker
                    groupId={`audit-reason-${job.job_id}`}
                    selected={picked}
                    note={note}
                    disabled={saving === job.job_id}
                    onPick={(reason) => {
                      setPicked(reason);
                      if (reason !== "other") void save(job, "failed", reason);
                    }}
                    onNoteChange={setNote}
                    onSaveOther={() => save(job, "failed", "other", note)}
                  />
                )}
                {msg?.msg && <div className={`form-msg ${msg.kind} print-msg`}>{msg.msg}</div>}
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}
