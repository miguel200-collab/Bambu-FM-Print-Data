import type { Metadata } from "next";
import { ThemeToggle } from "@/components/ThemeToggle";
import { RequestPersonalLink } from "@/components/RequestPersonalLink";
import { personalPrintLinksEnabled } from "@/lib/personalPrintLinks";

export const dynamic = "force-dynamic";

export const metadata: Metadata = {
  title: "My prints — MakerLAB // Cornell Tech",
  description: "Request a private link to your MakerLAB print history.",
};

export default function RequestPersonalLinkPage() {
  const enabled = personalPrintLinksEnabled();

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
            Get a private link to see your recent prints, label how they turned out, and
            download your own files from the lab station.
          </p>
        </section>

        <section className="section form-section">
          <div className="section-head">
            <div>
              <span className="section-index mono">[ 01 ]</span>
              <span className="section-title">Request your link</span>
            </div>
          </div>
          {!enabled ? (
            <div className="center-note">Personal print links are not enabled on this site yet.</div>
          ) : (
            <RequestPersonalLink />
          )}
        </section>

        <footer className="footer">
          <span>Cornell Tech MakerLAB</span>
          <span>Bambu Farm Dashboard</span>
        </footer>
      </main>
    </>
  );
}