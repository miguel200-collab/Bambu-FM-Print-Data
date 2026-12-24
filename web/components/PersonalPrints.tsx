"use client";

import { useCallback, useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import {
  outcomeFromLabel,
  STATION_OFFLINE_MESSAGE,
  type MyPrint,
  type MyPrintsResponse,
  type Outcome,
} from "@/lib/labeling";

function formatEnded(iso: string | null): string {
  if (!iso) return "unknown time";
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleString();
}

export function PersonalPrints({ token }: { token: string }) {
  const [prints, setPrints] = useState<MyPrint[] | null>(null);
  const [windowDays, setWindowDays] = useState(14);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [saving, setSaving] = useState<string | null>(null);
  const [downloading, setDownloading] = useState<string | null>(null);
  const [rowMsg, setRowMsg] = useState<Record<string, { kind: "ok" | "err"; msg: string }>>({});

  const load = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const res = await fetch(`/api/personal-prints?t=${encodeURIComponent(token)}`, {
        cache: "no-store",
      });
      const data = (await res.json()) as MyPrintsResponse & { error?: string };
      if (!res.ok) {
        setPrints(null);
        setError(data.error ?? "Could not load your prints.");
        return;
      }
      setPrints(data.prints);
      setWindowDays(data.window_days);
    } catch {
      setPrints(null);
      setError("Could not reach the server. Check your connection and try again.");
    } finally {
      setLoading(false);
    }
  }, [token]);

  useEffect(() => {
    void load();
  }, [load]);

  async function label(job: MyPrint, outcome: Outcome) {
    setSaving(job.job_id);
    setRowMsg((m) => ({ ...m, [job.job_id]: { kind: "ok", msg: "" } }));
    try {
      const res = await fetch("/api/personal-prints/label", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ token, job_id: job.job_id, outcome }),
      });
      const data = (await res.json()) as { error?: string };
      if (!res.ok) {
        setRowMsg((m) => ({
          ...m,
          [job.job_id]: { kind: "err", msg: data.error ?? "Could not save your label." },
        }));
        return;
      }
      setPrints((cur) =>
        (cur ?? []).map((p) =>
          p.job_id === job.job_id
            ? { ...p, user_label: outcome === "failed" ? 1 : 0, label_source: "personal" }
            : p,
        ),
      );
      setRowMsg((m) => ({ ...m, [job.job_id]: { kind: "ok", msg: "Saved. Thank you!" } }));
    } catch {
      setRowMsg((m) => ({
        ...m,
        [job.job_id]: { kind: "err", msg: "Could not reach the server. Try again." },
      }));
    } finally {
      setSaving(null);
    }
  }

  async function download(job: MyPrint) {
    if (!job.downloadable) return;
    setDownloading(job.job_id);
    setRowMsg((m) => ({ ...m, [job.job_id]: { kind: "ok", msg: "" } }));
    try {
      const res = await fetch("/api/personal-prints/download", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ token, job_id: job.job_id }),
      });
      const data = (await res.json()) as { download_url?: string; error?: string };
      if (!res.ok) {
        const msg =
          res.status === 503 ? STATION_OFFLINE_MESSAGE : (data.error ?? "Download failed.");
        setRowMsg((m) => ({ ...m, [job.job_id]: { kind: "err", msg } }));
        return;
      }
      if (!data.download_url) {
        setRowMsg((m) => ({ ...m, [job.job_id]: { kind: "err", msg: "Download failed." } }));
        return;
      }
      window.location.assign(data.download_url);
    } catch {
      setRowMsg((m) => ({
        ...m,
        [job.job_id]: { kind: "err", msg: "Could not reach the server. Try again." },
      }));
    } finally {
      setDownloading(null);
    }
  }

  if (loading) {
    return (
      <div className="center-note" aria-busy="true">
        <span className="loading-bar" aria-hidden="true" />
        Loading your prints…
      </div>
    );
  }
  if (error) {
    return <div className="form-msg err">{error}</div>;
  }

  return (
    <div>
      {prints !== null && prints.length === 0 && (
        <div className="center-note">
          No finished prints from the last {windowDays} days were found for your account.
        </div>
      )}

      {prints !== null && prints.length > 0 && (
        <ul className="print-list">
          {prints.map((p) => {
            const current = outcomeFromLabel(p.user_label);
            const msg = rowMsg[p.job_id];
            return (
              <li key={p.job_id} className="print-row">
                <div className="print-meta">
                  <div className="print-name mono">{p.filename ?? p.subtask_name ?? "print"}</div>
                  <div className="print-sub">
                    {p.printer_name} · ended {formatEnded(p.end_time)}
                  </div>
                  {current && (
                    <div className={`print-current ${current}`}>
                      You labeled this: {current === "failed" ? "failed" : "succeeded"}
                    </div>
                  )}
                </div>
                <div className="print-actions">
                  <Button
                    variant="ok"
                    size="sm"
                    disabled={saving === p.job_id}
                    onClick={() => label(p, "succeeded")}
                  >
                    Print succeeded
                  </Button>
                  <Button
                    variant="ghost"
                    size="sm"
                    disabled={saving === p.job_id}
                    onClick={() => label(p, "failed")}
                  >
                    Print failed
                  </Button>
                  {p.downloadable && (
                    <Button
                      size="sm"
                      disabled={downloading === p.job_id}
                      onClick={() => download(p)}
                    >
                      Download file
                    </Button>
                  )}
                </div>
                {msg?.msg && <div className={`form-msg ${msg.kind} print-msg`}>{msg.msg}</div>}
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}