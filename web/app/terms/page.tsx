import type { Metadata } from "next";
import { ThemeToggle } from "@/components/ThemeToggle";

export const metadata: Metadata = {
  title: "Terms — MakerLAB // Cornell Tech",
  description: "Terms for using the Cornell Tech MakerLAB Bambu print farm.",
};

const LAST_UPDATED = "December 23, 2026";

export default function TermsPage() {
  return (
    <>
      <header className="topbar">
        <div className="topbar-inner">
          <div className="brand">
            <span className="brand-mark" />
            <a href="/" className="brand-link">
              MAKERLAB <span className="brand-dim">{"// CORNELL TECH"}</span>
            </a>
          </div>
          <nav className="nav">
            <a href="/">Printers</a>
            <a href="/#submit">Submit</a>
            <a href="/label">Label</a>
          </nav>
          <div className="topbar-right">
            <ThemeToggle />
          </div>
        </div>
      </header>

      <main className="page legal-page">
        <h1 className="legal-title">Terms of use</h1>
        <p className="legal-updated">Last updated: {LAST_UPDATED}</p>

        <section className="legal-section">
          <h2>Print farm service</h2>
          <p>
            The MakerLAB Bambu print farm is provided <strong>as-is</strong>. We do not
            guarantee that any print will succeed.
          </p>
        </section>

        <section className="legal-section">
          <h2>Lab discretion</h2>
          <p>
            MakerLAB may refuse, cancel, or remove prints at any time (for example for
            policy, safety, or queue management).
          </p>
        </section>

        <section className="legal-section">
          <h2>Your uploads</h2>
          <p>
            Only upload designs you have the right to print. Follow MakerLAB rules and
            Cornell policies while using the lab.
          </p>
        </section>

        <section className="legal-section">
          <h2>Liability</h2>
          <p>
            MakerLAB is not responsible for failed prints, lost files, or damage from
            using the farm.
          </p>
        </section>

        <p className="legal-credit">
          Wording adapted from open policy templates (
          <a href="https://github.com/basecamp/policies">Basecamp policies</a>, CC BY) and (
          <a href="https://github.com/Automattic/legalmattic">Automattic Legalmattic</a>, CC
          BY-SA).
        </p>
      </main>
    </>
  );
}