"use client";

import { useState } from "react";
import { REQUEST_LINK_NEUTRAL_MESSAGE } from "@/lib/personalPrintMessages";

export function RequestPersonalLink() {
  const [netid, setNetid] = useState("");
  const [loading, setLoading] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");

  async function onSubmit(e: React.FormEvent) {
    e.preventDefault();
    setLoading(true);
    setError("");
    setMessage("");
    try {
      const res = await fetch("/api/request-personal-link", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ netid: netid.trim() }),
      });
      const data = (await res.json()) as { message?: string; error?: string };
      if (!res.ok) {
        setError(data.error ?? "Could not send a link.");
        return;
      }
      setMessage(data.message ?? REQUEST_LINK_NEUTRAL_MESSAGE);
    } catch {
      setError("Could not reach the server. Try again.");
    } finally {
      setLoading(false);
    }
  }

  return (
    <div>
      <form className="form" onSubmit={onSubmit}>
        <div className="field">
          <label htmlFor="personal-netid">Cornell NetID</label>
          <input
            id="personal-netid"
            type="text"
            placeholder="ab1234"
            value={netid}
            onChange={(e) => setNetid(e.target.value)}
            autoComplete="username"
          />
          <span className="hint">
            We email a private link to <span className="mono">{netid.trim() || "your-netid"}@cornell.edu</span>.
            Typing a NetID here never shows print history — only the emailed link does.
          </span>
        </div>
        <button className="btn" type="submit" disabled={loading || !netid.trim()}>
          {loading ? "Sending…" : "Email me my link"}
        </button>
        {error && <div className="form-msg err">{error}</div>}
        {message && <div className="form-msg ok">{message}</div>}
      </form>
    </div>
  );
}