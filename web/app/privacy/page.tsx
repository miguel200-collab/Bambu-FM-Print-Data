import type { Metadata } from "next";
import { ThemeToggle } from "@/components/ThemeToggle";

export const metadata: Metadata = {
  title: "Privacy — MakerLAB // Cornell Tech",
  description: "How the MakerLAB Bambu Farm site handles student print data.",
};

const LAST_UPDATED = "December 23, 2026";

export default function PrivacyPage() {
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
        <h1 className="legal-title">Privacy</h1>
        <p className="legal-updated">Last updated: {LAST_UPDATED}</p>

        <section className="legal-section">
          <h2>What we collect</h2>
          <p>
            When you use this site we collect your Cornell <strong>NetID</strong>, the{" "}
            <strong>sliced print files</strong> you upload (and their file names),{" "}
            <strong>printer and print-job data</strong> from the lab fleet (times, status,
            and settings reported over MQTT), and any <strong>research labels</strong> you
            submit about how a print turned out.
          </p>
        </section>

        <section className="legal-section">
          <h2>Why we collect it</h2>
          <p>
            We use this information to run the student print queue and to study print
            outcomes for MakerLAB research at Cornell Tech.
          </p>
        </section>

        <section className="legal-section">
          <h2>Where it is stored</h2>
          <p>
            Uploaded files go to <strong>Vercel Blob</strong> storage only long enough to
            hand them off. The MakerLAB station laptop is notified, downloads the file,
            saves it to the lab inbox, and the blob is <strong>deleted</strong> once that
            succeeds. Print files and print records are then kept on a dedicated MakerLAB
            station laptop (local database and inbox folders).
          </p>
        </section>

        <section className="legal-section">
          <h2>Who can see it</h2>
          <p>
            MakerLAB staff and researchers. We do not sell your data. We do not share it
            outside Cornell except with the hosting providers needed to run this website
            (for example Vercel).
          </p>
        </section>

        <section className="legal-section">
          <h2>Deletion</h2>
          <p>
            You can ask MakerLAB to delete your folder of uploaded files on the station
            laptop. Email us at <span className="mono">[MakerLAB contact email]</span>.
          </p>
        </section>

        <section className="legal-section">
          <h2>Cornell privacy</h2>
          <p>
            Cornell&apos;s privacy statement also applies:{" "}
            <a href="https://privacy.cornell.edu/">privacy.cornell.edu</a>.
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