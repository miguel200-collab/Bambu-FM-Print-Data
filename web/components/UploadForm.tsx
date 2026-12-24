"use client";

import { useState } from "react";
import { upload } from "@vercel/blob/client";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { usePrinterStatus } from "@/components/PrinterStatusProvider";
import {
  buildPathname,
  EXPORT_HINT,
  hasZipSignature,
  isAllowedFilename,
} from "@/lib/blob";
import { saveUploadLabelToken } from "@/lib/labelTokenStorage";

export type UploadLegalNotice = {
  showUploadResearchNotice: boolean;
  labShortName: string;
  studentIdLabel: string;
  studentIdFieldHint: string;
};

interface Props {
  uploadLegal?: UploadLegalNotice;
}

const DEFAULT_STUDENT_ID_LABEL = "NetID";

export function UploadForm({ uploadLegal }: Props) {
  const { printers } = usePrinterStatus();
  const studentIdLabel = uploadLegal?.studentIdLabel ?? DEFAULT_STUDENT_ID_LABEL;
  const [name, setName] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [target, setTarget] = useState("any");
  const [status, setStatus] = useState<{ kind: "ok" | "err" | null; msg: string }>({
    kind: null,
    msg: "",
  });
  const [busy, setBusy] = useState(false);
  const [progress, setProgress] = useState<number | null>(null);

  async function onSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!name.trim()) {
      setStatus({ kind: "err", msg: `Please enter your ${studentIdLabel}.` });
      return;
    }
    if (!file) {
      setStatus({ kind: "err", msg: "Please choose a .gcode.3mf file." });
      return;
    }
    const badFileMsg = (name: string) =>
      `"${name}" isn't a sliced .gcode.3mf. ${EXPORT_HINT}`;
    if (!isAllowedFilename(file.name)) {
      setStatus({
        kind: "err",
        msg: badFileMsg(file.name),
      });
      return;
    }
    const head = new Uint8Array(await file.slice(0, 4).arrayBuffer());
    if (!hasZipSignature(head)) {
      setStatus({
        kind: "err",
        msg: badFileMsg(file.name),
      });
      return;
    }
    setBusy(true);
    setProgress(0);
    setStatus({ kind: null, msg: "" });
    try {
      const trimmedName = name.trim();
      const pathname = buildPathname(trimmedName, target, file.name);
      const mintRes = await fetch("/api/upload/label-token", { method: "POST" });
      const mintBody = (await mintRes.json()) as { label_token?: string };
      if (!mintRes.ok || !mintBody.label_token) {
        throw new Error("Could not start upload. Please try again.");
      }
      saveUploadLabelToken(trimmedName, file.name, mintBody.label_token);
      const blob = await upload(pathname, file, {
        access: "private",
        handleUploadUrl: "/api/upload",
        multipart: true,
        clientPayload: JSON.stringify({ label_token: mintBody.label_token }),
        onUploadProgress: (evt) => setProgress(Math.round(evt.percentage)),
      });
      setStatus({
        kind: "ok",
        msg: `Sent "${file.name}" to the lab. Head to the lab and start it from the station laptop in Bambu Farm Manager.`,
      });
      setFile(null);
      setProgress(null);
      void blob;
    } catch (err) {
      setStatus({ kind: "err", msg: err instanceof Error ? err.message : "Upload failed" });
      setProgress(null);
    } finally {
      setBusy(false);
    }
  }

  return (
    <form className="form" onSubmit={onSubmit}>
      <div className="field">
        <label htmlFor="name">{studentIdLabel}</label>
        <Input
          id="name"
          type="text"
          placeholder="ab1234"
          value={name}
          onChange={(e) => setName(e.target.value)}
        />
        {uploadLegal?.studentIdFieldHint ? (
          <span className="hint">{uploadLegal.studentIdFieldHint}</span>
        ) : (
          <span className="hint">Your {studentIdLabel}.</span>
        )}
      </div>

      <div className="field">
        <label htmlFor="target">Target printer</label>
        <select id="target" value={target} onChange={(e) => setTarget(e.target.value)}>
          <option value="any">Any free printer</option>
          {printers.map((p) => {
            const state = (p.state || (p.connected ? "IDLE" : "OFFLINE")).toUpperCase();
            const label = p.connected ? `${p.name} — ${state}` : `${p.name} — OFFLINE`;
            return (
              <option key={p.id} value={p.id}>
                {label}
              </option>
            );
          })}
        </select>
      </div>

      <div className="field full">
        <label htmlFor="file">Sliced file (.gcode.3mf)</label>
        <input
          id="file"
          type="file"
          accept=".3mf"
          onChange={(e) => setFile(e.target.files?.[0] ?? null)}
        />
        <span className="hint">{EXPORT_HINT}</span>
      </div>

      {uploadLegal?.showUploadResearchNotice ? (
        <p className="upload-notice">
          By uploading, you agree your print data may be used for {uploadLegal.labShortName} research
          — see <a href="/privacy">Privacy</a> and <a href="/terms">Terms</a>.
        </p>
      ) : null}

      <Button type="submit" disabled={busy}>
        {busy ? "Submitting…" : "Submit print"}
      </Button>

      {progress !== null && (
        <div className="form-msg" aria-live="polite">
          Uploading… {progress}%
          <progress value={progress} max={100} style={{ width: "100%", marginTop: 6 }} />
        </div>
      )}

      {status.kind && (
        <div className={`form-msg ${status.kind}`}>
          {status.msg}
          {status.kind === "ok" && (
            <>
              {" "}
              When it finishes,{" "}
              <a href="/label" style={{ textDecoration: "underline" }}>
                tell us how it turned out
              </a>
              .
            </>
          )}
        </div>
      )}
    </form>
  );
}