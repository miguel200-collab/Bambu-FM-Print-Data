import type { Metadata } from "next";
import { ThemeToggle } from "@/components/ThemeToggle";
import { PersonalPrints } from "@/components/PersonalPrints";
import { FAILURE_DEFINITION } from "@/lib/labeling";
import {
  personalPrintLinkSecret,
  personalPrintLinksEnabled,
  verifyPersonalPrintToken,
} from "@/lib/personalPrintLinks";

export const dynamic = "force-dynamic";

export const metadata: Metadata = {
  title: "My prints — MakerLAB // Cornell Tech",
  description: "Your private MakerLAB print history.",
};

export default function MyPrintsPage({
  searchParams,
}: {
  searchParams: { t?: string | string[] };
}) {
  const t = typeof searchParams.t === "string" ? searchParams.t : undefined;
  const enabled = personalPrintLinksEnabled();
  const secret = personalPrintLinkSecret();
  const verified =
    enabled && secret && t ? verifyPersonalPrintToken(t, secret) : { ok: false as const, reason: "malformed" as const };

  let problem: string | null = null;
  if (!enabled) {
    problem = "Personal print links are not enabled on this site yet.";
  } else if (!t) {
    problem = "Use the link from your Cornell email, or request a new one below.";
  } else if (!verified.ok) {
    problem =
      verified.reason === "expired"
        ? "This link has expired. Request a new one below."
        : "This link is not valid. Request a new one below.";
  }

  return (
    <>
      <header className="topbar">
        <div className="topbar-inner">
          <div className="brand">
            <span className="brand-mark" />
            MAKERLAB <span className="brand-dim">{"// CORNELL TECH"}</span>
          </div>
          <nav className="nav">
            <a href="/">Printers</a>
            <a href="/#submit">Submit</a>
            <a href="/label">Label</a>
            <a href="/my-prints/request" className="active">
              My prints
            </a>
          </nav>
          <div className="topbar-right">
            <ThemeToggle />
          </div>
        </div>
      </header>

      <main className="page">
        <section className="hero">
          <h1 className="hero-title">
            <span className="plus">+</span>MY <span className="dim">{"// PRINTS"}</span>
          </h1>
          <p className="hero-sub">
            Your private print history for the last two weeks. Label outcomes and download
            your archived files while the lab station is online.
          </p>
        </section>

        <section className="section form-section">
          <div className="section-head">
            <div>
              <span className="section-index mono">[ 01 ]</span>
              <span className="section-title">Your prints</span>
            </div>
            <span className="section-meta">signed link only</span>
          </div>
          <p>{FAILURE_DEFINITION}</p>
          {problem && (
            <div className="form-msg err" style={{ marginBottom: "1rem" }}>
              {problem}{" "}
              <a href="/my-prints/request" style={{ textDecoration: "underline" }}>
                Request a new link
              </a>
            </div>
          )}
          {verified.ok && t ? <PersonalPrints token={t} /> : null}
        </section>

        <footer className="footer">
          <span>Cornell Tech MakerLAB</span>
          <span>Bambu Farm Dashboard</span>
        </footer>
      </main>
    </>
  );
}